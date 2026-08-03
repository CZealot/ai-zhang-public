"""站点横幅配置。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.site_setting import BANNER_KEY, DEFAULT_BANNER_TEXT, SiteSetting
from app.services.auth_service import AuthError
from app.timefmt import format_dt


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_banner(db: Session) -> dict:
    row = db.get(SiteSetting, BANNER_KEY)
    if row is None:
        return {
            "content": DEFAULT_BANNER_TEXT,
            "updated_at": None,
        }
    return {
        "content": row.value or DEFAULT_BANNER_TEXT,
        "updated_at": format_dt(row.updated_at),
    }


def set_banner(db: Session, *, content: str) -> dict:
    text = (content or "").strip()
    if not text:
        raise AuthError("横幅内容不能为空", status_code=400)
    if len(text) > 500:
        raise AuthError("横幅过长（最多 500 字）", status_code=400)
    row = db.get(SiteSetting, BANNER_KEY)
    now = _utcnow()
    if row is None:
        row = SiteSetting(key=BANNER_KEY, value=text, updated_at=now)
    else:
        row.value = text
        row.updated_at = now
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "content": row.value,
        "updated_at": format_dt(row.updated_at),
    }
