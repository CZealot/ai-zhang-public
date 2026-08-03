from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChatMessage
from app.timefmt import format_dt


def add_message(
    db: Session,
    session_id: str,
    role: str,
    content: str,
    *,
    source: str | None = None,
    message_id: str | None = None,
    **extra,
) -> ChatMessage:
    extra = dict(extra)
    extra.pop("message_id", None)
    metadata = extra if extra else None
    message = ChatMessage(
        id=message_id or str(uuid4()),
        session_id=session_id,
        role=role,
        content=content,
        source=source,
        message_metadata=metadata,
        created_at=datetime.now(timezone.utc),
    )
    db.add(message)
    db.flush()
    return message


def get_messages(db: Session, session_id: str) -> list[ChatMessage]:
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc())
    )
    return list(db.scalars(stmt).all())


def delete_messages_by_ids(
    db: Session,
    *,
    session_id: str,
    message_ids: list[str],
) -> int:
    """删除指定会话中的消息，并清理相关反馈。"""
    ids = [mid for mid in message_ids if mid]
    if not ids:
        return 0
    from app.models.feedback import MessageFeedback

    db.query(MessageFeedback).filter(MessageFeedback.message_id.in_(ids)).delete(
        synchronize_session=False
    )
    rows = list(
        db.scalars(
            select(ChatMessage).where(
                ChatMessage.session_id == session_id,
                ChatMessage.id.in_(ids),
            )
        ).all()
    )
    for row in rows:
        db.delete(row)
    db.flush()
    return len(rows)


def search_messages(
    db: Session,
    *,
    query: str,
    user_id: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """按关键词搜索消息内容；user_id 非空时仅搜该用户会话。"""
    from app.models.session import ChatSession

    q = (query or "").strip()
    if not q:
        return []
    like = f"%{q}%"
    stmt = (
        select(ChatMessage, ChatSession)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(ChatMessage.content.like(like))
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
    )
    if user_id:
        stmt = stmt.where(ChatSession.user_id == user_id)
    rows = db.execute(stmt).all()
    from app.services.session_owner import resolve_usernames_map

    name_map = resolve_usernames_map(db, [sess.user_id for _, sess in rows])
    results = []
    for msg, sess in rows:
        content = msg.content or ""
        preview = content if len(content) <= 160 else content[:157] + "..."
        results.append(
            {
                "message_id": msg.id,
                "session_id": msg.session_id,
                "user_id": sess.user_id,
                "username": name_map.get(sess.user_id or "", sess.user_id),
                "role": msg.role,
                "content_preview": preview,
                "created_at": format_dt(msg.created_at),
                "session_title": sess.title,
            }
        )
    return results
