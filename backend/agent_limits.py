"""Shared aggregate budgets for Agent v2 values and public projections.

The important detail here is that budgets apply to the serialized payload as a
whole.  Per-leaf truncation is not sufficient for nested tool results because
many individually small values can still produce an unbounded response.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

MAX_AGENT_PROMPT_CHARS = 20_000

# ── 秘密要在离开进程之前红掉 ────────────────────────────────────────────────────
# 为什么放在这里：这个模块已经管「值与公开投影的外发预算」（大小、深度、截断），
# 凭据脱敏是同一家族 —— 管的是「同样的值，哪一种字符不许出去」。
#
# 它挡不住什么，说清楚比含糊更省事：这是**形状**匹配，不是语义识别。一条被截成两半、
# 换成自定义前缀、或者编码过（base64）的秘密它认不出来。所以策略那一半才是主防线 ——
# provider 的错误正文**不整段外发**（`provider.error_preview`：红过 + 截断 + 不可反推的摘要），
# 这里的红只是「就算有人以后又把正文塞进消息里，凭据也过不去」的第二道。
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # 先吃 URL 里的 userinfo（`https://user:pass@host`），否则键形状那一条会剩下用户名
    (re.compile(r"(?i)\b(https?://)[^\s/@:]+:[^\s@/]+@"), r"\1[redacted credential]@"),
    (re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{6,}"), "[redacted credential]"),
    (re.compile(r"\b(?:sk|pk|xox[abprs]?|ghp|gho|ghs|github_pat|ya29)[-_][A-Za-z0-9]{4,}[A-Za-z0-9_-]*"),
     "[redacted credential]"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}\b"), "[redacted credential]"),
    (re.compile(r"(?i)\b(api[-_]?key|access[-_]?token|secret[-_]?key|client[-_]?secret|authorization|password)"
                r"(\s*[:=]\s*)([\"']?)(?!\[redacted)[^\s\"',;}&]{4,}"), r"\1\2\3[redacted]"),
)


def redact_secrets(value: object) -> str:
    """把已知形状的凭据从自由文本里换掉，其余内容原样保留。"""
    text = str(value if value is not None else "")
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def serialized_size(value: Any) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str))
    except (TypeError, ValueError, OverflowError):
        return len(json.dumps(str(value), ensure_ascii=False, separators=(",", ":")))


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _fit_string(value: str, limit: int) -> str:
    if len(_dump(value)) <= limit:
        return value
    marker = "…"
    if limit <= len(_dump(marker)):
        return ""
    low, high = 0, len(value)
    while low < high:
        middle = (low + high + 1) // 2
        candidate = value[:middle] + marker
        if len(_dump(candidate)) <= limit:
            low = middle
        else:
            high = middle - 1
    return value[:low] + marker


def _fallback(limit: int) -> Any:
    # This envelope remains useful to callers and is small enough for all
    # normal tool/event budgets.  For an unusually tiny budget, null is the
    # only valid JSON value we can guarantee will fit.
    envelope = {"truncated": True}
    return envelope if serialized_size(envelope) <= limit else None


def _fit(value: Any, limit: int) -> Any:
    if serialized_size(value) <= limit:
        return value
    if isinstance(value, str):
        return _fit_string(value, limit)
    if isinstance(value, Mapping):
        items = list(value.items())
        while items:
            candidate = {str(key): item for key, item in items}
            if serialized_size(candidate) <= limit:
                return candidate
            # Drop the largest/last value first.  The value has already been
            # recursively bounded, so this converges without a deep walk.
            items.pop()
        return _fallback(limit)
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, str)):
        items = list(value)
        while items:
            candidate = items[:]
            if serialized_size(candidate) <= limit:
                return candidate
            items.pop()
        return _fallback(limit)
    return _fallback(limit)


def bounded_value(value: Any, max_chars: int) -> Any:
    """Return a JSON-safe value whose serialized representation is bounded."""

    limit = max(32, int(max_chars))
    if serialized_size(value) <= limit:
        return value
    if isinstance(value, str):
        return _fit_string(value, limit)
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            candidate_key = json.dumps(key_text, ensure_ascii=False, separators=(",", ":"))
            remaining = limit - serialized_size(result) - len(candidate_key) - 3
            if remaining < 32:
                break
            result[key_text] = bounded_value(item, remaining)
            if serialized_size(result) > limit:
                result[key_text] = _fit(result[key_text], max(32, remaining // 2))
            if serialized_size(result) > limit:
                result.pop(key_text, None)
                break
        return _fit(result, limit)
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, str)):
        result: list[Any] = []
        for item in value:
            remaining = limit - serialized_size(result) - 2
            if remaining < 32:
                break
            result.append(bounded_value(item, remaining))
            if serialized_size(result) > limit:
                result[-1] = _fit(result[-1], max(32, remaining // 2))
            if serialized_size(result) > limit:
                result.pop()
                break
        return _fit(result, limit)
    return _fallback(limit)


def payload_too_large(limit: int) -> dict[str, Any]:
    return {"error": "payload_too_large", "limit": int(limit)}
