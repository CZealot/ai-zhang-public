import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.converters import to_history_messages
from app.dependencies import get_db, get_formal_user
from app.logging_config import session_id_var
from app.models.user import User
from app.repositories.feedback_repo import (
    delete_feedback,
    get_message_in_session,
    upsert_feedback,
)
from app.repositories.session_repo import get_session as get_chat_session
from app.schemas import (
    AchievementUnlockedItem,
    ChatFeedbackClearRequest,
    ChatFeedbackRequest,
    ChatFeedbackResponse,
    ChatInitResponse,
    ChatRecallRequest,
    ChatRecallResponse,
    ChatRequest,
    ChatResponse,
)
from app.services.achievements import (
    deliver_unlocks,
    unlock_many,
    unlocks_after_assistant_reply,
    unlocks_after_feedback,
)
from app.services.chat_service import generate_reply
from app.services.content_policy import (
    REFUSAL_REPLY,
    message_is_banned,
    record_policy_violation,
)
from app.services.history import append_message, get_history, get_or_create_session, recall_user_turn
from app.services.reply_format import normalize_assistant_answer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])


def _ensure_session_owner(db: Session, session_id: str, user: User) -> None:
    from app.services.session_owner import is_session_owner

    chat_session = get_chat_session(db, session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="session not found")
    if not is_session_owner(chat_session, user):
        raise HTTPException(status_code=403, detail="无权访问该会话")


def _ach_items(db: Session, user: User, raw: list[dict]) -> list[AchievementUnlockedItem]:
    return [AchievementUnlockedItem(**it) for it in deliver_unlocks(db, user, raw)]


