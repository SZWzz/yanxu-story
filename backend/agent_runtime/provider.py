"""0.6.0 P06：OpenAI Chat Completions 形状的 Provider Adapter（core 的 `StreamFn` 注入点）。

职责边界（计划 §80）：**一次调用 = 一次模型请求 + 一次流解析**。工具循环在
`backend/agent_core/agent_loop.py`，这里再藏一个循环就会有两个真相。

三条刻意的选择：

1. **只用标准库。** 仓库里早就有同一条协议的 stdlib 客户端（`ai.py:627`
   `OpenAICompatibleProvider`），而 `httpx`/`httpx2` 都只是未声明的传递依赖
   （perf §2.5 实测干净环境 `import httpx` 失败）。P10 已经把 PydanticAI 移出依赖，
   这一格保持只有标准库：`import backend.main` 在只装 `requirements.txt` 的干净环境里通过。
2. **不抛错，一律走终态。** 上游契约是「失败写在 `stopReason` + `errorMessage` 上」
   （P01 契约范围 §1.4）。抛出去会让宿主要区分「实现坏了」与「provider 坏了」，
   而 unknown/cancel/失败三类事实必须由同一形状表达。
3. **工具集从 transcript 推导**（`get_current_tools`），不从宿主工具表拿。计划的 §4.1 说
   transcript 是 LLM 边界的唯一真相；从别处取 tools 就是那条契约的破口。

凭据仍留在宿主：本模块接受 `api_key` / `get_api_key`，但**不**自己读配置或 vault。
真 Provider 可用性按计划 §8 第 4 条单独报告，这里只有 fixture。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import queue
import re
import socket
import threading
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

from backend.agent_core.messages import content_text, get_current_tools
from backend.agent_harness import PROMPT_CACHE_BOUNDARY_MARKER
from backend.agent_limits import redact_secrets
from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ThinkingContent,
    ToolCall,
    Usage,
)

from backend.ai import CLIENT_IDENTITY_HEADERS, _opencode_go_reasoning_fields, _validate_base_url, normalize_provider_name
from backend.provider_openai import (
    COMMAND_CODE_SESSION_HEADER,
    _storyide_session_id,
    _valid_session_id,
    supports_binary_thinking_mode,
)
from backend.provider_protocols import (
    ANTHROPIC_MESSAGES,
    OPENAI_CHAT_COMPLETIONS,
    OPENAI_RESPONSES,
    api_base_url,
    default_endpoint_kind,
    endpoint_path_for_kind,
    normalize_endpoint_kind,
)
from ..agent_context_policy import (
    ContextPolicy,
    DEFAULT_RESERVE_TOKENS,
    DEFAULT_SAFETY_TOKENS,
    resolve_context_policy,
)
from .request_budget import BudgetRejectedStream, RequestBudgetExceeded, inspect_request_budget
from .stream_diagnostics import StreamDiagnostics
from .compact_tools import ToolProjection, project_tools

__all__ = [
    "CAPABILITY_MATRIX",
    "PROVIDER_FAILURE_CODES",
    "OpenAICompatStream",
    "OpenAICompatStreamFn",
    "ProviderCapability",
    "capability_for",
    "classify_http_failure",
    "provider_failure",
]

PROTOCOL = "openai-chat-completions"
MAX_ERROR_BODY_CHARS = 400
MAX_ERROR_MESSAGE_CHARS = 600
# Limit one SSE line and the data lines buffered until a blank separator.
# Long chapters can still stream through any number of complete events.
MAX_SSE_EVENT_BYTES = 16 * 1024 * 1024

# 作者界面按这一格决定给哪句话、哪颗按钮（稍后重试 / 换 Key / 补额度）。它 0.4.0 就存在，
# 那时挂在旧引擎的异常类型上；P10 移除旧循环时搬到这里，代码一个没改。
_CREDITS_MARKERS = ("creditserror", "insufficient balance", "insufficient credits")
_CONTEXT_OVERFLOW_CODES = frozenset(
    {
        "context_length_exceeded",
        "context_window_exceeded",
        "context_overflow",
        "input_too_long",
    }
)


def _is_structured_context_overflow(error: Any) -> bool:
    """Accept only explicit protocol codes/types; never infer overflow from prose."""
    if not isinstance(error, Mapping):
        return False
    code = str(error.get("code") or "").strip().lower()
    error_type = str(error.get("type") or "").strip().lower()
    return code in _CONTEXT_OVERFLOW_CODES or error_type in _CONTEXT_OVERFLOW_CODES


def _context_overflow_guidance() -> str:
    return "模型服务明确报告上下文超出窗口；系统会尝试压缩后重发本次请求。"


def classify_http_failure(status: int, body_text: str = "") -> tuple[str, str]:
    """HTTP 那一格 → `(机器可读代码, 作者读得到的那句中文)`。

    顺序与旧引擎一致：**先看正文里的额度信号**，再看状态码。很多 relay 用 402 之外的状态
    报欠费（429 也见过），只看状态码会把「补额度」报成「稍后重试」。
    """
    lower = str(body_text or "").lower()
    if any(marker in lower for marker in _CREDITS_MARKERS):
        return (
            "provider_credits_exhausted",
            "模型服务已识别当前 Key，但账户额度不足，请补充额度或更换 provider。",
        )
    # HTTP 413 is also used for body-size limits, so it is deliberately not
    # considered recoverable.  A 400/422 requires an exact structured code or
    # type; message text such as "context length" is not enough evidence.
    if status in {400, 422}:
        try:
            payload = json.loads(body_text)
        except (TypeError, ValueError):
            payload = None
        error = payload.get("error") if isinstance(payload, Mapping) else None
        if _is_structured_context_overflow(error):
            return "provider_context_overflow", _context_overflow_guidance()
    if status == 429:
        return "provider_rate_limited", "模型服务请求过于频繁，请稍后重试。"
    if status in {401, 403}:
        return (
            "provider_auth_failed",
            f"模型服务认证失败（HTTP {status}），请检查当前 provider 的 API key、接口地址和请求头。",
        )
    if status == 404:
        return (
            "provider_model_or_endpoint_not_found",
            "模型或 provider 接口不存在（HTTP 404），请检查模型名称和接口地址。",
        )
    if status == 400:
        return (
            "provider_bad_request",
            "provider 拒绝了请求（HTTP 400），请检查模型、推理设置和请求格式。",
        )
    return "provider_failed", f"模型服务返回错误（HTTP {status}），请稍后重试。"


# `provider_failure` 的入参表：读流那一侧的失败种类。终态事件的形状（计划 §4.4）不变，
# 变的只是「失败说什么」 —— 以前是散文，现在是 `代码: 作者读得懂的一句`。
PROVIDER_FAILURE_CODES = frozenset(
    {
        "provider_credits_exhausted",
        "provider_rate_limited",
        "provider_auth_failed",
        "provider_model_or_endpoint_not_found",
        "provider_bad_request",
        "provider_context_overflow",
        "request_budget_exceeded",
        "provider_timeout",
        # 运行期限到点：与包内 PTR-R2 的 `max_runtime_exceeded` 同一套词汇。
        "max_runtime_exceeded",
        "provider_unavailable",
        "provider_failed",
    }
)


def provider_failure(kind: str, detail: str = "") -> str:
    """拼出终态事件里那一条 `error_message`。

    冒号前是代码、冒号后是给人看的话 —— 宿主服务层按这一格取代码（`runner._finish`），
    所以格式必须唯一：`f"{code}: {人话}（技术细节）"`。
    """
    if kind not in PROVIDER_FAILURE_CODES:
        raise ValueError(f"未登记的 provider 失败代码 {kind!r}")
    text = str(detail or "").strip()
    return f"{kind}: {text}" if text else f"{kind}:"
_FINISH_TO_STOP = {
    "stop": StopReason.STOP,
    "end": StopReason.STOP,
    "tool_calls": StopReason.TOOL_USE,
    "function_call": StopReason.TOOL_USE,
    "length": StopReason.LENGTH,
    "content_filter": StopReason.STOP,
}


@dataclass(frozen=True)
class ProviderCapability:
    """一个品牌在**这条协议上**的能力。未知一律按不支持处理。"""

    provider: str
    protocol: str = PROTOCOL
    supports_streaming: bool = True
    supports_tools: bool = True
    reasoning_source: str = "wire_field"
    endpoint_is_configurable: bool = True
    notes: str = ""


CAPABILITY_MATRIX: tuple[ProviderCapability, ...] = (
    ProviderCapability("openai", notes="reasoning_effort 走顶层字段"),
    ProviderCapability("deepseek", notes="reasoning_effort 走顶层字段"),
    ProviderCapability("glm", notes="reasoning_effort 走顶层字段"),
    ProviderCapability("minimax", notes="reasoning_effort 走顶层字段"),
    ProviderCapability("grok", notes="reasoning_effort 走顶层字段"),
    ProviderCapability("openai-compatible", notes="自配端点，能力按声明走"),
    ProviderCapability("opencode-go", reasoning_source="provider_specific",
                       notes="reasoning 字段与 thinking 开关由 ai.py 的映射决定；部分模型拒 response_format"),
    ProviderCapability("command-code", reasoning_source="wire_field",
                       notes="CommandCode Chat Completions 使用 reasoning_effort 顶层字段"),
    ProviderCapability("qwen", reasoning_source="none", notes="通义千问 OpenAI 兼容端点；推理字段待实测"),
    ProviderCapability("qwen-coding", reasoning_source="none", notes="通义千问 Coding Plan；推理字段待实测"),
    ProviderCapability("qwen-token", reasoning_source="none", notes="通义千问 Token Plan；推理字段待实测"),
    ProviderCapability("kimi", reasoning_source="none", notes="Kimi OpenAI 兼容端点；推理字段待实测"),
    ProviderCapability("kimi-coding", reasoning_source="none", notes="Kimi For Coding；推理字段待实测"),
    ProviderCapability("doubao", reasoning_source="none", notes="火山方舟 OpenAI 兼容端点；推理字段待实测"),
    ProviderCapability("doubao-coding", reasoning_source="none", notes="火山方舟 Coding Plan；推理字段待实测"),
    ProviderCapability("glm-coding", reasoning_source="wire_field", notes="GLM Coding Plan 使用 reasoning_effort 顶层字段"),
)
_UNKNOWN = ProviderCapability("unknown", reasoning_source="none", notes="品牌不在矩阵里，按最保守形状发送")


def capability_for(provider: str) -> ProviderCapability:
    name = normalize_provider_name(provider) if provider else ""
    for row in CAPABILITY_MATRIX:
        if row.provider == name:
            return row
    return replace(_UNKNOWN, provider=name or "unknown")


_TOOL_ALIAS_PREFIX = "yanxu_tool_"


def _wire_tool_name(name: str) -> str:
    """Keep canonical identities in the host; use a stable portable name on the wire.

    Reserve the alias namespace too: an actual tool named like an alias must
    never take another tool's identity. Names do not depend on declaration order
    or the current tool subset, so restored/removed calls replay identically.
    """
    if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) and not name.startswith(_TOOL_ALIAS_PREFIX):
        return name
    return _TOOL_ALIAS_PREFIX + hashlib.sha256(name.encode("utf-8")).hexdigest()[:48]


def _tool_name_map(transcript: list[Any]) -> dict[str, str]:
    """Request-local reverse map; fail closed on any alias collision."""
    names = [tool.name for tool in get_current_tools(transcript)]
    names.extend(
        block.name
        for message in transcript if getattr(message, "role", None) == "assistant"
        for block in (getattr(message, "content", ()) or ())
        if getattr(block, "type", None) == "toolCall"
    )
    inverse: dict[str, str] = {}
    for name in names:
        alias = _wire_tool_name(name)
        if alias in inverse and inverse[alias] != name:
            raise ValueError("Provider tool name alias collision")
        inverse[alias] = name
    return inverse


@dataclass
class _Parser:
    """SSE → core 帧的解析状态。"""

    model_id: str
    provider: str
    api: str = "openai-chat-completions"
    tool_names: dict[str, str] = field(default_factory=dict)
    projection: ToolProjection | None = None
    text: list[str] = field(default_factory=list)
    thinking: list[str] = field(default_factory=list)
    calls: dict[int, dict[str, Any]] = field(default_factory=dict)
    usage: Usage = field(default_factory=Usage)
    raw_finish: str | None = None
    saw_frame: bool = False
    # 一帧**可以带多条增量**：真 provider（2026-09-25 实测 NVIDIA 的 `z-ai/glm-5.3-flash`）
    # 会在一帧里同时送 `content` 与 `reasoning_content`。这里以前是一个槽
    # （`delta_kind` / `delta_text`），后贴的 thinking 把正文覆盖掉 → 流式界面一个字都不出，
    # 全文只在终态出现。槽换成列表，两条通道各留各的。
    deltas: list[tuple[str, str]] = field(default_factory=list)
    protocol_state: dict[str, Any] = field(default_factory=dict)

    def apply(self, payload: Mapping[str, Any]) -> None:
        self.saw_frame = True
        if isinstance(payload.get("usage"), Mapping):
            self.usage = _merge_usage(self.usage, _usage_from(payload["usage"]))
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return
        choice = choices[0] if isinstance(choices[0], Mapping) else {}
        patch = choice.get("delta")
        if isinstance(patch, Mapping):
            # Normalize model reasoning before answer text. A provider may put both
            # channels in one Chat Completions frame; JSON field order is not semantic.
            reasoning = patch.get("reasoning_content")
            if not isinstance(reasoning, str) or not reasoning:
                # Some OpenAI-compatible endpoints use the shorter extension name.
                reasoning = patch.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                self.thinking.append(reasoning)
                self.deltas.append(("thinking_delta", reasoning))
            content = patch.get("content")
            if isinstance(content, str) and content:
                self.text.append(content)
                self.deltas.append(("text_delta", content))
            fragments = patch.get("tool_calls")
            if isinstance(fragments, list) and fragments:
                self._apply_tool_call_fragments(fragments)
                # 工具参数增量没有「这一帧的文字」这一说，所以那一条的文本载荷是空的 ——
                # 它是独立的一条，不再需要「显式清空」来防同帧正文串进来（那是单槽才有的病）。
                self.deltas.append(("toolcall_delta", ""))
        finish = choice.get("finish_reason")
        if isinstance(finish, str) and finish:
            self.raw_finish = finish

    def _apply_tool_call_fragments(self, fragments: list[Any]) -> None:
        for position, raw in enumerate(fragments):
            if not isinstance(raw, Mapping):
                continue
            index = raw.get("index")
            if not isinstance(index, int):
                index = position
            slot = self.calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
            if isinstance(raw.get("id"), str):
                slot["id"] = raw["id"]
            function = raw.get("function")
            if isinstance(function, Mapping):
                if isinstance(function.get("name"), str):
                    slot["name"] += function["name"]
                if isinstance(function.get("arguments"), str):
                    slot["arguments"] += function["arguments"]

    def snapshot(self, *, terminal: bool) -> AssistantMessage:
        content: list[Any] = []
        if self.thinking:
            content.append(ThinkingContent(thinking="".join(self.thinking)))
        if self.text:
            content.append(TextContent(text="".join(self.text)))
        for index in sorted(self.calls):
            slot = self.calls[index]
            arguments, _broken = _parse_arguments(slot["arguments"])
            content.append(ToolCall(
                id=slot["id"] or f"call-{index}",
                name=self.tool_names.get(slot["name"], slot["name"]),
                arguments=arguments,
            ))
        stop_reason = StopReason.PENDING
        if terminal:
            stop_reason = _FINISH_TO_STOP.get(self.raw_finish or "", StopReason.STOP if self.saw_frame else StopReason.ERROR)
        return AssistantMessage(
            content=content,
            api=self.api,
            provider=self.provider,
            model=self.model_id,
            usage=self.usage,
            stop_reason=stop_reason,
            raw_stop_reason=self.raw_finish,
        )


def _parse_arguments(raw: str) -> tuple[dict[str, Any], bool]:
    text = (raw or "").strip()
    if not text:
        return {}, False
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return {}, True
    return (value, False) if isinstance(value, dict) else ({"value": value}, False)


def _usage_from(raw: Mapping[str, Any]) -> Usage:
    """厂商没报的字段保持 `None`（计划 §100）。0 是事实，`None` 是未知。"""

    def number(*names: str) -> int | None:
        for name in names:
            value = raw.get(name)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        return None

    details = raw.get("completion_tokens_details")
    details = details if isinstance(details, Mapping) else {}
    prompt_details = raw.get("prompt_tokens_details")
    prompt_details = prompt_details if isinstance(prompt_details, Mapping) else {}
    def optional_int(source: Mapping[str, Any], key: str) -> int | None:
        value = source.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    cache_read = optional_int(prompt_details, "cached_tokens")
    if cache_read is None:
        cache_read = number("cache_read_input_tokens")
    return Usage(
        input=number("prompt_tokens", "input_tokens"),
        output=number("completion_tokens", "output_tokens"),
        cache_read=cache_read,
        cache_write=number("cache_creation_input_tokens"),
        reasoning=optional_int(details, "reasoning_tokens"),
        total_tokens=number("total_tokens"),
        cost=None,
    )


def _merge_usage(previous: Usage, current: Usage) -> Usage:
    """Streaming protocols often split input and output counts across frames."""

    return Usage(
        **{
            name: getattr(current, name) if getattr(current, name) is not None else getattr(previous, name)
            for name in Usage.__dataclass_fields__
        }
    )


class OpenAICompatStream:
    """`StreamFn` 的返回值：异步可迭代的 core 帧 + `result()`。

    读取发生在**一个工作线程**里的阻塞 socket 上（stdlib 没有异步 HTTP 客户端），
    但事件循环不被占用：线程只在有帧可给时才通过 `call_soon_threadsafe` 唤醒消费者。
    取消是有界的：消费者置位 `_stop`，读取线程在处理完**当前这一行**后关连接。
    """

    def __init__(
        self,
        parser: _Parser,
        *,
        text_delta_batch_chars: int = 0,
        text_delta_batch_max_wait_seconds: float = 0.05,
    ) -> None:
        self._parser = parser
        self._text_delta_batch_chars = max(0, int(text_delta_batch_chars))
        self._text_delta_batch_max_wait_seconds = max(
            0.001, min(float(text_delta_batch_max_wait_seconds), 5.0)
        )
        self.token: Any = None
        self._items: "queue.SimpleQueue[tuple[str, Any]]" = queue.SimpleQueue()
        self._wake: asyncio.Event | None = None
        self._wake_lock = threading.Lock()
        self._wake_pending = False
        self._finished = False
        self._stop = threading.Event()
        self._final: AssistantMessage | None = None
        self._emitted_start = False
        self._thread: threading.Thread | None = None
        self._connection_lock = threading.Lock()
        self._connection: Any = None
        self._transport = StreamDiagnostics()

    def _set_connection(self, connection: Any) -> None:
        with self._connection_lock:
            self._connection = connection

    def _clear_connection(self, connection: Any) -> None:
        with self._connection_lock:
            if self._connection is connection:
                self._connection = None

    @property
    def transport_diagnostics(self) -> dict[str, Any]:
        return self._transport.snapshot()

    # --- 生产端（工作线程） ----------------------------------------------------

    def _push(self, kind: str, payload: Any = None) -> None:
        """投递一帧并唤醒消费者。

        消费者所在的事件循环可能已经关掉（取消后台收尾、宿主正在关停）。那时
        `call_soon_threadsafe` 会抛 RuntimeError —— 在工作线程里抛出来就是一个
        「没人接管的线程异常」，真出问题时你会把它误当成实现故障。帧留在队列里即可。
        """
        self._items.put((kind, payload))
        self._schedule_wake()

    def _schedule_wake(self) -> None:
        """Coalesce queued frame notifications while the event loop is still asleep."""
        wake, loop = self._wake, self._loop
        if wake is None or loop is None:
            return
        with self._wake_lock:
            if self._wake_pending:
                return
            self._wake_pending = True
        try:
            loop.call_soon_threadsafe(self._notify_wake)
        except RuntimeError:
            with self._wake_lock:
                self._wake_pending = False
            return

    def _notify_wake(self) -> None:
        with self._wake_lock:
            self._wake_pending = False
        wake = self._wake
        if wake is not None:
            wake.set()

    def _fail(self, message: str, *, code: str = "provider_failed", aborted: bool = False,
              diagnostic_reason: str | None = None) -> None:
        """终态失败：保留已经到达的部分内容，但 `stopReason` 明确写 error/aborted。

        `code` 落进 `error_message` 的前缀（`provider_failure` 那一格的形状），宿主服务层
        据此把可重试的 provider 故障与「模型说胡话」分开 —— 没有它，作者读到的是一句散文。
        """
        reason = diagnostic_reason or (
            "cancelled" if aborted else "timeout" if code == "provider_timeout"
            else "transport_error" if code == "provider_unavailable" else "provider_error"
        )
        self._transport.finish(reason, self._parser)
        final = replace(
            self._parser.snapshot(terminal=True),
            stop_reason=StopReason.ABORTED if aborted else StopReason.ERROR,
            error_message=_safe(provider_failure(code, message)),
        )
        self._final = final
        self._push("error", final)

    def reject_locally(self, final: AssistantMessage) -> None:
        """Finish without opening a socket after a local request gate rejects."""
        self._final = final
        self._finished = True
        self._push("error", final)

    # --- 消费端（事件循环） ----------------------------------------------------

    _loop: asyncio.AbstractEventLoop | None = None

    def attach(self, loop: asyncio.AbstractEventLoop, wake: asyncio.Event) -> None:
        self._loop = loop
        self._wake = wake

    async def __aiter__(self):
        carried: tuple[str, Any] | None = None
        pending_text: list[str] = []
        pending_chars = 0
        pending_since: float | None = None
        emitted_text_delta = False
        loop = asyncio.get_running_loop()

        def flush_pending() -> list[dict[str, Any]]:
            nonlocal pending_chars, pending_since
            text = "".join(pending_text)
            pending_text.clear()
            pending_chars = 0
            pending_since = None
            return self._delta_events("text_delta", text) if text else []

        while True:
            if carried is None:
                if pending_text and self._text_delta_batch_chars:
                    assert pending_since is not None
                    remaining = (
                        pending_since
                        + self._text_delta_batch_max_wait_seconds
                        - loop.time()
                    )
                    if remaining <= 0:
                        for event in flush_pending():
                            yield event
                        continue
                    try:
                        kind, payload = await asyncio.wait_for(
                            self._next_item(), timeout=remaining
                        )
                    except asyncio.TimeoutError:
                        for event in flush_pending():
                            yield event
                        continue
                else:
                    kind, payload = await self._next_item()
            else:
                kind, payload = carried
                carried = None

            if kind in {"stop", "done", "error"} and pending_text:
                carried = (kind, payload)
                for event in flush_pending():
                    yield event
                continue
            if kind == "stop":
                return
            if kind == "delta":
                frame_type, frame_text = payload
                if self._text_delta_batch_chars and frame_type == "text_delta":
                    if not emitted_text_delta:
                        emitted_text_delta = True
                        for event in self._delta_events(frame_type, str(frame_text)):
                            yield event
                        continue
                    pending_text.append(str(frame_text))
                    pending_chars += len(str(frame_text))
                    if pending_since is None:
                        pending_since = loop.time()
                    if pending_chars < self._text_delta_batch_chars:
                        continue
                    frame_text = "".join(pending_text)
                    pending_text.clear()
                    pending_chars = 0
                    pending_since = None
                    emitted_text_delta = True
                elif pending_text:
                    carried = (kind, payload)
                    frame_type = "text_delta"
                    frame_text = "".join(pending_text)
                    pending_text.clear()
                    pending_chars = 0
                    pending_since = None
                    for event in self._delta_events(frame_type, frame_text):
                        yield event
                    continue
                for event in self._delta_events(frame_type, frame_text):
                    yield event
                continue
            if pending_text:
                carried = (kind, payload)
                for event in flush_pending():
                    yield event
                continue
            if kind == "done":
                self._final = payload
                yield {"type": "done"}
                return
            if kind == "error":
                self._final = payload
                yield {"type": "error"}
                return

    def _delta_events(self, frame_type: str, frame_text: str) -> list[dict[str, Any]]:
        partial = self._parser.snapshot(terminal=False)
        events: list[dict[str, Any]] = []
        if not self._emitted_start:
            self._emitted_start = True
            events.append({"type": "start", "partial": partial})
        # 增量文字随帧走，键名与帧类型同名（`text_delta` / `thinking_delta`）。
        # 只带 `partial` 是不够的：投影器要的是「这一帧新增了什么」，
        # 让它去 diff 快照会把「同一段文字被重发」看成新增。
        events.append({"type": frame_type, frame_type: frame_text, "partial": partial})
        return events

    def cancel_requested(self) -> bool:
        """取消信号的**唯一**判据：消费者等不到帧时看它，读线程读完一行后也看它。

        写成两处判断过（互为兜底），结果是摘掉任一处都是等价变异 —— 取消这种「必须到
        provider 边界」的事实不该由两个影子条件来表达。
        """
        return self._stop.is_set() or bool(self.token is not None and getattr(self.token, "cancelled", False))

    async def _next_item(self) -> tuple[str, Any]:
        """队列空的时候每 0.25s 回看一次取消位。

        这一步不是多余的：读线程此刻可能正阻塞在 `readline()` 上（provider 一句话都没说），
        它自己的检查要等下一个字节才会跑到。宿主按了停止却还要等 provider 开口，
        「有界清理」就成了空话。
        """
        assert self._wake is not None
        while True:
            try:
                return self._items.get_nowait()
            except queue.Empty:
                if self.cancel_requested():
                    self.request_stop()
                    return ("error", self._aborted())
                # The reader may have queued the final frame and exited since
                # get_nowait(). Only an empty queue *after* exit proves EOF.
                exited = self._finished and self._thread is not None and not self._thread.is_alive()
                self._wake.clear()
                # A producer can enqueue between the first empty check and clear().
                # Recheck before waiting so that notification cannot be lost.
                try:
                    return self._items.get_nowait()
                except queue.Empty:
                    if exited:
                        return ("error", self._fail_eof())
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=0.25)
                except asyncio.TimeoutError:
                    if self.cancel_requested():
                        self.request_stop()
                        return ("error", self._aborted())

    def _aborted(self) -> AssistantMessage:
        self._transport.finish("cancelled", self._parser)
        if self._final is None:
            self._final = replace(self._parser.snapshot(terminal=True), stop_reason=StopReason.ABORTED,
                                  error_message=_safe("cancelled while reading the provider stream"))
        return self._final

    def _fail_eof(self) -> AssistantMessage:
        self._transport.finish("reader_ended", self._parser)
        if self._final is None:
            self._final = replace(self._parser.snapshot(terminal=True), stop_reason=StopReason.ERROR,
                                  error_message=_safe(provider_failure(
                                      "provider_failed",
                                      "模型服务没说完就收线了（provider stream ended without a terminal frame (EOF)）")))
        return self._final

    def request_stop(self) -> None:
        """宿主取消时调用：让读取线程在处理完当前行后收手。"""
        self._stop.set()
        self._finished = True
        with self._connection_lock:
            connection = self._connection
            self._connection = None
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        self._schedule_wake()

    async def result(self) -> AssistantMessage:
        if self._final is None:
            self._final = self._fail_eof()
        return self._final


class OpenAICompatStreamFn:
    """core 的 `StreamFn`：按选中模型声明的 API 协议发请求并解析 SSE。"""

    def __init__(
        self,
        *,
        base_url: str,
        provider: str = "openai-compatible",
        endpoint_kind: str | None = None,
        model_name: str = "",
        api_key: str = "",
        get_api_key: Callable[[str], Any] | None = None,
        timeout_seconds: float = 120.0,
        endpoint_path: str | None = None,
        header_builder: Callable[[dict[str, Any]], Mapping[str, str]] | None = None,
        session_id: str = "",
        text_delta_batch_chars: int = 0,
        text_delta_batch_max_wait_seconds: float = 0.05,
        context_policy_options: Mapping[str, Any] | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        reasoning_effort_override: str | None = None,
        enable_prompt_cache: bool = True,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.provider = normalize_provider_name(provider) if provider else provider
        self.model_name = str(model_name or "").strip()
        inferred_endpoint_kind = (
            default_endpoint_kind(self.model_name)
            if self.provider == "command-code"
            else OPENAI_CHAT_COMPLETIONS
        )
        if endpoint_path:
            requested_path = "/" + str(endpoint_path).strip("/")
            endpoint_kind_from_path = normalize_endpoint_kind(
                requested_path.rsplit("/", 1)[-1]
                if requested_path.endswith(("/responses", "/messages"))
                else requested_path,
                fallback=inferred_endpoint_kind,
            )
            inferred_endpoint_kind = endpoint_kind_from_path
        self.endpoint_kind = normalize_endpoint_kind(endpoint_kind, fallback=inferred_endpoint_kind)
        self.api_key = str(api_key or "")
        self.get_api_key = get_api_key
        self.timeout_seconds = max(1.0, min(float(timeout_seconds), 300.0))
        self.endpoint_path = endpoint_path_for_kind(self.endpoint_kind)
        self.header_builder = header_builder
        # Conversation identity is only sent on the wire for brands whose
        # contract asks for it (Command Code's required session header).
        self.session_id = _valid_session_id(session_id)
        self.context_policy_options = (
            context_policy_options if isinstance(context_policy_options, Mapping) else {}
        )
        self.temperature = float(temperature) if isinstance(temperature, (int, float)) else None
        self.top_p = float(top_p) if isinstance(top_p, (int, float)) else None
        self.reasoning_effort_override = (
            str(reasoning_effort_override).strip().lower()
            if reasoning_effort_override not in (None, "")
            else None
        )
        self.enable_prompt_cache = bool(enable_prompt_cache)
        self.text_delta_batch_chars = max(0, int(text_delta_batch_chars))
        self.text_delta_batch_max_wait_seconds = max(
            0.001, min(float(text_delta_batch_max_wait_seconds), 5.0)
        )
        if not self.base_url:
            raise ValueError("Provider Adapter 需要 base_url：core 不接受「没有端点就先攒着请求」的形状")

    # --- 请求构造 --------------------------------------------------------------

    def build_payload(self, model: Any, transcript: list[Any], options: Mapping[str, Any],
                      *, projection: ToolProjection | None = None) -> dict[str, Any]:
        """payload 的两半（messages / tools）都从**同一份 core transcript** 来。

        先把消息转成 wire 形状再用它推工具集会推空 —— 工具声明住在 core 的 system 消息上，
        转成 wire 之后那份信息就不在参数里了（第一版正是这么漏掉 tools 的）。
        """
        _tool_name_map(transcript)
        projection = projection or project_tools(get_current_tools(transcript))
        transcript = projection.history(transcript)
        model_id = self.model_name or getattr(model, "id", "") or ""
        if self.endpoint_kind == OPENAI_RESPONSES:
            payload = _responses_payload(model_id, transcript, options, projection=projection)
        elif self.endpoint_kind == ANTHROPIC_MESSAGES:
            payload = _anthropic_messages_payload(
                model_id,
                transcript,
                enable_prompt_cache=self.enable_prompt_cache,
                projection=projection,
            )
        else:
            payload = {"model": model_id, "messages": _to_wire_messages(transcript), "stream": True}
            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": _wire_tool_name(declaration.name),
                        "description": declaration.description,
                        "parameters": dict(declaration.parameters or {}),
                    },
                }
                for declaration in projection.declarations
            ]
            if tools:
                payload["tools"] = tools
        if (
            self.enable_prompt_cache
            and self.session_id
            and self.endpoint_kind in {OPENAI_CHAT_COMPLETIONS, OPENAI_RESPONSES}
            and _is_official_openai_endpoint(self.provider, self.base_url)
        ):
            payload["prompt_cache_key"] = f"yanxu:{self.session_id}"[:64]
        context_policy = _context_policy_for_model(
            model,
            provider=self.provider,
            model_id=model_id,
            context_policy_options=self.context_policy_options,
        )
        output_cap = context_policy.output_tokens
        if output_cap is not None:
            output_field = "max_output_tokens" if self.endpoint_kind == OPENAI_RESPONSES else "max_tokens"
            payload[output_field] = output_cap

        if self.endpoint_kind == OPENAI_CHAT_COMPLETIONS:
            self._apply_chat_reasoning(payload, options)
            reasoning_val = (
                self.reasoning_effort_override
                if self.reasoning_effort_override is not None
                else options.get("reasoning")
            )
            reasoning_active = str(reasoning_val or "none").strip().lower() not in {"", "none", "disabled"}
            if not reasoning_active:
                if self.temperature is not None:
                    payload["temperature"] = max(0.0, min(2.0, self.temperature))
                if self.top_p is not None:
                    payload["top_p"] = max(0.05, min(1.0, self.top_p))
        calibration_factor = (options or {}).get("token_calibration_factor", 1.0)
        report = inspect_request_budget(
            payload,
            context_window=getattr(model, "context_window", None),
            context_policy=context_policy,
            calibration_factor=calibration_factor,
        )
        if report["fit"] is False:
            raise RequestBudgetExceeded(report)
        return payload

    def _apply_chat_reasoning(self, payload: dict[str, Any], options: Mapping[str, Any]) -> None:
        reasoning = (
            self.reasoning_effort_override
            if self.reasoning_effort_override is not None
            else options.get("reasoning")
        )
        if supports_binary_thinking_mode(self.provider, str(payload.get("model") or "")):
            payload["thinking"] = {
                "type": "enabled" if str(reasoning or "none").strip().lower() != "none" else "disabled"
            }
            return
        if reasoning or capability_for(self.provider).reasoning_source == "provider_specific":
            capability = capability_for(self.provider)
            effort = str(reasoning) if reasoning else "none"
            if capability.reasoning_source == "provider_specific":
                top_level, extra_body = _opencode_go_reasoning_fields(payload["model"], effort)
                payload.update(top_level)
                payload.update(extra_body)
            elif capability.reasoning_source == "wire_field":
                payload["reasoning_effort"] = effort

    def build_headers(self, api_key: str) -> dict[str, str]:
        headers = {
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
            **CLIENT_IDENTITY_HEADERS,
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if self.provider == "command-code":
            session_id = self.session_id
            if not session_id and self.header_builder:
                built = dict(self.header_builder({}))
                session_id = _valid_session_id(built.get(COMMAND_CODE_SESSION_HEADER))
            if not session_id:
                session_id = _storyide_session_id(
                    f"command-code:{self.base_url}:{self.model_name}"
                )
            headers[COMMAND_CODE_SESSION_HEADER] = session_id
        return headers

    async def __call__(self, model: Any, context: Any, options: Any = None) -> OpenAICompatStream:
        options = dict(options or {})
        transcript = list(getattr(context, "messages", []))
        parser = _Parser(
            model_id=getattr(model, "id", "") or self.model_name,
            provider=self.provider,
            api=self.endpoint_kind,
            tool_names=_tool_name_map(transcript),
            projection=project_tools(get_current_tools(transcript)),
        )
        stream = OpenAICompatStream(
            parser,
            text_delta_batch_chars=self.text_delta_batch_chars,
            text_delta_batch_max_wait_seconds=self.text_delta_batch_max_wait_seconds,
        )
        stream.token = (options or {}).get("signal")
        loop = asyncio.get_running_loop()
        stream.attach(loop, asyncio.Event())
        if stream.cancel_requested():
            stream.reject_locally(stream._aborted())
            return stream

        try:
            payload = self.build_payload(model, transcript, options, projection=parser.projection)
        except RequestBudgetExceeded as exc:
            rejected = BudgetRejectedStream(model, exc.report)
            stream.reject_locally(await rejected.result())
            return stream
        api_key = str(options.get("api_key") or self.api_key or (
            await _maybe(self.get_api_key(self.provider)) if self.get_api_key else "") or "")
        headers = self.build_headers(api_key)
        if self.header_builder:
            headers.update(dict(self.header_builder(payload)))

        secret = headers.get("Authorization", "").removeprefix("Bearer ")
        reader = threading.Thread(
            target=self._read_in_thread,
            args=(stream, payload, headers, secret),
            name="agent-openai-compat-stream",
            daemon=True,
        )
        stream._thread = reader
        reader.start()
        return stream

    # --- 工作线程：stdlib 阻塞读，逐帧交给事件循环 ------------------------------

    def _read_in_thread(self, stream: OpenAICompatStream, payload: dict[str, Any],
                        headers: dict[str, str], secret: str) -> None:
        from http.client import HTTPSConnection, HTTPConnection

        connection = None
        stream._transport.begin()
        try:
            parts = urlsplit(stream_endpoint(self.base_url, self.endpoint_path))
            port = parts.port or (443 if parts.scheme == "https" else 80)
            connection = (HTTPSConnection if parts.scheme == "https" else HTTPConnection)(
                parts.hostname, port, timeout=self.timeout_seconds
            )
            stream._set_connection(connection)
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            # Key lookup and request preparation can race a stop from the author.
            if stream.cancel_requested():
                stream._fail("cancelled before sending the provider request", aborted=True)
                return
            connection.request("POST", parts.path or "/", body=body, headers=headers)
            response = connection.getresponse()
            stream._transport.headers(response, secret)
            if response.status != 200:
                detail = _read_bounded(response)
                # **分类吃原文，外发吃红过的那一份**：额度那几条判据靠正文里的英文标记，
                # 先把正文红了会把「补额度」错报成「稍后重试」—— 顺序有一条用例钉住。
                code, guidance = classify_http_failure(response.status, detail)
                detail = _mask_credential(detail, secret, clipped=len(detail) == MAX_ERROR_BODY_CHARS)
                stream._fail(
                    f"{guidance}（provider returned HTTP {response.status}: {error_preview(detail)}）",
                    code=code,
                    diagnostic_reason="http_error",
                )
                return
            if not _is_event_stream(response.getheader("content-type")):
                content_type = _mask_credential(response.getheader("content-type") or "<missing>", secret)
                stream._fail("模型服务没有按流式应答这次请求（provider answered a non-stream content type for a "
                             f"streaming request: {content_type}）",
                             code="provider_failed", diagnostic_reason="protocol_error")
                return
            self._pump_sse(stream, response, secret)
        except (TimeoutError, socket.timeout) as exc:
            if stream.cancel_requested():
                stream._fail("cancelled while reading the provider stream", aborted=True)
            else:
                stream._fail(f"模型服务超时，请稍后重试。（provider request timed out: {_mask_credential(str(exc), secret)}）",
                             code="provider_timeout")
        except (OSError, http_error_types()) as exc:  # 连接被重置 / DNS / 半路断
            if stream.cancel_requested():
                stream._fail("cancelled while reading the provider stream", aborted=True)
            else:
                stream._fail(f"模型服务连接失败，请检查模型配置。（provider stream interrupted: "
                             f"{type(exc).__name__}: {_mask_credential(str(exc), secret)}）", code="provider_unavailable")
        except Exception as exc:
            # HTTP header validation errors can contain the raw Authorization value.
            # A reader exception must always reach the consumer as a terminal event.
            if stream.cancel_requested():
                stream._fail("cancelled while reading the provider stream", aborted=True)
            else:
                stream._fail(f"模型服务请求或响应格式无效，请检查接口地址和请求头。（{type(exc).__name__}）",
                             code="provider_failed", diagnostic_reason="protocol_error")
        finally:
            stream._finished = True
            if connection is not None:
                stream._clear_connection(connection)
                try:
                    connection.close()
                except OSError:
                    pass

    def _pump_sse(self, stream: OpenAICompatStream, response: Any, secret: str) -> None:
        data_lines: list[str] = []
        event_bytes = pending_chars = 0
        while True:
            if stream.cancel_requested():
                stream._fail("cancelled while reading the provider stream", aborted=True)
                return
            raw = response.readline(MAX_SSE_EVENT_BYTES + 1)
            if not raw:
                # EOF 也要发**终态帧**，不能只是让迭代结束：core 与宿主都按
                # 「done 或 error 收尾」的契约走，静默结束会被读成「说完了」。
                stream._finished = True
                stream._fail("模型服务没说完就收线了（provider stream ended without a terminal frame (EOF)）",
                                         code="provider_failed", diagnostic_reason="eof")
                return
            stream._transport.received(raw)
            if raw.startswith(b"data:"):
                event_bytes += len(raw)
            if max(len(raw), event_bytes) > MAX_SSE_EVENT_BYTES:
                stream._fail("模型服务返回的单个 SSE 事件过大，请分段重试。",
                             code="provider_failed", diagnostic_reason="protocol_error")
                return
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line == "":
                if data_lines:
                    stream._transport.pending(0)
                    outcome = self._dispatch(stream, "\n".join(data_lines), secret)
                    data_lines = []
                    event_bytes = pending_chars = 0
                    if outcome == "done":
                        stream._finished = True
                        stream._push("stop")
                        return
                    if outcome == "error":
                        stream._finished = True
                        return
                continue
            if line.startswith(":"):
                continue  # SSE 注释/心跳
            if not line.startswith("data:"):
                continue  # 不认的字段（event:/id:/retry:）不影响正文
            data = line[5:].lstrip()
            pending_chars += len(data) + (1 if data_lines else 0)
            data_lines.append(data)
            stream._transport.pending(pending_chars)

    def _dispatch(self, stream: OpenAICompatStream, data: str, secret: str = "") -> str:
        parser = stream._parser
        if data.strip() == "[DONE]":
            stream._transport.frame(done=True)
            return self._finish_stream(stream)
        try:
            payload = json.loads(data)
        except (ValueError, RecursionError) as exc:
            stream._transport.frame()
            stream._fail(f"模型服务送来的流里有一段读不出来的 JSON（provider sent unparseable json in the "
                                     f"stream: {exc}）", code="provider_failed", diagnostic_reason="protocol_error")
            return "error"
        stream._transport.frame(payload)
        if not isinstance(payload, dict):
            stream._fail("模型服务送来的流里有一帧不是对象（provider sent a non-object chunk in the stream）",
                                     code="provider_failed", diagnostic_reason="protocol_error")
            return "error"
        if self.endpoint_kind == OPENAI_CHAT_COMPLETIONS and isinstance(payload.get("error"), Mapping):
            error = payload["error"]
            code = "provider_context_overflow" if _is_structured_context_overflow(error) else "provider_failed"
            detail = _safe(str(error.get("message") or error.get("code") or error.get("type") or "provider stream error"), secret)
            stream._fail(
                _context_overflow_guidance() if code == "provider_context_overflow" else f"模型服务流式请求失败（{detail[:240]}）",
                code=code,
            )
            return "error"
        terminal = False
        if self.endpoint_kind == ANTHROPIC_MESSAGES:
            payload, terminal, failed = self._anthropic_frame(stream, parser, payload, secret)
            if failed:
                return "error"
        elif self.endpoint_kind == OPENAI_RESPONSES:
            payload, terminal, failed = self._responses_frame(stream, parser, payload, secret)
            if failed:
                return "error"
        if payload is None:
            return self._finish_stream(stream) if terminal else "skip"
        parser.apply(payload)
        # 一帧多条增量就按规范顺序逐条推送：reasoning、正文、工具调用各自独立。
        frame_deltas, parser.deltas = parser.deltas, []
        for delta_kind, delta_text in frame_deltas:
            stream._push("delta", (delta_kind, delta_text))
        if terminal:
            return self._finish_stream(stream)
        return "ok" if frame_deltas else "skip"

    def _finish_stream(self, stream: OpenAICompatStream) -> str:
        parser = stream._parser
        snapshot = parser.snapshot(terminal=True)
        if snapshot.stop_reason is StopReason.ERROR:
            stream._fail("模型服务一个字都没说就收线了（provider stream ended before the first frame (EOF)）",
                         code="provider_failed", diagnostic_reason="protocol_error")
            return "error"
        broken = [
            index
            for index, slot in parser.calls.items()
            if slot["arguments"].strip() and _parse_arguments(slot["arguments"])[1]
        ]
        if broken and snapshot.stop_reason is not StopReason.LENGTH:
            stream._fail(
                "模型服务送来的工具调用参数不是合法 JSON（provider sent tool call arguments that do "
                f"not parse as JSON (indexes {sorted(broken)})）",
                code="provider_failed",
                diagnostic_reason="protocol_error",
            )
            return "error"
        # Leave a truncated batch intact. The harness must emit one error result
        # per call, even when the final arguments ended before the operation id.
        if parser.projection and parser.projection.members and snapshot.stop_reason is not StopReason.LENGTH:
            try:
                decoded = []
                for block in snapshot.content:
                    if isinstance(block, ToolCall):
                        name, args = parser.projection.decode(block.name, block.arguments)
                        block = replace(block, name=name, arguments=args)
                    decoded.append(block)
                snapshot = replace(snapshot, content=decoded)
            except ValueError:
                stream._fail("模型调用的操作未在本批工具中声明。", diagnostic_reason="protocol_error")
                return "error"
        stream._transport.finish("terminal", parser)
        stream._push("done", snapshot)
        return "done"

    def _anthropic_frame(
        self,
        stream: OpenAICompatStream,
        parser: _Parser,
        payload: dict[str, Any],
        secret: str = "",
    ) -> tuple[dict[str, Any] | None, bool, bool]:
        frame_type = str(payload.get("type") or "")
        choices: list[dict[str, Any]] = []
        patch: dict[str, Any] = {}
        usage: dict[str, Any] = {}

        if frame_type == "error":
            error = payload.get("error") if isinstance(payload.get("error"), Mapping) else {}
            detail = _safe(str(error.get("message") or error.get("type") or "Anthropic Messages stream failed"), secret)
            code = "provider_context_overflow" if _is_structured_context_overflow(error) else "provider_failed"
            stream._fail(
                _context_overflow_guidance() if code == "provider_context_overflow" else f"模型服务流式请求失败（{detail[:240]}）",
                code=code,
            )
            return None, False, True
        if frame_type == "message_start":
            message = payload.get("message") if isinstance(payload.get("message"), Mapping) else {}
            if isinstance(message.get("usage"), Mapping):
                usage = dict(message["usage"])
        elif frame_type == "content_block_start":
            block = payload.get("content_block") if isinstance(payload.get("content_block"), Mapping) else {}
            index = _nonnegative_index(payload.get("index"))
            block_type = str(block.get("type") or "")
            if block_type == "tool_use":
                patch["tool_calls"] = [{
                    "index": index,
                    "id": str(block.get("id") or ""),
                    "type": "function",
                    "function": {"name": str(block.get("name") or ""), "arguments": ""},
                }]
            elif block_type == "text" and isinstance(block.get("text"), str):
                patch["content"] = block["text"]
            elif block_type == "thinking" and isinstance(block.get("thinking"), str):
                patch["reasoning_content"] = block["thinking"]
        elif frame_type == "content_block_delta":
            index = _nonnegative_index(payload.get("index"))
            delta = payload.get("delta") if isinstance(payload.get("delta"), Mapping) else {}
            delta_type = str(delta.get("type") or "")
            if delta_type == "text_delta" and isinstance(delta.get("text"), str):
                patch["content"] = delta["text"]
            elif delta_type == "thinking_delta" and isinstance(delta.get("thinking"), str):
                patch["reasoning_content"] = delta["thinking"]
            elif delta_type == "input_json_delta" and isinstance(delta.get("partial_json"), str):
                patch["tool_calls"] = [{
                    "index": index,
                    "function": {"arguments": delta["partial_json"]},
                }]
        elif frame_type == "message_delta":
            delta = payload.get("delta") if isinstance(payload.get("delta"), Mapping) else {}
            stop_reason = str(delta.get("stop_reason") or "")
            mapped_finish = {
                "end_turn": "stop",
                "stop_sequence": "stop",
                "tool_use": "tool_calls",
                "max_tokens": "length",
            }.get(stop_reason)
            if mapped_finish:
                choices.append({"index": 0, "delta": {}, "finish_reason": mapped_finish})
            if isinstance(payload.get("usage"), Mapping):
                usage = dict(payload["usage"])
        elif frame_type == "message_stop":
            choices.append({"index": 0, "delta": {}, "finish_reason": parser.raw_finish or "stop"})
        elif frame_type in {"ping", "content_block_stop"}:
            pass
        else:
            return None, False, False

        if not choices:
            choices.append({"index": 0, "delta": patch, "finish_reason": None})
        normalized: dict[str, Any] = {"choices": choices}
        if usage:
            normalized["usage"] = usage
        return normalized, frame_type == "message_stop", False

    def _responses_frame(
        self,
        stream: OpenAICompatStream,
        parser: _Parser,
        payload: dict[str, Any],
        secret: str = "",
    ) -> tuple[dict[str, Any] | None, bool, bool]:
        frame_type = str(payload.get("type") or "")
        patch: dict[str, Any] = {}
        choices: list[dict[str, Any]] = []
        usage: dict[str, Any] = {}

        if frame_type in {"response.output_text.delta", "response.refusal.delta"}:
            if isinstance(payload.get("delta"), str):
                patch["content"] = payload["delta"]
        elif frame_type in {
            "response.reasoning.delta",
            "response.reasoning_summary_text.delta",
            "response.reasoning_text.delta",
        }:
            if isinstance(payload.get("delta"), str):
                patch["reasoning_content"] = payload["delta"]
        elif frame_type in {
            "response.reasoning_text.done",
            "response.reasoning_summary_text.done",
        }:
            completed_text = payload.get("text")
            missing_text = _missing_reasoning_suffix(parser, completed_text)
            if missing_text:
                patch["reasoning_content"] = missing_text
        elif frame_type == "response.reasoning_summary_part.done":
            part = payload.get("part") if isinstance(payload.get("part"), Mapping) else {}
            completed_text = part.get("text") if str(part.get("type") or "") == "summary_text" else None
            missing_text = _missing_reasoning_suffix(parser, completed_text)
            if missing_text:
                patch["reasoning_content"] = missing_text
        elif frame_type == "response.output_item.added":
            item = payload.get("item") if isinstance(payload.get("item"), Mapping) else {}
            item_type = str(item.get("type") or "")
            if item_type == "function_call":
                index = _nonnegative_index(payload.get("output_index"))
                patch["tool_calls"] = [_responses_tool_fragment(index, item)]
        elif frame_type == "response.function_call_arguments.delta":
            index = _nonnegative_index(payload.get("output_index"))
            slot = parser.calls.get(index) or {}
            patch["tool_calls"] = [{
                "index": index,
                "id": str(payload.get("call_id") or slot.get("id") or ""),
                "function": {"arguments": str(payload.get("delta") or "")},
            }]
        elif frame_type in {"response.function_call_arguments.done", "response.output_item.done"}:
            item = payload.get("item") if isinstance(payload.get("item"), Mapping) else payload
            item_type = str(item.get("type") or "")
            if item_type == "function_call":
                index = _nonnegative_index(payload.get("output_index"))
                slot = parser.calls.get(index) or {}
                arguments = item.get("arguments")
                if isinstance(arguments, Mapping):
                    arguments = json.dumps(arguments, ensure_ascii=False)
                if isinstance(arguments, str) and arguments and not slot.get("arguments"):
                    if slot:
                        patch["tool_calls"] = [{
                            "index": index,
                            "id": str(item.get("call_id") or item.get("id") or slot.get("id") or ""),
                            "function": {"arguments": arguments},
                        }]
                    else:
                        patch["tool_calls"] = [_responses_tool_fragment(index, item)]
            elif frame_type == "response.output_item.done" and item_type == "reasoning":
                completed_text = _responses_reasoning_text(item) or _responses_reasoning_summary(item)
                missing_text = _missing_reasoning_suffix(parser, completed_text)
                if missing_text:
                    patch["reasoning_content"] = missing_text
        elif frame_type in {"response.completed", "response.incomplete"}:
            response = payload.get("response") if isinstance(payload.get("response"), Mapping) else {}
            incomplete = frame_type == "response.incomplete" or str(response.get("status") or "") == "incomplete"
            finish_reason = "length" if incomplete else "stop"
            output = response.get("output") if isinstance(response.get("output"), list) else []
            reasoning_summaries: list[str] = []
            for output_index, item in enumerate(output):
                if not isinstance(item, Mapping):
                    continue
                item_type = str(item.get("type") or "")
                if item_type == "reasoning":
                    reasoning_text = _responses_reasoning_text(item) or _responses_reasoning_summary(item)
                    if reasoning_text:
                        reasoning_summaries.append(reasoning_text)
                elif item_type == "function_call":
                    slot = parser.calls.get(output_index) or {}
                    if not slot:
                        patch.setdefault("tool_calls", []).append(
                            _responses_tool_fragment(output_index, item)
                        )
                    else:
                        slot["id"] = str(item.get("call_id") or item.get("id") or slot.get("id") or "")
                        if not slot.get("name"):
                            slot["name"] = str(item.get("name") or "")
                        arguments = item.get("arguments")
                        if isinstance(arguments, str) and arguments and not slot.get("arguments"):
                            patch.setdefault("tool_calls", []).append({
                                "index": output_index,
                                "function": {"arguments": arguments},
                            })
                    if not incomplete:
                        finish_reason = "tool_calls"
                elif item_type == "message" and not parser.text:
                    content = item.get("content") if isinstance(item.get("content"), list) else []
                    text = "".join(
                        str(block.get("text") or "")
                        for block in content
                        if isinstance(block, Mapping)
                        and str(block.get("type") or "") in {"output_text", "text"}
                    )
                    if text:
                        patch["content"] = patch.get("content", "") + text
            missing_reasoning = _missing_reasoning_suffix(parser, "".join(reasoning_summaries))
            if missing_reasoning:
                patch["reasoning_content"] = str(patch.get("reasoning_content") or "") + missing_reasoning
            if isinstance(response.get("usage"), Mapping):
                usage = dict(response["usage"])
            choices.append({"index": 0, "delta": patch, "finish_reason": finish_reason})
        elif frame_type in {"response.created", "response.in_progress"}:
            return None, False, False
        elif frame_type in {"response.failed", "error"}:
            response = payload.get("response") if isinstance(payload.get("response"), Mapping) else {}
            error = payload.get("error") or response.get("error") or {}
            error = error if isinstance(error, Mapping) else {}
            detail = _safe(str(error.get("message") or error.get("code") or "Responses stream failed"), secret)
            code = "provider_context_overflow" if _is_structured_context_overflow(error) else "provider_failed"
            stream._fail(
                _context_overflow_guidance() if code == "provider_context_overflow" else f"模型服务流式请求失败（{detail[:240]}）",
                code=code,
            )
            return None, False, True
        else:
            return None, False, False

        if not choices:
            choices.append({"index": 0, "delta": patch, "finish_reason": None})
        normalized: dict[str, Any] = {"choices": choices}
        if usage:
            normalized["usage"] = usage
        return normalized, frame_type in {"response.completed", "response.incomplete"}, False


def _nonnegative_index(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _responses_tool_fragment(index: int, item: Mapping[str, Any]) -> dict[str, Any]:
    arguments = item.get("arguments")
    if isinstance(arguments, Mapping):
        arguments = json.dumps(arguments, ensure_ascii=False)
    return {
        "index": index,
        "id": str(item.get("call_id") or item.get("id") or ""),
        "type": "function",
        "function": {
            "name": str(item.get("name") or ""),
            "arguments": arguments if isinstance(arguments, str) else "",
        },
    }


def _responses_reasoning_summary(item: Mapping[str, Any]) -> str:
    summary = item.get("summary")
    if not isinstance(summary, list):
        return ""
    return "".join(
        part["text"]
        for part in summary
        if isinstance(part, Mapping)
        and str(part.get("type") or "") == "summary_text"
        and isinstance(part.get("text"), str)
    )


def _responses_reasoning_text(item: Mapping[str, Any]) -> str:
    content = item.get("content")
    if not isinstance(content, list):
        return ""
    return "".join(
        part["text"]
        for part in content
        if isinstance(part, Mapping)
        and str(part.get("type") or "") == "reasoning_text"
        and isinstance(part.get("text"), str)
    )


def _missing_reasoning_suffix(parser: _Parser, completed_text: Any) -> str:
    """Reconcile complete protocol snapshots without repeating streamed deltas."""
    if not isinstance(completed_text, str) or not completed_text:
        return ""
    current = "".join(parser.thinking)
    if completed_text.startswith(current):
        return completed_text[len(current):]
    if current.endswith(completed_text):
        return ""
    # A completed item may represent a distinct reasoning burst rather than a
    # snapshot of the whole channel. Preserve that item when it is not a replay.
    return completed_text


# --- transcript → wire 消息 ---------------------------------------------------


def build_wire_payload(
    model: Any,
    transcript: list[Any],
    options: Mapping[str, Any],
    *,
    provider: str | None = None,
    model_name: str | None = None,
    context_policy_options: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the canonical OpenAI-compatible payload used by both gates."""
    _tool_name_map(transcript)
    projection = project_tools(get_current_tools(transcript))
    messages = _to_wire_messages(projection.history(transcript))
    wire_model = str(model_name or getattr(model, "id", "") or "")
    payload: dict[str, Any] = {"model": wire_model, "messages": messages, "stream": True}
    provider_name = normalize_provider_name(provider or getattr(model, "provider", "") or "")
    reasoning = options.get("reasoning")
    if reasoning or capability_for(provider_name).reasoning_source == "provider_specific":
        capability = capability_for(provider_name)
        effort = str(reasoning) if reasoning else "none"
        if capability.reasoning_source == "provider_specific":
            top_level, extra_body = _opencode_go_reasoning_fields(payload["model"], effort)
            payload.update(top_level)
            payload.update(extra_body)
        elif capability.reasoning_source == "wire_field":
            payload["reasoning_effort"] = effort
    tools = [
        {
            "type": "function",
            "function": {
                "name": _wire_tool_name(declaration.name),
                "description": declaration.description,
                "parameters": dict(declaration.parameters or {}),
            },
        }
        for declaration in projection.declarations
    ]
    if tools:
        payload["tools"] = tools
    context_policy = _context_policy_for_model(
        model,
        provider=provider_name,
        model_id=wire_model,
        context_policy_options=context_policy_options,
    )
    max_tokens = context_policy.output_tokens
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    calibration_factor = (options or {}).get("token_calibration_factor", 1.0)
    report = inspect_request_budget(
        payload,
        context_window=getattr(model, "context_window", None),
        context_policy=context_policy,
        calibration_factor=calibration_factor,
    )
    if report["fit"] is False:
        raise RequestBudgetExceeded(report)
    return payload


