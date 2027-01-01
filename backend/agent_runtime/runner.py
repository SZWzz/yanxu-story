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
import json
import math
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Mapping, Sequence

from ..agent_core.agent_loop import (
    AgentLoopConfig,
    PrepareNextTurnContext,
    run_agent_loop_continue,
    run_agent_loop_result,
    validate_max_turns,
)
from ..agent_core.outcome import LoopSuspended, RunStatus
from ..agent_core.events import MessageEnd, MessageStart, ToolExecutionEnd
from ..agent_core.messages import content_text, create_initial_system_message, to_tool_declaration
from ..agent_core.types import (
    AgentContext,
    AssistantMessage,
    Message,
    StopReason,
    SystemMessage,
    TextContent,
    ThinkingContent,
    ToolResultMessage,
    ToolCall,
    UserMessage,
    message_from_json,
)
from ..agent_harness import (
    ExecutionPlan,
    HarnessEvent,
    build_execution_plan,
    plan_mutation_guidance,
)
from ..agent_plot_schema import is_plot_argument_error
from ..agent_store import AgentConflict
from ..agent_tool_provenance import policy_fingerprint, policy_for_context
from ..agent_tools import (
    AgentLoopCircuitOpen,
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolLoopGuard,
)
from ..agent_tool_routing import (
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    bound_author_intent_text,
)
from ..agent_authorization import normalize_authorization_mode
from ..agent_author_constraints import snapshot_constraints, synthetic_turn
from ..agent_tool_proposals import resolve_session_adoption_scope
from .checkpoint import (
    fingerprint_value,
    load_checkpoint,
    plan_resume,
    resume_suspended_turn,
    tools_fingerprint,
    tools_fingerprint_for_definitions,
)
from .event_projection import EventProjector
from .tool_exposure_controller import (
    ConfirmationRouteSignal,
    ToolExposureController,
    ToolExposureState,
    resolve_confirmation_route_signal,
)
from .extensions import core_tools_for
from .harness_runtime import verify_harness_runtime
from .tool_exposure import (
    SessionToolCache,
    ToolExposureManifest,
    declaration_budget_tokens,
    intent_trace,
    tool_exposure_fingerprints,
)
from .tool_semantic_router import ToolSemanticRouter
from .tools import (
    SUSPEND_KEY,
    argument_validator_for,
    core_tools,
    stop_for_suspension,
    stop_run_payload,
    unknown_run_payload,
)
from .provider import build_wire_payload
from .request_budget import (
    RequestBudgetExceeded,
    clamp_calibration_factor,
    inspect_request_budget,
)

from .model_dispatch import ModelDispatch
__all__ = ["CoreHarness", "CoreRunOutcome"]

EventSink = Callable[[HarnessEvent], Awaitable[None]]
InstructionsFor = Callable[[AgentToolContext, ExecutionPlan | None], str]
MAX_AUTOMATIC_OUTPUT_CONTINUATIONS = 6
DISCONNECT_RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.5, 1.5)
_INTERNAL_OUTPUT_CONTINUATION_PREFIX = "[Yanxu internal output continuation v1]"
_INTERNAL_OUTPUT_CONTINUATION_PROMPT = (
    f"{_INTERNAL_OUTPUT_CONTINUATION_PREFIX}\n"
    "上一条助手回复因为单次输出长度上限被截断。请遵循最初用户请求、系统指令和现有授权，"
    "从上一条回复的末尾紧接着继续；不要重复已输出内容、重新开头或改变格式。"
    "如果后续任务需要工具，请提供完整有效的参数并遵守现有授权；无法可靠续写时明确说明未完成。"
)
_INTERNAL_THINKING_TRUNCATED_RECOVERY_PREFIX = "[Yanxu internal thinking-truncated recovery v1]"
_INTERNAL_THINKING_TRUNCATED_RECOVERY_PROMPT = (
    f"{_INTERNAL_THINKING_TRUNCATED_RECOVERY_PREFIX}\n"
    "上一条助手回复在思考阶段触达单次输出长度上限，未能输出正文。"
    "请不要再重复长思考或逐段展开原文，直接基于已获取的工具结果与上下文，"
    "输出简洁完整的最终结论与来源；若确实无法完成，请明确说明未完成部分。"
)
_INTERNAL_CONTINUATION_PROMPTS = frozenset(
    {
        _INTERNAL_OUTPUT_CONTINUATION_PROMPT,
        _INTERNAL_THINKING_TRUNCATED_RECOVERY_PROMPT,
    }
)


def _is_internal_continuation_prompt(text: str) -> bool:
    return text in _INTERNAL_CONTINUATION_PROMPTS


def _workflow_request_view(messages: list[Any], snapshot: Mapping[str, Any]) -> list[Any]:
    """Expose scoped dialogue, not old tool traffic, on a new creative task.

    Run after the host's provenance checks. Never rewrite the checkpoint, the
    transcript or the current task (including suspended batches and follow-ups).
    """
    version = snapshot.get("_workflow_context_version")
    if type(version) is not int or version != 1:
        return messages
    from ..agent_plot_flow import active_plot_workflow
    from ..story_creation_guidance import guided_discussion
    from .workflow_reads import fold_repeated_reads

    if not (active_plot_workflow(snapshot) or guided_discussion(snapshot)
            or snapshot.get("_book_settings") or snapshot.get("book_selection")):
        return messages
    start = next((
        i for i in range(len(messages) - 1, -1, -1)
        if isinstance(messages[i], UserMessage)
        and not _is_internal_continuation_prompt(content_text(messages[i].content).strip())
    ), 0)
    if not messages or not isinstance(messages[start], UserMessage):
        return messages
    kept: list[Any] = []
    for i, message in enumerate(messages[:start]):
        if isinstance(message, (SystemMessage, UserMessage)):
            kept.append(message)
        elif isinstance(message, AssistantMessage):
            # A resolved author choice lives in a tool result. Keep its matching
            # call, even when the same batch also fetched unrelated material.
            questions = {
                b.id: b for b in message.content if isinstance(b, ToolCall)
                and b.name in {"ask_user_question", "ask_story_direction", "draw_cards"}
            }
            if questions:
                answers = []
                for j in range(i + 1, start):
                    result = messages[j]
                    if not isinstance(result, ToolResultMessage):
                        break
                    call = questions.get(result.tool_call_id)
                    if call and call.name == result.tool_name and not result.is_error:
                        answers.append(result)
                if answers:
                    kept.append(replace(message, content=[questions[r.tool_call_id] for r in answers]))
                    kept.extend(answers)
            elif message.stop_reason in (StopReason.STOP, StopReason.LENGTH):
                text = [b for b in message.content if isinstance(b, TextContent)]
                if text:
                    kept.append(message if len(text) == len(message.content) else replace(message, content=text))
    active = messages[start:]
    folded = fold_repeated_reads(active)
    if folded is active and len(kept) == start and all(m is messages[i] for i, m in enumerate(kept)):
        return messages
    return [*kept, *folded]


