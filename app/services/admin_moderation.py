"""管理员操作：重置密码审批、强制下线、封禁、在线状态。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.user import AuthToken, PasswordResetRequest, User
from app.services.auth_service import AuthError, get_user_by_username, user_is_admin
from app.services.security import hash_password
from app.timefmt import format_dt

DEFAULT_RESET_PASSWORD = "123456"
FORCE_OFFLINE_MINUTES = 5
ONLINE_WINDOW_SECONDS = 120

MSG_BANNED = "你被封号了！"
MSG_FORCE_OFFLINE = "你聊的太多了！去休息五分钟再来吧！"
MSG_DETENTION = "管理员发现你的话题有问题！他决定关你十五分钟禁闭！"
MSG_GLITCH = "你触发了隐藏的bug，管理员正在和bug鏖战，过会再来吧"
BLOCK_REASON_FORCE_OFFLINE = "force_offline"
BLOCK_REASON_DETENTION = "detention"
BLOCK_REASON_GLITCH = "glitch"
GLITCH_BAN_MINUTES = 3
MSG_FORGOT_PASSWORD = (
    "已为你通知管理员，请等待管理员重置您的密码"
    "（重置后密码为123456，请在登录后及时修改密码，并对勤劳的管理员表示感谢）。"
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def revoke_user_tokens(db: Session, user_id: str) -> int:
    result = db.execute(delete(AuthToken).where(AuthToken.user_id == user_id))
    return result.rowcount or 0


def ensure_user_login_allowed(user: User) -> None:
    """登录或鉴权时检查封禁 / 强制下线冷却。"""
    if bool(getattr(user, "is_banned", False)):
        raise AuthError(MSG_BANNED, status_code=403)
    blocked_until = getattr(user, "login_blocked_until", None)
    if blocked_until is not None:
        until = blocked_until
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        if until > _utcnow():
            reason = getattr(user, "login_block_reason", None) or ""
            if reason == BLOCK_REASON_DETENTION:
                raise AuthError(MSG_DETENTION, status_code=403)
            if reason == BLOCK_REASON_GLITCH:
                raise AuthError(MSG_GLITCH, status_code=403)
            raise AuthError(MSG_FORCE_OFFLINE, status_code=403)


def create_password_reset_request(db: Session, username: str) -> dict:
    """创建重置请求。无论用户是否存在，对外文案一致。可用昵称或用户ID。"""
    from app.services.public_id import get_user_by_public_id, normalize_public_id
    from app.services.username_rules import normalize_username

    raw = (username or "").strip()
    if not raw:
        raise AuthError("请输入用户ID或昵称")

    user = None
    pid = normalize_public_id(raw)
    if pid:
        user = get_user_by_public_id(db, pid)
    if user is None:
        name = normalize_username(raw)
        if name:
            user = get_user_by_username(db, name)

    if user is not None and not user_is_admin(user):
        existing = db.scalars(
            select(PasswordResetRequest).where(
                PasswordResetRequest.user_id == user.id,
                PasswordResetRequest.status == "pending",
            )
        ).first()
        if existing is None:
            row = PasswordResetRequest(
                user_id=user.id,
                username=user.username,
                status="pending",
                created_at=_utcnow(),
            )
            db.add(row)
            db.commit()
    return {"ok": True, "message": MSG_FORGOT_PASSWORD}


def list_password_reset_requests(
    db: Session, *, status: str | None = "pending"
) -> list[PasswordResetRequest]:
    stmt = select(PasswordResetRequest).order_by(PasswordResetRequest.created_at.desc())
    if status:
        stmt = stmt.where(PasswordResetRequest.status == status)
    return list(db.scalars(stmt).all())


def approve_password_reset(db: Session, request_id: str) -> dict:
    row = db.get(PasswordResetRequest, request_id)
    if row is None:
        raise AuthError("重置请求不存在", status_code=404)
    if row.status != "pending":
        raise AuthError("该请求已处理", status_code=400)
    user = db.get(User, row.user_id)
    if user is None:
        row.status = "rejected"
        row.resolved_at = _utcnow()
        db.add(row)
        db.commit()
        raise AuthError("用户不存在", status_code=404)

    user.password_hash = hash_password(DEFAULT_RESET_PASSWORD)
    db.add(user)
    revoke_user_tokens(db, user.id)
    row.status = "approved"
    row.resolved_at = _utcnow()
    db.add(row)
    db.commit()
    from app.services.achievements import try_unlock

    try_unlock(db, user, "password_reset")
    return {
        "ok": True,
        "username": user.username,
        "new_password": DEFAULT_RESET_PASSWORD,
    }


def reject_password_reset(db: Session, request_id: str) -> dict:
    row = db.get(PasswordResetRequest, request_id)
    if row is None:
        raise AuthError("重置请求不存在", status_code=404)
    if row.status != "pending":
        raise AuthError("该请求已处理", status_code=400)
    row.status = "rejected"
    row.resolved_at = _utcnow()
    db.add(row)
    db.commit()
    return {"ok": True, "username": row.username}


def force_offline_user(db: Session, username: str, *, minutes: int = FORCE_OFFLINE_MINUTES) -> dict:
    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    if user_is_admin(user):
        raise AuthError("不能强制下线管理员", status_code=400)

    until = _utcnow() + timedelta(minutes=minutes)
    user.login_blocked_until = until
    user.login_block_reason = BLOCK_REASON_FORCE_OFFLINE
    db.add(user)
    # 不立即吊销令牌：留给下次鉴权返回「休息五分钟」文案，再由 resolve_token 吊销
    db.commit()
    from app.services.achievements import try_unlock

    try_unlock(db, user, "force_offline")
    return {
        "ok": True,
        "username": user.username,
        "login_blocked_until": format_dt(until),
        "tokens_revoked": 0,
        "message": MSG_FORCE_OFFLINE,
    }


def detention_user(db: Session, username: str, *, minutes: int = 15) -> dict:
    """手动关禁闭（与违禁词自动禁闭同一套冷却）。"""
    from app.services.content_policy import DETENTION_MINUTES, DETENTION_MODAL_MESSAGE

    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    if user_is_admin(user):
        raise AuthError("不能禁闭管理员", status_code=400)

    mins = minutes if minutes > 0 else DETENTION_MINUTES
    until = _utcnow() + timedelta(minutes=mins)
    user.login_blocked_until = until
    user.login_block_reason = BLOCK_REASON_DETENTION
    db.add(user)
    db.commit()
    from app.services.achievements import try_unlock

    try_unlock(db, user, "detention")
    return {
        "ok": True,
        "username": user.username,
        "login_blocked_until": format_dt(until),
        "tokens_revoked": 0,
        "message": DETENTION_MODAL_MESSAGE,
        "detention": True,
    }


def trigger_glitch_egg(db: Session, user: User) -> dict:
    """
    崩坏彩蛋：记触发、禁止登录 3 分钟、吊销当前令牌。
    前端用本地动画收场；关闭网页后再次登录会看到禁登提示。
    管理员只记触发并踢下线，不施加禁登，避免锁死管理台。
    """
    from app.models.easter_egg import EGG_KIND_GLITCH
    from app.services.easter_egg import record_easter_egg_trigger

    until = _utcnow() + timedelta(minutes=GLITCH_BAN_MINUTES)
    ban_seconds = GLITCH_BAN_MINUTES * 60
    if not user_is_admin(user):
        user.login_blocked_until = until
        user.login_block_reason = BLOCK_REASON_GLITCH
        db.add(user)
        db.commit()
    else:
        ban_seconds = 0
        until = None

    record_easter_egg_trigger(db, user, kind=EGG_KIND_GLITCH)
    revoked = revoke_user_tokens(db, user.id)
    db.commit()
    return {
        "ok": True,
        "username": user.username,
        "login_blocked_until": format_dt(until) if until else None,
        "ban_seconds": ban_seconds,
        "tokens_revoked": revoked,
        "message": MSG_GLITCH,
    }


def clear_login_cooldown(db: Session, username: str) -> dict:
    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    user.login_blocked_until = None
    user.login_block_reason = None
    db.add(user)
    db.commit()
    return {"ok": True, "username": user.username}


def ban_user(db: Session, username: str) -> dict:
    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    if user_is_admin(user):
        raise AuthError("不能封禁管理员", status_code=400)
    user.is_banned = True
    db.add(user)
    # 不立即吊销：下次鉴权返回「你被封号了！」后再吊销
    db.commit()
    return {"ok": True, "username": user.username, "tokens_revoked": 0}


def unban_user(db: Session, username: str) -> dict:
    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    user.is_banned = False
    db.add(user)
    db.commit()
    return {"ok": True, "username": user.username}


def is_user_online(db: Session, user_id: str, *, window_seconds: int = ONLINE_WINDOW_SECONDS) -> bool:
    cutoff = _utcnow() - timedelta(seconds=window_seconds)
    row = db.scalars(
        select(AuthToken)
        .where(AuthToken.user_id == user_id)
        .order_by(AuthToken.last_seen_at.desc())
        .limit(1)
    ).first()
    if row is None:
        return False
    seen = row.last_seen_at
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=timezone.utc)
    return seen >= cutoff


def list_online_users(db: Session) -> list[dict]:
    cutoff = _utcnow() - timedelta(seconds=ONLINE_WINDOW_SECONDS)
    # 每个 user_id 取最新 last_seen
    tokens = list(db.scalars(select(AuthToken)).all())
    latest: dict[str, AuthToken] = {}
    for t in tokens:
        prev = latest.get(t.user_id)
        if prev is None or (t.last_seen_at and t.last_seen_at > prev.last_seen_at):
            latest[t.user_id] = t

    result = []
    for user_id, token in latest.items():
        seen = token.last_seen_at
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        if seen < cutoff:
            continue
        user = db.get(User, user_id)
        if user is None:
            continue
        result.append(
            {
                "username": user.username,
                "user_id": user.id,
                "last_seen_at": format_dt(seen),
                "is_admin": bool(user.is_admin),
            }
        )
    result.sort(key=lambda x: x["last_seen_at"], reverse=True)
    return result


def enrich_user_admin_row(db: Session, username: str, base: dict) -> dict:
    user = get_user_by_username(db, username)
    out = dict(base)
    if user is None:
        out.update(
            {
                "is_banned": False,
                "login_blocked_until": None,
                "is_online": False,
                "has_account": False,
                "admin_remark": None,
                "content_flagged": False,
                "content_strike_count": 0,
                "invite_verified": False,
                "login_block_reason": None,
                "hourly_rate_limited": False,
                "public_id": None,
                "username_needs_change": False,
            }
        )
        return out
    blocked = user.login_blocked_until
    if blocked is not None and blocked.tzinfo is None:
        blocked = blocked.replace(tzinfo=timezone.utc)
    active_block = blocked is not None and blocked > _utcnow()
    out.update(
        {
            "has_account": True,
            "is_banned": bool(user.is_banned),
            "is_admin": bool(user.is_admin),
            "login_blocked_until": format_dt(blocked) if active_block else None,
            "login_block_reason": (
                (getattr(user, "login_block_reason", None) or None) if active_block else None
            ),
            "is_online": is_user_online(db, user.id),
            "admin_remark": (user.admin_remark or "").strip() or None,
            "content_flagged": bool(user.content_flagged),
            "content_strike_count": int(user.content_strike_count or 0),
            "invite_verified": bool(user.invite_verified),
            "hourly_rate_limited": bool(getattr(user, "hourly_rate_limited", False)),
            "public_id": getattr(user, "public_id", None),
            "username_needs_change": bool(
                getattr(user, "username_needs_change", False)
            ),
        }
    )
    return out


def set_user_admin_remark(db: Session, username: str, remark: str | None) -> dict:
    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    text = (remark or "").strip()
    if len(text) > 128:
        raise AuthError("备注过长（最多 128 字）", status_code=400)
    user.admin_remark = text or None
    db.add(user)
    db.commit()
    return {
        "ok": True,
        "username": user.username,
        "admin_remark": user.admin_remark,
    }


def find_usernames_by_filter(db: Session, query: str) -> list[str]:
    """按昵称精确/包含、用户ID、或备注包含匹配用户名。"""
    from app.services.public_id import normalize_public_id

    q = (query or "").strip()
    if not q:
        return []
    users = list(db.scalars(select(User)).all())
    pid = normalize_public_id(q)
    if pid:
        by_id = [u.username for u in users if (u.public_id or "") == pid]
        if by_id:
            return by_id
    exact = [u.username for u in users if u.username == q]
    if exact:
        return exact
    q_lower = q.lower()
    matched = []
    for u in users:
        name = u.username or ""
        remark = (u.admin_remark or "").strip()
        pub = (u.public_id or "").strip()
        if (
            q_lower in name.lower()
            or (remark and q_lower in remark.lower())
            or (pub and q_lower in pub.lower())
        ):
            matched.append(u.username)
    return matched
