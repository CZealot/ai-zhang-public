from collections.abc import Generator

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db as _get_db
from app.models.user import User
from app.services.auth_service import AuthError, resolve_token, user_is_admin


def get_app_settings() -> Settings:
    return get_settings()


def get_db() -> Generator[Session, None, None]:
    yield from _get_db()


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def get_current_user(
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
) -> User:
    token = _extract_bearer(authorization)
    try:
        user = resolve_token(db, token)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    if user is None:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def get_optional_user(
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
) -> User | None:
    token = _extract_bearer(authorization)
    try:
        return resolve_token(db, token)
    except AuthError:
        return None


def get_current_admin(
    user: User = Depends(get_current_user),
) -> User:
    if not user_is_admin(user):
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def get_formal_user(
    user: User = Depends(get_current_user),
) -> User:
    """正式用户（已验证邀请码或管理员）方可访问聊天等功能。"""
    from app.services.invite_code import user_needs_invite

    if user_needs_invite(user):
        raise HTTPException(
            status_code=403,
            detail="请先完成邀请码验证",
        )
    if bool(getattr(user, "username_needs_change", False)):
        raise HTTPException(
            status_code=403,
            detail="昵称含敏感词，请先修改昵称后再继续",
        )
    return user
