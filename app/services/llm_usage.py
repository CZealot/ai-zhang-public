"""LLM 用量记录与汇总（按 DeepSeek V4 Flash 官方价粗估）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.llm_usage import LlmUsageLog
from app.timefmt import format_dt

DEEPSEEK_USAGE_URL = "https://platform.deepseek.com/usage"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def record_llm_usage(
    db: Session,
    *,
    model: str,
    username: str | None,
    session_id: str | None,
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    prompt_cache_hit_tokens: int = 0,
    prompt_cache_miss_tokens: int = 0,
) -> None:
    pin = max(0, int(prompt_tokens or 0))
    hit = max(0, int(prompt_cache_hit_tokens or 0))
    miss = max(0, int(prompt_cache_miss_tokens or 0))
    if hit == 0 and miss == 0 and pin > 0:
        # 旧响应无缓存拆分时，整段输入按未命中计
        miss = pin
    elif hit + miss < pin and pin > 0 and miss == 0:
        miss = max(0, pin - hit)
    row = LlmUsageLog(
        model=(model or "")[:64],
        username=username,
        session_id=session_id,
        prompt_tokens=pin,
        completion_tokens=max(0, int(completion_tokens or 0)),
        total_tokens=max(
            0,
            int(total_tokens or 0)
            or (pin + max(0, int(completion_tokens or 0))),
        ),
        prompt_cache_hit_tokens=hit,
        prompt_cache_miss_tokens=miss,
        created_at=_utcnow(),
    )
    db.add(row)
    db.commit()


def _cost_cny(
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cache_hit_tokens: int | None = None,
    cache_miss_tokens: int | None = None,
) -> float:
    """按官方价：输入命中 / 未命中 + 输出。"""
    settings = get_settings()
    hit = cache_hit_tokens
    miss = cache_miss_tokens
    if hit is None and miss is None:
        # 无缓存信息：整段输入按未命中（或兼容旧单价字段）
        miss = max(0, int(prompt_tokens or 0))
        hit = 0
    else:
        hit = max(0, int(hit or 0))
        miss = max(0, int(miss or 0))
        pin = max(0, int(prompt_tokens or 0))
        if hit == 0 and miss == 0 and pin > 0:
            miss = pin
        elif hit + miss < pin and miss == 0:
            miss = pin - hit

    hit_price = float(settings.llm_price_input_cache_hit_per_million_cny)
    miss_price = float(
        settings.llm_price_input_cache_miss_per_million_cny
        or settings.llm_price_input_per_million_cny
    )
    out_price = float(settings.llm_price_output_per_million_cny)
    return (
        hit / 1_000_000.0 * hit_price
        + miss / 1_000_000.0 * miss_price
        + max(0, int(completion_tokens or 0)) / 1_000_000.0 * out_price
    )


def _row_cost(r: LlmUsageLog) -> float:
    return _cost_cny(
        prompt_tokens=r.prompt_tokens,
        completion_tokens=r.completion_tokens,
        cache_hit_tokens=getattr(r, "prompt_cache_hit_tokens", 0) or 0,
        cache_miss_tokens=getattr(r, "prompt_cache_miss_tokens", 0) or 0,
    )


def usage_summary(db: Session) -> dict:
    """今日 / 近 7 日 / 累计用量与费用估算。"""
    now = _utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)

    def _agg(since: datetime | None) -> dict:
        stmt = select(
            func.count(LlmUsageLog.id),
            func.coalesce(func.sum(LlmUsageLog.prompt_tokens), 0),
            func.coalesce(func.sum(LlmUsageLog.completion_tokens), 0),
            func.coalesce(func.sum(LlmUsageLog.total_tokens), 0),
            func.coalesce(func.sum(LlmUsageLog.prompt_cache_hit_tokens), 0),
            func.coalesce(func.sum(LlmUsageLog.prompt_cache_miss_tokens), 0),
        )
        if since is not None:
            stmt = stmt.where(LlmUsageLog.created_at >= since)
        row = db.execute(stmt).one()
        calls = int(row[0] or 0)
        pin = int(row[1] or 0)
        pout = int(row[2] or 0)
        total = int(row[3] or 0)
        hit = int(row[4] or 0)
        miss = int(row[5] or 0)
        if hit == 0 and miss == 0 and pin > 0:
            miss = pin
        return {
            "calls": calls,
            "prompt_tokens": pin,
            "completion_tokens": pout,
            "total_tokens": total,
            "prompt_cache_hit_tokens": hit,
            "prompt_cache_miss_tokens": miss,
            "est_cost_cny": round(
                _cost_cny(
                    prompt_tokens=pin,
                    completion_tokens=pout,
                    cache_hit_tokens=hit,
                    cache_miss_tokens=miss,
                ),
                4,
            ),
        }

    settings = get_settings()
    recent = list(
        db.scalars(
            select(LlmUsageLog).order_by(LlmUsageLog.created_at.desc()).limit(30)
        ).all()
    )
    return {
        "model": settings.llm_model,
        "official_usage_url": DEEPSEEK_USAGE_URL,
        "price_input_cache_hit_per_million_cny": (
            settings.llm_price_input_cache_hit_per_million_cny
        ),
        "price_input_cache_miss_per_million_cny": (
            settings.llm_price_input_cache_miss_per_million_cny
        ),
        "price_input_per_million_cny": settings.llm_price_input_cache_miss_per_million_cny,
        "price_output_per_million_cny": settings.llm_price_output_per_million_cny,
        "today": _agg(day_start),
        "last_7_days": _agg(week_start),
        "all_time": _agg(None),
        "recent": [
            {
                "created_at": format_dt(r.created_at) or "",
                "username": r.username,
                "session_id": r.session_id,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "total_tokens": r.total_tokens,
                "prompt_cache_hit_tokens": getattr(r, "prompt_cache_hit_tokens", 0) or 0,
                "prompt_cache_miss_tokens": getattr(r, "prompt_cache_miss_tokens", 0)
                or 0,
                "est_cost_cny": round(_row_cost(r), 6),
            }
            for r in recent
        ],
    }
