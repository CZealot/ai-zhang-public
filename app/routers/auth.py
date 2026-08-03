from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.dependencies import get_current_user, get_db
from app.models.user import User
from app.schemas import (
    AchievementUnlockedItem,
    AuthLoginRequest,
    AuthRegisterRequest,
    AuthTokenResponse,
    AuthUserResponse,
    BannerResponse,
    ChangePasswordRequest,
    ChangeUsernameRequest,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    GlitchEggResponse,
    HeartbeatResponse,
    InviteRequestCreateRequest,
    InviteRequestItem,
    InviteRequestListResponse,
    NoticeItem,
    NoticeListResponse,
    OkResponse,
    RedeemInviteRequest,
    SuggestionCreateRequest,
    SuggestionItem,
    SuggestionListResponse,
    UserAnnouncementItem,
    UserAnnouncementListResponse,
    UserPreferences,
    UserPreferencesResponse,
    UserPreferencesUpdateRequest,
    VerifyPasswordRequest,
    VerifyPasswordResponse,
    VersionNoteItem,
    VersionNoteListResponse,
)
from app.services.achievements import (
    deliver_unlocks,
    pop_unseen_achievements,
    unlock_many,
)
from app.services.ui_prefs import get_user_ui_prefs, update_user_ui_prefs
from app.services.admin_moderation import create_password_reset_request
from app.services.admin_notices import (
    ack_notice,
    list_notice_history_for_user,
    list_unread_notices,
)
from app.services.announcements import (
    ack_announcement_receipt,
    list_announcement_history_for_user,
    list_unread_announcements_for_user,
)
from app.services.auth_service import (
    AuthError,
    change_password,
    change_username,
    delete_own_account,
    issue_token,
    login_user,
    logout_token,
    register_user,
)
from app.services.invite_code import consume_invite_for_user
from app.services.invite_request import (
    create_invite_request,
    invite_request_to_dict,
    list_my_invite_requests,
)
from app.services.security import verify_password
from app.services.site_settings import get_banner
from app.services.user_suggestions import create_suggestion, list_my_suggestions
from app.services.easter_egg import record_easter_egg_trigger
from app.services.version_notes import list_version_notes
from app.timefmt import format_dt

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_response(
    user: User,
    *,
    unlocked: list[dict] | None = None,
) -> AuthUserResponse:
    from app.services.public_id import public_id_with_check

    pid = getattr(user, "public_id", None)
    items = [AchievementUnlockedItem(**it) for it in (unlocked or [])]
    prefs = get_user_ui_prefs(user)
    return AuthUserResponse(
        id=user.id,
        username=user.username,
        is_admin=bool(user.is_admin),
        invite_verified=bool(getattr(user, "invite_verified", False))
        or bool(user.is_admin),
        public_id=pid,
        public_id_checked=public_id_with_check(pid) if pid else None,
        username_needs_change=bool(getattr(user, "username_needs_change", False)),
        unlocked_achievements=items,
        preferences=UserPreferences(**prefs),
        preferences_customized=bool(getattr(user, "ui_prefs", None)),
    )


def _notice_item(row) -> NoticeItem:
    return NoticeItem(
        id=row.id,
        username=row.username,
        admin_username=row.admin_username,
        content=row.content,
        created_at=format_dt(row.created_at) or "",
        read_at=format_dt(row.read_at),
    )


def _announcement_item(row) -> UserAnnouncementItem:
    return UserAnnouncementItem(
        id=row.id,
        announcement_id=row.announcement_id,
        admin_username=row.admin_username,
        content=row.content,
        created_at=format_dt(row.created_at) or "",
        read_at=format_dt(row.read_at),
    )


@router.post("/register", response_model=AuthTokenResponse)
def register(body: AuthRegisterRequest, db: Session = Depends(get_db)):
    try:
        user = register_user(db, body.username, body.password)
        token = issue_token(db, user)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return AuthTokenResponse(token=token, user=_user_response(user))


