"""全员公告：发布、投递、已读与删除。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.announcement import Announcement, AnnouncementReceipt
from app.models.user import User
from app.services.auth_service import AuthError
from app.timefmt import format_dt


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def publish_announcement(db: Session, *, admin: User, content: str) -> dict:
    text = (content or "").strip()
    if not text:
        raise AuthError("公告内容不能为空", status_code=400)
    if len(text) > 2000:
        raise AuthError("公告过长（最多 2000 字）", status_code=400)

    users = list(db.scalars(select(User)).all())
    if not users:
        raise AuthError("当前没有已注册用户", status_code=400)

    now = _utcnow()
    row = Announcement(
        admin_username=admin.username,
        content=text,
        created_at=now,
    )
    db.add(row)
    db.flush()

    for u in users:
        db.add(
            AnnouncementReceipt(
                announcement_id=row.id,
                user_id=u.id,
                username=u.username,
                admin_username=admin.username,
                content=text,
                created_at=now,
                read_at=None,
            )
        )

    db.commit()
    db.refresh(row)
    return {
        "id": row.id,
        "admin_username": row.admin_username,
        "content": row.content,
        "created_at": format_dt(row.created_at) or "",
        "recipient_count": len(users),
        "read_count": 0,
    }


def list_announcements(db: Session, *, limit: int = 50) -> list[dict]:
    rows = list(
        db.scalars(
            select(Announcement).order_by(Announcement.created_at.desc()).limit(limit)
        ).all()
    )
    if not rows:
        return []

    ids = [r.id for r in rows]
    recipient_counts = dict(
        db.execute(
            select(AnnouncementReceipt.announcement_id, func.count())
            .where(AnnouncementReceipt.announcement_id.in_(ids))
            .group_by(AnnouncementReceipt.announcement_id)
        ).all()
    )
    read_counts = dict(
        db.execute(
            select(AnnouncementReceipt.announcement_id, func.count())
            .where(
                AnnouncementReceipt.announcement_id.in_(ids),
                AnnouncementReceipt.read_at.is_not(None),
            )
            .group_by(AnnouncementReceipt.announcement_id)
        ).all()
    )
    return [
        {
            "id": r.id,
            "admin_username": r.admin_username,
            "content": r.content,
            "created_at": format_dt(r.created_at) or "",
            "recipient_count": int(recipient_counts.get(r.id, 0)),
            "read_count": int(read_counts.get(r.id, 0)),
        }
        for r in rows
    ]


def delete_announcement(db: Session, announcement_id: str) -> dict:
    row = db.get(Announcement, announcement_id)
    if row is None:
        raise AuthError("公告不存在", status_code=404)
    db.execute(
        delete(AnnouncementReceipt).where(
            AnnouncementReceipt.announcement_id == announcement_id
        )
    )
    db.delete(row)
    db.commit()
    return {"ok": True, "id": announcement_id}


def list_unread_announcements_for_user(
    db: Session, user: User
) -> list[AnnouncementReceipt]:
    return list(
        db.scalars(
            select(AnnouncementReceipt)
            .where(
                AnnouncementReceipt.user_id == user.id,
                AnnouncementReceipt.read_at.is_(None),
            )
            .order_by(AnnouncementReceipt.created_at.asc())
        ).all()
    )


def list_announcement_history_for_user(
    db: Session, user: User, *, limit: int = 50
) -> list[AnnouncementReceipt]:
    return list(
        db.scalars(
            select(AnnouncementReceipt)
            .where(AnnouncementReceipt.user_id == user.id)
            .order_by(AnnouncementReceipt.created_at.desc())
            .limit(limit)
        ).all()
    )


def ack_announcement_receipt(
    db: Session, user: User, receipt_id: str
) -> AnnouncementReceipt:
    row = db.get(AnnouncementReceipt, receipt_id)
    if row is None or row.user_id != user.id:
        raise AuthError("公告不存在", status_code=404)
    if row.read_at is None:
        row.read_at = _utcnow()
        db.add(row)
        db.commit()
        db.refresh(row)
    return row
