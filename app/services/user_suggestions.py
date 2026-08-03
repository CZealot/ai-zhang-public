"""用户向管理员反馈建议。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.suggestion import UserSuggestion
from app.models.user import User
from app.services.auth_service import AuthError


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_suggestion(db: Session, *, user: User, content: str) -> UserSuggestion:
    text = (content or "").strip()
    if not text:
        raise AuthError("反馈内容不能为空", status_code=400)
    if len(text) > 2000:
        raise AuthError("反馈过长（最多 2000 字）", status_code=400)
    row = UserSuggestion(
        user_id=user.id,
        username=user.username,
        content=text,
        created_at=_utcnow(),
        read_at=None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_suggestions(
    db: Session, *, limit: int = 50, unread_only: bool = False
) -> list[UserSuggestion]:
    stmt = select(UserSuggestion).order_by(UserSuggestion.created_at.desc()).limit(limit)
    if unread_only:
        stmt = stmt.where(UserSuggestion.read_at.is_(None))
    return list(db.scalars(stmt).all())


def mark_suggestion_read(db: Session, suggestion_id: str) -> UserSuggestion:
    row = db.get(UserSuggestion, suggestion_id)
    if row is None:
        raise AuthError("反馈不存在", status_code=404)
    if row.read_at is None:
        row.read_at = _utcnow()
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def list_my_suggestions(db: Session, user: User, *, limit: int = 30) -> list[UserSuggestion]:
    return list(
        db.scalars(
            select(UserSuggestion)
            .where(UserSuggestion.user_id == user.id)
            .order_by(UserSuggestion.created_at.desc())
            .limit(limit)
        ).all()
    )
