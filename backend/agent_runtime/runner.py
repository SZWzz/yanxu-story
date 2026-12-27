"""0.6.0 P09 第 3 片 3b：Python core 作为一次回合的引擎，产出与旧 harness 同形的宿主面。

依赖方向是这里最容易做错的地方，所以先写清：

* **core 循环、core 工具投影、事件投影都用现成的**：P03–P05 的 `run_agent_loop` /
  `run_agent_loop_continue`、P07 的 `core_tools_for`/`argument_validator_for`/
  `stop_for_suspension`、P08#2 的 `plan_resume`/`resume_suspended_turn`、P08#3 的
  `EventProjector`。本模块不重写其中任何一步，只做旧 harness 剩下的那三件宿主活：计划阶段、
  终态与宿主事实、投影器管不到的两条产品事件。
* **挂起不是失败**：`ask` 模式下没批过的写由网关折成 `ToolDeferred`（P09/3b 起），
  这里把它收成服务层认得的中立批次：`{"kind": ..., "items": [...]}`，字段就是审批卡片与 durable interaction 要读的那几格。
* **终态五值**：`completed/suspended/failed/canceled/outcome_unknown`（`HostOutcome` 那套），
  provider 失败与作者停止各自独立，不许被压成「跑完了但没答案」。
* **续跑只有一条路**：先按 checkpoint + journal 把暂停那一批配平（重放已确认结果、只跑未执行的），
  **配平之前不许发第二次模型请求**（§5.1#4）。恢复的正确性在 P08#2，这里不自建第二套判据。
"""

from __future__ import annotations

import asyncio
import inspect
import math
import re
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Mapping, Sequence

from ..agent_core.agent_loop import (
    AgentLoopConfig,
    PrepareNextTurnContext,
    run_agent_loop,
    run_agent_loop_continue,
    run_agent_loop_result,
    validate_max_turns,
)
from ..agent_core.outcome import LoopSuspended, RunStatus
from ..agent_core.events import MessageEnd, MessageStart, ToolExecutionEnd
from ..agent_core.messages import content_text, create_initial_system_message, get_current_tools, to_tool_declaration
from ..agent_core.types import (
    AgentContext,
    AssistantMessage,
    Message,
    StopReason,
    SystemMessage,
    ToolResultMessage,
    ToolCall,
    UserMessage,
    message_from_json,
)
from ..agent_harness import ExecutionPlan, HarnessEvent, build_execution_plan, plan_mutation_guidance
from ..agent_store import AgentConflict
from ..agent_tool_provenance import policy_fingerprint, policy_for_context
from ..agent_tools import (
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolLoopGuard,
)
from ..agent_tool_routing import (
    ALWAYS_ON_TOOL_NAMES,
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    analyze_agent_tool_routing,
    bound_author_intent_text,
    discoverable_capability_ids,
    route_agent_tools,
)
from ..agent_authorization import decide_tool_authorization, normalize_authorization_mode
from ..agent_tool_proposals import resolve_session_adoption_scope
from .checkpoint import fingerprint_value, load_checkpoint, plan_resume, resume_suspended_turn, tools_fingerprint
from .event_projection import EventProjector
from .extensions import core_tools_for
from .harness_runtime import verify_harness_runtime
from .tool_exposure import (
    MAX_DECLARATION_TOKENS,
    ToolExposureManifest,
    build_tool_exposure_manifest,
    declaration_budget_tokens,
    declaration_token_cost,
    tool_exposure_fingerprints,
)
from .tool_semantic_router import ToolSemanticRouter
from .tools import (
    STOP_RUN_KEY,
    SUSPEND_KEY,
    argument_validator_for,
    core_tools,
    stop_for_suspension,
    stop_run_payload,
    unknown_run_payload,
)
from .provider import build_wire_payload, provider_failure
from .stream_diagnostics import public_stream_diagnostics
from .request_budget import BudgetRejectedStream, RequestBudgetExceeded, inspect_request_budget

__all__ = ["CoreHarness", "CoreRunOutcome"]

EventSink = Callable[[HarnessEvent], Awaitable[None]]
InstructionsFor = Callable[[AgentToolContext, ExecutionPlan | None], str]
MAX_AUTOMATIC_OUTPUT_CONTINUATIONS = 3
MAX_CONTEXT_OVERFLOW_RETRIES_PER_REQUEST = 1
MAX_DISCONNECT_RETRIES_PER_REQUEST = 2
DISCONNECT_RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.5, 1.5)
_TRANSIENT_DISCONNECT_ERROR_TOKENS = (
    "RemoteDisconnected",
    "ConnectionResetError",
    "BrokenPipeError",
    "IncompleteRead",
    "SSLEOFError",
)
_INTERNAL_OUTPUT_CONTINUATION_PREFIX = "[Yanxu internal output continuation v1]"
_INTERNAL_OUTPUT_CONTINUATION_PROMPT = (
    f"{_INTERNAL_OUTPUT_CONTINUATION_PREFIX}\n"
    "上一条助手回复因为单次输出长度上限被截断。请遵循最初用户请求、系统指令和现有授权，"
    "从上一条回复的末尾紧接着继续；不要重复已输出内容、重新开头或改变格式。"
    "如果后续任务需要工具，请提供完整有效的参数并遵守现有授权；无法可靠续写时明确说明未完成。"
)


def _has_visible_output_or_tool_call(message: AssistantMessage) -> bool:
    for block in message.content or ():
        block_type = getattr(block, "type", None)
        if block_type == "text" and str(getattr(block, "text", "") or ""):
            return True
        if isinstance(block, ToolCall) or block_type in {"tool_call", "toolCall"}:
            return True
    return False


def _retryable_disconnect_reason(
    final: AssistantMessage,
    diagnostics: Mapping[str, Any] | None,
) -> str | None:
    if final.stop_reason is not StopReason.ERROR:
        return None
    code, _, detail = str(final.error_message or "").partition(":")
    code = code.strip()
    close_reason = str((diagnostics or {}).get("close_reason") or "").strip()
    if code == "provider_failed" and (
        close_reason == "eof"
        or (not close_reason and "without a terminal frame (EOF)" in detail)
    ):
        return "eof"
    if code == "provider_unavailable":
        if "ConnectionRefusedError" in detail:
            return None
        if any(token in detail for token in _TRANSIENT_DISCONNECT_ERROR_TOKENS):
            return "transport_disconnect"
    return None


async def _sleep_with_cancel(
    delay_seconds: float,
    signal: Any,
    deadline_at: float | None,
) -> bool:
    """Sleep up to delay_seconds in cancellable slices; return False if cancelled or expired."""
    remaining = max(0.0, float(delay_seconds))
    while remaining > 0.0:
        if bool(getattr(signal, "cancelled", False)):
            return False
        if deadline_at is not None and time.time() >= deadline_at:
            return False
        step = min(0.05, remaining)
        await asyncio.sleep(step)
        remaining -= step
    if bool(getattr(signal, "cancelled", False)):
        return False
    if deadline_at is not None and time.time() >= deadline_at:
        return False
    return True


class _DisconnectRecoveryStream:
    """Retry transient stream disconnects only before visible text or tool calls."""

    def __init__(
        self,
        initial: Any,
        initial_raw: Any,
        recover: Callable[
            [Any, int, AssistantMessage, bool, bool, int],
            Awaitable[tuple[Any, Any, int] | None],
        ],
        *,
        initial_ordinal: int = 1,
    ) -> None:
        self._active = initial
        self._active_raw = initial_raw
        self._active_ordinal = initial_ordinal
        self._recover = recover
        self._final: AssistantMessage | None = None

    async def __aiter__(self):
        emitted_start = False
        retry_index = 0
        while True:
            saw_visible_text = False
            saw_tool_call = False
            saw_error = False
            error_frame: Any = None
            async for frame in self._active:
                kind = frame.get("type") if isinstance(frame, Mapping) else getattr(frame, "type", None)
                if kind == "error":
                    saw_error = True
                    error_frame = frame
                    break
                if kind == "start":
                    if emitted_start:
                        continue
                    emitted_start = True
                elif kind == "text_delta":
                    text_delta = frame.get("text_delta") if isinstance(frame, Mapping) else getattr(frame, "text_delta", "")
                    if str(text_delta or ""):
                        saw_visible_text = True
                elif kind in {"toolcall_start", "toolcall_delta", "toolcall_end"}:
                    saw_tool_call = True
                yield frame
            final = await self._active.result()
            retry_index += 1
            recovered = await self._recover(
                self._active_raw,
                self._active_ordinal,
                final,
                saw_visible_text,
                saw_tool_call,
                retry_index,
            )
            if recovered is not None:
                self._active, self._active_raw, self._active_ordinal = recovered
                continue
            self._final = final
            if saw_error and error_frame is not None:
                yield error_frame
            return

    async def result(self) -> AssistantMessage:
        if self._final is None:
            self._final = await self._active.result()
        return self._final


class _ContextOverflowRecoveryStream:
    """Hide only a clean, explicit provider context rejection while one retry is prepared."""

    def __init__(
        self,
        initial: Any,
        recover: Callable[[AssistantMessage, bool], Awaitable[Any | None]],
        on_retry_final: Callable[[AssistantMessage], Awaitable[None]] | None = None,
    ) -> None:
        self._initial = initial
        self._recover = recover
        self._on_retry_final = on_retry_final
        self._active = initial
        self._final: AssistantMessage | None = None
        self._retry_final_notified = False

    async def _notify_retry_final(self) -> None:
        if (
            self._active is self._initial
            or self._on_retry_final is None
            or self._retry_final_notified
            or self._final is None
        ):
            return
        self._retry_final_notified = True
        await self._on_retry_final(self._final)

    async def __aiter__(self):
        saw_frame = False
        async for frame in self._initial:
            kind = frame.get("type") if isinstance(frame, Mapping) else getattr(frame, "type", None)
            if kind == "error":
                final = await self._initial.result()
                retry_stream = await self._recover(final, saw_frame)
                if retry_stream is not None:
                    self._active = retry_stream
                    async for retry_frame in retry_stream:
                        yield retry_frame
                    self._final = await retry_stream.result()
                    await self._notify_retry_final()
                    return
                self._final = final
                yield frame
                return
            saw_frame = True
            yield frame
        self._final = await self._initial.result()
        retry_stream = await self._recover(self._final, saw_frame)
        if retry_stream is not None:
            self._active = retry_stream
            async for retry_frame in retry_stream:
                yield retry_frame
            self._final = await retry_stream.result()
            await self._notify_retry_final()

    async def result(self) -> AssistantMessage:
        if self._final is None:
            self._final = await self._active.result()
        await self._notify_retry_final()
        return self._final


class _RequestUsageStream:
    """Keep provider input usage tied to the exact request that produced it."""

    def __init__(self, stream: Any, on_result: Callable[[AssistantMessage], Awaitable[None]]) -> None:
        self._stream = stream
        self._on_result = on_result
        self._reported = False

    async def __aiter__(self):
        async for frame in self._stream:
            yield frame

    async def result(self) -> AssistantMessage:
        final = await self._stream.result()
        if not self._reported:
            self._reported = True
            await self._on_result(final)
        return final


class _RunDeadlineStream:
    """期限到点时的核心流：不再派发，给模型循环一个明确的失败终态。

    与 `BudgetRejectedStream` 同一个形状（`StopReason.ERROR` + `代码: 人话`），宿主的
    `_finish` 因此按同一条路取出 `max_runtime_exceeded`；**不是**「跑完了但没答案」。
    """

    def __init__(self, model: Any, deadline_at: float | None) -> None:
        self._result = AssistantMessage(
            provider=str(getattr(model, "provider", "") or ""),
            model=str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            stop_reason=StopReason.ERROR,
            error_message=(
                "max_runtime_exceeded: 这一跑的期限已到，已停止派发新的模型请求；"
                "已发生的效果与证据保留在账本里，请缩小任务或重新发起。"
                + (f"（期限 {deadline_at:.0f}）" if deadline_at is not None else "")
            ),
        )

    async def __aiter__(self):
        yield {"type": "error"}

    async def result(self) -> AssistantMessage:
        return self._result


class _MeteredStream:
    """把"一次真实派发"接到 typed 预算：成功消费后 settle，流里炸了就 unknown。

    为什么包一层而不是在 `report_usage` 里结算：`report_usage` 只在拿到终态消息时跑，
    连接中断/迭代器抛错那条路根本不经过它 —— 那正是"请求已经发出去、结果不可证"的形状，
    必须落 `unknown` 继续占额，而不是悄悄释放。
    """

    def __init__(self, inner: Any, *, meter: Any, reservation: Any) -> None:
        self._inner = inner
        self._meter = meter
        self._reservation = reservation
        self._settled = False

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        try:
            async for frame in self._inner:
                yield frame
        except BaseException as exc:  # noqa: BLE001 - 任何中断都是"结果不可证"
            await self._mark_unknown(f"{type(exc).__name__}")
            raise

    async def _mark_unknown(self, reason: str) -> None:
        if self._settled:
            return
        self._settled = True
        try:
            await self._meter.unknown(self._reservation, f"dispatch outcome unknown: {reason}")
        except Exception:  # noqa: BLE001 - 记账失败不许掩盖原始失败
            pass

    async def result(self) -> Any:
        try:
            final = await self._inner.result()
        except BaseException as exc:  # noqa: BLE001
            await self._mark_unknown(f"{type(exc).__name__}")
            raise
        if not self._settled:
            self._settled = True
            try:
                await self._meter.settle(self._reservation)
            except Exception:  # noqa: BLE001 - 结算失败不改写这次请求已经发生的事实
                pass
        return final


class _DispatchRefusedStream:
    """宿主闸门拒绝派发时的核心流：不碰 Provider，给循环一个明确的失败终态。

    闸门回的是 `代码: 人话`（例如 `child-budget-exhausted: ...`），`_finish` 因此按同一条路
    取出那个码；**不是**「跑完了但没答案」，也不是重试 —— 拒绝的事实已经落账。
    """

    def __init__(self, model: Any, refusal: str) -> None:
        code, _, detail = str(refusal).partition(":")
        message = f"{code.strip()}: {detail.strip()}" if detail.strip() else str(refusal)
        self._result = AssistantMessage(
            provider=str(getattr(model, "provider", "") or ""),
            model=str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            stop_reason=StopReason.ERROR,
            error_message=message,
        )

    async def __aiter__(self):
        yield {"type": "error"}

    async def result(self) -> AssistantMessage:
        return self._result


class _CancelledBeforeDispatchStream:
    """取消已经落地时的核心流：**不再派发**，给循环一个明确的取消终态。

    包内契约把「取消」的检查放在模型流与工具批次上（`_drive_loop` 只在回合边界看信号，
    工具批次被打断之后同一回合的动作链还会走到下一次请求），所以宿主这一层的派发闸门必须
    自己看信号：已经取消就不再发请求，回一个 `ABORTED` 终态（`_finish` 把它落成 `canceled`）。
    这不是失败，也不是「跑完了」：它是「这一跑被取消，请求没有发出去」。
    """

    def __init__(self, model: Any, reason: str = "") -> None:
        self._result = AssistantMessage(
            provider=str(getattr(model, "provider", "") or ""),
            model=str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
            stop_reason=StopReason.ABORTED,
            error_message=reason or "cancelled: 这一跑已取消，不再派发新的模型请求。",
        )

    async def __aiter__(self):
        yield {"type": "aborted"}

    async def result(self) -> AssistantMessage:
        return self._result


class _ContextOverflowRejectedStream:
    """A local second gate rejection with the same recoverable context error contract."""

    def __init__(self) -> None:
        self._final = AssistantMessage(
            content=[],
            stop_reason=StopReason.ERROR,
            error_message=provider_failure(
                "provider_context_overflow",
                "压缩后仍超出模型上下文窗口；已完成的工具操作不会重复执行，请缩小任务或换用窗口更大的模型。",
            ),
        )

    async def __aiter__(self):
        yield {"type": "error"}

    async def result(self) -> AssistantMessage:
        return self._final

_RETRY_CONTINUATION_CUES = (
    "再试一次", "再试下", "再试一遍", "重试一次", "重试一下", "重新试一次", "重新试一下",
    "重新执行", "再执行一次", "再跑一次", "工具应该可用了",
)
_RETRY_CONTINUATION_NEGATIONS = (
    "不要再试", "别再试", "先别再试", "不用再试", "不必再试", "不要重试", "别重试",
    "不用重试", "不必重试", "先不重试", "暂不重试", "无需重试", "不要重新执行", "别重新执行",
)
_RETRY_NON_REQUEST_QUESTION_CUES = ("要不要", "需不需要", "是否", "是不是")
_RETRY_POLITE_REQUEST_CUES = ("能不能", "可不可以")
_RETRY_TOOL_PROBE = re.compile(
    r"(?:^|[，,。；;\n])\s*(?:你|请)?"
    r"(?:再试一次|再试下|再试一遍|重试一次|重试一下)[，,\s]*"
    r"(?:看看|看下|看一下)(?:工具|能力)(?:恢复|可用)"
)
# A polite *question* about retrying ("能不能重新执行？") asks whether it can be
# retried; it is not an instruction to retry, so it must not inherit the prior
# write route (plan §6：问句与工具恢复状态查询不继承历史写许可). The same question
# with a concrete object ("能不能再试一次入库") is a request, not a question.
_RETRY_POLITE_PREFIX = re.compile(r"^(?:你)?\s*(?:能不能|可不可以|能否)\s*")
_RETRY_QUESTION_ONLY_TAIL = re.compile(
    r"^(?:再试一次|再试下|再试一遍|重试一次|重试一下|重新试一次|重新试一下|"
    r"重新执行|再执行一次|再跑一次)"
    r"(?:吧|呢|啊|呀)?[，,。\s]*"
    r"(?:(?:看看|看下|看一下)(?:工具|能力)?(?:恢复|可用)(?:了)?(?:吗|么|呢)?)?"
    r"[？?。\s]*$"
)


def _is_polite_question_only_retry(prompt: str) -> bool:
    """True when a politely phrased prompt is a question, not a retry instruction."""

    text = bound_author_intent_text(prompt).casefold().strip()
    prefix = _RETRY_POLITE_PREFIX.match(text)
    if prefix is None:
        return False
    return _RETRY_QUESTION_ONLY_TAIL.fullmatch(text[prefix.end():].strip()) is not None


def _is_explicit_retry_prompt(prompt: str) -> bool:
    text = bound_author_intent_text(prompt).casefold()
    polite_retry_request = any(cue in text for cue in _RETRY_POLITE_REQUEST_CUES)
    return (
        any(cue in text for cue in _RETRY_CONTINUATION_CUES)
        and not any(cue in text for cue in _RETRY_CONTINUATION_NEGATIONS)
        and not any(cue in text for cue in _RETRY_NON_REQUEST_QUESTION_CUES)
        and not _is_polite_question_only_retry(prompt)
        # A request to try, followed by a tool-health question, is still an
        # instruction. "能不能再试一次入库" is also a polite request; pure
        # choice questions and negated retries remain read-only.
        and (
            not text.rstrip().endswith(("吗", "么", "呢", "?", "？"))
            or _RETRY_TOOL_PROBE.search(text) is not None
            or polite_retry_request
        )
    )


