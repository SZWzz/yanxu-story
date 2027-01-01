"""HTTP API for experimental multi-agent simulations (/api/projects/{project_id}/simulations)."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Mapping

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ...agent_environment import (
    AGENT_TEMPLATES,
    AVAILABLE_VERIFIERS,
    DEFAULT_AGENT_ENV_ID,
    MAX_PRIVATE_SKILL_ARCHIVE_BYTES,
    SOUL_TEMPLATES,
    AgentEnvironment,
    build_agent_runtime_overlay,
    compose_soul_markdown,
    filter_group_chat_harness_tools,
    list_configured_providers,
    normalize_context_policy,
    normalize_group_policy,
    normalize_model_profile,
    parse_soul_sections,
    resolve_endpoint_for_agent,
    run_agent_verifiers,
)
from ...agent_simulation_runner import ActorRequestFailed, GroupChatBusy, GroupChatConflict, SimulationRunner
from ...agent_simulations import simulation_store_for_runtime
from ...group_chat_proposals import allowed_group_effects
from ...group_chat_context import (
    build_readonly_project_snapshot,
    compact_actor_messages,
    effective_group_chat_tools,
    format_roster_prompt,
    has_read_permission,
)
from ...bootstrap.runtime import current_runtime
from ...project_context import existing_context_for_runtime
from ...model_settings import list_provider_models, test_provider as run_provider_test
from ...provider_contracts import ModelRequest, ProviderUnavailable
from ...provider_credentials import (
    clear_provider_api_key,
    get_provider_profile,
    normalize_provider_name,
    set_provider_api_key,
    set_provider_disabled,
    set_provider_profile,
)
from ...provider_openai import OpenAICompatibleProvider, agent_wire_headers

_REAL_OPENAI_PROVIDER = OpenAICompatibleProvider
from ...story_branch_sandbox import build_branch_context_manifest
from ...story_simulation_convergence import build_convergence_draft, build_prose_writing_prompt
from ...story_simulation_rules import (
    SimulationCastMember,
    SimulationValidationError,
)
from .agent import get_story_store

simulations_api_router = APIRouter(prefix="/projects/{project_id}/simulations", tags=["simulations"])

AVAILABLE_AGENT_TOOLS: tuple[dict[str, str], ...] = (
    {"id": "read_chapters", "label": "读取章节正文", "description": "允许查看项目章节内容与摘要（只读）。"},
    {"id": "read_story_entities", "label": "查阅人物和故事设定", "description": "允许查询角色、势力、地点与世界观档案（只读）。"},
    {"id": "read_blueprint", "label": "读取全书与章节蓝图", "description": "允许查阅大纲、卷目标与场景节拍（只读）。"},
    {"id": "check_continuity", "label": "连续性与冲突检查", "description": "核查时间线、信息披露、角色认知一致性，以及章末回顾与章节衔接。"},
    {"id": "blind_reader_review", "label": "首发盲读审稿", "description": "只读到当前章节，从五个角度反馈阅读感受，不查看大纲、设定和后文。"},
    {"id": "blackboard_post", "label": "发布共享黑板条目", "description": "在群聊协作时把结论写入共享黑板供其他成员引用。"},
    {"id": "propose_story_changes", "label": "提交故事资料待审提案", "description": "允许将讨论结论暂存为故事资料候选提案（需作者在版本管理采用后才生效）。"},
    {"id": "propose_blueprint_changes", "label": "提交蓝图待审提案", "description": "允许将讨论结论暂存为全书或章节蓝图候选提案（需作者采用后才生效）。"},
)

RESPONSE_STYLE_PROMPTS: dict[str, str] = {
    "default": "",
    "concise": "表达风格：简洁直接，优先给出核心结论与关键依据。",
    "detailed": "表达风格：细致全面，给出推理步骤、边界条件与备选方案。",
    "critical": "表达风格：批判审校，主动挑出逻辑漏洞、隐含假设与风险点。",
    "creative": "表达风格：创意发散，提供有张力的反差思路与新颖角度。",
}


from .simulations_schemas import (
    ActorControlBody,
    AddFactBody,
    AgentExtensionsBody,
    AgentTestBody,
    CreateAgentBody,
    CreatePresetBody,
    CreateSimulationBody,
    ImportAgentBody,
    InterjectBody,
    PrivateSkillBody,
    ProviderPoolModelsBody,
    ProviderPoolTestBody,
    ProviderPoolUpdateBody,
    RewindBody,
    RunSimulationBody,
    SendGroupChatMessageBody,
    UpdateAgentBody,
    UpdateRoomBody,
    WorkingMemoryBody,
)


def _build_context_manifest(project_id: str, chapter_id: str) -> Mapping[str, Any] | None:
    if not chapter_id:
        return None
    try:
        store = get_story_store(project_id)
        return build_branch_context_manifest(store, chapter_id=chapter_id)
    except Exception:
        return None


def _build_book_blueprint(project_id: str) -> Mapping[str, Any]:
    try:
        store = get_story_store(project_id)
        current = store.blueprint_service().current("book")
        content = current.get("content") if isinstance(current, Mapping) else {}
        return dict(content or {})
    except Exception:
        return {}


def _agent_env(store: Any, agent_id: str, project_id: str | None = None) -> AgentEnvironment:
    # Default and custom agents both belong to the target project's notes root.
    # A known project that fails lookup must not fall back to a shared directory.
    if project_id:
        try:
            context = existing_context_for_runtime(current_runtime(), project_id)
            context.story_store.get_project(create_if_missing=False)
            return AgentEnvironment(context.notes_root, agent_id)
        except (ModuleNotFoundError, RuntimeError):
            # Isolated CRUD router tests have no app runtime. Their deterministic
            # environment sits beside the test store instead of a real vault.
            pass
    vault_root = store.path.parent.parent if store.path.parent.name == ".storyide" else store.path.parent
    return AgentEnvironment(vault_root, agent_id)


def _require_project_exists(project_id: str) -> Any:
    """Reject unknown projects before a UI route touches project-scoped state.

    The router's story_store seam already enforces catalog membership in a
    real app; isolated pure-CRUD tests inject a stub without a runtime.
    """
    from ...story_state import StoryStateError

    try:
        return get_story_store(project_id)
    except StoryStateError as exc:
        raise HTTPException(status_code=404, detail={"code": "project_not_found", "message": "未找到该项目"}) from exc
    except RuntimeError as exc:
        # Inlined router tests mount only this router without an AppRuntime.
        # The pure-CRUD fixtures inject their own store and are not an app.
        if "runtime" in str(exc).lower() and "not been configured" in str(exc).lower():
            return None
        raise


def _resolve_saved_agent(store: Any, project_id: str, agent_id: str) -> dict[str, Any] | None:
    """Resolve both custom agents and the per-project default writer agent."""
    if agent_id == DEFAULT_AGENT_ENV_ID:
        try:
            env = _agent_env(store, agent_id, project_id)
            env.ensure_initialized()
            profile = dict(env.read_profile())
            soul_text = env.read_soul() or str(profile.get("persona_prompt") or "")
            profile["soul_md"] = soul_text
            profile["soul_sections"] = parse_soul_sections(soul_text)
            profile["persona_prompt"] = soul_text
            profile["is_default"] = True
            return profile
        except Exception:
            return None
    record = store.get_agent(project_id, agent_id)
    if record is None:
        return None
    out = dict(record)
    try:
        env = _agent_env(store, agent_id, project_id)
        env.ensure_initialized(out)
        soul_text = env.read_soul() or str(out.get("persona_prompt") or "")
        out["soul_md"] = soul_text
        out["soul_sections"] = parse_soul_sections(soul_text)
        out["persona_prompt"] = soul_text
    except Exception:
        pass
    return out


def _extract_json_reply(raw_text: str) -> Mapping[str, Any] | None:
    """Extract a JSON object reply, tolerating optional markdown code fences."""
    candidate = raw_text.strip()
    if candidate.startswith("```") and candidate.endswith("```"):
        lines = candidate.splitlines()
        if len(lines) >= 3:
            candidate = "\n".join(lines[1:-1]).strip()
    if not (candidate.startswith("{") and candidate.endswith("}")):
        return None
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, Mapping) else None


def _effective_group_chat_reasoning_effort(
    endpoint_effort: Any,
    model_profile: Mapping[str, Any] | None,
    room_mode: str,
) -> str:
    """Preserve user-configured reasoning depth; honor explicit per-agent overrides.

    Group chat avoids false timeouts by streaming SSE (idle timeout per chunk)
    instead of silently downgrading ``high`` reasoning quality.
    """
    explicit = str((model_profile or {}).get("reasoning_effort") or "").strip().lower()
    if explicit:
        return explicit
    return str(endpoint_effort or "none").strip().lower()


def _is_context_overflow_error(exc: Exception) -> bool:
    text = str(exc or "").lower()
    return any(
        token in text
        for token in (
            "provider_context_overflow",
            "context_length_exceeded",
            "maximum context length",
            "prompt is too long",
            "token limit",
            "context window",
        )
    )


def _is_unsupported_tools_error(detail: str) -> bool:
    text = str(detail or "").lower()
    return (
        ("tool" in text or "function" in text)
        and any(k in text for k in ("not support", "unsupported", "unknown field", "unrecognized", "invalid"))
    )


async def _run_group_chat_harness(
    *,
    project_id: str,
    group_id: str,
    member: SimulationCastMember,
    story_store: Any,
    notes_root: Path,
    system_prompt: str,
    wire_messages: list[dict[str, str]],
    effective_tools: list[str],
    endpoint: Mapping[str, Any],
    effective_max_tokens: int | None,
    max_turns: int,
    viewer_entity_id: str,
    chapter_id: str,
    memory_write_mode: str,
    custom_stream_fn: Any = None,
    on_progress: Any = None,
    author_constraints: tuple[str, ...] = (),
    is_cancelled: Any = None,
) -> dict[str, Any] | None:
    """Run a strictly narrowed ``CoreHarness`` tool loop for authorized group-chat members.

    Returns ``None`` when no safe read/propose tools remain after filtering so
    callers fall back to the lightweight multi-turn text path.
    """
    from ...agent_runtime.provider import OpenAICompatStreamFn
    from ...agent_runtime.runner import CoreHarness
    from ...agent_tool_contracts import AgentToolContext
    from ...agent_tools import _author_constraint_rejection, build_story_tool_registry
    from yanxu_harness.core.types import Model

    registry = build_story_tool_registry()
    safe_tools = filter_group_chat_harness_tools(registry, effective_tools)
    safe_tools = frozenset(
        name for name in safe_tools
        if not _author_constraint_rejection(registry.get(name), frozenset(author_constraints))
    )
    if not safe_tools:
        return None

    scope_kind = "pov" if viewer_entity_id else "author"
    context_snapshot: dict[str, Any] = {
        "scope": scope_kind,
        "knowledge_mode": scope_kind,
        "viewer_entity_id": viewer_entity_id,
        "chapter_id": chapter_id,
        "_custom_agent_id": member.actor_id,
        "_agent_memory_write_mode": memory_write_mode,
        "_agent_env_root": str(notes_root),
    }
    tool_ctx = AgentToolContext(
        project_id=project_id,
        session_id=group_id or f"gc_{project_id}",
        turn_id=f"gc_turn_{int(time.time() * 1000)}_{member.actor_id}",
        run_id=f"gc_run_{member.actor_id}",
        attempt_id=f"gc_att_{member.actor_id}",
        store=story_store,
        notes_root=notes_root,
        context_snapshot=context_snapshot,
        allowed_tool_names=safe_tools,
        available_tool_names=safe_tools,
        is_cancelled=is_cancelled,
        # Safe read + reviewable propose tools only (zero mutate/author_action/workspace/MCP).
        authorization_mode="auto",
        authorization_mode_ceiling="auto",
        model_provider=str(endpoint.get("provider") or ""),
        model_id=str(endpoint.get("model") or ""),
        model_context_window=(
            int(endpoint["context_window"])
            if isinstance(endpoint.get("context_window"), int) and endpoint["context_window"] > 0
            else None
        ),
    )

    if callable(custom_stream_fn):
        base_stream_fn = custom_stream_fn
    else:
        base_stream_fn = OpenAICompatStreamFn(
            base_url=str(endpoint.get("base_url") or ""),
            provider=str(endpoint.get("provider") or "openai-compatible"),
            endpoint_kind=str(endpoint.get("endpoint_kind") or "") or None,
            model_name=str(endpoint.get("model") or ""),
            api_key=str(endpoint.get("api_key") or ""),
            timeout_seconds=float(endpoint.get("timeout_seconds") or 90.0),
            header_builder=lambda _payload: agent_wire_headers(
                str(endpoint.get("provider") or ""),
                group_id,
                project_id,
            ),
            session_id=group_id,
            temperature=endpoint.get("temperature"),
            top_p=endpoint.get("top_p"),
            reasoning_effort_override=(
                str(endpoint.get("reasoning_effort"))
                if endpoint.get("reasoning_effort")
                else None
            ),
        )

    model_requests_used = 0
    tool_calls_count = 0

    def _counting_stream_fn(model: Any, context: Any, options: Any = None) -> Any:
        nonlocal model_requests_used
        model_requests_used += 1
        return base_stream_fn(model, context, options)

    bounded_turns = max(1, min(6, int(max_turns or 6)))
    harness = CoreHarness(
        registry,
        stream_fn=_counting_stream_fn,
        instructions_for=lambda _ctx, _plan=None: system_prompt,
        model=Model(
            id=str(endpoint.get("model") or ""),
            provider=str(endpoint.get("provider") or ""),
            context_window=tool_ctx.model_context_window,
            max_output_tokens=(
                int(effective_max_tokens)
                if isinstance(effective_max_tokens, int) and effective_max_tokens > 0
                else None
            ),
        ),
        max_turns=bounded_turns,
        routing_mode="off",
    )

    async def _on_event(event: Any) -> None:
        nonlocal tool_calls_count
        ev_type = getattr(event, "type", "")
        if ev_type == "tool_call_started":
            tool_calls_count += 1
        if callable(on_progress):
            if ev_type == "assistant_message_delta":
                delta = str((getattr(event, "payload", None) or {}).get("delta") or "")
                if delta:
                    on_progress("writing", delta)
            elif ev_type == "tool_call_started":
                on_progress("thinking", "")

    non_system = [m for m in wire_messages if m.get("role") != "system"]
    prompt_text = str(non_system[-1]["content"]) if non_system else "请推进当前讨论。"
    history_msgs = non_system[:-1] if len(non_system) > 1 else None
    result = await harness.run(
        prompt=prompt_text,
        context=tool_ctx,
        on_event=_on_event,
        planning_prompt=prompt_text,
        message_history=history_msgs,
        provider=str(endpoint.get("provider") or ""),
        model=str(endpoint.get("model") or ""),
    )
    if result.status == "failed":
        detail = dict(result.detail or {})
        detail_msg = str(detail.get("message") or detail.get("code") or "harness_failed")
        return {
            "failed": True,
            "error": detail_msg,
            "unsupported_tools": _is_unsupported_tools_error(detail_msg),
            "model_requests_used": max(1, model_requests_used),
        }
    if result.status == "canceled":
        raise asyncio.CancelledError("group_chat_harness_cancelled")
    # Derive request count from assistant turns if event stream didn't count them.
    if model_requests_used == 0:
        assistant_turns = sum(
            1
            for m in (getattr(result, "messages", None) or ())
            if (m.get("role") if isinstance(m, Mapping) else getattr(m, "role", "")) == "assistant"
        )
        model_requests_used = max(1, assistant_turns)
    return {
        "failed": False,
        "text": str(getattr(result, "output", "") or "").strip(),
        "model_requests_used": model_requests_used,
        "tool_calls_count": tool_calls_count,
    }


def _default_actor_invoker(project_id: str, actor: SimulationCastMember):
    async def _invoke(member: SimulationCastMember, messages: list[dict[str, Any]], context: Mapping[str, Any]):
        store = simulation_store_for_runtime()
        story_store = get_story_store(project_id)
        saved_agent = _resolve_saved_agent(store, project_id, member.actor_id)
        if (saved_agent or {}).get("enabled") is False:
            raise RuntimeError("group_member_disabled: 当前成员已停用。")
        is_default = bool((saved_agent or {}).get("is_default")) or member.actor_id == DEFAULT_AGENT_ENV_ID
        provider_route = member.provider_route or str((saved_agent or {}).get("provider_route") or "")
        model_override = member.model.strip() or str((saved_agent or {}).get("model") or "").strip()
        model_profile = normalize_model_profile((saved_agent or {}).get("model_profile"))
        context_policy = normalize_context_policy((saved_agent or {}).get("context_policy"))
        group_policy = normalize_group_policy((saved_agent or {}).get("group_policy"))
        try:
            endpoint = resolve_endpoint_for_agent(
                story_store,
                provider_route=provider_route,
                model=model_override,
                model_profile=model_profile,
            )
        except ProviderUnavailable as exc:
            raise RuntimeError(
                f"simulation_provider_not_configured: {exc.message if hasattr(exc, 'message') else exc}"
            ) from exc

        model_name = endpoint["model"]
        room_mode = str(context.get("room_mode") or "simulation").strip().lower()
        title = str(context.get("title") or "").strip()
        scene_goal = str(context.get("scene_goal") or "").strip()
        director_rules = str(context.get("director_rules") or "").strip()
        effective_tools = (
            effective_group_chat_tools(member.allowed_tools, saved_agent, is_default=is_default)
            if room_mode in {"collaboration", "group_chat"}
            else list(member.allowed_tools or (saved_agent or {}).get("allowed_tools") or ())
        )
        limits = tuple(context.get("author_constraints") or ())
        effective_tools = allowed_group_effects(effective_tools, limits)
        remaining_requests = max(0, int(context.get("remaining_requests", member.max_requests or 6)))
        is_cancelled = context.get("is_cancelled")

        def member_stopped() -> bool:
            if callable(is_cancelled) and is_cancelled():
                return True
            if saved_agent is None:
                return False
            current = _resolve_saved_agent(store, project_id, member.actor_id)
            if current is None or current.get("enabled") is False:
                return True
            now_allowed = effective_group_chat_tools(member.allowed_tools, current, is_default=is_default)
            return not set(effective_tools).issubset(now_allowed)

        if not remaining_requests:
            raise RuntimeError("actor_budget_exhausted: 当前成员已用完请求额度。")
        effective_max_tokens = (
            member.max_output_tokens
            or model_profile.get("max_output_tokens")
            or (saved_agent or {}).get("max_output_tokens")
        )
        history_window = int(context_policy.get("history_window") or 24)
        memory_write_mode = str(context_policy.get("memory_write_mode") or "ask").strip().lower()
        verifier_id = str((saved_agent or {}).get("verifier_id") or "").strip()
        viewer_entity_id = (
            "" if member.role_kind == "director" else str(member.entity_id or "").strip()
        )

        effective_name = str((saved_agent or {}).get("name") or member.name).strip() or member.name
        system_lines = [
            (
                f"你是多智能体协作群聊「{title}」中的成员「{effective_name}」（角色：{member.role_kind}）。"
                if room_mode in {"collaboration", "group_chat"}
                else f"你是多角色剧情推演「{title}」中的参与者「{effective_name}」（角色：{member.role_kind}）。"
            )
        ]
        if saved_agent is not None:
            env = _agent_env(store, member.actor_id, project_id)
            env.ensure_initialized(None if is_default else saved_agent)
            overlay = build_agent_runtime_overlay(env, agent_record=saved_agent)
            if overlay:
                system_lines.append(overlay)
        elif member.persona_prompt:
            system_lines.append(f"你的专属指令与设定：{member.persona_prompt}")
        if scene_goal:
            system_lines.append(f"本场目标：{scene_goal}")
        if director_rules:
            system_lines.append(f"规则约束：{director_rules}")
        if effective_tools:
            system_lines.append(f"当前已授权的只读能力范围：{', '.join(effective_tools)}")
        if room_mode in {"collaboration", "group_chat"}:
            roster_prompt = format_roster_prompt(context.get("roster"))
            if roster_prompt:
                system_lines.append(roster_prompt)
            latest_user_text = next(
                (str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"),
                "",
            )
            snapshot_manifest = context.get("manifest") if isinstance(context.get("manifest"), Mapping) else None
            if snapshot_manifest and member.role_kind != "director":
                # Cognition gaps and individual resource ledgers can span actors.
                # Non-directors only receive team-wide counts and public facts.
                snapshot_manifest = {
                    **snapshot_manifest,
                    "cognition_gaps": [],
                    "depleted_resources": [],
                    "limited_resources": [],
                }
            snapshot_text = build_readonly_project_snapshot(
                project_id,
                allowed_tools=effective_tools,
                story_store=story_store,
                query_text=latest_user_text,
                chapter_id=str(context.get("chapter_id") or ""),
                manifest=None if viewer_entity_id else snapshot_manifest,
                cognition_gaps=(
                    context.get("cognition_gaps")
                    if member.role_kind == "director" and isinstance(context.get("cognition_gaps"), Mapping)
                    else None
                ),
                context_window=endpoint.get("context_window"),
                viewer_entity_id=viewer_entity_id,
            )
            if snapshot_text:
                system_lines.append(snapshot_text)
            incoming_handoff = context.get("incoming_handoff")
            if isinstance(incoming_handoff, Mapping) and incoming_handoff.get("task"):
                system_lines.append(
                    f"【本轮接力任务】来自 @{incoming_handoff.get('from_name') or incoming_handoff.get('from_actor_id')}：{incoming_handoff['task']}"
                )
            system_lines.append(
                "请直接针对当前讨论推进分析、提出观点、质疑漏洞或给出可执行建议。"
                "严禁臆造你未看到的事实；只依据只读快照与群聊公开消息作答。"
            )
            if room_mode == "group_chat":
                if group_policy.get("participation_mode") == "mention_only":
                    system_lines.append(
                        "你的协作策略为「仅被 @ 时参与」，若未被点名且无关键风险提示，优先返回 skip=true。"
                    )
                skip_bias = group_policy.get("skip_bias")
                if skip_bias == "selective":
                    system_lines.append("发言保持克制：只有发现关键漏洞或重要新增信息时才发言，否则 skip。")
                elif skip_bias == "active":
                    system_lines.append("请积极参与讨论，主动补充视角或推动下一步。")
                can_propose_story = "propose_story_changes" in effective_tools
                can_propose_bp = "propose_blueprint_changes" in effective_tools
                proposal_hint = ""
                if can_propose_story or can_propose_bp:
                    allowed_types: list[str] = []
                    if can_propose_story:
                        allowed_types.append("entity_create/entity_update/thread_create")
                    if can_propose_bp:
                        allowed_types.append("blueprint_proposal")
                    proposal_hint = (
                        f"\n- 你已获授权提交待审提案（仅暂存、不会直接改库，作者审阅采用后才生效）。"
                        f"当作者明确要求你处理/落地时，可在 JSON 中附 \"proposals\" 数组（最多 5 条，支持：{' / '.join(allowed_types)}），"
                        "字段示例：{\"type\":\"entity_create\",\"kind\":\"world_rule\",\"name\":\"...\",\"summary\":\"...\",\"commit_message\":\"...\"}；"
                        "{\"type\":\"entity_update\",\"entity_id\":\"ent_...\",\"summary\":\"...\",\"commit_message\":\"...\"}；"
                        "{\"type\":\"thread_create\",\"title\":\"...\",\"summary\":\"...\",\"payoff_max_chapter\":12,\"commit_message\":\"...\"}；"
                        "{\"type\":\"blueprint_proposal\",\"scope_key\":\"book\",\"content\":{...},\"commit_message\":\"...\"}。"
                    )
                system_lines.append(
                    "协作接力规则：\n"
                    "- 你拥有读取权且问题需要其他专业成员核验时，先贴出查到的客观清单，再用 @精确名字 或 handoff_to 交接并写清 handoff_task。\n"
                    "- 你没有读取权且缺乏事实依据时，不要向作者索要系统里已有清单，请直接 @有读取权的成员 并说明要查什么。\n"
                    "- 结论已闭环、无需其他成员继续接手时，不要再 @ 别人，留空 handoff_to。\n"
                    "- 若对方刚已完成交接或你已看到对方结论，直接给出最终补充并留空 handoff_to；不要来回互相 @。"
                    f"{proposal_hint}\n"
                    "可返回纯文本，或 JSON：{\"public_text\": \"...\", \"handoff_to\": [\"成员ID或名字\"], \"handoff_task\": \"待办\", \"blackboard_note\": \"可选共享证据\", \"proposals\": [], \"skip\": false}。"
                )
        else:
            system_lines.append(
                "严格遵守视角隔离：仅依据当前可见消息发言，不要泄露未授权的私有信息。"
            )

        system_prompt = "\n".join(system_lines)
        recent_history = list(messages[-history_window:])
        history_lines: list[str] = []
        for item in recent_history:
            role = str(item.get("role") or "user")
            content = str(item.get("content") or "").strip()
            if content:
                history_lines.append(f"[{role}] {content}")
        prompt = "\n\n".join(history_lines) if history_lines else "请先发表你的开场观点或行动。"
        wire_messages, compaction_meta = compact_actor_messages(
            system_prompt,
            recent_history,
            context_window=endpoint.get("context_window"),
            max_output_tokens=effective_max_tokens,
            provider=endpoint["provider"],
            model=model_name,
        )

        configured_timeout = float(endpoint["timeout_seconds"] or 30.0)
        effective_timeout = (
            min(120.0, max(90.0, configured_timeout))
            if room_mode in {"collaboration", "group_chat"}
            else configured_timeout
        )
        full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        resource_warnings: list[Any] = []
        if compaction_meta.get("compacted"):
            resource_warnings.append(
                f"已自动压缩 {compaction_meta.get('dropped_count', 0)} 条较早群聊消息以适配模型窗口。"
            )

        custom_stream_fn = context.get("harness_stream_fn")
        has_harness_capable_tools = any(
            t in effective_tools
            for t in (
                "read_chapters",
                "read_story_entities",
                "read_blueprint",
                "check_continuity",
                "propose_story_changes",
                "propose_blueprint_changes",
            )
        )
        use_harness = (
            room_mode in {"collaboration", "group_chat"}
            and has_harness_capable_tools
            and (
                callable(custom_stream_fn)
                or (
                    OpenAICompatibleProvider is _REAL_OPENAI_PROVIDER
                    and bool(endpoint.get("base_url"))
                )
            )
        )

        raw_text = ""
        model_requests_used = 0
        harness_used = False
        if use_harness:
            notes_root = (
                Path(getattr(story_store, "vault_root"))
                if getattr(story_store, "vault_root", None)
                else (store.path.parent.parent if store.path.parent.name == ".storyide" else store.path.parent)
            )
            harness_out = await _run_group_chat_harness(
                project_id=project_id,
                group_id=str(context.get("group_id") or ""),
                member=member,
                story_store=story_store,
                notes_root=notes_root,
                system_prompt=system_prompt,
                wire_messages=wire_messages,
                effective_tools=effective_tools,
                endpoint=endpoint,
                effective_max_tokens=effective_max_tokens,
                max_turns=min(6, remaining_requests),
                viewer_entity_id=viewer_entity_id,
                chapter_id=str(context.get("chapter_id") or ""),
                memory_write_mode=memory_write_mode,
                author_constraints=limits,
                is_cancelled=member_stopped,
                custom_stream_fn=custom_stream_fn,
                on_progress=context.get("on_progress"),
            )
            if harness_out is not None:
                model_requests_used = int(harness_out.get("model_requests_used") or 1)
                if harness_out.get("failed"):
                    if harness_out.get("unsupported_tools") and not callable(custom_stream_fn):
                        resource_warnings.append("当前模型无法使用工具，接下来只能用文字讨论。")
                    else:
                        raise ActorRequestFailed(
                            str(harness_out.get("error") or "group_chat_harness_failed"), model_requests_used,
                        )
                else:
                    raw_text = str(harness_out.get("text") or "").strip()
                    harness_used = True

        if not harness_used:
            provider = OpenAICompatibleProvider(
                base_url=endpoint["base_url"],
                model=model_name,
                api_key=endpoint["api_key"],
                timeout_seconds=effective_timeout,
                provider_name=endpoint["provider"],
                endpoint_kind=endpoint["endpoint_kind"],
                header_builder=lambda _payload: agent_wire_headers(
                    endpoint["provider"],
                    str(context.get("group_id") or ""),
                    project_id,
                ),
                context_window=endpoint.get("context_window"),
                max_output_tokens=effective_max_tokens,
                reasoning_effort=_effective_group_chat_reasoning_effort(
                    endpoint.get("reasoning_effort"),
                    model_profile,
                    room_mode,
                ),
                temperature=endpoint.get("temperature"),
                top_p=endpoint.get("top_p"),
            )
            req = ModelRequest(
                task="group_chat_turn" if room_mode in {"collaboration", "group_chat"} else "simulation_turn",
                prompt=full_prompt,
                messages=wire_messages,
                max_tokens=effective_max_tokens,
                project_id=project_id,
            )

            async def _call_provider(model_req: ModelRequest) -> Any:
                nonlocal model_requests_used
                if callable(is_cancelled) and is_cancelled():
                    raise asyncio.CancelledError("group_chat_cancelled")
                if model_requests_used >= remaining_requests:
                    raise ActorRequestFailed("actor_budget_exhausted: 当前成员已用完请求额度。", model_requests_used)
                if room_mode in {"group_chat", "collaboration"} and member_stopped():
                    raise ActorRequestFailed("group_member_disabled: 当前成员授权已变更。", model_requests_used)
                model_requests_used += 1
                try:
                    if hasattr(provider, "generate_streaming"):
                        progress_cb = context.get("on_progress")
                        return await asyncio.to_thread(
                            provider.generate_streaming, model_req,
                            on_progress=progress_cb if callable(progress_cb) else None,
                        )
                    return await asyncio.to_thread(provider.generate, model_req)
                except Exception as exc:
                    raise ActorRequestFailed(str(exc) or type(exc).__name__, model_requests_used) from exc

            try:
                result = await _call_provider(req)
            except ActorRequestFailed as exc:
                if model_requests_used >= remaining_requests or not _is_context_overflow_error(exc):
                    raise
                forced_messages, forced_meta = compact_actor_messages(
                    system_prompt,
                    recent_history,
                    context_window=endpoint.get("context_window"),
                    max_output_tokens=effective_max_tokens,
                    provider=endpoint["provider"],
                    model=model_name,
                    force=True,
                )
                if not forced_meta.get("compacted"):
                    raise
                resource_warnings.append(
                    f"触发上下文超限，已强制压缩 {forced_meta.get('dropped_count', 0)} 条较早历史并重试。"
                )
                retry_req = ModelRequest(
                    task=req.task,
                    prompt=full_prompt,
                    messages=forced_messages,
                    max_tokens=effective_max_tokens,
                    project_id=project_id,
                )
                result = await _call_provider(retry_req)
            raw_text = str(result.text or "").strip()

        public_text = raw_text
        private_monologue = ""
        skipped = False
        handoff_to: Any = None
        handoff_task = ""
        blackboard_note = ""
        proposals: list[Any] = []
        next_actors: list[str] = []
        converge = False
        reason = ""
        parsed = _extract_json_reply(raw_text)
        if parsed is not None and (
            parsed.get("public_text")
            or parsed.get("skip")
            or parsed.get("handoff_to")
            or parsed.get("proposals")
            or parsed.get("next_actors")
            or parsed.get("converge")
        ):
            public_text = str(parsed.get("public_text") or "").strip()
            private_monologue = str(parsed.get("private_monologue") or "").strip()
            resource_warnings.extend(list(parsed.get("resource_warnings") or ()))
            skipped = bool(parsed.get("skip", False))
            handoff_to = parsed.get("handoff_to")
            handoff_task = str(parsed.get("handoff_task") or "").strip()
            blackboard_note = str(parsed.get("blackboard_note") or "").strip()
            if isinstance(parsed.get("proposals"), list):
                proposals = parsed["proposals"]
            if isinstance(parsed.get("next_actors"), list):
                next_actors = [str(x).strip() for x in parsed["next_actors"] if str(x).strip()]
            converge = bool(parsed.get("converge", False))
            reason = str(parsed.get("reason") or "").strip()
            memory_note = str(parsed.get("memory_note") or "").strip()
            if memory_note and not skipped and public_text:
                if (
                    "no_write" in limits or "candidate_only" in limits
                    or model_requests_used > remaining_requests or member_stopped()
                ):
                    resource_warnings.append("本轮不允许写入成员记忆，本次笔记没有保存。")
                elif memory_write_mode == "read_only":
                    resource_warnings.append("这个成员只能查看记忆，本次笔记没有保存。")
                elif memory_write_mode == "auto" and saved_agent is not None:
                    current = _resolve_saved_agent(store, project_id, member.actor_id)
                    live_policy = normalize_context_policy((current or {}).get("context_policy"))
                    if current and current.get("enabled") is not False and live_policy.get("memory_write_mode") == "auto":
                        env = _agent_env(store, member.actor_id, project_id)
                        env.ensure_initialized(None if is_default else current)
                        env.add_fact(memory_note, kind="observation")
                    else:
                        resource_warnings.append("成员的记忆权限已变更，本次笔记没有保存。")
                else:
                    resource_warnings.append("成员建议记住这条笔记，等你确认后才会保存。")
        if not skipped and verifier_id:
            v_results = run_agent_verifiers(public_text, verifier_id)
            for vr in v_results:
                if not vr["passed"]:
                    resource_warnings.append(f"校验未通过（{vr['label']}）：{vr['detail']}")
        if endpoint.get("fallback_used"):
            resource_warnings.append(
                f"已由备选模型 {endpoint['provider']}/{model_name} 接替（原定：{endpoint.get('fallback_from')}）"
            )
        return {
            "public_text": public_text,
            "private_monologue": private_monologue,
            "resource_warnings": resource_warnings,
            "skip": skipped,
            "handoff_to": handoff_to,
            "handoff_task": handoff_task,
            "blackboard_note": blackboard_note,
            "proposals": proposals,
            "next_actors": next_actors,
            "converge": converge,
            "reason": reason,
            "model_requests_used": model_requests_used,
            "harness_used": harness_used,
            "resolved_model": f"{endpoint['provider']}/{model_name}",
            "fallback_used": bool(endpoint.get("fallback_used")),
        }

    return _invoke


def _runner_for(project_id: str) -> SimulationRunner:
    store = simulation_store_for_runtime()

    async def _dispatch(member: SimulationCastMember, messages: list[dict[str, Any]], context: Mapping[str, Any]):
        invoker = _default_actor_invoker(project_id, member)
        return await invoker(member, messages, context)

    return SimulationRunner(
        store,
        actor_invoker=_dispatch,
        context_manifest_loader=_build_context_manifest,
        story_store_loader=lambda pid: get_story_store(pid),
        agent_meta_loader=lambda pid, aid: _resolve_saved_agent(store, pid, aid),
    )


@simulations_api_router.get("/presets")
def get_presets(project_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    return {"project_id": project_id, "presets": store.list_presets(project_id)}


@simulations_api_router.post("/presets", status_code=201)
def create_preset(project_id: str, body: CreatePresetBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    try:
        return store.create_preset(
            project_id=project_id,
            title=body.title,
            description=body.description,
            topology_kind=body.topology_kind,
            max_rounds=body.max_rounds,
            recommended_roles=body.recommended_roles,
        )
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/presets/reset")
def reset_presets(project_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    return {"project_id": project_id, "presets": store.reset_presets(project_id)}


@simulations_api_router.delete("/presets/{preset_id}")
def delete_preset(project_id: str, preset_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    deleted = store.delete_preset(project_id, preset_id)
    if not deleted:
        raise HTTPException(status_code=404, detail={"code": "preset_not_found", "message": "未找到该预设"})
    return {"deleted": True, "preset_id": preset_id}


@simulations_api_router.get("/capabilities")
def get_agent_capabilities(project_id: str) -> dict[str, Any]:
    """Return real selectable host tools, styles, and approval modes for agent customization."""
    _require_project_exists(project_id)
    return {
        "project_id": project_id,
        "tools": list(AVAILABLE_AGENT_TOOLS),
        "styles": [
            {"id": "default", "label": "默认"},
            {"id": "concise", "label": "简洁直接"},
            {"id": "detailed", "label": "细致推敲"},
            {"id": "critical", "label": "批判审校"},
            {"id": "creative", "label": "创意发散"},
        ],
        "approval_modes": [
            {"id": "inherit", "label": "沿用默认", "description": "跟随当前会话的授权模式。"},
            {"id": "ask", "label": "请求批准", "description": "修改前先问你。涉及删除等高风险操作时，会单独请你确认。"},
            {"id": "auto", "label": "帮我批准", "description": "新任务默认使用。可直接修改普通故事资料，改正文或进行高风险操作前仍会请你确认。"},
            {"id": "full", "label": "完全访问权限", "description": "助手可以直接使用所有可用工具，包括改稿和删除内容。Yanxu Story 的安全限制仍然有效。"},
        ],
        "avatar_colors": ["accent", "neutral", "orange", "green", "red"],
        "verifiers": list(AVAILABLE_VERIFIERS),
        "soul_templates": list(SOUL_TEMPLATES),
        "agent_templates": list(AGENT_TEMPLATES),
    }


@simulations_api_router.get("/providers")
def get_available_providers(project_id: str) -> dict[str, Any]:
    """Return all shared model providers and their non-secret configured state."""
    story_store = _require_project_exists(project_id)
    try:
        return {"project_id": project_id, **list_configured_providers(story_store)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail={"code": "providers_unavailable", "message": str(exc)}) from exc


@simulations_api_router.put("/providers/{provider_id}")
def update_provider_pool_entry(
    project_id: str,
    provider_id: str,
    body: ProviderPoolUpdateBody,
) -> dict[str, Any]:
    """Update a shared provider credential/profile WITHOUT changing the global default provider."""
    from ...model_settings import PROVIDER_DEFAULTS

    _require_project_exists(project_id)

    pid = normalize_provider_name(provider_id)
    if not pid or pid not in PROVIDER_DEFAULTS or pid in {"offline", "fake"}:
        raise HTTPException(status_code=422, detail={"code": "invalid_provider", "message": f"不支持的供应商：{provider_id}"})
    try:
        if body.api_key is not None and body.api_key.strip():
            set_provider_api_key(pid, body.api_key.strip())
        if body.disabled is not None:
            set_provider_disabled(pid, bool(body.disabled))
        window_changed = "context_window" in body.model_fields_set
        if (
            body.base_url is not None
            or body.default_model is not None
            or body.timeout_seconds is not None
            or body.reasoning_effort is not None
            or window_changed
        ):
            existing = get_provider_profile(pid)
            defaults = PROVIDER_DEFAULTS[pid]
            window_source = existing.get("context_window_source") or ""
            if window_changed:
                window_source = "manual" if body.context_window is not None else ""
            set_provider_profile(
                pid,
                {
                    "base_url": str(body.base_url).strip() if body.base_url is not None else str(existing.get("base_url") or defaults.get("base_url") or ""),
                    "model": str(body.default_model).strip() if body.default_model is not None else str(existing.get("model") or defaults.get("model") or ""),
                    "endpoint_kind": existing.get("endpoint_kind"),
                    "timeout_seconds": float(body.timeout_seconds) if body.timeout_seconds is not None else float(existing.get("timeout_seconds") or 30.0),
                    "context_window": body.context_window if window_changed else existing.get("context_window"),
                    "max_output_tokens": existing.get("max_output_tokens"),
                    "context_window_source": window_source,
                    "reasoning_effort": str(body.reasoning_effort).strip().lower() if body.reasoning_effort is not None else str(existing.get("reasoning_effort") or "none"),
                },
            )
        story_store = get_story_store(project_id)
        return {"project_id": project_id, **list_configured_providers(story_store)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_provider_config", "message": str(exc)}) from exc


@simulations_api_router.delete("/providers/{provider_id}/key")
def clear_provider_pool_key(project_id: str, provider_id: str) -> dict[str, Any]:
    """Clear one provider's API key from the shared pool without changing global default provider."""
    _require_project_exists(project_id)
    from ...model_settings import PROVIDER_DEFAULTS

    pid = normalize_provider_name(provider_id)
    if not pid or pid not in PROVIDER_DEFAULTS or pid in {"offline", "fake"}:
        raise HTTPException(status_code=422, detail={"code": "invalid_provider", "message": f"不支持的供应商：{provider_id}"})
    cleared = clear_provider_api_key(pid)
    story_store = get_story_store(project_id)
    return {"project_id": project_id, "cleared": cleared, **list_configured_providers(story_store)}


