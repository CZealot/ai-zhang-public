from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.converters import to_history_messages
from app.dependencies import get_current_admin, get_db, get_formal_user
from app.models.user import User
from app.repositories.feedback_repo import (
    feedback_global_counts,
    list_feedback_by_session,
    list_recent_feedback,
)
from app.repositories.message_repo import search_messages
from app.repositories.session_repo import get_session as get_chat_session
from app.repositories.session_repo import list_user_stats
from app.repositories.session_repo import rename_session as repo_rename_session
from app.schemas import (
    AchievementUnlockedItem,
    DeleteSessionResponse,
    DeleteUserResponse,
    FeedbackGlobalItem,
    FeedbackGlobalStatsResponse,
    SearchHit,
    SearchResponse,
    SessionExportTextResponse,
    SessionFeedbackItem,
    SessionFeedbackResponse,
    SessionHistoryResponse,
    SessionListResponse,
    SessionRenameRequest,
    SessionRenameResponse,
    SessionSaveHistoryResponse,
    SessionSummary,
    UserListResponse,
    UserSummary,
)
from app.services.achievements import deliver_unlocks, unlock_many
from app.services.admin_cleanup import CleanupError, delete_session, delete_user_by_username
from app.services.auth_service import user_is_admin
from app.services.history import get_history, list_sessions
from app.services.session_export import build_session_export_text, save_session_history_file
from app.models.message import ChatMessage
from app.timefmt import format_dt

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("/mine", response_model=SessionListResponse)
def get_my_sessions(
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """当前登录用户的会话列表（用于恢复历史聊天窗口）。"""
    return SessionListResponse(
        sessions=[
            SessionSummary(**s) for s in list_sessions(db, user_id=user.id)
        ]
    )


@router.get("/search", response_model=SearchResponse)
def search_session_messages(
    q: str = Query(..., min_length=1, max_length=100, description="关键词"),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """搜索历史消息。普通用户仅搜自己的；管理员可搜全部。"""
    scope_user = None if user_is_admin(user) else user.id
    items = search_messages(db, query=q, user_id=scope_user, limit=limit)
    return SearchResponse(
        query=q.strip(),
        total=len(items),
        items=[SearchHit(**it) for it in items],
    )


@router.get("/users", response_model=UserListResponse)
def get_users_summary(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """管理台：注册用户 + 会话汇总（含封禁/在线等状态）。"""
    from sqlalchemy import select

    from app.services.admin_moderation import enrich_user_admin_row

    stats_by_name = {u["username"]: u for u in list_user_stats(db)}
    usernames = set(stats_by_name.keys())
    for row in db.scalars(select(User)).all():
        usernames.add(row.username)

    users = []
    for name in usernames:
        base = stats_by_name.get(
            name,
            {
                "username": name,
                "session_count": 0,
                "message_count": 0,
                "last_active_at": None,
            },
        )
        users.append(UserSummary(**enrich_user_admin_row(db, name, base)))

    online = [u for u in users if u.is_online]
    offline = sorted(
        [u for u in users if not u.is_online],
        key=lambda u: u.last_active_at or "",
        reverse=True,
    )
    return UserListResponse(users=online + offline)


@router.get("/feedback/stats", response_model=FeedbackGlobalStatsResponse)
def get_feedback_stats(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
    limit: int = Query(default=50, ge=1, le=200),
):
    """管理台：全站点赞/点踩统计与最近评价。"""
    counts = feedback_global_counts(db)
    rows = list_recent_feedback(db, limit=limit)
    items: list[FeedbackGlobalItem] = []
    for row in rows:
        msg = db.get(ChatMessage, row.message_id)
        content = (msg.content if msg else "") or ""
        preview = content if len(content) <= 120 else content[:117] + "..."
        sess = get_chat_session(db, row.session_id)
        from app.services.session_owner import resolve_username

        display_user = (
            resolve_username(db, sess.user_id) if sess is not None else None
        )
        items.append(
            FeedbackGlobalItem(
                feedback_id=row.id,
                session_id=row.session_id,
                message_id=row.message_id,
                user_id=display_user,
                rating=row.rating,  # type: ignore[arg-type]
                updated_at=format_dt(row.updated_at) or "",
                content_preview=preview or None,
            )
        )
    return FeedbackGlobalStatsResponse(
        up_count=counts["up_count"],
        down_count=counts["down_count"],
        total=counts["total"],
        items=items,
    )


@router.delete("/users/{username}", response_model=DeleteUserResponse)
def remove_user(
    username: str,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    """管理台：删除用户账号及其全部会话/消息/令牌。"""
    if username.strip() == admin.username:
        raise HTTPException(status_code=400, detail="不能删除当前登录的管理员账号")
    try:
        result = delete_user_by_username(db, username)
    except CleanupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return DeleteUserResponse(**result)


@router.get("", response_model=SessionListResponse)
def get_all_sessions(
    user_id: str | None = Query(default=None, description="按用户昵称精确过滤"),
    user_q: str | None = Query(
        default=None, description="按昵称、用户ID或管理备注模糊过滤"
    ),
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """列出会话（管理台，需管理员）。可按昵称或备注过滤。"""
    from app.services.admin_moderation import find_usernames_by_filter
    from app.services.auth_service import get_user_by_username
    from app.services.session_owner import usernames_to_account_ids

    q = (user_q or "").strip()
    exact = (user_id or "").strip()
    if q:
        names = find_usernames_by_filter(db, q)
        account_ids = usernames_to_account_ids(db, names)
        return SessionListResponse(
            sessions=[
                SessionSummary(**s) for s in list_sessions(db, user_ids=account_ids)
            ]
        )
    if exact:
        user = get_user_by_username(db, exact)
        account_key = user.id if user is not None else exact
        return SessionListResponse(
            sessions=[
                SessionSummary(**s) for s in list_sessions(db, user_id=account_key)
            ]
        )
    return SessionListResponse(
        sessions=[SessionSummary(**s) for s in list_sessions(db)]
    )


@router.get("/{session_id}/history", response_model=SessionHistoryResponse)
def get_session_history(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """获取会话历史。本人可看自己的；管理员可看全部。"""
    from app.services.session_owner import is_session_owner, resolve_username

    chat_session = get_chat_session(db, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if not is_session_owner(chat_session, user) and not user_is_admin(user):
        raise HTTPException(status_code=403, detail="无权访问该会话")

    records = get_history(db, session_id)
    if records is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return SessionHistoryResponse(
        session_id=session_id,
        user_id=resolve_username(db, chat_session.user_id),
        messages=to_history_messages(records),
    )


@router.get("/{session_id}/feedback", response_model=SessionFeedbackResponse)
def get_session_feedback(
    session_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """本会话有用/无用反馈汇总（管理员）。"""
    records = get_history(db, session_id)
    if records is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    assistant_msgs = {r["message_id"]: r for r in records if r.get("role") == "assistant"}
    feedback_rows = list_feedback_by_session(db, session_id)
    rated_ids = {row.message_id for row in feedback_rows}

    items: list[SessionFeedbackItem] = []
    up_count = 0
    down_count = 0
    for row in feedback_rows:
        if row.rating == "up":
            up_count += 1
        elif row.rating == "down":
            down_count += 1
        msg = assistant_msgs.get(row.message_id) or {}
        content = msg.get("content") or ""
        preview = content if len(content) <= 120 else content[:117] + "..."
        items.append(
            SessionFeedbackItem(
                feedback_id=row.id,
                message_id=row.message_id,
                rating=row.rating,  # type: ignore[arg-type]
                reason=row.reason,
                comment=row.comment,
                updated_at=format_dt(row.updated_at) or "",
                content_preview=preview or None,
                source=msg.get("source"),
            )
        )

    unmarked = sum(1 for mid in assistant_msgs if mid not in rated_ids)

    return SessionFeedbackResponse(
        session_id=session_id,
        up_count=up_count,
        down_count=down_count,
        unmarked_assistant_count=unmarked,
        items=items,
    )


@router.post(
    "/{session_id}/save-history",
    response_model=SessionSaveHistoryResponse,
)
def save_session_history(
    session_id: str,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_current_admin),
):
    """将当前会话写入 tests/test_session_history/session-{id}.json。"""
    try:
        result = save_session_history_file(db, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="会话不存在") from None
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"保存失败: {exc}") from exc

    summary = result["feedback_summary"]
    return SessionSaveHistoryResponse(
        ok=True,
        session_id=result["session_id"],
        user_id=result["user_id"],
        relative_path=result["relative_path"],
        overwritten=result["overwritten"],
        message_count=result["message_count"],
        saved_at=result["saved_at"],
        up_count=summary["up_count"],
        down_count=summary["down_count"],
        unmarked_assistant_count=summary["unmarked_assistant_count"],
    )


@router.get(
    "/{session_id}/export",
    response_model=SessionExportTextResponse,
)
def export_session_text(
    session_id: str,
    format: str = Query(default="markdown", pattern="^(markdown|txt|json)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """导出会话为 Markdown / 纯文本 / JSON（本人或管理员）。"""
    from app.services.session_owner import is_session_owner

    chat_session = get_chat_session(db, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if not is_session_owner(chat_session, user) and not user_is_admin(user):
        raise HTTPException(status_code=403, detail="无权导出该会话")

    if format == "json":
        from app.services.session_export import build_session_export_payload
        import json

        payload = build_session_export_payload(db, session_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        ext = "json"
    else:
        content = build_session_export_text(db, session_id, fmt=format)
        if content is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        ext = "md" if format == "markdown" else "txt"

    unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["export_session"]))
    return SessionExportTextResponse(
        session_id=session_id,
        format=format,
        filename=f"session-{session_id}.{ext}",
        content=content,
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked],
    )


@router.patch("/{session_id}/title", response_model=SessionRenameResponse)
def rename_my_session(
    session_id: str,
    body: SessionRenameRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """用户重命名自己的会话。"""
    from app.services.session_owner import is_session_owner

    chat_session = get_chat_session(db, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if not is_session_owner(chat_session, user) and not user_is_admin(user):
        raise HTTPException(status_code=403, detail="无权修改该会话")
    updated = repo_rename_session(db, session_id, body.title)
    if updated is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    db.commit()
    title = updated.title.strip() if updated.title and updated.title.strip() else None
    if title is None:
        # 回落到列表标题逻辑
        from app.repositories.session_repo import _session_title

        display = _session_title(db, session_id, None)
    else:
        display = title
    unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["rename_title"]))
    return SessionRenameResponse(
        session_id=session_id,
        title=display,
        custom_title=bool(title),
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked],
    )


@router.delete("/{session_id}", response_model=DeleteSessionResponse)
def remove_session(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """删除会话：本人可删自己的；管理员可删任意。"""
    from app.services.session_owner import is_session_owner

    chat_session = get_chat_session(db, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    is_owner = is_session_owner(chat_session, user)
    if not is_owner and not user_is_admin(user):
        raise HTTPException(status_code=403, detail="无权删除该会话")
    try:
        result = delete_session(db, session_id)
    except CleanupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    unlocked: list = []
    if is_owner:
        unlocked = deliver_unlocks(db, user, unlock_many(db, user, ["delete_session"]))
    return DeleteSessionResponse(
        **result,
        unlocked_achievements=[AchievementUnlockedItem(**it) for it in unlocked],
    )
