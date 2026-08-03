"""管理员给用户留言。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.notice import AdminNotice
from app.models.user import User
from app.services.auth_service import AuthError, get_user_by_username, user_is_admin


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_notice(
    db: Session, *, admin: User, username: str, content: str
) -> AdminNotice:
    text = (content or "").strip()
    if not text:
        raise AuthError("留言内容不能为空", status_code=400)
    if len(text) > 1000:
        raise AuthError("留言过长（最多 1000 字）", status_code=400)

    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    if user_is_admin(user) and user.id == admin.id:
        raise AuthError("请勿给自己留言", status_code=400)

    row = AdminNotice(
        user_id=user.id,
        username=user.username,
        admin_username=admin.username,
        content=text,
        created_at=_utcnow(),
        read_at=None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def create_notices_for_online_users(
    db: Session, *, admin: User, content: str
) -> dict:
    """给当前在线的非管理员用户群发留言（不含管理员自己）。"""
    from app.services.admin_moderation import list_online_users

    text = (content or "").strip()
    if not text:
        raise AuthError("留言内容不能为空", status_code=400)
    if len(text) > 1000:
        raise AuthError("留言过长（最多 1000 字）", status_code=400)

    online = list_online_users(db)
    sent = 0
    skipped_admin = 0
    now = _utcnow()
    for item in online:
        username = item.get("username") or ""
        user = get_user_by_username(db, username)
        if user is None:
            continue
        if user_is_admin(user):
            skipped_admin += 1
            continue
        if user.id == admin.id:
            continue
        db.add(
            AdminNotice(
                user_id=user.id,
                username=user.username,
                admin_username=admin.username,
                content=text,
                created_at=now,
                read_at=None,
            )
        )
        sent += 1
    db.commit()
    return {
        "ok": True,
        "sent": sent,
        "online_total": len(online),
        "skipped_admin": skipped_admin,
        "message": f"已向 {sent} 位在线用户发送留言",
    }


def list_unread_notices(db: Session, user: User) -> list[AdminNotice]:
    return list(
        db.scalars(
            select(AdminNotice)
            .where(
                AdminNotice.user_id == user.id,
                AdminNotice.read_at.is_(None),
            )
            .order_by(AdminNotice.created_at.asc())
        ).all()
    )


def ack_notice(db: Session, user: User, notice_id: str) -> AdminNotice:
    row = db.get(AdminNotice, notice_id)
    if row is None or row.user_id != user.id:
        raise AuthError("留言不存在", status_code=404)
    if row.read_at is None:
        row.read_at = _utcnow()
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def list_notices_for_user(db: Session, username: str, *, limit: int = 30) -> list[AdminNotice]:
    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    return list(
        db.scalars(
            select(AdminNotice)
            .where(AdminNotice.user_id == user.id)
            .order_by(AdminNotice.created_at.desc())
            .limit(limit)
        ).all()
    )


def list_notice_history_for_user(db: Session, user: User, *, limit: int = 50) -> list[AdminNotice]:
    return list(
        db.scalars(
            select(AdminNotice)
            .where(AdminNotice.user_id == user.id)
            .order_by(AdminNotice.created_at.desc())
            .limit(limit)
        ).all()
    )


def list_recent_notices(db: Session, *, limit: int = 50) -> list[AdminNotice]:
    return list(
        db.scalars(
            select(AdminNotice)
            .order_by(AdminNotice.created_at.desc())
            .limit(limit)
        ).all()
    )
