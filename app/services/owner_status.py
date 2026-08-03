"""主人近况 CRUD 与小事过期清理。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.models.owner_status import OwnerStatus
from app.services.auth_service import AuthError
from app.timefmt import CN_TZ, format_dt

MINOR_TTL = timedelta(days=15)
KIND_MINOR = "minor"
KIND_MAJOR = "major"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def purge_expired_minor_status(db: Session) -> int:
    """删除已过期的小事近况。返回删除条数。"""
    now = _utcnow()
    result = db.execute(
        delete(OwnerStatus).where(
            OwnerStatus.kind == KIND_MINOR,
            OwnerStatus.expires_at.is_not(None),
            OwnerStatus.expires_at < now,
        )
    )
    db.commit()
    return int(result.rowcount or 0)


def list_active_status(db: Session) -> list[OwnerStatus]:
    """未过期小事 + 全部大事，按更新时间倒序。"""
    purge_expired_minor_status(db)
    now = _utcnow()
    rows = list(
        db.scalars(
            select(OwnerStatus)
            .where(
                or_(
                    OwnerStatus.kind == KIND_MAJOR,
                    OwnerStatus.expires_at.is_(None),
                    OwnerStatus.expires_at >= now,
                )
            )
            .order_by(OwnerStatus.updated_at.desc())
        ).all()
    )
    return rows


def create_status(db: Session, *, kind: str, content: str) -> OwnerStatus:
    kind = (kind or "").strip().lower()
    if kind not in (KIND_MINOR, KIND_MAJOR):
        raise AuthError("近况类型须为 minor（小事）或 major（大事）", status_code=400)
    text = (content or "").strip()
    if not text:
        raise AuthError("近况内容不能为空", status_code=400)
    if len(text) > 2000:
        raise AuthError("近况过长（最多 2000 字）", status_code=400)

    now = _utcnow()
    row = OwnerStatus(
        kind=kind,
        content=text,
        created_at=now,
        updated_at=now,
        expires_at=(now + MINOR_TTL) if kind == KIND_MINOR else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_status(
    db: Session, status_id: str, *, kind: str | None = None, content: str | None = None
) -> OwnerStatus:
    row = db.get(OwnerStatus, status_id)
    if row is None:
        raise AuthError("近况不存在", status_code=404)

    now = _utcnow()
    if row.kind == KIND_MINOR and row.expires_at is not None:
        exp = row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < now:
            db.delete(row)
            db.commit()
            raise AuthError("该小事近况已过期并已清理", status_code=404)

    if kind is not None:
        k = kind.strip().lower()
        if k not in (KIND_MINOR, KIND_MAJOR):
            raise AuthError("近况类型须为 minor 或 major", status_code=400)
        row.kind = k

    if content is not None:
        text = content.strip()
        if not text:
            raise AuthError("近况内容不能为空", status_code=400)
        if len(text) > 2000:
            raise AuthError("近况过长（最多 2000 字）", status_code=400)
        row.content = text

    row.updated_at = now
    if row.kind == KIND_MINOR:
        row.expires_at = now + MINOR_TTL
    else:
        row.expires_at = None

    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def delete_status(db: Session, status_id: str) -> None:
    row = db.get(OwnerStatus, status_id)
    if row is None:
        raise AuthError("近况不存在", status_code=404)
    db.delete(row)
    db.commit()


def status_to_dict(row: OwnerStatus) -> dict:
    return {
        "id": row.id,
        "kind": row.kind,
        "kind_label": "小事" if row.kind == KIND_MINOR else "大事",
        "content": row.content,
        "created_at": format_dt(row.created_at) or "",
        "updated_at": format_dt(row.updated_at) or "",
        "expires_at": format_dt(row.expires_at),
    }


def _as_cn(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CN_TZ)


def _day_label(dt: datetime, now: datetime) -> str:
    """相对「今天」的日历日标签（东八区）。"""
    d = _as_cn(dt).date()
    n = _as_cn(now).date()
    delta = (n - d).days
    if delta == 0:
        return "今天"
    if delta == 1:
        return "昨天"
    if delta == 2:
        return "前天"
    if delta > 2:
        return f"{delta}天前"
    return f"{-delta}天后"


def _shift_cn_date(dt: datetime, days: int) -> str:
    return (_as_cn(dt).date() + timedelta(days=days)).strftime("%Y-%m-%d")


def _format_one_status_line(index: int, row: OwnerStatus, now: datetime) -> list[str]:
    """单条近况：绝对时间 + 相对标签 + 正文相对词换算提示。"""
    created = row.created_at
    updated = row.updated_at
    created_abs = format_dt(created) or ""
    updated_abs = format_dt(updated) or ""
    created_label = _day_label(created, now) if created else ""
    kind_label = "大事" if row.kind == KIND_MAJOR else "小事"

    # 正文里「今天/昨天/前天」按登记日换算成具体日期，避免模型对着【当前时间】瞎猜
    today_d = _shift_cn_date(created, 0) if created else ""
    yday_d = _shift_cn_date(created, -1) if created else ""
    bday_d = _shift_cn_date(created, -2) if created else ""

    head = f"{index}. （{kind_label}）{row.content}"
    meta = (
        f"   登记时间：{created_abs}（相对现在：{created_label}）"
    )
    if updated_abs and updated_abs != created_abs:
        meta += f"；最近更新：{updated_abs}（{_day_label(updated, now)}）"
    if row.kind == KIND_MINOR and row.expires_at is not None:
        meta += f"；有效至：{format_dt(row.expires_at) or ''}"

    rel = (
        f"   正文相对词换算（以本条登记日为基准，不是以【当前时间】临场臆测）："
        f"正文「今天」→{today_d}；「昨天」→{yday_d}；「前天」→{bday_d}"
    )
    return [head, meta, rel]


def format_status_for_prompt(db: Session) -> str:
    """注入系统提示的近况文本（含全部条目、登记时间与相对日换算）。"""
    rows = list_active_status(db)
    if not rows:
        return (
            "【主人近况】当前无已登记近况。\n"
            "默认不要主动提陶寒近况。仅当用户主动问及时："
            "统一回答「陶寒没说」「他没告诉我」「不知道」，禁止编造。"
        )

    now = _utcnow()
    # 大事在前，其次小事；同类内按登记时间从新到旧，便于「最近」与「全部」兼顾
    majors = sorted(
        [r for r in rows if r.kind == KIND_MAJOR],
        key=lambda r: r.created_at or now,
        reverse=True,
    )
    minors = sorted(
        [r for r in rows if r.kind == KIND_MINOR],
        key=lambda r: r.created_at or now,
        reverse=True,
    )
    ordered = majors + minors

    lines = [
        "【主人近况 · 下列共 "
        + str(len(ordered))
        + " 条，全部有效；仅可依据这些条目作答，禁止编造未列出的细节】",
        "使用规则：",
        "0. 【默认沉默｜最重要】用户本轮未主动问及陶寒/开发者/DemoAdmin 的近况、"
        "「最近怎么样 / 在干嘛 / 忙什么 / 还说过什么」时：禁止在回复中提及、复述、暗示或举例下列任何条目；"
        "不要像第三方插播主人动态；普通闲聊当这段资料不存在。",
        "1. 仅当用户明确或明显在问他的近况时，才使用下列条目。"
        "被笼统问「最近怎么样 / 近况 / 还说过什么」时：必须综合全部条目回答（可口语化合并），"
        "不可只提最新一条；若条目较多，至少覆盖大事 + 近期小事要点。",
        "2. 被追问「还有吗 / 除了这些呢」：继续补充尚未提到的条目；确实都说过了再说「没了 / 陶寒没说别的」。",
        "3. 正文里的「今天/昨天/前天」等：以该条「登记时间」为基准，按下面写明的换算日期理解与复述；"
        "需要时可结合【当前时间】说明那是「哪一天」。",
        "4. 问题超出下列内容：统一「陶寒没说」「他没告诉我」「不知道」。",
        "5. 用户问「你」（AI镜像聊天助手）最近在干嘛：聊你自己即可，不要自动改口汇报陶寒近况。",
        "",
        "条目列表：",
    ]
    for i, row in enumerate(ordered, start=1):
        lines.extend(_format_one_status_line(i, row, now))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
