"""统一时间展示：东八区、24 小时制，避免 ISO 里的 T。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

CN_TZ = timezone(timedelta(hours=8))


def format_dt(value: datetime | None) -> str | None:
    """将 UTC（或 naive 按 UTC）时间格式化为 ``YYYY-MM-DD HH:MM:SS``（东八区）。"""
    if value is None:
        return None
    dt = value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CN_TZ).strftime("%Y-%m-%d %H:%M:%S")
