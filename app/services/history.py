from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import ChatMessage
from app.repositories.feedback_repo import feedback_ratings_by_session
from app.repositories.message_repo import add_message as repo_add_message
from app.repositories.message_repo import delete_messages_by_ids
from app.repositories.message_repo import get_messages
from app.repositories.session_repo import create_session
from app.repositories.session_repo import get_session as get_chat_session
from app.repositories.session_repo import list_sessions as repo_list_sessions
from app.repositories.session_repo import touch_session
from app.timefmt import format_dt


def create_session_id() -> str:
    return str(uuid4())


def message_to_record(
    message: ChatMessage,
    *,
    feedback_rating: str | None = None,
) -> dict:
    return {
        "message_id": message.id,
        "role": message.role,
        "content": message.content,
        "created_at": format_dt(message.created_at),
        "source": message.source,
        "feedback_rating": feedback_rating,
    }


def get_or_create_session(
    db: Session,
    session_id: str | None,
    user_id: str = "anonymous",
) -> str:
    if session_id:
        existing = get_chat_session(db, session_id)
        if existing is not None:
            return existing.id
        chat_session = create_session(db, user_id=user_id, session_id=session_id)
    else:
        chat_session = create_session(db, user_id=user_id)

    db.commit()
    return chat_session.id


def append_message(
    db: Session,
    session_id: str,
    role: str,
    content: str,
    **extra,
) -> dict:
    source = extra.pop("source", None)
    message_id = extra.pop("message_id", None)
    try:
        message = repo_add_message(
            db,
            session_id,
            role,
            content,
            source=source,
            message_id=message_id,
            **extra,
        )
        chat_session = get_chat_session(db, session_id)
        if chat_session is not None:
            touch_session(db, chat_session)
        db.commit()
        db.refresh(message)
        return message_to_record(message)
    except Exception:
        db.rollback()
        raise


def get_history(db: Session, session_id: str) -> list[dict] | None:
    if get_chat_session(db, session_id) is None:
        return None
    messages = get_messages(db, session_id)
    ratings = feedback_ratings_by_session(db, session_id)
    return [
        message_to_record(
            message,
            feedback_rating=ratings.get(message.id) if message.role == "assistant" else None,
        )
        for message in messages
    ]


def recall_user_turn(
    db: Session,
    *,
    session_id: str,
    user_message_id: str,
) -> dict:
    """撤回最近一条用户消息及其后的助手回复；不留存该轮对话。"""
    messages = get_messages(db, session_id)
    if not messages:
        raise ValueError("会话中没有可撤回的消息")

    target_idx = None
    for i, msg in enumerate(messages):
        if msg.id == user_message_id:
            target_idx = i
            break
    if target_idx is None:
        raise ValueError("消息不存在")

    target = messages[target_idx]
    if target.role != "user":
        raise ValueError("只能撤回自己发送的消息")

    last_user_idx = max(
        (i for i, m in enumerate(messages) if m.role == "user"),
        default=-1,
    )
    if target_idx != last_user_idx:
        raise ValueError("只能撤回最近一条发送的消息")

    to_delete = messages[target_idx:]
    ids = [m.id for m in to_delete]
    content = target.content or ""
    delete_messages_by_ids(db, session_id=session_id, message_ids=ids)
    chat_session = get_chat_session(db, session_id)
    if chat_session is not None:
        touch_session(db, chat_session)
    db.commit()
    return {
        "ok": True,
        "session_id": session_id,
        "recalled_message_id": user_message_id,
        "content": content,
        "deleted_count": len(ids),
    }


def list_sessions(
    db: Session,
    user_id: str | None = None,
    user_ids: list[str] | None = None,
) -> list[dict]:
    return repo_list_sessions(db, user_id=user_id, user_ids=user_ids)
