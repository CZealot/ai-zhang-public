from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import AuthToken, User
from app.services.security import hash_password, new_token, verify_password


class AuthError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def get_user_by_username(db: Session, username: str) -> User | None:
    stmt = select(User).where(User.username == username)
    return db.scalars(stmt).first()


def get_user_by_id(db: Session, user_id: str) -> User | None:
    return db.get(User, user_id)


def register_user(db: Session, username: str, password: str) -> User:
    from app.services.nickname_policy import assert_nickname_allowed
    from app.services.username_rules import USERNAME_RULE_TEXT

    try:
        username = assert_nickname_allowed(username)
    except ValueError as exc:
        raise AuthError(str(exc) or USERNAME_RULE_TEXT) from exc
    if len(password) < 4 or len(password) > 64:
        raise AuthError("密码长度需为 4～64 个字符")
    if get_user_by_username(db, username) is not None:
        raise AuthError("该昵称已被注册", status_code=409)

    user = User(
        username=username,
        password_hash=hash_password(password),
        invite_verified=False,
        invite_code=None,
        public_id=None,
        username_needs_change=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def login_user(db: Session, username: str, password: str) -> tuple[User, str]:
    from app.services.admin_moderation import ensure_user_login_allowed
    from app.services.public_id import get_user_by_public_id, normalize_public_id
    from app.services.username_rules import normalize_username

    raw = normalize_username(username)
    user = None
    pid = normalize_public_id(raw)
    if pid is not None:
        user = get_user_by_public_id(db, pid)
    if user is None:
        user = get_user_by_username(db, raw)
    if user is None or not verify_password(password, user.password_hash):
        raise AuthError("用户ID/昵称或密码不正确", status_code=401)
    ensure_user_login_allowed(user)

    token = issue_token(db, user)
    return user, token


def issue_token(db: Session, user: User) -> str:
    token = new_token()
    now = datetime.now(timezone.utc)
    row = AuthToken(
        token=token,
        user_id=user.id,
        username=user.username,
        created_at=now,
        last_seen_at=now,
    )
    db.add(row)
    db.commit()
    return token


def logout_token(db: Session, token: str) -> None:
    row = db.get(AuthToken, token)
    if row is not None:
        db.delete(row)
        db.commit()


def resolve_token(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = db.get(AuthToken, token)
    if row is None:
        return None
    user = get_user_by_id(db, row.user_id)
    if user is None:
        return None

    from app.services.admin_moderation import (
        ensure_user_login_allowed,
        revoke_user_tokens,
    )

    try:
        ensure_user_login_allowed(user)
    except AuthError as exc:
        # 封禁 / 冷却：清掉令牌，让前端收到明确文案
        revoke_user_tokens(db, user.id)
        db.commit()
        raise AuthError(exc.message, status_code=exc.status_code) from exc

    row.last_seen_at = datetime.now(timezone.utc)
    db.add(row)
    db.commit()
    return user


def user_is_admin(user: User) -> bool:
    return bool(getattr(user, "is_admin", False))


def bootstrap_admins(db: Session) -> list[str]:
    """将配置中的昵称标记为管理员（仅精确匹配，防止大小写冒充提权）。"""
    from app.config import get_settings
    from app.services.public_id import ADMIN_PUBLIC_ID, ensure_admin_public_id

    settings = get_settings()
    wanted = settings.admin_username_set
    if not wanted:
        return []

    users = list(db.scalars(select(User)).all())
    by_exact = {u.username: u for u in users}

    promoted: list[str] = []
    for name in wanted:
        user = by_exact.get(name)
        if user is None:
            continue
        if not user.is_admin:
            user.is_admin = True
            db.add(user)
            promoted.append(user.username)
        user.invite_verified = True
        ensure_admin_public_id(db, user)
        # 若尚无 ID 且 000000 空闲，ensure 已处理；否则下面迁移会补
        if not user.public_id:
            holder = db.scalars(
                select(User).where(User.public_id == ADMIN_PUBLIC_ID)
            ).first()
            if holder is None:
                user.public_id = ADMIN_PUBLIC_ID
                db.add(user)
    if promoted:
        db.commit()
    else:
        db.commit()
    return promoted


def change_username(db: Session, user: User, new_username: str) -> User:
    from app.services.nickname_policy import assert_nickname_allowed
    from app.services.username_rules import USERNAME_RULE_TEXT

    try:
        new_username = assert_nickname_allowed(
            new_username, is_admin=bool(user.is_admin)
        )
    except ValueError as exc:
        raise AuthError(str(exc) or USERNAME_RULE_TEXT) from exc

    if new_username == user.username:
        user.username_needs_change = False
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    if get_user_by_username(db, new_username) is not None:
        raise AuthError("该昵称已被注册", status_code=409)

    user.username = new_username
    user.username_needs_change = False
    db.add(user)
    for token in db.scalars(select(AuthToken).where(AuthToken.user_id == user.id)).all():
        token.username = new_username
        db.add(token)
    from app.models.achievement import UserAchievement

    for row in db.scalars(
        select(UserAchievement).where(UserAchievement.user_id == user.id)
    ).all():
        row.username = new_username
        db.add(row)
    db.commit()
    db.refresh(user)
    return user


def change_password(db: Session, user: User, current_password: str, new_password: str) -> None:
    if not verify_password(current_password, user.password_hash):
        raise AuthError("当前密码不正确", status_code=401)
    if len(new_password) < 4 or len(new_password) > 64:
        raise AuthError("新密码长度需为 4～64 个字符")
    user.password_hash = hash_password(new_password)
    db.add(user)
    db.commit()


def delete_own_account(db: Session, user: User, password: str) -> dict:
    from app.services.admin_cleanup import CleanupError, delete_user_by_username

    if user_is_admin(user):
        raise AuthError("管理员账号请先取消管理员身份后再注销", status_code=400)
    if not verify_password(password, user.password_hash):
        raise AuthError("密码不正确", status_code=401)
    try:
        return delete_user_by_username(db, user.username)
    except CleanupError as exc:
        raise AuthError(exc.message, status_code=exc.status_code) from exc
