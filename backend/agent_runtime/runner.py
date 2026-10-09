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
import hashlib
import json
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Mapping, Sequence

from ..agent_core.agent_loop import AgentLoopConfig, PrepareNextTurnContext, run_agent_loop, run_agent_loop_continue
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
from ..agent_harness import ExecutionPlan, HarnessEvent, build_execution_plan
from ..agent_store import AgentConflict
from ..agent_tool_provenance import policy_fingerprint, policy_for_context
from ..agent_tools import (
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolLoopGuard,
)
from ..agent_tool_routing import (
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    bound_author_intent_text,
    eligible_discovery_capability_ids,
    route_agent_tools,
)
from .checkpoint import fingerprint_value, load_checkpoint, plan_resume, resume_suspended_turn, tools_fingerprint
from .event_projection import EventProjector
from .extensions import core_tools_for
from .tool_exposure import (
    ToolExposureManifest,
    build_tool_exposure_manifest,
    tool_exposure_fingerprints,
)
from .tool_semantic_router import ToolSemanticRouter
from .tools import STOP_RUN_KEY, SUSPEND_KEY, argument_validator_for, core_tools, stop_for_suspension, stop_run_payload
from .provider import build_wire_payload
from .request_budget import BudgetRejectedStream, RequestBudgetExceeded, inspect_request_budget

__all__ = ["CoreHarness", "CoreRunOutcome"]

