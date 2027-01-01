"""Prepare one claimed attempt against authoritative project and session state."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple, Sequence

from . import agent_plot_flow as plot_flow
from .agent_authorization import normalize_authorization_mode
from .agent_core.types import Model
from .agent_harness import context_budget_details, context_input_char_budget, context_retrieval_token_budget
from .agent_runtime.history import core_history_json
from .agent_runtime.runner import CoreHarness
from .agent_service_environment import RunEnvironment
from .agent_service_instructions import _layered_memory_chars, chapter_instructions, prepare_memory
from .agent_service_run_state import (
    _CHECKPOINT_FIELDS,
    AgentContextPreviewConflict,
    AgentEngineBlocked,
    _required_context_budget_gaps,
)
from .agent_store import AgentConflict, AgentStore
from .agent_store_util import operation_effect
from .agent_task_policy import ResolvedTaskPolicy
from .agent_tool_scope import resolve_turn_scope, scope_history_for_turn
from .agent_tools import AgentToolContext, AgentToolRegistry, ToolLoopGuard


class PreparedRun(NamedTuple):
    """The host passes a complete snapshot across the executor boundary."""

    session: dict[str, Any]
    attempt: dict[str, Any]
    history: list[Any]
    context: AgentToolContext
    registry: AgentToolRegistry
    harness: CoreHarness
    resume_prompt: str | None
    compression_restore_history: list[Any]


class AgentPreparationServiceMixin:
    def _prepare_turn_context(
        self,
        *,
        store: AgentStore,
        session: Mapping[str, Any],
        project_id: str,
        session_id: str,
        turn: dict[str, Any],
        context_window: int | None,
        max_output_tokens: int | None,
        char_budget: int,
    ) -> tuple[dict[str, Any], ResolvedTaskPolicy, dict[str, Any]]:
        turn_context = dict(turn.get("context") or {})
        if ("_intent_task" not in turn_context and not turn_context.get("_plot_phase")
                and not turn_context.get("recovery_continuation")):
            plot_flow.bind_plot_request(
                self,
                project_id,
                session_id,
                turn.get("chapter_id"),
                turn["prompt"],
                turn_context,
                None,
            )
            if turn_context.get("_plot_phase"):
                turn["context"] = dict(turn_context)
        # Legacy turns can predate input filtering. Only a scoped checkpoint can supply these.
        for field in _CHECKPOINT_FIELDS:
            turn_context.pop(field, None)
        recovery_binding = turn_context.get("recovery_continuation")
        if isinstance(recovery_binding, Mapping):
            source_context = recovery_binding.get("source_context")
            source_context = source_context if isinstance(source_context, Mapping) else {}
            source_snapshot = recovery_binding.get("source_snapshot")
            source_snapshot = source_snapshot if isinstance(source_snapshot, Mapping) else {}
            source_turn = dict(turn)
            source_turn["prompt"] = str(recovery_binding.get("source_prompt") or "")
            source_turn["context"] = dict(source_context)
            try:
                self._require_recovery_sources_unchanged(
                    project_id,
                    session_id,
                    source_turn=source_turn,
                    source_prompt=str(recovery_binding.get("source_prompt") or ""),
                    source_context=source_context,
                    config=recovery_binding.get("source_config")
                    if isinstance(recovery_binding.get("source_config"), Mapping)
                    else {},
                    expected=source_snapshot,
                    store=store,
                )
            except AgentContextPreviewConflict as exc:
                raise AgentEngineBlocked(exc.code, str(exc)) from exc
        preparation_id = str(turn_context.get("context_preparation_id") or "")
        legacy_policy = not any(
            key in turn_context for key in ("context_version", "knowledge_mode", "resolved_knowledge_mode")
        )
        stored_policy_fingerprint = str(turn_context.get("policy_fingerprint") or "")
        workflow = str(turn_context.get("workflow") or "").strip()
        try:
            turn_context, task_policy = self._context_with_task_policy(
                store.story_store,
                session,
                turn_context,
                workflow=workflow,
                target={
                    "chapter_id": turn.get("chapter_id") or turn_context.get("chapter_id"),
                    "target_chapter_id": turn_context.get("target_chapter_id"),
                },
                legacy=legacy_policy,
            )
        except AgentContextPreviewConflict as exc:
            raise AgentEngineBlocked(exc.code, str(exc)) from exc
        if stored_policy_fingerprint and stored_policy_fingerprint != task_policy.policy_fingerprint:
            raise AgentEngineBlocked(
                "context_stale",
                "the selected target or knowledge policy changed while this turn was queued; review and submit again",
            )
        turn_context["workflow"] = workflow
        fingerprint = str(turn_context.get("context_fingerprint") or "")
        if bool(preparation_id) != bool(fingerprint):
            raise AgentEngineBlocked(
                "context_preview_required",
                "the queued turn has an incomplete context preparation binding",
            )
        if preparation_id:
            prepared_snapshot = turn_context.get("prepared_context_snapshot")
            if isinstance(prepared_snapshot, Mapping):
                try:
                    if (
                        str(prepared_snapshot.get("project_id") or "") != str(project_id)
                        or str(prepared_snapshot.get("session_id") or "") != str(session_id)
                        or str(prepared_snapshot.get("preparation_id") or "") != preparation_id
                        or str(prepared_snapshot.get("fingerprint") or "") != fingerprint
                    ):
                        raise AgentContextPreviewConflict(
                            "context_preview_stale", "the queued context snapshot binding is invalid"
                        )
                    prepared_context_bundle = prepared_snapshot.get("bundle")
                    dependencies = prepared_snapshot.get("dependencies")
                    if not isinstance(prepared_context_bundle, Mapping) or not isinstance(
                        dependencies, Mapping
                    ):
                        raise AgentContextPreviewConflict(
                            "context_preview_stale", "the queued context snapshot is invalid"
                        )
                    self._assert_context_dependencies_current(
                        project_id,
                        session_id,
                        store.story_store,
                        self.notes_root_provider(project_id),
                        turn_context,
                        prepared_context_bundle,
                        dependencies,
                    )
                    prepared_context_bundle = dict(prepared_context_bundle)
                except AgentContextPreviewConflict as exc:
                    raise AgentEngineBlocked(exc.code, str(exc)) from exc
            else:
                try:
                    prepared_context_bundle = self.validate_context_preparation(
                        project_id,
                        session_id=session_id,
                        context=turn_context,
                        preparation_id=preparation_id,
                        fingerprint=fingerprint,
                        context_window=context_window,
                        max_output_tokens=max_output_tokens,
                        store=store,
                    )
                except AgentContextPreviewConflict as exc:
                    raise AgentEngineBlocked(exc.code, str(exc)) from exc
        else:
            recovery_source_snapshot = (
                recovery_binding.get("source_snapshot") if isinstance(recovery_binding, Mapping) else None
            )
            recovery_sources_are_bound = (
                isinstance(recovery_source_snapshot, Mapping)
                and str(recovery_source_snapshot.get("availability") or "") == "captured"
            )
            if not recovery_sources_are_bound and (
                task_policy.requires_context
                or bool(turn_context.get("source_ids"))
                or bool(turn_context.get("excluded_source_ids"))
                or bool(turn_context.get("selection"))
                or bool(turn_context.get("editor_selection"))
            ):
                raise AgentEngineBlocked(
                    "context_preview_required",
                    "selected or required context must be previewed before execution",
                )
            frozen_memory = turn_context.get("agent_memory_snapshot")
            if not isinstance(frozen_memory, Mapping):
                frozen_memory = self._agent_memory_snapshot_for(
                    project_id,
                    store.story_store,
                    turn_context,
                    query=str(turn.get("prompt") or ""),
                )
            char_budget = max(2_000, char_budget - _layered_memory_chars(frozen_memory))
            prepared_context_bundle = self._ordinary_context_bundle(
                turn_context,
                frozen_memory,
                context_char_budget=char_budget,
                context_token_budget=context_retrieval_token_budget(
                    context_window, max_output_tokens=max_output_tokens
                ),
            )
        if _required_context_budget_gaps(prepared_context_bundle):
            raise AgentEngineBlocked(
                "context_required_budget",
                "required context does not fit the current budget; refresh the context or narrow the required source",
            )
        prepared_context_bundle["policy_fingerprint"] = task_policy.policy_fingerprint
        prepared_context_bundle["context_version"] = task_policy.context_version
        return turn_context, task_policy, prepared_context_bundle

    def _prepare_scoped_history(
        self,
        *,
        store: AgentStore,
        session_id: str,
        turn_id: str,
        project_id: str,
        attempt_id: str,
        run_id: str,
        session: Mapping[str, Any],
        turn: Mapping[str, Any],
        attempt: Mapping[str, Any],
        interactions: Sequence[Mapping[str, Any]],
        turn_context: Mapping[str, Any],
        task_policy: ResolvedTaskPolicy,
        resume_prompt: str | None,
    ):
        self._require_core_engine(store, session_id)
        self._materialize_legacy_checkpoint(store, session_id, turn_id, attempt, turn)
        self._require_approved_batch_is_resumable(store, turn_id, interactions)
        # 历史是中立 JSON（envelope、checkpoint，或上一次落库的 `result_history`）。
        # 挂起的审批不在这条历史里 —— 续跑走 P08#2 那份 checkpoint 与 durable interaction。
        history = self._core_history_payload(store, session_id, attempt, turn, session)
        # §6 K06：上一回合按更宽的一档读进来的东西，不许因为"它已经在历史里"就跟着进本轮 POV 输入。
        # 这条判在宿主这一层，不下进 core 的通用循环（§5.2 "业务范围与预算留在宿主"）。
        # 注意这一带的 `store` 是 AgentStore（会话/回合/事件），范围判定要的是故事库。
        story_store = store.story_store
        turn_scope = resolve_turn_scope(story_store, dict(turn.get("context") or {}))
        request_options = turn_context.get("agent_request_options")
        selected_skill_refs = (
            request_options.get("skills", []) if isinstance(request_options, Mapping) else []
        )
        try:
            selected_skill_material = self._resolve_selected_skill_material(
                project_id,
                session_id,
                context=turn_context,
                selections=selected_skill_refs if isinstance(selected_skill_refs, list) else [],
                store=store,
            )
        except AgentConflict as exc:
            raise AgentEngineBlocked("agent_skill_unavailable", str(exc)) from exc
        history, history_scope_actions = scope_history_for_turn(
            story_store,
            history,
            purpose_applied=turn_scope["purpose_applied"],
            viewer_entity_id=turn_scope["viewer_entity_id"] or None,
            story_position_id=turn_scope["story_position_id"] or None,
            reader_position_id=turn_scope["reader_position_id"] or None,
            scope=turn_scope["scope"],
            chapter_id=turn_context.get("chapter_id") or turn.get("chapter_id"),
            notes_root=str(Path(self.notes_root_provider(project_id)).resolve()),
            workspace_root=str(Path(self.workspace_root_provider(project_id)).resolve()),
            context=turn_context,
            workflow_context=AgentToolContext(
                project_id=project_id, session_id=session_id, turn_id=turn_id, attempt_id=attempt_id,
                run_id=run_id, store=story_store, notes_root=Path(self.notes_root_provider(project_id)),
                context_snapshot=turn_context,
            ) if (turn_context.get("_workflow_context_version") == 1
                  and not (session.get("context") or {}).get("custom_agent_id")) else None,
        )
        history, compressed_context_snapshot, compression_restore_history = (
            self._context_history_after_checkpoint(
                store,
                session_id,
                history,
                turn_scope,
                task_policy_fingerprint=(
                    task_policy.policy_fingerprint if task_policy.context_version >= 2 else ""
                ),
            )
        )
        if history_scope_actions:
            store.append_event(
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="history_scope",
                status="withheld"
                if any(item["kind"] == "history_withheld" for item in history_scope_actions)
                else "reported",
                payload={"scope": turn_scope, "actions": history_scope_actions},
            )
        answered = {
            str(item.get("tool_call_id")): dict(item.get("decision") or {})
            for item in interactions
            if item.get("status") == "resolved" and str(item.get("kind") or "") == "question"
        }
        if answered and not self._core_resume_ready(store, turn_id):
            # Only a checkpoint-less legacy turn needs the fallback prompt. A
            # current checkpoint resumes its original tool batch, with each
            # durable answer paired as a ToolResult instead of being injected
            # a second time into planning instructions.
            resume_prompt = self._question_resume_prompt(
                str(turn.get("prompt") or ""), interactions, answered
            )
            if resume_prompt is not None:
                history = []
        return (
            history,
            turn_scope,
            selected_skill_material,
            compressed_context_snapshot,
            compression_restore_history,
            resume_prompt,
        )

    def _prepare_claimed_run(
        self,
        *,
        attempt_id,
        claimed,
        lease_token,
        model,
        project_id,
        provider,
        resume_prompt,
        run_id,
        session_id,
        store,
        token,
        turn,
        turn_id,
        budget_guard,
        budget_ledger,
        parent_remaining_budget,
    ) -> PreparedRun:
        """Validate bindings before constructing tools and dispatch adapters."""
        session = store.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        attempt = store.get_attempt(attempt_id) or claimed
        interactions = store.list_interactions(turn_id)
        config = attempt.get("config") or {}
        context_window = int(config.get("context_window") or 0) or None
        max_output_tokens = int(config.get("max_output_tokens") or 0) or None
        budget_provider = str(config.get("provider") or provider or "")
        budget_model = str(config.get("model") or model or "")
        budget_policy_options = config.get("context_policy_options")
        budget_policy_options = budget_policy_options if isinstance(budget_policy_options, Mapping) else {}
        context_budget = context_budget_details(
            context_window,
            max_output_tokens=max_output_tokens,
            provider=budget_provider,
            model=budget_model,
            context_policy_options=budget_policy_options,
        )
        request_output_tokens = int(context_budget["effective_output_tokens"] or 0) or None
        if request_output_tokens is not None and max_output_tokens is not None:
            request_output_tokens = min(request_output_tokens, max_output_tokens)
        char_budget = context_input_char_budget(
            context_window,
            max_output_tokens=max_output_tokens,
            provider=budget_provider,
            model=budget_model,
            context_policy_options=budget_policy_options,
        )

        turn_context, task_policy, prepared_context_bundle = self._prepare_turn_context(
            store=store,
            session=session,
            project_id=project_id,
            session_id=session_id,
            turn=turn,
            context_window=context_window,
            max_output_tokens=max_output_tokens,
            char_budget=char_budget,
        )
        (
            history,
            turn_scope,
            selected_skill_material,
            compressed_context_snapshot,
            compression_restore_history,
            resume_prompt,
        ) = self._prepare_scoped_history(
            store=store,
            session_id=session_id,
            turn_id=turn_id,
            project_id=project_id,
            attempt_id=attempt_id,
            run_id=run_id,
            session=session,
            turn=turn,
            attempt=attempt,
            interactions=interactions,
            turn_context=turn_context,
            task_policy=task_policy,
            resume_prompt=resume_prompt,
        )
        # A rejected submission, a lost lease or a failed skill binding must
        # never start a guide. Resume with exactly the original instructions.
        request = turn_context.get("_creation_request")
        if request and "_creation_guidance" not in turn_context and not resume_prompt:
            from .story_creation_guidance import follow_creation_request
            request = follow_creation_request(store.story_store, session_id, turn_id, turn_context) or request
        if request and request.get("action") != "lookup" and "_creation_guidance" not in turn_context:
            from .story_creation_guidance import settle_creation_request
            if token.cancelled or not store.is_attempt_lease_valid(
                attempt_id, worker_id=self.worker_id, lease_token=lease_token,
            ):
                raise AgentConflict("引导请求已取消或失效。")
            guidance = settle_creation_request(
                store.story_store, Path(self.notes_root_provider(project_id)), session_id,
                turn_id, request,
            )
            current = store.get_turn(turn_id)
            frozen = {**current["context"], "_creation_request": request, "_creation_guidance": guidance}
            store.update_turn(turn_id, attempt_id=attempt_id, worker_id=self.worker_id,
                              lease_token=lease_token, context=frozen)
            turn["context"] = frozen
            turn_context["_creation_request"] = request
            turn_context["_creation_guidance"] = guidance
        memory_snapshot = prepare_memory(
            store=store,
            project_id=project_id,
            session_id=session_id,
            attempt_id=attempt_id,
            turn_id=turn_id,
            run_id=run_id,
            turn_context=turn_context,
            turn_scope=turn_scope,
            prepared_context_bundle=prepared_context_bundle,
            tool_routing_mode=self.tool_routing_mode,
        )
        session_summary = store.get_session_summary(
            session_id,
            scope_fingerprint=task_policy.policy_fingerprint,
        )
        session_summary_snapshot = {
            "agent_session_summary": str((session_summary or {}).get("summary") or ""),
            "agent_session_summary_scope_fingerprint": task_policy.policy_fingerprint,
        }
        target_chapter_id, instruction_fields = chapter_instructions(
            store,
            turn,
            turn_context,
            prepared_context_bundle,
        )
        if turn_context.get("_plot_phase"):
            if turn_context.get("_plot_range"):
                from .agent_plot_range import begin_range
                begin_range(self, project_id, session_id, turn_id, turn_context)
            turn_context["chapter_id"] = target_chapter_id
            turn_context["_plot_query"] = plot_flow.author_query(turn, interactions)
            plot_flow.prepare_plot(self, project_id, session_id, turn_context)
            if turn_context["_plot_phase"] in plot_flow.DRAFT_PHASES:
                instruction_fields.pop("chapter_scene_beats_prompt", None)
                instruction_fields["_frozen_instruction_prompts"]["chapter_scene_beats_prompt"] = ""
                compression_restore_history = [*compression_restore_history, *history]
                history = []
                compressed_context_snapshot = {}
                session_summary_snapshot = {}

        context = AgentToolContext(
            project_id=project_id,
            session_id=session_id,
            turn_id=turn_id,
            run_id=run_id,
            attempt_id=attempt_id,
            store=store.story_store,
            notes_root=Path(self.notes_root_provider(project_id)).resolve(),
            agent_store=store,
            workspace_root=Path(self.workspace_root_provider(project_id)).resolve(),
            model_provider=str((attempt.get("config") or {}).get("provider") or provider or ""),
            model_id=str((attempt.get("config") or {}).get("model") or model or ""),
            context_snapshot={
                **turn_context,
                "chapter_id": turn.get("chapter_id") or (turn.get("context") or {}).get("chapter_id"),
                **instruction_fields,
                "context_window": context_window,
                "context_window_source": str(config.get("context_window_source") or "unknown"),
                "max_output_tokens": max_output_tokens,
                "resume_config_fingerprint": self._resume_config_fingerprint(config),
                "context_char_budget": context_input_char_budget(
                    context_window,
                    max_output_tokens=max_output_tokens,
                ),
                "context_token_budget": int(prepared_context_bundle.get("context_token_budget") or 0),
                "prepared_context_bundle": prepared_context_bundle,
                "required_context_model_input": (
                    str(prepared_context_bundle.get("model_input") or "")
                    if task_policy.requires_context
                    else ""
                ),
                "required_context_model_input_fingerprint": str(
                    prepared_context_bundle.get("model_input_fingerprint") or ""
                )
                if task_policy.requires_context
                else "",
                "required_context_preparation_id": str(
                    prepared_context_bundle.get("agent_preparation_id")
                    or prepared_context_bundle.get("preparation_id")
                    or ""
                )
                if task_policy.requires_context
                else "",
                **context_budget,
                **memory_snapshot,
                **session_summary_snapshot,
                **compressed_context_snapshot,
                "selected_skill_material": selected_skill_material,
                "completed_mutations": sum(
                    1
                    for operation in store.list_operations(turn_id)
                    if operation_effect(operation) == "applied"
                ),
                "resume_recovery_mode": "question_answer" if resume_prompt else "",
            },
            # 2026-11-27：**session 优先**。`attempt.config.authorization_mode` 是
            # 提交那一刻的快照，而授权模式是「这一刻的许可」—— 作者在对话中改了，
            # 当前回合就该立刻按新模式判定。以前 attempt 优先，于是「改了不生效」。
            # attempt 那份只作兜底（老数据里可能有，新数据不再写）。
            authorization_mode=normalize_authorization_mode(
                session.get("authorization_mode") or (attempt.get("config") or {}).get("authorization_mode")
            ),
            is_cancelled=lambda: token.cancelled,
            worker_id=self.worker_id,
            lease_token=lease_token,
            lease_is_valid=lambda: store.is_attempt_lease_valid(
                attempt_id,
                worker_id=self.worker_id,
                lease_token=lease_token,
            ),
            approved_interactions={
                str(item.get("tool_call_id")): item
                for item in interactions
                if item.get("status") == "resolved"
                and item.get("kind") == "approval"
                and isinstance(item.get("decision"), Mapping)
                and item["decision"].get("approved") is True
            },
            # Python core 没有框架的 deferred-tool 通道：「作者拒过」这件事必须自己带，
            # 否则第二遍网关会把拒绝当成没问过，再弹一张一模一样的卡。
            # 只算 approval 那一类 —— 回答过的问题不是拒绝。
            declined_interactions={
                str(item.get("tool_call_id")): dict(item.get("decision") or {})
                for item in interactions
                if item.get("status") == "resolved"
                and str(item.get("kind") or "") == "approval"
                and isinstance(item.get("decision"), Mapping)
                and item["decision"].get("approved") is False
            },
            operation_journal=store,
            loop_guard=ToolLoopGuard(),
        )
        environment = RunEnvironment.load(store, session, context)
        context, history, registry = environment.scope_tools(context, history, self.registry_factory)
        semantic_router, routing_strategy, semantic_priority, routing_mode = self._semantic_router_for_run(
            project_id=project_id
        )
        # AC32：语义路由的模型派发与普通请求共用根 typed 账；没有 guard 时路由器照旧
        # 只吃自己的包内 DecisionBudget。
        if semantic_router is not None and hasattr(semantic_router, "bind_budget_guard"):
            semantic_router.bind_budget_guard(budget_guard)

        async def persist_runtime_tool_batch(assistant_message, tool_results) -> None:
            if not tool_results:
                return
            store.append_runtime_tool_batch(
                attempt_id,
                core_history_json([assistant_message, *tool_results]),
                worker_id=self.worker_id,
                lease_token=lease_token,
            )

        team_snapshot = environment.team_snapshot(store, session_id, context)
        context = replace(
            context,
            context_snapshot=team_snapshot,
            child_delegator=self._child_delegator_for_run(
                project_id=project_id,
                session_id=session_id,
                store=store,
                context=context,
                registry=registry,
                settings=dict(attempt.get("config") or {}),
                provider=provider,
                budget_ledger=budget_ledger,
                parent_remaining_budget=parent_remaining_budget,
            ),
        )
        endpoint = environment.endpoint(
            self,
            store=store,
            attempt=attempt,
            project_id=project_id,
            session_id=session_id,
            provider=provider,
            model=model,
            context_window=context_window,
            request_output_tokens=request_output_tokens,
        )
        registry, context = environment.filter_extensions(registry, context)
        if turn_context.get("_plot_phase"):
            context = plot_flow.bind_handoff(context)
            plot_flow.verify_request_scope(context)
        projector_attempt_config = dict(endpoint.settings)
        projector_attempt_config["provider"] = endpoint.provider
        projector_attempt_config["model"] = endpoint.model
        if endpoint.context_window is not None:
            projector_attempt_config["context_window"] = endpoint.context_window
            context = replace(context, model_context_window=endpoint.context_window)
        runtime_context_projector = self._runtime_context_projector(
            project_id=project_id,
            session_id=session_id,
            turn_id=turn_id,
            attempt_id=attempt_id,
            lease_token=lease_token,
            store=store,
            context=context,
            base_history=history,
            restore_history=compression_restore_history,
            turn_scope=turn_scope,
            task_policy_fingerprint=(
                task_policy.policy_fingerprint if task_policy.context_version >= 2 else ""
            ),
            attempt_config=projector_attempt_config,
        )

        # The public service module is also the host's harness injection point.
        from .agent_service import CoreHarness as harness_factory

        harness = harness_factory(
            registry,
            session_tool_cache=self._session_tool_cache,
            stream_fn=self._budgeted_stream_fn(
                plot_flow.checked_stream(self, context, endpoint.stream_fn),
                # 父自身（含重试/恢复）的每一次真实请求都从根余额里预留；额度用尽时明确失败，
                # 而不是刷一次免费收尾调用。
                budget_guard,
            ),
            # 授权措辞、记忆块、Skill 索引只有 `agent_harness.instructions_for` 这一份实现，
            # core 引擎用它而不是再写一套 —— 换引擎不许换指令。
            instructions_for=endpoint.instructions,
            # 适配器使用上下文预算算出的输出额度，而不是把整个窗口剩余量当作生成目标。
            model=Model(
                id=str(endpoint.model or endpoint.settings.get("model") or ""),
                provider=str(endpoint.provider or endpoint.settings.get("provider") or ""),
                context_window=endpoint.context_window,
                max_output_tokens=endpoint.output_tokens,
            ),
            # 轮数上限跟着引擎换了个落点，但没消失：旧引擎是 `UsageLimits(request=48)`，
            # core 是 `AgentLoopConfig.max_turns`。不递进去就是无界循环（`max_turns` 默认 None）。
            max_turns=endpoint.max_turns,
            routing_mode=routing_mode,
            routing_strategy=routing_strategy,
            semantic_router=semantic_router,
            semantic_priority=semantic_priority,
            on_tool_batch_complete=persist_runtime_tool_batch,
            context_projector=runtime_context_projector,
            run_deadline_seconds=endpoint.deadline_seconds,
        )
        return PreparedRun(
            session, attempt, history, context, registry, harness, resume_prompt, compression_restore_history
        )
