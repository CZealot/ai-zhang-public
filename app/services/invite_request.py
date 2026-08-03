"""邀请码申请审批。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.invite_request import InviteRequest
from app.models.notice import AdminNotice
from app.models.user import User
from app.services.auth_service import AuthError, user_is_admin
from app.services.invite_code import create_invite_code, user_needs_invite
from app.timefmt import format_dt


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_invite_request(db: Session, *, user: User, note: str | None = None) -> InviteRequest:
    if user_is_admin(user) or not user_needs_invite(user):
        raise AuthError("正式用户无需申请邀请码", status_code=400)
    text = (note or "").strip() or None
    if text and len(text) > 500:
        raise AuthError("留言过长（最多 500 字）", status_code=400)

    existing = db.scalars(
        select(InviteRequest).where(
            InviteRequest.user_id == user.id,
            InviteRequest.status == "pending",
        )
    ).first()
    if existing is not None:
        raise AuthError("你已有待处理的申请，请等待管理员处理", status_code=400)

    row = InviteRequest(
        user_id=user.id,
        username=user.username,
        note=text,
        status="pending",
        created_at=_utcnow(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_my_invite_requests(db: Session, user: User, *, limit: int = 20) -> list[InviteRequest]:
    return list(
        db.scalars(
            select(InviteRequest)
            .where(InviteRequest.user_id == user.id)
            .order_by(InviteRequest.created_at.desc())
            .limit(limit)
        ).all()
    )


def list_admin_invite_requests(
    db: Session, *, status: str | None = "pending", limit: int = 100
) -> list[InviteRequest]:
    stmt = select(InviteRequest).order_by(InviteRequest.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(InviteRequest.status == status)
    return list(db.scalars(stmt).all())


def approve_invite_request(db: Session, *, admin: User, request_id: str) -> InviteRequest:
    row = db.get(InviteRequest, request_id)
    if row is None:
        raise AuthError("申请不存在", status_code=404)
    if row.status != "pending":
        raise AuthError("该申请已处理", status_code=400)

    invite = create_invite_code(db, admin=admin)
    now = _utcnow()
    row.status = "approved"
    row.invite_code = invite.code
    row.resolved_at = now
    row.resolved_by = admin.username
    row.admin_message = f"已通过。你的邀请码：{invite.code}（请尽快在邀请码页验证）"
    db.add(row)

    db.add(
        AdminNotice(
            user_id=row.user_id,
            username=row.username,
            admin_username=admin.username,
            content=(
                f"你的邀请码申请已通过。\n"
                f"邀请码：{invite.code}\n"
                f"请在邀请码验证页输入该码，即可成为正式用户开始聊天。"
            ),
            created_at=now,
            read_at=None,
        )
    )
    db.commit()
    db.refresh(row)
    return row


def reject_invite_request(
    db: Session, *, admin: User, request_id: str, reason: str | None = None
) -> InviteRequest:
    row = db.get(InviteRequest, request_id)
    if row is None:
        raise AuthError("申请不存在", status_code=404)
    if row.status != "pending":
        raise AuthError("该申请已处理", status_code=400)

    text = (reason or "").strip() or "管理员未说明原因"
    if len(text) > 500:
        raise AuthError("拒绝原因过长", status_code=400)

    now = _utcnow()
    row.status = "rejected"
    row.resolved_at = now
    row.resolved_by = admin.username
    row.admin_message = text
    db.add(row)
    db.add(
        AdminNotice(
            user_id=row.user_id,
            username=row.username,
            admin_username=admin.username,
            content=f"你的邀请码申请未通过。\n原因：{text}",
            created_at=now,
            read_at=None,
        )
    )
    db.commit()
    db.refresh(row)
    return row


def invite_request_to_dict(row: InviteRequest) -> dict:
    return {
        "id": row.id,
        "user_id": row.user_id,
        "username": row.username,
        "note": row.note,
        "status": row.status,
        "invite_code": row.invite_code,
        "admin_message": row.admin_message,
        "created_at": format_dt(row.created_at) or "",
        "resolved_at": format_dt(row.resolved_at),
        "resolved_by": row.resolved_by,
    }
