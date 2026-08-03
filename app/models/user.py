from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class User(Base):
    """注册用户（昵称 + 密码哈希）。"""

    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("username", name="uq_users_username"),)

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 正式用户 6 位对外 ID（不可改、删除后不回收）；非正式用户为空
    # 会话归属见 ChatSession.user_id（账号内部 UUID，不跟随昵称）
    public_id: Mapped[str | None] = mapped_column(
        String(6), nullable=True, unique=True, index=True
    )
    # 昵称命中敏感词时，下次登录须改名后才能聊天
    username_needs_change: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # 管理台备注（仅管理员可见）
    admin_remark: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 内容安全：滚动窗口内违禁次数 / 是否已标注
    content_strike_count: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    content_flagged: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    content_last_violation_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 强制下线冷却结束时间（UTC）
    login_blocked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # force_offline | detention | None
    login_block_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 邀请码：验证通过后不再要求
    invite_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invite_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # 管理员单独开启：每小时最多 60 条用户消息
    hourly_rate_limited: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    # 个性化设置（JSON 文本，跟随账号）
    ui_prefs: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class AuthToken(Base):
    """登录令牌（存在本地，请求头 Authorization: Bearer <token>）。"""

    __tablename__ = "auth_tokens"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), nullable=False, index=True
    )
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class PasswordResetRequest(Base):
    """用户忘记密码 → 通知管理员审批。"""

    __tablename__ = "password_reset_requests"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", index=True
    )  # pending | approved | rejected
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