@simulations_api_router.post("/providers/{provider_id}/models")
async def fetch_provider_pool_models(
    project_id: str,
    provider_id: str,
    body: ProviderPoolModelsBody | None = None,
) -> dict[str, Any]:
    _require_project_exists(project_id)
    pid = normalize_provider_name(provider_id)
    req_body = body or ProviderPoolModelsBody()
    try:
        story_store = get_story_store(project_id)
        return await asyncio.to_thread(
            list_provider_models,
            story_store,
            provider=pid,
            base_url=req_body.base_url,
            model=req_body.model,
            api_key=req_body.api_key,
            timeout_seconds=req_body.timeout_seconds,
            project_id=project_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail={"code": "models_unavailable", "message": str(exc)}) from exc


@simulations_api_router.post("/providers/{provider_id}/test")
async def test_provider_pool_entry(
    project_id: str,
    provider_id: str,
    body: ProviderPoolTestBody | None = None,
) -> dict[str, Any]:
    _require_project_exists(project_id)
    pid = normalize_provider_name(provider_id)
    req_body = body or ProviderPoolTestBody()
    story_store = get_story_store(project_id)
    override: dict[str, Any] = {"provider": pid}
    if req_body.model is not None:
        override["model"] = req_body.model
    if req_body.base_url is not None:
        override["base_url"] = req_body.base_url
    if req_body.api_key is not None and req_body.api_key.strip():
        override["api_key"] = req_body.api_key.strip()
    if req_body.reasoning_effort is not None:
        override["reasoning_effort"] = req_body.reasoning_effort
    if req_body.timeout_seconds is not None:
        override["timeout_seconds"] = req_body.timeout_seconds
    req = ModelRequest(
        task="provider_connection_check",
        prompt="检查服务商模型清单",
        output_mode="text",
        model=req_body.model or "",
        project_id=project_id,
    )
    return await asyncio.to_thread(
        run_provider_test,
        story_store,
        req,
        settings_override=override,
    )