def _to_wire_messages(transcript: list[Any]) -> list[dict[str, Any]]:
    # Empty system entries can carry tool deltas. Keep them in the transcript
    # for get_current_tools, but do not send them as empty provider instructions.
    return [entry for message in transcript if (entry := _to_wire_message(message)) is not None]


def _to_wire_message(message: Any) -> dict[str, Any] | None:
    role = getattr(message, "role", None)
    if role == "system":
        text = content_text(getattr(message, "content", "") or "")
        return {"role": "system", "content": text} if text.strip() else None
    if role == "user":
        return {"role": "user", "content": content_text(getattr(message, "content", ""))}
    if role == "assistant":
        blocks = list(getattr(message, "content", []) or [])
        text = "".join(b.text for b in blocks if getattr(b, "type", None) == "text")
        calls = [b for b in blocks if getattr(b, "type", None) == "toolCall"]
        entry: dict[str, Any] = {"role": "assistant", "content": text}
        if calls:
            entry["tool_calls"] = [
                {"id": call.id, "type": "function",
                 "function": {"name": _wire_tool_name(call.name), "arguments": json.dumps(call.arguments or {}, ensure_ascii=False)}}
                for call in calls
            ]
        return entry
    if role == "toolResult":
        return {
            "role": "tool",
            "tool_call_id": getattr(message, "tool_call_id", ""),
            "content": content_text(getattr(message, "content", "")),
        }
    raise ValueError(f"Provider Adapter 不认识 role {role!r}：自定义消息必须在进边界前被 convertToLlm 翻译掉")


