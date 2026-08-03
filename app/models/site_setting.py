"""站点级配置（横幅等）。"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

BANNER_KEY = "scroll_banner"
DEFAULT_BANNER_TEXT = "欢迎使用AI镜像聊天助手 · 闲聊即可，有事请找陶寒本人"


class SiteSetting(Base):
    """键值配置。"""

    __tablename__ = "site_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
