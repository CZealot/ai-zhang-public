"""版本与已知问题更新说明。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.version_note import VersionNote
from app.models.user import User
from app.services.auth_service import AuthError
from app.timefmt import format_dt


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_version_note(
    db: Session, *, admin: User, title: str, content: str
) -> dict:
    t = (title or "").strip()
    c = (content or "").strip()
    if not t:
        raise AuthError("标题不能为空", status_code=400)
    if len(t) > 120:
        raise AuthError("标题过长（最多 120 字）", status_code=400)
    if not c:
        raise AuthError("内容不能为空", status_code=400)
    if len(c) > 8000:
        raise AuthError("内容过长（最多 8000 字）", status_code=400)

    row = VersionNote(
        title=t,
        content=c,
        admin_username=admin.username,
        created_at=_utcnow(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_dict(row)


def list_version_notes(db: Session, *, limit: int = 100) -> list[dict]:
    rows = list(
        db.scalars(
            select(VersionNote).order_by(VersionNote.created_at.desc()).limit(limit)
        ).all()
    )
    return [_to_dict(r) for r in rows]


def delete_version_note(db: Session, note_id: str) -> dict:
    row = db.get(VersionNote, note_id)
    if row is None:
        raise AuthError("更新说明不存在", status_code=404)
    db.delete(row)
    db.commit()
    return {"ok": True, "id": note_id}


def _to_dict(row: VersionNote) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "content": row.content,
        "admin_username": row.admin_username,
        "created_at": format_dt(row.created_at) or "",
    }