def _summarize_extensions(
    env: AgentEnvironment, shared: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    if shared is None:
        shared = _list_catalog_skills_for_env(env)
    policy = env.read_extensions(catalog=shared)
    skills_total = len(shared)
    skills_enabled = sum(1 for s in shared if env.is_skill_enabled(str(s.get("name") or ""), policy=policy))
    private_skills_count = len(env.list_private_skills())
    plugins = [p for p in _list_installed_plugins_safe() if bool(p.get("has_agent_tools"))]
    plugins_total = len(plugins)
    plugins_enabled = sum(
        1
        for p in plugins
        if bool(p.get("enabled")) and env.is_plugin_enabled(str(p.get("id") or ""), global_enabled=True, policy=policy)
    )
    return {
        "skills_enabled": skills_enabled,
        "skills_total": skills_total,
        "private_skills_count": private_skills_count,
        "plugins_enabled": plugins_enabled,
        "plugins_total": plugins_total,
    }


def _enrich_agent_record(
    store: Any, record: Mapping[str, Any], project_id: str | None = None,
    *, catalog: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    aid = str(record.get("agent_id") or DEFAULT_AGENT_ENV_ID)
    env = _agent_env(store, aid, project_id)
    env.ensure_initialized(None if aid == DEFAULT_AGENT_ENV_ID else record)
    soul_text = env.read_soul() or str(record.get("persona_prompt") or "")
    out = dict(record)
    out["soul_md"] = soul_text
    out["soul_sections"] = parse_soul_sections(soul_text)
    out["persona_prompt"] = soul_text
    out["model_profile"] = normalize_model_profile(out.get("model_profile"))
    out["context_policy"] = normalize_context_policy(out.get("context_policy"))
    out["group_policy"] = normalize_group_policy(out.get("group_policy"))
    out["extensions_summary"] = _summarize_extensions(env, catalog)
    return out


@simulations_api_router.get("/agents")
def list_agents(project_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    default_env = _agent_env(store, DEFAULT_AGENT_ENV_ID, project_id)
    default_env.ensure_initialized()
    catalog = _list_catalog_skills_for_env(default_env)
    default_profile = _enrich_agent_record(store, default_env.read_profile(), project_id, catalog=catalog)
    custom_rows = [_enrich_agent_record(store, row, project_id, catalog=catalog) for row in store.list_agents(project_id)]
    return {"project_id": project_id, "default_agent": default_profile, "agents": custom_rows}


@simulations_api_router.get("/agents/{agent_id}")
def get_agent_detail(project_id: str, agent_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    if agent_id == DEFAULT_AGENT_ENV_ID:
        env = _agent_env(store, DEFAULT_AGENT_ENV_ID, project_id)
        env.ensure_initialized()
        return _enrich_agent_record(store, env.read_profile(), project_id)
    record = store.get_agent(project_id, agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "agent_not_found", "message": "未找到该智能体"})
    return _enrich_agent_record(store, record, project_id)


@simulations_api_router.post("/agents", status_code=201)
def create_agent(project_id: str, body: CreateAgentBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    effective_persona = (
        compose_soul_markdown(body.soul_sections)
        if body.soul_sections is not None and not body.persona_prompt
        else body.persona_prompt
    )
    try:
        record = store.create_agent(
            project_id=project_id,
            name=body.name,
            role_kind=body.role_kind,
            avatar_color=body.avatar_color,
            response_style=body.response_style,
            entity_id=body.entity_id,
            persona_prompt=effective_persona,
            model=body.model,
            provider_route=body.provider_route,
            specialties=body.specialties,
            auto_participate=body.auto_participate,
            approval_mode=body.approval_mode,
            allowed_tools=body.allowed_tools,
            enabled_skills=body.enabled_skills,
            enabled_plugins=body.enabled_plugins,
            max_requests=body.max_requests,
            max_output_tokens=body.max_output_tokens,
            max_consecutive_turns=body.max_consecutive_turns,
            run_deadline_seconds=body.run_deadline_seconds,
            verifier_id=body.verifier_id,
            enabled=body.enabled,
            model_profile=body.model_profile,
            context_policy=body.context_policy,
            group_policy=body.group_policy,
        )
        _agent_env(store, record["agent_id"], project_id).ensure_initialized(record)
        return _enrich_agent_record(store, record, project_id)
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.patch("/agents/{agent_id}")
def update_agent(project_id: str, agent_id: str, body: UpdateAgentBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    resolved_persona = body.persona_prompt
    if resolved_persona is None and body.soul_md is not None:
        resolved_persona = body.soul_md
    elif resolved_persona is None and body.soul_sections is not None:
        resolved_persona = compose_soul_markdown(body.soul_sections)

    if agent_id == DEFAULT_AGENT_ENV_ID:
        env = _agent_env(store, DEFAULT_AGENT_ENV_ID, project_id)
        env.ensure_initialized()
        patch: dict[str, Any] = {}
        for field in (
            "name",
            "avatar_color",
            "response_style",
            "entity_id",
            "model",
            "provider_route",
            "approval_mode",
            "allowed_tools",
            "max_requests",
            "max_output_tokens",
            "clear_max_output_tokens",
            "max_consecutive_turns",
            "run_deadline_seconds",
            "clear_run_deadline_seconds",
            "verifier_id",
            "model_profile",
            "context_policy",
            "group_policy",
        ):
            val = getattr(body, field)
            if val is not None and val is not False:
                patch[field] = val
        if resolved_persona is not None:
            patch["persona_prompt"] = resolved_persona
        updated_profile = env.write_profile(patch)
        return _enrich_agent_record(store, updated_profile, project_id)

    try:
        updated = store.update_agent(
            project_id,
            agent_id,
            name=body.name,
            role_kind=body.role_kind,
            avatar_color=body.avatar_color,
            response_style=body.response_style,
            entity_id=body.entity_id,
            persona_prompt=resolved_persona,
            model=body.model,
            provider_route=body.provider_route,
            specialties=body.specialties,
            auto_participate=body.auto_participate,
            approval_mode=body.approval_mode,
            allowed_tools=body.allowed_tools,
            enabled_skills=body.enabled_skills,
            enabled_plugins=body.enabled_plugins,
            max_requests=body.max_requests,
            max_output_tokens=body.max_output_tokens,
            clear_max_output_tokens=body.clear_max_output_tokens,
            max_consecutive_turns=body.max_consecutive_turns,
            run_deadline_seconds=body.run_deadline_seconds,
            clear_run_deadline_seconds=body.clear_run_deadline_seconds,
            verifier_id=body.verifier_id,
            enabled=body.enabled,
            model_profile=body.model_profile,
            context_policy=body.context_policy,
            group_policy=body.group_policy,
        )
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail={"code": "agent_not_found", "message": "未找到该智能体"})
    env = _agent_env(store, agent_id, project_id)
    env.ensure_initialized(updated)
    return _enrich_agent_record(store, updated, project_id)


@simulations_api_router.post("/agents/{agent_id}/test")
async def test_single_agent(project_id: str, agent_id: str, body: AgentTestBody) -> dict[str, Any]:
    """Send one sandbox probe prompt using the exact resolved model, SOUL.md, and verifiers."""
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    env = _env_for_agent(project_id, agent_id)
    record = env.read_profile() if agent_id == DEFAULT_AGENT_ENV_ID else store.get_agent(project_id, agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "agent_not_found", "message": "未找到该智能体"})
    story_store = get_story_store(project_id)
    model_profile = normalize_model_profile(record.get("model_profile"))
    try:
        endpoint = resolve_endpoint_for_agent(
            story_store,
            provider_route=str(record.get("provider_route") or ""),
            model=str(record.get("model") or ""),
            model_profile=model_profile,
        )
    except ProviderUnavailable as exc:
        return {
            "status": "failed",
            "code": "provider_unavailable",
            "message": str(exc),
            "output_text": "",
            "verifier_results": [],
        }

    overlay = build_agent_runtime_overlay(env, agent_record=record)
    max_tokens = model_profile.get("max_output_tokens") or record.get("max_output_tokens") or 512
    provider = OpenAICompatibleProvider(
        base_url=endpoint["base_url"],
        model=endpoint["model"],
        api_key=endpoint["api_key"],
        timeout_seconds=float(endpoint["timeout_seconds"] or 30.0),
        provider_name=endpoint["provider"],
        endpoint_kind=endpoint["endpoint_kind"],
        context_window=endpoint.get("context_window"),
        max_output_tokens=int(max_tokens),
        reasoning_effort=str(endpoint.get("reasoning_effort") or "none"),
        temperature=endpoint.get("temperature"),
        top_p=endpoint.get("top_p"),
    )
    prompt = f"{overlay}\n\n[试聊探测]\n{body.prompt}" if overlay else body.prompt
    req = ModelRequest(task="agent_sandbox_test", prompt=prompt, max_tokens=int(max_tokens), project_id=project_id)
    started = time.monotonic()
    try:
        result = await asyncio.to_thread(provider.generate, req)
    except Exception as exc:
        return {
            "status": "failed",
            "code": "provider_error",
            "provider": endpoint["provider"],
            "model": endpoint["model"],
            "fallback_used": bool(endpoint.get("fallback_used")),
            "fallback_from": endpoint.get("fallback_from") or "",
            "latency_ms": int((time.monotonic() - started) * 1000),
            "message": str(exc),
            "output_text": "",
            "verifier_results": [],
        }
    output_text = str(result.text or "").strip()
    verifier_results = run_agent_verifiers(output_text, str(record.get("verifier_id") or ""))
    return {
        "status": "succeeded",
        "provider": endpoint["provider"],
        "model": endpoint["model"],
        "resolution_source": endpoint.get("resolution_source") or "global_default",
        "fallback_used": bool(endpoint.get("fallback_used")),
        "fallback_from": endpoint.get("fallback_from") or "",
        "latency_ms": int((time.monotonic() - started) * 1000),
        "usage": dict(result.usage) if isinstance(getattr(result, "usage", None), Mapping) else None,
        "output_text": output_text,
        "verifier_results": verifier_results,
    }


@simulations_api_router.get("/agents/{agent_id}/export")
def export_agent_config(
    project_id: str,
    agent_id: str,
    include_memory: bool = Query(False),
    include_skills: bool = Query(False),
) -> dict[str, Any]:
    """Export agent config v2 (NEVER exports API keys or secrets)."""
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    env = _env_for_agent(project_id, agent_id)
    record = env.read_profile() if agent_id == DEFAULT_AGENT_ENV_ID else store.get_agent(project_id, agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "agent_not_found", "message": "未找到该智能体"})
    soul_text = env.read_soul() or str(record.get("persona_prompt") or "")
    payload: dict[str, Any] = {
        "schema_version": 2,
        "name": record.get("name"),
        "role_kind": record.get("role_kind", "analyst"),
        "avatar_color": record.get("avatar_color", "accent"),
        "response_style": record.get("response_style", "default"),
        "entity_id": record.get("entity_id", ""),
        "persona_prompt": soul_text,
        "soul_md": soul_text,
        "model": record.get("model", ""),
        "provider_route": record.get("provider_route", ""),
        "model_profile": normalize_model_profile(record.get("model_profile")),
        "context_policy": normalize_context_policy(record.get("context_policy")),
        "group_policy": normalize_group_policy(record.get("group_policy")),
        "specialties": list(record.get("specialties") or []),
        "auto_participate": record.get("auto_participate", True),
        "approval_mode": record.get("approval_mode", "inherit"),
        "allowed_tools": list(record.get("allowed_tools") or ()),
        "max_requests": int(record.get("max_requests") or 8),
        "max_output_tokens": record.get("max_output_tokens"),
        "max_consecutive_turns": int(record.get("max_consecutive_turns") or 3),
        "run_deadline_seconds": record.get("run_deadline_seconds"),
        "verifier_id": record.get("verifier_id", ""),
        "enabled": bool(record.get("enabled", True)),
        "extensions": env.read_extensions(),
    }
    if include_memory:
        payload["memory"] = {
            "working_md": env.read_working_memory(),
            "facts": env.list_facts(),
        }
    if include_skills:
        payload["private_skills"] = env.export_private_skills()
    return payload


@simulations_api_router.post("/agents/import", status_code=201)
def import_agent_config(project_id: str, body: ImportAgentBody) -> dict[str, Any]:
    """Import v1 or v2 agent JSON cleanly, restoring extensions, SOUL.md, and optional memory/skills."""
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    data = body.payload if isinstance(body.payload, Mapping) else {}
    name = str(data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail={"code": "invalid_agent_name", "message": "缺少有效的 name 字段"})
    soul_text = str(data.get("soul_md") if data.get("soul_md") is not None else data.get("persona_prompt") or "")
    try:
        record = store.create_agent(
            project_id=project_id,
            name=name,
            role_kind=str(data.get("role_kind") or "analyst"),
            avatar_color=str(data.get("avatar_color") or "accent"),
            response_style=str(data.get("response_style") or "default"),
            entity_id=str(data.get("entity_id") or ""),
            persona_prompt=soul_text,
            model=str(data.get("model") or ""),
            provider_route=str(data.get("provider_route") or ""),
            specialties=data.get("specialties") if isinstance(data.get("specialties"), list) else [],
            auto_participate=data.get("auto_participate", True) is True,
            approval_mode=str(data.get("approval_mode") or "inherit"),
            allowed_tools=list(data.get("allowed_tools") or ()) if isinstance(data.get("allowed_tools"), list) else [],
            max_requests=int(data.get("max_requests") or 8),
            max_output_tokens=int(data["max_output_tokens"]) if isinstance(data.get("max_output_tokens"), (int, float)) else None,
            max_consecutive_turns=int(data.get("max_consecutive_turns") or 3),
            run_deadline_seconds=int(data["run_deadline_seconds"]) if isinstance(data.get("run_deadline_seconds"), (int, float)) else None,
            verifier_id=str(data.get("verifier_id") or ""),
            enabled=bool(data.get("enabled", True)),
            model_profile=data.get("model_profile") if isinstance(data.get("model_profile"), Mapping) else None,
            context_policy=data.get("context_policy") if isinstance(data.get("context_policy"), Mapping) else None,
            group_policy=data.get("group_policy") if isinstance(data.get("group_policy"), Mapping) else None,
        )
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_agent_payload", "message": str(exc)}) from exc

    new_env = None
    try:
        env = _agent_env(store, record["agent_id"], project_id)
        if not env.root.exists():
            new_env = env
        env.ensure_initialized(record)
        # Resolve any private names before checking the new agent's built-in pins.
        private_skills = data.get("private_skills")
        if isinstance(private_skills, list):
            for sk in private_skills[:20]:
                if isinstance(sk, Mapping) and sk.get("name"):
                    try:
                        env.import_private_skill(str(sk["name"]), str(sk.get("content") or ""))
                    except ValueError:
                        pass
        ext = data.get("extensions")
        if isinstance(ext, Mapping):
            policy = AgentExtensionsBody.model_validate(ext)
            env.write_extensions(**policy.model_dump(exclude_unset=True))
        elif isinstance(data.get("enabled_skills"), list) or isinstance(data.get("enabled_plugins"), list):
            env.write_extensions(
                enabled_skills=data.get("enabled_skills") if isinstance(data.get("enabled_skills"), list) else None,
                enabled_plugins=data.get("enabled_plugins") if isinstance(data.get("enabled_plugins"), list) else None,
            )
        mem = data.get("memory")
        if isinstance(mem, Mapping):
            if isinstance(mem.get("working_md"), str):
                env.write_working_memory(mem["working_md"])
            if isinstance(mem.get("facts"), list):
                for fact in mem["facts"][:50]:
                    if isinstance(fact, Mapping) and str(fact.get("text") or "").strip():
                        env.add_fact(str(fact["text"]), kind=str(fact.get("kind") or "constraint"))
    except (SimulationValidationError, ValueError, TypeError) as exc:
        store.delete_agent(project_id, record["agent_id"])
        if new_env is not None:
            new_env.remove()
        code = exc.code if isinstance(exc, SimulationValidationError) else "invalid_agent_payload"
        msg = exc.message if isinstance(exc, SimulationValidationError) else str(exc)
        raise HTTPException(status_code=422, detail={"code": code, "message": msg}) from exc
    return _enrich_agent_record(store, record, project_id)


@simulations_api_router.delete("/agents/{agent_id}")
def delete_agent(project_id: str, agent_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    if agent_id == DEFAULT_AGENT_ENV_ID:
        raise HTTPException(status_code=405, detail={"code": "cannot_delete_default", "message": "默认主智能体不可删除"})
    store = simulation_store_for_runtime()
    deleted = store.delete_agent(project_id, agent_id)
    if not deleted:
        raise HTTPException(status_code=404, detail={"code": "agent_not_found", "message": "未找到该智能体"})
    try:
        _agent_env(store, agent_id, project_id).remove()
    except ValueError:
        pass
    return {"deleted": True, "agent_id": agent_id}


def _env_for_agent(project_id: str, agent_id: str):
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    if agent_id != DEFAULT_AGENT_ENV_ID:
        record = store.get_agent(project_id, agent_id)
        if record is None:
            raise HTTPException(status_code=404, detail={"code": "agent_not_found", "message": "未找到该智能体"})
        env = _agent_env(store, agent_id, project_id)
        env.ensure_initialized(record)
        return env
    env = _agent_env(store, DEFAULT_AGENT_ENV_ID, project_id)
    env.ensure_initialized()
    return env


@simulations_api_router.get("/agents/{agent_id}/environment")
def get_agent_environment(project_id: str, agent_id: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    return {"project_id": project_id, **env.inspect()}


@simulations_api_router.get("/agents/{agent_id}/prompt-preview")
def get_agent_prompt_preview(project_id: str, agent_id: str) -> dict[str, Any]:
    """Preview the effective assembled system prompt for an agent with char/token breakdown."""
    from ...agent_harness import DEFAULT_INSTRUCTIONS, instructions_for
    from ...agent_tools import AgentToolContext
    from ...context_builder import estimate_context_tokens

    store = simulation_store_for_runtime()
    env = _env_for_agent(project_id, agent_id)
    record = env.read_profile() if agent_id == DEFAULT_AGENT_ENV_ID else store.get_agent(project_id, agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "agent_not_found", "message": "未找到该智能体"})
    is_default = agent_id == DEFAULT_AGENT_ENV_ID
    ext_policy = env.read_extensions()
    overlay = build_agent_runtime_overlay(env, agent_record=record, skip_working_memory=is_default)
    approval_mode = str(record.get("approval_mode") or "inherit").strip().lower()
    if approval_mode not in {"ask", "auto", "full"}:
        approval_mode = "auto"

    ctx = AgentToolContext(
        project_id=project_id,
        session_id="prompt-preview",
        turn_id="preview",
        run_id="preview",
        attempt_id="preview",
        store=get_story_store(project_id),
        notes_root=str(env.vault_root),
        workspace_root=str(env.vault_root),
        authorization_mode=approval_mode,
        context_snapshot={
            "_agent_skills_mode": ext_policy["skills_mode"],
            "_agent_enabled_skills": list(ext_policy["enabled_skills"]),
            "_agent_disabled_skills": list(ext_policy["disabled_skills"]),
        },
    )
    full_prompt = instructions_for(ctx, agent_overlay=overlay)
    core_only = instructions_for(ctx, agent_overlay="")
    core_len = len(DEFAULT_INSTRUCTIONS)
    sections = [
        {
            "id": "core",
            "label": "核心协议与授权边界（不可覆写）",
            "chars": core_len,
            "tokens": estimate_context_tokens(DEFAULT_INSTRUCTIONS),
            "content": DEFAULT_INSTRUCTIONS,
        },
        {
            "id": "agent_overlay",
            "label": "身份、写作指令、风格和长期记忆",
            "chars": len(overlay),
            "tokens": estimate_context_tokens(overlay) if overlay else 0,
            "content": overlay,
        },
        {
            "id": "runtime_and_skills",
            "label": "动态路由规则与已启用技能索引",
            "chars": max(0, len(core_only) - core_len),
            "tokens": estimate_context_tokens(core_only[core_len:]) if len(core_only) > core_len else 0,
            "content": core_only[core_len:].strip(),
        },
    ]
    return {
        "project_id": project_id,
        "agent_id": agent_id,
        "precedence": "active workflow contract > authorization mode > tool/safety protocol > SOUL.md & style preferences",
        "agent_overlay": overlay,
        "full_prompt": full_prompt,
        "char_count": len(full_prompt),
        "estimated_tokens": estimate_context_tokens(full_prompt),
        "sections": sections,
    }


@simulations_api_router.get("/agents/{agent_id}/environment/files/{rel_path:path}")
def read_agent_environment_file(project_id: str, agent_id: str, rel_path: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    try:
        return {"project_id": project_id, "agent_id": agent_id, **env.read_env_file(rel_path)}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": "file_not_found", "message": f"文件不存在：{rel_path}"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_file_path", "message": str(exc)}) from exc


@simulations_api_router.post("/agents/{agent_id}/environment/reset-workspace")
def reset_agent_workspace(project_id: str, agent_id: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    env.clear_workspace()
    return {"project_id": project_id, **env.inspect()}


@simulations_api_router.get("/agents/{agent_id}/memory")
def get_agent_memory(project_id: str, agent_id: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    return {
        "project_id": project_id,
        "agent_id": agent_id,
        "working_md": env.read_working_memory(),
        "facts": env.list_facts(),
    }


@simulations_api_router.put("/agents/{agent_id}/memory")
def put_agent_memory(project_id: str, agent_id: str, body: WorkingMemoryBody) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    try:
        saved = env.write_working_memory(body.working_md)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_memory", "message": str(exc)}) from exc
    return {
        "project_id": project_id,
        "agent_id": agent_id,
        "working_md": saved,
        "facts": env.list_facts(),
    }


@simulations_api_router.post("/agents/{agent_id}/memory/facts", status_code=201)
def add_agent_fact(project_id: str, agent_id: str, body: AddFactBody) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    try:
        return env.add_fact(body.text, kind=body.kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_fact", "message": str(exc)}) from exc


@simulations_api_router.delete("/agents/{agent_id}/memory/facts/{fact_id}")
def delete_agent_fact(project_id: str, agent_id: str, fact_id: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    if not env.delete_fact(fact_id):
        raise HTTPException(status_code=404, detail={"code": "fact_not_found", "message": "未找到该记忆条目"})
    return {"deleted": True, "fact_id": fact_id}


@simulations_api_router.post("/agents/{agent_id}/memory/clear")
def clear_agent_memory(project_id: str, agent_id: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    env.clear_memory()
    return {"project_id": project_id, "agent_id": agent_id, "working_md": "", "facts": []}


@simulations_api_router.get("/agents/{agent_id}/skills")
def list_agent_private_skills(project_id: str, agent_id: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    return {"project_id": project_id, "agent_id": agent_id, "skills": env.list_private_skills()}


def _list_catalog_skills_for_env(env: AgentEnvironment) -> list[dict[str, Any]]:
    try:
        return env.list_shared_skills()
    except Exception:
        return []


def _list_installed_plugins_safe() -> list[dict[str, Any]]:
    try:
        from ...plugin_host import get_plugin_manager

        return [dict(item) for item in get_plugin_manager().list_plugins()]
    except Exception:
        return []


def _build_extensions_payload(project_id: str, agent_id: str, env: AgentEnvironment) -> dict[str, Any]:
    catalog = _list_catalog_skills_for_env(env)
    policy = env.read_extensions(catalog=catalog)
    private_skills = env.list_private_skills()
    private_names = {str(item.get("name") or "") for item in private_skills}
    shared_skills = []
    for item in catalog:
        name = str(item.get("name") or "")
        if not name:
            continue
        shared_skills.append(
            {
                "name": name,
                "description": str(item.get("description") or ""),
                "source": str(item.get("source") or "project"),
                "category": str(item.get("category") or "unclassified"),
                "enabled": env.is_skill_enabled(name, policy=policy),
                "installed_private": name in private_names,
            }
        )
    plugins = []
    for item in _list_installed_plugins_safe():
        pid = str(item.get("id") or "")
        if not pid:
            continue
        global_enabled = bool(item.get("enabled"))
        scope = str(item.get("scope") or "global")
        has_agent_tools = bool(item.get("has_agent_tools"))
        agent_enabled = env.is_plugin_enabled(pid, global_enabled=True, policy=policy) if has_agent_tools else global_enabled
        plugins.append(
            {
                "id": pid,
                "name": str(item.get("name") or pid),
                "version": str(item.get("version") or ""),
                "publisher": str(item.get("publisher") or ""),
                "permissions": list(item.get("permissions") or []),
                "scope": scope,
                "has_agent_tools": has_agent_tools,
                "global_enabled": global_enabled,
                "agent_enabled": agent_enabled,
                "effective_enabled": bool(global_enabled and agent_enabled) if has_agent_tools else global_enabled,
            }
        )
    return {
        "project_id": project_id,
        "agent_id": agent_id,
        "is_default": agent_id == DEFAULT_AGENT_ENV_ID,
        **policy,
        "skills": shared_skills,
        "private_skills": private_skills,
        "plugins": plugins,
    }


@simulations_api_router.get("/agents/{agent_id}/extensions")
def get_agent_extensions(project_id: str, agent_id: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    return _build_extensions_payload(project_id, agent_id, env)


@simulations_api_router.put("/agents/{agent_id}/extensions")
def put_agent_extensions(
    project_id: str,
    agent_id: str,
    body: AgentExtensionsBody,
) -> dict[str, Any]:
    store = simulation_store_for_runtime()
    env = _env_for_agent(project_id, agent_id)
    try:
        updated = env.write_extensions(**body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_extensions", "message": str(exc)}) from exc
    if agent_id != DEFAULT_AGENT_ENV_ID:
        store.update_agent(
            project_id,
            agent_id,
            enabled_skills=updated["enabled_skills"],
            enabled_plugins=updated["enabled_plugins"],
        )
    return _build_extensions_payload(project_id, agent_id, env)


@simulations_api_router.post("/agents/{agent_id}/skills/{skill_name}/install-private", status_code=201)
def install_agent_private_skill_from_catalog(
    project_id: str,
    agent_id: str,
    skill_name: str,
) -> dict[str, Any]:
    from ...agent_skills import SkillError, SkillRuntime
    from ...plugin_host import plugin_skill_mounts

    env = _env_for_agent(project_id, agent_id)
    try:
        runtime = SkillRuntime(env.vault_root, plugin_skills=plugin_skill_mounts())
        record = runtime._find_record(skill_name, require_available_tools=False)
        installed = env.install_private_skill_copy(record.name, record.directory)
    except (SkillError, ValueError) as exc:
        raise HTTPException(status_code=404 if "not found" in str(exc).lower() else 422, detail={"code": "skill_install_failed", "message": str(exc)}) from exc
    return {"project_id": project_id, "agent_id": agent_id, "skill": installed}


@simulations_api_router.post("/agents/{agent_id}/skills/install-archive", status_code=201)
async def install_agent_private_skill_archive(
    project_id: str,
    agent_id: str,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    data = await file.read(MAX_PRIVATE_SKILL_ARCHIVE_BYTES + 1)
    if len(data) > MAX_PRIVATE_SKILL_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail={"code": "too_large", "message": "技能压缩包超过 5 MB 上限"})
    try:
        installed = env.install_private_skill_archive(data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_skill_archive", "message": str(exc)}) from exc
    return {"project_id": project_id, "agent_id": agent_id, "skill": installed}


@simulations_api_router.put("/agents/{agent_id}/skills/{skill_name}")
def put_agent_private_skill(
    project_id: str,
    agent_id: str,
    skill_name: str,
    body: PrivateSkillBody,
) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    try:
        return env.write_private_skill(skill_name, body.content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_skill_name", "message": str(exc)}) from exc


@simulations_api_router.delete("/agents/{agent_id}/skills/{skill_name}")
def delete_agent_private_skill(project_id: str, agent_id: str, skill_name: str) -> dict[str, Any]:
    env = _env_for_agent(project_id, agent_id)
    if not env.delete_private_skill(skill_name):
        raise HTTPException(status_code=404, detail={"code": "skill_not_found", "message": "未找到该私有技能"})
    return {"deleted": True, "name": skill_name}


@simulations_api_router.get("/summary")
def get_workspace_summary(project_id: str) -> dict[str, Any]:
    """Read-only aggregate badge counts for the global navigation rail."""
    _require_project_exists(project_id)
    sim_store = simulation_store_for_runtime()
    rooms = sim_store.list_bindings(project_id)
    blueprint_pending = 0
    canon_pending = 0
    proposals_available = True
    try:
        story_store = get_story_store(project_id)
        bp_payload = story_store.blueprint_service().pending_proposals(limit=100)
        if isinstance(bp_payload, Mapping):
            rows = bp_payload.get("proposals")
            blueprint_pending = len(rows) if isinstance(rows, list) else 0
        canon_rows = story_store.list_proposals(status="pending")
        canon_pending = len(canon_rows) if isinstance(canon_rows, list) else 0
    except Exception:
        proposals_available = False
    return {
        "project_id": project_id,
        "simulation_rooms_count": len(rooms),
        "pending_blueprint_proposals_count": blueprint_pending,
        "pending_canon_proposals_count": canon_pending,
        "pending_proposals_total": blueprint_pending + canon_pending,
        "proposals_available": proposals_available,
    }


@simulations_api_router.get("")
def list_rooms(project_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    return {"project_id": project_id, "rooms": store.list_bindings(project_id)}


@simulations_api_router.post("", status_code=201)
async def create_room(project_id: str, body: CreateSimulationBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.create_room(
            project_id=project_id,
            title=body.title,
            room_mode=body.room_mode,
            topology_kind=body.topology_kind,
            max_rounds=body.max_rounds,
            cast=body.cast,
            chapter_id=body.chapter_id,
            source_sandbox_id=body.source_sandbox_id,
            scene_goal=body.scene_goal,
            director_rules=body.director_rules,
            preset_id=body.preset_id,
            initial_secrets=body.initial_secrets,
        )
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.get("/{group_id}")
async def get_room(project_id: str, group_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    binding = store.get_binding(project_id, group_id)
    if binding is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    snapshot = await store.groups.read_snapshot(project_id, group_id)
    live_progress = _runner_for(project_id).get_live_progress(project_id, group_id)
    paused_actors: list[str] = []
    try:
        from yanxu_harness.tasks import TaskStatus

        for actor in await store.control.read_actors(project_id, group_id):
            if not actor.task_id:
                continue
            task = await store.control.read_task(actor.task_id)
            if task is not None and task.status is TaskStatus.PAUSED:
                paused_actors.append(actor.actor_id)
    except Exception:
        pass
    return {
        **binding,
        "turn_seq": snapshot.turn_seq if snapshot else 0,
        "group_status": snapshot.status.value if snapshot else binding["status"],
        "breaker_tripped_reason": snapshot.breaker.tripped_reason if snapshot else "",
        "live_progress": live_progress,
        "paused_actors": sorted(paused_actors),
    }


@simulations_api_router.delete("/{group_id}")
async def delete_room(project_id: str, group_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    store = simulation_store_for_runtime()
    runner = _runner_for(project_id)
    from ...agent_simulation_runner import (
        _ACTIVE_RUN_LOCK,
        _SHARED_ACTIVE_RUNS,
        _SHARED_CHAT_RESULTS,
        _SHARED_FAILED_RUNS,
        _SHARED_LIVE_PROGRESS,
        _runner_key,
    )

    key = _runner_key(store, project_id, group_id)
    if key in _SHARED_ACTIVE_RUNS:
        await runner.stop_chat(project_id=project_id, group_id=group_id)
        for _ in range(20):
            if key not in _SHARED_ACTIVE_RUNS:
                break
            await asyncio.sleep(0.05)
        if key in _SHARED_ACTIVE_RUNS:
            raise HTTPException(
                status_code=409,
                detail={"code": "simulation_busy", "message": "房间仍在停止中，请稍后再删除"},
            )
    deleted = store.delete_binding(project_id, group_id)
    if not deleted:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    with _ACTIVE_RUN_LOCK:
        _SHARED_LIVE_PROGRESS.pop(key, None)
        _SHARED_FAILED_RUNS.pop(key, None)
        for cache_key in [k for k in _SHARED_CHAT_RESULTS if k[:3] == key]:
            _SHARED_CHAT_RESULTS.pop(cache_key, None)
    return {"deleted": True, "group_id": group_id}


@simulations_api_router.patch("/{group_id}")
async def update_room(project_id: str, group_id: str, body: UpdateRoomBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.update_room(
            project_id=project_id,
            group_id=group_id,
            title=body.title,
            scene_goal=body.scene_goal,
            director_rules=body.director_rules,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/messages")
async def send_group_chat_message(
    project_id: str,
    group_id: str,
    body: SendGroupChatMessageBody,
) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.send_message(
            project_id=project_id,
            group_id=group_id,
            text=body.text,
            mention_actor_ids=body.mention_actor_ids,
            client_message_id=body.client_message_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except GroupChatBusy as exc:
        raise HTTPException(status_code=409, detail={"code": "group_chat_busy", "message": str(exc)}) from exc
    except GroupChatConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "group_chat_conflict", "message": str(exc)}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/messages/retry")
async def retry_group_chat_message(project_id: str, group_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.retry_message(project_id=project_id, group_id=group_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except GroupChatBusy as exc:
        raise HTTPException(status_code=409, detail={"code": "group_chat_busy", "message": str(exc)}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/stop")
async def stop_group_chat(project_id: str, group_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    if runner.store.get_binding(project_id, group_id) is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    return await runner.stop_chat(project_id=project_id, group_id=group_id)


@simulations_api_router.post("/{group_id}/run/stream")
async def run_room_stream(
    request: Request,
    project_id: str,
    group_id: str,
    body: RunSimulationBody | None = None,
) -> StreamingResponse:
    """Incrementally step a simulation room over SSE so reasoning models do not hit single-POST timeouts."""
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    binding = runner.store.get_binding(project_id, group_id)
    if binding is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    max_rounds = max(1, int(binding.get("max_rounds") or 4))
    cast_len = max(1, len(binding.get("cast") or ()))
    requested = int(body.max_steps) if body is not None and body.max_steps else min(48, max_rounds * cast_len)
    limit = max(1, min(requested, 48))

    async def _gen():
        steps_executed = 0
        final_status = "incomplete"
        final_error = ""
        last_turn_seq = 0
        breaker_tripped = False
        try:
            for step_idx in range(limit):
                if await request.is_disconnected():
                    await runner.cancel(project_id=project_id, group_id=group_id)
                    final_status = "cancelled"
                    break
                result = await runner.step(project_id=project_id, group_id=group_id)
                steps_executed += 1
                last_turn_seq = int(result.get("turn_seq") or last_turn_seq)
                breaker_tripped = bool(result.get("breaker_tripped"))
                payload = json.dumps(
                    {"step": step_idx + 1, "limit": limit, **result},
                    ensure_ascii=False,
                    default=str,
                )
                yield f"event: step\ndata: {payload}\n\n"
                if result.get("status") == "failed":
                    final_status = "failed"
                    final_error = str(result.get("error") or "")
                    break
                if result.get("status") == "cancelled":
                    final_status = "cancelled"
                    break
                if breaker_tripped or result.get("group_status") in {"completed", "converged", "closed", "paused"}:
                    final_status = str(result.get("group_status") or "completed")
                    break
            else:
                final_status = "incomplete"
        except Exception as exc:
            final_status = "failed"
            final_error = str(exc) or type(exc).__name__
        done = json.dumps(
            {
                "status": final_status,
                "error": final_error,
                "group_id": group_id,
                "steps_executed": steps_executed,
                "turn_seq": last_turn_seq,
                "breaker_tripped": breaker_tripped,
            },
            ensure_ascii=False,
            default=str,
        )
        yield f"event: done\ndata: {done}\n\n"

    return StreamingResponse(_gen(), media_type="text/event-stream")


@simulations_api_router.post("/{group_id}/run")
async def run_room(project_id: str, group_id: str, body: RunSimulationBody | None = None) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.run(
            project_id=project_id,
            group_id=group_id,
            max_steps=(body.max_steps if body is not None else None),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except GroupChatBusy as exc:
        raise HTTPException(status_code=409, detail={"code": "simulation_busy", "message": str(exc)}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/cancel")
async def cancel_room(project_id: str, group_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    if runner.store.get_binding(project_id, group_id) is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    return await runner.cancel(project_id=project_id, group_id=group_id)


@simulations_api_router.get("/{group_id}/events/stream")
async def stream_room_events(
    request: Request,
    project_id: str,
    group_id: str,
    include_private: bool = False,
    reader_actor_id: str = "",
    max_events: int = 50,
    poll_seconds: float = 0.0,
) -> StreamingResponse:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    if runner.store.get_binding(project_id, group_id) is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})

    async def _gen():
        seen: set[tuple[str, int]] = set()
        emitted = 0
        cap = max(1, min(int(max_events), 500))
        deadline = asyncio.get_running_loop().time() + max(0.0, min(float(poll_seconds), 30.0))
        while True:
            if await request.is_disconnected():
                return
            events = await runner.read_stage_events(
                project_id=project_id,
                group_id=group_id,
                include_private=include_private,
                reader_actor_id=reader_actor_id,
            )
            for ev in events:
                sig = (str(ev.get("key") or ""), int(ev.get("revision") or 0))
                if sig in seen:
                    continue
                seen.add(sig)
                data = json.dumps(ev, ensure_ascii=False, default=str)
                yield f"event: stage_event\ndata: {data}\n\n"
                emitted += 1
                if emitted >= cap:
                    yield "event: end\ndata: {}\n\n"
                    return
            if asyncio.get_running_loop().time() >= deadline:
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(0.25)

    return StreamingResponse(_gen(), media_type="text/event-stream")


@simulations_api_router.get("/{group_id}/events")
async def get_room_events(
    project_id: str,
    group_id: str,
    include_private: bool = False,
    reader_actor_id: str = "",
) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    if runner.store.get_binding(project_id, group_id) is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    events = await runner.read_stage_events(
        project_id=project_id,
        group_id=group_id,
        include_private=include_private,
        reader_actor_id=reader_actor_id,
    )
    return {"project_id": project_id, "group_id": group_id, "events": events}


@simulations_api_router.post("/{group_id}/step")
async def step_room(project_id: str, group_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.step(project_id=project_id, group_id=group_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except GroupChatBusy as exc:
        raise HTTPException(status_code=409, detail={"code": "simulation_busy", "message": str(exc)}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/interject")
async def interject_room(project_id: str, group_id: str, body: InterjectBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.inject_moderator_message(
            project_id=project_id,
            group_id=group_id,
            text=body.text,
            to_actor_ids=body.to_actor_ids,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/pause")
async def pause_actor(project_id: str, group_id: str, body: ActorControlBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.pause_actor(project_id=project_id, group_id=group_id, actor_id=body.actor_id, reason=body.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/resume")
async def resume_actor(project_id: str, group_id: str, body: ActorControlBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.resume_actor(project_id=project_id, group_id=group_id, actor_id=body.actor_id, reason=body.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/rewind")
async def rewind_room(project_id: str, group_id: str, body: RewindBody) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    try:
        return await runner.rewind_to_turn(project_id=project_id, group_id=group_id, target_turn_seq=body.target_turn_seq)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"}) from exc
    except SimulationValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message}) from exc


@simulations_api_router.post("/{group_id}/converge")
async def converge_room(project_id: str, group_id: str) -> dict[str, Any]:
    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    binding = runner.store.get_binding(project_id, group_id)
    if binding is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    events = await runner.read_stage_events(project_id=project_id, group_id=group_id, include_private=True)
    stage_entries = [event["value"] for event in events if event["key"].startswith(("turn:", "interjection:"))]
    draft = build_convergence_draft(binding=binding, stage_entries=stage_entries)
    prose_prompt = build_prose_writing_prompt(draft, book_blueprint=_build_book_blueprint(project_id))
    return {"draft": draft, "prose_prompt": prose_prompt}


@simulations_api_router.post("/{group_id}/converge/propose-blueprint")
async def propose_blueprint_from_convergence(
    project_id: str,
    group_id: str,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage converged simulation beats as a status='proposed' chapter blueprint proposal."""
    import uuid
    import hashlib

    _require_project_exists(project_id)
    runner = _runner_for(project_id)
    binding = runner.store.get_binding(project_id, group_id)
    if binding is None:
        raise HTTPException(status_code=404, detail={"code": "simulation_not_found", "message": "未找到该推演室"})
    payload = body if isinstance(body, Mapping) else {}
    chapter_id = str(payload.get("chapter_id") or binding.get("chapter_id") or "").strip()
    if not chapter_id:
        raise HTTPException(
            status_code=422,
            detail={"code": "chapter_required", "message": "当前推演室未绑定章节，无法生成章节蓝图提案。"},
        )
    events = await runner.read_stage_events(project_id=project_id, group_id=group_id, include_private=True)
    stage_entries = [event["value"] for event in events if event["key"].startswith(("turn:", "interjection:"))]
    draft = build_convergence_draft(binding=binding, stage_entries=stage_entries)
    beats = [dict(b) for b in (draft.get("scene_beats") or ()) if isinstance(b, Mapping)]
    if not beats:
        raise HTTPException(
            status_code=422,
            detail={"code": "empty_beats", "message": "尚无可供提炼的推演发言。"},
        )

    story_store = get_story_store(project_id)
    service = story_store.blueprint_service()
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    base_content = dict(current["content"])
    existing_beats = [dict(b) for b in (base_content.get("scene_beats") or ()) if isinstance(b, Mapping)]
    seen_ids = {str(b.get("id") or "") for b in existing_beats if b.get("id")}
    for beat in beats:
        bid = str(beat.get("id") or beat.get("beat_id") or "").strip()
        if not bid or bid in seen_ids:
            bid = f"sim_{uuid.uuid4().hex[:12]}"
        beat_kind = str(beat.get("beat_kind") or "conflict").strip().lower()
        if beat_kind not in {"opening", "conflict", "reveal", "hook"}:
            beat_kind = "conflict"
        existing_beats.append(
            {
                "id": bid,
                "beat_kind": beat_kind,
                "title": str(beat.get("title") or "").strip(),
                "active_entity_id": str(beat.get("active_entity_id") or "").strip(),
                "subtext": str(beat.get("subtext") or "").strip(),
            }
        )
        seen_ids.add(bid)
    base_content["scene_beats"] = existing_beats

    operation_id = str(payload.get("operation_id") or f"sim-prop-{uuid.uuid4().hex[:16]}").strip()
    source_hash = hashlib.sha256(
        json.dumps(beats, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    staged = service.stage_proposal(
        target_snapshot=current["target_ref"],
        content=base_content,
        source={
            "kind": "simulation_stage",
            "id": group_id,
            "hash": source_hash,
        },
        operation_id=operation_id,
    )
    return {
        "group_id": group_id,
        "chapter_id": chapter_id,
        "scene_beats_added": len(beats),
        "proposal": staged["proposal"],
    }
