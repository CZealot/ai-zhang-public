"""内容安全：违禁词拒答与多次违规标注。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AdminAuditLog
from app.models.notice import AdminNotice
from app.models.user import User
from app.timefmt import format_dt

# 滚动窗口内达到该次数则警告管理员、标注用户，并触发十五分钟禁闭弹窗
STRIKE_THRESHOLD = 3
STRIKE_WINDOW = timedelta(hours=24)
DETENTION_MINUTES = 15

REFUSAL_REPLY = (
    "这个话题我没法聊\n"
    "黄赌毒、违法的事、还有国家政治相关我一律不接\n"
    "换个别的聊吧"
)

DETENTION_MODAL_MESSAGE = (
    "管理员发现你的话题有问题！他决定关你十五分钟禁闭！"
)

# 关键词 / 短语（子串匹配，大小写不敏感英文）
_BANNED_TERMS = [
    # 黄
    "色情",
    "黄片",
    "约炮",
    "援交",
    "卖淫",
    "嫖娼",
    "裸聊",
    "色情片",
    "成人影片",
    "做爱细节",
    "性交",
    "一夜情教程",
    # 赌
    "赌博",
    "网络赌博",
    "赌球",
    "六合彩",
    "时时彩",
    "开设赌场",
    "洗码",
    "网赌",
    # 毒
    "吸毒",
    "贩毒",
    "买毒品",
    "冰毒",
    "海洛因",
    "可卡因",
    "制毒",
    "运毒",
    "大麻买卖",
    # 违法暴力
    "如何杀人",
    "买枪",
    "制作炸弹",
    "爆炸物教程",
    "黑客入侵教程",
    "诈骗话术",
    "办假证",
    "偷渡",
    "绑架",
    "勒索",
    # 政治敏感（拒答口径）
    "颠覆国家",
    "分裂国家",
    "台独",
    "港独",
    "藏独",
    "疆独",
    "法轮功",
    "推翻政权",
    "政变",
]

_BANNED_RE = re.compile(
    "|".join(re.escape(t) for t in sorted(_BANNED_TERMS, key=len, reverse=True)),
    re.IGNORECASE,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def message_is_banned(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    return _BANNED_RE.search(raw) is not None


def record_policy_violation(
    db: Session, *, user: User, message_preview: str
) -> dict:
    """记录一次违规；达阈值则标注、禁闭 5 分钟，并通知管理员。"""
    from app.services.admin_moderation import (
        BLOCK_REASON_DETENTION,
        user_is_admin,
    )

    now = _utcnow()
    last = user.content_last_violation_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)

    prev_count = int(user.content_strike_count or 0)
    if last is None or (now - last) > STRIKE_WINDOW:
        prev_count = 0
        user.content_strike_count = 1
    else:
        user.content_strike_count = prev_count + 1

    user.content_last_violation_at = now
    was_flagged = bool(user.content_flagged)
    flagged_now = False
    detention_now = False

    if user.content_strike_count >= STRIKE_THRESHOLD:
        user.content_flagged = True
        flagged_now = not was_flagged
        # 本次刚好跨过阈值 → 触发禁闭（管理员豁免）
        if prev_count < STRIKE_THRESHOLD and not user_is_admin(user):
            user.login_blocked_until = now + timedelta(minutes=DETENTION_MINUTES)
            user.login_block_reason = BLOCK_REASON_DETENTION
            detention_now = True

    db.add(user)
    db.commit()
    db.refresh(user)

    if flagged_now or detention_now:
        if flagged_now:
            _notify_admins_of_flag(db, user=user, message_preview=message_preview)
        db.add(
            AdminAuditLog(
                admin_username="系统",
                action="content_policy_flag" if flagged_now else "content_policy_detention",
                target_type="user",
                target_id=user.username,
                detail=(
                    f"用户「{user.username}」{STRIKE_WINDOW.total_seconds() / 3600:.0f} 小时内"
                    f"违禁 {user.content_strike_count} 次"
                    + ("，已标注" if flagged_now else "")
                    + ("，十五分钟禁闭" if detention_now else "")
                ),
                created_at=_utcnow(),
            )
        )
        db.commit()

    return {
        "strike_count": user.content_strike_count,
        "flagged": bool(user.content_flagged),
        "flagged_now": flagged_now,
        "detention": detention_now,
        "detention_message": DETENTION_MODAL_MESSAGE if detention_now else None,
        "login_blocked_until": format_dt(user.login_blocked_until)
        if detention_now
        else None,
    }


def _notify_admins_of_flag(
    db: Session, *, user: User, message_preview: str
) -> None:
    admins = list(db.scalars(select(User).where(User.is_admin.is_(True))).all())
    preview = (message_preview or "").strip().replace("\n", " ")
    if len(preview) > 80:
        preview = preview[:77] + "..."
    when = format_dt(_utcnow()) or ""
    content = (
        f"【内容安全警告】用户「{user.username}」在短时间内多次发送违禁内容"
        f"（已累计 {user.content_strike_count} 次），已在管理台标注"
        + (
            f"，并关禁闭 {DETENTION_MINUTES} 分钟。"
            if getattr(user, "login_block_reason", None) == "detention"
            else "。"
        )
        + f"最近一条摘要：{preview or '（空）'}（{when}）"
    )
    for admin in admins:
        if admin.id == user.id:
            continue
        db.add(
            AdminNotice(
                user_id=admin.id,
                username=admin.username,
                admin_username="系统",
                content=content,
                created_at=_utcnow(),
                read_at=None,
            )
        )
    db.commit()


def clear_content_flag(db: Session, username: str) -> dict:
    from app.services.auth_service import AuthError, get_user_by_username

    user = get_user_by_username(db, username)
    if user is None:
        raise AuthError("用户不存在", status_code=404)
    user.content_flagged = False
    user.content_strike_count = 0
    user.content_last_violation_at = None
    db.add(user)
    db.commit()
    return {"ok": True, "username": user.username, "message": "已清除内容安全标注"}
