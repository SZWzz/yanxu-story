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

import inspect
import re
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Mapping, Sequence

from ..agent_core.agent_loop import AgentLoopConfig, run_agent_loop, run_agent_loop_continue
from ..agent_core.events import ToolExecutionEnd
from ..agent_core.messages import content_text, create_initial_system_message, to_tool_declaration
from ..agent_core.types import (
    AgentContext,
    AssistantMessage,
    Message,
    StopReason,
    SystemMessage,
    ToolResultMessage,
    UserMessage,
    message_from_json,
)
from ..agent_harness import ExecutionPlan, HarnessEvent, build_execution_plan
from ..agent_store import AgentConflict
from ..agent_tool_provenance import policy_fingerprint, policy_for_context
from ..agent_tools import (
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolLoopGuard,
)
from .checkpoint import fingerprint_value, load_checkpoint, plan_resume, resume_suspended_turn, tools_fingerprint
from .event_projection import EventProjector
from .extensions import core_tools_for
from .tools import STOP_RUN_KEY, SUSPEND_KEY, argument_validator_for, stop_for_suspension, stop_run_payload
from .provider import build_wire_payload
from .request_budget import BudgetRejectedStream, RequestBudgetExceeded, inspect_request_budget

__all__ = ["CoreHarness", "CoreRunOutcome"]

EventSink = Callable[[HarnessEvent], Awaitable[None]]
InstructionsFor = Callable[[AgentToolContext, ExecutionPlan], str]


@dataclass(frozen=True)
class CoreRunOutcome:
    """一次 core 回合的宿主事实。`messages` 是 core 消息，可 `message_to_json` 落库。"""

    status: str
    output: str | None = None
    pending: Mapping[str, Any] | None = None
    messages: tuple[Message, ...] = ()
    usage: Mapping[str, Any] = field(default_factory=dict)
    detail: Mapping[str, Any] = field(default_factory=dict)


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


