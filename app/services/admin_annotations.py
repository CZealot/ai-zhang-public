"""管理员会话 / 消息批注。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.annotation import AdminAnnotation
from app.models.message import ChatMessage
from app.models.session import ChatSession
from app.models.user import User
from app.services.auth_service import AuthError


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def list_annotations(db: Session, session_id: str) -> list[AdminAnnotation]:
    return list(
        db.scalars(
            select(AdminAnnotation)
            .where(AdminAnnotation.session_id == session_id)
            .order_by(AdminAnnotation.created_at.asc())
        ).all()
    )


def create_annotation(
    db: Session,
    *,
    admin: User,
    session_id: str,
    content: str,
    message_id: str | None = None,
) -> AdminAnnotation:
    text = (content or "").strip()
    if not text:
        raise AuthError("批注内容不能为空", status_code=400)
    if len(text) > 2000:
        raise AuthError("批注过长（最多 2000 字）", status_code=400)

    session = db.get(ChatSession, session_id)
    if session is None:
        raise AuthError("会话不存在", status_code=404)

    if message_id:
        msg = db.get(ChatMessage, message_id)
        if msg is None or msg.session_id != session_id:
            raise AuthError("消息不存在或不属于该会话", status_code=404)

    now = _utcnow()
    row = AdminAnnotation(
        session_id=session_id,
        message_id=message_id or None,
        admin_user_id=admin.id,
        admin_username=admin.username,
        content=text,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_annotation(
    db: Session, annotation_id: str, *, content: str, admin: User
) -> AdminAnnotation:
    row = db.get(AdminAnnotation, annotation_id)
    if row is None:
        raise AuthError("批注不存在", status_code=404)
    text = (content or "").strip()
    if not text:
        raise AuthError("批注内容不能为空", status_code=400)
    if len(text) > 2000:
        raise AuthError("批注过长（最多 2000 字）", status_code=400)
    row.content = text
    row.updated_at = _utcnow()
    row.admin_user_id = admin.id
    row.admin_username = admin.username
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def delete_annotation(db: Session, annotation_id: str) -> None:
    row = db.get(AdminAnnotation, annotation_id)
    if row is None:
        raise AuthError("批注不存在", status_code=404)
    db.delete(row)
    db.commit()
