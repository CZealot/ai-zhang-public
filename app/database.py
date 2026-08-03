from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import Base
from app.models import (  # noqa: F401
    AdminAnnotation,
    AdminAuditLog,
    AdminNotice,
    Announcement,
    AnnouncementReceipt,
    AuthToken,
    ChatMessage,
    ChatSession,
    EasterEggTrigger,
    InviteCode,
    InviteFailTracker,
    InviteRequest,
    LlmUsageLog,
    MessageFeedback,
    OwnerStatus,
    PasswordResetRequest,
    SiteSetting,
    User,
    UserSuggestion,
    VersionNote,
)

_engine = None
_SessionLocal = None


def _sqlite_path(database_url: str) -> Path | None:
    prefix = "sqlite:///"
    if database_url.startswith(prefix) and not database_url.startswith("sqlite:////"):
        raw = database_url[len(prefix) :]
        if raw and raw != ":memory:":
            path = Path(raw)
            if not path.is_absolute():
                from app.config import PROJECT_ROOT

                path = PROJECT_ROOT / path
            return path
    return None


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        db_path = _sqlite_path(settings.database_url)
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            database_url = f"sqlite:///{db_path.as_posix()}"
        else:
            database_url = settings.database_url
        connect_args = {}
        if database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        _engine = create_engine(database_url, connect_args=connect_args)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
        )
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    settings = get_settings()
    db_path = _sqlite_path(settings.database_url)
    if db_path is not None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    from app.models import (  # noqa: F401
        AdminAnnotation,
        AdminAuditLog,
        AdminNotice,
        Announcement,
        AnnouncementReceipt,
        EasterEggTrigger,
        PasswordResetRequest,
        UserSuggestion,
        VersionNote,
        OwnerStatus,
        InviteCode,
        InviteFailTracker,
        InviteRequest,
        LlmUsageLog,
        SiteSetting,
        UserAchievement,
    )

    Base.metadata.create_all(bind=get_engine())
    _ensure_user_admin_column()
    _ensure_user_moderation_columns()
    _ensure_user_remark_column()
    _ensure_user_content_policy_columns()
    _ensure_session_title_column()
    _ensure_easter_egg_kind_schema()
    _ensure_user_invite_columns()
    _ensure_user_hourly_rate_column()
    _ensure_llm_usage_cache_columns()
    _ensure_user_public_id_columns()
    _ensure_achievement_client_seen_column()
    _ensure_user_ui_prefs_column()
    _bootstrap_admin_users()
    _bootstrap_admin_invite_verified()
    _bootstrap_public_ids_and_nickname_audit()
    _migrate_session_user_id_to_uuid()


def _ensure_achievement_client_seen_column() -> None:
    """为已有 user_achievements 表补上 client_seen 列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(user_achievements)")).mappings().all()
        if not rows:
            return
        cols = {row["name"] for row in rows}
        if "client_seen" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE user_achievements "
                    "ADD COLUMN client_seen BOOLEAN NOT NULL DEFAULT 1"
                )
            )


def _ensure_user_ui_prefs_column() -> None:
    """为已有 users 表补上 ui_prefs 列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "ui_prefs" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN ui_prefs TEXT"))


def _ensure_user_admin_column() -> None:
    """为已有 SQLite 库补上 is_admin 列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "is_admin" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT 0"
                )
            )


def _ensure_user_moderation_columns() -> None:
    """补上封禁 / 强制下线相关列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "is_banned" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN is_banned BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        if "login_blocked_until" not in cols:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN login_blocked_until DATETIME")
            )


def _ensure_user_remark_column() -> None:
    """补上管理台用户备注列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "admin_remark" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN admin_remark VARCHAR(128)"))


def _ensure_user_content_policy_columns() -> None:
    """补上内容安全标注相关列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "content_strike_count" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN content_strike_count INTEGER NOT NULL DEFAULT 0"
                )
            )
        if "content_flagged" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN content_flagged BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        if "content_last_violation_at" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN content_last_violation_at DATETIME"
                )
            )
        if "login_block_reason" not in cols:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN login_block_reason VARCHAR(32)")
            )


def _ensure_session_title_column() -> None:
    """为已有 SQLite 库补上 sessions.title 列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(sessions)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "title" not in cols:
            conn.execute(text("ALTER TABLE sessions ADD COLUMN title VARCHAR(64)"))


def _ensure_easter_egg_kind_schema() -> None:
    """为彩蛋表补 kind 列，并改为 (user_id, kind) 唯一。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(
            text("PRAGMA table_info(easter_egg_triggers)")
        ).mappings().all()
        if not rows:
            return
        cols = {row["name"] for row in rows}
        if "kind" in cols:
            return
        conn.execute(
            text(
                """
                CREATE TABLE easter_egg_triggers_new (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    user_id VARCHAR(36) NOT NULL,
                    username VARCHAR(64) NOT NULL,
                    kind VARCHAR(32) NOT NULL DEFAULT 'classic',
                    trigger_count INTEGER NOT NULL DEFAULT 1,
                    first_triggered_at DATETIME NOT NULL,
                    last_triggered_at DATETIME NOT NULL,
                    CONSTRAINT uq_easter_egg_user_kind UNIQUE (user_id, kind)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO easter_egg_triggers_new
                (id, user_id, username, kind, trigger_count,
                 first_triggered_at, last_triggered_at)
                SELECT id, user_id, username, 'classic', trigger_count,
                       first_triggered_at, last_triggered_at
                FROM easter_egg_triggers
                """
            )
        )
        conn.execute(text("DROP TABLE easter_egg_triggers"))
        conn.execute(
            text("ALTER TABLE easter_egg_triggers_new RENAME TO easter_egg_triggers")
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_easter_egg_triggers_user_id "
                "ON easter_egg_triggers (user_id)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_easter_egg_triggers_username "
                "ON easter_egg_triggers (username)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_easter_egg_triggers_kind "
                "ON easter_egg_triggers (kind)"
            )
        )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_easter_egg_triggers_last_triggered_at "
                "ON easter_egg_triggers (last_triggered_at)"
            )
        )


