"""单用户每小时消息限额。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.message import ChatMessage
from app.models.session import ChatSession
from app.models.user import User
from app.services.auth_service import AuthError, get_user_by_username, user_is_admin

HOURLY_LIMIT = 60
MSG_RATE_LIMITED = "你被开启了发言限额，每小时最多 60 条。请稍后再试。"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def count_user_messages_last_hour(db: Session, account_id: str) -> int:
    since = _utcnow() - timedelta(hours=1)
    n = db.scalar(
        select(func.count(ChatMessage.id))
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(
            ChatSession.user_id == account_id,
            ChatMessage.role == "user",
            ChatMessage.created_at >= since,
        )
    )
    return int(n or 0)


def ensure_hourly_rate_allowed(db: Session, user: User) -> None:
    if user_is_admin(user):
        return
    if not bool(getattr(user, "hourly_rate_limited", False)):
        return
    used = count_user_messages_last_hour(db, user.id)
    if used >= HOURLY_LIMIT:
        raise AuthError(MSG_RATE_LIMITED, status_code=429)


def set_hourly_rate_limit(db: Session, username: str, *, enabled: bool) -> dict:
    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    if user_is_admin(user):
        raise AuthError("不能对管理员开启限额", status_code=400)
    user.hourly_rate_limited = bool(enabled)
    db.add(user)
    db.commit()
    return {
        "ok": True,
        "username": user.username,
        "hourly_rate_limited": bool(user.hourly_rate_limited),
        "message": "已开启每小时 60 条限额" if enabled else "已解除发言限额",
    }
