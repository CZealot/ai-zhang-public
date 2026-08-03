"""邀请码。"""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class InviteCode(Base):
    """邀请码：未绑定 24h 过期；绑定后随用户删除。"""

    __tablename__ = "invite_codes"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    # 统一存大写 A-Z0-9，共 8 位
    code: Mapped[str] = mapped_column(String(8), nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    # 绑定用户（空=无主）
    bound_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    bound_username: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    bound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 针对该码的累计错误次数（达 5 作废）
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class InviteFailTracker(Base):
    """某昵称连续输错邀请码的计数（注册/登录共用）。"""

    __tablename__ = "invite_fail_trackers"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