def _ensure_user_invite_columns() -> None:
    """补上用户邀请码相关列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "invite_verified" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN invite_verified "
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        if "invite_code" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN invite_code VARCHAR(8)"))


def _ensure_user_hourly_rate_column() -> None:
    """补上单用户小时发言限额列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "hourly_rate_limited" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN hourly_rate_limited "
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
            )


def _ensure_llm_usage_cache_columns() -> None:
    """补上 LLM 用量表的 prompt cache 命中/未命中列。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(
            text("PRAGMA table_info(llm_usage_logs)")
        ).mappings().all()
        if not rows:
            return
        cols = {row["name"] for row in rows}
        if "prompt_cache_hit_tokens" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE llm_usage_logs ADD COLUMN "
                    "prompt_cache_hit_tokens INTEGER NOT NULL DEFAULT 0"
                )
            )
        if "prompt_cache_miss_tokens" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE llm_usage_logs ADD COLUMN "
                    "prompt_cache_miss_tokens INTEGER NOT NULL DEFAULT 0"
                )
            )


def _ensure_user_public_id_columns() -> None:
    """补上对外用户 ID 与强制改昵称标记。"""
    engine = get_engine()
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(users)")).mappings().all()
        cols = {row["name"] for row in rows}
        if "public_id" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN public_id VARCHAR(6)"))
        if "username_needs_change" not in cols:
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN username_needs_change "
                    "BOOLEAN NOT NULL DEFAULT 0"
                )
            )
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_public_id "
                "ON users (public_id)"
            )
        )


def _bootstrap_public_ids_and_nickname_audit() -> None:
    """为正式用户按注册顺序发 ID；审查昵称敏感词。"""
    from app.services.nickname_policy import username_needs_forced_rename
    from app.services.public_id import (
        ADMIN_PUBLIC_ID,
        assign_public_id,
        ensure_admin_public_id,
        migrate_admin_id_to_zero,
    )

    db = get_session_factory()()
    try:
        migrate_admin_id_to_zero(db)
        db.commit()

        users = list(
            db.scalars(select(User).order_by(User.created_at.asc(), User.id.asc())).all()
        )
        for u in users:
            if bool(u.is_admin):
                ensure_admin_public_id(db, u)
                if not u.public_id:
                    holder = db.scalars(
                        select(User).where(User.public_id == ADMIN_PUBLIC_ID)
                    ).first()
                    if holder is None:
                        u.public_id = ADMIN_PUBLIC_ID
                        u.invite_verified = True
                        db.add(u)
                break
        db.commit()

        users = list(
            db.scalars(select(User).order_by(User.created_at.asc(), User.id.asc())).all()
        )
        for u in users:
            if u.public_id:
                continue
            if bool(u.is_admin) or bool(getattr(u, "invite_verified", False)):
                assign_public_id(db, u, commit=False)

        for u in users:
            needs = username_needs_forced_rename(
                u.username, is_admin=bool(u.is_admin)
            )
            flag = bool(getattr(u, "username_needs_change", False))
            if needs and not flag:
                u.username_needs_change = True
                db.add(u)
            elif flag and not needs:
                u.username_needs_change = False
                db.add(u)

        db.commit()
    finally:
        db.close()


def _migrate_session_user_id_to_uuid() -> None:
    """将会话归属从昵称迁移到账号内部 UUID（幂等）。"""
    from app.models.session import ChatSession
    from app.models.site_setting import SiteSetting

    FLAG = "session_user_id_uuid_v1"
    db = get_session_factory()()
    try:
        flag = db.get(SiteSetting, FLAG)
        if flag and (flag.value or "").strip() == "1":
            return

        users = list(db.scalars(select(User)).all())
        by_id = {u.id: u for u in users}
        by_name = {u.username: u for u in users}
        changed = 0
        for sess in db.scalars(select(ChatSession)).all():
            key = (sess.user_id or "").strip()
            if not key or key == "anonymous":
                continue
            if key in by_id:
                continue
            owner = by_name.get(key)
            if owner is None:
                continue
            sess.user_id = owner.id
            db.add(sess)
            changed += 1

        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        if flag is None:
            flag = SiteSetting(key=FLAG, value="1", updated_at=now)
        else:
            flag.value = "1"
            flag.updated_at = now
        db.add(flag)
        db.commit()
        if changed:
            import logging

            logging.getLogger(__name__).info(
                "migrated %s sessions to UUID ownership", changed
            )
    finally:
        db.close()


def _bootstrap_admin_invite_verified() -> None:
    """管理员默认视为已通过邀请验证，避免锁死管理台。"""
    db = get_session_factory()()
    try:
        admins = list(db.scalars(select(User).where(User.is_admin.is_(True))).all())
        changed = False
        for u in admins:
            if not bool(getattr(u, "invite_verified", False)):
                u.invite_verified = True
                db.add(u)
                changed = True
        if changed:
            db.commit()
    finally:
        db.close()


def _bootstrap_admin_users() -> None:
    """按 ADMIN_USERNAMES 将已注册用户提升为管理员。"""
    from app.services.auth_service import bootstrap_admins

    db = get_session_factory()()
    try:
        promoted = bootstrap_admins(db)
        if promoted:
            import logging

            logging.getLogger(__name__).info(
                "bootstrap admins: %s", ", ".join(promoted)
            )
    finally:
        db.close()


def check_db_connection() -> bool:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
