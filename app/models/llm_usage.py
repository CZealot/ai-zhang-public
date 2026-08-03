"""LLM 调用用量记录（Token / 费用估算）。"""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class LlmUsageLog(Base):
    """单次 Chat Completions 用量。"""

    __tablename__ = "llm_usage_logs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    username: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # DeepSeek prompt cache：命中 / 未命中（无字段时费用按未命中估算）
    prompt_cache_hit_tokens: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    prompt_cache_miss_tokens: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