@router.post("/login", response_model=AuthTokenResponse)
def login(body: AuthLoginRequest, db: Session = Depends(get_db)):
    try:
        user, token = login_user(db, body.username, body.password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return AuthTokenResponse(token=token, user=_user_response(user))


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(body: ForgotPasswordRequest, db: Session = Depends(get_db)):
    try:
        result = create_password_reset_request(db, body.username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return ForgotPasswordResponse(message=result["message"])


@router.post("/heartbeat", response_model=HeartbeatResponse)
def heartbeat(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """刷新在线状态，并附带未读留言 / 公告（便于实时弹窗）。"""
    notices = list_unread_notices(db, user)
    announcements = list_unread_announcements_for_user(db, user)
    if notices:
        unlock_many(db, user, ["got_notice"])
    unlocked = pop_unseen_achievements(db, user)
    return HeartbeatResponse(
        user=_user_response(user),
        notices=[_notice_item(n) for n in notices],
        announcements=[_announcement_item(a) for a in announcements],
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked],
    )


@router.get("/notices", response_model=NoticeListResponse)
def get_my_notices(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    notices = list_unread_notices(db, user)
    return NoticeListResponse(items=[_notice_item(n) for n in notices])


@router.get("/notices/history", response_model=NoticeListResponse)
def get_my_notice_history(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """管理员留言历史（含已读）。"""
    notices = list_notice_history_for_user(db, user)
    return NoticeListResponse(items=[_notice_item(n) for n in notices])


@router.post("/notices/{notice_id}/ack", response_model=OkResponse)
def ack_my_notice(
    notice_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        ack_notice(db, user, notice_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return OkResponse()


@router.get("/announcements", response_model=UserAnnouncementListResponse)
def get_my_unread_announcements(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = list_unread_announcements_for_user(db, user)
    return UserAnnouncementListResponse(items=[_announcement_item(r) for r in rows])


@router.get("/announcements/history", response_model=UserAnnouncementListResponse)
def get_my_announcement_history(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """系统公告历史（含已读）。"""
    rows = list_announcement_history_for_user(db, user)
    return UserAnnouncementListResponse(items=[_announcement_item(r) for r in rows])


@router.post("/announcements/{receipt_id}/ack", response_model=OkResponse)
def ack_my_announcement(
    receipt_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        ack_announcement_receipt(db, user, receipt_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return OkResponse()


@router.get("/version-notes", response_model=VersionNoteListResponse)
def get_my_version_notes(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """版本与已知问题：已发布的全部更新说明（不弹窗）。"""
    items = list_version_notes(db, limit=100)
    return VersionNoteListResponse(items=[VersionNoteItem(**it) for it in items])


@router.post("/suggestions", response_model=SuggestionItem)
def post_suggestion(
    body: SuggestionCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        row = create_suggestion(db, user=user, content=body.content)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["feedback_suggest"]))
    return SuggestionItem(
        id=row.id,
        username=row.username,
        content=row.content,
        created_at=format_dt(row.created_at) or "",
        read_at=format_dt(row.read_at),
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked],
    )


@router.get("/suggestions", response_model=SuggestionListResponse)
def get_my_suggestions(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = list_my_suggestions(db, user)
    return SuggestionListResponse(
        items=[
            SuggestionItem(
                id=r.id,
                username=r.username,
                content=r.content,
                created_at=format_dt(r.created_at) or "",
                read_at=format_dt(r.read_at),
            )
            for r in rows
        ]
    )


@router.post("/verify-password", response_model=VerifyPasswordResponse)
def verify_my_password(
    body: VerifyPasswordRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """校验当前登录密码（彩蛋解锁用），成功则记一次触发。"""
    from app.models.easter_egg import EGG_KIND_CLASSIC, EGG_KIND_COFFEE
    from app.services.easter_egg import normalize_egg_kind

    kind = normalize_egg_kind(body.egg_kind)
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=400, detail="密码不正确")
    try:
        record_easter_egg_trigger(db, user, kind=kind)
    except Exception:
        # 统计失败不影响解锁体验
        db.rollback()
    egg_aid = {
        EGG_KIND_COFFEE: "egg_coffee",
        EGG_KIND_CLASSIC: "egg_classic",
    }.get(kind)
    unlocked = deliver_unlocks(
        db, user, unlock_many(db, user, [egg_aid] if egg_aid else [])
    )
    ach = [AchievementUnlockedItem(**it) for it in unlocked]
    if kind == EGG_KIND_COFFEE:
        return VerifyPasswordResponse(
            ok=True, egg_kind=kind, redirect_url=None, unlocked_achievements=ach
        )
    return VerifyPasswordResponse(
        ok=True,
        egg_kind=EGG_KIND_CLASSIC,
        redirect_url="https://chat.deepseek.com/",
        unlocked_achievements=ach,
    )


@router.post("/glitch-egg", response_model=GlitchEggResponse)
def trigger_glitch_egg_route(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """崩坏彩蛋：记触发、禁登 3 分钟、吊销令牌（前端再播故障动画）。"""
    from app.services.admin_moderation import trigger_glitch_egg

    try:
        result = trigger_glitch_egg(db, user)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="彩蛋触发失败") from exc
    unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["egg_glitch"]))
    return GlitchEggResponse(
        ok=True,
        message=result["message"],
        login_blocked_until=result.get("login_blocked_until"),
        ban_seconds=int(result.get("ban_seconds") or 180),
        tokens_revoked=int(result.get("tokens_revoked") or 0),
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked],
    )


@router.post("/logout", response_model=OkResponse)
def logout(
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
):
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(None, 1)[1].strip()
        logout_token(db, token)
    return OkResponse()


@router.get("/me", response_model=AuthUserResponse)
def me(user: User = Depends(get_current_user)):
    return _user_response(user)


@router.get("/preferences", response_model=UserPreferencesResponse)
def get_preferences(user: User = Depends(get_current_user)):
    return UserPreferencesResponse(preferences=UserPreferences(**get_user_ui_prefs(user)))


@router.patch("/preferences", response_model=UserPreferencesResponse)
def patch_preferences(
    body: UserPreferencesUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    patch = body.model_dump(exclude_unset=True)
    prefs = update_user_ui_prefs(db, user, patch)
    unlocked: list = []
    # 「保存」会带上回复速度等字段；仅切换主题不会解锁
    if {"reply_speed", "typing_position", "autofocus_keyboard"} & set(patch.keys()):
        unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["personalize"]))
    return UserPreferencesResponse(
        preferences=UserPreferences(**prefs),
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked],
    )


@router.post("/redeem-invite", response_model=AuthUserResponse)
def redeem_invite(
    body: RedeemInviteRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """非正式用户兑换邀请码，成为正式用户。"""
    try:
        consume_invite_for_user(
            db,
            user=user,
            invite_code=body.invite_code,
            username_for_tracker=user.username,
        )
        db.refresh(user)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["invite_enter"]))
    return _user_response(user, unlocked=unlocked)


@router.post("/invite-requests", response_model=InviteRequestItem)
def post_invite_request(
    body: InviteRequestCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        row = create_invite_request(db, user=user, note=body.note)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return InviteRequestItem(**invite_request_to_dict(row))


@router.get("/invite-requests", response_model=InviteRequestListResponse)
def get_my_invite_requests(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = list_my_invite_requests(db, user)
    return InviteRequestListResponse(
        items=[InviteRequestItem(**invite_request_to_dict(r)) for r in rows]
    )


@router.get("/banner", response_model=BannerResponse)
def get_site_banner(db: Session = Depends(get_db)):
    """公开读取滚动横幅（登录前后均可）。"""
    data = get_banner(db)
    return BannerResponse(**data)


@router.patch("/username", response_model=AuthUserResponse)
def update_username(
    body: ChangeUsernameRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        user = change_username(db, user, body.username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["rename_nick"]))
    return _user_response(user, unlocked=unlocked)


@router.patch("/password", response_model=OkResponse)
def update_password(
    body: ChangePasswordRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        change_password(db, user, body.current_password, body.new_password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return OkResponse()


@router.delete("/me", response_model=OkResponse)
def delete_me(
    body: DeleteAccountRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        delete_own_account(db, user, body.password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return OkResponse()
