from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# 原「打开彩蛋」→ DeepSeek；「请开发者喝咖啡」→ coffee；「崩坏」→ glitch
EGG_KIND_CLASSIC = "classic"
EGG_KIND_COFFEE = "coffee"
EGG_KIND_GLITCH = "glitch"


class EasterEggTrigger(Base):
    """用户成功解锁某类彩蛋的记录（按用户+种类聚合）。"""

    __tablename__ = "easter_egg_triggers"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", name="uq_easter_egg_user_kind"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default=EGG_KIND_CLASSIC, index=True
    )
    trigger_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    last_triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
