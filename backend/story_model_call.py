"""Shared standard-library non-streaming text call for author-controlled AI drafts.

Reuses `backend.model_settings.resolve_agent_endpoint` so provider selection,
API-key lookup, and `local-openai` empty-key semantics stay consistent with the
main Agent runtime. Errors are always explicit — never fabricate model success.
"""

from __future__ import annotations

import json
import socket
import time
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request

from .model_settings import ProviderUnavailable, resolve_agent_endpoint

_TRANSIENT_HTTP_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class ModelCallError(RuntimeError):
    """Explicit failure raised when calling the project's configured model."""

    def __init__(self, code: str, message: str, http_status: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _chat_completions_url(base_url: str) -> str:
    cleaned = base_url.strip().rstrip("/")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    return f"{cleaned}/chat/completions"


def _extract_choice_text(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    message = first.get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return "".join(parts).strip()
    return ""


def call_configured_model_text(
    store: Any,
    *,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.2,
    max_tokens: int = 800,
    json_mode: bool = False,
    max_retries: int = 2,
    retry_backoff_seconds: float = 0.8,
) -> dict[str, str]:
    """Call the project's configured OpenAI-compatible chat endpoint synchronously."""
    try:
        endpoint = resolve_agent_endpoint(store)
    except ProviderUnavailable as exc:
        raise ModelCallError("provider_unavailable", str(exc) or "未配置可用模型服务。", 503) from exc

    url = _chat_completions_url(endpoint["base_url"])
    body: dict[str, Any] = {
        "model": endpoint["model"],
        "stream": False,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "Yanxu/0.6.4a1",
    }
    api_key = str(endpoint.get("api_key") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    timeout = max(1.0, float(endpoint.get("timeout_seconds") or 30.0))
    payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
    retries = max(0, int(max_retries))
    backoff = max(0.0, float(retry_backoff_seconds))
    raw_bytes: bytes = b""

    for attempt in range(retries + 1):
        request = urllib_request.Request(
            url,
            data=payload_bytes,
            headers=headers,
            method="POST",
        )
        try:
            with urllib_request.urlopen(request, timeout=timeout) as response:
                raw_bytes = response.read(512 * 1024)
            break
        except (TimeoutError, socket.timeout) as exc:
            raise ModelCallError("provider_timeout", f"模型请求超时（>{int(timeout)}s）。", 504) from exc
        except urllib_error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(400).decode("utf-8", errors="replace").strip()
            except OSError:
                detail = ""
            if exc.code in _TRANSIENT_HTTP_STATUS_CODES and attempt < retries:
                time.sleep(backoff * (2**attempt))
                continue
            raise ModelCallError(
                "provider_failed",
                f"模型服务返回 HTTP {exc.code}" + (f"：{detail[:200]}" if detail else "。"),
                502,
            ) from exc
        except urllib_error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
                raise ModelCallError("provider_timeout", f"模型请求超时（>{int(timeout)}s）。", 504) from exc
            if attempt < retries:
                time.sleep(backoff * (2**attempt))
                continue
            raise ModelCallError("provider_failed", f"无法连接模型服务：{reason}", 502) from exc
        except OSError as exc:
            if attempt < retries:
                time.sleep(backoff * (2**attempt))
                continue
            raise ModelCallError("provider_failed", f"模型请求网络错误：{exc}", 502) from exc

    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelCallError("provider_invalid_output", "模型返回了无效的 JSON 响应。", 502) from exc

    text = _extract_choice_text(payload)
    if not text:
        raise ModelCallError("provider_invalid_output", "模型返回了空内容。", 502)

    return {
        "text": text,
        "model": str(endpoint["model"]),
        "provider": str(endpoint["provider"]),
    }