def _has_nonempty_thinking(message: AssistantMessage) -> bool:
    for block in message.content or ():
        if isinstance(block, ThinkingContent):
            if str(block.thinking or "").strip():
                return True
        elif getattr(block, "type", None) == "thinking":
            if str(getattr(block, "thinking", "") or "").strip():
                return True
    return False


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


_SHORT_CONTINUATION_CUES = (
    "继续", "请继续", "继续吧", "继续做", "继续处理", "继续执行", "继续阅读", "继续分析",
    "继续检查", "继续刚才的", "继续上次的", "接着", "接着做", "接着来", "接着处理",
    "帮我继续", "帮我接着做", "帮我接着",
)
_SHORT_CONTINUATION_NEGATIONS = (
    "不要继续", "别继续", "先不继续", "暂不继续", "不用继续", "不必继续",
    "停止继续", "取消", "算了",
)


def _is_short_continuation_prompt(prompt: str) -> bool:
    """Detect short continuation prompts for read-only capability inheritance only."""

    raw = bound_author_intent_text(prompt).casefold().strip()
    if not raw:
        return False
    if any(neg in raw for neg in _SHORT_CONTINUATION_NEGATIONS):
        return False
    if raw.rstrip().endswith(("吗", "么", "呢", "?", "？")):
        return False
    cleaned = re.sub(r"[\s，,。；;！!、~～]+", "", raw)
    return cleaned in _SHORT_CONTINUATION_CUES


def _is_continuation_or_retry_prompt(prompt: str) -> bool:
    return _is_explicit_retry_prompt(prompt) or _is_short_continuation_prompt(prompt)


def _history_text_chars(history: Sequence[Any] | None) -> int:
    if not history:
        return 0
    total = 0
    for message in history:
        content = message.get("content") if isinstance(message, Mapping) else getattr(message, "content", None)
        if isinstance(content, str):
            total += len(content)
        elif isinstance(content, Sequence):
            for block in content:
                text = block.get("text") if isinstance(block, Mapping) else getattr(block, "text", None)
                if isinstance(text, str):
                    total += len(text)
    return total


def _should_retain_previous_turn_readonly(
    message_history: Sequence[Any] | None,
    context_snapshot: Mapping[str, Any],
    decision: Any,
) -> bool:
    """Retain strictly read-only groups in long-context sessions to protect Prompt Cache."""

    if not message_history:
        return False
    # Never pull prior domain tools into an unrelated bare greeting with no match.
    if not getattr(decision, "profile_ids", ()) and getattr(decision, "fallback_reason", "") == "no_rule_match":
        return False
    if context_snapshot.get("_tool_routing_retain_readonly") is True:
        return True
    return len(message_history) >= 12 or _history_text_chars(message_history) >= 12_000


def _inherited_readonly_capability_groups(
    history: Sequence[Any] | None,
    *,
    candidate_definitions: Sequence[Any],
    candidate_names: set[str],
    context_reader_slot: str,
    include_previous_user_turn: bool = False,
) -> tuple[str, ...]:
    """Recover strictly read-only capability groups activated in the immediately preceding turn.

    Security invariant: never inherit write, proposal, approval, command, or non-read
    groups, and always verify every tool in the group is currently visible/authorized.
    """

    if not history:
        return ()
    messages = _as_core_messages(history)
    if not messages:
        return ()
    # Walk backward from the tail across at most 3 continuation user turns;
    # when `include_previous_user_turn` is set (long-context cache retention),
    # cross at most 1 non-continuation user turn to inspect the preceding turn's
    # strictly read-only activations.
    segment: list[Any] = []
    continuation_hops = 0
    crossed_previous_user = False
    for message in reversed(messages):
        if isinstance(message, UserMessage):
            text = content_text(message.content).strip()
            if _is_internal_continuation_prompt(text):
                continue
            if _is_continuation_or_retry_prompt(text) and continuation_hops < 3:
                continuation_hops += 1
                continue
            if include_previous_user_turn and not crossed_previous_user:
                crossed_previous_user = True
                continue
            break
        segment.append(message)
    if not segment:
        return ()
    segment.reverse()

    calls: dict[str, ToolCall] = {}
    results: dict[str, ToolResultMessage] = {}
    for message in segment:
        if isinstance(message, AssistantMessage):
            for block in message.content or ():
                if isinstance(block, ToolCall) and block.name == "request_tool_capabilities":
                    calls[block.id] = block
        elif (
            isinstance(message, ToolResultMessage)
            and message.tool_name == "request_tool_capabilities"
            and not message.is_error
        ):
            results[message.tool_call_id] = message

    requested: set[str] = set()
    for call_id, result in results.items():
        call = calls.get(call_id)
        if call is None:
            continue
        details = result.details if isinstance(result.details, Mapping) else {}
        statuses = details.get("capability_statuses", details.get("groups"))
        blocked_groups: set[str] = set()
        if isinstance(statuses, (list, tuple)):
            for row in statuses:
                if not isinstance(row, Mapping):
                    continue
                cap = str(row.get("capability") or "")
                state = str(row.get("declaration_state") or "")
                if cap and state in {"blocked", "unavailable", "rejected"}:
                    blocked_groups.add(cap)
        raw_groups = call.arguments.get("groups") if isinstance(call.arguments, Mapping) else None
        if isinstance(raw_groups, (list, tuple)):
            for group in raw_groups:
                name = str(group or "").strip()
                if name and name not in blocked_groups:
                    requested.add(name)
    if not requested:
        return ()

    capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
    definitions = {
        definition.name: definition
        for definition in candidate_definitions
        if not getattr(definition, "legacy", False)
    }

    def is_strictly_readonly(capability_id: str, visiting: set[str] | None = None) -> bool:
        if capability_id == "story.context.preview" and context_reader_slot == "current":
            return False
        visiting = set() if visiting is None else visiting
        if capability_id in visiting:
            return False
        capability = capabilities.get(capability_id)
        if capability is None or not capability.tool_names:
            return False
        if not (set(capability.effect_tags) <= {"read_only"}):
            return False
        for tool_name in capability.required_members:
            if capability_id == "story.context" and context_reader_slot == "preview" and tool_name == "get_current_context":
                continue
            if tool_name not in candidate_names:
                return False
            definition = definitions.get(tool_name)
            if definition is None or definition.access != "read":
                return False
        next_visiting = {*visiting, capability_id}
        return all(is_strictly_readonly(dep, next_visiting) for dep in capability.requires)

    inherited: set[str] = set()

    def include(capability_id: str) -> None:
        if capability_id in inherited or not is_strictly_readonly(capability_id):
            return
        inherited.add(capability_id)
        for dep in capabilities[capability_id].requires:
            include(dep)

    for group_id in sorted(requested):
        include(group_id)
    return tuple(sorted(inherited))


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
        if _is_internal_continuation_prompt(text):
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


