"""管理员操作审计。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AdminAuditLog
from app.models.user import User

ACTION_LABELS: dict[str, str] = {
    "password_reset_approve": "批准密码重置",
    "force_offline": "强制下线",
    "detention": "关禁闭",
    "ban": "封禁用户",
    "unban": "解封用户",
    "user_remark": "更新用户备注",
    "annotation_create": "添加批注",
    "notice_send": "单发留言",
    "notice_broadcast_online": "群发在线留言",
    "announcement_publish": "发布全员公告",
    "announcement_delete": "删除全员公告",
    "version_note_publish": "发布版本说明",
    "version_note_delete": "删除版本说明",
    "suggestion_read": "标记反馈已读",
    "owner_status_create": "添加主人近况",
    "owner_status_update": "更新主人近况",
    "owner_status_delete": "删除主人近况",
    "content_flag_clear": "清除内容安全标注",
    "banner_update": "更新滚动横幅",
    "invite_code_create": "生成邀请码",
    "invite_code_delete": "删除无主邀请码",
    "invite_request_approve": "通过邀请码申请",
    "invite_request_reject": "拒绝邀请码申请",
    "hourly_rate_limit_enable": "开启小时发言限额",
    "hourly_rate_limit_disable": "解除小时发言限额",
    "delete_user": "删除用户",
    "delete_session": "删除会话",
    "clear_cooldown": "解除冷却/禁闭",
    "achievement_grant": "授予成就",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def action_label(action: str) -> str:
    return ACTION_LABELS.get(action, action)


def log_admin_action(
    db: Session,
    *,
    admin: User,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    detail: str | None = None,
    commit: bool = True,
) -> AdminAuditLog:
    label = action_label(action)
    parts = [f"操作：{label}（{action}）"]
    if admin and admin.username:
        parts.append(f"管理员：{admin.username}")
    if target_type or target_id:
        parts.append(f"对象：{target_type or '-'} / {target_id or '-'}")
    extra = (detail or "").strip()
    if extra:
        parts.append(f"详情：{extra}")
    rich_detail = " | ".join(parts)[:4000]

    row = AdminAuditLog(
        admin_username=admin.username,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=rich_detail or None,
        created_at=_utcnow(),
    )
    db.add(row)
    if commit:
        db.commit()
        db.refresh(row)
    return row


def _parse_dt(raw: str | None, *, end_of_day: bool = False) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    # 支持 YYYY-MM-DD 或 ISO datetime
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            dt = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
            if end_of_day:
                dt = dt + timedelta(days=1) - timedelta(microseconds=1)
            return dt
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def list_audit_logs(
    db: Session,
    *,
    limit: int = 100,
    admin_username: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[AdminAuditLog]:
    stmt = select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc())
    name = (admin_username or "").strip()
    if name:
        stmt = stmt.where(AdminAuditLog.admin_username == name)
    since_dt = _parse_dt(since, end_of_day=False)
    until_dt = _parse_dt(until, end_of_day=True)
    if since_dt is not None:
        stmt = stmt.where(AdminAuditLog.created_at >= since_dt)
    if until_dt is not None:
        stmt = stmt.where(AdminAuditLog.created_at <= until_dt)
    return list(db.scalars(stmt.limit(limit)).all())
