"""管理台清理：删除用户 / 删除单个会话。"""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import AuthToken, ChatMessage, ChatSession, MessageFeedback, User


class CleanupError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def delete_session(db: Session, session_id: str) -> dict:
    chat_session = db.get(ChatSession, session_id)
    if chat_session is None:
        raise CleanupError("会话不存在", status_code=404)

    user_id = chat_session.user_id
    db.execute(delete(MessageFeedback).where(MessageFeedback.session_id == session_id))
    msg_result = db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
    db.execute(delete(ChatSession).where(ChatSession.id == session_id))
    db.commit()
    return {
        "ok": True,
        "deleted": "session",
        "session_id": session_id,
        "user_id": user_id,
        "message_count": msg_result.rowcount or 0,
    }


def delete_user_by_username(db: Session, username: str) -> dict:
    username = (username or "").strip()
    if not username:
        raise CleanupError("昵称不能为空")

    user = db.scalars(select(User).where(User.username == username)).first()
    if user is not None and bool(getattr(user, "is_admin", False)):
        raise CleanupError("不能删除管理员账号", status_code=403)

    # 会话按账号 UUID 归属；兼容尚未迁移的昵称归属
    if user is not None:
        session_ids = list(
            db.scalars(
                select(ChatSession.id).where(
                    (ChatSession.user_id == user.id)
                    | (ChatSession.user_id == username)
                )
            ).all()
        )
    else:
        session_ids = list(
            db.scalars(select(ChatSession.id).where(ChatSession.user_id == username)).all()
        )

    if user is None and not session_ids:
        raise CleanupError("用户不存在，且无相关会话", status_code=404)

    message_count = 0
    if session_ids:
        db.execute(
            delete(MessageFeedback).where(MessageFeedback.session_id.in_(session_ids))
        )
        message_count = (
            db.execute(
                delete(ChatMessage).where(ChatMessage.session_id.in_(session_ids))
            ).rowcount
            or 0
        )
        db.execute(delete(ChatSession).where(ChatSession.id.in_(session_ids)))

    token_count = 0
    if user is not None:
        from app.services.invite_code import delete_invite_for_user

        delete_invite_for_user(db, user)
        token_count = (
            db.execute(delete(AuthToken).where(AuthToken.user_id == user.id)).rowcount
            or 0
        )
        db.execute(delete(User).where(User.id == user.id))
    else:
        token_count = (
            db.execute(delete(AuthToken).where(AuthToken.username == username)).rowcount
            or 0
        )

    db.commit()
    return {
        "ok": True,
        "deleted": "user",
        "username": username,
        "had_account": user is not None,
        "session_count": len(session_ids),
        "message_count": message_count,
        "token_count": token_count,
    }
