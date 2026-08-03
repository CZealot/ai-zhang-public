"""聊天编排：人格提示词 + LLM（无知识库）。"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.services.history import get_history
from app.services.llm import LLMError, chat_completion, is_llm_configured
from app.services.owner_status import format_status_for_prompt
from app.services.prompt import build_chat_messages
from app.services.reply_format import normalize_assistant_answer

logger = logging.getLogger(__name__)

FALLBACK_REPLY = (
    "。。。坏了\n如果你看到这条消息，就说明我因为某些原因宕机了。\n如果你还想继续聊天的话，那就快去消息轰炸陶寒，让他修bug吧。"
)


@dataclass
class ChatResult:
    answer: str
    source: str


def generate_reply(
    db: Session,
    session_id: str,
    user_message: str,
    *,
    username: str | None = None,
    public_id: str | None = None,
    is_admin: bool = False,
) -> ChatResult:
    settings = get_settings()
    history = get_history(db, session_id) or []

    if not is_llm_configured():
        logger.warning("LLM not configured, using fallback")
        return ChatResult(answer=FALLBACK_REPLY, source="fallback")

    from app.services.prompt import format_user_identity_for_prompt

    status_block = format_status_for_prompt(db)
    identity_block = format_user_identity_for_prompt(
        username=username,
        public_id=public_id,
        is_admin=is_admin,
    )
    messages = build_chat_messages(
        history,
        user_message,
        owner_status_block=status_block,
        user_identity_block=identity_block,
    )
    try:
        result = chat_completion(messages)
        try:
            from app.services.llm_usage import record_llm_usage

            record_llm_usage(
                db,
                model=result.model,
                username=username,
                session_id=session_id,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                prompt_cache_hit_tokens=result.prompt_cache_hit_tokens,
                prompt_cache_miss_tokens=result.prompt_cache_miss_tokens,
            )
        except Exception:
            logger.exception("record llm usage failed")
            db.rollback()
        answer = normalize_assistant_answer(result.content)
        return ChatResult(answer=answer, source="llm")
    except LLMError:
        logger.exception(
            "LLM failed session_id=%s model=%s",
            session_id,
            settings.llm_model,
        )
        return ChatResult(answer=FALLBACK_REPLY, source="fallback")