def _responses_payload(model_id: str, transcript: list[Any], options: Mapping[str, Any],
                       *, projection: ToolProjection | None = None) -> dict[str, Any]:
    input_items: list[dict[str, Any]] = []
    for message in transcript:
        role = getattr(message, "role", None)
        if role in {"system", "user"}:
            text = content_text(getattr(message, "content", "") or "")
            if role == "system" and not text.strip():
                continue
            input_items.append({
                "role": role,
                "content": [{"type": "input_text", "text": text}],
            })
        elif role == "assistant":
            for block in list(getattr(message, "content", []) or []):
                if getattr(block, "type", None) == "text" and getattr(block, "text", ""):
                    input_items.append({
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": str(block.text)}],
                    })
                elif getattr(block, "type", None) == "toolCall":
                    input_items.append({
                        "type": "function_call",
                        "call_id": str(getattr(block, "id", "") or ""),
                        "name": _wire_tool_name(str(getattr(block, "name", "") or "")),
                        "arguments": json.dumps(getattr(block, "arguments", {}) or {}, ensure_ascii=False),
                    })
        elif role == "toolResult":
            input_items.append({
                "type": "function_call_output",
                "call_id": str(getattr(message, "tool_call_id", "") or ""),
                "output": content_text(getattr(message, "content", "") or ""),
            })
        else:
            raise ValueError(f"Responses Adapter 不认识 role {role!r}")

    payload: dict[str, Any] = {"model": model_id, "input": input_items, "stream": True}
    tools = [
        {
            "type": "function",
            "name": _wire_tool_name(declaration.name),
            "description": declaration.description,
            "parameters": dict(declaration.parameters or {}),
            **({"strict": False} if projection and declaration.name in projection.members else {}),
        }
        for declaration in (projection.declarations if projection else get_current_tools(transcript))
    ]
    if tools:
        payload["tools"] = tools
    reasoning = options.get("reasoning")
    if reasoning and str(reasoning).strip().lower() != "none":
        payload["reasoning"] = {"effort": str(reasoning).strip().lower()}
    return payload