def _last_author_prompt(history: Sequence[Any]) -> str:
    """Recover the last authored task through a chain of short retry messages.

    Only user-authored messages are considered. Keep a few recent retry turns in
    case they add task detail, then stop at the preceding non-retry user request;
    assistant and tool output never become routing evidence.
    """
    retry_prompts: list[str] = []
    for message in reversed(history):
        if isinstance(message, Mapping):
            role = str(message.get("role") or "")
            content = message.get("content")
        else:
            role = str(getattr(message, "role", "") or "")
            content = getattr(message, "content", None)
        if role != "user":
            continue
        if isinstance(content, str):
            text = content
        elif isinstance(content, Sequence):
            parts: list[str] = []
            for block in content:
                if isinstance(block, Mapping):
                    kind = block.get("type")
                    value = block.get("text")
                else:
                    kind = getattr(block, "type", None)
                    value = getattr(block, "text", None)
                if kind == "text" and isinstance(value, str):
                    parts.append(value)
            text = "\n".join(parts)
        else:
            text = ""
        text = text.strip()
        if not text:
            continue
        if text == _INTERNAL_OUTPUT_CONTINUATION_PROMPT:
            continue
        if _is_explicit_retry_prompt(text):
            retry_prompts.append(text)
            continue
        return "\n".join((text, *reversed(retry_prompts[-3:])))
    return "\n".join(reversed(retry_prompts[-3:]))


def _routing_prompt_for_retry(prompt: str, history: Sequence[Any] | None) -> str:
    """Resolve an explicit short retry against the preceding author request for routing only."""

    if not _is_explicit_retry_prompt(prompt) or not history:
        return prompt
    previous = _last_author_prompt(history).strip()
    if not previous:
        return prompt
    return f"{previous}\n{prompt}"


_SHORT_PROPOSAL_CONFIRMATION = re.compile(
    r"(?:可以(?:的)?|好(?:的)?|行|没问题|同意)"
    r"(?:[，,\s]*(?:先)?(?:暂存|整理提案))?[。.!！\s]*"
)
_SHORT_MATERIALS_WRITE_CONFIRMATION = re.compile(
    r"(?:就这样|按这个来|按上面的来|照这个执行|可以(?:的)?|好(?:的)?|行|没问题|同意|确认)"
    r"(?:[，,\s]*(?:现在)?(?:直接)?(?:写入|入库|落库))?[。.!！\s]*"
)
_MATERIALS_APPROVAL_ASSERTION = re.compile(
    r"(?:对话中|对话里|前面的对话中|上面的对话中|刚才|前面|上面|之前)[^。！？?\n]{0,32}"
    r"(?:已|已经)(?:明确)?(?:批准|确认|采纳|同意)"
)
_MATERIAL_PROPOSAL_OFFER = re.compile(
    r"(?:补|新增|新建|创建|建立|整理|暂存|生成|提出)[^。！？?\n]{0,200}?"
    r"(?:关系|人物|角色|资料|设定|地点|故事线)(?:变更)?(?:提案|候选)"
)
_PROPOSAL_OFFER_QUESTION = re.compile(
    r"(?:要不要|是否需要|需不需要|需要我)[^。！？?\n]{0,80}"
    r"(?:排上|暂存|整理|生成|提出|补上|继续|开始)[？?]\s*$"
)
_MATERIALS_CANON_WRITE_QUESTION = re.compile(
    r"(?:要不要|是否需要|需不需要|需要我|要我|要现在|是否)[^。！？?\n]{0,260}"
    r"(?:直接)?(?:写入(?:正典|故事资料|资料库|资料)|写进正典|写进资料库|入库|进库|落库|提交到正典|"
    r"采用(?:这些|上面的|刚才的)?(?:资料|提案|关系)|采纳(?:这些|上面的|刚才的)?(?:资料|提案|关系))"
    r"[^。！？?\n]*[？?]"
)
_MATERIALS_CANON_WRITE_CONDITIONAL = re.compile(
    r"(?:如果|若)[^。！？?\n]{0,100}(?:你希望|你想|你要|需要我|想要)"
    r"[^。！？?\n]{0,140}(?:直接)?(?:写入(?:正典|故事资料|资料库|资料)|写进正典|写进资料库|入库|进库|落库|提交到正典|"
    r"采用(?:这些|上面的|刚才的)?(?:资料|提案|关系)|采纳(?:这些|上面的|刚才的)?(?:资料|提案|关系))"
)
_MATERIALS_CANON_WRITE_PENDING = re.compile(
    r"(?:待|等)[^。！？?\n]{0,100}(?:你确认|作者确认|确认后)"
    r"[^。！？?\n]{0,100}(?:写入|写进正典|入库|进库|落库|提交到正典|建立|创建)"
)
_MATERIALS_CANON_TARGET = re.compile(r"(?:人物|角色|关系|故事资料|资料|设定|地点|故事线|正典|提案)")
_MATERIALS_NO_WRITE_CUES = (
    "不涉及写入", "不写入", "暂不写入", "不入库", "暂不入库", "不落库", "暂不落库",
    "不要写入", "不要入库", "不要落库", "先别写入", "先别入库", "先别落库",
    "不提交到正典", "不要采用", "不采用", "先不采用", "撤回批准", "取消这批", "停止写入",
)
_MATERIALS_CHANGE_REQUEST = re.compile(
    r"(?:补充?|补上|新增|增加|新建|添加|加入|追加|建立|创建|修改|改成|更改|删除|移除|完善|重写|重新整理)"
    r"[^。！？?\n]{0,120}(?:关系|人物|角色|资料|设定|地点|故事线)"
    r"|(?:把|将)[^。！？?\n]{1,80}(?:关系|人物|角色|资料|设定|地点|故事线)"
    r"[^。！？?\n]{0,60}(?:补|补上|新增|增加|添加|加入|加上|建立|创建|修改|改成|更改|删除|移除)"
    r"|(?:第[一二三四五六七八九十\d]+条|其中一条|最后一条)[^。！？?\n]{0,80}(?:改为|改成|调整为|替换成)"
)


def _message_role_stop_text(message: Any) -> tuple[str, Any, str]:
    if isinstance(message, Mapping):
        role = str(message.get("role") or "")
        stop = message.get("stop_reason")
        blocks = message.get("content")
    else:
        role = str(getattr(message, "role", "") or "")
        stop = getattr(message, "stop_reason", None)
        blocks = getattr(message, "content", None)
    if isinstance(blocks, str):
        return role, stop, blocks
    if isinstance(blocks, Sequence):
        text = "\n".join(
            str(block.get("text") or "") if isinstance(block, Mapping) else str(getattr(block, "text", "") or "")
            for block in blocks
            if (block.get("type") if isinstance(block, Mapping) else getattr(block, "type", None)) == "text"
        )
        return role, stop, text
    return role, stop, ""


def _final_offer_paragraph(text: str) -> str:
    paragraph = re.split(r"\n\s*\n", text.strip())[-1]
    if len(paragraph) > 1_000:
        return ""
    return bound_author_intent_text(paragraph)


def _is_materials_canon_write_offer(text: str) -> bool:
    # Assistant answers can contain both a write offer and a separate text-only
    # fallback. Evaluate each paragraph independently so the fallback's
    # ``不涉及写入`` wording cannot veto an earlier, explicit write offer.
    paragraphs = re.split(r"\n\s*\n", text.strip())
    for index, paragraph in enumerate(paragraphs):
        offer = bound_author_intent_text(paragraph)
        if not offer or any(cue in offer for cue in _MATERIALS_NO_WRITE_CUES):
            continue
        has_write_offer = (
            _MATERIALS_CANON_WRITE_QUESTION.search(offer) is not None
            or _MATERIALS_CANON_WRITE_CONDITIONAL.search(offer) is not None
            or _MATERIALS_CANON_WRITE_PENDING.search(offer) is not None
        )
        has_target = _MATERIALS_CANON_TARGET.search(offer) is not None
        if not has_target and index > 0:
            # Assistant answers often name the pending batch in one paragraph
            # and ask whether to apply it in the next. Bind only the immediately
            # preceding paragraph; never borrow a target from an older topic.
            previous = bound_author_intent_text(paragraphs[index - 1])
            has_target = (
                not any(cue in previous for cue in _MATERIALS_NO_WRITE_CUES)
                and _MATERIALS_CANON_TARGET.search(previous) is not None
            )
        if has_write_offer and has_target:
            return True
    return False


def _has_prior_material_write_approval(history: Sequence[Any] | None) -> bool:
    """Find a still-valid approval for an explicit assistant-offered material batch."""
    if not history:
        return False
    awaiting_write_approval = False
    approved = False
    for message in history:
        role, stop, text = _message_role_stop_text(message)
        if role == "assistant":
            if stop == StopReason.STOP and _is_materials_canon_write_offer(text):
                # A later offer describes a new batch and needs its own answer.
                awaiting_write_approval = True
                approved = False
            continue
        if role != "user":
            continue
        text = bound_author_intent_text(text).strip()
        if not text:
            continue
        affirmative = (
            _SHORT_MATERIALS_WRITE_CONFIRMATION.fullmatch(text) is not None
            or _MATERIALS_APPROVAL_ASSERTION.search(text) is not None
            # A retry is assent only when it answers an explicit offer to
            # retry applying this batch; it does not grant approval by itself.
            or _is_explicit_retry_prompt(text)
        ) and not any(cue in text for cue in _MATERIALS_NO_WRITE_CUES)
        if awaiting_write_approval:
            approved = affirmative
            awaiting_write_approval = False
            continue
        if approved and (
            any(cue in text for cue in _MATERIALS_NO_WRITE_CUES)
            or _MATERIALS_CHANGE_REQUEST.search(text) is not None
        ):
            approved = False
    return approved


def _routing_prompt_for_confirmation(
    prompt: str,
    history: Sequence[Any] | None,
    *,
    author_prompt: str | None = None,
) -> str:
    """Resolve the author's reply to the latest completed material offer.

    Assent to a text-only proposal offer can expose staging tools. Assent to an
    explicit canon-write question is the author's approval for that specific
    conversation item, so both staging and apply tools are exposed in this turn.
    The model still receives the original author message. Quotes, tool output,
    failed/unfinished answers and older offers cannot supply the referent.
    """
    if not history:
        return prompt
    clean_prompt = bound_author_intent_text(author_prompt if author_prompt is not None else prompt).strip()
    carries_prior_approval = (
        _has_prior_material_write_approval(history)
        and (
            _is_explicit_retry_prompt(clean_prompt)
            or _MATERIALS_APPROVAL_ASSERTION.search(clean_prompt) is not None
        )
        and _MATERIALS_CHANGE_REQUEST.search(clean_prompt) is None
        and not any(cue in clean_prompt for cue in _MATERIALS_NO_WRITE_CUES)
    )
    write_approval = (
        _SHORT_MATERIALS_WRITE_CONFIRMATION.fullmatch(clean_prompt) is not None
        or _MATERIALS_APPROVAL_ASSERTION.search(clean_prompt) is not None
        or carries_prior_approval
    )
    stage_confirmation = _SHORT_PROPOSAL_CONFIRMATION.fullmatch(clean_prompt) is not None
    if not write_approval and not stage_confirmation:
        return prompt
    if any(cue in clean_prompt for cue in _MATERIALS_NO_WRITE_CUES):
        return prompt
    role, stop, text = _message_role_stop_text(history[-1])
    if role != "assistant" or stop != StopReason.STOP:
        if carries_prior_approval:
            return f"采纳这些提案并入库。仅限此前明确批准的内容。\n{prompt}"
        return prompt
    # Only the final paragraph can be the question the author just answered.
    offer = _final_offer_paragraph(text)
    final_paragraph_is_write_question = any(
        pattern.search(offer) is not None
        for pattern in (
            _MATERIALS_CANON_WRITE_QUESTION,
            _MATERIALS_CANON_WRITE_CONDITIONAL,
            _MATERIALS_CANON_WRITE_PENDING,
        )
    )
    direct_write_question = (
        final_paragraph_is_write_question
        and _is_materials_canon_write_offer(text)
    )
    retry_confirms_direct_write = (
        direct_write_question
        and _is_explicit_retry_prompt(clean_prompt)
        and _MATERIALS_CHANGE_REQUEST.search(clean_prompt) is None
    )
    if (write_approval or retry_confirms_direct_write) and direct_write_question:
        # The author's answer approves the specific material offer. Expose the
        # proposal and apply tools together so the approved change can be
        # committed in this turn without a second staging-review prompt.
        return f"提出资料变更，并采纳这些提案入库。仅限此前明确批准的内容。\n{prompt}"
    if carries_prior_approval:
        # The current answer continues a previously approved batch after a failed
        # turn; any new material content or cancellation invalidates this path.
        return f"提出资料变更，并采纳这些提案入库。仅限此前明确批准的内容。\n{prompt}"
    if not stage_confirmation:
        return prompt
    question = _PROPOSAL_OFFER_QUESTION.search(offer)
    if (
        question is None
        or len(_MATERIAL_PROPOSAL_OFFER.findall(offer)) != 1
        or any(cue in offer[:question.start()] for cue in ("不要", "不需要", "无需", "暂不", "先不", "不用", "不必", "别"))
    ):
        return prompt
    # Normalize to one staged capability instead of feeding assistant prose
    # (which may mention later adoption or unrelated operations) into routing.
    return f"提出资料变更，整理待审提案。\n{prompt}"


def _has_author_confirmation(context: Any, action: str) -> bool:
    """True when this turn already holds a server-recorded author confirmation.

    The record itself is the authorization (it freezes the exact proposal set and
    versions), so this is deliberately mode-independent: an author who explicitly
    confirms an adoption in the current message is not asked for a second card in
    `ask` mode either (plan §6, acceptance scenario 3).
    """

    journal = getattr(context, "operation_journal", None)
    getter = getattr(journal, "get_author_confirmation", None)
    if not callable(getter):
        return False
    try:
        record = getter(turn_id=str(context.turn_id), action=action)
    except Exception:
        return False
    return bool(isinstance(record, Mapping) and record.get("status") == "active")


def _record_author_adoption_confirmation(context: Any, decision: Any) -> None:
    """Record the author's own adoption instruction as a server-side scope.

    TA01: the author's explicit instruction to adopt is the authority, and the
    *scope* it refers to is resolved from this session's stored pending
    proposals - never from the model, and never from the routing rule id alone.
    A non-unique reference stays unresolved so the author is asked once instead
    of the server guessing. The record is mode-independent: the author's explicit
    confirmation is the decision, so no second card is requested in `ask` either.
    """

    profile_ids = tuple(getattr(decision, "profile_ids", ()) or ())
    if "materials_apply" not in profile_ids:
        return
    evidence = tuple(getattr(decision, "rule_match_evidence", ()) or ())
    explicit = any(
        str(getattr(item, "profile_id", "")) == "materials_apply"
        and str(getattr(item, "evidence_level", "")) == "explicit"
        and not getattr(item, "rejected_reason", "")
        for item in evidence
    )
    if not explicit:
        return
    journal = getattr(context, "operation_journal", None)
    recorder = getattr(journal, "record_author_confirmation", None)
    if not callable(recorder):
        return
    store = getattr(context, "store", None)
    if store is None:
        return
    try:
        proposal_ids = resolve_session_adoption_scope(store, str(context.session_id))
    except Exception:
        # Scope resolution is a read of project state; an unreadable store must
        # not turn into an authorization. The tool call then takes the normal
        # approval path.
        return
    if not proposal_ids:
        return
    try:
        recorder(
            session_id=str(context.session_id),
            turn_id=str(context.turn_id),
            attempt_id=str(context.attempt_id),
            proposal_ids=list(proposal_ids),
        )
    except Exception:
        return


@dataclass(frozen=True)
class CoreRunOutcome:
    """一次 core 回合的宿主事实。`messages` 是 core 消息，可 `message_to_json` 落库。"""

    status: str
    output: str | None = None
    pending: Mapping[str, Any] | None = None
    messages: tuple[Message, ...] = ()
    usage: Mapping[str, Any] = field(default_factory=dict)
    detail: Mapping[str, Any] = field(default_factory=dict)
    exposure_manifest: Mapping[str, Any] | None = None


def _max_turns_validation_failure(max_turns: Any) -> CoreRunOutcome | None:
    try:
        validate_max_turns(max_turns)
    except ValueError as exc:
        return CoreRunOutcome(
            status="failed",
            detail={"code": "invalid_max_turns", "message": str(exc)},
        )
    return None


@dataclass
class _RunFace:
    """一次运行的可变面：投影器、被攒下来的 usage、以及本轮之前已经在场的那段 transcript。"""

    projector: EventProjector
    leading: list[Any]
    history: list[Any]
    plan: ExecutionPlan
    loop_guard: ToolLoopGuard
    initial_mutations: int
    deferred_usage: list[HarnessEvent] = field(default_factory=list)
    assistant_turns: int = 0
    pending_output_segment: str | None = None
    output_segments: list[str] = field(default_factory=list)
    output_continuations: int = 0
    continuation_response_pending: bool = False
    continuation_chain_safe: bool = True
    continuation_complete: bool = False
    continuation_final_text: str | None = None


