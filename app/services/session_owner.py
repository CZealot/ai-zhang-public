"""会话归属：ChatSession.user_id 存账号内部 UUID。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.session import ChatSession
from app.models.user import User


def is_session_owner(chat_session: ChatSession, user: User) -> bool:
    return (chat_session.user_id or "") == (user.id or "")


def usernames_to_account_ids(db: Session, names: list[str]) -> list[str]:
    """昵称列表 → 账号 UUID 列表（保持可过滤空结果）。"""
    cleaned = [n.strip() for n in names if (n or "").strip()]
    if not cleaned:
        return []
    users = list(db.scalars(select(User).where(User.username.in_(cleaned))).all())
    return [u.id for u in users]


def resolve_username(db: Session, account_key: str | None) -> str:
    """UUID 或遗留昵称 → 展示用昵称。"""
    key = (account_key or "").strip()
    if not key or key == "anonymous":
        return key or "anonymous"
    user = db.get(User, key)
    if user is not None:
        return user.username
    user = db.scalars(select(User).where(User.username == key)).first()
    if user is not None:
        return user.username
    return key


def resolve_usernames_map(db: Session, account_keys: list[str]) -> dict[str, str]:
    """批量：会话上的 user_id → 昵称。"""
    keys = sorted({(k or "").strip() for k in account_keys if (k or "").strip()})
    if not keys:
        return {}
    out: dict[str, str] = {}
    by_id = {
        u.id: u.username
        for u in db.scalars(select(User).where(User.id.in_(keys))).all()
    }
    missing = [k for k in keys if k not in by_id]
    by_name: dict[str, str] = {}
    if missing:
        for u in db.scalars(select(User).where(User.username.in_(missing))).all():
            by_name[u.username] = u.username
    for k in keys:
        if k in by_id:
            out[k] = by_id[k]
        elif k in by_name:
            out[k] = by_name[k]
        else:
            out[k] = k
    return out
