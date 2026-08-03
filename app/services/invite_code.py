"""邀请码生成、绑定、过期清理与错误作废。"""

from __future__ import annotations

import secrets
import string
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.invite_code import InviteCode, InviteFailTracker
from app.models.user import User
from app.services.auth_service import AuthError
from app.timefmt import format_dt

CODE_LENGTH = 8
CODE_ALPHABET = string.ascii_uppercase + string.digits  # 不分大小写，统一大写
UNUSED_TTL = timedelta(hours=24)
FAIL_LIMIT = 5

MSG_NEED_INVITE = "请填写邀请码。如需邀请码，请自行联系管理员获取。"
MSG_BAD_INVITE = "邀请码无效或已被使用，请联系管理员获取邀请码。"
MSG_VOIDED = "邀请码错误次数过多，该邀请码已作废。请联系管理员重新获取新的邀请码。"
MSG_SESSION_NEED_INVITE = (
    "你的账号尚未完成邀请码验证，请重新登录并填写邀请码。"
    "如需邀请码，请自行联系管理员获取。"
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_invite_code(raw: str | None) -> str:
    return (raw or "").strip().upper()


def purge_expired_unused_invites(db: Session) -> int:
    """删除超过 24 小时仍未绑定的邀请码。"""
    cutoff = _utcnow() - UNUSED_TTL
    result = db.execute(
        delete(InviteCode).where(
            InviteCode.bound_user_id.is_(None),
            InviteCode.created_at < cutoff,
        )
    )
    db.commit()
    return int(result.rowcount or 0)


def _generate_unique_code(db: Session) -> str:
    existing = set(db.scalars(select(InviteCode.code)).all())
    for _ in range(64):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if code not in existing:
            return code
    raise AuthError("邀请码生成失败，请重试", status_code=500)


def create_invite_code(db: Session, *, admin: User) -> InviteCode:
    purge_expired_unused_invites(db)
    now = _utcnow()
    row = InviteCode(
        code=_generate_unique_code(db),
        created_at=now,
        created_by=admin.username,
        bound_user_id=None,
        bound_username=None,
        bound_at=None,
        fail_count=0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_invite_codes(db: Session) -> list[InviteCode]:
    purge_expired_unused_invites(db)
    return list(
        db.scalars(
            select(InviteCode).order_by(InviteCode.created_at.desc())
        ).all()
    )


def delete_unused_invite(db: Session, invite_id: str) -> None:
    row = db.get(InviteCode, invite_id)
    if row is None:
        raise AuthError("邀请码不存在", status_code=404)
    if row.bound_user_id:
        raise AuthError("已绑定的邀请码不能删除", status_code=400)
    db.delete(row)
    db.commit()


def invite_to_dict(row: InviteCode) -> dict:
    unused = row.bound_user_id is None
    expires = None
    if unused and row.created_at is not None:
        created = row.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        expires = format_dt(created + UNUSED_TTL)
    return {
        "id": row.id,
        "code": row.code,
        "created_at": format_dt(row.created_at) or "",
        "created_by": row.created_by,
        "bound": not unused,
        "bound_username": row.bound_username,
        "bound_at": format_dt(row.bound_at),
        "expires_at": expires,
        "fail_count": int(row.fail_count or 0),
    }


def _tracker_key(username: str) -> str:
    return f"u:{(username or '').strip().lower()}"


def _reset_fail_tracker(db: Session, username: str) -> None:
    key = _tracker_key(username)
    row = db.get(InviteFailTracker, key)
    if row is not None:
        db.delete(row)
        db.commit()


def _void_invite_by_code(db: Session, code: str) -> bool:
    row = db.scalars(select(InviteCode).where(InviteCode.code == code)).first()
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def _record_invite_failure(
    db: Session, *, username: str, code: str
) -> str:
    """记录一次错误，必要时作废邀请码；返回对外文案。"""
    now = _utcnow()
    key = _tracker_key(username)
    tracker = db.get(InviteFailTracker, key)
    if tracker is None:
        tracker = InviteFailTracker(
            key=key, fail_count=0, last_code=None, updated_at=now
        )
        db.add(tracker)

    updated = tracker.updated_at
    if updated is not None and updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    if updated is not None and (now - updated) > timedelta(hours=1):
        tracker.fail_count = 0

    tracker.fail_count = int(tracker.fail_count or 0) + 1
    tracker.last_code = code or None
    tracker.updated_at = now
    db.add(tracker)

    code_fail = 0
    if code:
        target = db.scalars(
            select(InviteCode).where(InviteCode.code == code)
        ).first()
        if target is not None:
            target.fail_count = int(target.fail_count or 0) + 1
            code_fail = target.fail_count
            db.add(target)

    user_fail = int(tracker.fail_count or 0)
    db.commit()

    should_void = (user_fail >= FAIL_LIMIT or code_fail >= FAIL_LIMIT) and bool(code)
    if should_void:
        voided = _void_invite_by_code(db, code)
        _reset_fail_tracker(db, username)
        if voided or user_fail >= FAIL_LIMIT:
            return MSG_VOIDED

    if user_fail >= FAIL_LIMIT:
        _reset_fail_tracker(db, username)
        return MSG_VOIDED

    return MSG_BAD_INVITE


def consume_invite_for_user(
    db: Session, *, user: User, invite_code: str | None, username_for_tracker: str
) -> None:
    """
    将未使用的邀请码绑定到用户。
    空码 / 无效码抛 AuthError；成功后标记 user.invite_verified。
    """
    code = normalize_invite_code(invite_code)
    if not code:
        raise AuthError(MSG_NEED_INVITE, status_code=400)

    purge_expired_unused_invites(db)

    row = db.scalars(select(InviteCode).where(InviteCode.code == code)).first()
    if row is None or row.bound_user_id:
        msg = _record_invite_failure(
            db, username=username_for_tracker, code=code
        )
        raise AuthError(msg, status_code=400)

    now = _utcnow()
    row.bound_user_id = user.id
    row.bound_username = user.username
    row.bound_at = now
    row.fail_count = 0
    db.add(row)

    user.invite_verified = True
    user.invite_code = row.code
    db.add(user)
    db.commit()
    _reset_fail_tracker(db, username_for_tracker)

    from app.services.public_id import assign_public_id

    assign_public_id(db, user, commit=True)


def user_needs_invite(user: User) -> bool:
    """管理员与已验证用户不再需要邀请码。"""
    if bool(getattr(user, "is_admin", False)):
        return False
    return not bool(getattr(user, "invite_verified", False))


def delete_invite_for_user(db: Session, user: User) -> int:
    """删除用户时一并删除其绑定邀请码（不单独 commit）。"""
    count = 0
    if user.id:
        result = db.execute(
            delete(InviteCode).where(InviteCode.bound_user_id == user.id)
        )
        count += int(result.rowcount or 0)
    code = getattr(user, "invite_code", None)
    if code:
        result = db.execute(delete(InviteCode).where(InviteCode.code == code))
        count += int(result.rowcount or 0)
    return count