def _routing_trace_record(
    *,
    context: AgentToolContext,
    decision: Any,
    semantic_outcome: Any,
    semantic_called: bool,
    router: Any,
    routing_mode: str,
    routing_strategy: str,
    semantic_strategy: str,
    history_evidence: Sequence[str],
    duration_ms: int,
    catalog_version: str,
    rule_analysis: Any = None,
    semantic_dispatch_reason: str = "not_recorded",
    discovery_state: Mapping[str, Any] | None = None,
    authorization_requirements: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    profile_ids = {profile.id for profile in ROUTING_PROFILES}
    object_domains = {domain for profile in ROUTING_PROFILES for domain in profile.object_domains}
    outcome_trace = (
        semantic_outcome.get("trace", {})
        if isinstance(semantic_outcome, Mapping)
        else getattr(semantic_outcome, "trace", {})
    )
    if not isinstance(outcome_trace, Mapping):
        outcome_trace = {}

    def safe_number(value: Any, minimum: float = 0.0, maximum: float = 1.0) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        number = float(value)
        return number if math.isfinite(number) and minimum <= number <= maximum else None

    def safe_ids(value: Any, *, allow_none: bool = False, limit: int = 32) -> list[str]:
        if not isinstance(value, (list, tuple)):
            return []
        allowed = profile_ids | ({"none"} if allow_none else set())
        return list(dict.fromkeys(item for item in value if isinstance(item, str) and item in allowed))[:limit]

    raw_domains = outcome_trace.get("object_domains", ())
    domains = (
        [item for item in raw_domains if isinstance(item, str) and item in object_domains][:32]
        if isinstance(raw_domains, (list, tuple)) else []
    )
    if not domains:
        domains = sorted({
            item.object_domain for item in decision.rule_match_evidence
            if item.object_domain in object_domains
        })[:32]
    candidates = safe_ids(outcome_trace.get("candidate_profile_ids"), limit=32)
    probabilities: list[list[Any]] = []
    raw_probabilities = outcome_trace.get("probabilities", ())
    if isinstance(raw_probabilities, (list, tuple)):
        for row in raw_probabilities[:13]:
            if not isinstance(row, (list, tuple)) or len(row) != 2:
                continue
            key = row[0]
            score = safe_number(row[1])
            if isinstance(key, str) and (key in profile_ids or key == "none") and score is not None:
                probabilities.append([key, score])
    choice = outcome_trace.get("choice", "")
    if not isinstance(choice, str) or (choice not in profile_ids and choice != "none"):
        choice = ""
    source = outcome_trace.get("result_source", "")
    safe_sources = {
        "not_called", "single_candidate", "model", "model_error", "vector_backend",
        "injected_router", "canceled_unknown", "cache",
    }
    if source not in safe_sources:
        source = "injected_router" if semantic_called else "not_called"
    request_sent = outcome_trace.get("request_sent") is True
    request_status = outcome_trace.get("request_status")
    if request_status not in {"not_sent", "sent", "unknown"}:
        if source == "canceled_unknown":
            request_status = "unknown"
        elif request_sent:
            request_status = "sent"
        elif semantic_called and source == "injected_router":
            request_status = "unknown"
        else:
            request_status = "not_sent"
    status = str(decision.semantic_status or "not_configured")
    if not re.fullmatch(r"[a-z0-9_]{1,80}", status):
        status = "failed"
    fallback_reason = str(decision.semantic_fallback_reason or "")
    if not re.fullmatch(r"[a-z0-9_]{0,240}", fallback_reason):
        fallback_reason = "semantic_backend_failed"
    retained_history = [
        item for item in history_evidence
        if item in {"current_author", "author_history_derived", "retry", "confirmation", "approved_batch"}
    ][:8]
    replaced_weak = safe_ids(getattr(decision, "replaced_weak_profile_ids", ()))
    accepted_profiles = safe_ids(decision.semantic_profile_ids, limit=8)
    rejection_by_profile = {
        profile_id: reason
        for profile_id, reason in decision.semantic_rejections[:32]
        if isinstance(profile_id, str) and profile_id in profile_ids and isinstance(reason, str)
    }
    candidate_assessments = [
        {
            "profile_id": profile_id,
            "state": (
                "accepted" if profile_id in accepted_profiles
                else "rejected" if profile_id in rejection_by_profile
                else "uncertain"
            ),
            "reason": rejection_by_profile.get(profile_id, ""),
        }
        for profile_id in candidates
    ]
    rule_matches = [
        {
            "rule_id": item.rule_id,
            "profile_id": item.profile_id,
            "clause_index": item.clause_index,
            "object_domain": item.object_domain,
            "operation": item.operation,
            "evidence_level": item.evidence_level,
            "source": "deterministic_rule",
            "rejected_reason": item.rejected_reason,
        }
        for item in decision.rule_match_evidence[:128]
    ]
    raw_candidate_count = outcome_trace.get("candidate_count", len(candidates))
    candidate_count = (
        raw_candidate_count
        if isinstance(raw_candidate_count, int) and not isinstance(raw_candidate_count, bool) and 0 <= raw_candidate_count <= 1000
        else len(candidates)
    )
    rule_evidence = getattr(rule_analysis, "rule_match_evidence", ())
    if not isinstance(rule_evidence, (list, tuple)):
        rule_evidence = ()
    rule_coverage = {
        "matched_profile_ids": safe_ids(getattr(rule_analysis, "profile_ids", ())),
        "explicit_profile_ids": safe_ids([
            item.profile_id for item in rule_evidence
            if item.evidence_level == "explicit" and not item.rejected_reason
        ]),
        "weak_profile_ids": safe_ids([
            item.profile_id for item in rule_evidence
            if item.evidence_level == "weak" and not item.rejected_reason
        ]),
        "rejected_rule_count": min(128, sum(bool(item.rejected_reason) for item in rule_evidence)),
        "has_uncovered_action": bool(getattr(rule_analysis, "has_uncovered_action", False)),
    }

    def safe_count(value: Any) -> int | None:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 65_536:
            return None
        return value

    raw_budget = {
        key: safe_count(outcome_trace.get(source_key))
        for key, source_key in (
            ("question_count", "question_count"),
            ("request_bytes", "request_bytes"),
            ("request_characters", "request_characters"),
            ("estimated_input_tokens", "estimated_input_tokens"),
        )
    }
    dispatch_reason = (
        semantic_dispatch_reason
        if isinstance(semantic_dispatch_reason, str) and re.fullmatch(r"[a-z0-9_]{1,80}", semantic_dispatch_reason)
        else "not_recorded"
    )
    raw_discovery = discovery_state if isinstance(discovery_state, Mapping) else {}
    discovery_calls = raw_discovery.get("calls", 0)
    expansions = raw_discovery.get("expansions", 0)
    pending_groups = raw_discovery.get("pending_capability_requests", ())
    if not isinstance(pending_groups, (list, tuple)):
        pending_groups = ()
    authorization_mode = getattr(context, "authorization_mode", "auto")
    if authorization_mode not in {"ask", "auto", "full"}:
        authorization_mode = "auto"
    safe_requirements: list[dict[str, str]] = []
    for item in authorization_requirements[:128]:
        if not isinstance(item, Mapping):
            continue
        tool_name = item.get("tool_name")
        requirement = item.get("decision")
        authorization_source = item.get("source")
        if (
            isinstance(tool_name, str) and tool_name in decision.tool_names
            and requirement in {"approval_required", "session_grant", "read_only"}
            and authorization_source in {
                "author_action", "authorization_mode", "session_grant", "read_only",
                "author_confirmation",
            }
        ):
            safe_requirements.append(
                {"tool_name": tool_name, "decision": requirement, "source": authorization_source}
            )
    return {
        "trace_version": 2,
        "attempt_id": str(context.attempt_id or "")[:160],
        "routing_mode": routing_mode,
        "routing_strategy": routing_strategy,
        "semantic_strategy": semantic_strategy,
        "router_backend": type(router).__name__ if semantic_called and router is not None else "",
        "policy_version": "agent-intent-v3",
        "catalog_version": catalog_version,
        "rule_coverage": rule_coverage,
        "semantic_dispatch": {"called": semantic_called, "reason": dispatch_reason},
        "discovery": {
            "calls": discovery_calls,
            "expansions": expansions,
            "pending_capability_requests": list(pending_groups)[:128],
        },
        "authorization": {
            "mode": authorization_mode,
            "requirements": safe_requirements,
        },
        "history_evidence": retained_history,
        "rule_matches": rule_matches,
        "semantic_decision": {
            "author_phase": decision.phase,
            "status": status,
            "fallback_reason": fallback_reason,
            "object_domains": domains,
            "candidate_count": candidate_count,
            "candidate_profile_ids": candidates,
            "accepted_profile_ids": accepted_profiles,
            "uncertain_profile_ids": [
                item["profile_id"] for item in candidate_assessments if item["state"] == "uncertain"
            ],
            "candidate_assessments": candidate_assessments,
            "candidate_budget": raw_budget,
            "candidates_truncated": (
                outcome_trace.get("candidates_truncated") is True or candidate_count > len(candidates)
            ),
            "none_offered": outcome_trace.get("none_offered") is True,
            "request_sent": request_sent,
            "request_status": request_status,
            "result_source": source,
            "choice": choice,
            "confidence": safe_number(outcome_trace.get("confidence")),
            "probabilities": probabilities,
            "confidence_threshold": safe_number(outcome_trace.get("confidence_threshold")),
            "margin_threshold": safe_number(outcome_trace.get("margin_threshold")),
            "observed_margin": safe_number(outcome_trace.get("observed_margin"), -1, 1),
            "filtered_profiles": [list(item) for item in decision.semantic_rejections[:32]],
            "replaced_weak_profile_ids": replaced_weak[:32],
            "retained_explicit_profile_ids": list(decision.explicit_profile_ids[:32]),
        },
        "final": {
            "profile_ids": list(decision.profile_ids[:128]),
            "capability_ids": list(decision.capability_ids[:128]),
            "tool_names": sorted(decision.tool_names)[:128],
        },
        "duration_ms": max(0, min(60_000, int(duration_ms))),
        "truncated": False,
        "omitted_count": 0,
    }


class CoreHarness:
    #: 当前这一跑的取消信号（派发闸门用）；`None` = 这一跑没有取消信号。
    _active_cancellation_token: Any = None

    """本构建唯一的活动模型循环：kwargs 与服务层调用点同名，返回值是宿主的中立形状。"""

    def __init__(
        self,
        registry: AgentToolRegistry,
        *,
        stream_fn: Any,
        instructions_for: InstructionsFor | None = None,
        enabled_extensions: Sequence[str] | None = None,
        projector_factory: Callable[[], EventProjector] = EventProjector,
        max_turns: int | None = None,
        max_mutations: int | None = None,
        model: Any = None,
        routing_mode: str = "off",
        routing_strategy: str = "rules",
        semantic_router: ToolSemanticRouter | None = None,
        semantic_priority: str = "rules_first",
        on_tool_batch_complete: Callable[[AssistantMessage, Sequence[ToolResultMessage]], Any] | None = None,
        context_projector: Callable[[Sequence[Any], Sequence[Any], Any, Mapping[str, Any], Any], Any] | None = None,
        run_deadline_seconds: float | None = None,
        dispatch_guard: Callable[[], str] | None = None,
        dispatch_meter: Any = None,
        prepare_next_turn: Callable[[Any], Any] | None = None,
        tool_policy: Callable[[Mapping[str, Any]], Sequence[str] | None] | None = None,
    ) -> None:
        # 起跑之前先核对"现在 import 到的这个发行物"就是被验收过的那一个：装错版本时
        # 随机 `TypeError` 或静默改语义都不算明确状态。进程内只算一次（见模块文档）。
        verify_harness_runtime()
        self.registry = registry
        # core 只把 `config.model` 原样递给 StreamFn；窗口与输出上限这一格必须由宿主填，
        # 否则适配器算不出 `max_tokens`（见 `provider._max_tokens_for`）。
        self.model = model
        self.stream_fn = stream_fn
        self.instructions_for = instructions_for
        self.enabled_extensions = None if enabled_extensions is None else list(enabled_extensions)
        self.projector_factory = projector_factory
        self.max_turns = max_turns
        # Optional host policy; ordinary author tasks have no fixed write-count
        # cap. Request/token/deadline and progress guards remain independent.
        self.max_mutations = max_mutations
        self.routing_mode = routing_mode if routing_mode in {"off", "shadow", "routed"} else "off"
        self.routing_strategy = routing_strategy if routing_strategy in {"rules", "hybrid"} else "rules"
        self.semantic_router = semantic_router
        self.semantic_priority = semantic_priority if semantic_priority in {"off", "rules_only", "rules_first", "decision_first"} else "rules_first"
        self.on_tool_batch_complete = on_tool_batch_complete
        self.context_projector = context_projector
        #: **每次**模型派发前的宿主闸门：返回 `""` 放行，返回一条机器码则**不发请求**并以该码
        #: 结束这一跑。子任务的「逐次占用划拨」就装在这里（父任务不装）。
        self.dispatch_guard = dispatch_guard
        #: H50-08：一次真实模型派发一份 typed reservation（None = 未启用）。
        self.dispatch_meter = dispatch_meter
        #: 子任务（RB01/RB03）的宿主钩子：每一轮结算后、下一次请求**之前**调一次。
        #: 它只拿 `PrepareNextTurnContext`（当轮消息 + 已提交对话 + 新消息），返回 `None`
        #: 表示"这一轮不改任何东西"。用它做消息级归档；它不改变工具集 —— 工具收紧走
        #: `tool_policy`（那需要同步重算 manifest，见 `_narrow_exposure`）。
        self.prepare_next_turn = prepare_next_turn
        #: 服务端**逐请求**的工具集策略：入参是当下事实（声明的名字、已派发次数、上限），
        #: 返回允许的名字集合（必须是当前集合的子集）或 `None`（不改）。收紧时同步重建
        #: manifest 与声明指纹，于是"声明 / manifest / 网关 / wire 一致"是同一个动作的结果，
        #: 不是两处各写一遍的约定。
        self.tool_policy = tool_policy
        #: 一次运行的**墙钟期限**（秒）。None/<=0 = 不设期限（与本次改动之前一样）。
        #: PTR-R2 在包内管「恢复 + 剩馀调用 + 后续模型请求处于同一个期限/取消边界」；
        #: 宿主路径上对应的是这里：同一个绝对 `deadline_at` 管住派发前的闸门与在途工作
        #: （到点取消令牌），并且**跨进程沿用**（写进 checkpoint，见 `_initial_deadline`）。
        self.run_deadline_seconds = (
            float(run_deadline_seconds)
            if run_deadline_seconds is not None and float(run_deadline_seconds) > 0
            else None
        )
        self._deadline_at: float | None = None
        #: `prepare_context` 留下的投影事实（同一 invocation 内 prepare → dispatch 紧邻）。
        self._preparation_facts: dict[str, Any] = {}
        # A 的核心把「本次 invocation 新增的消息」（`new_messages`）作为第二个参数交给宿主投影器；
        # 0.2.0a1 取消了那个钩子（HA00 差异 D1），宿主在适配器里维护同一份事实。投影器只用其中的
        # user 消息（`AgentService._runtime_context_projector` 的 `active_pairs`：本回合必须逐字保留的
        # 作者输入与 steering/follow-up），所以这里只记 user 增量。
        self._active_user_messages: list[Any] = []

    # -- 新回合 -------------------------------------------------------------------

    async def run(
        self,
        *,
        prompt: str | None,
        context: AgentToolContext,
        on_event: EventSink,
        planning_prompt: str | None = None,
        message_history: Sequence[Any] | None = None,
        provider: str = "",
        model: str = "",
        reasoning_effort: str = "none",
        settings_snapshot: Mapping[str, Any] | None = None,
        cancellation_token: Any = None,
        deadline_at: float | None = None,
    ) -> CoreRunOutcome:
        invalid_budget = _max_turns_validation_failure(self.max_turns)
        if invalid_budget is not None:
            return invalid_budget
        context, plan, loop_guard, initial_mutations = await self._begin(
            context, prompt if planning_prompt is None else planning_prompt, on_event
        )
        # 投影器的时钟就是 `duration_ms` 的起点，位置必须与旧 harness 的 `started_at` 同一格：
        # 工具投影**之前**。晚一行就等于把每回合的工具构建耗时从 core 的「跑了多久」里抹掉，
        # 两个引擎的耗时报从此不可比（P01 的性能基线正是拿它做对照的）。
        projector = self.projector_factory()
        author_prompt = prompt or ""
        routing_prompt = _routing_prompt_for_confirmation(
            _routing_prompt_for_retry(author_prompt, message_history),
            message_history,
            author_prompt=author_prompt,
        )
        history_evidence = (
            ("current_author", "author_history_derived")
            if author_prompt and routing_prompt != author_prompt
            else ("current_author",) if author_prompt
            else ("author_history_derived",) if routing_prompt
            else ()
        )
        context, tools, exposure = await self._prepare_exposure(
            context,
            routing_prompt,
            cancellation_token=cancellation_token,
            history_evidence=history_evidence,
        )
        blocked_capabilities = [
            (capability_id, reason)
            for capability_id, available, reason in exposure.capability_availability
            if not available and reason in {"authorization_hidden", "not_visible"}
        ]
        if self.routing_mode == "routed" and (exposure.unavailable_capability_ids or blocked_capabilities):
            self._persist_exposure_manifest(context, exposure)
            unavailable = ", ".join(exposure.unavailable_capability_ids)
            hidden = ", ".join(
                f"{capability_id} ({reason})" for capability_id, reason in blocked_capabilities
            )
            code = (
                "task_capability_authorization_hidden"
                if blocked_capabilities and not exposure.unavailable_capability_ids
                else "task_capability_unavailable"
            )
            reasons = "; ".join(item for item in (unavailable, hidden) if item)
            return CoreRunOutcome(
                status="failed",
                detail={
                    "code": code,
                    "message": f"Required Agent tool capability cannot be exposed: {reasons}",
                },
                exposure_manifest=exposure.to_record(),
            )
        history = _as_core_messages(message_history or ())
        # Old sessions retain the former host instruction in their immutable
        # history. Supersede that count policy for a new turn without rewriting
        # the archive, replacing other instructions, or weakening resume hashes.
        policy_prefix = "Current host mutation policy (supersedes prior turn count limits): "
        for message in reversed(history):
            if not isinstance(message, SystemMessage):
                continue
            text = content_text(message.content)
            if text.startswith(policy_prefix):
                if text != policy_prefix + plan_mutation_guidance(plan):
                    history.append(SystemMessage(content=policy_prefix + plan_mutation_guidance(plan)))
                break
            if "mutating tool calls in this batch; continue in a smaller follow-up task after that budget is used." in text:
                history.append(SystemMessage(content=policy_prefix + plan_mutation_guidance(plan)))
                break
        face = _RunFace(
            projector=projector,
            # 续跑用的历史自带那条 system（envelope/checkpoint 的形状），再补一条就是把指令说两遍。
            leading=[] if any(isinstance(item, SystemMessage) for item in history)
            else self._leading(context, tools, plan),
            history=history,
            plan=plan,
            loop_guard=loop_guard,
            initial_mutations=initial_mutations,
        )
        state = AgentContext(messages=[*face.leading, *face.history], tools=tools)
        exposure_state: dict[str, Any] = {"manifest": exposure, "tool_context": context}
        self._active_user_messages = [UserMessage(content=prompt)] if prompt else []
        # 显式给定的绝对期限优先（恢复/resume 用它沿用原时刻）；否则按配置起算。
        self._deadline_at = deadline_at if deadline_at is not None else self._initial_deadline()
        # 派发闸门要在每个动作之前看取消：取消信号的生命周期与这一跑相同（`_deadline_at` 同一种做法）。
        self._active_cancellation_token = cancellation_token
        watchdog = self._arm_deadline(cancellation_token)
        try:
            loop_result = await run_agent_loop_result(
                [UserMessage(content=prompt)] if prompt else [],
                state,
                self._config(
                    tools, reasoning_effort, on_event=on_event,
                    exposure_context=context, exposure_state=exposure_state,
                    get_follow_ups=self._output_continuation_follow_ups(face),
                ),
                cancellation_token,
                self._emit(face, on_event),
            )
            if loop_result.status is RunStatus.SUSPENDED:
                # 与列表入口保持同一契约：暂停既不是失败也不是完成，交给上层按 durable
                # interaction 续跑。这里抛同一个异常，旧路径的行为一字不改。
                raise LoopSuspended(loop_result)
            outcome = await self._finish(face, loop_result.messages, on_event, loop_result=loop_result)
        finally:
            self._active_cancellation_token = None
            if watchdog is not None:
                watchdog.cancel()
        self._sync_exposure_runtime_state(exposure_state)
        final_exposure = exposure_state["manifest"]
        return replace(outcome, exposure_manifest=final_exposure.to_record() if final_exposure else None)

    # -- 续跑一个暂停的批次 ---------------------------------------------------------

    async def resume(
        self,
        *,
        context: AgentToolContext,
        on_event: EventSink,
        turn_id: str,
        planning_prompt: str | None = None,
        reasoning_effort: str = "none",
        cancellation_token: Any = None,
    ) -> CoreRunOutcome:
        """作者批准/回答之后继续这一回合：先把批次配平，再发第二次模型请求。"""
        invalid_budget = _max_turns_validation_failure(self.max_turns)
        if invalid_budget is not None:
            return invalid_budget
        journal = context.operation_journal
        if journal is None:
            raise AgentConflict("core 续跑需要 operation journal 与 checkpoint，没有账本就无从配平")
        checkpoint = load_checkpoint(journal, turn_id)
        if checkpoint is None:
            raise AgentConflict("这一回合没有 checkpoint，谈不上恢复")
        # Skill eligibility uses the host-visible deployment set. The executable
        # tool batch is restored separately from the checkpoint exposure below.
        candidate_tools = core_tools_for(self.registry, context, enabled=self.enabled_extensions)
        candidate_names = {tool.name for tool in candidate_tools}
        from ..agent_authorization import authorization_mode_guidance

        candidate_definitions = [
            definition
            for definition in self.registry.visible_definitions(context)
            if definition.name in candidate_names
        ]
        context = replace(
            context,
            deployable_tool_names=frozenset(candidate_names),
            context_snapshot={
                **context.context_snapshot,
                "_authorization_mode_guidance": authorization_mode_guidance(
                    candidate_definitions, context.authorization_mode
                ),
            },
        )
        exposure: ToolExposureManifest | None = None
        pruned_run_bash = False
        unexecuted_ids = set(checkpoint.unexecuted_tool_call_ids)
        pending_tool_names = {
            item.tool_name for item in checkpoint.pending_interactions
        } | {
            str(block.get("name") or "")
            for block in checkpoint.tool_calls
            if isinstance(block, Mapping) and str(block.get("id") or "") in unexecuted_ids
        }
        if "run_bash" in pending_tool_names and "run_bash" not in candidate_names:
            raise AgentConflict(
                "待审批的工具 run_bash 需要「完全访问」权限；请先拒绝该操作，或将授权模式切回「完全访问」后再继续。"
            )
        if checkpoint.exposure_manifest is not None:
            try:
                exposure = ToolExposureManifest.from_record(checkpoint.exposure_manifest)
            except (TypeError, ValueError) as exc:
                raise AgentConflict(f"checkpoint tool exposure manifest 无效：{exc}") from exc
            if (
                exposure.project_id != context.project_id
                or exposure.session_id != context.session_id
                or exposure.turn_id != context.turn_id
                or exposure.run_id != checkpoint.run_id
            ):
                raise AgentConflict("checkpoint tool exposure manifest identity mismatch")
            # The stored manifest is bound to the run that created this checkpoint.
            # Once validated, a resume is a new durable run, so carry the same
            # exposure forward under its run ID; otherwise a second pause would
            # pair the new checkpoint ID with this stale manifest ID.
            if not str(context.run_id or ""):
                raise AgentConflict("core 续跑缺少当前 run_id")
            exposure = replace(exposure, run_id=context.run_id)
            selected_names = set(exposure.selected_tool_names)
            missing_names = selected_names - candidate_names
            if missing_names == {"run_bash"}:
                # Switching full -> ask/auto drops run_bash from visible tools. When the
                # pending batch itself does not need run_bash, safely prune it from the
                # resumed exposure instead of crashing with AgentConflict.
                selected_names = selected_names - {"run_bash"}
                pruned_run_bash = True
                if not selected_names:
                    raise AgentConflict("checkpoint exposure contains tools that are no longer visible")
            elif not selected_names or missing_names:
                raise AgentConflict("checkpoint exposure contains tools that are no longer visible")
            context = replace(
                context,
                available_tool_names=frozenset(selected_names),
                context_snapshot={**dict(context.context_snapshot), "tool_exposure_manifest": exposure.to_record()},
            )
            tools = core_tools(self.registry, context, definitions=sorted(selected_names))
            definitions = [
                definition
                for definition in self.registry.visible_definitions(context)
                if definition.name in selected_names
            ]
            declarations_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
                definitions=definitions,
                tool_specs=tools,
                selected_tool_names=sorted(selected_names),
            )
            legacy_contract_unavailable = (
                exposure.schema_version == 1 and not exposure.execution_contract_fingerprint
            )
            if pruned_run_bash:
                exposure = replace(
                    exposure,
                    selected_tool_names=tuple(sorted(selected_names)),
                    declarations_fingerprint=declarations_fp,
                    execution_contract_fingerprint=contract_fp,
                    schema_bytes=schema_bytes,
                    schema_estimated_tokens=schema_tokens,
                )
                context = replace(
                    context,
                    context_snapshot={**dict(context.context_snapshot), "tool_exposure_manifest": exposure.to_record()},
                )
            elif (
                declarations_fp != exposure.declarations_fingerprint
                or (not legacy_contract_unavailable and contract_fp != exposure.execution_contract_fingerprint)
                or schema_bytes != exposure.schema_bytes
                or schema_tokens != exposure.schema_estimated_tokens
            ):
                raise AgentConflict("checkpoint tool exposure declaration or execution contract changed")
            fingerprint = (
                checkpoint.tools_fingerprint
                if pruned_run_bash and checkpoint.tools_fingerprint
                else tools_fingerprint(self.registry, context, tool_names=sorted(selected_names))
            )
        else:
            # Pre-routing checkpoint: validate and resume with the legacy full visible
            # tool set. Never run the router while restoring an old paused batch.
            fingerprint = tools_fingerprint(self.registry, context)
        if exposure is not None:
            runtime_state = {
                "discovery_calls": exposure.discovery_calls,
                "expansion_count": exposure.expansion_count,
                "pending_capability_requests": {},
            }
            # Rebuild routing metadata from the immutable saved exposure before
            # checking the instruction fingerprint; a resumed batch must hash
            # the same prompt catalog it was suspended with.
            context = self._attach_routing_metadata(
                context,
                exposure,
                candidate_names={tool.name for tool in candidate_tools},
                registry_definitions=self.registry.definitions(),
                runtime_state=runtime_state,
                declaration_budget=declaration_budget_tokens(
                    getattr(getattr(self, "model", None), "context_window", None)
                ),
                capacity_limited_groups={
                    item[0]
                    for item in exposure.capability_availability
                    if len(item) == 3 and item[2] == "capacity_limit"
                },
            )
        context, execution_plan, loop_guard, initial_mutations = await self._begin(
            context, planning_prompt, on_event
        )
        stable_snapshot = dict(context.context_snapshot)
        stable_snapshot.pop("resume_recovery_mode", None)
        stable_context = replace(context, context_snapshot=stable_snapshot)
        from ..agent_harness import canonical_instructions_for_fingerprint

        current_instructions_fingerprint = fingerprint_value(
            canonical_instructions_for_fingerprint(self._instructions(stable_context, execution_plan))
        )
        effective_checkpoint = checkpoint
        if (
            checkpoint.instructions_fingerprint
            and checkpoint.instructions_fingerprint != current_instructions_fingerprint
        ):
            saved_system = next(
                (
                    msg
                    for msg in checkpoint.messages
                    if isinstance(msg, Mapping) and str(msg.get("role") or "") == "system"
                ),
                None,
            )
            saved_raw_text = ""
            if isinstance(saved_system, Mapping):
                saved_parts = [content_text(saved_system.get("content"))]
                sections = saved_system.get("sections")
                if isinstance(sections, Mapping):
                    saved_parts.extend(
                        str(value)
                        for key, value in sections.items()
                        if value is not None and key != "_authorization_mode_guidance"
                    )
                saved_raw_text = "\n\n".join(part for part in saved_parts if part)
            # Pre-fix checkpoints hashed raw instructions including live authorization clauses.
            # Upgrade them in-memory only when the saved text hashes verbatim to the stored
            # fingerprint AND matches the current instructions after stripping only auth clauses.
            if (
                saved_raw_text
                and fingerprint_value(saved_raw_text) == checkpoint.instructions_fingerprint
                and fingerprint_value(canonical_instructions_for_fingerprint(saved_raw_text))
                == current_instructions_fingerprint
            ):
                effective_checkpoint = replace(
                    checkpoint,
                    instructions_fingerprint=current_instructions_fingerprint,
                )
        current_policy_fingerprint = policy_fingerprint(policy_for_context(stable_context))
        current_config_fingerprint = str(
            stable_snapshot.get("resume_config_fingerprint") or stable_snapshot.get("config_fingerprint") or ""
        )
        plan = plan_resume(
            journal,
            effective_checkpoint,
            turn_id=turn_id,
            tools_fingerprint=fingerprint,
            config_fingerprint=current_config_fingerprint,
            instructions_fingerprint=current_instructions_fingerprint,
            policy_fingerprint=current_policy_fingerprint,
        )
        if exposure is not None:
            unexposed_pending = sorted(
                {call.name for call in plan.unexecuted if call.name not in set(exposure.selected_tool_names)}
            )
            if unexposed_pending:
                raise AgentConflict(
                    "checkpoint pending batch contains tools outside its saved exposure: "
                    + ", ".join(unexposed_pending)
                )
        if exposure is not None:
            tools = core_tools(self.registry, context, definitions=sorted(exposure.selected_tool_names))
        # 与 `run` 同一个锚点：续跑的耗时也要从工具投影之前算起。
        projector = self.projector_factory()
        if exposure is None:
            tools = self._tools(context)
        context = replace(
            context,
            context_snapshot={**dict(context.context_snapshot), "resume_recovery_mode": "checkpoint_resume"},
        )
        face = _RunFace(
            projector=projector,
            leading=[],
            history=[],
            plan=execution_plan,
            loop_guard=loop_guard,
            initial_mutations=initial_mutations,
        )
        resumed = await resume_suspended_turn(
            journal=journal,
            registry=self.registry,
            context=context,
            turn_id=turn_id,
            expected_tools_fingerprint=fingerprint,
            expected_config_fingerprint=current_config_fingerprint,
            expected_instructions_fingerprint=checkpoint.instructions_fingerprint,
            expected_policy_fingerprint=current_policy_fingerprint,
        )
        executed_results = [
            ToolResultMessage(
                tool_call_id=call.id,
                tool_name=call.name,
                content=list(result.get("content") or []),
                details=result.get("details"),
                is_error=bool(result.get("is_error")),
                source_provenance=result.get("storyide_source_provenance"),
            )
            for call, result in zip(resumed.executed, resumed.results)
        ]
        emit = self._emit(face, on_event)
        for call, result in zip(resumed.executed, resumed.results):
            # 续跑里真正执行的那几笔也必须出现在时间线上：作者看不见「批准之后到底落没落」，
            # 就等于把审批的产品语义换掉了。走投影器而不是自己拼事件，词汇只有一份。
            await emit(
                ToolExecutionEnd(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    result=result,
                    is_error=bool(result.get("is_error")),
                )
            )
        for message in resumed.replayed:
            # These results are created from a newly recorded author decision
            # or a terminal journal failure. The original suspended event had
            # no terminal tool_finished event, so publish its final outcome now.
            # Ordinary read results and already-landed operations already have
            # their original event in the timeline and must not be duplicated.
            details = message.details if isinstance(message.details, Mapping) else {}
            if str(details.get("kind") or "") not in {
                "approval_denied",
                "approval_stale",
                "tool_execution_failed",
                "question_answer",
            }:
                continue
            text = "\n".join(
                str(getattr(block, "text", ""))
                for block in message.content
                if getattr(block, "text", None) is not None
            )
            await emit(
                ToolExecutionEnd(
                    tool_call_id=message.tool_call_id,
                    tool_name=message.tool_name,
                    result={"content": [{"type": "text", "text": text}], "details": dict(details)},
                    is_error=bool(message.is_error),
                )
            )
        deferred_by_call_id: dict[str, ToolResultMessage] = {}
        for call, result in resumed.deferred_results:
            deferred_by_call_id[call.id] = ToolResultMessage(
                tool_call_id=call.id,
                tool_name=call.name,
                content=list(result.get("content") or []),
                details=result.get("details"),
                is_error=bool(result.get("is_error")),
                source_provenance=result.get("storyide_source_provenance"),
            )
            await emit(
                ToolExecutionEnd(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    result=result,
                    is_error=bool(result.get("is_error")),
                )
            )
        result_by_call_id = {message.tool_call_id: message for message in resumed.replayed}
        result_by_call_id.update({message.tool_call_id: message for message in executed_results})
        result_by_call_id.update(deferred_by_call_id)
        if any(call.id not in result_by_call_id for call in plan.calls) and not resumed.complete:
            if resumed.deferred_results:
                raise AgentConflict("再次挂起的批次没有为每个工具调用保留恢复结果")
            raise AgentConflict(
                f"暂停的批次没配平（新执行 {len(resumed.executed)} 笔、重放 {len(resumed.replayed)} 笔）："
                + ("；".join(resumed.blocked_reasons) or "配平之前不发模型请求")
            )
        if resumed.deferred_results:
            # A gateway can require a fresh author decision after a resume (for
            # example when its approval preview became stale). Persist the new
            # suspension through the normal host path, with one result per call,
            # and do not dispatch another model request.
            face.history = list(plan.transcript)
            return await self._finish(
                face,
                [result_by_call_id[call.id] for call in plan.calls],
                on_event,
            )
        if not resumed.complete:
            raise AgentConflict(
                f"暂停的批次没配平（新执行 {len(resumed.executed)} 笔、重放 {len(resumed.replayed)} 笔）："
                + ("；".join(resumed.blocked_reasons) or "配平之前不发模型请求")
            )
        if any(call.id not in result_by_call_id for call in plan.calls):
            raise AgentConflict("恢复消息没有为暂停批次中的每个工具调用提供终结结果")
        face.history = [
            *plan.transcript,
            *(result_by_call_id[call.id] for call in plan.calls),
        ]
        if exposure is not None:
            groups = self._settled_discovery_groups(
                plan.transcript,
                (*resumed.replayed, *executed_results),
                exposure.pending_capability_requests,
            )
            if set(groups) != set(exposure.pending_capability_requests):
                raise AgentConflict("checkpoint discovery requests do not match a settled request_tool_capabilities call")
            settlement_rows = self._capability_status_rows(
                (*resumed.replayed, *executed_results), groups,
            )
            if groups:
                context, tools, exposure, added_names, outcomes = self._expand_exposure(context, exposure, groups)
                settlement_rows = self._settle_capability_rows(settlement_rows, outcomes, exposure)
                declaration = SystemMessage(
                    content="能力声明结算：正在核对下一批次的实际工具声明。",
                    tools_added=[
                        to_tool_declaration(tool) for tool in tools if tool.name in added_names
                    ] or None,
                )
                face.history.append(declaration)
                await emit(MessageStart(message=declaration))
                await emit(MessageEnd(message=declaration))
            else:
                declaration = None
        else:
            settlement_rows = []
            declaration = None
        state = AgentContext(messages=list(face.history), tools=tools)
        exposure_state: dict[str, Any] = {
            "manifest": exposure,
            "tool_context": context,
            "capability_status_rows": settlement_rows,
            "capability_status_message": declaration,
        }
        # 续跑不注入新的用户消息：暂停前的作者输入已经在 face.history 里，投影器会用
        # 「最后一条 user 消息」的兜底路径保留它。
        self._active_user_messages = []
        self._active_cancellation_token = cancellation_token
        try:
            new_messages = await run_agent_loop_continue(
                state,
                self._config(
                    tools, reasoning_effort, on_event=on_event,
                    exposure_context=context, exposure_state=exposure_state,
                ),
                cancellation_token,
                self._emit(face, on_event),
            )
        finally:
            self._active_cancellation_token = None
        outcome = await self._finish(face, new_messages, on_event)
        self._sync_exposure_runtime_state(exposure_state)
        final_exposure = exposure_state["manifest"]
        return replace(
            outcome,
            exposure_manifest=final_exposure.to_record() if final_exposure is not None else None,
        )

    # -- 两端共享 -------------------------------------------------------------------

    async def _begin(
        self,
        context: AgentToolContext,
        planning_text: str | None,
        on_event: EventSink,
    ) -> tuple[AgentToolContext, ExecutionPlan, ToolLoopGuard, int]:
        execution_plan = build_execution_plan(
            planning_text, context.context_snapshot, max_mutations=self.max_mutations,
        )
        loop_guard = context.loop_guard or ToolLoopGuard()
        initial_mutations = max(0, int(context.context_snapshot.get("completed_mutations") or 0))
        loop_guard.configure_plan(
            max_mutations=execution_plan.max_mutations,
            require_inspection=execution_plan.requires_inspection,
            initial_mutations=initial_mutations,
        )
        # 网关与处理器读的是 context 里这份快照，计划必须写回去而不是另传一份。
        prepared = replace(
            context,
            context_snapshot={
                **dict(context.context_snapshot),
                "execution_mode": execution_plan.mode,
                "mutation_budget": execution_plan.max_mutations,
                "completed_mutations": initial_mutations,
            },
            loop_guard=loop_guard,
            # core 没有框架的 deferred-tool 通道，「等作者」必须由网关说出口。
            defer_unapproved=True,
        )
        await on_event(
            HarnessEvent(
                "execution_plan",
                "planning" if execution_plan.mode == "plan_execute" else "direct",
                {
                    "mode": execution_plan.mode,
                    "steps": list(execution_plan.steps),
                    "reason": execution_plan.reason,
                    "mutation_budget": execution_plan.max_mutations,
                    "completed_mutations": initial_mutations,
                },
            )
        )
        return prepared, execution_plan, loop_guard, initial_mutations

    def _tools(self, context: AgentToolContext, *, prompt: str | None = None) -> list[Any]:
        return core_tools_for(self.registry, context, enabled=self.enabled_extensions)

    async def _prepare_exposure(
        self,
        context: AgentToolContext,
        prompt: str,
        *,
        cancellation_token: Any = None,
        history_evidence: Sequence[str] = ("current_author",),
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest]:
        candidates = core_tools_for(self.registry, context, enabled=self.enabled_extensions)
        candidate_names = {tool.name for tool in candidates}
        # Freeze the deployment-eligible set before the exposure narrows the
        # model's first request. Skill dependencies use this server fact.
        context = replace(context, deployable_tool_names=frozenset(candidate_names))
        candidate_definitions = [
            definition
            for definition in self.registry.visible_definitions(context)
            if definition.name in candidate_names
        ]
        # Tell the model what the current server policy actually does for this
        # deployment. This is explanatory text only; the gateway still decides
        # every call, and the current-batch manifest remains authoritative.
        from ..agent_authorization import authorization_mode_guidance

        context = replace(
            context,
            context_snapshot={
                **context.context_snapshot,
                "_authorization_mode_guidance": authorization_mode_guidance(
                    candidate_definitions, context.authorization_mode
                ),
            },
        )
        persisted = context.context_snapshot.get("_agent_tool_exposure_manifest")
        previous: ToolExposureManifest | None = None
        routing_trace: dict[str, Any] | None = None
        # A persisted batch keeps its own recorded gap; only a fresh first batch
        # can compute a new one.
        capacity_limited_groups: set[str] = set()
        semantic_cancelled = False
        semantic_dispatch_reason = "routing_off"
        if persisted is not None:
            if not isinstance(persisted, Mapping):
                raise AgentConflict("persisted tool exposure manifest has an invalid shape")
            try:
                previous = ToolExposureManifest.from_record(persisted)
            except (TypeError, ValueError) as exc:
                raise AgentConflict(f"persisted tool exposure manifest is invalid: {exc}") from exc
            if (
                previous.project_id != context.project_id
                or previous.session_id != context.session_id
                or previous.turn_id != context.turn_id
            ):
                raise AgentConflict("persisted tool exposure manifest identity mismatch")
            selected_names = set(previous.selected_tool_names)
            proposed_names = set(previous.proposed_tool_names)
            routing_mode = previous.routing_mode
            exposure_version = previous.exposure_version
            request_sequence = previous.request_sequence
        else:
            route_started = time.monotonic()
            semantic_outcome: Any = None
            semantic_called = False
            skill_archive_attachments = context.context_snapshot.get("skill_archive_attachments")
            rule_analysis = analyze_agent_tool_routing(
                prompt,
                skill_archive_attached=isinstance(skill_archive_attachments, (list, tuple))
                and bool(skill_archive_attachments),
            )
            if self.routing_mode != "off":
                semantic_dispatch_reason = "rules_strategy"
                if self.routing_strategy == "hybrid":
                    semantic_dispatch_reason = "router_unavailable"
            decision = route_agent_tools(
                prompt,
                candidate_definitions,
                authorization_mode=context.authorization_mode,
                mode="off" if self.routing_mode == "off" else "routed",
                rule_analysis=rule_analysis,
                registered_definitions=self.registry.definitions(),
                visible_tool_names=candidate_names,
            )
            if self.routing_mode != "off" and self.routing_strategy == "hybrid":
                semantic_status = "not_configured"
                semantic_profile_ids: Sequence[str] = ()
                semantic_revision = ""
                semantic_fallback = "semantic_backend_not_configured"
                if self.semantic_router is not None:
                    priority_aware = bool(getattr(self.semantic_router, "respects_semantic_priority", False))
                    explicit_rule_profiles = {
                        item.profile_id for item in decision.rule_match_evidence
                        if item.evidence_level == "explicit" and not item.rejected_reason
                    }
                    unresolved_rule_evidence = any(
                        item.evidence_level == "weak"
                        and not item.rejected_reason
                        and item.profile_id not in explicit_rule_profiles
                        for item in decision.rule_match_evidence
                    )
                    should_route = self.semantic_priority not in {"off", "rules_only"} and (
                        (
                            priority_aware
                            and self.semantic_priority == "decision_first"
                        )
                        or (
                            priority_aware
                            and self.semantic_priority == "rules_first"
                            and (
                                not decision.profile_ids
                                or unresolved_rule_evidence
                                or rule_analysis.has_uncovered_action
                            )
                        )
                        # TA03: a legacy adapter that does not declare semantic
                        # priority is dispatched under the same first-batch
                        # conditions, for every phase. The old read-phase gate
                        # re-evaluated "is this turn eligible for Jev" from the
                        # author phase; that was a second routing system.
                        or (
                            not priority_aware
                            and (
                                self.semantic_priority == "decision_first"
                                or unresolved_rule_evidence
                                or not decision.profile_ids
                                or rule_analysis.has_uncovered_action
                            )
                        )
                    )
                    if should_route:
                        if self.semantic_priority == "decision_first":
                            semantic_dispatch_reason = "decision_first"
                        elif not decision.profile_ids:
                            semantic_dispatch_reason = "no_rule_match"
                        elif unresolved_rule_evidence:
                            semantic_dispatch_reason = "weak_rule_match"
                        elif rule_analysis.has_uncovered_action:
                            semantic_dispatch_reason = "uncovered_action"
                        else:
                            semantic_dispatch_reason = "semantic_requested"
                        semantic_called = True
                        semantic_fallback = ""
                        try:
                            outcome = await self.semantic_router.route(
                                bound_author_intent_text(prompt),
                                author_phase=decision.phase,
                                cancellation_token=cancellation_token,
                            )
                            semantic_outcome = outcome
                            semantic_status = str(outcome.status or "failed")
                            semantic_profile_ids = tuple(outcome.profile_ids)
                            semantic_revision = str(outcome.backend_revision or "")
                            semantic_fallback = str(outcome.fallback_reason or "")
                        except asyncio.CancelledError:
                            semantic_status = "canceled"
                            semantic_fallback = "semantic_cancelled"
                            semantic_outcome = {
                                "trace": {
                                    "result_source": "canceled_unknown",
                                    "request_sent": False,
                                    "request_status": "unknown",
                                }
                            }
                            semantic_cancelled = True
                        except Exception:
                            semantic_status = "failed"
                            semantic_fallback = "semantic_backend_failed"
                    else:
                        semantic_status = "skipped"
                        if self.semantic_priority in {"off", "rules_only"}:
                            semantic_fallback = "semantic_rules_only"
                            semantic_dispatch_reason = "strategy_disabled"
                        else:
                            semantic_fallback = (
                                "semantic_rules_matched"
                                if self.semantic_priority == "rules_first" and decision.profile_ids
                                else "semantic_rules_first_covered"
                            )
                            semantic_dispatch_reason = "rules_covered"
                decision = route_agent_tools(
                    prompt,
                    candidate_definitions,
                    authorization_mode=context.authorization_mode,
                    mode="off" if self.routing_mode == "off" else "routed",
                    semantic_profile_ids=semantic_profile_ids,
                    semantic_priority=(
                        self.semantic_priority
                        if (
                            bool(getattr(self.semantic_router, "respects_semantic_priority", False))
                            and self.semantic_priority in {"rules_first", "decision_first"}
                        )
                        else "supplement"
                    ),
                    semantic_status=semantic_status,
                    semantic_backend_revision=semantic_revision,
                    semantic_fallback_reason=semantic_fallback,
                    rule_analysis=rule_analysis,
                    registered_definitions=self.registry.definitions(),
                    visible_tool_names=candidate_names,
                )
            if self.routing_mode == "off" or self.semantic_priority == "off":
                semantic_dispatch_reason = "routing_off" if self.routing_mode == "off" else "strategy_disabled"
                decision = replace(
                    decision,
                    semantic_status="routing_off",
                    semantic_fallback_reason="routing_off",
                )
            elif self.semantic_priority == "rules_only":
                semantic_dispatch_reason = "strategy_disabled"
                decision = replace(
                    decision,
                    semantic_status="rules_only",
                    semantic_fallback_reason="semantic_rules_only",
                )
            proposed_names = candidate_names & set(decision.tool_names)
            selected_names = proposed_names if self.routing_mode == "routed" else candidate_names
            preferred_read_capabilities = (
                self._required_read_capability_order(decision.profile_ids)
                if self.routing_mode == "routed" and decision.phase == "read"
                else ()
            )
            selected_names, capacity_limited_groups = self._fit_declarations_to_window(
                selected_names,
                candidate_definitions,
                preferred_capability_ids=preferred_read_capabilities,
            )
            routing_mode = self.routing_mode
            exposure_version = 0
            request_sequence = 0
            authorization_requirements = []
            definitions_by_name = {item.name: item for item in candidate_definitions}
            for name in decision.tool_names:
                definition = definitions_by_name.get(name)
                if definition is None:
                    continue
                authorization = decide_tool_authorization(definition, context.authorization_mode)
                confirmed_adoption = (
                    authorization.requires_user_approval
                    and definition.access == "author_action"
                    and _has_author_confirmation(context, definition.name)
                )
                if authorization.requires_user_approval:
                    requirement = "session_grant" if confirmed_adoption else "approval_required"
                    source = (
                        "author_confirmation" if confirmed_adoption
                        else "author_action" if definition.access == "author_action"
                        else "authorization_mode"
                    )
                elif definition.access == "read":
                    requirement = "read_only"
                    source = "read_only"
                else:
                    requirement = "session_grant"
                    source = "session_grant"
                authorization_requirements.append({
                    "tool_name": name,
                    "decision": requirement,
                    "source": source,
                })
            routing_trace = _routing_trace_record(
                context=context,
                decision=decision,
                semantic_outcome=semantic_outcome,
                semantic_called=semantic_called,
                router=self.semantic_router,
                routing_mode=routing_mode,
                routing_strategy=self.routing_strategy,
                semantic_strategy=self.semantic_priority,
                history_evidence=history_evidence,
                duration_ms=int((time.monotonic() - route_started) * 1000),
                catalog_version="capability-catalog-v2",
                rule_analysis=rule_analysis,
                semantic_dispatch_reason=semantic_dispatch_reason,
                authorization_requirements=authorization_requirements,
            )
        if not selected_names <= candidate_names or (candidate_names and not selected_names):
            raise AgentConflict("tool exposure contains tools that are no longer visible")
        exposed_context = replace(
            context,
            available_tool_names=frozenset(selected_names),
            context_snapshot={
                **dict(context.context_snapshot),
                "tool_routing_mode": routing_mode,
            },
        )
        tools = core_tools(self.registry, exposed_context, definitions=sorted(selected_names))
        selected_definitions = [
            definition
            for definition in self.registry.visible_definitions(exposed_context)
            if definition.name in selected_names
        ]
        if previous is not None:
            declaration_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
                definitions=selected_definitions,
                tool_specs=tools,
                selected_tool_names=sorted(selected_names),
            )
            legacy_contract_unavailable = (
                previous.schema_version == 1 and not previous.execution_contract_fingerprint
            )
            if (
                declaration_fp != previous.declarations_fingerprint
                or (not legacy_contract_unavailable and contract_fp != previous.execution_contract_fingerprint)
                or schema_bytes != previous.schema_bytes
                or schema_tokens != previous.schema_estimated_tokens
            ):
                raise AgentConflict("persisted tool exposure declaration or execution contract changed")
            manifest = replace(previous, run_id=context.run_id)
        else:
            manifest = build_tool_exposure_manifest(
                decision=decision,
                definitions=selected_definitions,
                tool_specs=tools,
                routing_mode=routing_mode,
                project_id=context.project_id,
                session_id=context.session_id,
                turn_id=context.turn_id,
                run_id=context.run_id,
                selected_tool_names=sorted(selected_names),
                proposed_tool_names=sorted(proposed_names),
                exposure_version=exposure_version,
                request_sequence=request_sequence,
                author_constraints=decision.author_constraints,
                routing_trace=routing_trace,
            )
            if capacity_limited_groups:
                # TA03/§5.3: a first batch reduced for the model window reports the
                # gap as capacity, never as an author refusal or a provider fault.
                manifest = replace(
                    manifest,
                    unavailable_capability_ids=tuple(
                        sorted(set(manifest.unavailable_capability_ids) | capacity_limited_groups)
                    ),
                    capability_availability=tuple(
                        sorted(
                            set(manifest.capability_availability)
                            | {(item, False, "capacity_limit") for item in capacity_limited_groups}
                        )
                    ),
                )
            self._persist_exposure_manifest(context, manifest)
            _record_author_adoption_confirmation(context, decision)
            if semantic_cancelled:
                raise asyncio.CancelledError
        if self.routing_mode == "routed":
            preference_prompt = (
                str(exposed_context.context_snapshot.get("agent_preference_memory_prompt") or "").strip()
                if "author_preference" in manifest.memory_subjects
                else ""
            )
            exposed_context = replace(
                exposed_context,
                context_snapshot={
                    **dict(exposed_context.context_snapshot),
                    "agent_memory_prompt": preference_prompt,
                },
            )
        runtime_state = {
            "discovery_calls": manifest.discovery_calls,
            "expansion_count": manifest.expansion_count,
            "pending_capability_requests": {},
        }
        exposed_context = self._attach_routing_metadata(
            exposed_context,
            manifest,
            candidate_names=candidate_names,
            registry_definitions=self.registry.definitions(),
            runtime_state=runtime_state,
            declaration_budget=declaration_budget_tokens(
                getattr(getattr(self, "model", None), "context_window", None)
            ),
            capacity_limited_groups=capacity_limited_groups,
        )
        # Tool handlers close over their execution context. Reproject after
        # attaching trusted routing state so the discovery handler can record
        # bounded requests against this run's server-owned policy snapshot.
        tools = core_tools(self.registry, exposed_context, definitions=sorted(selected_names))
        return exposed_context, tools, manifest

    @staticmethod
    def _attach_routing_metadata(
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        *,
        candidate_names: set[str],
        registry_definitions: Sequence[Any],
        runtime_state: dict[str, Any],
        declaration_budget: int,
        capacity_limited_groups: set[str],
    ) -> AgentToolContext:
        runtime_state["exposure_version"] = manifest.exposure_version
        definitions = {
            definition.name: definition
            for definition in registry_definitions
            if not definition.legacy
        }
        registered_names = set(definitions)
        capability_tools = {
            item.id: [
                name
                for name in item.tool_names
                if not (
                    item.id == "story.context"
                    and (
                        (manifest.context_reader_slot == "preview" and name == "get_current_context")
                    )
                    or (
                        item.id == "story.context.preview"
                        and manifest.context_reader_slot == "current"
                    )
                )
            ]
            for item in ROUTING_CAPABILITIES
        }
        capability_policy = {
            item.id: {
                "phases": list(item.phases),
                "effect_tags": list(item.effect_tags),
                "approval_modes": [
                    mode
                    for mode in ("ask", "auto", "full")
                    if any(
                        definition is not None
                        and decide_tool_authorization(definition, mode).requires_user_approval
                        for name in item.tool_names
                        if (definition := definitions.get(name)) is not None
                    )
                ],
            }
            for item in ROUTING_CAPABILITIES
        }
        available_groups = {
            item.id
            for item in ROUTING_CAPABILITIES
            if item.tool_names and set(item.tool_names) <= candidate_names
        }
        # TA02: the discoverable set is a deployment fact. It no longer reads
        # manifest.profile_ids or the intent phases.
        eligible_groups = set(
            discoverable_capability_ids(
                registered_names=registered_names,
                candidate_names=candidate_names,
                context_reader_slot=manifest.context_reader_slot,
            )
        ) & available_groups
        declaration_tokens = {
            item.id: sum(
                declaration_token_cost(definitions[name]) for name in item.tool_names if name in definitions
            )
            for item in ROUTING_CAPABILITIES
        }
        instruction_names = context.context_snapshot.get("_tool_routing_instruction_names")
        if not isinstance(instruction_names, (list, tuple, set, frozenset)):
            instruction_names = manifest.initial_tool_names or context.available_tool_names
        if not isinstance(instruction_names, (list, tuple, set, frozenset)):
            instruction_names = manifest.selected_tool_names
        return replace(
            context,
            context_snapshot={
                **dict(context.context_snapshot),
                # Instructions are fingerprinted at pause and must remain
                # stable when a later capability request adds declarations.
                # Keep this initial-batch view separately from the live tools.
                "_tool_routing_instruction_names": sorted(
                    str(name) for name in instruction_names if isinstance(name, str)
                ),
                "tool_exposure_manifest": manifest.to_record(),
                "_tool_routing_capability_tools": capability_tools,
                "_tool_routing_capability_policy": capability_policy,
                "_tool_routing_capacity": {
                    "schema_estimated_tokens": manifest.schema_estimated_tokens,
                    "max_schema_estimated_tokens": declaration_budget,
                },
                "_tool_routing_capacity_limited_groups": sorted(capacity_limited_groups),
                "_tool_routing_declaration_tokens": declaration_tokens,
                "_tool_routing_candidate_names": sorted(candidate_names),
                "_tool_routing_registered_names": sorted(registered_names),
                "_tool_routing_selected_names": list(manifest.selected_tool_names),
                "_tool_routing_eligible_groups": sorted(eligible_groups),
                "_tool_routing_runtime_state": runtime_state,
            },
        )

    def _prepare_next_routed_turn(
        self,
        completed: PrepareNextTurnContext,
        exposure_state: dict[str, Any],
    ) -> Mapping[str, Any] | None:
        manifest = exposure_state.get("manifest")
        context = exposure_state.get("tool_context")
        if not isinstance(manifest, ToolExposureManifest) or not isinstance(context, AgentToolContext):
            return None
        runtime_state = context.context_snapshot.get("_tool_routing_runtime_state")
        if not isinstance(runtime_state, dict):
            return None
        pending = runtime_state.get("pending_capability_requests")
        pending = pending if isinstance(pending, dict) else {}
        results = {
            result.tool_call_id: result
            for result in completed.tool_results
            if isinstance(result, ToolResultMessage)
        }
        groups: set[str] = set()
        statuses: dict[str, dict[str, Any]] = {}
        for call_id, requested in pending.items():
            result = results.get(str(call_id))
            if result is None or result.is_error or result.tool_name != "request_tool_capabilities":
                continue
            if isinstance(requested, (list, tuple)):
                returned = self._capability_status_rows((result,), set(str(group) for group in requested))
                for row in returned:
                    if row.get("declaration_state") == "queued":
                        group = str(row.get("capability") or "")
                        if group:
                            groups.add(group)
                            statuses[group] = row
        runtime_state["pending_capability_requests"] = {}
        if not groups:
            exposure_state["tool_context"] = context
            exposure_state["manifest"] = manifest
            return None
        next_context, next_tools, next_manifest, added_names, outcomes = self._expand_exposure(context, manifest, groups)
        rows = self._settle_capability_rows(list(statuses.values()), outcomes, next_manifest)
        exposure_state["tool_context"] = next_context
        exposure_state["manifest"] = next_manifest
        exposure_state["capability_status_rows"] = rows
        declaration = SystemMessage(
            content="能力声明结算：正在核对下一批次的实际工具声明。",
            tools_added=[to_tool_declaration(tool) for tool in next_tools if tool.name in added_names] or None,
        )
        exposure_state["capability_status_message"] = declaration
        return {
            "context": replace(completed.context, tools=next_tools),
            "messages": [declaration],
        }

    def _expand_exposure(
        self,
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        requested_groups: Sequence[str] | set[str],
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest, set[str], dict[str, bool]]:
        """Add authorized declaration groups after a settled batch; never changes tool authority."""
        snapshot = context.context_snapshot
        eligible = set(snapshot.get("_tool_routing_eligible_groups") or ())
        candidate_names = set(snapshot.get("_tool_routing_candidate_names") or ())
        capability_tools = snapshot.get("_tool_routing_capability_tools")
        capability_tools = capability_tools if isinstance(capability_tools, Mapping) else {}
        selected_names = set(manifest.selected_tool_names)
        capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
        expanded_capabilities: set[str] = set()
        outcomes: dict[str, bool] = {}

        def group_names_for(capability_id: str) -> set[str]:
            return {
                str(name) for name in capability_tools.get(capability_id, ())
                if isinstance(name, str) and name
            }

        def closure(capability_id: str, visiting: set[str] | None = None) -> set[str] | None:
            if capability_id in expanded_capabilities:
                return set()
            visiting = set() if visiting is None else visiting
            if capability_id in visiting:
                return None
            capability = capabilities.get(capability_id)
            if capability is None:
                return None
            names = group_names_for(capability_id)
            if not names or not names <= candidate_names:
                return None
            if not names <= selected_names and capability_id not in eligible:
                return None
            nested = set(visiting)
            nested.add(capability_id)
            closure_names: set[str] = set(names)
            closure_capabilities: set[str] = {capability_id}
            for dependency in capability.requires:
                dependency_names = group_names_for(dependency)
                if dependency_names and dependency_names <= selected_names:
                    continue
                dependency_closure = closure(dependency, nested)
                if dependency_closure is None:
                    return None
                closure_names.update(dependency_closure)
                closure_capabilities.add(dependency)
            # Record a dependency closure only after every edge has been checked.
            expanded_capabilities.update(closure_capabilities)
            return closure_names

        requested = sorted(set(str(item) for item in requested_groups))
        # `materials.read` was the public catch-all declaration before read
        # tools were split into narrower first-batch capabilities. Keep an
        # explicit request for that old group useful; new callers can request
        # the narrower groups directly, and ordinary routed turns stay narrow.
        compatibility_expansions = {
            "materials.read": (
                "materials.read.entities",
                "materials.read.relationships",
                "materials.read.timeline",
                "materials.read.plot",
            ),
        }
        accepted_names: set[str] = set()
        for group in requested:
            previous_expansions = set(expanded_capabilities)
            targets = (group, *compatibility_expansions.get(group, ()))
            candidate_closure: set[str] = set()
            for target in targets:
                target_closure = closure(target)
                if target_closure is None:
                    candidate_closure = set()
                    expanded_capabilities.difference_update(
                        expanded_capabilities - previous_expansions
                    )
                    break
                candidate_closure.update(target_closure)
            if not candidate_closure:
                outcomes[group] = False
                continue
            outcomes[group] = True
            accepted_names.update(candidate_closure)
        new_names = {
            name
            for capability_id in expanded_capabilities
            for name in capability_tools.get(capability_id, ())
            if isinstance(name, str)
        }
        added_names = (new_names | accepted_names) - selected_names
        runtime_state = snapshot.get("_tool_routing_runtime_state")
        runtime_state = runtime_state if isinstance(runtime_state, dict) else {}
        pending_groups = sorted(
            {
                str(group)
                for groups in (runtime_state.get("pending_capability_requests") or {}).values()
                if isinstance(groups, (list, tuple))
                for group in groups
                if isinstance(group, str)
            }
        )
        next_selected = selected_names | added_names
        next_context = replace(
            context,
            available_tool_names=frozenset(next_selected),
            context_snapshot={
                **dict(snapshot),
                "_tool_routing_runtime_state": runtime_state,
            },
        )
        # Project the declarations to size them; the closures are rebuilt after
        # the next manifest exists (a batch must never run against the previous
        # batch's manifest - the gateway checks the declared batch).
        provisional_tools = core_tools(self.registry, next_context, definitions=sorted(next_selected))
        definitions = [
            definition
            for definition in self.registry.visible_definitions(next_context)
            if definition.name in next_selected
        ]
        declaration_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
            definitions=definitions,
            tool_specs=provisional_tools,
            selected_tool_names=sorted(next_selected),
        )
        expansion_count = manifest.expansion_count + (1 if added_names else 0)
        next_manifest = replace(
            manifest,
            exposure_version=manifest.exposure_version + (1 if added_names else 0),
            selected_tool_names=tuple(sorted(next_selected)),
            capability_ids=tuple(sorted(set(manifest.capability_ids) | expanded_capabilities)),
            declarations_fingerprint=declaration_fp,
            execution_contract_fingerprint=contract_fp,
            schema_bytes=schema_bytes,
            schema_estimated_tokens=schema_tokens,
            pending_capability_requests=tuple(pending_groups),
            discovery_calls=max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0)),
            expansion_count=max(manifest.expansion_count, expansion_count),
        )
        runtime_state["expansion_count"] = next_manifest.expansion_count
        runtime_state["discovery_calls"] = next_manifest.discovery_calls
        runtime_state["exposure_version"] = next_manifest.exposure_version
        next_context = replace(
            next_context,
            context_snapshot={
                **dict(next_context.context_snapshot),
                "tool_exposure_manifest": next_manifest.to_record(),
            },
        )
        # Rebuild the tool closures against the new manifest so this batch's
        # calls carry the batch they were declared in.
        next_tools = core_tools(self.registry, next_context, definitions=sorted(next_selected))
        return next_context, next_tools, next_manifest, added_names, outcomes

    @staticmethod
    def _capability_status_rows(results: Sequence[Any], requested: set[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for result in results:
            if not isinstance(result, ToolResultMessage) or result.tool_name != "request_tool_capabilities":
                continue
            details = result.details if isinstance(result.details, Mapping) else {}
            groups = details.get("capability_statuses", details.get("groups"))
            if not isinstance(groups, (list, tuple)):
                continue
            for value in groups:
                if not isinstance(value, Mapping):
                    continue
                capability = str(value.get("capability") or "")
                request_id = str(value.get("request_id") or "")
                if (
                    capability not in requested
                    or value.get("status_schema_version") != 1
                    or value.get("declaration_state") != "queued"
                    or not request_id
                    or request_id in seen
                ):
                    continue
                row = dict(value)
                row.setdefault("source_tool_call_id", result.tool_call_id)
                rows.append(row)
                seen.add(request_id)
        return rows

    @staticmethod
    def _settle_capability_rows(
        rows: Sequence[Mapping[str, Any]], outcomes: Mapping[str, bool], manifest: ToolExposureManifest,
    ) -> list[dict[str, Any]]:
        settled: list[dict[str, Any]] = []
        for source in rows:
            row = dict(source)
            capability = str(row.get("capability") or "")
            activated = outcomes.get(capability, False)
            row.update(
                declaration_state="active" if activated else "blocked",
                reason_code="declarations_activated" if activated else "dependency_unavailable",
                next_action="continue" if activated else "stop",
                exposure_version=manifest.exposure_version,
            )
            settled.append(row)
        return settled

    @staticmethod
    def _capability_settlement_summary(rows: Sequence[Mapping[str, Any]]) -> str:
        if not rows:
            return ""
        lines = ["能力声明结算："]
        for row in rows:
            capability = str(row.get("capability") or "能力")
            if row.get("declaration_state") == "active":
                lines.append(f"- {capability}：已开放；实际工具仍受当前授权网关约束。")
            else:
                lines.append(f"- {capability}：未开放（依赖工具不可用）；请停止重试并按现有能力继续。")
        return "\n".join(lines)

    @staticmethod
    def _settled_discovery_groups(
        transcript: Sequence[Any],
        settled_results: Sequence[Any],
        pending_groups: Sequence[str],
    ) -> set[str]:
        requested = set(pending_groups)
        if not requested:
            return set()
        calls = {
            call.id: call
            for message in transcript
            if isinstance(message, AssistantMessage)
            for call in message.content or ()
            if isinstance(call, ToolCall) and call.name == "request_tool_capabilities"
        }
        settled = {
            result.tool_call_id
            for result in settled_results
            if isinstance(result, ToolResultMessage)
            and result.tool_name == "request_tool_capabilities"
            and not result.is_error
        }
        # The checkpoint transcript is the durable result for this
        # declaration-only tool. It intentionally has no operation-journal
        # row, so replay_suspended_turn cannot synthesize it from a mutation
        # record the way it can for writes.
        settled.update(
            result.tool_call_id
            for result in transcript
            if isinstance(result, ToolResultMessage)
            and result.tool_name == "request_tool_capabilities"
            and not result.is_error
        )
        groups: set[str] = set()
        for call_id in calls.keys() & settled:
            raw_groups = calls[call_id].arguments.get("groups")
            if isinstance(raw_groups, (list, tuple)):
                groups.update(str(group) for group in raw_groups if str(group) in requested)
        return groups

    def _sync_exposure_runtime_state(self, exposure_state: dict[str, Any]) -> None:
        manifest = exposure_state.get("manifest")
        context = exposure_state.get("tool_context")
        if not isinstance(manifest, ToolExposureManifest) or not isinstance(context, AgentToolContext):
            return
        runtime_state = context.context_snapshot.get("_tool_routing_runtime_state")
        if not isinstance(runtime_state, dict):
            return
        pending = runtime_state.get("pending_capability_requests")
        groups = sorted(
            {
                str(group)
                for values in (pending or {}).values()
                if isinstance(values, (list, tuple))
                for group in values
                if isinstance(group, str)
            }
        ) if isinstance(pending, dict) else []
        routing_trace = manifest.routing_trace
        if isinstance(routing_trace, Mapping) and routing_trace.get("trace_version") == 2:
            routing_trace = {
                **dict(routing_trace),
                "discovery": {
                    "calls": max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0)),
                    "expansions": max(manifest.expansion_count, int(runtime_state.get("expansion_count") or 0)),
                    "pending_capability_requests": groups[:128],
                },
            }
        updated = replace(
            manifest,
            discovery_calls=max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0)),
            expansion_count=max(manifest.expansion_count, int(runtime_state.get("expansion_count") or 0)),
            pending_capability_requests=tuple(groups),
            routing_trace=routing_trace,
        )
        if updated != manifest:
            exposure_state["manifest"] = updated
            self._persist_exposure_manifest(context, updated)
    # -- 运行期限（墙钟） ---------------------------------------------------------

    @property
    def deadline_at(self) -> float | None:
        """这次运行放弃新派发的绝对时刻（epoch 秒）；None = 没有期限。"""

        return self._deadline_at

    def _initial_deadline(self) -> float | None:
        return None if self.run_deadline_seconds is None else time.time() + self.run_deadline_seconds

    def _deadline_expired(self) -> bool:
        return self._deadline_at is not None and time.time() >= self._deadline_at

    def _arm_deadline(self, cancellation_token: Any) -> asyncio.Task[Any] | None:
        """到点取消令牌：**在途**的模型请求与工具等待都停，而不是只在派发口拦一道。"""

        if self._deadline_at is None or cancellation_token is None or not hasattr(cancellation_token, "cancel"):
            return None
        deadline = self._deadline_at

        async def watch() -> None:
            while time.time() < deadline:
                await asyncio.sleep(min(0.5, max(0.01, deadline - time.time())))
            cancellation_token.cancel("max_runtime_exceeded")

        return asyncio.create_task(watch())

    def _config(
        self,
        tools: list[Any],
        reasoning_effort: str,
        *,
        on_event: EventSink,
        exposure_context: AgentToolContext | None = None,
        exposure_state: dict[str, Any] | None = None,
        get_follow_ups: Callable[[], Any] | None = None,
    ) -> AgentLoopConfig:
        budgeted_stream_fn = self._budgeted_stream_fn(on_event)
        stream_fn = budgeted_stream_fn
        if exposure_context is not None and exposure_state is not None:
            async def guarded_stream(model: Any, transcript: Any, options: Any = None) -> Any:
                manifest = exposure_state.get("manifest")
                active_context = exposure_state.get("tool_context") or exposure_context
                if manifest is not None:
                    declared = get_current_tools(getattr(transcript, "messages", ()))
                    declared_names = {tool.name for tool in declared}
                    if declared_names != set(manifest.selected_tool_names):
                        raise RuntimeError("tool_exposure_conflict: transcript declarations do not match manifest")
                    definitions = [
                        definition
                        for definition in self.registry.visible_definitions(active_context)
                        if definition.name in declared_names
                    ]
                    declaration_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
                        definitions=definitions,
                        tool_specs=declared,
                        selected_tool_names=sorted(declared_names),
                    )
                    legacy_contract_unavailable = (
                        manifest.schema_version == 1 and not manifest.execution_contract_fingerprint
                    )
                    if (
                        declaration_fp != manifest.declarations_fingerprint
                        or (not legacy_contract_unavailable and contract_fp != manifest.execution_contract_fingerprint)
                        or schema_bytes != manifest.schema_bytes
                        or schema_tokens != manifest.schema_estimated_tokens
                    ):
                        raise RuntimeError("tool_exposure_conflict: declared tool schema or contract changed")
                    next_manifest = replace(manifest, request_sequence=manifest.request_sequence + 1)
                    pending_rows = exposure_state.get("capability_status_rows")
                    pending_rows = pending_rows if isinstance(pending_rows, list) else []
                    settlement_rows: list[dict[str, Any]] = []
                    capability_tools = active_context.context_snapshot.get("_tool_routing_capability_tools")
                    capability_tools = capability_tools if isinstance(capability_tools, Mapping) else {}
                    for source in pending_rows:
                        if not isinstance(source, Mapping):
                            continue
                        row = dict(source)
                        capability = str(row.get("capability") or "")
                        required_names = {
                            str(name) for name in capability_tools.get(capability, ())
                            if isinstance(name, str) and name
                        }
                        if row.get("declaration_state") == "active" and required_names and required_names <= declared_names:
                            row.update(
                                declaration_state="active",
                                reason_code="declarations_activated",
                                next_action="continue",
                                exposure_version=next_manifest.exposure_version,
                            )
                        elif row.get("declaration_state") == "active":
                            row.update(
                                declaration_state="unknown",
                                reason_code="activation_unconfirmed",
                                next_action="inspect_status",
                                exposure_version=next_manifest.exposure_version,
                            )
                        settlement_rows.append(row)
                    settlement_message = exposure_state.get("capability_status_message")
                    if isinstance(settlement_message, SystemMessage):
                        summary = self._capability_settlement_summary(settlement_rows)
                        # The loop may snapshot/clone the pending system message before
                        # calling the provider. Update the request transcript itself so
                        # the model receives the verified settlement, not the placeholder.
                        for message in getattr(transcript, "messages", ()):
                            if isinstance(message, SystemMessage) and str(message.content).startswith("能力声明结算："):
                                message.content = summary
                        settlement_message.content = summary
                    if settlement_rows:
                        # The service commits capability facts, their durable event, and
                        # the manifest under the current lease in one store transaction.
                        # A failed receipt aborts this stream before a provider request.
                        await on_event(
                            HarnessEvent(
                                "capability_status_settlement",
                                "settled",
                                {
                                    "statuses": settlement_rows,
                                    "manifest": next_manifest.to_record(),
                                },
                            )
                        )
                    else:
                        self._persist_exposure_manifest(active_context, next_manifest)
                    exposure_state["manifest"] = next_manifest
                    exposure_state["capability_status_rows"] = []
                return await budgeted_stream_fn(model, transcript, options)

            stream_fn = guarded_stream
        config = AgentLoopConfig(
            stream_fn=stream_fn,
            tools=tools,
            argument_validator=argument_validator_for(self.registry),
            should_stop_after_turn=stop_for_suspension,
            max_turns=self.max_turns,
            model=self.model,
            reasoning=None if reasoning_effort in ("", "none") else str(reasoning_effort),
            on_tool_batch_complete=self.on_tool_batch_complete,
            get_follow_ups=get_follow_ups,
            # C3：投影走包的 `prepare_context`（dispatcher 不再投影）。
            prepare_context=self._prepare_context(on_event, reasoning_effort),
        )
        if exposure_context is not None and exposure_state is not None:
            config.prepare_next_turn = lambda completed: self._prepare_next_turn(completed, exposure_state)
        return config

    def _prepare_next_turn(
        self,
        completed: PrepareNextTurnContext,
        exposure_state: dict[str, Any],
    ) -> Mapping[str, Any] | None:
        """下一轮开始前的宿主动作（RB01/RB03）：能力拓展 → 工具收紧 → 宿主钩子。

    顺序是有意的：能力拓展先（它只增不减，且已有自己的 manifest 重建），然后才是**收尾**
    的收紧（只在最后一请求发生），最后叫宿主自己的钩子（归档）。收尾收紧与能力拓展在同一轮
    里冲突时以收紧为准 —— 最后一请求必须不能再开新读取。
        """

        routed = self._prepare_next_routed_turn(completed, exposure_state)
        if routed is not None:
            return routed
        snapshot: dict[str, Any] | None = None
        if self.tool_policy is not None:
            manifest = exposure_state.get("manifest")
            context = exposure_state.get("tool_context")
            if isinstance(manifest, ToolExposureManifest) and isinstance(context, AgentToolContext):
                try:
                    allowed = self.tool_policy(
                        {
                            "declared_tool_names": tuple(manifest.selected_tool_names),
                            "tools": tuple(core_tools(
                                self.registry,
                                replace(context, available_tool_names=frozenset(manifest.selected_tool_names)),
                                definitions=sorted(manifest.selected_tool_names),
                            )),
                            "completed": completed,
                            "max_turns": self.max_turns,
                        }
                    )
                except Exception:  # noqa: BLE001 - 策略自己炸了不许默默放行探索
                    allowed = ()
                if allowed is not None and set(allowed) != set(manifest.selected_tool_names):
                    narrowed_context, narrowed_tools, narrowed_manifest = self._narrow_exposure(
                        context, manifest, allowed
                    )
                    exposure_state["tool_context"] = narrowed_context
                    exposure_state["manifest"] = narrowed_manifest
                    exposure_state["capability_status_rows"] = []
                    snapshot = {"context": replace(completed.context, tools=narrowed_tools)}
        if self.prepare_next_turn is not None:
            host = self.prepare_next_turn(completed)
            if host:
                snapshot = {**(snapshot or {}), **dict(host)}
        return snapshot

    def _narrow_exposure(
        self,
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        allowed_names: Sequence[str],
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest]:
        """把这一次请求的声明/可执行工具收窄到一个**子集**，并同步重算 manifest 指纹。

    为什么必须重算：驱动器每一轮都会拿"transcript 里的声明"与 manifest 对比
    （`tool_exposure_conflict`），只改音不重算就是自己把自己拒掉。收紧只允许沿现有集合向下
    （不是新授权），所以这里不重新路由、不碰能力可用性，只重算 `selected_tool_names` 与三个指纹。
        """

        selected = set(str(name) for name in allowed_names)
        if not selected <= set(manifest.selected_tool_names):
            raise RuntimeError("tool_policy may only narrow the declared tool set")
        picked = replace(context, available_tool_names=frozenset(selected))
        tools = core_tools(self.registry, picked, definitions=sorted(selected))
        definitions = [
            definition
            for definition in self.registry.visible_definitions(picked)
            if definition.name in selected
        ]
        declaration_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
            definitions=definitions,
            tool_specs=tools,
            selected_tool_names=sorted(selected),
        )
        narrowed = replace(
            manifest,
            selected_tool_names=tuple(sorted(selected)),
            declarations_fingerprint=declaration_fp,
            execution_contract_fingerprint=contract_fp,
            schema_bytes=schema_bytes,
            schema_estimated_tokens=schema_tokens,
            exposure_version=manifest.exposure_version + 1,
            request_sequence=0,
        )
        return picked, tools, narrowed

    def _output_continuation_follow_ups(self, face: _RunFace) -> Callable[[], Any]:
        """Boundedly continue plain-text responses that ended at the provider output limit."""

        def get_follow_ups() -> list[UserMessage] | None:
            segment = face.pending_output_segment
            if segment is None or not segment.strip() or not face.continuation_chain_safe:
                return None
            if face.output_continuations >= MAX_AUTOMATIC_OUTPUT_CONTINUATIONS:
                return None
            if self.max_turns is not None and face.assistant_turns >= self.max_turns:
                return None
            face.output_segments.append(segment)
            face.pending_output_segment = None
            face.output_continuations += 1
            face.continuation_response_pending = True
            follow_up = UserMessage(content=_INTERNAL_OUTPUT_CONTINUATION_PROMPT)
            # 下一条请求的投影器要把它当成「本回合新增的 user 消息」看待（同 A 的 new_messages）。
            self._active_user_messages.append(follow_up)
            return [follow_up]

        return get_follow_ups

    @staticmethod
    def _required_read_capability_order(profile_ids: Sequence[str]) -> tuple[str, ...]:
        """Order the current read request's required capabilities before optional groups."""

        profiles = {item.id: item for item in ROUTING_PROFILES}
        capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
        ordered: list[str] = []
        seen: set[str] = set()

        def include(capability_id: str) -> None:
            if capability_id in seen:
                return
            capability = capabilities.get(capability_id)
            if capability is None:
                return
            for dependency in capability.requires:
                include(dependency)
            seen.add(capability_id)
            ordered.append(capability_id)

        for profile in sorted(
            (profiles[item] for item in profile_ids if item in profiles and profiles[item].phase == "read"),
            key=lambda item: (item.context_priority, item.id),
        ):
            for capability_id in profile.required_capabilities:
                include(capability_id)
        return tuple(ordered)

    def _fit_declarations_to_window(
        self,
        selected_names: set[str],
        candidate_definitions: Sequence[Any],
        *,
        preferred_capability_ids: Sequence[str] = (),
    ) -> tuple[set[str], set[str]]:
        """Keep the first batch inside the model window, and report what was dropped.

        TA03/§5.3: declarations share the request budget with the transcript. On a
        small-window model the full deployment face can fill the window on its own,
        which used to kill the whole turn at the pre-dispatch budget gate. Instead
        the batch is reduced - always-on tools first, then deployable groups in
        catalog priority order - and every dropped group is reported as
        ``capacity_limit`` so the model knows the gap and can ask for it later.
        Nothing is approved or hidden by this: the group stays discoverable, and
        the same capacity check answers a later request.
        """

        definition_by_name = {item.name: item for item in candidate_definitions if not item.legacy}
        window = getattr(getattr(self, "model", None), "context_window", None)
        budget = declaration_budget_tokens(window if isinstance(window, int) else None)
        cost = {name: declaration_token_cost(definition) for name, definition in definition_by_name.items()}
        if sum(cost.get(name, 0) for name in selected_names) <= budget:
            return selected_names, set()

        capability_by_id = {item.id: item for item in ROUTING_CAPABILITIES}
        preferred = [
            capability_by_id[item]
            for item in dict.fromkeys(preferred_capability_ids)
            if item in capability_by_id
        ]
        preferred_ids = {item.id for item in preferred}
        capability_order = [
            *preferred,
            *sorted(
                (item for item in ROUTING_CAPABILITIES if item.id not in preferred_ids),
                key=lambda item: (item.context_priority, item.id),
            ),
        ]
        keep: set[str] = {name for name in ALWAYS_ON_TOOL_NAMES if name in selected_names}
        used = sum(cost.get(name, 0) for name in keep)
        dropped: set[str] = set()
        for capability in capability_order:
            names = {name for name in capability.tool_names if name in selected_names}
            if not names:
                continue
            if not names <= keep and not names <= set(definition_by_name):
                continue
            group_cost = sum(cost.get(name, 0) for name in names)
            if names <= keep:
                continue
            if used + group_cost > budget:
                dropped.add(capability.id)
                continue
            keep.update(names)
            used += group_cost
        # Anything the route wanted but no capability covers is kept when it fits,
        # so an unregistered-in-catalog tool is never dropped silently.
        for name in sorted(selected_names - keep):
            if cost.get(name, 0) + used <= budget:
                keep.add(name)
                used += cost.get(name, 0)
        return keep, dropped

    @staticmethod
    def _persist_exposure_manifest(context: AgentToolContext, manifest: ToolExposureManifest) -> None:
        journal = context.operation_journal
        if journal is None:
            return
        if not context.worker_id and not context.lease_token:
            # Direct core harness callers have no service lease/persistence boundary.
            return
        if not context.worker_id or not context.lease_token:
            raise RuntimeError("tool_exposure_persist_failed: incomplete attempt lease")
        turn = journal.get_turn(context.turn_id)
        if turn is None:
            raise RuntimeError("tool_exposure_persist_failed: turn disappeared before dispatch")
        durable_context = dict(turn.get("context") or {})
        durable_context["_agent_tool_exposure_manifest"] = manifest.to_record()
        try:
            journal.update_turn(
                context.turn_id,
                attempt_id=context.attempt_id,
                worker_id=context.worker_id,
                lease_token=context.lease_token,
                context=durable_context,
            )
        except Exception as exc:
            raise RuntimeError("tool_exposure_persist_failed: manifest could not be saved") from exc

    def _inspect_payload(self, model: Any, messages: Sequence[Any], options: Mapping[str, Any]) -> dict[str, Any]:
        """宿主自己的预算尺子：按**将要发出的 wire payload** 估输入、预留与安全余量。"""

        payload_builder = getattr(self.stream_fn, "build_payload", None)
        try:
            # **两件事都在 try 里**：`build_wire_payload` 自己也会在超限时抛
            # `RequestBudgetExceeded`（那是它的最终闸门），只包住 `inspect_request_budget`
            # 会让异常穿过预算门（上一版就是这样把一次该被投影的请求直接炸成失败的）。
            payload = (
                payload_builder(model, list(messages), dict(options))
                if callable(payload_builder)
                else build_wire_payload(model, list(messages), dict(options))
            )
            return inspect_request_budget(payload, context_window=getattr(model, "context_window", None))
        except RequestBudgetExceeded as exc:
            return dict(exc.report)

    def _preparation_dto(self, facts: Mapping[str, Any], model: Any) -> dict[str, Any]:
        """投影事实的 DTO（与 `request_budget` 事件同形，不含每次派发才有的 id）。"""

        dto: dict[str, Any] = {
            "projection_attempted": bool(facts.get("projection_attempted")),
            "projection_applied": bool(facts.get("projection_applied")),
            "provider": str(getattr(model, "provider", "") or ""),
            "model": str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
        }
        original = facts.get("pre_projection_input_tokens")
        if facts.get("projection_attempted") and isinstance(original, int):
            dto["pre_projection_input_tokens"] = original
        checkpoint_version = facts.get("checkpoint_version")
        if isinstance(checkpoint_version, int):
            dto["checkpoint_version"] = checkpoint_version
        if facts.get("projection_error"):
            dto["projection_error"] = str(facts["projection_error"])
        return dto

    def _prepare_context(
        self, on_event: EventSink, reasoning_effort: str
    ) -> Callable[[Any], Any]:
        """`prepare_context` 的宿主实现（HA03 C3）：投影搬到「发请求之前」。

        包的 `Runner` 会先 `PrepareRequest` → 调它 → `RequestPrepared(view=…)` → 再由驱动发出，
        所以投影结果**经过 reducer** 才生效。宿主这一侧只保留自己的预算尺子；**`dispatch` 不再投影**
        （否则同一请求会被裁两次）。

        拒绝仍然留在 `dispatch`：那里今天产生 `request_budget_exceeded` 的失败终态，改在 prepare 里
        拒绝会把现有终态语义（failed vs usage_limited）一起改掉 —— 那不是这次切换要做的事。
        """

        async def prepare(preparation: Any) -> Any:
            messages = list(getattr(preparation, "messages", ()) or ())
            model = getattr(preparation, "model", None) or self.model
            options = {"reasoning": None if reasoning_effort in ("", "none") else str(reasoning_effort)}
            report = self._inspect_payload(model, messages, options)
            attempted = False
            applied = False
            original_input_tokens = report.get("estimated_input_tokens")
            projection_error = ""
            if report.get("fit") is False and callable(self.context_projector):
                attempted = True
                try:
                    projected = await self.context_projector(
                        list(messages),
                        list(self._active_user_messages),
                        model,
                        report,
                        getattr(preparation, "signal", None),
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - 投影失败要显式记录，不能静默放过
                    projected = None
                    projection_error = f"{type(exc).__name__}: {exc}"
                applied = projected is not None
                if applied:
                    messages = list(projected)
                    report = self._inspect_payload(model, messages, options)

            checkpoint_version = getattr(self.context_projector, "checkpoint_version", None)
            self._preparation_facts = {
                "projection_attempted": attempted,
                "projection_applied": applied,
                "pre_projection_input_tokens": original_input_tokens,
                "checkpoint_version": (
                    checkpoint_version
                    if isinstance(checkpoint_version, int)
                    and not isinstance(checkpoint_version, bool)
                    and checkpoint_version >= 0
                    else None
                ),
                "projection_error": projection_error,
                "report": dict(report),
            }
            context_state = self._preparation_dto(self._preparation_facts, model)
            # 包的 `Runner` 读的是**映射**（`prepared.get("view")` / `preparation.get("context_state")`），
            # 不是 `PreparationOutcome` 那个 dataclass（那是 `ContextController` 的返回形状）。
            return {
                "view": tuple(messages) if applied else (),
                "context_state": context_state,
            }

        return prepare

    def _budgeted_stream_fn(self, on_event: EventSink) -> Callable[..., Any]:
        """Gate every core dispatch, including injected deterministic streams."""

        async def dispatch(model: Any, context: Any, options: Any = None) -> Any:
            cancellation = _cancellation_requested(self._active_cancellation_token)
            if cancellation is not None:
                # 取消（跨进程的账本取消也算）在**请求发出之前**生效：不派发，回取消终态。
                await on_event(
                    HarnessEvent(
                        "request_budget",
                        "canceled_before_dispatch",
                        {
                            "dispatch_attempted": False,
                            "reason": cancellation,
                            "deadline_at": self._deadline_at,
                        },
                    )
                )
                return _CancelledBeforeDispatchStream(model, cancellation)
            refusal = ""
            if self.dispatch_guard is not None:
                try:
                    refusal = str(self.dispatch_guard() or "")
                except Exception as exc:  # noqa: BLE001 - 闸门自己炸了也不许把请求发出去
                    refusal = f"dispatch_guard_failed: {type(exc).__name__}"
            if refusal:
                code, _, detail = refusal.partition(":")
                await on_event(
                    HarnessEvent(
                        "request_budget",
                        "dispatch_refused",
                        {
                            "dispatch_attempted": False,
                            "code": code.strip(),
                            "detail": detail.strip(),
                            "deadline_at": self._deadline_at,
                        },
                    )
                )
                return _DispatchRefusedStream(model, refusal)
            if self._deadline_expired():
                # 期限到点：**不发**请求。超限的跑不许以「完成」收尾（PTR-R2 的宿主面）。
                await on_event(
                    HarnessEvent(
                        "request_budget",
                        "max_runtime_exceeded",
                        {
                            "deadline_at": self._deadline_at,
                            "run_deadline_seconds": self.run_deadline_seconds,
                            "dispatch_attempted": False,
                        },
                    )
                )
                return _RunDeadlineStream(model, self._deadline_at)
            resolved_options = dict(options or {})
            # 投影已经由 `prepare_context` 做完（HA03 C3）：这里只做**最终闸门**与记账。
            # 再投影一次就是双重裁剪 —— 桥接时代那段投影分支已删掉。
            project_context = self.context_projector
            messages = list(getattr(context, "messages", []) or ())
            model_request_id = uuid.uuid4().hex
            facts = dict(self._preparation_facts or {})
            report = self._inspect_payload(model, messages, resolved_options)
            # This DTO contains counts and one-way payload fingerprints only.
            report = {
                **dict(report),
                "projection_attempted": bool(facts.get("projection_attempted")),
                "projection_applied": bool(facts.get("projection_applied")),
                "model_request_id": model_request_id,
                "provider": str(getattr(model, "provider", "") or ""),
                "model": str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
                "request_ordinal": 1,
                "overflow_retry_count": 0,
                **(
                    {"pre_projection_input_tokens": facts.get("pre_projection_input_tokens")}
                    if facts.get("projection_attempted")
                    and isinstance(facts.get("pre_projection_input_tokens"), int)
                    else {}
                ),
            }
            if isinstance(facts.get("checkpoint_version"), int):
                report["checkpoint_version"] = facts["checkpoint_version"]
            if facts.get("projection_error"):
                report["projection_error"] = str(facts["projection_error"])
            accepted = report.get("fit") is not False
            await on_event(
                HarnessEvent("request_budget", "accepted" if accepted else "rejected", report)
            )
            if not accepted:
                return BudgetRejectedStream(model, report)
            reservation: Any = None
            if self.dispatch_meter is not None:
                try:
                    reservation = await self.dispatch_meter.reserve(
                        dispatch_identity=f"{model_request_id}:1",
                        request_instance=model_request_id,
                    )
                except Exception as exc:  # noqa: BLE001 - 预算拒绝也是"没派发"，不许发出去
                    from .dispatch_metering import refusal_code

                    code = refusal_code(exc)
                    detail = str(exc)
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "dispatch_refused",
                            {
                                "dispatch_attempted": False,
                                "code": code,
                                "detail": detail,
                                "deadline_at": self._deadline_at,
                            },
                        )
                    )
                    return _DispatchRefusedStream(model, f"{code}: {detail}")
                if reservation is None:
                    # R-H50-02：`None` 是"这一笔没有派发权"，不是"随便发"。
                    # 已结算/未知/已被别的执行者抢到的同一个 dispatch 身份只能读回或阻塞，
                    # 绝不能在这里再调一次 Provider（模型请求 id 是新的就要用新身份）。
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "dispatch_refused",
                            {
                                "dispatch_attempted": False,
                                "code": "dispatch_replayed",
                                "detail": "this dispatch identity has no fresh permission to call the provider",
                                "deadline_at": self._deadline_at,
                            },
                        )
                    )
                    return _DispatchRefusedStream(
                        model,
                        "dispatch_replayed: this dispatch identity has no fresh permission to call the provider",
                    )
            result = self.stream_fn(model, context, resolved_options)
            initial_raw_stream = await result if inspect.isawaitable(result) else result
            next_ordinal = [2]

            async def track_dispatch(stream: Any, request_ordinal: int) -> _RequestUsageStream:
                await on_event(
                    HarnessEvent(
                        "context_dispatched",
                        "dispatched",
                        {
                            "model_request_id": model_request_id,
                            "request_ordinal": request_ordinal,
                        },
                    )
                )

                async def report_usage(final: AssistantMessage) -> None:
                    diagnostics = public_stream_diagnostics(getattr(stream, "transport_diagnostics", None))
                    if diagnostics:
                        await on_event(
                            HarnessEvent(
                                "provider_stream_diagnostics",
                                "closed",
                                {
                                    **diagnostics,
                                    "model_request_id": model_request_id,
                                    "request_ordinal": request_ordinal,
                                },
                            )
                        )
                    usage = getattr(final, "usage", None)
                    input_tokens = getattr(usage, "input", None)
                    if isinstance(input_tokens, int) and not isinstance(input_tokens, bool) and input_tokens >= 0:
                        await on_event(
                            HarnessEvent(
                                "context_usage",
                                "corrected",
                                {
                                    "model_request_id": model_request_id,
                                    "request_ordinal": request_ordinal,
                                    "input_tokens": input_tokens,
                                },
                            )
                        )

                return _RequestUsageStream(stream, report_usage)

            initial_stream = await track_dispatch(initial_raw_stream, 1)
            if reservation is not None:
                initial_stream = _MeteredStream(
                    initial_stream, meter=self.dispatch_meter, reservation=reservation
                )

            async def recover_disconnect(
                raw_stream: Any,
                current_ordinal: int,
                final: AssistantMessage,
                saw_visible_text: bool,
                saw_tool_call: bool,
                retry_index: int,
            ) -> tuple[Any, Any, int] | None:
                if retry_index > MAX_DISCONNECT_RETRIES_PER_REQUEST:
                    return None
                signal = resolved_options.get("signal")
                if bool(getattr(signal, "cancelled", False)):
                    return None
                if self._deadline_at is not None and time.time() >= self._deadline_at:
                    return None
                if saw_visible_text or saw_tool_call or _has_visible_output_or_tool_call(final):
                    return None
                diagnostics = public_stream_diagnostics(getattr(raw_stream, "transport_diagnostics", None))
                reason = _retryable_disconnect_reason(final, diagnostics)
                if reason is None:
                    return None
                retry_refusal = ""
                if self.dispatch_guard is not None:
                    try:
                        retry_refusal = str(self.dispatch_guard() or "")
                    except Exception as exc:  # noqa: BLE001 - 闸门自己炸了也不许把重发发出去
                        retry_refusal = f"dispatch_guard_failed: {type(exc).__name__}"
                if retry_refusal:
                    code, _, detail = retry_refusal.partition(":")
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "dispatch_refused",
                            {
                                "model_request_id": model_request_id,
                                "request_ordinal": current_ordinal,
                                "reason": "retry_dispatch_refused",
                                "dispatch_attempted": False,
                                "code": code.strip(),
                                "detail": detail.strip(),
                            },
                        )
                    )
                    return None
                retry_ordinal = next_ordinal[0]
                delay_seconds = (
                    DISCONNECT_RETRY_DELAYS_SECONDS[
                        min(retry_index - 1, len(DISCONNECT_RETRY_DELAYS_SECONDS) - 1)
                    ]
                    if DISCONNECT_RETRY_DELAYS_SECONDS
                    else 0.0
                )
                error_code = str(final.error_message or "").partition(":")[0].strip()
                retry_payload: dict[str, Any] = {
                    "model_request_id": model_request_id,
                    "request_ordinal": current_ordinal,
                    "next_request_ordinal": retry_ordinal,
                    "retry_count": retry_index,
                    "max_retries": MAX_DISCONNECT_RETRIES_PER_REQUEST,
                    "delay_seconds": delay_seconds,
                    "reason": reason,
                    "error_code": error_code,
                }
                upstream_ids = diagnostics.get("upstream_request_ids")
                if isinstance(upstream_ids, Mapping) and upstream_ids:
                    retry_payload["upstream_request_ids"] = dict(upstream_ids)
                await on_event(HarnessEvent("provider_stream_retry", "retrying", retry_payload))
                if not await _sleep_with_cancel(delay_seconds, signal, self._deadline_at):
                    return None
                retry_reservation: Any = None
                if self.dispatch_meter is not None:
                    try:
                        retry_reservation = await self.dispatch_meter.reserve(
                            dispatch_identity=f"{model_request_id}:disconnect:{retry_index}",
                            request_instance=model_request_id,
                        )
                    except Exception as exc:  # noqa: BLE001 - 预算拒绝也是"没派发"，不许发出去
                        from .dispatch_metering import refusal_code

                        await on_event(
                            HarnessEvent(
                                "request_budget",
                                "dispatch_refused",
                                {
                                    "model_request_id": model_request_id,
                                    "request_ordinal": retry_ordinal,
                                    "reason": "retry_dispatch_refused",
                                    "dispatch_attempted": False,
                                    "code": refusal_code(exc),
                                    "detail": str(exc),
                                },
                            )
                        )
                        return None
                    if retry_reservation is None:
                        await on_event(
                            HarnessEvent(
                                "request_budget",
                                "dispatch_refused",
                                {
                                    "model_request_id": model_request_id,
                                    "request_ordinal": retry_ordinal,
                                    "reason": "retry_dispatch_refused",
                                    "dispatch_attempted": False,
                                    "code": "dispatch_replayed",
                                    "detail": "this dispatch identity has no fresh permission to call the provider",
                                },
                            )
                        )
                        return None
                next_ordinal[0] = retry_ordinal + 1
                retry_result = self.stream_fn(model, context, resolved_options)
                retry_raw = await retry_result if inspect.isawaitable(retry_result) else retry_result
                retry_stream = await track_dispatch(retry_raw, retry_ordinal)
                if retry_reservation is not None:
                    retry_stream = _MeteredStream(
                        retry_stream, meter=self.dispatch_meter, reservation=retry_reservation
                    )
                return retry_stream, retry_raw, retry_ordinal

            initial_stream = _DisconnectRecoveryStream(
                initial_stream, initial_raw_stream, recover_disconnect, initial_ordinal=1
            )
            retry_fingerprint: list[str | None] = [None]
            retry_dispatched = [False]

            def has_context_overflow_code(final: AssistantMessage) -> bool:
                error = final.error_message
                return (
                    final.stop_reason == StopReason.ERROR
                    and isinstance(error, str)
                    and error.partition(":")[0].strip() == "provider_context_overflow"
                )

            async def recover(final: AssistantMessage, saw_frame: bool) -> Any | None:
                if not has_context_overflow_code(final):
                    return None

                signal = resolved_options.get("signal")
                canceled = bool(getattr(signal, "cancelled", False))
                clean_rejection = not saw_frame and not final.content and not canceled
                dispatched_ordinal = max(1, int(next_ordinal[0]) - 1)
                provider_report = {
                    "model_request_id": model_request_id,
                    "request_ordinal": dispatched_ordinal,
                    "overflow_retry_count": 0,
                    "provider_error_code": "provider_context_overflow",
                    "payload_fingerprint": report.get("payload_fingerprint"),
                    "retry_eligible": clean_rejection and callable(project_context),
                }
                await on_event(HarnessEvent("request_budget", "context_overflow", provider_report))
                if (
                    not clean_rejection
                    or not callable(project_context)
                    or MAX_CONTEXT_OVERFLOW_RETRIES_PER_REQUEST < 1
                ):
                    return None

                projection_report = {
                    **dict(report),
                    "fit": False,
                    "reason": "provider_context_overflow",
                    "provider_error_code": "provider_context_overflow",
                    "model_request_id": model_request_id,
                    "request_ordinal": dispatched_ordinal,
                    "overflow_retry_count": 0,
                }
                try:
                    projected_messages = await project_context(
                        list(context.messages),
                        list(self._active_user_messages),
                        model,
                        projection_report,
                        signal,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "retry_rejected",
                            {
                                **provider_report,
                                "reason": "context_projection_failed",
                                "retry_ordinal": dispatched_ordinal + 1,
                                "dispatch_attempted": False,
                            },
                        )
                    )
                    return None
                if projected_messages is None or bool(getattr(signal, "cancelled", False)):
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "retry_rejected",
                            {
                                **provider_report,
                                "reason": "context_projection_unavailable",
                                "retry_ordinal": dispatched_ordinal + 1,
                                "dispatch_attempted": False,
                            },
                        )
                    )
                    return None

                projected_messages = list(projected_messages)
                retry_context = replace(context, messages=tuple(projected_messages))
                retry_report = self._inspect_payload(model, list(projected_messages), resolved_options)
                retry_report = {
                    **dict(retry_report),
                    "model_request_id": model_request_id,
                    "provider": str(getattr(model, "provider", "") or ""),
                    "model": str(getattr(model, "id", "") or getattr(model, "model", "") or ""),
                    "request_ordinal": dispatched_ordinal + 1,
                    "overflow_retry_count": 1,
                    "projection_attempted": True,
                    "projection_applied": True,
                    "reason": "provider_context_overflow",
                }
                fingerprint = retry_report.get("payload_fingerprint")
                retry_fingerprint[0] = str(fingerprint) if isinstance(fingerprint, str) else None
                if retry_report.get("fit") is False:
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "retry_rejected",
                            {
                                **retry_report,
                                "reason": "projected_context_still_over_budget",
                                "dispatch_attempted": False,
                            },
                        )
                    )
                    return _ContextOverflowRejectedStream()
                if retry_report.get("payload_fingerprint") == report.get("payload_fingerprint"):
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "retry_rejected",
                            {
                                **retry_report,
                                "reason": "context_projection_unchanged_request",
                                "overflow_retry_count": 0,
                                "dispatch_attempted": False,
                            },
                        )
                    )
                    return None
                if bool(getattr(signal, "cancelled", False)):
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "retry_rejected",
                            {
                                **retry_report,
                                "reason": "canceled_before_retry_dispatch",
                                "overflow_retry_count": 0,
                                "dispatch_attempted": False,
                            },
                        )
                    )
                    return None
                # RB03 / RB-AC14：重发也是一次**真实**派发，它必须与首次派发过同一道预算闸门。
                # 不加这一步，context overflow 重发就是一条"免费线路"（额度只记首次，实际已发出两次）。
                retry_refusal = ""
                if self.dispatch_guard is not None:
                    try:
                        retry_refusal = str(self.dispatch_guard() or "")
                    except Exception as exc:  # noqa: BLE001 - 闸门自己炸了也不许把重发发出去
                        retry_refusal = f"dispatch_guard_failed: {type(exc).__name__}"
                if retry_refusal:
                    code, _, detail = retry_refusal.partition(":")
                    await on_event(
                        HarnessEvent(
                            "request_budget",
                            "dispatch_refused",
                            {
                                **retry_report,
                                "reason": "retry_dispatch_refused",
                                "dispatch_attempted": False,
                                "code": code.strip(),
                                "detail": detail.strip(),
                            },
                        )
                    )
                    return None
                await on_event(HarnessEvent("request_budget", "accepted", retry_report))
                retry_dispatched[0] = True
                retry_ordinal = next_ordinal[0]
                next_ordinal[0] = retry_ordinal + 1
                retry_result = self.stream_fn(model, retry_context, resolved_options)
                retry_stream = await retry_result if inspect.isawaitable(retry_result) else retry_result
                return await track_dispatch(retry_stream, retry_ordinal)

            async def on_retry_final(final: AssistantMessage) -> None:
                if not retry_dispatched[0] or not has_context_overflow_code(final):
                    return
                await on_event(
                    HarnessEvent(
                        "request_budget",
                        "context_overflow_retry_exhausted",
                        {
                            "model_request_id": model_request_id,
                            "request_ordinal": 2,
                            "overflow_retry_count": 1,
                            "provider_error_code": "provider_context_overflow",
                            "payload_fingerprint": retry_fingerprint[0],
                        },
                    )
                )

            return _ContextOverflowRecoveryStream(initial_stream, recover, on_retry_final)

        return dispatch

    def _leading(self, context: AgentToolContext, tools: list[Any], plan: ExecutionPlan) -> list[Any]:
        # `run_agent_loop` 会丢掉 `AgentContext.system_prompt`（它只接 transcript），所以指令必须
        # 作为开头那条 system 消息进 messages —— 与 `AgentState.__init__` 同一个做法。
        initial = create_initial_system_message(
            self._instructions(context, plan),
            [to_tool_declaration(tool) for tool in tools],
        )
        return [] if initial is None else [initial]

    def _emit(self, face: _RunFace, on_event: EventSink) -> Callable[[Any], Awaitable[None]]:
        async def emit(event: Any) -> None:
            if getattr(event, "type", "") == "message_end":
                message = getattr(event, "message", None)
                if isinstance(message, AssistantMessage):
                    face.assistant_turns += 1  # 一次请求一帧：撞上限的判据要看这个数
                    face.projector.note_request(message.usage)
                    has_tool_calls = any(isinstance(block, ToolCall) for block in message.content)
                    text = content_text(message.content)
                    if face.continuation_response_pending:
                        face.continuation_response_pending = False
                        if has_tool_calls:
                            face.continuation_chain_safe = False
                        elif message.stop_reason is StopReason.LENGTH:
                            face.pending_output_segment = text or None
                        elif message.stop_reason is StopReason.STOP and text:
                            face.continuation_complete = True
                            face.continuation_final_text = text
                        else:
                            face.continuation_chain_safe = False
                    elif message.stop_reason is StopReason.LENGTH and not has_tool_calls and text:
                        face.pending_output_segment = text
                elif isinstance(message, UserMessage):
                    text = content_text(message.content).strip()
                    is_internal_continuation = text == _INTERNAL_OUTPUT_CONTINUATION_PROMPT
                    if not is_internal_continuation and (
                        face.pending_output_segment is not None
                        or face.output_segments
                        or face.continuation_response_pending
                        or face.continuation_complete
                    ):
                        # A newly steered author message takes precedence over an automatic continuation.
                        face.continuation_chain_safe = False
                        face.pending_output_segment = None
            for projected in face.projector.project(event):
                # 只有成功时的 `run_usage`（由 `AgentEnd` 投影产生）需要攒一下：计划守卫可能在
                # 它之后拦下这一回合，被拦下的完成态不该留下一份「已经跑完」的 usage。
                # 其余事件必须**当场**发出去 —— 攒到结尾就等于浏览器要等整回合跑完才看到第一个字。
                if projected.type == "run_usage":
                    face.deferred_usage.append(projected)
                    continue
                await on_event(projected)

        return emit

    async def _finish(
        self,
        face: _RunFace,
        new_messages: Sequence[Any],
        on_event: EventSink,
        *,
        loop_result: Any = None,
    ) -> CoreRunOutcome:
        transcript: list[Any] = [*face.leading, *face.history, *new_messages]
        terminal = _terminal(new_messages)
        pending = _pending_batch(new_messages)

        if terminal is None and loop_result is not None and loop_result.status is RunStatus.CANCELLED:
            # 0.5.0a1 在**请求前**就退出了：这一跑没有任何消息，也没有一条 aborted 的
            # assistant 终态可以读。旧写法会落到下面“模型没吐正文也算 completed”那一格，
            # 等于把一次取消报成完成 —— 所以取消改从结构化结果（LoopResult）取，并显式
            # 发一条 `run_canceled`，否则前端等一个永远不会来的终态事件。
            message = str(loop_result.detail or "cancelled: 这一跑已取消，未派发模型请求。")
            await on_event(HarnessEvent("run_canceled", "canceled", {"message": message}))
            return CoreRunOutcome(
                status="canceled",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={"code": "canceled", "message": message},
            )
        if terminal is not None and terminal.stop_reason is StopReason.ABORTED:
            return CoreRunOutcome(
                status="canceled",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={"code": "canceled", "message": terminal.error_message or "已取消"},
            )
        if terminal is not None and terminal.stop_reason is StopReason.ERROR:
            code, _, detail = (terminal.error_message or "agent_failed").partition(":")
            code = code.strip()
            if not _MACHINE_CODE.fullmatch(code):
                # 散文不是代码。`"provider returned HTTP 429"` 这样带空串的「代码」会让前端
                # 所有分支落到默认那一格，等于把分类删了却不留红 —— 宁可整句留给作者，代码落
                # `agent_failed`。适配器送来的都是 `代码: 人话`，见 provider.provider_failure。
                detail = terminal.error_message or ""
                code = "agent_failed"
            return CoreRunOutcome(
                status="failed",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={"code": code, "message": str(detail).strip()},
            )
        final_assistant = next(
            (message for message in reversed(list(new_messages)) if isinstance(message, AssistantMessage)),
            None,
        )
        if final_assistant is not None and final_assistant.stop_reason is StopReason.LENGTH:
            return CoreRunOutcome(
                status="failed",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={
                    "code": "output_incomplete",
                    "message": (
                        f"模型输出达到长度上限，已自动续写 {face.output_continuations} 次后仍未结束；"
                        "残稿已保留供查看，不能作为完整成果应用。"
                        if face.output_continuations
                        else "模型输出达到长度上限；残稿已保留供查看，不能作为完整成果应用。"
                    ),
                },
            )
        unknown = unknown_run_payload(new_messages)
        if unknown is not None:
            # 可能已经发生的外部效果：终态是 outcome_unknown，不是 failed。
            return CoreRunOutcome(
                status="outcome_unknown",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={
                    "code": "outcome_unknown",
                    "message": str(unknown.get("message") or "")[:600],
                    "operation_id": str(unknown.get("operation_id") or ""),
                },
            )
        stopped = stop_run_payload(new_messages)
        if stopped is not None:
            # 宿主的循环安全/计划边界判定：这一跑到这里为止，代码原样落库，
            # 既不算「模型说胡话」，也不许被轮数上限那格盖过去。
            return CoreRunOutcome(
                status="failed",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={"code": str(stopped.get("code") or "agent_failed"),
                        "message": str(stopped.get("message") or "")},
            )
        if pending is not None:
            return CoreRunOutcome(
                status="suspended", pending=pending, messages=tuple(transcript),
                usage=face.projector.usage_payload(),
            )
        output = _final_text(new_messages)
        if (
            face.continuation_complete
            and face.continuation_chain_safe
            and face.output_segments
            and face.continuation_final_text
        ):
            output = "".join((*face.output_segments, face.continuation_final_text))
        if output is None and self.max_turns is not None and face.assistant_turns >= self.max_turns:
            # 请求数正好等于上限、又没有收尾正文：这一跑是被上限砍断的，不是模型说胡话。
            # 报成功等于把没做完的任务记成做完，报 `invalid_model_output` 又把「缩小任务」说成
            # 「模型返回格式无效」—— 旧引擎由 `UsageLimits(request=...)` 给这一格，P10 之后在这里。
            return CoreRunOutcome(
                status="failed",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={
                    "code": "usage_limit_exceeded",
                    "message": f"Agent 达到本次运行的轮数上限（{self.max_turns} 轮），请缩小任务后重试。",
                },
            )
        if (
            output is not None
            and face.plan.requires_verification
            and face.loop_guard.mutation_count > face.initial_mutations
            and not face.loop_guard.verification_complete
        ):
            # 与旧 harness 同一个守卫：写了东西却没重读结果，就不许把「已完成」报给作者。
            raise AgentPlanPhaseViolation(
                "Agent 在写入后没有重新读取结果，已阻止未验证的完成状态。"
            )
        for event in face.deferred_usage:
            await on_event(event)
        if output is not None:
            await on_event(
                HarnessEvent("assistant_message_completed", "succeeded", {"text": output})
            )
        return CoreRunOutcome(
            status="completed",
            output=output,
            messages=tuple(transcript),
            usage=face.projector.usage_payload(),
        )

    def _instructions(self, context: AgentToolContext, plan: ExecutionPlan | None) -> str:
        if self.instructions_for is not None:
            return self.instructions_for(context, plan)
        # 默认只给最短的一条边界：不宣称写成功。完整的授权措辞与记忆注入由服务侧
        # 传 `instructions_for`（旧 harness 的那一份），这里不复制第二套。
        return (
            "You are Yanxu's author-controlled writing assistant. "
            "Never claim a story change was applied unless a tool returned success."
        )


