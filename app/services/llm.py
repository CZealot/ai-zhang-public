"""大模型 API 封装（DeepSeek OpenAI 兼容格式）。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

# 上游过载 / 临时不可用 / 限流：值得短退避后重试
_RETRYABLE_STATUS = frozenset({429, 502, 503})


class LLMError(Exception):
    """LLM 调用失败。"""


@dataclass
class ChatCompletionResult:
    content: str
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0


def is_llm_configured() -> bool:
    return get_settings().llm_configured


def _chat_request_payload(messages: list[dict[str, str]]) -> dict:
    settings = get_settings()
    payload: dict = {
        "model": settings.llm_model,
        "messages": messages,
        "max_tokens": settings.llm_max_tokens,
        "stream": False,
        # DeepSeek V4：陪聊默认关闭 thinking
        "thinking": {
            "type": "enabled" if settings.llm_thinking_enabled else "disabled",
        },
    }
    # thinking 关闭时 temperature 生效；开启时 API 会忽略
    if not settings.llm_thinking_enabled:
        payload["temperature"] = settings.llm_temperature
    return payload


def _chat_request_headers() -> dict[str, str]:
    settings = get_settings()
    return {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }


def _chat_completions_url() -> str:
    settings = get_settings()
    return f"{settings.llm_api_base.rstrip('/')}/chat/completions"


def chat_completion(messages: list[dict[str, str]]) -> ChatCompletionResult:
    """调用 Chat Completions，返回文本与用量。"""
    settings = get_settings()
    if not settings.llm_configured:
        raise LLMError("LLM API Key 未配置")

    url = _chat_completions_url()
    headers = _chat_request_headers()
    payload = _chat_request_payload(messages)

    max_attempts = max(1, int(settings.llm_retry_max_attempts))
    backoff = max(0.0, float(settings.llm_retry_backoff_seconds))
    data: dict | None = None

    try:
        with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
            for attempt in range(1, max_attempts + 1):
                response = client.post(url, headers=headers, json=payload)
                status = response.status_code
                if status in _RETRYABLE_STATUS and attempt < max_attempts:
                    wait_s = backoff * attempt
                    logger.warning(
                        "LLM HTTP %s (attempt %s/%s), retry in %.1fs: %s",
                        status,
                        attempt,
                        max_attempts,
                        wait_s,
                        (response.text or "")[:200],
                    )
                    if wait_s > 0:
                        time.sleep(wait_s)
                    continue
                response.raise_for_status()
                data = response.json()
                break
    except httpx.TimeoutException as exc:
        raise LLMError("LLM 请求超时") from exc
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:300] if exc.response else str(exc)
        raise LLMError(f"LLM HTTP 错误 {exc.response.status_code}: {detail}") from exc
    except httpx.RequestError as exc:
        raise LLMError(f"LLM 网络错误: {exc}") from exc

    if data is None:
        raise LLMError("LLM 请求失败（无响应）")

    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"LLM 响应缺少 content: {data}") from exc

    if not content or not str(content).strip():
        raise LLMError("LLM 返回空内容")

    usage = data.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(
        usage.get("total_tokens") or (prompt_tokens + completion_tokens)
    )
    cache_hit = int(usage.get("prompt_cache_hit_tokens") or 0)
    cache_miss = int(usage.get("prompt_cache_miss_tokens") or 0)
    if cache_hit == 0 and cache_miss == 0 and prompt_tokens > 0:
        cache_miss = prompt_tokens
    elif cache_hit + cache_miss < prompt_tokens and cache_miss == 0:
        cache_miss = max(0, prompt_tokens - cache_hit)
    model = str(data.get("model") or settings.llm_model)

    logger.info(
        "LLM completion ok model=%s chars=%d tokens=%d hit=%d miss=%d thinking=%s",
        model,
        len(content),
        total_tokens,
        cache_hit,
        cache_miss,
        settings.llm_thinking_enabled,
    )
    return ChatCompletionResult(
        content=str(content).strip(),
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        prompt_cache_hit_tokens=cache_hit,
        prompt_cache_miss_tokens=cache_miss,
    )