def _record_author_adoption_confirmation(context: AgentToolContext, author_prompt: str) -> bool:
    """Only the current stored author message can confirm a unique pending batch."""

    if not isinstance(author_prompt, str) or not author_prompt:
        return False
    if (
        synthetic_turn(context.context_snapshot)
        or snapshot_constraints(context.context_snapshot) & {"no_write", "candidate_only", "no_material_write"}
    ):
        return False
    journal = getattr(context, "operation_journal", None)
    recorder = getattr(journal, "record_author_confirmation", None)
    if not callable(recorder):
        return False
    store = getattr(context, "store", None)
    if store is None:
        return False
    try:
        proposal_ids = resolve_session_adoption_scope(
            store, context.session_id, author_prompt=author_prompt, current_turn_id=context.turn_id
        )
        if not proposal_ids:
            return False
        turn = journal.get_turn(context.turn_id)
        if (
            not turn or turn.get("session_id") != context.session_id
            or synthetic_turn(turn.get("context") or {})
            or snapshot_constraints(turn.get("context") or {}) & {"no_write", "candidate_only", "no_material_write"}
            or turn.get("prompt") != author_prompt
            or turn.get("current_attempt_id") != context.attempt_id
            or journal.get_author_confirmation(turn_id=context.turn_id) is not None
        ):
            return False
    except Exception:
        # Scope resolution is a read of project state; an unreadable store must
        # not turn into an authorization. The tool call then takes the normal
        # approval path.
        return False
    try:
        record = recorder(
            session_id=str(context.session_id),
            turn_id=str(context.turn_id),
            attempt_id=str(context.attempt_id),
            proposal_ids=list(proposal_ids),
        )
        return isinstance(record, Mapping) and record.get("status") == "active"
    except Exception:
        return False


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
    pending_thinking_recovery: bool = False
    output_segments: list[str] = field(default_factory=list)
    output_continuations: int = 0
    continuation_response_pending: bool = False
    continuation_chain_safe: bool = True
    continuation_complete: bool = False
    continuation_final_text: str | None = None
    loop_circuit_stop: AgentLoopCircuitOpen | None = None
    budget_warning_injected: bool = False
    budget_finalization_triggered: bool = False
    budget_finalization_reason: str = ""
    budget_refused_seen: bool = False