class CoreHarness:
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
        model: Any = None,
    ) -> None:
        self.registry = registry
        # core 只把 `config.model` 原样递给 StreamFn；窗口与输出上限这一格必须由宿主填，
        # 否则适配器算不出 `max_tokens`（见 `provider._max_tokens_for`）。
        self.model = model
        self.stream_fn = stream_fn
        self.instructions_for = instructions_for
        self.enabled_extensions = None if enabled_extensions is None else list(enabled_extensions)
        self.projector_factory = projector_factory
        self.max_turns = max_turns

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
    ) -> CoreRunOutcome:
        context, plan, loop_guard, initial_mutations = await self._begin(
            context, prompt if planning_prompt is None else planning_prompt, on_event
        )
        # 投影器的时钟就是 `duration_ms` 的起点，位置必须与旧 harness 的 `started_at` 同一格：
        # 工具投影**之前**。晚一行就等于把每回合的工具构建耗时从 core 的「跑了多久」里抹掉，
        # 两个引擎的耗时报从此不可比（P01 的性能基线正是拿它做对照的）。
        projector = self.projector_factory()
        tools = self._tools(context)
        history = _as_core_messages(message_history or ())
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
        new_messages = await run_agent_loop(
            [UserMessage(content=prompt)] if prompt else [],
            state,
            self._config(tools, reasoning_effort, on_event=on_event),
            cancellation_token,
            self._emit(face, on_event),
        )
        return await self._finish(face, new_messages, on_event)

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
        journal = context.operation_journal
        if journal is None:
            raise AgentConflict("core 续跑需要 operation journal 与 checkpoint，没有账本就无从配平")
        checkpoint = load_checkpoint(journal, turn_id)
        if checkpoint is None:
            raise AgentConflict("这一回合没有 checkpoint，谈不上恢复")
        fingerprint = tools_fingerprint(self.registry, context)
        context, execution_plan, loop_guard, initial_mutations = await self._begin(
            context, planning_prompt, on_event
        )
        stable_snapshot = dict(context.context_snapshot)
        stable_snapshot.pop("resume_recovery_mode", None)
        stable_context = replace(context, context_snapshot=stable_snapshot)
        current_instructions_fingerprint = fingerprint_value(self._instructions(stable_context, None))
        current_policy_fingerprint = policy_fingerprint(policy_for_context(stable_context))
        current_config_fingerprint = str(stable_snapshot.get("resume_config_fingerprint") or "")
        plan = plan_resume(
            journal,
            checkpoint,
            turn_id=turn_id,
            tools_fingerprint=fingerprint,
            config_fingerprint=current_config_fingerprint,
            instructions_fingerprint=current_instructions_fingerprint,
            policy_fingerprint=current_policy_fingerprint,
        )
        # 与 `run` 同一个锚点：续跑的耗时也要从工具投影之前算起。
        projector = self.projector_factory()
        tools = self._tools(context)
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
            expected_instructions_fingerprint=current_instructions_fingerprint,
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
        state = AgentContext(messages=list(face.history), tools=tools)
        new_messages = await run_agent_loop_continue(
            state,
            self._config(tools, reasoning_effort, on_event=on_event),
            cancellation_token,
            self._emit(face, on_event),
        )
        return await self._finish(face, new_messages, on_event)

    # -- 两端共享 -------------------------------------------------------------------

    async def _begin(
        self,
        context: AgentToolContext,
        planning_text: str | None,
        on_event: EventSink,
    ) -> tuple[AgentToolContext, ExecutionPlan, ToolLoopGuard, int]:
        execution_plan = build_execution_plan(planning_text, context.context_snapshot)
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

    def _tools(self, context: AgentToolContext) -> list[Any]:
        return core_tools_for(self.registry, context, enabled=self.enabled_extensions)

    def _config(
        self,
        tools: list[Any],
        reasoning_effort: str,
        *,
        on_event: EventSink,
    ) -> AgentLoopConfig:
        return AgentLoopConfig(
            stream_fn=self._budgeted_stream_fn(on_event),
            tools=tools,
            argument_validator=argument_validator_for(self.registry),
            should_stop_after_turn=stop_for_suspension,
            max_turns=self.max_turns,
            model=self.model,
            reasoning=None if reasoning_effort in ("", "none") else str(reasoning_effort),
        )

    def _budgeted_stream_fn(self, on_event: EventSink) -> Callable[..., Any]:
        """Gate every core dispatch, including injected deterministic streams."""

        async def dispatch(model: Any, context: Any, options: Any = None) -> Any:
            resolved_options = dict(options or {})
            messages = list(getattr(context, "messages", []) or [])
            try:
                payload_builder = getattr(self.stream_fn, "build_payload", None)
                payload = (
                    payload_builder(model, messages, resolved_options)
                    if callable(payload_builder)
                    else build_wire_payload(model, messages, resolved_options)
                )
                report = inspect_request_budget(
                    payload,
                    context_window=getattr(model, "context_window", None),
                )
            except RequestBudgetExceeded as exc:
                report = exc.report
            # This DTO is deliberately limited to counts, the configured
            # window, and a one-way payload fingerprint.
            accepted = report.get("fit") is not False
            await on_event(
                HarnessEvent("request_budget", "accepted" if accepted else "rejected", report)
            )
            if not accepted:
                return BudgetRejectedStream(model, report)
            result = self.stream_fn(model, context, resolved_options)
            return await result if inspect.isawaitable(result) else result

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
    ) -> CoreRunOutcome:
        transcript: list[Any] = [*face.leading, *face.history, *new_messages]
        terminal = _terminal(new_messages)
        pending = _pending_batch(new_messages)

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
                    "message": "模型输出达到长度上限；残稿已保留供查看，不能作为完整成果应用。",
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

    def _instructions(self, context: AgentToolContext, plan: ExecutionPlan) -> str:
        if self.instructions_for is not None:
            return self.instructions_for(context, plan)
        # 默认只给最短的一条边界：不宣称写成功。完整的授权措辞与记忆注入由服务侧
        # 传 `instructions_for`（旧 harness 的那一份），这里不复制第二套。
        return (
            "You are StoryIDE's author-controlled writing assistant. "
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
        kind = "approval" if str(metadata.get("kind") or "") == "approval" else "question"
        items.append(
            {
                "kind": kind,
                "tool_name": message.tool_name,
                "tool_call_id": message.tool_call_id,
                "args": dict(args),
                **({"metadata": dict(metadata)} if kind == "question" else {}),
            }
        )
    if not items:
        return None
    kinds = {str(item["kind"]) for item in items}
    return {"kind": next(iter(kinds)) if len(kinds) == 1 else "mixed", "items": items}