def _as_core_messages(history: Sequence[Any]) -> list[Any]:
    messages: list[Any] = []
    for item in history:
        if isinstance(item, Mapping):
            messages.append(message_from_json(item))
        else:
            messages.append(item)
    return messages


def _cancellation_requested(token: Any) -> str | None:
    """取消信号的读法：`cancelled` 为真就回一条给作者看的理由，否则 `None`。

    只按鸭子形状读（`cancelled`/`reason`）——孩子的信号是一个每次读都同步查账本的适配器，
    这里再包一层判断只会把「取消落地到下一次派发」之间的窗口放大。
    """

    if token is None or not bool(getattr(token, "cancelled", False)):
        return None
    reason = str(getattr(token, "reason", "") or "").strip()
    return f"cancelled: {reason}" if reason else "cancelled: 这一跑已取消，不再派发新的模型请求。"


def _terminal(messages: Sequence[Any]) -> AssistantMessage | None:
    for message in reversed(list(messages)):
        if isinstance(message, AssistantMessage) and message.stop_reason in (
            StopReason.ERROR,
            StopReason.ABORTED,
        ):
            return message
    return None


_MACHINE_CODE = re.compile(r"[a-z][a-z0-9_]{2,60}")


def _final_text(messages: Sequence[Any]) -> str | None:
    for message in reversed(list(messages)):
        if isinstance(message, AssistantMessage) and message.stop_reason is StopReason.STOP:
            text = content_text(message.content)
            return text or None
    return None


