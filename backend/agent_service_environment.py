"""Resolve agent identity, tool visibility, team settings and provider overrides."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Sequence

from .agent_authorization import decide_tool_authorization, normalize_authorization_mode
from .agent_harness import instructions_for
from .agent_runtime.provider import OpenAICompatStreamFn
from .agent_service_run_state import (
    CoreRunFailed,
)
from .agent_store import AgentStore
from .agent_tools import AgentToolContext, AgentToolRegistry
from .ai import agent_wire_headers


@dataclass(frozen=True)
class RunEndpoint:
    instructions: Callable[..., str]
    settings: dict[str, Any]
    provider: str
    model: str
    context_window: int | None
    output_tokens: int | None
    max_turns: int
    deadline_seconds: float | None
    stream_fn: Any


def _visible_tools(registry: AgentToolRegistry, context: AgentToolContext) -> frozenset[str]:
    return frozenset(
        definition.name
        for definition in registry.definitions()
        if definition.model_visible
        or (
            definition.name == "run_bash"
            and decide_tool_authorization(definition, context.authorization_mode).allowed
            and normalize_authorization_mode(context.authorization_mode) == "full"
        )
    )


@dataclass(frozen=True)
class RunEnvironment:
    custom_agent_id: str
    active_env: Any
    record: dict[str, Any] | None
    extensions: dict[str, Any] | None

    @classmethod
    def load(cls, store: AgentStore, session: Mapping[str, Any], context: AgentToolContext) -> RunEnvironment:
        from .agent_environment import DEFAULT_AGENT_ENV_ID, AgentEnvironment

        session_ctx = session.get("context") if isinstance(session, Mapping) else None
        custom_agent_id = (
            str(session_ctx.get("custom_agent_id") or "").strip() if isinstance(session_ctx, Mapping) else ""
        )
        ext_policy: dict[str, Any] | None = None
        active_env: Any = None
        active_agent_record: dict[str, Any] | None = None
        if custom_agent_id and custom_agent_id != DEFAULT_AGENT_ENV_ID:
            from .agent_simulations import get_story_custom_agent

            custom_agent = get_story_custom_agent(store.story_store, custom_agent_id)
            if custom_agent is None or custom_agent.get("enabled") is False:
                # Falling back to the default agent could drop a custom tool
                # allowlist or an approval ceiling the author selected.
                raise CoreRunFailed(
                    "custom_agent_unavailable", "本工作区找不到指定智能体，或该智能体已停用。"
                )
            active_env = AgentEnvironment(context.notes_root, custom_agent_id)
            active_env.ensure_initialized(custom_agent)
            active_agent_record = dict(custom_agent)
            ext_policy = active_env.read_extensions(workspace_root=context.workspace_root)
        else:
            raw_notes_root = getattr(context, "notes_root", None)
            if raw_notes_root:
                default_env = AgentEnvironment(Path(raw_notes_root), DEFAULT_AGENT_ENV_ID)
                if (
                    default_env.extensions_path.is_file()
                    or default_env.profile_path.is_file()
                    or default_env.soul_path.is_file()
                    or default_env.facts_path.is_file()
                ):
                    active_env = default_env
                    if default_env.extensions_path.is_file():
                        ext_policy = default_env.read_extensions()
                    active_agent_record = default_env.read_profile()
        return cls(custom_agent_id, active_env, active_agent_record, ext_policy)

    def scope_tools(
        self, context: AgentToolContext, history: list[Any], registry_factory: Callable[[], AgentToolRegistry]
    ):
        from .agent_environment import apply_history_window, filter_visible_tools_for_agent

        active_agent_record, active_env, custom_agent_id = self.record, self.active_env, self.custom_agent_id
        # Apply custom-agent authorization mode BEFORE computing visible tools or child_delegator.
        # A custom/imported agent may only narrow (or match) the session authorization mode —
        # never silently escalate an "ask"/"auto" session up to "full" (which unlocks run_bash).
        if active_env is not None and active_agent_record is not None:
            agent_approval = str(active_agent_record.get("approval_mode") or "inherit").strip().lower()
            if agent_approval in {"ask", "auto", "full"}:
                mode_rank = {"ask": 0, "auto": 1, "full": 2}
                session_mode = normalize_authorization_mode(context.authorization_mode)
                effective_mode = (
                    agent_approval
                    if mode_rank[agent_approval] <= mode_rank.get(session_mode, 0)
                    else session_mode
                )
                context = replace(
                    context,
                    authorization_mode=effective_mode,
                    authorization_mode_ceiling=agent_approval,
                )
        is_default_active_agent = bool(
            active_agent_record is None or active_agent_record.get("is_default") or not custom_agent_id
        )
        registry = registry_factory()
        visible_tool_names = _visible_tools(registry, context)
        allowed_tool_names: frozenset[str] | None = None
        if active_agent_record is not None and not is_default_active_agent:
            raw_allowed_tools = active_agent_record.get("allowed_tools")
            if isinstance(raw_allowed_tools, Sequence) and not isinstance(raw_allowed_tools, (str, bytes)):
                if any(str(item).strip() for item in raw_allowed_tools):
                    visible_tool_names = filter_visible_tools_for_agent(
                        visible_tool_names,
                        raw_allowed_tools,
                        is_default=False,
                    )
                    allowed_tool_names = visible_tool_names
            raw_ctx_policy = active_agent_record.get("context_policy")
            if isinstance(raw_ctx_policy, Mapping) and raw_ctx_policy.get("history_window") is not None:
                try:
                    window_limit = max(4, min(80, int(raw_ctx_policy.get("history_window") or 0)))
                except (TypeError, ValueError):
                    window_limit = 0
                if window_limit > 0:
                    history = apply_history_window(history, window_limit)
        context = replace(
            context,
            available_tool_names=visible_tool_names,
            allowed_tool_names=allowed_tool_names,
        )
        return context, history, registry

    def team_snapshot(self, store: AgentStore, session_id: str, context: AgentToolContext) -> dict[str, Any]:
        active_agent_record, active_env, custom_agent_id = self.record, self.active_env, self.custom_agent_id
        from .licensing_gate import capability_denied

        team_session = store.get_session(session_id) or {}
        team_snapshot = dict(context.context_snapshot or {})
        # Rebuild these from the current project even for previously queued
        # turns and legacy session defaults.
        for key in (
            "_custom_agent_id",
            "_agent_env_root",
            "_agent_memory_write_mode",
            "_custom_agent_verifier_id",
            "_available_custom_agents",
            "_defined_subagents",
            "_declined_subagents",
            "principal",
        ):
            team_snapshot.pop(key, None)
        team_snapshot["_team_collaboration_enabled"] = bool(
            team_session.get("team_collaboration_enabled", False)
        )
        team_snapshot["_team_collaboration_source"] = str(
            team_session.get("team_collaboration_source") or "none"
        )
        team_snapshot["_team_collaboration_licensed"] = not capability_denied("agent.child_runs")
        if team_snapshot["_team_collaboration_licensed"]:
            declined = set()
            try:
                from .agent_creative_team import declined_invitees, eligible_expert, explicit_agent_ids
                from .agent_environment import AgentEnvironment
                from .agent_experts import EXPERT_LABELS
                from .agent_simulations import list_story_custom_agents

                _raw_agents = list_story_custom_agents(store.story_store)
                declined = declined_invitees(store, context, _raw_agents)
                invited = explicit_agent_ids(store, context, _raw_agents)
            except Exception:  # noqa: BLE001 - 模拟库未初始化时不阻断主回合
                _raw_agents = []
            preferences = team_snapshot.get("creative_team") or {}
            excluded = set(preferences.get("exclude_agent_ids") or ())
            excluded.update(key for kind, key in declined if kind == "agent")
            omitted = {key for kind, key in declined if kind == "session"}
            if omitted:
                team_snapshot["_declined_subagents"] = sorted(omitted)
            _available_agents: list[dict[str, Any]] = []
            shared_skills = None
            for _ag in _raw_agents:
                if not isinstance(_ag, Mapping):
                    continue
                _aid = str(_ag.get("agent_id") or "").strip()
                if not _aid or not eligible_expert(_ag, custom_agent_id, excluded):
                    continue
                if _ag.get("auto_participate") is False and _aid not in invited:
                    continue
                specialties = [tag[:48] for tag in (_ag.get("specialties") or [])[:16] if isinstance(tag, str)]
                candidate = AgentEnvironment(context.notes_root, _aid)
                if candidate.extensions_path.is_file():
                    if shared_skills is None:
                        shared_skills = candidate.list_shared_skills()
                    pinned = candidate.read_extensions(
                        catalog=shared_skills, workspace_root=context.workspace_root,
                    )["expert_skills"]
                    specialties = list(dict.fromkeys([*(EXPERT_LABELS[n] for n in pinned), *specialties]))[:16]
                _raw_persona = str(_ag.get("persona_prompt") or _ag.get("soul_md") or "")
                _summary = next(
                    (line.strip() for line in _raw_persona.splitlines() if line.strip()),
                    "",
                )[:100]
                _available_agents.append(
                    {
                        "agent_id": _aid[:120],
                        "name": str(_ag.get("name") or _aid).strip()[:80],
                        "role_kind": str(_ag.get("role_kind") or "").strip()[:60],
                        "specialties": specialties,
                        "summary": _summary,
                    }
                )
                if len(_available_agents) >= 16:
                    break
            if _available_agents:
                team_snapshot["_available_custom_agents"] = _available_agents
            if hasattr(store, "list_session_subagent_definitions"):
                try:
                    _raw_defined = store.list_session_subagent_definitions(session_id)
                except Exception:  # noqa: BLE001 - 会话自定义定义读取失败不阻断主回合
                    _raw_defined = []
                _defined_subagents: list[dict[str, Any]] = []
                for _sd in _raw_defined:
                    if not isinstance(_sd, Mapping):
                        continue
                    _sname = str(_sd.get("name") or "").strip()[:64]
                    if not _sname or _sname in omitted:
                        continue
                    _defined_subagents.append(
                        {
                            "name": _sname,
                            "description": str(_sd.get("description") or "").strip()[:240],
                            "profile": str(_sd.get("profile") or "").strip()[:64],
                            "model_tier": str(_sd.get("model_tier") or "inherit").strip()[:16],
                            "tools": [
                                str(_t).strip()[:80] for _t in (_sd.get("tools") or ()) if str(_t).strip()
                            ][:24],
                        }
                    )
                    if len(_defined_subagents) >= 16:
                        break
                if _defined_subagents:
                    team_snapshot["_defined_subagents"] = _defined_subagents
        if active_env is not None and active_agent_record is not None:
            from .agent_environment import normalize_context_policy as _norm_agent_ctx_policy

            _agent_ctx_policy = _norm_agent_ctx_policy(active_agent_record.get("context_policy"))
            if custom_agent_id:
                team_snapshot["_custom_agent_id"] = custom_agent_id
                team_snapshot["_agent_memory_write_mode"] = _agent_ctx_policy["memory_write_mode"]
                _verifier_id = str(active_agent_record.get("verifier_id") or "").strip()
                if _verifier_id:
                    team_snapshot["_custom_agent_verifier_id"] = _verifier_id
            elif _agent_ctx_policy.get("memory_write_mode") == "read_only":
                team_snapshot["_agent_memory_write_mode"] = "read_only"
        return team_snapshot

    def filter_extensions(self, registry: AgentToolRegistry, context: AgentToolContext):
        active_env, ext_policy = self.active_env, self.extensions
        if ext_policy is not None and active_env is not None:
            next_snapshot = (
                dict(context.context_snapshot) if isinstance(context.context_snapshot, Mapping) else {}
            )
            next_snapshot["_agent_skills_mode"] = ext_policy["skills_mode"]
            next_snapshot["_agent_enabled_skills"] = list(ext_policy["enabled_skills"])
            next_snapshot["_agent_disabled_skills"] = list(ext_policy["disabled_skills"])
            # A manually selected pinned method is already present in the immutable
            # persona prefix. Keep the explicit selection without a second copy.
            selected = next_snapshot.get("selected_skill_material")
            pinned = ext_policy.get("expert_skills")
            if pinned and isinstance(selected, list):
                next_snapshot["selected_skill_material"] = [
                    dict(item, content="本轮已选用上方固定的同名专家方法。")
                    if isinstance(item, Mapping) and item.get("name") in pinned else item
                    for item in selected
                ]
            kept_defs = []
            dropped_plugin_tool = False
            for definition in registry.definitions():
                binding = getattr(definition, "binding_metadata", None)
                plugin_id = (
                    str(binding.get("plugin_id") or "").strip() if isinstance(binding, Mapping) else ""
                )
                if (
                    definition.category == "plugin"
                    and plugin_id
                    and not active_env.is_plugin_enabled(
                        plugin_id,
                        global_enabled=True,
                        policy=ext_policy,
                    )
                ):
                    dropped_plugin_tool = True
                    continue
                kept_defs.append(definition)
            if dropped_plugin_tool:
                registry = AgentToolRegistry(kept_defs)
                filtered_visible = _visible_tools(registry, context)
                if context.allowed_tool_names is not None:
                    filtered_visible = filtered_visible & context.allowed_tool_names
                context = replace(
                    context,
                    context_snapshot=next_snapshot,
                    available_tool_names=filtered_visible,
                    allowed_tool_names=(
                        context.allowed_tool_names & filtered_visible
                        if context.allowed_tool_names is not None
                        else None
                    ),
                )
            else:
                context = replace(context, context_snapshot=next_snapshot)

        return registry, context

    def endpoint(
        self,
        service: Any,
        *,
        store: AgentStore,
        attempt: Mapping[str, Any],
        session_id: str,
        project_id: str,
        provider: str,
        model: str,
        context_window: int | None,
        request_output_tokens: int | None,
    ) -> RunEndpoint:
        from .agent_environment import build_agent_runtime_overlay, resolve_endpoint_for_agent
        from .agent_service import (
            ASSISTANT_DELTA_BATCH_CHARS,
            ASSISTANT_DELTA_BATCH_MAX_WAIT_SECONDS,
            DEFAULT_REQUEST_LIMIT,
        )

        active_agent_record, active_env, custom_agent_id = self.record, self.active_env, self.custom_agent_id
        effective_instructions_for = instructions_for
        effective_stream_settings = dict(attempt.get("config") or {})
        effective_provider = provider
        effective_model = model
        effective_context_window = context_window
        effective_output_tokens = request_output_tokens
        effective_max_turns = DEFAULT_REQUEST_LIMIT
        effective_deadline_seconds = service.agent_run_deadline_seconds
        custom_endpoint_override: dict[str, Any] | None = None
        if active_env is not None and active_agent_record is not None:
            is_default_record = bool(active_agent_record.get("is_default")) or not custom_agent_id
            overlay = build_agent_runtime_overlay(
                active_env,
                agent_record=active_agent_record,
                skip_working_memory=is_default_record,
                extensions=self.extensions,
            )
            if overlay:
                _base_instructions_for = instructions_for

                def _custom_agent_instructions_for(
                    ctx: Any, plan: Any = None, _overlay: str = overlay
                ) -> str:
                    return _base_instructions_for(ctx, plan, agent_overlay=_overlay)

                effective_instructions_for = _custom_agent_instructions_for

            agent_max_tokens = active_agent_record.get("max_output_tokens")
            agent_model_profile = (
                active_agent_record.get("model_profile")
                if isinstance(active_agent_record.get("model_profile"), Mapping)
                else {}
            )
            profile_max_tokens = agent_model_profile.get("max_output_tokens") or agent_max_tokens
            if isinstance(profile_max_tokens, int) and profile_max_tokens > 0:
                effective_output_tokens = (
                    min(request_output_tokens, profile_max_tokens)
                    if request_output_tokens is not None
                    else profile_max_tokens
                )
            agent_deadline = active_agent_record.get("run_deadline_seconds")
            if isinstance(agent_deadline, int) and agent_deadline > 0:
                effective_deadline_seconds = min(
                    float(effective_deadline_seconds)
                    if effective_deadline_seconds
                    else float(agent_deadline),
                    float(agent_deadline),
                )
            agent_max_req = active_agent_record.get("max_requests")
            if not is_default_record and isinstance(agent_max_req, int) and agent_max_req > 0:
                effective_max_turns = min(DEFAULT_REQUEST_LIMIT, agent_max_req)

            agent_provider_route = str(active_agent_record.get("provider_route") or "").strip()
            agent_model_override = str(active_agent_record.get("model") or "").strip()
            has_model_profile_override = any(
                agent_model_profile.get(k) not in (None, "", [])
                for k in (
                    "reasoning_effort",
                    "context_window_override",
                    "max_output_tokens",
                    "temperature",
                    "top_p",
                    "timeout_seconds",
                )
            )
            if (
                agent_provider_route or agent_model_override or has_model_profile_override
            ) and service.stream_fn_factory is None:
                resolved_ep = resolve_endpoint_for_agent(
                    store.story_store,
                    provider_route=agent_provider_route,
                    model=agent_model_override,
                    model_profile=agent_model_profile,
                )
                effective_provider = resolved_ep["provider"]
                effective_model = resolved_ep["model"]
                if resolved_ep.get("context_window"):
                    effective_context_window = int(resolved_ep["context_window"])
                if resolved_ep.get("max_output_tokens"):
                    ep_out = int(resolved_ep["max_output_tokens"])
                    effective_output_tokens = (
                        min(effective_output_tokens, ep_out)
                        if effective_output_tokens is not None
                        else ep_out
                    )
                if resolved_ep.get("reasoning_effort"):
                    effective_stream_settings["reasoning_effort"] = resolved_ep["reasoning_effort"]
                custom_endpoint_override = resolved_ep

        if custom_endpoint_override is not None:
            resolved_stream_fn = OpenAICompatStreamFn(
                base_url=custom_endpoint_override["base_url"],
                provider=custom_endpoint_override["provider"],
                endpoint_kind=custom_endpoint_override["endpoint_kind"],
                model_name=custom_endpoint_override["model"],
                api_key=custom_endpoint_override["api_key"],
                timeout_seconds=float(custom_endpoint_override["timeout_seconds"] or 120.0),
                header_builder=lambda _payload: agent_wire_headers(
                    custom_endpoint_override["provider"],
                    session_id,
                    project_id,
                ),
                session_id=session_id,
                text_delta_batch_chars=ASSISTANT_DELTA_BATCH_CHARS,
                text_delta_batch_max_wait_seconds=ASSISTANT_DELTA_BATCH_MAX_WAIT_SECONDS,
                context_policy_options=effective_stream_settings.get("context_policy_options"),
                temperature=custom_endpoint_override.get("temperature"),
                top_p=custom_endpoint_override.get("top_p"),
                reasoning_effort_override=(
                    str(custom_endpoint_override.get("reasoning_effort"))
                    if custom_endpoint_override.get("reasoning_effort")
                    else None
                ),
            )
        else:
            resolved_stream_fn = service._core_stream_fn(
                store.story_store,
                effective_stream_settings,
                provider=effective_provider,
                model=effective_model,
                session_id=session_id,
                project_id=project_id,
            )

        return RunEndpoint(
            effective_instructions_for,
            effective_stream_settings,
            effective_provider,
            effective_model,
            effective_context_window,
            effective_output_tokens,
            effective_max_turns,
            effective_deadline_seconds,
            resolved_stream_fn,
        )
