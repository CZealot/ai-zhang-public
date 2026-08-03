"""彩蛋触发统计。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.easter_egg import (
    EGG_KIND_CLASSIC,
    EGG_KIND_COFFEE,
    EGG_KIND_GLITCH,
    EasterEggTrigger,
)
from app.models.user import User
from app.timefmt import format_dt

EGG_LABELS = {
    EGG_KIND_CLASSIC: "原彩蛋（DeepSeek）",
    EGG_KIND_COFFEE: "请开发者喝咖啡",
    EGG_KIND_GLITCH: "崩坏",
}

VALID_KINDS = frozenset({EGG_KIND_CLASSIC, EGG_KIND_COFFEE, EGG_KIND_GLITCH})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_egg_kind(kind: str | None) -> str:
    k = (kind or EGG_KIND_CLASSIC).strip().lower()
    if k not in VALID_KINDS:
        return EGG_KIND_CLASSIC
    return k


def record_easter_egg_trigger(
    db: Session, user: User, *, kind: str = EGG_KIND_CLASSIC
) -> EasterEggTrigger:
    """记录一次成功解锁；同一用户同一种类累加次数。"""
    kind = normalize_egg_kind(kind)
    row = db.scalars(
        select(EasterEggTrigger).where(
            EasterEggTrigger.user_id == user.id,
            EasterEggTrigger.kind == kind,
        )
    ).first()
    now = _utcnow()
    if row is None:
        row = EasterEggTrigger(
            user_id=user.id,
            username=user.username,
            kind=kind,
            trigger_count=1,
            first_triggered_at=now,
            last_triggered_at=now,
        )
        db.add(row)
    else:
        row.trigger_count = int(row.trigger_count or 0) + 1
        row.username = user.username
        row.last_triggered_at = now
        db.add(row)
    db.commit()
    db.refresh(row)
    return row


def get_easter_egg_stats(
    db: Session, *, kind: str = EGG_KIND_CLASSIC, limit: int = 50
) -> dict:
    kind = normalize_egg_kind(kind)
    unique_users = (
        db.scalar(
            select(func.count()).select_from(EasterEggTrigger).where(
                EasterEggTrigger.kind == kind
            )
        )
        or 0
    )
    total_triggers = (
        db.scalar(
            select(func.coalesce(func.sum(EasterEggTrigger.trigger_count), 0)).where(
                EasterEggTrigger.kind == kind
            )
        )
        or 0
    )
    rows = db.scalars(
        select(EasterEggTrigger)
        .where(EasterEggTrigger.kind == kind)
        .order_by(EasterEggTrigger.last_triggered_at.desc())
        .limit(limit)
    ).all()
    return {
        "kind": kind,
        "kind_label": EGG_LABELS.get(kind, kind),
        "unique_users": int(unique_users),
        "total_triggers": int(total_triggers),
        "items": [
            {
                "username": r.username,
                "trigger_count": int(r.trigger_count or 0),
                "first_triggered_at": format_dt(r.first_triggered_at),
                "last_triggered_at": format_dt(r.last_triggered_at),
            }
            for r in rows
        ],
    }


def get_all_easter_egg_stats(db: Session, *, limit: int = 50) -> dict:
    return {
        "eggs": [
            get_easter_egg_stats(db, kind=EGG_KIND_CLASSIC, limit=limit),
            get_easter_egg_stats(db, kind=EGG_KIND_COFFEE, limit=limit),
            get_easter_egg_stats(db, kind=EGG_KIND_GLITCH, limit=limit),
        ]
    }