def _pending_batch(messages: Sequence[Any]) -> Mapping[str, Any] | None:
    """把这一回合里所有挂起的调用收成服务层的中立批次（与 durable interaction 读的同一形状）。"""
    calls = {
        call.id: call
        for message in messages
        if isinstance(message, AssistantMessage)
        for call in getattr(message, "content", [])
        if getattr(call, "type", None) == "toolCall"
    }
    items: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, ToolResultMessage):
            continue
        details = message.details if isinstance(message.details, Mapping) else None
        metadata = details.get(SUSPEND_KEY) if isinstance(details, Mapping) else None
        if not isinstance(metadata, Mapping):
            continue
        call = calls.get(message.tool_call_id)
        args = metadata.get("args")
        if not isinstance(args, Mapping):
            args = dict(call.arguments) if call is not None else {}
        # 挂起的种类由工具自己说（`storyide_suspend.kind`）：批准、作者问题，以及
        # 「等一个只读子任务回来」（`child_wait`，由服务端在孩子跑完后结算，不问作者）。
        # 认不出来的种类退回 `question`：那是本次改动之前的行为，不会把未知挂起当成批准。
        declared_kind = str(metadata.get("kind") or "")
        kind = declared_kind if declared_kind in {"approval", "question", "child_wait"} else "question"
        items.append(
            {
                "kind": kind,
                "tool_name": message.tool_name,
                "tool_call_id": message.tool_call_id,
                "args": dict(args),
                **(
                    {"revalidation_code": "approval_revalidation_required"}
                    if metadata.get("revalidation_code") == "approval_revalidation_required"
                    else {}
                ),
                **({"metadata": dict(metadata)} if kind == "question" else {}),
            }
        )
    if not items:
        return None
    kinds = {str(item["kind"]) for item in items}
    return {"kind": next(iter(kinds)) if len(kinds) == 1 else "mixed", "items": items}