@router.post("/chat/init", response_model=ChatInitResponse)
def chat_init(
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """创建新会话并写入欢迎语（归属当前登录用户）。"""
    settings = get_settings()
    session_id = get_or_create_session(db, None, user_id=user.id)
    session_id_var.set(session_id)
    welcome = settings.welcome_message
    record = append_message(
        db,
        session_id,
        "assistant",
        welcome,
        source="welcome",
    )
    unlocked = unlock_many(db, user, ["rebirth"])
    logger.info(
        "chat session initialized session_id=%s user=%s",
        session_id,
        user.username,
    )
    return ChatInitResponse(
        session_id=session_id,
        message_id=record["message_id"],
        welcome=welcome,
        unlocked_achievements=_ach_items(db, user, unlocked),
    )


@router.post("/chat", response_model=ChatResponse)
def chat(
    body: ChatRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """同步对话（非流式）。"""
    settings = get_settings()
    if len(body.message) > settings.message_max_length:
        raise HTTPException(status_code=400, detail="消息过长")

    if body.session_id:
        _ensure_session_owner(db, body.session_id, user)

    from app.services.auth_service import AuthError
    from app.services.rate_limit import ensure_hourly_rate_allowed

    try:
        ensure_hourly_rate_allowed(db, user)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    session_id = get_or_create_session(
        db,
        body.session_id,
        user_id=user.id,
    )
    session_id_var.set(session_id)

    user_record = append_message(db, session_id, "user", body.message)

    if message_is_banned(body.message):
        violation = record_policy_violation(
            db, user=user, message_preview=body.message
        )
        refuse = normalize_assistant_answer(REFUSAL_REPLY)
        assistant_record = append_message(
            db,
            session_id,
            "assistant",
            refuse,
            source="policy",
        )
        unlocked: list[dict] = []
        if violation.get("detention"):
            unlocked.extend(unlock_many(db, user, ["detention"]))
        unlocked.extend(
            unlocks_after_assistant_reply(
                db,
                user,
                session_id=session_id,
                user_message=body.message,
                answer=refuse,
                source="policy",
            )
        )
        logger.info(
            "chat refused by policy session_id=%s user=%s detention=%s",
            session_id,
            user.username,
            bool(violation.get("detention")),
        )
        records = get_history(db, session_id) or []
        return ChatResponse(
            session_id=session_id,
            message_id=assistant_record["message_id"],
            user_message_id=user_record["message_id"],
            answer=refuse,
            source="policy",
            history=to_history_messages(records),
            detention=bool(violation.get("detention")),
            detention_message=violation.get("detention_message"),
            unlocked_achievements=_ach_items(db, user, unlocked),
        )

    result = generate_reply(
        db,
        session_id,
        body.message,
        username=user.username,
        public_id=getattr(user, "public_id", None),
        is_admin=bool(user.is_admin),
    )
    assistant_record = append_message(
        db,
        session_id,
        "assistant",
        result.answer,
        source=result.source,
    )

    unlocked = unlocks_after_assistant_reply(
        db,
        user,
        session_id=session_id,
        user_message=body.message,
        answer=result.answer,
        source=result.source,
    )

    logger.info(
        "chat completed source=%s session_id=%s user=%s",
        result.source,
        session_id,
        user.username,
    )

    records = get_history(db, session_id) or []
    return ChatResponse(
        session_id=session_id,
        message_id=assistant_record["message_id"],
        user_message_id=user_record["message_id"],
        answer=result.answer,
        source=result.source,
        history=to_history_messages(records),
        unlocked_achievements=_ach_items(db, user, unlocked),
    )


@router.post("/chat/recall", response_model=ChatRecallResponse)
def chat_recall(
    body: ChatRecallRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """撤回最近一条用户消息及本轮助手回复，原文可回填输入框。"""
    _ensure_session_owner(db, body.session_id, user)
    try:
        result = recall_user_turn(
            db,
            session_id=body.session_id,
            user_message_id=body.message_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        logger.exception("chat recall failed")
        raise HTTPException(status_code=500, detail="撤回失败") from None

    unlocked = unlock_many(db, user, ["recall"])
    logger.info(
        "chat recalled session_id=%s user=%s message_id=%s deleted=%s",
        body.session_id,
        user.username,
        body.message_id,
        result.get("deleted_count"),
    )
    return ChatRecallResponse(
        **result,
        unlocked_achievements=_ach_items(db, user, unlocked),
    )


@router.post("/chat/feedback", response_model=ChatFeedbackResponse)
def chat_feedback(
    body: ChatFeedbackRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """对助手消息的有用/无用反馈。"""
    _ensure_session_owner(db, body.session_id, user)
    message = get_message_in_session(db, body.session_id, body.message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="message not found in session")
    if message.role != "assistant":
        raise HTTPException(status_code=400, detail="feedback only for assistant messages")

    try:
        row = upsert_feedback(
            db,
            session_id=body.session_id,
            message_id=body.message_id,
            rating=body.rating,
            reason=body.reason,
            comment=body.comment,
        )
        db.commit()
        db.refresh(row)
    except Exception:
        db.rollback()
        logger.exception("chat feedback failed")
        raise HTTPException(status_code=500, detail="failed to save feedback") from None

    unlocked = unlocks_after_feedback(db, user, rating=body.rating, cleared=False)
    return ChatFeedbackResponse(
        ok=True,
        feedback_id=row.id,
        message_id=body.message_id,
        rating=body.rating,  # type: ignore[arg-type]
        cleared=False,
        unlocked_achievements=_ach_items(db, user, unlocked),
    )


@router.post("/chat/feedback/clear", response_model=ChatFeedbackResponse)
def chat_feedback_clear(
    body: ChatFeedbackClearRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_formal_user),
):
    """取消某条助手消息的点赞/点踩。"""
    _ensure_session_owner(db, body.session_id, user)
    message = get_message_in_session(db, body.session_id, body.message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="message not found in session")

    try:
        delete_feedback(db, message_id=body.message_id)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("chat feedback clear failed")
        raise HTTPException(status_code=500, detail="failed to clear feedback") from None

    return ChatFeedbackResponse(
        ok=True,
        feedback_id=None,
        message_id=body.message_id,
        rating=None,
        cleared=True,
        unlocked_achievements=[],
    )
