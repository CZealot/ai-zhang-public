from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.feedback import MessageFeedback
from app.models.message import ChatMessage


def upsert_feedback(
    db: Session,
    *,
    session_id: str,
    message_id: str,
    rating: str,
    reason: str | None = None,
    comment: str | None = None,
) -> MessageFeedback:
    existing = (
        db.query(MessageFeedback)
        .filter(MessageFeedback.message_id == message_id)
        .one_or_none()
    )
    now = datetime.now(timezone.utc)
    if existing is None:
        row = MessageFeedback(
            session_id=session_id,
            message_id=message_id,
            rating=rating,
            reason=reason,
            comment=comment,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        return row

    existing.session_id = session_id
    existing.rating = rating
    existing.reason = reason
    existing.comment = comment
    existing.updated_at = now
    return existing


def get_message_in_session(
    db: Session, session_id: str, message_id: str
) -> ChatMessage | None:
    return (
        db.query(ChatMessage)
        .filter(
            ChatMessage.id == message_id,
            ChatMessage.session_id == session_id,
        )
        .one_or_none()
    )


def list_feedback_by_session(db: Session, session_id: str) -> list[MessageFeedback]:
    return (
        db.query(MessageFeedback)
        .filter(MessageFeedback.session_id == session_id)
        .order_by(MessageFeedback.updated_at.asc())
        .all()
    )


def feedback_ratings_by_session(db: Session, session_id: str) -> dict[str, str]:
    return {
        row.message_id: row.rating
        for row in list_feedback_by_session(db, session_id)
    }


def list_recent_feedback(db: Session, *, limit: int = 50) -> list[MessageFeedback]:
    return (
        db.query(MessageFeedback)
        .order_by(MessageFeedback.updated_at.desc())
        .limit(limit)
        .all()
    )


def feedback_global_counts(db: Session) -> dict[str, int]:
    rows = db.query(MessageFeedback).all()
    up = sum(1 for r in rows if r.rating == "up")
    down = sum(1 for r in rows if r.rating == "down")
    return {"up_count": up, "down_count": down, "total": len(rows)}


def delete_feedback(db: Session, *, message_id: str) -> bool:
    existing = (
        db.query(MessageFeedback)
        .filter(MessageFeedback.message_id == message_id)
        .one_or_none()
    )
    if existing is None:
        return False
    db.delete(existing)
    return True