def _is_official_openai_endpoint(provider: str, base_url: str) -> bool:
    if normalize_provider_name(provider) != "openai":
        return False
    host = (urlsplit(str(base_url or "")).hostname or "").strip().lower()
    return host == "api.openai.com"


_EPHEMERAL_CACHE_CONTROL: dict[str, str] = {"type": "ephemeral"}


def _anthropic_messages_payload(
    model_id: str,
    transcript: list[Any],
    *,
    enable_prompt_cache: bool = True,
    projection: ToolProjection | None = None,
) -> dict[str, Any]:
    systems: list[str] = []
    messages: list[dict[str, Any]] = []
    def _append_user_content(content_value: Any) -> None:
        if messages and messages[-1].get("role") == "user":
            prev = messages[-1]["content"]
            prev_blocks = (
                list(prev) if isinstance(prev, list)
                else ([{"type": "text", "text": prev}] if prev else [])
            )
            new_blocks = (
                list(content_value) if isinstance(content_value, list)
                else ([{"type": "text", "text": content_value}] if content_value else [])
            )
            messages[-1]["content"] = [*prev_blocks, *new_blocks]
        else:
            messages.append({"role": "user", "content": content_value})

    for message in transcript:
        role = getattr(message, "role", None)
        if role == "system":
            text = content_text(getattr(message, "content", "") or "")
            if text.strip():
                systems.append(text)
        elif role == "user":
            _append_user_content(content_text(getattr(message, "content", "") or ""))
        elif role == "assistant":
            content: list[dict[str, Any]] = []
            for block in list(getattr(message, "content", []) or []):
                block_type = getattr(block, "type", None)
                if block_type == "text" and getattr(block, "text", ""):
                    content.append({"type": "text", "text": str(block.text)})
                elif block_type == "toolCall":
                    arguments = getattr(block, "arguments", {})
                    content.append({
                        "type": "tool_use",
                        "id": str(getattr(block, "id", "") or ""),
                        "name": _wire_tool_name(str(getattr(block, "name", "") or "")),
                        "input": dict(arguments) if isinstance(arguments, Mapping) else {},
                    })
            if content:
                messages.append({"role": "assistant", "content": content})
        elif role == "toolResult":
            _append_user_content([{
                "type": "tool_result",
                "tool_use_id": str(getattr(message, "tool_call_id", "") or ""),
                "content": content_text(getattr(message, "content", "") or ""),
            }])
        else:
            raise ValueError(f"Anthropic Messages Adapter 不认识 role {role!r}")

    joined_system = "\n\n".join(systems) if systems else ""
    cache_active = bool(
        enable_prompt_cache
        and joined_system
        and (
            PROMPT_CACHE_BOUNDARY_MARKER in joined_system
            or len(joined_system) >= 1024
        )
    )

    payload: dict[str, Any] = {"model": model_id, "messages": messages, "stream": True}
    if joined_system:
        if cache_active:
            if PROMPT_CACHE_BOUNDARY_MARKER in joined_system:
                static_raw, dynamic_raw = joined_system.split(PROMPT_CACHE_BOUNDARY_MARKER, 1)
                static_part = static_raw.rstrip()
                dynamic_part = dynamic_raw.lstrip()
                system_blocks: list[dict[str, Any]] = []
                if static_part.strip():
                    system_blocks.append({
                        "type": "text",
                        "text": static_part,
                        "cache_control": dict(_EPHEMERAL_CACHE_CONTROL),
                    })
                if dynamic_part.strip():
                    system_blocks.append({
                        "type": "text",
                        "text": dynamic_part,
                    })
                if system_blocks:
                    payload["system"] = system_blocks
            else:
                payload["system"] = [{
                    "type": "text",
                    "text": joined_system,
                    "cache_control": dict(_EPHEMERAL_CACHE_CONTROL),
                }]
        else:
            payload["system"] = joined_system
    tools = [
        {
            "name": _wire_tool_name(declaration.name),
            "description": declaration.description,
            "input_schema": dict(declaration.parameters or {}),
        }
        for declaration in (projection.declarations if projection else get_current_tools(transcript))
    ]
    if tools:
        if cache_active:
            tools[-1] = {**tools[-1], "cache_control": dict(_EPHEMERAL_CACHE_CONTROL)}
        payload["tools"] = tools
    if cache_active and len(messages) >= 2:
        penultimate = messages[-2]
        content_val = penultimate.get("content")
        if isinstance(content_val, str):
            if content_val.strip():
                penultimate["content"] = [{
                    "type": "text",
                    "text": content_val,
                    "cache_control": dict(_EPHEMERAL_CACHE_CONTROL),
                }]
        elif isinstance(content_val, list) and content_val:
            last_block = content_val[-1]
            if isinstance(last_block, Mapping):
                penultimate["content"] = [
                    *content_val[:-1],
                    {**last_block, "cache_control": dict(_EPHEMERAL_CACHE_CONTROL)},
                ]
    return payload


