from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AdminAnnotation(Base):
    """管理员对会话或单条消息的批注（审计用）。"""

    __tablename__ = "admin_annotations"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    session_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    # 为空表示会话级批注；有值则针对单条消息
    message_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    admin_user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    admin_username: Mapped[str] = mapped_column(String(64), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