def _is_budget_refused_result(result: Any) -> bool:
    if isinstance(result, Mapping):
        tool_name = str(result.get("tool_name") or result.get("toolName") or "")
        is_error = bool(result.get("is_error") or result.get("isError"))
        details = result.get("details")
        content = result.get("content")
    else:
        tool_name = str(getattr(result, "tool_name", "") or "")
        is_error = bool(getattr(result, "is_error", False))
        details = getattr(result, "details", None)
        content = getattr(result, "content", None)
    if isinstance(details, Mapping) and str(details.get("code") or "") == "budget_refused":
        return True
    if not is_error:
        return False
    if isinstance(content, str):
        text = content
    elif isinstance(content, Sequence) and not isinstance(content, (bytes, bytearray)):
        text = "\n".join(
            str(block.get("text") or "")
            if isinstance(block, Mapping)
            else str(getattr(block, "text", "") or "")
            for block in content
        )
    else:
        text = str(content or "")
    return "budget_refused" in text.lower() and not is_plot_argument_error(tool_name, text)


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
            "source": item.source,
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
    intent = intent_trace(getattr(context, "context_snapshot", {}), decision.author_constraints)
    return {
        "trace_version": 3 if intent else 2,
        **({"intent": intent} if intent else {}),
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
        session_tool_cache: SessionToolCache | None = None,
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
        self._exposure_controller = ToolExposureController(
            registry=self.registry,
            session_tool_cache=session_tool_cache,
            enabled_extensions=self.enabled_extensions,
            routing_mode=self.routing_mode,
            routing_strategy=self.routing_strategy,
            semantic_priority=self.semantic_priority,
            semantic_router=self.semantic_router,
            model_provider=lambda: self.model,
            core_tools_fn=lambda *a, **kw: core_tools(*a, **kw),
            fingerprints_fn=lambda *a, **kw: tool_exposure_fingerprints(*a, **kw),
        )
        self.on_tool_batch_complete = on_tool_batch_complete
        self.context_projector = context_projector
        self._overflow_projector = None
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
        # Run-scoped estimator calibration learned from provider-reported prompt usage.
        self._token_calibration_factor: float = 1.0
        self._token_calibration_samples: int = 0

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
        self._token_calibration_factor = 1.0
        self._token_calibration_samples = 0
        context, plan, loop_guard, initial_mutations = await self._begin(
            context, prompt if planning_prompt is None else planning_prompt, on_event
        )
        # 投影器的时钟就是 `duration_ms` 的起点，位置必须与旧 harness 的 `started_at` 同一格：
        # 工具投影**之前**。晚一行就等于把每回合的工具构建耗时从 core 的「跑了多久」里抹掉，
        # 两个引擎的耗时报从此不可比（P01 的性能基线正是拿它做对照的）。
        projector = self.projector_factory()
        author_prompt = prompt or ""
        routing_prompt = _routing_prompt_for_retry(author_prompt, message_history)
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
            message_history=message_history,
            author_prompt=author_prompt,
            confirmation_signal=resolve_confirmation_route_signal(
                author_prompt,
                message_history,
                author_prompt=author_prompt,
                is_explicit_retry_fn=_is_explicit_retry_prompt,
            ),
        )
        # Only the live author turn may establish adoption. Planning, classifier
        # calls and reloading a persisted plan are all read-only with respect to grants.
        if (
            "apply_story_proposals" in (context.deployable_tool_names or ())
            and "_agent_tool_exposure_manifest" not in context.context_snapshot
            and _record_author_adoption_confirmation(context, author_prompt)
        ):
            exposure = exposure.with_author_confirmation("apply_story_proposals")
            self._persist_exposure_manifest(context, exposure)
            context = replace(
                context, context_snapshot={**context.context_snapshot, "tool_exposure_manifest": exposure.to_record()},
            )
            tools = core_tools(self.registry, context, definitions=sorted(exposure.selected_tool_names))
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
        exposure_state = ToolExposureState(manifest=exposure, tool_context=context)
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
                    face=face,
                ),
                cancellation_token,
                self._emit(face, on_event, exposure_state=exposure_state),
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
        self._token_calibration_factor = 1.0
        self._token_calibration_samples = 0
        journal = context.operation_journal
        if journal is None:
            raise AgentConflict("core 续跑需要 operation journal 与 checkpoint，没有账本就无从配平")
        checkpoint = load_checkpoint(journal, turn_id)
        if checkpoint is None:
            raise AgentConflict("这一回合没有 checkpoint，谈不上恢复")
        self._deadline_at = (
            checkpoint.deadline_at if checkpoint.deadline_at is not None else self._initial_deadline()
        )
        if self._deadline_expired():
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
            return CoreRunOutcome(
                status="failed",
                output=None,
                messages=(),
                detail={
                    "code": "max_runtime_exceeded",
                    "message": (
                        "max_runtime_exceeded: 这一跑的期限已到，已停止派发新的模型请求；"
                        "已发生的效果与证据保留在账本里，请缩小任务或重新发起。"
                        + (f"（期限 {self._deadline_at:.0f}）" if self._deadline_at is not None else "")
                    ),
                    "deadline_at": self._deadline_at,
                },
            )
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
            saved_names = set(exposure.selected_tool_names)
            selected_names = saved_names & candidate_names
            missing_names = saved_names - candidate_names
            prune_shell = (
                missing_names == {"run_bash"}
                and normalize_authorization_mode(context.authorization_mode) != "full"
            )
            if not selected_names or (missing_names and not prune_shell):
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
            # A full -> ask/auto transition can hide an idle run_bash. Validate
            # the entire saved set first, including bindings, using only its
            # registered definition. Never give the live context shell access.
            saved_definitions = definitions
            if prune_shell:
                if not checkpoint.tools_fingerprint:
                    raise AgentConflict("checkpoint 的工具集指纹为空，无法核验暂停时的工具绑定")
                try:
                    saved_definitions = [*definitions, self.registry.get("run_bash")]
                except KeyError as exc:
                    raise AgentConflict("checkpoint exposure contains tools that are no longer visible") from exc
            declarations_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
                definitions=saved_definitions,
                tool_specs=None if prune_shell else tools,
                selected_tool_names=exposure.selected_tool_names,
                discovery_policy_version=exposure.discovery_policy_version,
            )
            legacy_contract_unavailable = (
                exposure.schema_version == 1 and not exposure.execution_contract_fingerprint
            )
            if (
                declarations_fp != exposure.declarations_fingerprint
                or (not legacy_contract_unavailable and contract_fp != exposure.execution_contract_fingerprint)
                or schema_bytes != exposure.schema_bytes
                or schema_tokens != exposure.schema_estimated_tokens
            ):
                raise AgentConflict("checkpoint tool exposure declaration or execution contract changed")
            fingerprint = tools_fingerprint_for_definitions(saved_definitions)
            if prune_shell:
                declarations_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
                    definitions=definitions,
                    tool_specs=tools,
                    selected_tool_names=sorted(selected_names),
                    discovery_policy_version=exposure.discovery_policy_version,
                )
                exposure = replace(
                    exposure,
                    selected_tool_names=tuple(sorted(selected_names)),
                    declaration_order=tuple(name for name in exposure.declaration_order if name in selected_names),
                    declarations_fingerprint=declarations_fp,
                    execution_contract_fingerprint=contract_fp,
                    schema_bytes=schema_bytes,
                    schema_estimated_tokens=schema_tokens,
                )
                context = replace(
                    context,
                    context_snapshot={**dict(context.context_snapshot), "tool_exposure_manifest": exposure.to_record()},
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
        from ..agent_harness import canonical_instructions_for_fingerprint, instruction_capability_catalog

        current_instructions = self._instructions(stable_context, execution_plan)
        current_instructions_fingerprint = fingerprint_value(
            canonical_instructions_for_fingerprint(current_instructions)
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
            elif (
                exposure is not None and not exposure.declaration_order
                and checkpoint.outcome.status == "suspended" and checkpoint.pending_interactions
                and checkpoint.messages and isinstance(checkpoint.messages[0], SystemMessage)
            ):
                # Recreate the previous catalog from the verified deployment.
                # Do not remove a prompt section or accept text from the archive
                # as the expected instructions. Every other byte must match.
                saved = checkpoint.messages[0]
                catalog = instruction_capability_catalog(stable_context)
                old_catalog = instruction_capability_catalog(stable_context, legacy_resume=True)
                if (
                    catalog and catalog != old_catalog and current_instructions.count(catalog) == 1
                    and not saved.sections and saved.content == current_instructions.replace(catalog, old_catalog, 1)
                    and fingerprint_value(canonical_instructions_for_fingerprint(saved.content))
                    == checkpoint.instructions_fingerprint
                ):
                    effective_checkpoint = replace(
                        checkpoint,
                        messages=(replace(saved, content=current_instructions), *checkpoint.messages[1:]),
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
            outcome = await self._finish(
                face,
                [result_by_call_id[call.id] for call in plan.calls],
                on_event,
            )
            # Keep the verified subset on the next checkpoint. The transcript
            # still describes the last request until the next model dispatch.
            return replace(outcome, exposure_manifest=exposure.to_record() if exposure else None)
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
            # A previous batch may have requested the same groups. Only the
            # suspended batch's calls and matching receipts can activate them.
            requested_by_call = {
                call.id: call.arguments.get("groups")
                for call in plan.calls if call.name == "request_tool_capabilities"
            }
            settlement_rows = ToolExposureController.capability_status_rows(
                [result_by_call_id[call_id] for call_id in requested_by_call], requested_by_call, context,
            )
            groups = {row["capability"] for row in settlement_rows}
            expected = set(exposure.pending_capability_requests)
            for pending in runtime_state["pending_capability_requests"].values():
                expected.update(pending)
            if groups != expected:
                raise AgentConflict("checkpoint discovery requests do not match a settled request_tool_capabilities call")
            runtime_state["pending_capability_requests"] = {}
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
        exposure_state = ToolExposureState(
            manifest=exposure,
            tool_context=context,
            capability_status_rows=settlement_rows,
            capability_status_message=declaration,
        )
        # 续跑不注入新的用户消息：暂停前的作者输入已经在 face.history 里，投影器会用
        # 「最后一条 user 消息」的兜底路径保留它。
        self._active_user_messages = []
        self._active_cancellation_token = cancellation_token
        watchdog = self._arm_deadline(cancellation_token)
        try:
            new_messages = await run_agent_loop_continue(
                state,
                self._config(
                    tools, reasoning_effort, on_event=on_event,
                    exposure_context=context, exposure_state=exposure_state,
                    get_follow_ups=self._output_continuation_follow_ups(face),
                    face=face,
                ),
                cancellation_token,
                self._emit(face, on_event, exposure_state=exposure_state),
            )
        finally:
            self._active_cancellation_token = None
            if watchdog is not None:
                watchdog.cancel()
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
        if initial_mutations and context.context_snapshot.get("_intent_policy_version") == 1:
            list_operations = getattr(context.operation_journal, "list_operations", None)
            if callable(list_operations):
                for operation in list_operations(context.turn_id):
                    loop_guard.record_progress(operation)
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

    def _sync_exposure_controller(self) -> ToolExposureController:
        controller = self._exposure_controller
        controller.registry = self.registry
        controller.enabled_extensions = self.enabled_extensions
        controller.routing_mode = self.routing_mode
        controller.routing_strategy = self.routing_strategy
        controller.semantic_priority = self.semantic_priority
        controller.semantic_router = self.semantic_router
        return controller

    async def _prepare_exposure(
        self,
        context: AgentToolContext,
        prompt: str,
        *,
        cancellation_token: Any = None,
        history_evidence: Sequence[str] = ("current_author",),
        message_history: Sequence[Any] | None = None,
        author_prompt: str | None = None,
        confirmation_signal: ConfirmationRouteSignal | None = None,
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest]:
        return await self._sync_exposure_controller().prepare_exposure(
            context,
            prompt,
            cancellation_token=cancellation_token,
            history_evidence=history_evidence,
            message_history=message_history,
            author_prompt=author_prompt,
            confirmation_signal=confirmation_signal,
        )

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
        return ToolExposureController.attach_routing_metadata(
            context,
            manifest,
            candidate_names=candidate_names,
            registry_definitions=registry_definitions,
            runtime_state=runtime_state,
            declaration_budget=declaration_budget,
            capacity_limited_groups=capacity_limited_groups,
        )

    def _prepare_next_routed_turn(
        self,
        completed: PrepareNextTurnContext,
        exposure_state: ToolExposureState | dict[str, Any],
    ) -> Mapping[str, Any] | None:
        return self._sync_exposure_controller().prepare_next_routed_turn(
            completed, exposure_state
        )

    def _expand_exposure(
        self,
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        requested_groups: Sequence[str] | set[str],
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest, set[str], dict[str, bool]]:
        return self._sync_exposure_controller().expand_exposure(
            context, manifest, requested_groups
        )

    @staticmethod
    def _settle_capability_rows(
        rows: Sequence[Mapping[str, Any]], outcomes: Mapping[str, bool], manifest: ToolExposureManifest,
    ) -> list[dict[str, Any]]:
        return ToolExposureController.settle_capability_rows(rows, outcomes, manifest)

    @staticmethod
    def _capability_settlement_summary(
        rows: Sequence[Mapping[str, Any]],
        *,
        protocol_notes: Sequence[str] = (),
    ) -> str:
        return ToolExposureController.capability_settlement_summary(
            rows, protocol_notes=protocol_notes
        )

    def _sync_exposure_runtime_state(self, exposure_state: ToolExposureState | dict[str, Any]) -> None:
        self._sync_exposure_controller().sync_exposure_runtime_state(exposure_state)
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

    def _tool_access_for_guard(self, tool_name: str) -> str:
        try:
            definition = self.registry.get(str(tool_name))
        except Exception:  # noqa: BLE001
            return "read"
        if definition is None:
            return "read"
        return str(getattr(definition, "access", "read") or "read")

    def _config(
        self,
        tools: list[Any],
        reasoning_effort: str,
        *,
        on_event: EventSink,
        exposure_context: AgentToolContext | None = None,
        exposure_state: dict[str, Any] | None = None,
        get_follow_ups: Callable[[], Any] | None = None,
        face: _RunFace | None = None,
    ) -> AgentLoopConfig:
        budgeted_stream_fn = self._budgeted_stream_fn(on_event)
        stream_fn = budgeted_stream_fn
        if exposure_context is not None and exposure_state is not None:
            async def guarded_stream(model: Any, transcript: Any, options: Any = None) -> Any:
                await self._sync_exposure_controller().verify_and_settle_stream_declarations(
                    transcript,
                    exposure_context=exposure_context,
                    exposure_state=exposure_state,
                    on_event=on_event,
                )
                return await budgeted_stream_fn(model, transcript, options)

            stream_fn = guarded_stream

        base_on_batch = self.on_tool_batch_complete

        async def handle_tool_batch_complete(
            assistant_message: AssistantMessage,
            tool_results: Sequence[ToolResultMessage],
        ) -> None:
            if base_on_batch is not None:
                res = base_on_batch(assistant_message, tool_results)
                if inspect.isawaitable(res):
                    await res
            if face is not None:
                if any(_is_budget_refused_result(item) for item in tool_results):
                    face.budget_refused_seen = True
                if face.loop_circuit_stop is None:
                    try:
                        face.loop_guard.observe_batch(
                            assistant_message,
                            tool_results,
                            tool_access_resolver=self._tool_access_for_guard,
                        )
                    except AgentLoopCircuitOpen as exc:
                        face.loop_circuit_stop = exc
            active_ctx = (
                exposure_state.get("tool_context")
                if isinstance(exposure_state, (dict, ToolExposureState))
                else None
            ) or exposure_context
            meter = getattr(active_ctx, "dispatch_meter", None) if active_ctx is not None else None
            refresh = getattr(meter, "refresh_balance", None)
            if callable(refresh):
                try:
                    snap = refresh()
                    if inspect.isawaitable(snap):
                        await snap
                except Exception:  # noqa: BLE001 - 余额刷新失败不掩盖工具结果
                    pass

        def should_stop(turn_end: Any) -> bool:
            return bool(
                stop_for_suspension(turn_end)
                or (face is not None and face.loop_circuit_stop is not None)
            )

        config = AgentLoopConfig(
            stream_fn=stream_fn,
            tools=tools,
            argument_validator=argument_validator_for(self.registry),
            should_stop_after_turn=should_stop,
            max_turns=self.max_turns,
            model=self.model,
            reasoning=None if reasoning_effort in ("", "none") else str(reasoning_effort),
            on_tool_batch_complete=handle_tool_batch_complete,
            get_follow_ups=get_follow_ups,
            # C3：投影走包的 `prepare_context`（dispatcher 不再投影）。
            prepare_context=self._prepare_context(on_event, reasoning_effort, exposure_context),
        )
        if exposure_context is not None and exposure_state is not None:
            config.prepare_next_turn = lambda completed: self._prepare_next_turn(
                completed, exposure_state, face=face
            )
        return config

    def _prepare_next_turn(
        self,
        completed: PrepareNextTurnContext,
        exposure_state: ToolExposureState | dict[str, Any],
        *,
        face: _RunFace | None = None,
    ) -> Mapping[str, Any] | None:
        raw_snapshot = self._sync_exposure_controller().prepare_next_turn(
            completed,
            exposure_state,
            tool_policy=self.tool_policy,
            host_hook=self.prepare_next_turn,
            max_turns=self.max_turns,
        )
        snapshot: dict[str, Any] | None = dict(raw_snapshot) if raw_snapshot is not None else None
        if face is not None and not face.budget_finalization_triggered:
            manifest = exposure_state.get("manifest")
            context = exposure_state.get("tool_context")
            if (
                isinstance(manifest, ToolExposureManifest)
                and isinstance(context, AgentToolContext)
                and manifest.selected_tool_names
            ):
                meter = getattr(context, "dispatch_meter", None)
                batch_refused = face.budget_refused_seen or any(
                    _is_budget_refused_result(item)
                    for item in getattr(completed, "tool_results", ())
                )
                meter_exhausted = bool(
                    meter is not None
                    and (
                        getattr(meter, "exhausted", False) is True
                        or getattr(meter, "last_available", None) == 0
                    )
                )
                if meter_exhausted or batch_refused:
                    narrowed_context, narrowed_tools, narrowed_manifest = self._narrow_exposure(
                        context, manifest, ()
                    )
                    exposure_state["tool_context"] = narrowed_context
                    exposure_state["manifest"] = narrowed_manifest
                    exposure_state["capability_status_rows"] = []
                    settlement_msg = exposure_state.get("capability_status_message")
                    existing_messages = list(snapshot.get("messages") or []) if snapshot else []
                    if isinstance(settlement_msg, SystemMessage) and settlement_msg.tools_added:
                        narrowed_msg = replace(settlement_msg, tools_added=None)
                        exposure_state["capability_status_message"] = narrowed_msg
                        existing_messages = [
                            narrowed_msg if msg is settlement_msg else msg
                            for msg in existing_messages
                        ]
                    face.budget_finalization_triggered = True
                    face.budget_finalization_reason = "tool_dispatch_budget_exhausted"
                    finalization_msg = SystemMessage(
                        content=(
                            "本回合工具调用配额已用尽，系统已收起全部工具并停止新工具调用。"
                            "请直接基于本回合已确认的工具结果做清晰收尾汇报："
                            "1）已完成并核实/落盘的改动；"
                            "2）尚未完成、需要作者发送「继续」在下一回合继续的任务。"
                            "切勿尝试调用工具或编造未执行的结果。"
                        )
                    )
                    base_context = (
                        snapshot["context"]
                        if snapshot is not None and "context" in snapshot
                        else completed.context
                    )
                    snapshot = {
                        **(snapshot or {}),
                        "context": replace(base_context, tools=narrowed_tools),
                        "messages": [*existing_messages, finalization_msg],
                    }
                elif not face.budget_warning_injected and meter is not None:
                    limit = getattr(meter, "last_limit", None)
                    available = getattr(meter, "last_available", None)
                    if (
                        isinstance(limit, (int, float))
                        and not isinstance(limit, bool)
                        and isinstance(available, (int, float))
                        and not isinstance(available, bool)
                        and limit >= 10
                        and 0 < available <= max(4, int(limit * 0.20))
                        and available <= 20
                    ):
                        face.budget_warning_injected = True
                        warn_msg = SystemMessage(
                            content=(
                                f"工具配额提醒：本回合工具调用剩余 {int(available)}/{int(limit)} 次，"
                                "请优先完成核心写入与必要核验，避免重复探索。"
                            )
                        )
                        existing_messages = list(snapshot.get("messages") or []) if snapshot else []
                        snapshot = {
                            **(snapshot or {}),
                            "messages": [*existing_messages, warn_msg],
                        }
        return snapshot

    def _narrow_exposure(
        self,
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        allowed_names: Sequence[str],
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest]:
        return self._sync_exposure_controller().narrow_exposure(
            context, manifest, allowed_names
        )

    def _output_continuation_follow_ups(self, face: _RunFace) -> Callable[[], Any]:
        """Boundedly continue plain-text responses that ended at the provider output limit."""

        def get_follow_ups() -> list[UserMessage] | None:
            if not face.continuation_chain_safe:
                return None
            segment = face.pending_output_segment
            thinking_recovery = face.pending_thinking_recovery
            has_text_segment = segment is not None and bool(segment.strip())
            if not has_text_segment and not thinking_recovery:
                return None
            if face.output_continuations >= MAX_AUTOMATIC_OUTPUT_CONTINUATIONS:
                return None
            if self.max_turns is not None and face.assistant_turns >= self.max_turns:
                return None
            if has_text_segment:
                face.output_segments.append(segment)
                face.pending_output_segment = None
                face.pending_thinking_recovery = False
                follow_up_text = _INTERNAL_OUTPUT_CONTINUATION_PROMPT
            else:
                face.pending_output_segment = None
                face.pending_thinking_recovery = False
                follow_up_text = _INTERNAL_THINKING_TRUNCATED_RECOVERY_PROMPT
            face.output_continuations += 1
            face.continuation_response_pending = True
            follow_up = UserMessage(content=follow_up_text)
            # 下一条请求的投影器要把它当成「本回合新增的 user 消息」看待（同 A 的 new_messages）。
            self._active_user_messages.append(follow_up)
            return [follow_up]

        return get_follow_ups

    @staticmethod
    def _required_read_capability_order(profile_ids: Sequence[str]) -> tuple[str, ...]:
        return ToolExposureController.required_read_capability_order(profile_ids)

    def _fit_declarations_to_window(
        self,
        selected_names: set[str],
        candidate_definitions: Sequence[Any],
        *,
        preferred_capability_ids: Sequence[str] = (),
    ) -> tuple[set[str], set[str]]:
        return self._sync_exposure_controller().fit_declarations_to_window(
            selected_names,
            candidate_definitions,
            preferred_capability_ids=preferred_capability_ids,
        )

    @staticmethod
    def _persist_exposure_manifest(context: AgentToolContext, manifest: ToolExposureManifest) -> None:
        ToolExposureController.persist_exposure_manifest(context, manifest)

    def _with_calibration_option(self, options: Mapping[str, Any]) -> dict[str, Any]:
        call_options = dict(options)
        if self._token_calibration_factor != 1.0:
            call_options["token_calibration_factor"] = self._token_calibration_factor
        return call_options

    def _inspect_payload(self, model: Any, messages: Sequence[Any], options: Mapping[str, Any]) -> dict[str, Any]:
        """宿主自己的预算尺子：按**将要发出的 wire payload** 估输入、预留与安全余量。"""

        payload_builder = getattr(self.stream_fn, "build_payload", None)
        call_options = self._with_calibration_option(options)
        try:
            # **两件事都在 try 里**：`build_wire_payload` 自己也会在超限时抛
            # `RequestBudgetExceeded`（那是它的最终闸门），只包住 `inspect_request_budget`
            # 会让异常穿过预算门（上一版就是这样把一次该被投影的请求直接炸成失败的）。
            payload = (
                payload_builder(model, list(messages), call_options)
                if callable(payload_builder)
                else build_wire_payload(model, list(messages), call_options)
            )
            policy_options = getattr(self.stream_fn, "context_policy_options", None)
            context_policy = None
            if callable(payload_builder) and isinstance(policy_options, Mapping):
                from .provider import _context_policy_for_model

                context_policy = _context_policy_for_model(
                    model,
                    provider=getattr(self.stream_fn, "provider", None),
                    model_id=getattr(self.stream_fn, "model_name", None),
                    context_policy_options=policy_options,
                )
            return inspect_request_budget(
                payload,
                context_window=getattr(model, "context_window", None),
                context_policy=context_policy,
                calibration_factor=self._token_calibration_factor,
            )
        except RequestBudgetExceeded as exc:
            report = dict(exc.report)
            factor = clamp_calibration_factor(self._token_calibration_factor)
            raw_tokens = report.get("raw_estimated_input_tokens")
            if not isinstance(raw_tokens, int) or isinstance(raw_tokens, bool):
                raw_tokens = report.get("estimated_input_tokens")
            if (
                factor != 1.0
                and isinstance(raw_tokens, int)
                and not isinstance(raw_tokens, bool)
                and raw_tokens >= 0
            ):
                calibrated_input = (
                    max(1, int(math.ceil(raw_tokens * factor))) if raw_tokens > 0 else 0
                )
                output_reserve = int(report.get("output_reserve") or 0)
                safety_reserve = int(report.get("safety_reserve") or 0)
                window = int(report.get("context_window") or 0)
                estimated_total = calibrated_input + output_reserve + safety_reserve
                report["raw_estimated_input_tokens"] = raw_tokens
                report["estimated_input_tokens"] = calibrated_input
                report["estimated_total"] = estimated_total
                report["calibration_factor"] = factor
                report["fit"] = estimated_total <= window if window > 0 else None
            return report

    def _context_policy_for_dispatch(self, model: Any) -> Any | None:
        window = getattr(model, "context_window", None)
        if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
            return None
        try:
            from ..agent_context_policy import ContextPolicyError
            from .provider import _context_policy_for_model

            policy_options = getattr(self.stream_fn, "context_policy_options", None)
            return _context_policy_for_model(
                model,
                provider=getattr(self.stream_fn, "provider", None),
                model_id=getattr(self.stream_fn, "model_name", None),
                context_policy_options=policy_options if isinstance(policy_options, Mapping) else None,
            )
        except ContextPolicyError:
            return None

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
        mc_folded = facts.get("microcompact_folded_count")
        if isinstance(mc_folded, int) and mc_folded > 0:
            dto["microcompact_folded_count"] = mc_folded
            mc_saved = facts.get("microcompact_chars_saved")
            if isinstance(mc_saved, int) and mc_saved >= 0:
                dto["microcompact_chars_saved"] = mc_saved
        return dto

    def _prepare_context(
        self, on_event: EventSink, reasoning_effort: str, context: AgentToolContext | None = None
    ) -> Callable[[Any], Any]:
        """`prepare_context` 的宿主实现（HA03 C3）：投影搬到「发请求之前」。

        包的 `Runner` 会先 `PrepareRequest` → 调它 → `RequestPrepared(view=…)` → 再由驱动发出，
        所以投影结果**经过 reducer** 才生效。宿主这一侧只保留自己的预算尺子；**`dispatch` 不再投影**
        （否则同一请求会被裁两次）。

        拒绝仍然留在 `dispatch`：那里今天产生 `request_budget_exceeded` 的失败终态，改在 prepare 里
        拒绝会把现有终态语义（failed vs usage_limited）一起改掉 —— 那不是这次切换要做的事。
        """

        async def prepare(preparation: Any) -> Any:
            transcript = list(getattr(preparation, "messages", ()) or ())
            snapshot = context.context_snapshot if context is not None else {}
            original_messages = _workflow_request_view(transcript, snapshot)
            self._overflow_projector = None
            if original_messages is not transcript and callable(self.context_projector):
                # Retry projection verifies its source against the unmodified scoped
                # transcript, never against a view with missing historical batches.
                async def project_overflow(_view, active, model, report, signal):
                    projected = await self.context_projector(transcript, active, model, report, signal)
                    return None if projected is None else _workflow_request_view(list(projected), snapshot)

                self._overflow_projector = project_overflow
            messages = list(original_messages)
            model = getattr(preparation, "model", None) or self.model
            options = {"reasoning": None if reasoning_effort in ("", "none") else str(reasoning_effort)}
            report = self._inspect_payload(model, messages, options)
            context_policy = self._context_policy_for_dispatch(model)
            attempted = False
            applied = False
            original_input_tokens = report.get("estimated_input_tokens")
            projection_error = ""
            microcompact_folded_count = 0
            microcompact_chars_saved = 0
            needs_hard = report.get("fit") is False
            needs_soft = (
                not needs_hard
                and context_policy is not None
                and context_policy.needs_soft_compaction(
                    max(0, int(report.get("estimated_input_tokens") or 0))
                )
            )
            if needs_hard or needs_soft:
                from ..agent_context_compaction import microcompact_core_messages

                compacted_messages, mc_stats = microcompact_core_messages(transcript)
                if mc_stats["applied"]:
                    compacted_messages = _workflow_request_view(list(compacted_messages), snapshot)
                compacted_report: dict[str, Any] | None = None
                mc_reduces = False
                if mc_stats["applied"]:
                    compacted_report = self._inspect_payload(model, compacted_messages, options)
                    mc_reduces = (
                        compacted_report.get("fit") is not False
                        and int(compacted_report.get("estimated_input_tokens") or 0)
                        < int(original_input_tokens or 0)
                    )
                if needs_soft:
                    # Soft threshold triggers zero-cost micro-compaction only; never block an
                    # interactive turn on multi-chunk LLM summarization when the payload still
                    # fits the model context window.
                    if mc_reduces and compacted_report is not None:
                        attempted = True
                        applied = True
                        messages = compacted_messages
                        report = compacted_report
                        microcompact_folded_count = int(mc_stats["folded_count"])
                        microcompact_chars_saved = int(mc_stats["chars_saved"])
                elif mc_reduces and compacted_report is not None:
                    attempted = True
                    applied = True
                    messages = compacted_messages
                    report = compacted_report
                    microcompact_folded_count = int(mc_stats["folded_count"])
                    microcompact_chars_saved = int(mc_stats["chars_saved"])
                elif callable(self.context_projector):
                    attempted = True
                    try:
                        # Pass the unmodified transcript so host prefix fingerprint checks match.
                        projected = await self.context_projector(
                            transcript,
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
                        messages = _workflow_request_view(list(projected), snapshot)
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
            if microcompact_folded_count > 0:
                self._preparation_facts["microcompact_folded_count"] = microcompact_folded_count
                self._preparation_facts["microcompact_chars_saved"] = microcompact_chars_saved
            context_state = self._preparation_dto(self._preparation_facts, model)
            # 包的 `Runner` 读的是**映射**（`prepared.get("view")` / `preparation.get("context_state")`），
            # 不是 `PreparationOutcome` 那个 dataclass（那是 `ContextController` 的返回形状）。
            return {
                "view": tuple(messages) if applied or original_messages is not transcript else (),
                "context_state": context_state,
            }

        return prepare

    def _budgeted_stream_fn(self, on_event: EventSink) -> Callable[..., Any]:
        """Gate every core dispatch, including injected deterministic streams."""

        async def dispatch(model: Any, context: Any, options: Any = None) -> Any:
            return await ModelDispatch(
                self, on_event, model, context, options, DISCONNECT_RETRY_DELAYS_SECONDS,
            ).start()

        return dispatch

    def _leading(self, context: AgentToolContext, tools: list[Any], plan: ExecutionPlan) -> list[Any]:
        # `run_agent_loop` 会丢掉 `AgentContext.system_prompt`（它只接 transcript），所以指令必须
        # 作为开头那条 system 消息进 messages —— 与 `AgentState.__init__` 同一个做法。
        initial = create_initial_system_message(
            self._instructions(context, plan),
            [to_tool_declaration(tool) for tool in tools],
        )
        return [] if initial is None else [initial]

    @staticmethod
    def _tool_not_found_guidance(
        tool_name: str,
        exposure_state: ToolExposureState | Mapping[str, Any] | None,
    ) -> str | None:
        return ToolExposureController.tool_not_found_guidance(tool_name, exposure_state)

    @classmethod
    def _rewrite_tool_not_found(
        cls,
        event: Any,
        exposure_state: ToolExposureState | Mapping[str, Any] | None,
    ) -> None:
        ToolExposureController.rewrite_tool_not_found(event, exposure_state)

    def _emit(
        self,
        face: _RunFace,
        on_event: EventSink,
        *,
        exposure_state: Mapping[str, Any] | None = None,
    ) -> Callable[[Any], Awaitable[None]]:
        async def emit(event: Any) -> None:
            self._rewrite_tool_not_found(event, exposure_state)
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
                            if text:
                                face.pending_output_segment = text
                                face.pending_thinking_recovery = False
                            elif _has_nonempty_thinking(message):
                                face.pending_output_segment = None
                                face.pending_thinking_recovery = True
                            else:
                                face.pending_output_segment = None
                                face.pending_thinking_recovery = False
                        elif message.stop_reason is StopReason.STOP and text:
                            face.continuation_complete = True
                            face.continuation_final_text = text
                        else:
                            face.continuation_chain_safe = False
                    elif message.stop_reason is StopReason.LENGTH and not has_tool_calls:
                        if text:
                            face.pending_output_segment = text
                            face.pending_thinking_recovery = False
                        elif _has_nonempty_thinking(message):
                            face.pending_output_segment = None
                            face.pending_thinking_recovery = True
                elif isinstance(message, UserMessage):
                    text = content_text(message.content).strip()
                    is_internal_continuation = _is_internal_continuation_prompt(text)
                    if not is_internal_continuation and (
                        face.pending_output_segment is not None
                        or face.pending_thinking_recovery
                        or face.output_segments
                        or face.continuation_response_pending
                        or face.continuation_complete
                    ):
                        # A newly steered author message takes precedence over an automatic continuation.
                        face.continuation_chain_safe = False
                        face.pending_output_segment = None
                        face.pending_thinking_recovery = False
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
        if face.loop_circuit_stop is not None:
            return CoreRunOutcome(
                status="failed",
                messages=tuple(transcript),
                usage=face.projector.usage_payload(),
                detail={
                    "code": face.loop_circuit_stop.code,
                    "reason": face.loop_circuit_stop.reason,
                    "message": face.loop_circuit_stop.message,
                },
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
        if face.loop_guard.missing_effect_receipt:
            raise AgentPlanPhaseViolation("本轮有操作缺少对应的执行回执，已阻止未核实的完成状态。")
        if face.loop_guard.partial_effect_count:
            raise AgentPlanPhaseViolation(
                "本轮操作仅部分完成，已保存的变更保留。请核对工具回执中的失败项和未执行项。"
            )
        if (
            output is not None
            and not face.budget_finalization_triggered
            and face.plan.requires_verification
            and not face.loop_guard.verify_by_call
            and face.loop_guard.mutation_count > face.initial_mutations
            and not face.loop_guard.verification_complete
        ):
            # 与旧 harness 同一个守卫：写了东西却没重读结果，就不许把「已完成」报给作者。
            raise AgentPlanPhaseViolation(
                "Agent 在写入后没有重新读取结果，已阻止未验证的完成状态。"
            )
        if face.budget_finalization_triggered:
            note = (
                "\n\n> 提示：本回合已达到工具调用额度上限，以上为当前已核实的进展；"
                "如需继续处理剩余工作，请直接发送「继续」。"
            )
            final_text = output or ""
            if "已达到工具调用额度上限" not in final_text:
                output = f"{final_text}{note}" if final_text else note.lstrip()
            await on_event(
                HarnessEvent(
                    "budget_notice",
                    "finalized",
                    {
                        "reason": face.budget_finalization_reason or "tool_dispatch_budget_exhausted",
                        "budget_finalization_triggered": True,
                    },
                )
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