def stream_endpoint(base_url: str, endpoint_path: str) -> str:
    normalized = api_base_url(base_url).rstrip("/")
    return normalized if normalized.endswith(endpoint_path) else f"{normalized}{endpoint_path}"


def _max_tokens_for(
    model: Any,
    messages: list[Mapping[str, Any]],
    *,
    tools: list[Mapping[str, Any]] | None = None,
    request_fields: Mapping[str, Any] | None = None,
    provider: str | None = None,
    model_id: str | None = None,
    context_policy_options: Mapping[str, Any] | None = None,
) -> int | None:
    """Keep the planned output cap; the final request gate handles input overflow."""
    return _context_policy_for_model(
        model,
        provider=provider,
        model_id=model_id,
        context_policy_options=context_policy_options,
    ).output_tokens


def _context_policy_for_model(
    model: Any,
    *,
    provider: str | None = None,
    model_id: str | None = None,
    context_policy_options: Mapping[str, Any] | None = None,
) -> ContextPolicy:
    window = _positive_int(getattr(model, "context_window", None))
    output_limit = _positive_int(getattr(model, "max_output_tokens", None))
    if output_limit is not None:
        if window is not None:
            safe_upper = max(1, window - DEFAULT_SAFETY_TOKENS - 1)
            planned_cap = min(output_limit, max(256, window // 4), safe_upper)
        else:
            planned_cap = output_limit
    else:
        planned_cap = (
            min(DEFAULT_RESERVE_TOKENS, max(256, window // 5))
            if window is not None
            else DEFAULT_RESERVE_TOKENS
        )
    policy_options = (
        context_policy_options
        if context_policy_options is not None
        else getattr(model, "context_policy_options", None)
    )
    policy_options = policy_options if isinstance(policy_options, Mapping) else {}
    return resolve_context_policy(
        window,
        output_tokens=planned_cap,
        provider=str(provider or getattr(model, "provider", "") or ""),
        model=str(model_id or getattr(model, "id", "") or ""),
        global_overrides=policy_options.get("global"),
        model_overrides=policy_options.get("models"),
    )


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _read_bounded(response: Any) -> str:
    try:
        body = response.read(MAX_ERROR_BODY_CHARS * 4) or b""
    except Exception as exc:  # 有些端点在错误路径上直接关连接
        return f"<unreadable body: {type(exc).__name__}>"
    return body.decode("utf-8", "replace").strip()[:MAX_ERROR_BODY_CHARS] or "<empty body>"


def _is_event_stream(value: Any) -> bool:
    return "text/event-stream" in str(value or "").lower()


def _mask_credential(message: str, secret: str, *, clipped: bool = False) -> str:
    """Mask this request's exact bearer value, including JSON-escaped HTTP echoes."""
    if not secret:
        return message
    escaped = json.dumps(secret, ensure_ascii=False)[1:-1]
    if clipped:
        # A bounded HTTP read can stop inside a long key. Remove any matching
        # suffix before it can survive the shorter diagnostic preview.
        for start in range(len(message)):
            tail = message[start:]
            if secret.startswith(tail) or escaped.startswith(tail):
                message = message[:start] + "[redacted credential]"
                break
    if escaped != secret:
        message = message.replace(escaped, "[redacted credential]")
    return message.replace(secret, "[redacted credential]")


def _safe(message: str, secret: str = "") -> str:
    """外发前的最后一道闸：**先红掉凭据形状，再截断、压平**。

    顺序不能反：截断可能正好把前缀切掉（`…k-abcdefghij`）让形状匹配失效。这条是三条
    失败信息（HTTP 正文、非流式 content-type、异常串）共同的出口，所以异常里带的
    `https://user:pass@host` 也一并过闸。
    """
    message = _mask_credential(message, secret)
    return redact_secrets(message)[:MAX_ERROR_MESSAGE_CHARS].replace("\n", " ")


def error_preview(body: str, *, limit: int = 160) -> str:
    """给作者看的那一份 provider 正文：红过 + 截断 + 一个不可反推的摘要。

    不整段透传的理由：网关的错误正文里可能回显凭据（真实形状 `Invalid API key: sk-…`），
    而这句话会被宿主写进 durable 事件、时间线、浏览器。也不整段丢掉的理由：「额度不足」
    「模型名写错」这些只能从正文看出来的东西，作者需要看见。摘要用来与本地日志对同一条 ——
    日志留全文（在本机、不外发），事件里只留这一句。
    """
    text = " ".join(str(body or "").split())
    redacted = redact_secrets(text)
    clipped = redacted[:limit] + ("…" if len(redacted) > limit else "")
    digest = hashlib.sha256(str(body or "").encode("utf-8", "replace")).hexdigest()[:12]
    return f"{clipped or '<empty body>'}（body-digest sha256:{digest}）"


async def _maybe(value: Any) -> Any:
    return await value if asyncio.iscoroutine(value) else value


def http_error_types() -> type[BaseException]:
    from http.client import HTTPException

    return HTTPException
