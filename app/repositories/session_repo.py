from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ChatMessage, ChatSession
from app.models.user import User
from app.timefmt import format_dt


def get_session(db: Session, session_id: str) -> ChatSession | None:
    return db.get(ChatSession, session_id)


def create_session(
    db: Session,
    user_id: str,
    session_id: str | None = None,
) -> ChatSession:
    now = datetime.now(timezone.utc)
    chat_session = ChatSession(
        id=session_id or str(uuid4()),
        user_id=user_id,
        created_at=now,
        updated_at=now,
    )
    db.add(chat_session)
    db.flush()
    return chat_session


def touch_session(db: Session, chat_session: ChatSession) -> None:
    chat_session.updated_at = datetime.now(timezone.utc)
    db.add(chat_session)


def _session_title(db: Session, session_id: str, custom_title: str | None = None) -> str | None:
    if custom_title and custom_title.strip():
        return custom_title.strip()
    stmt = (
        select(ChatMessage.content)
        .where(
            ChatMessage.session_id == session_id,
            ChatMessage.role == "user",
        )
        .order_by(ChatMessage.created_at.asc())
        .limit(1)
    )
    content = db.scalars(stmt).first()
    if not content:
        return "新对话"
    text = content.strip().replace("\n", " ")
    if len(text) > 28:
        return text[:28] + "…"
    return text or "新对话"


def list_sessions(
    db: Session,
    user_id: str | None = None,
    user_ids: list[str] | None = None,
) -> list[dict]:
    last_message_at = func.max(ChatMessage.created_at).label("last_message_at")
    message_count = func.count(ChatMessage.id).label("message_count")

    stmt = (
        select(
            ChatSession.id.label("session_id"),
            ChatSession.user_id,
            ChatSession.title,
            ChatSession.created_at,
            message_count,
            last_message_at,
        )
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .group_by(
            ChatSession.id,
            ChatSession.user_id,
            ChatSession.title,
            ChatSession.created_at,
        )
        .order_by(func.coalesce(last_message_at, ChatSession.updated_at).desc())
    )
    if user_ids is not None:
        if not user_ids:
            return []
        stmt = stmt.where(ChatSession.user_id.in_(user_ids))
    elif user_id is not None:
        stmt = stmt.where(ChatSession.user_id == user_id)

    rows = db.execute(stmt).all()
    from app.services.session_owner import resolve_usernames_map

    name_map = resolve_usernames_map(db, [row.user_id for row in rows])
    result = []
    for row in rows:
        result.append(
            {
                "session_id": row.session_id,
                "user_id": row.user_id,
                "username": name_map.get(row.user_id or "", row.user_id),
                "message_count": row.message_count,
                "created_at": format_dt(row.created_at),
                "last_message_at": format_dt(row.last_message_at),
                "title": _session_title(db, row.session_id, row.title),
                "custom_title": bool(row.title and str(row.title).strip()),
            }
        )
    return result


def rename_session(db: Session, session_id: str, title: str) -> ChatSession | None:
    chat_session = get_session(db, session_id)
    if chat_session is None:
        return None
    cleaned = (title or "").strip()
    if not cleaned:
        chat_session.title = None
    else:
        chat_session.title = cleaned[:64]
    touch_session(db, chat_session)
    db.add(chat_session)
    return chat_session


def list_user_stats(db: Session) -> list[dict]:
    """按账号 UUID 汇总会话数、消息数、最近活跃；对外用昵称作 username。"""
    last_active = func.max(ChatMessage.created_at).label("last_active_at")
    session_count = func.count(func.distinct(ChatSession.id)).label("session_count")
    message_count = func.count(ChatMessage.id).label("message_count")

    stmt = (
        select(
            ChatSession.user_id.label("account_id"),
            session_count,
            message_count,
            last_active,
        )
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .group_by(ChatSession.user_id)
        .order_by(last_active.desc())
    )
    rows = db.execute(stmt).all()
    account_ids = [row.account_id for row in rows if row.account_id]
    users_by_id = {
        u.id: u
        for u in db.scalars(select(User).where(User.id.in_(account_ids))).all()
    } if account_ids else {}
    # 兼容尚未迁移的昵称归属
    leftover_names = [
        aid for aid in account_ids if aid not in users_by_id and aid != "anonymous"
    ]
    users_by_name = {
        u.username: u
        for u in db.scalars(select(User).where(User.username.in_(leftover_names))).all()
    } if leftover_names else {}

    result = []
    for row in rows:
        aid = row.account_id or "anonymous"
        user = users_by_id.get(aid) or users_by_name.get(aid)
        username = user.username if user is not None else aid
        result.append(
            {
                "username": username,
                "session_count": row.session_count,
                "message_count": row.message_count,
                "last_active_at": format_dt(row.last_active_at),
            }
        )
    return result
