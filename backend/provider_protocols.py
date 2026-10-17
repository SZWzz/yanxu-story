"""Provider API protocol routing derived from model catalog declarations."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

OPENAI_CHAT_COMPLETIONS = "openai-chat-completions"
OPENAI_RESPONSES = "openai-responses"
ANTHROPIC_MESSAGES = "anthropic-messages"

ENDPOINT_KINDS = frozenset({OPENAI_CHAT_COMPLETIONS, OPENAI_RESPONSES, ANTHROPIC_MESSAGES})
ENDPOINT_PATHS = {
    OPENAI_CHAT_COMPLETIONS: "/chat/completions",
    OPENAI_RESPONSES: "/responses",
    ANTHROPIC_MESSAGES: "/messages",
}

_ENDPOINT_KIND_BY_SUFFIX = (
    ("/chat/completions", OPENAI_CHAT_COMPLETIONS),
    ("/responses", OPENAI_RESPONSES),
    ("/messages", ANTHROPIC_MESSAGES),
)
_API_SUFFIXES = tuple(path for path, _kind in _ENDPOINT_KIND_BY_SUFFIX) + ("/models",)


def normalize_endpoint_kind(value: Any, *, fallback: str = OPENAI_CHAT_COMPLETIONS) -> str:
    candidate = str(value or "").strip().lower()
    aliases = {
        "openai-completions": OPENAI_CHAT_COMPLETIONS,
        "chat-completions": OPENAI_CHAT_COMPLETIONS,
        "completions": OPENAI_CHAT_COMPLETIONS,
        "responses": OPENAI_RESPONSES,
        "messages": ANTHROPIC_MESSAGES,
    }
    candidate = aliases.get(candidate, candidate)
    return candidate if candidate in ENDPOINT_KINDS else fallback


def default_endpoint_kind(model_id: str) -> str:
    """Use the community provider's safe fallback when catalog routes are absent."""

    model = str(model_id or "").strip().lower()
    family = model.rsplit("/", 1)[-1]
    if family.startswith("claude") or model.startswith("anthropic/"):
        return ANTHROPIC_MESSAGES
    return OPENAI_CHAT_COMPLETIONS


def endpoint_kind_for_model(model_id: str, supported_endpoints: Any) -> str | None:
    """Resolve the model's advertised API route, with a family fallback if absent.

    A catalog row with an explicit but unsupported route is rejected. Silently
    routing it to a different endpoint would turn stale metadata into a 400.
    """

    if not isinstance(supported_endpoints, list) or not supported_endpoints:
        return default_endpoint_kind(model_id)

    supported: set[str] = set()
    for raw_endpoint in supported_endpoints:
        if not isinstance(raw_endpoint, str):
            continue
        path = urlsplit(raw_endpoint.strip()).path.rstrip("/").lower()
        for suffix, kind in _ENDPOINT_KIND_BY_SUFFIX:
            if path.endswith(suffix):
                supported.add(kind)
                break
    if not supported:
        return None

    default = default_endpoint_kind(model_id)
    # Claude is Messages-only on this provider. For other models, prefer
    # Responses whenever the catalog advertises it; Chat Completions remains
    # the fallback for models whose catalog lacks route metadata.
    if default == ANTHROPIC_MESSAGES and default in supported:
        return default
    if OPENAI_RESPONSES in supported:
        return OPENAI_RESPONSES
    if OPENAI_CHAT_COMPLETIONS in supported:
        return OPENAI_CHAT_COMPLETIONS
    if ANTHROPIC_MESSAGES in supported:
        return ANTHROPIC_MESSAGES
    return None


def agent_endpoint_kind_for_model(
    provider: str,
    model_id: str,
    configured_endpoint_kind: Any,
) -> str:
    """Choose the Agent wire that exposes incremental DeepSeek reasoning text.

    DeepSeek's Chat Completions wire carries the dedicated ``reasoning_content``
    channel in streamed deltas. Prefer that wire for Command Code DeepSeek Agent
    turns so the Thinking panel can render the provider's incremental events.
    """

    selected = normalize_endpoint_kind(configured_endpoint_kind)
    model = str(model_id or "").strip().lower()
    if (
        str(provider or "").strip().lower() == "command-code"
        and model.startswith("deepseek/")
        and selected == OPENAI_RESPONSES
    ):
        return OPENAI_CHAT_COMPLETIONS
    return selected


def endpoint_path_for_kind(endpoint_kind: Any) -> str:
    kind = normalize_endpoint_kind(endpoint_kind)
    return ENDPOINT_PATHS[kind]


def api_base_url(value: str) -> str:
    """Remove a full API route from a saved URL before adding the chosen route."""

    normalized = str(value or "").strip().rstrip("/")
    lower = normalized.lower()
    for suffix in _API_SUFFIXES:
        if lower.endswith(suffix):
            normalized = normalized[: -len(suffix)].rstrip("/")
            break
    return normalized
