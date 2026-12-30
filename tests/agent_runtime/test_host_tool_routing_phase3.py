"""Regression tests for Stage 3 architecture governance & design-debt cleanup."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from backend.agent_core.types import AssistantMessage, StopReason, TextContent
from backend.agent_environment import AGENT_CAPABILITY_TOOL_MAP
from backend.agent_runtime.decision_model_router import (
    DecisionModelSemanticRouter,
    _PHASES,
)
from backend.agent_runtime.extensions import EXTENSIONS
from backend.agent_runtime.runner import CoreHarness
from backend.agent_service import AgentService
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_routing import (
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    analyze_agent_tool_routing,
    route_agent_tools,
)
from backend.agent_tools import build_story_tool_registry
from backend.semantic_routing_settings import update_semantic_routing_settings
from backend.story_state import StoryStateStore


class _FakeStore:
    def list_proposals(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    def chapter_id_by_note_path(self) -> dict[str, str]:
        return {}


def _make_context(tmp_path: Path, **overrides: Any) -> AgentToolContext:
    kwargs: dict[str, Any] = dict(
        project_id="proj-1",
        session_id="sess-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="att-1",
        store=_FakeStore(),
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
    )
    kwargs.update(overrides)
    return AgentToolContext(**kwargs)


# ---------------------------------------------------------------------------
# 1. [#6 + #11] ToolExposureController & strongly-typed ToolExposureState
# ---------------------------------------------------------------------------


def test_tool_exposure_controller_and_typed_state(tmp_path: Path):
    from backend.agent_runtime.tool_exposure_controller import (
        ToolExposureController,
        ToolExposureRuntimeState,
        ToolExposureState,
    )

    registry = build_story_tool_registry()
    controller = ToolExposureController(
        registry=registry,
        enabled_extensions=None,
        routing_mode="routed",
        routing_strategy="rules",
        semantic_priority="rules_first",
        semantic_router=None,
        model_provider=lambda: None,
    )
    ctx = _make_context(
        tmp_path,
        available_tool_names=frozenset(d.name for d in registry.visible_definitions()),
    )
    exposed, tools, manifest = asyncio.run(
        controller.prepare_exposure(ctx, "读取第十二章")
    )
    state = ToolExposureState(manifest=manifest, tool_context=exposed)
    assert state.manifest is manifest
    assert state.tool_context is exposed
    # Dict-style backward compatibility.
    assert state["manifest"] is manifest
    assert state.get("capability_status_rows") == []
    assert "manifest" in state

    rt = ToolExposureRuntimeState.from_mapping(
        exposed.context_snapshot["_tool_routing_runtime_state"]
    )
    assert rt.exposure_version == manifest.exposure_version
    assert rt.discovery_calls == 0

    guidance = ToolExposureController.tool_not_found_guidance("nonexistent_tool", state)
    assert guidance is not None
    assert "nonexistent_tool" in guidance

    # CoreHarness delegates to its controller.
    harness = CoreHarness(registry, stream_fn=None, routing_mode="routed")
    assert isinstance(harness._exposure_controller, ToolExposureController)
    assert tools


# ---------------------------------------------------------------------------
# 2. [#7] Unified tool capability mapping & cross-catalog consistency guard
# ---------------------------------------------------------------------------


def test_agent_capability_tool_map_is_derived_and_has_no_legacy_or_unknown_tools():
    from backend.agent_runtime.extensions import HOST_MANAGED_EXTERNAL_CATEGORIES

    registry = build_story_tool_registry()
    non_legacy = {d.name for d in registry.definitions() if not d.legacy}
    routable = {name for cap in ROUTING_CAPABILITIES for name in cap.tool_names}

    for cap_key, tool_names in AGENT_CAPABILITY_TOOL_MAP.items():
        unknown = tool_names - non_legacy
        assert not unknown, f"{cap_key} contains unknown/legacy tools: {sorted(unknown)}"
        unrouted = tool_names - routable
        assert not unrouted, f"{cap_key} contains tools missing from ROUTING_CAPABILITIES: {sorted(unrouted)}"

    # Confirm explicit host-managed external categories boundary.
    assert {"plugin", "mcp.external"} <= HOST_MANAGED_EXTERNAL_CATEGORIES
    ext_prefixes = tuple(p for ext in EXTENSIONS for p in ext.category_prefixes)
    for ext_cat in HOST_MANAGED_EXTERNAL_CATEGORIES:
        assert not ext_cat.startswith(ext_prefixes)

    # Confirm legacy stale entries are gone.
    assert "list_story_draft_candidates" not in AGENT_CAPABILITY_TOOL_MAP["read_chapters"]
    assert "stage_chapter_change" not in AGENT_CAPABILITY_TOOL_MAP["propose_story_changes"]
    assert "stage_story_change" not in AGENT_CAPABILITY_TOOL_MAP["propose_story_changes"]


# ---------------------------------------------------------------------------
# 3. [#8] No hardcoded test names / chapter numbers + structured confirmation
# ---------------------------------------------------------------------------


def test_routing_rules_generalize_beyond_hardcoded_names_and_chapter_numbers():
    defs = build_story_tool_registry().visible_definitions()

    # Arbitrary new chapter numbers work identically to "第三章" / "第二章".
    assert "chapter_read" in route_agent_tools("读第十二章", defs, mode="routed").profile_ids
    assert "chapter_generate" in route_agent_tools("润色第十五章", defs, mode="routed").profile_ids
    assert "chapter_apply" in route_agent_tools("更新第108章", defs, mode="routed").profile_ids
    assert "blueprint" in route_agent_tools("读取第七章蓝图", defs, mode="routed").profile_ids
    assert "narrative_run" in route_agent_tools("生成第九章的下一段", defs, mode="routed").profile_ids

    # Arbitrary new character names work identically to "顾宁".
    assert "materials_write" in route_agent_tools("新增沈砚的背景", defs, mode="routed").profile_ids
    assert "materials_write" in route_agent_tools("新增沈砚的童年经历", defs, mode="routed").profile_ids
    assert "materials_write" in route_agent_tools("新增沈砚到北境的关系", defs, mode="routed").profile_ids
    assert "story_direction" in route_agent_tools("沈砚接下来该怎么做", defs, mode="routed").profile_ids


def test_routing_rules_table_has_no_hardcoded_fixture_character_names():
    from backend import agent_tool_routing as routing_mod

    for rule in routing_mod._ROUTING_RULES:
        joined = " ".join(rule.phrases)
        for name in ("顾宁", "林舟", "读第三章", "润色第三章", "更新第三章", "读取第二章蓝图", "生成第三章的下一段"):
            assert name not in joined, f"rule {rule.id} still hardcodes {name!r}"

    for domain, cues in routing_mod._OBJECT_DOMAIN_CUES.items():
        for cue in cues:
            assert "顾宁" not in cue and "林舟" not in cue, (
                f"domain {domain} still hardcodes fixture name in {cue!r}"
            )


def test_structured_confirmation_signal_replaces_chinese_prompt_prefix():
    from backend.agent_runtime.tool_exposure_controller import (
        ConfirmationRouteSignal,
        resolve_confirmation_route_signal,
    )

    history = [
        AssistantMessage(
            role="assistant",
            content=[
                TextContent(
                    text=(
                        "我整理好了人物资料修改内容：\n"
                        "- 沈砚：补充背景。\n\n"
                        "是否现在把这项人物资料直接写入正典？"
                    )
                )
            ],
            stop_reason=StopReason.STOP,
        )
    ]
    signal = resolve_confirmation_route_signal("好，直接写入", history)
    assert isinstance(signal, ConfirmationRouteSignal)
    assert signal.explicit_apply is True
    assert {"materials_propose", "materials_apply"} <= set(signal.profile_ids)
    assert "author_history_derived" in signal.history_evidence

    # Route using structured signal WITHOUT mutating the author's prompt text.
    defs = build_story_tool_registry().visible_definitions()
    analysis = analyze_agent_tool_routing(
        "好，直接写入",
        confirmed_profile_ids=signal.profile_ids,
    )
    assert {"materials_propose", "materials_apply"} <= set(analysis.profile_ids)
    assert any(
        ev.profile_id == "materials_apply" and ev.evidence_level == "explicit"
        for ev in analysis.rule_match_evidence
    )
    decision = route_agent_tools(
        "好，直接写入",
        defs,
        mode="routed",
        confirmed_profile_ids=signal.profile_ids,
    )
    assert "apply_story_proposals" in decision.tool_names


# ---------------------------------------------------------------------------
# 4. [#9] Explicit resolve_effective_routing_mode with source attribution
# ---------------------------------------------------------------------------


def test_resolve_effective_routing_mode_reports_exact_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from backend.agent_service import resolve_effective_routing_mode

    explicit_arg = resolve_effective_routing_mode(
        "shadow", mode_source="explicit_arg", semantic_strategy="rules_first"
    )
    assert explicit_arg.routing_mode == "shadow"
    assert explicit_arg.source == "explicit_arg"

    explicit_env = resolve_effective_routing_mode(
        "off", mode_source="explicit_env", semantic_strategy="decision_first"
    )
    assert explicit_env.routing_mode == "off"
    assert explicit_env.source == "explicit_env"

    derived_off = resolve_effective_routing_mode(
        "shadow", mode_source="default_shadow", semantic_strategy="off"
    )
    assert derived_off.routing_mode == "off"
    assert derived_off.source == "semantic_strategy_derived"

    derived_routed = resolve_effective_routing_mode(
        "shadow", mode_source="default_shadow", semantic_strategy="rules_only"
    )
    assert derived_routed.routing_mode == "routed"
    assert derived_routed.source == "semantic_strategy_derived"

    default_shadow = resolve_effective_routing_mode(
        "shadow", mode_source="default_shadow", semantic_strategy=""
    )
    assert default_shadow.routing_mode == "shadow"
    assert default_shadow.source == "default_shadow"

    # Integration with AgentService records source attribution cleanly.
    monkeypatch.setattr("backend.semantic_routing_settings._secret_status", lambda _s, _p: (False, "none"))
    monkeypatch.delenv("STORYIDE_AGENT_TOOL_ROUTING_MODE", raising=False)
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_semantic_routing_settings(store, strategy="rules_only")
    service = AgentService(
        lambda _p: store,
        lambda _p: tmp_path,
        semantic_settings_store_provider=lambda: store,
    )
    assert service._semantic_router_for_run() == (None, "rules", "rules_only", "routed")
    assert service._last_routing_mode_resolution.source == "semantic_strategy_derived"


# ---------------------------------------------------------------------------
# 5. [#10] DecisionModelSemanticRouter docstring & domain-guided prefilter
# ---------------------------------------------------------------------------


def test_decision_model_router_docstring_reflects_all_phases():
    doc = (DecisionModelSemanticRouter.__doc__ or "").lower()
    assert "read profiles only" not in doc
    for phase in _PHASES:
        assert phase in doc


def test_decision_model_router_prefilters_oversized_catalog_when_domain_clues_exist(
    monkeypatch: pytest.MonkeyPatch,
):
    from dataclasses import replace

    from backend.agent_runtime import decision_model_router as mod

    router = DecisionModelSemanticRouter(
        provider="typesafe", model="typesafe/jev", api_key="test-key", timeout_seconds=5,
    )
    base_profile = ROUTING_PROFILES[0]
    # Build 70 profiles: 5 matching story.chapter.canon, 65 unrelated synthetic ones.
    matched = [
        replace(
            base_profile,
            id=f"chapter.match.{i:02d}",
            title=f"章节工作流 {i}",
            description="处理章节",
            phase="read",
            required_capabilities=("chapter.read",),
            object_domains=("story.chapter.canon",),
            context_priority=10 + i,
        )
        for i in range(5)
    ]
    unrelated = [
        replace(
            base_profile,
            id=f"other.unrel.{i:02d}",
            title=f"无关工作流 {i}",
            description="无关任务",
            phase="propose",
            required_capabilities=("materials.propose",),
            object_domains=("project.skills",),
            context_priority=80,
        )
        for i in range(65)
    ]
    monkeypatch.setattr(mod, "ROUTING_PROFILES", tuple(matched + unrelated))
    captured: dict[str, Any] = {}

    def fake_request(body: dict[str, Any]):
        captured["questions"] = list(body["questions"])
        return 200, {
            "results": {
                q: {"probability": 0.1, "label": "no"} for q in body["questions"]
            }
        }

    monkeypatch.setattr(router, "_request", fake_request)
    outcome = asyncio.run(router.route("帮我核对这一章的正文", author_phase="read"))

    assert outcome.fallback_reason != "catalog_budget_exceeded"
    assert outcome.trace["candidates_truncated"] is True
    assert outcome.trace["candidate_count"] == mod.MAX_PROFILE_QUESTIONS
    # All 5 domain-matched profiles must survive prefiltering.
    assert {p.id for p in matched} <= set(outcome.trace["candidate_profile_ids"])
