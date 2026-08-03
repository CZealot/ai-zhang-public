from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.dependencies import get_current_admin, get_db
from app.models.user import User
from app.schemas import (
    AnnouncementCreateRequest,
    AnnouncementItem,
    AnnouncementListResponse,
    AnnouncementPublishResponse,
    AnnotationCreateRequest,
    AnnotationItem,
    AnnotationListResponse,
    AnnotationUpdateRequest,
    AuditLogItem,
    AuditLogListResponse,
    EasterEggAllStatsResponse,
    EasterEggStatsResponse,
    EasterEggUserItem,
    ModerationActionResponse,
    NoticeCreateRequest,
    NoticeItem,
    NoticeListResponse,
    OkResponse,
    OnlineUserListResponse,
    OnlineUserItem,
    PasswordResetItem,
    PasswordResetListResponse,
    SuggestionItem,
    SuggestionListResponse,
    UserRemarkRequest,
    VersionNoteCreateRequest,
    VersionNoteItem,
    VersionNoteListResponse,
    VersionNotePublishResponse,
    OwnerStatusCreateRequest,
    OwnerStatusUpdateRequest,
    OwnerStatusItem,
    OwnerStatusListResponse,
    OwnerStatusMutationResponse,
    InviteCodeCreateRequest,
    InviteCodeItem,
    InviteCodeListResponse,
    InviteCodeCreateResponse,
    InviteRequestActionResponse,
    InviteRequestApproveRequest,
    InviteRequestItem,
    InviteRequestListResponse,
    InviteRequestRejectRequest,
    LlmUsageSummaryResponse,
    BannerResponse,
    BannerUpdateRequest,
    BroadcastNoticeRequest,
    BroadcastNoticeResponse,
)
from app.services.admin_annotations import (
    create_annotation,
    delete_annotation,
    list_annotations,
    update_annotation,
)
from app.services.admin_audit import action_label, list_audit_logs, log_admin_action
from app.services.admin_moderation import (
    approve_password_reset,
    ban_user,
    clear_login_cooldown,
    detention_user,
    force_offline_user,
    list_online_users,
    list_password_reset_requests,
    reject_password_reset,
    set_user_admin_remark,
    unban_user,
)
from app.services.admin_notices import (
    create_notice,
    create_notices_for_online_users,
    list_notices_for_user,
    list_recent_notices,
)
from app.services.announcements import (
    delete_announcement,
    list_announcements,
    publish_announcement,
)
from app.services.auth_service import AuthError
from app.services.easter_egg import get_all_easter_egg_stats
from app.services.user_suggestions import list_suggestions, mark_suggestion_read
from app.services.version_notes import (
    create_version_note,
    delete_version_note,
    list_version_notes,
)
from app.services.owner_status import (
    create_status,
    delete_status,
    list_active_status,
    purge_expired_minor_status,
    status_to_dict,
    update_status,
)
from app.services.content_policy import clear_content_flag
from app.services.invite_code import (
    create_invite_code,
    delete_unused_invite,
    invite_to_dict,
    list_invite_codes,
    purge_expired_unused_invites,
)
from app.services.invite_request import (
    approve_invite_request,
    invite_request_to_dict,
    list_admin_invite_requests,
    reject_invite_request,
)
from app.services.security import verify_password
from app.services.site_settings import get_banner, set_banner
from app.timefmt import format_dt

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _annotation_item(row) -> AnnotationItem:
    return AnnotationItem(
        id=row.id,
        session_id=row.session_id,
        message_id=row.message_id,
        admin_username=row.admin_username,
        content=row.content,
        created_at=format_dt(row.created_at) or "",
        updated_at=format_dt(row.updated_at) or "",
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


@router.get("/password-resets", response_model=PasswordResetListResponse)
def get_password_resets(
    status: str | None = Query(default="pending"),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    rows = list_password_reset_requests(db, status=status)
    return PasswordResetListResponse(
        items=[
            PasswordResetItem(
                id=r.id,
                username=r.username,
                status=r.status,
                created_at=format_dt(r.created_at) or "",
                resolved_at=format_dt(r.resolved_at),
            )
            for r in rows
        ]
    )


@router.post(
    "/password-resets/{request_id}/approve",
    response_model=ModerationActionResponse,
)
def approve_reset(
    request_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        result = approve_password_reset(db, request_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="password_reset_approve",
        target_type="user",
        target_id=result["username"],
        detail="重置为 123456",
    )
    return ModerationActionResponse(
        username=result["username"],
        new_password=result.get("new_password"),
        message="已重置为 123456",
    )


@router.post("/password-resets/{request_id}/reject", response_model=OkResponse)
def reject_reset(
    request_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    try:
        reject_password_reset(db, request_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return OkResponse()


@router.post(
    "/users/{username}/force-offline",
    response_model=ModerationActionResponse,
)
def post_force_offline(
    username: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        result = force_offline_user(db, username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="force_offline",
        target_type="user",
        target_id=result["username"],
        detail=result.get("login_blocked_until"),
    )
    return ModerationActionResponse(
        username=result["username"],
        message=result.get("message"),
        login_blocked_until=result.get("login_blocked_until"),
        tokens_revoked=result.get("tokens_revoked", 0),
    )


@router.post(
    "/users/{username}/detention",
    response_model=ModerationActionResponse,
)
def post_detention(
    username: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """手动关禁闭 15 分钟（与违禁词自动禁闭相同）。"""
    try:
        result = detention_user(db, username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="detention",
        target_type="user",
        target_id=result["username"],
        detail=result.get("login_blocked_until"),
    )
    return ModerationActionResponse(
        username=result["username"],
        message=result.get("message"),
        login_blocked_until=result.get("login_blocked_until"),
        tokens_revoked=result.get("tokens_revoked", 0),
    )


@router.post(
    "/users/{username}/clear-cooldown",
    response_model=ModerationActionResponse,
)
def post_clear_cooldown(
    username: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    try:
        result = clear_login_cooldown(db, username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return ModerationActionResponse(
        username=result["username"], message="已解除登录冷却"
    )

@router.post("/users/{username}/ban", response_model=ModerationActionResponse)
def post_ban(
    username: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        result = ban_user(db, username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db, admin=admin, action="ban", target_type="user", target_id=result["username"]
    )
    return ModerationActionResponse(
        username=result["username"],
        message="已封禁",
        tokens_revoked=result.get("tokens_revoked", 0),
    )


@router.patch("/users/{username}/remark", response_model=ModerationActionResponse)
def patch_user_remark(
    username: str,
    body: UserRemarkRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """设置管理台可见的用户备注。"""
    try:
        result = set_user_admin_remark(db, username, body.remark)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="user_remark",
        target_type="user",
        target_id=result["username"],
        detail=result.get("admin_remark") or "(已清空)",
    )
    return ModerationActionResponse(
        username=result["username"],
        message=result.get("admin_remark") or "已清空备注",
    )


@router.post("/users/{username}/unban", response_model=ModerationActionResponse)
def post_unban(
    username: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        result = unban_user(db, username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db, admin=admin, action="unban", target_type="user", target_id=result["username"]
    )
    return ModerationActionResponse(username=result["username"], message="已解封")


@router.get("/online-users", response_model=OnlineUserListResponse)
def get_online_users(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    users = list_online_users(db)
    return OnlineUserListResponse(users=[OnlineUserItem(**u) for u in users])


@router.get(
    "/sessions/{session_id}/annotations",
    response_model=AnnotationListResponse,
)
def get_session_annotations(
    session_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    rows = list_annotations(db, session_id)
    return AnnotationListResponse(items=[_annotation_item(r) for r in rows])


@router.post(
    "/sessions/{session_id}/annotations",
    response_model=AnnotationItem,
)
def post_session_annotation(
    session_id: str,
    body: AnnotationCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        row = create_annotation(
            db,
            admin=admin,
            session_id=session_id,
            content=body.content,
            message_id=body.message_id,
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="annotation_create",
        target_type="session",
        target_id=session_id,
        detail=(body.message_id or "session") + ": " + body.content[:80],
    )
    return _annotation_item(row)


@router.patch("/annotations/{annotation_id}", response_model=AnnotationItem)
def patch_annotation(
    annotation_id: str,
    body: AnnotationUpdateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        row = update_annotation(db, annotation_id, content=body.content, admin=admin)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _annotation_item(row)


@router.delete("/annotations/{annotation_id}", response_model=OkResponse)
def remove_annotation(
    annotation_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    try:
        delete_annotation(db, annotation_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return OkResponse()


@router.post("/users/{username}/notices", response_model=NoticeItem)
def post_user_notice(
    username: str,
    body: NoticeCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        row = create_notice(db, admin=admin, username=username, content=body.content)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="notice_send",
        target_type="user",
        target_id=username,
        detail=body.content[:120],
    )
    return _notice_item(row)


@router.post("/notices/broadcast-online", response_model=BroadcastNoticeResponse)
def post_broadcast_online_notices(
    body: BroadcastNoticeRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """给当前在线的所有非管理员用户群发留言。"""
    try:
        result = create_notices_for_online_users(
            db, admin=admin, content=body.content
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="notice_broadcast_online",
        target_type="online_users",
        target_id=str(result.get("sent", 0)),
        detail=body.content[:120],
    )
    return BroadcastNoticeResponse(
        ok=True,
        sent=result.get("sent", 0),
        online_total=result.get("online_total", 0),
        message=result.get("message") or "",
    )


@router.get("/users/{username}/notices", response_model=NoticeListResponse)
def get_user_notices(
    username: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    try:
        rows = list_notices_for_user(db, username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return NoticeListResponse(items=[_notice_item(r) for r in rows])


@router.get("/notices", response_model=NoticeListResponse)
def get_recent_notices(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    rows = list_recent_notices(db, limit=limit)
    return NoticeListResponse(items=[_notice_item(r) for r in rows])


@router.get("/audit-logs", response_model=AuditLogListResponse)
def get_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    admin_username: str | None = Query(default=None),
    since: str | None = Query(default=None, description="起始时间 YYYY-MM-DD 或 ISO"),
    until: str | None = Query(default=None, description="截止时间 YYYY-MM-DD 或 ISO"),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    rows = list_audit_logs(
        db,
        limit=limit,
        admin_username=admin_username,
        since=since,
        until=until,
    )
    return AuditLogListResponse(
        items=[
            AuditLogItem(
                id=r.id,
                admin_username=r.admin_username,
                action=r.action,
                action_label=action_label(r.action),
                target_type=r.target_type,
                target_id=r.target_id,
                detail=r.detail,
                created_at=format_dt(r.created_at) or "",
            )
            for r in rows
        ]
    )


@router.get("/llm-usage", response_model=LlmUsageSummaryResponse)
def get_llm_usage(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    from app.services.llm_usage import usage_summary

    return LlmUsageSummaryResponse(**usage_summary(db))


@router.post(
    "/users/{username}/hourly-rate-limit",
    response_model=ModerationActionResponse,
)
def post_hourly_rate_limit(
    username: str,
    enabled: bool = Query(..., description="true=开启 60条/小时；false=解除"),
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    from app.services.rate_limit import set_hourly_rate_limit

    try:
        result = set_hourly_rate_limit(db, username, enabled=enabled)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="hourly_rate_limit_enable" if enabled else "hourly_rate_limit_disable",
        target_type="user",
        target_id=result["username"],
        detail="每小时最多 60 条用户消息" if enabled else "已解除限额",
    )
    return ModerationActionResponse(
        username=result["username"],
        message=result["message"],
        hourly_rate_limited=result["hourly_rate_limited"],
    )


@router.get("/suggestions", response_model=SuggestionListResponse)
def get_suggestions(
    limit: int = Query(default=50, ge=1, le=200),
    unread_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    rows = list_suggestions(db, limit=limit, unread_only=unread_only)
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


@router.get("/easter-egg", response_model=EasterEggAllStatsResponse)
def get_easter_egg(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """彩蛋触发统计：原彩蛋 + 请喝咖啡，各含人数、总次数、明细。"""
    data = get_all_easter_egg_stats(db, limit=limit)
    return EasterEggAllStatsResponse(
        eggs=[
            EasterEggStatsResponse(
                kind=egg["kind"],
                kind_label=egg["kind_label"],
                unique_users=egg["unique_users"],
                total_triggers=egg["total_triggers"],
                items=[EasterEggUserItem(**it) for it in egg["items"]],
            )
            for egg in data["eggs"]
        ]
    )


@router.post("/announcements", response_model=AnnouncementPublishResponse)
def post_announcement(
    body: AnnouncementCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """向所有已注册用户发布公告。"""
    try:
        data = publish_announcement(db, admin=admin, content=body.content)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="announcement_publish",
        target_type="announcement",
        target_id=data["id"],
        detail=f"投递 {data['recipient_count']} 人",
    )
    item = AnnouncementItem(**data)
    return AnnouncementPublishResponse(
        announcement=item,
        message=f"已向 {item.recipient_count} 名注册用户发布公告",
    )


@router.get("/announcements", response_model=AnnouncementListResponse)
def get_announcements(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    items = list_announcements(db, limit=limit)
    return AnnouncementListResponse(items=[AnnouncementItem(**it) for it in items])


@router.delete("/announcements/{announcement_id}", response_model=OkResponse)
def remove_announcement(
    announcement_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        delete_announcement(db, announcement_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="announcement_delete",
        target_type="announcement",
        target_id=announcement_id,
        detail=None,
    )
    return OkResponse()


@router.post("/version-notes", response_model=VersionNotePublishResponse)
def post_version_note(
    body: VersionNoteCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """发布版本与已知问题更新说明（不弹窗，仅设置页可查）。"""
    try:
        data = create_version_note(
            db, admin=admin, title=body.title, content=body.content
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="version_note_publish",
        target_type="version_note",
        target_id=data["id"],
        detail=data["title"],
    )
    note = VersionNoteItem(**data)
    return VersionNotePublishResponse(note=note, message="已发布更新说明")


@router.get("/version-notes", response_model=VersionNoteListResponse)
def get_version_notes_admin(
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    items = list_version_notes(db, limit=limit)
    return VersionNoteListResponse(items=[VersionNoteItem(**it) for it in items])


@router.delete("/version-notes/{note_id}", response_model=OkResponse)
def remove_version_note(
    note_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        delete_version_note(db, note_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="version_note_delete",
        target_type="version_note",
        target_id=note_id,
        detail=None,
    )
    return OkResponse()


@router.post("/suggestions/{suggestion_id}/read", response_model=OkResponse)
def post_suggestion_read(
    suggestion_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        row = mark_suggestion_read(db, suggestion_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="suggestion_read",
        target_type="suggestion",
        target_id=suggestion_id,
        detail=row.username,
    )
    return OkResponse()


@router.get("/owner-status", response_model=OwnerStatusListResponse)
def get_owner_status(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """列出有效近况；并清理已过期小事（管理员登录时调用）。"""
    purged = purge_expired_minor_status(db)
    items = [OwnerStatusItem(**status_to_dict(r)) for r in list_active_status(db)]
    return OwnerStatusListResponse(items=items, purged=purged)


@router.post("/owner-status", response_model=OwnerStatusMutationResponse)
def post_owner_status(
    body: OwnerStatusCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        row = create_status(db, kind=body.kind, content=body.content)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="owner_status_create",
        target_type="owner_status",
        target_id=row.id,
        detail=f"{row.kind}:{body.content[:80]}",
    )
    return OwnerStatusMutationResponse(
        item=OwnerStatusItem(**status_to_dict(row)),
        message="已添加近况",
    )


@router.patch("/owner-status/{status_id}", response_model=OwnerStatusMutationResponse)
def patch_owner_status(
    status_id: str,
    body: OwnerStatusUpdateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        row = update_status(
            db, status_id, kind=body.kind, content=body.content
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="owner_status_update",
        target_type="owner_status",
        target_id=status_id,
        detail=None,
    )
    return OwnerStatusMutationResponse(
        item=OwnerStatusItem(**status_to_dict(row)),
        message="已更新近况",
    )


@router.delete("/owner-status/{status_id}", response_model=OkResponse)
def remove_owner_status(
    status_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        delete_status(db, status_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="owner_status_delete",
        target_type="owner_status",
        target_id=status_id,
        detail=None,
    )
    return OkResponse()


@router.post("/users/{username}/clear-content-flag", response_model=ModerationActionResponse)
def post_clear_content_flag(
    username: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        result = clear_content_flag(db, username)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="content_flag_clear",
        target_type="user",
        target_id=username,
        detail=None,
    )
    return ModerationActionResponse(
        ok=True,
        username=result["username"],
        message=result["message"],
    )


@router.get("/invite-codes", response_model=InviteCodeListResponse)
def get_invite_codes(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """列出邀请码（先清理过期无主码）。"""
    purged = purge_expired_unused_invites(db)
    items = [InviteCodeItem(**invite_to_dict(r)) for r in list_invite_codes(db)]
    return InviteCodeListResponse(items=items, purged=purged)


@router.post("/invite-codes", response_model=InviteCodeCreateResponse)
def post_invite_code(
    body: InviteCodeCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """生成邀请码（须验证管理员登录密码）。"""
    if not verify_password(body.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="管理员密码不正确")
    try:
        row = create_invite_code(db, admin=admin)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="invite_code_create",
        target_type="invite_code",
        target_id=row.id,
        detail=row.code,
    )
    return InviteCodeCreateResponse(
        item=InviteCodeItem(**invite_to_dict(row)),
        message="已生成邀请码",
    )


@router.delete("/invite-codes/{invite_id}", response_model=OkResponse)
def remove_invite_code(
    invite_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """仅可删除未绑定的邀请码。"""
    try:
        # 取码用于审计
        from app.models.invite_code import InviteCode

        preview = db.get(InviteCode, invite_id)
        code_preview = preview.code if preview else invite_id
        delete_unused_invite(db, invite_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="invite_code_delete",
        target_type="invite_code",
        target_id=invite_id,
        detail=code_preview,
    )
    return OkResponse()


@router.get("/invite-requests", response_model=InviteRequestListResponse)
def get_invite_requests(
    status: str | None = Query(default="pending"),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """邀请码申请列表。status=pending|approved|rejected|空=全部。"""
    st = (status or "").strip() or None
    if st == "all":
        st = None
    rows = list_admin_invite_requests(db, status=st, limit=limit)
    return InviteRequestListResponse(
        items=[InviteRequestItem(**invite_request_to_dict(r)) for r in rows]
    )


@router.post(
    "/invite-requests/{request_id}/approve",
    response_model=InviteRequestActionResponse,
)
def post_approve_invite_request(
    request_id: str,
    body: InviteRequestApproveRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    if not verify_password(body.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="管理员密码不正确")
    try:
        row = approve_invite_request(db, admin=admin, request_id=request_id)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="invite_request_approve",
        target_type="invite_request",
        target_id=request_id,
        detail=f"用户 {row.username} · 邀请码 {row.invite_code}",
    )
    return InviteRequestActionResponse(
        request=InviteRequestItem(**invite_request_to_dict(row)),
        message=f"已通过，邀请码 {row.invite_code}",
    )


@router.post(
    "/invite-requests/{request_id}/reject",
    response_model=InviteRequestActionResponse,
)
def post_reject_invite_request(
    request_id: str,
    body: InviteRequestRejectRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        row = reject_invite_request(
            db, admin=admin, request_id=request_id, reason=body.reason
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="invite_request_reject",
        target_type="invite_request",
        target_id=request_id,
        detail=(body.reason or "")[:120],
    )
    return InviteRequestActionResponse(
        request=InviteRequestItem(**invite_request_to_dict(row)),
        message="已拒绝该申请",
    )


@router.get("/banner", response_model=BannerResponse)
def get_admin_banner(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    return BannerResponse(**get_banner(db))


@router.patch("/banner", response_model=BannerResponse)
def patch_admin_banner(
    body: BannerUpdateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        data = set_banner(db, content=body.content)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    log_admin_action(
        db,
        admin=admin,
        action="banner_update",
        target_type="site_setting",
        target_id="scroll_banner",
        detail=body.content[:120],
    )
    return BannerResponse(**data)