EventSink = Callable[[HarnessEvent], Awaitable[None]]
InstructionsFor = Callable[[AgentToolContext, ExecutionPlan | None], str]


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
        routing_mode: str = "off",
        routing_strategy: str = "rules",
        semantic_router: ToolSemanticRouter | None = None,
        semantic_priority: str = "rules_first",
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
        self.routing_mode = routing_mode if routing_mode in {"off", "shadow", "routed"} else "off"
        self.routing_strategy = routing_strategy if routing_strategy in {"rules", "hybrid"} else "rules"
        self.semantic_router = semantic_router
        self.semantic_priority = semantic_priority if semantic_priority in {"rules_only", "rules_first", "decision_first"} else "rules_first"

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
        context, tools, exposure = await self._prepare_exposure(
            context, prompt or "", cancellation_token=cancellation_token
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
        new_messages = await run_agent_loop(
            [UserMessage(content=prompt)] if prompt else [],
            state,
            self._config(
                tools, reasoning_effort, on_event=on_event,
                exposure_context=context, exposure_state=exposure_state,
            ),
            cancellation_token,
            self._emit(face, on_event),
        )
        outcome = await self._finish(face, new_messages, on_event)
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
        journal = context.operation_journal
        if journal is None:
            raise AgentConflict("core 续跑需要 operation journal 与 checkpoint，没有账本就无从配平")
        checkpoint = load_checkpoint(journal, turn_id)
        if checkpoint is None:
            raise AgentConflict("这一回合没有 checkpoint，谈不上恢复")
        exposure: ToolExposureManifest | None = None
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
            candidate_tools = core_tools_for(self.registry, context, enabled=self.enabled_extensions)
            candidate_names = {tool.name for tool in candidate_tools}
            selected_names = set(exposure.selected_tool_names)
            if not selected_names or not selected_names <= candidate_names:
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
            if (
                declarations_fp != exposure.declarations_fingerprint
                or contract_fp != exposure.execution_contract_fingerprint
                or schema_bytes != exposure.schema_bytes
                or schema_tokens != exposure.schema_estimated_tokens
            ):
                raise AgentConflict("checkpoint tool exposure declaration or execution contract changed")
            fingerprint = tools_fingerprint(self.registry, context, tool_names=sorted(selected_names))
        else:
            # Pre-routing checkpoint: validate and resume with the legacy full visible
            # tool set. Never run the router while restoring an old paused batch.
            fingerprint = tools_fingerprint(self.registry, context)
        context, execution_plan, loop_guard, initial_mutations = await self._begin(
            context, planning_prompt, on_event
        )
        stable_snapshot = dict(context.context_snapshot)
        stable_snapshot.pop("resume_recovery_mode", None)
        stable_context = replace(context, context_snapshot=stable_snapshot)
        current_instructions_fingerprint = fingerprint_value(self._instructions(stable_context, None))
        current_policy_fingerprint = policy_fingerprint(policy_for_context(stable_context))
        current_config_fingerprint = str(
            stable_snapshot.get("resume_config_fingerprint") or stable_snapshot.get("config_fingerprint") or ""
        )
        plan = plan_resume(
            journal,
            checkpoint,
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
            runtime_state = {
                "discovery_calls": exposure.discovery_calls,
                "expansion_count": exposure.expansion_count,
                "pending_capability_requests": {},
            }
            context = self._attach_routing_metadata(
                context,
                exposure,
                candidate_names={tool.name for tool in candidate_tools},
                runtime_state=runtime_state,
            )
            tools = core_tools(self.registry, context, definitions=sorted(exposure.selected_tool_names))
        # 与 `run` 同一个锚点：续跑的耗时也要从工具投影之前算起。
        projector = self.projector_factory()
        if exposure is None:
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
        if exposure is not None:
            groups = self._settled_discovery_groups(
                plan.transcript,
                (*resumed.replayed, *executed_results),
                exposure.pending_capability_requests,
            )
            if set(groups) != set(exposure.pending_capability_requests):
                raise AgentConflict("checkpoint discovery requests do not match a settled request_tool_capabilities call")
            if groups:
                context, tools, exposure, added_names = self._expand_exposure(context, exposure, groups)
                if added_names:
                    declaration = SystemMessage(
                        content="",
                        tools_added=[
                            to_tool_declaration(tool) for tool in tools if tool.name in added_names
                        ],
                    )
                    face.history.append(declaration)
                    await emit(MessageStart(message=declaration))
                    await emit(MessageEnd(message=declaration))
        state = AgentContext(messages=list(face.history), tools=tools)
        exposure_state: dict[str, Any] = {"manifest": exposure, "tool_context": context}
        new_messages = await run_agent_loop_continue(
            state,
            self._config(
                tools, reasoning_effort, on_event=on_event,
                exposure_context=context, exposure_state=exposure_state,
            ),
            cancellation_token,
            self._emit(face, on_event),
        )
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

    def _tools(self, context: AgentToolContext, *, prompt: str | None = None) -> list[Any]:
        return core_tools_for(self.registry, context, enabled=self.enabled_extensions)

    async def _prepare_exposure(
        self, context: AgentToolContext, prompt: str, *, cancellation_token: Any = None
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest]:
        candidates = core_tools_for(self.registry, context, enabled=self.enabled_extensions)
        candidate_names = {tool.name for tool in candidates}
        candidate_definitions = [
            definition
            for definition in self.registry.visible_definitions(context)
            if definition.name in candidate_names
        ]
        persisted = context.context_snapshot.get("_agent_tool_exposure_manifest")
        previous: ToolExposureManifest | None = None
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
            decision = route_agent_tools(
                prompt,
                candidate_definitions,
                authorization_mode=context.authorization_mode,
                mode="off" if self.routing_mode == "off" else "routed",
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
                    semantic_phase_allowed = decision.phase == "read"
                    should_route = self.semantic_priority != "rules_only" and (
                        not priority_aware
                        or (
                            semantic_phase_allowed
                            and (self.semantic_priority == "decision_first" or not decision.profile_ids)
                        )
                    )
                    if should_route:
                        semantic_fallback = ""
                        try:
                            outcome = await self.semantic_router.route(
                                bound_author_intent_text(prompt),
                                author_phase=decision.phase,
                                cancellation_token=cancellation_token,
                            )
                            semantic_status = str(outcome.status or "failed")
                            semantic_profile_ids = tuple(outcome.profile_ids)
                            semantic_revision = str(outcome.backend_revision or "")
                            semantic_fallback = str(outcome.fallback_reason or "")
                        except asyncio.CancelledError:
                            raise
                        except Exception:
                            semantic_status = "failed"
                            semantic_fallback = "semantic_backend_failed"
                    else:
                        semantic_status = "skipped"
                        if self.semantic_priority == "rules_only":
                            semantic_fallback = "semantic_rules_only"
                        else:
                            semantic_fallback = (
                                "semantic_rules_matched"
                                if self.semantic_priority == "rules_first" and decision.profile_ids
                                else "semantic_phase_forbidden"
                            )
                decision = route_agent_tools(
                    prompt,
                    candidate_definitions,
                    authorization_mode=context.authorization_mode,
                    mode="off" if self.routing_mode == "off" else "routed",
                    semantic_profile_ids=semantic_profile_ids,
                    semantic_priority=(
                        "decision_first"
                        if self.semantic_priority == "decision_first"
                        and bool(getattr(self.semantic_router, "respects_semantic_priority", False))
                        else "supplement"
                    ),
                    semantic_status=semantic_status,
                    semantic_backend_revision=semantic_revision,
                    semantic_fallback_reason=semantic_fallback,
                    registered_definitions=self.registry.definitions(),
                    visible_tool_names=candidate_names,
                )
            proposed_names = candidate_names & set(decision.tool_names)
            selected_names = proposed_names if self.routing_mode == "routed" else candidate_names
            routing_mode = self.routing_mode
            exposure_version = 0
            request_sequence = 0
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
            if (
                declaration_fp != previous.declarations_fingerprint
                or contract_fp != previous.execution_contract_fingerprint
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
            )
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
            runtime_state=runtime_state,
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
        runtime_state: dict[str, Any],
    ) -> AgentToolContext:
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
        available_groups = {
            item.id
            for item in ROUTING_CAPABILITIES
            if item.tool_names and set(item.tool_names) <= candidate_names
        }
        eligible_groups = set(
            eligible_discovery_capability_ids(
                manifest.profile_ids,
                context_reader_slot=manifest.context_reader_slot,
            )
        ) & available_groups
        return replace(
            context,
            context_snapshot={
                **dict(context.context_snapshot),
                "tool_exposure_manifest": manifest.to_record(),
                "_tool_routing_capability_tools": capability_tools,
                "_tool_routing_candidate_names": sorted(candidate_names),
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
        for call_id, requested in pending.items():
            result = results.get(str(call_id))
            if result is None or result.is_error or result.tool_name != "request_tool_capabilities":
                continue
            if isinstance(requested, (list, tuple)):
                groups.update(str(group) for group in requested if isinstance(group, str))
        runtime_state["pending_capability_requests"] = {}
        next_context, next_tools, next_manifest, added_names = self._expand_exposure(context, manifest, groups)
        if added_names:
            exposure_state["tool_context"] = next_context
            exposure_state["manifest"] = next_manifest
            self._persist_exposure_manifest(next_context, next_manifest)
            return {"context": replace(completed.context, tools=next_tools)}
        exposure_state["tool_context"] = next_context
        exposure_state["manifest"] = next_manifest
        self._persist_exposure_manifest(next_context, next_manifest)
        return None

    def _expand_exposure(
        self,
        context: AgentToolContext,
        manifest: ToolExposureManifest,
        requested_groups: Sequence[str] | set[str],
    ) -> tuple[AgentToolContext, list[Any], ToolExposureManifest, set[str]]:
        """Add authorized declaration groups after a settled batch; never changes tool authority."""
        snapshot = context.context_snapshot
        eligible = set(snapshot.get("_tool_routing_eligible_groups") or ())
        candidate_names = set(snapshot.get("_tool_routing_candidate_names") or ())
        capability_tools = snapshot.get("_tool_routing_capability_tools")
        capability_tools = capability_tools if isinstance(capability_tools, Mapping) else {}
        selected_names = set(manifest.selected_tool_names)
        capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
        expanded_capabilities: set[str] = set()

        def include(capability_id: str) -> bool:
            if capability_id in expanded_capabilities:
                return True
            capability = capabilities.get(capability_id)
            if capability is None or capability_id not in eligible:
                return False
            group_names = {
                str(name) for name in capability_tools.get(capability_id, ())
                if isinstance(name, str) and name
            }
            if not group_names or not group_names <= candidate_names:
                return False
            for dependency in capability.requires:
                if not include(dependency):
                    return False
            expanded_capabilities.add(capability_id)
            return True

        for group in sorted(set(str(item) for item in requested_groups)):
            include(group)
        new_names = {
            name
            for capability_id in expanded_capabilities
            for name in capability_tools.get(capability_id, ())
            if isinstance(name, str)
        }
        added_names = new_names - selected_names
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
        next_tools = core_tools(self.registry, next_context, definitions=sorted(next_selected))
        definitions = [
            definition
            for definition in self.registry.visible_definitions(next_context)
            if definition.name in next_selected
        ]
        declaration_fp, contract_fp, schema_bytes, schema_tokens = tool_exposure_fingerprints(
            definitions=definitions,
            tool_specs=next_tools,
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
            discovery_calls=min(3, max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0))),
            expansion_count=min(2, max(manifest.expansion_count, expansion_count)),
        )
        runtime_state["expansion_count"] = next_manifest.expansion_count
        runtime_state["discovery_calls"] = next_manifest.discovery_calls
        next_context = replace(
            next_context,
            context_snapshot={
                **dict(next_context.context_snapshot),
                "tool_exposure_manifest": next_manifest.to_record(),
            },
        )
        return next_context, next_tools, next_manifest, added_names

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
        updated = replace(
            manifest,
            discovery_calls=min(3, max(manifest.discovery_calls, int(runtime_state.get("discovery_calls") or 0))),
            expansion_count=min(2, max(manifest.expansion_count, int(runtime_state.get("expansion_count") or 0))),
            pending_capability_requests=tuple(groups),
        )
        if updated != manifest:
            exposure_state["manifest"] = updated
            self._persist_exposure_manifest(context, updated)
    def _config(
        self,
        tools: list[Any],
        reasoning_effort: str,
        *,
        on_event: EventSink,
        exposure_context: AgentToolContext | None = None,
        exposure_state: dict[str, Any] | None = None,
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
                    if (
                        declaration_fp != manifest.declarations_fingerprint
                        or contract_fp != manifest.execution_contract_fingerprint
                        or schema_bytes != manifest.schema_bytes
                        or schema_tokens != manifest.schema_estimated_tokens
                    ):
                        raise RuntimeError("tool_exposure_conflict: declared tool schema or contract changed")
                    next_manifest = replace(manifest, request_sequence=manifest.request_sequence + 1)
                    self._persist_exposure_manifest(active_context, next_manifest)
                    exposure_state["manifest"] = next_manifest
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
        )
        if exposure_context is not None and exposure_state is not None:
            config.prepare_next_turn = lambda completed: self._prepare_next_routed_turn(completed, exposure_state)
        return config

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

    def _instructions(self, context: AgentToolContext, plan: ExecutionPlan | None) -> str:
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
