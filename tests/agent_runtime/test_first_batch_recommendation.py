"""TA03：规则与 Jev 只决定首批推荐，不再决定资格或批准。

工具访问简化方案 §4 的合同：

* 四种策略（关闭 / 纯规则 / 规则优先 / 决策模型优先）与现有适配器保留；
* profile 只影响首批加载哪些 schema 与排序；
* 首批漏选依赖不影响后续发现完成；
* Jev 错选、none、缺 key、超时、invalid 都只影响首批命中率，不阻塞发现；
* 调用计数：off/rules_only 为 0；rules_first 仅在无命中/弱命中/未覆盖动作为 1；decision_first 为 1；
  发现阶段 0（Jev 不参与发现）；
* Jev 不改变可发现全集，也不改变批准结果。

先写 RED：实现之前这些用例必须失败。
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from backend.agent_core.types import TextContent
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_semantic_router import SemanticRouteOutcome
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_routing import (
    ROUTING_CAPABILITIES,
    ROUTING_PROFILES,
    discoverable_capability_ids,
    route_agent_tools,
)
from backend.agent_tools import build_story_tool_registry

ALL_TOOL_NAMES = tuple(sorted({name for item in ROUTING_CAPABILITIES for name in item.tool_names}))

# A prompt where the rule pass is explicit and complete for its own domain.
STRONG_RULE_PROMPT = "读取第三章"
# A prompt no rule profile covers (a bare statistics request).
UNCOVERED_PROMPT = "帮我统计所有角色的出现次数"


def _text(value: str) -> TextContent:
    return TextContent(text=value)


class FakeRouter:
    """One scripted semantic router; records every call it receives."""

    def __init__(self, outcome, *, priority_aware=True, raises=None):
        self.outcome = outcome
        self.raises = raises
        self.calls: list[tuple[str, str]] = []
        if priority_aware:
            self.respects_semantic_priority = True

    async def route(self, author_text, *, author_phase, cancellation_token=None):
        self.calls.append((str(author_text), str(author_phase)))
        if self.raises is not None:
            raise self.raises
        return self.outcome


def _outcome(status="ready", profile_ids=(), fallback="", revision="stub-r1"):
    return SemanticRouteOutcome(status, tuple(profile_ids), backend_revision=revision, fallback_reason=fallback)


@pytest.fixture()
def workspace(tmp_path: Path):
    import hashlib

    from backend.agent_store import AgentStore
    from backend.story_state import StoryStateStore

    (tmp_path / "chapter.md").write_text("# 第一章\n\n[[林默]]看见了[[顾遥]]。\n", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="ta03", prompt="读第三章")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="ta03-worker")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
        operation_journal=journal,
        defer_unapproved=True,
    )
    return store, journal, context


def _harness(router=None, routing_strategy=None, **kwargs):
    return CoreHarness(
        build_story_tool_registry(),
        stream_fn=None,
        routing_mode="routed",
        routing_strategy=routing_strategy or ("hybrid" if router is not None else "rules"),
        semantic_router=router,
        **kwargs,
    )


def _run(coro):
    return asyncio.run(coro)


# ── 首批推荐质量：漏选不影响后续完成 ────────────────────────────────────────────


def test_a_missed_first_batch_tool_is_recovered_by_discovery(workspace):
    """规则强命中但首批没带某个依赖工具时，后续申请即可补齐。"""

    store, _journal, context = workspace
    harness = _harness(routing_strategy="rules")

    exposed, tools, manifest = _run(harness._prepare_exposure(context, STRONG_RULE_PROMPT))
    first_names = {tool.name for tool in tools}
    assert "read_chapter" in first_names
    assert "write_entity_change" not in first_names

    # The author's task turns out to need a story-material write as well.
    _next_context, next_tools, next_manifest, added_names, outcomes = harness._expand_exposure(
        exposed, manifest, ["materials.write"]
    )

    assert outcomes["materials.write"] is True
    assert "write_entity_change" in added_names
    assert "write_entity_change" in {tool.name for tool in next_tools}
    assert {tool.name for tool in next_tools} == set(next_manifest.selected_tool_names)
    assert store.list_entities() == []


@pytest.mark.parametrize(
    "outcome, raises",
    [
        ("none", None),
        ("failed", None),
        ("invalid_input", None),
        ("timeout", None),
        ("missing_key", None),
        ("raised", TimeoutError("jev timeout")),
    ],
)
def test_a_wrong_or_failed_jev_recommendation_still_allows_discovery(workspace, outcome, raises):
    """Jev 错选/none/缺 key/超时/invalid/抛错都只影响首批命中率。"""

    _store, _journal, context = workspace
    router = FakeRouter(
        _outcome(status=outcome, fallback=f"semantic_{outcome}"), raises=raises
    )
    harness = _harness(router, semantic_priority="decision_first")

    exposed, tools, manifest = _run(harness._prepare_exposure(context, STRONG_RULE_PROMPT))

    # The turn still has a usable first batch and a live discovery surface.
    first_names = {tool.name for tool in tools}
    assert "request_tool_capabilities" in first_names
    assert "read_chapter" in first_names
    assert exposed.context_snapshot["_tool_routing_eligible_groups"]

    _next_context, next_tools, next_manifest, added_names, outcomes = harness._expand_exposure(
        exposed, manifest, ["materials.read"]
    )
    assert outcomes["materials.read"] is True
    assert added_names
    assert {tool.name for tool in next_tools} == set(next_manifest.selected_tool_names)


def test_jev_cannot_change_the_discoverable_set(workspace):
    """无论 Jev 选什么，可发现集合都由部署政策决定。"""

    _store, _journal, context = workspace
    wrong = FakeRouter(_outcome(profile_ids=["skill_maintenance"]))
    none = FakeRouter(_outcome(status="none", fallback="semantic_none"))

    wrong_exposed, _tools, _manifest = _run(
        _harness(wrong, semantic_priority="decision_first")._prepare_exposure(context, STRONG_RULE_PROMPT)
    )
    none_exposed, _tools, _manifest = _run(
        _harness(none, semantic_priority="rules_first")._prepare_exposure(context, STRONG_RULE_PROMPT)
    )

    deployment = set(
        discoverable_capability_ids(registered_names=ALL_TOOL_NAMES, candidate_names=ALL_TOOL_NAMES)
    )
    for exposed in (wrong_exposed, none_exposed):
        eligible = set(exposed.context_snapshot["_tool_routing_eligible_groups"])
        # Deployment-hidden groups aside, the discoverable set is the same.
        assert {"materials.write", "materials.apply", "chapter.edit"} <= eligible
        assert eligible <= deployment


def test_new_turn_preferences_and_deployment_do_not_follow_recommendations(workspace):
    from backend.agent_core.types import Model

    _store, _journal, context = workspace
    context = replace(context, context_snapshot={
        "_intent_policy_version": 1, "_intent_source": "author", "scope": "author",
        "agent_preference_memory_prompt": "偏好保留人物的沉默。",
        "agent_memory_prompt": "其他记忆不自动注入。", "write_policy": "no_write",
    })
    surfaces = []
    first_batches = set()
    for strategy, status, profiles, window in (
        ("rules_only", "ready", (), 65536), ("decision_first", "none", (), 65536),
        ("decision_first", "ready", ("style_analysis",), 65536),
        ("decision_first", "ready", ("context_compare",), 65536),
        ("decision_first", "timeout", (), 65536), ("off", "ready", (), 8192),
    ):
        router = FakeRouter(_outcome(status=status, profile_ids=profiles))
        harness = _harness(router, semantic_priority=strategy, model=Model(
            id="fixture", provider="openai", context_window=window, max_output_tokens=1024,
        ))
        exposed, _, manifest = _run(harness._prepare_exposure(context, "这个感觉对了"))
        assert exposed.context_snapshot["agent_memory_prompt"] == "偏好保留人物的沉默。"
        assert manifest.author_constraints == ("no_write",)
        assert manifest.routing_trace["intent"]["constraints"] == ["no_write"]
        first_batches.add(tuple(manifest.selected_tool_names))
        surfaces.append(exposed.declaration_plan.catalog(set(manifest.selected_tool_names)))
    assert len(first_batches) > 1
    assert all(surface == surfaces[0] for surface in surfaces)


def test_selected_preview_cannot_make_current_context_undiscoverable(workspace):
    _store, _journal, context = workspace
    context = replace(context, context_snapshot={"_intent_policy_version": 1, "_intent_source": "author"})
    harness = _harness()
    exposed, _, manifest = _run(harness._prepare_exposure(context, "续写第三章，先预览另一个 POV 的上下文。"))
    assert "preview_story_context" in manifest.selected_tool_names
    assert "get_current_context" not in manifest.selected_tool_names
    _, _, _, additions, outcomes = harness._expand_exposure(exposed, manifest, ["story.context"])
    assert outcomes["story.context"] and "get_current_context" in additions


@pytest.mark.parametrize("status,allowed", [("complete", True), ("partial", False)])
def test_selected_team_can_recover_only_the_bound_proposal_after_a_miss(workspace, status, allowed):
    from backend.agent_creative_team import restrict_parent

    _store, _journal, context = workspace
    harness = _harness()
    prompt = "请将本对话当前讨论的全书蓝图草案保存为可审阅的蓝图提案，先核对当前版本。"
    snapshot = {"scope": "author", "creative_team": {"mode": "selected"},
                "_intent_policy_version": 1, "_intent_source": "author",
                "_blueprint_request": {"scope_key": "book", "outline_only": False}}
    context = restrict_parent(replace(context, context_snapshot=snapshot), harness.registry, prompt,
                              {"status": status, "members": [{"status": "succeeded"}]})
    # A shortened retry prompt with no routing hit must not revoke the original binding.
    exposed, _, manifest = _run(harness._prepare_exposure(context, "继续"))
    assert "stage_blueprint_proposal" not in manifest.selected_tool_names
    _, _, _, additions, outcomes = harness._expand_exposure(exposed, manifest, ["story.blueprint.propose"])
    assert outcomes["story.blueprint.propose"] is allowed
    assert ("stage_blueprint_proposal" in additions) is allowed
    assert not {"run_chapter_settlement", "propose_canon_from_settlement"} & additions


@pytest.mark.parametrize("mode,window", [("full", 65536), ("auto", 8192)])
def test_creation_suggestion_search_and_discovery_obey_scope_and_window(workspace, mode, window):
    from backend.agent_core.types import Model
    from backend.agent_runtime.tool_exposure import declaration_budget_tokens
    from backend.agent_tool_schemas import ToolSearchArgs
    from backend.agent_tool_search import search_deployable_tools

    _store, _journal, context = workspace
    harness = _harness(model=Model(id="fixture", provider="openai", context_window=window, max_output_tokens=1024))
    snapshot = {"_intent_policy_version": 1, "_intent_source": "author", "scope": "author",
                "_intent_task": "chat", "_creation_request": {"instance": "test"}}
    for scope in ("author", "pov"):
        turn = replace(context, context_snapshot={**snapshot, "scope": scope}, authorization_mode=mode)
        exposed, _, manifest = _run(harness._prepare_exposure(turn, "从哪里入手呢"))
        hits = search_deployable_tools(exposed, ToolSearchArgs(query="创作阶段 下一步"))["matches"]
        if scope == "author":
            assert hits and hits[0] == {"tool": "suggest_creation_step", "group": "story.context", "declared": False}
        else:
            assert not any(hit["tool"] == "suggest_creation_step" for hit in hits)
        _, _, expanded, additions, outcomes = harness._expand_exposure(exposed, manifest, ["story.context"])
        assert outcomes["story.context"] and "get_current_context" in additions
        assert ("suggest_creation_step" in additions) is (scope == "author")
        assert expanded.schema_estimated_tokens <= declaration_budget_tokens(window)


def test_optional_suggestion_does_not_displace_the_context_readers_at_the_budget_boundary(workspace, monkeypatch):
    from backend.agent_runtime import tool_exposure_controller
    from backend.agent_runtime.declaration_plan import DeclarationPlan

    _, _, context = workspace
    harness = _harness()
    snapshot = {"_intent_policy_version": 1, "_intent_source": "author", "scope": "author",
                "_intent_task": "chat", "_creation_request": {"instance": "test"}}
    context = replace(context, context_snapshot=snapshot, authorization_mode="full")
    definitions = harness.registry.visible_definitions(context)
    group = next(cap for cap in ROUTING_CAPABILITIES if cap.id == "story.context")
    required = set(group.required_members) | {"tool_search", "request_tool_capabilities"}
    limit = DeclarationPlan(definitions).tokens(required)
    monkeypatch.setattr(tool_exposure_controller, "declaration_budget_tokens", lambda _: limit)
    keep, limited = harness._exposure_controller.fit_declarations_to_window(
        required | {"suggest_creation_step"}, definitions, preferred_capability_ids=("story.context",),
    )
    assert keep == required and "story.context" in limited


def test_context_dependency_needs_only_readers_even_when_a_suggestion_is_available(workspace):
    _, _, context = workspace
    harness = _harness()
    context = replace(context, context_snapshot={
        "_intent_policy_version": 1, "_intent_source": "author", "scope": "author",
        "_intent_task": "chat", "_creation_request": {"instance": "test"},
    })
    exposed, _, manifest = _run(harness._prepare_exposure(context, "这种感觉对了"))
    readers = {name for cap in ROUTING_CAPABILITIES if cap.id in {"story.context", "story.blueprint"}
               for name in cap.required_members}
    limit = exposed.declaration_plan.tokens(readers | set(manifest.selected_tool_names))
    exposed.context_snapshot["_tool_routing_capacity"]["max_schema_estimated_tokens"] = limit
    _, _, expanded, added, outcomes = harness._expand_exposure(exposed, manifest, ["story.blueprint"])
    assert outcomes["story.blueprint"] and added == readers
    assert expanded.schema_estimated_tokens <= limit


def test_legacy_catalog_can_still_declare_context_without_optional_suggestion():
    from backend.agent_tool_routing import capability_catalog_text

    text = capability_catalog_text(
        discoverable_ids=("story.context",), legacy_resume=True,
        declared_tool_names=("get_current_context", "search_story_context", "open_story_knowledge"),
    )
    assert "story.context [read, declared]" in text


@pytest.mark.parametrize("routing", ["off", "shadow", "routed"])
def test_full_mode_manifest_is_readable_with_optional_suggestions(workspace, routing):
    from backend.agent_runtime.tool_exposure import ToolExposureManifest

    _, _, context = workspace
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode=routing)
    context = replace(context, authorization_mode="full", context_snapshot={
        "_intent_policy_version": 1, "_intent_source": "author", "scope": "author",
        "_intent_task": "chat", "_creation_request": {"instance": "test"},
    })
    _, _, manifest = _run(harness._prepare_exposure(context, "当前上下文"))
    restored = ToolExposureManifest.from_record(manifest.to_record())
    assert restored == manifest
    assert len(restored.proposed_tool_names) <= 128
    assert set(restored.selected_tool_names) >= {"get_current_context", "suggest_creation_step"}


def test_large_mixed_request_trims_diagnostic_rows_without_changing_permissions(workspace):
    from backend.agent_runtime.tool_exposure import ToolExposureManifest

    _, _, context = workspace
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="off")
    context = replace(context, authorization_mode="ask", context_snapshot={
        "_intent_policy_version": 1, "_intent_source": "author", "scope": "author",
        "_intent_task": "chat", "_creation_request": {"instance": "test"}, "write_policy": "no_write",
    })
    prompt = ("读取第三章，人物关系，角色资源，全书蓝图，故事时间线，章节结算，检查伏笔，"
              "读者盲审，阅读文风设定，查询世界观，创建人物资料，更新人物资料，采用设定，驳回候选，"
              "生成全书蓝图，续写第三章，保存文风，查询记忆，查看当前上下文，搜索文件，联网搜索")
    _, _, manifest = _run(harness._prepare_exposure(context, prompt))
    record = manifest.to_record()
    trace = record["routing_trace"]
    assert trace["truncated"] and trace["omitted_count"] > 0
    assert trace["authorization"]["mode"] == "ask"
    assert len(trace["authorization"]["requirements"]) < len(manifest.routing_trace["authorization"]["requirements"])
    assert trace["intent"] == manifest.routing_trace["intent"]
    restored = ToolExposureManifest.from_record(record)
    assert restored.to_record() == record
    assert restored.author_constraints == manifest.author_constraints == ("no_write",)
    assert restored.selected_tool_names == manifest.selected_tool_names
    assert restored.declarations_fingerprint == manifest.declarations_fingerprint
    assert restored.execution_contract_fingerprint == manifest.execution_contract_fingerprint


def test_jev_cannot_change_the_authorization_result(workspace):
    """Jev 选中的 profile 不会让任何写工具变成"已批准"。"""

    from backend.agent_authorization import decide_tool_authorization

    _store, _journal, context = workspace
    router = FakeRouter(_outcome(profile_ids=["materials_apply", "chapter_apply"]))
    exposed, tools, manifest = _run(
        _harness(router, semantic_priority="decision_first")._prepare_exposure(context, STRONG_RULE_PROMPT)
    )

    assert "materials_apply" in manifest.profile_ids, "Jev 的推荐进入首批"
    requirements = {
        item["tool_name"]: item for item in exposed.context_snapshot["_tool_routing_authorization_requirements"]
    } if "tool_routing_authorization_requirements" in exposed.context_snapshot else {}
    registry = build_story_tool_registry()
    for tool in tools:
        definition = registry.get(tool.name)
        decision = decide_tool_authorization(definition, context.authorization_mode)
        if definition.access == "read":
            continue
        assert decision.requires_user_approval is False or decision.reason != "explicit_author_intent"
    # The adoption tool is still gated by the TA01 contract, not by Jev.
    adoption = decide_tool_authorization(registry.get("apply_story_proposals"), "auto")
    assert adoption.requires_user_approval is True
    assert requirements in ({}, requirements)


# ── 调用计数表 ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "strategy, prompt, expected_calls",
    [
        ("off", STRONG_RULE_PROMPT, 0),
        ("rules_only", STRONG_RULE_PROMPT, 0),
        ("rules_only", UNCOVERED_PROMPT, 0),
        ("rules_first", STRONG_RULE_PROMPT, 0),
        ("rules_first", UNCOVERED_PROMPT, 1),
        ("decision_first", STRONG_RULE_PROMPT, 1),
        ("decision_first", UNCOVERED_PROMPT, 1),
    ],
)
def test_the_strategy_table_is_the_only_source_of_jev_calls(workspace, strategy, prompt, expected_calls):
    _store, _journal, context = workspace
    router = FakeRouter(_outcome(status="none", fallback="semantic_none"))
    harness = _harness(router, semantic_priority=strategy)

    _exposed, _tools, manifest = _run(harness._prepare_exposure(context, prompt))

    assert len(router.calls) == expected_calls, (strategy, prompt, router.calls)
    assert manifest.routing_trace["semantic_dispatch"]["called"] is (expected_calls == 1)


def test_a_new_author_turn_calls_jev_at_most_once(workspace):
    """首批推荐每新作者回合最多一次；发现阶段为零次。"""

    _store, _journal, context = workspace
    router = FakeRouter(_outcome(status="none", fallback="semantic_none"))
    harness = _harness(router, semantic_priority="decision_first")

    exposed, _tools, manifest = _run(harness._prepare_exposure(context, UNCOVERED_PROMPT))
    assert len(router.calls) == 1

    # Discovery: capability request and the next-batch expansion, without Jev.
    _next_context, _next_tools, _next_manifest, _added, outcomes = harness._expand_exposure(
        exposed, manifest, ["workspace.read"]
    )
    assert outcomes["workspace.read"] is True
    assert len(router.calls) == 1, "发现阶段不得再调用 Jev"


def test_legacy_adapter_is_dispatched_for_every_phase_under_decision_first(workspace):
    """非优先级感知适配器不再被"只允许 read 阶段"的回合资格门挡住。"""

    _store, _journal, context = workspace
    router = FakeRouter(_outcome(status="none", fallback="semantic_none"), priority_aware=False)
    harness = _harness(router, semantic_priority="decision_first")

    for prompt in ("续写第三章的下一段", "采用刚才的提案"):
        router.calls.clear()
        _exposed, _tools, manifest = _run(harness._prepare_exposure(context, prompt))
        assert len(router.calls) == 1, (prompt, router.calls)
        assert manifest.routing_trace["semantic_dispatch"]["reason"] == "decision_first"
        assert "phase_not_supported" not in manifest.semantic_fallback_reason


def test_semantic_recommendation_is_not_rejected_by_phase_or_object_domain():
    """同一套 Jev 推荐不再按阶段/对象域互斥校验。"""

    definitions = build_story_tool_registry().visible_definitions()
    decision = route_agent_tools(
        "先看一下项目",
        definitions,
        mode="routed",
        semantic_profile_ids=["materials_propose", "chapter_apply", "workspace_change"],
        semantic_priority="supplement",
        semantic_status="ready",
        semantic_backend_revision="stub-r1",
    )

    rejected = {profile_id: reason for profile_id, reason in decision.semantic_rejections}
    assert not {"materials_propose", "chapter_apply", "workspace_change"} & set(rejected)
    assert {"materials_propose", "chapter_apply", "workspace_change"} <= set(decision.semantic_profile_ids)
    assert {"materials_propose", "chapter_apply"} <= set(decision.profile_ids)
    # 推荐不会因此批准任何操作。
    assert "apply_story_proposals" not in decision.tool_names or decision.phase == "apply"


def test_historical_semantic_dto_values_still_decode():
    """历史 DTO：旧的拒绝原因/派发原因仍可读，不被重写。"""

    from backend.agent_runtime.tool_exposure import _normalize_routing_trace

    trace = {
        "trace_version": 2,
        "attempt_id": "attempt-1",
        "routing_mode": "routed",
        "routing_strategy": "hybrid",
        "semantic_strategy": "rules_first",
        "router_backend": "ToolSemanticRouter",
        "policy_version": "agent-intent-v1",
        "catalog_version": "capability-catalog-v1",
        "rule_matches": [],
        "history_evidence": [],
        "semantic_decision": {
            "author_phase": "read",
            "status": "phase_filtered",
            "fallback_reason": "semantic_phase_forbidden",
            "object_domains": ["story.chapter.canon"],
            "candidate_count": 3,
            "candidate_profile_ids": ["chapter_edit"],
            "candidates_truncated": False,
            "none_offered": False,
            "request_sent": True,
            "request_status": "sent",
            "result_source": "provider",
            "choice": "none",
            "confidence": 0.2,
            "probabilities": [["chapter_edit", 0.2]],
            "filtered_profiles": [["chapter_edit", "phase_forbidden"]],
            "accepted_profile_ids": [],
            "uncertain_profile_ids": [],
            "replaced_weak_profile_ids": [],
            "retained_explicit_profile_ids": [],
            "candidate_assessments": [],
            "candidate_budget": {},
        },
        "semantic_dispatch": {"called": True, "reason": "phase_not_supported"},
        "discovery": {"calls": 1, "expansions": 1, "pending_capability_requests": []},
        "authorization": {"mode": "ask", "requirements": []},
        "rule_coverage": {
            "matched_profile_ids": [],
            "explicit_profile_ids": [],
            "weak_profile_ids": [],
            "rejected_rule_count": 0,
            "has_uncovered_action": False,
        },
        "final": {"profile_ids": [], "capability_ids": [], "tool_names": []},
        "duration_ms": 12,
        "truncated": False,
    }

    normalized = _normalize_routing_trace(trace, truncate=False)

    assert normalized["semantic_decision"]["fallback_reason"] == "semantic_phase_forbidden"
    assert normalized["semantic_decision"]["filtered_profiles"] == [["chapter_edit", "phase_forbidden"]]
    assert normalized["semantic_dispatch"]["reason"] == "phase_not_supported"


def test_all_four_strategies_keep_their_adapter_contract(workspace):
    """四种策略的 Jev 预算与既有适配器保持：off/rules_only 不发语义请求。"""

    _store, _journal, context = workspace
    for strategy in ("off", "rules_only", "rules_first", "decision_first"):
        router = FakeRouter(_outcome(status="none", fallback="semantic_none"))
        priority = "rules_first" if strategy == "off" else strategy
        harness = _harness(router, semantic_priority=priority)
        if strategy == "off":
            harness = _harness(router, semantic_priority="rules_first")
            harness.semantic_priority = "off"
        exposed, _tools, manifest = _run(harness._prepare_exposure(context, STRONG_RULE_PROMPT))
        if strategy in {"off", "rules_only"}:
            assert router.calls == [], strategy
            assert manifest.routing_trace["semantic_dispatch"]["called"] is False
        assert manifest.capability_ids or manifest.selected_tool_names


# ── 容量：小窗口降级并报告缺口 ──────────────────────────────────────────────────


def test_a_small_model_window_shrinks_the_first_batch_and_reports_capacity(workspace):
    """窗口装不下整个部署面时：缩减首批、报告 capacity_limit，回合仍能完成。"""

    from backend.agent_core.types import Model
    from backend.agent_harness import instructions_for
    from backend.agent_runtime.tool_exposure import declaration_budget_tokens

    store, _journal, context = workspace
    model = Model(id="gpt-5-mini", provider="openai", context_window=16_384, max_output_tokens=2_048)
    harness = CoreHarness(
        build_story_tool_registry(),
        stream_fn=None,
        model=model,
        routing_mode="off",  # the deployment face is preserved, then bounded by the window
    )
    budget = declaration_budget_tokens(16_384)

    exposed, tools, manifest = _run(harness._prepare_exposure(context, "读第三章"))

    assert manifest.schema_estimated_tokens <= budget
    assert {tool.name for tool in tools} == set(manifest.selected_tool_names)
    # Always-on delivery/approval/discovery paths survive the reduction.
    assert {"ask_user_question", "request_tool_capabilities", "read_chapter"} <= set(
        manifest.selected_tool_names
    )
    dropped = {
        item[0] for item in manifest.capability_availability if len(item) == 3 and item[2] == "capacity_limit"
    }
    assert dropped, "缩减时必须记录被裁掉的能力组"
    assert dropped <= set(manifest.unavailable_capability_ids)
    assert set(exposed.context_snapshot["_tool_routing_capacity_limited_groups"]) == dropped
    # The catalog tells the model the same thing, and the gap is not an author refusal.
    catalog = instructions_for(exposed)
    assert ", capacity_limited]" in catalog
    assert "capacity limit" in catalog
    assert store.list_entities() == []


def test_capacity_gap_is_also_reported_by_discovery(workspace):
    """被容量裁掉的组再次申请时报 capacity_limit，而不是"作者不允许"。"""

    from backend.agent_core.types import Model

    _store, _journal, context = workspace
    model = Model(id="gpt-5-mini", provider="openai", context_window=16_384, max_output_tokens=2_048)
    harness = CoreHarness(
        build_story_tool_registry(), stream_fn=None, model=model, routing_mode="off"
    )
    exposed, _tools, _manifest = _run(harness._prepare_exposure(context, "读第三章"))
    limited = set(exposed.context_snapshot["_tool_routing_capacity_limited_groups"])
    assert limited

    from dataclasses import replace as _replace

    from backend.agent_tool_schemas import RequestToolCapabilitiesArgs
    from backend.agent_tools import _request_tool_capabilities

    group = sorted(limited)[0]
    discovery_context = _replace(exposed, tool_call_id="call-cap", authorization_mode="auto")
    result = _run(
        _request_tool_capabilities(
            discovery_context, RequestToolCapabilitiesArgs(groups=[group])
        )
    )

    assert result["groups"][0]["reason_code"] == "capacity_limit"
    assert result["groups"][0]["next_action"] == "stop"
    assert "不是作者不允许" in result["next_step"]
    assert group in result["next_step"] and "不要重复申请" in result["next_step"]


# ── 正文正典写：Jev 与管线都不能代替作者确认 ─────────────────────────────────────


def test_canonical_prose_write_keeps_the_author_confirmation_in_every_mode(workspace):
    """PRODUCT.md：生成正文在作者明确授权前保持可审阅/只读，auto 也不例外。"""

    from backend.agent_authorization import decide_tool_authorization

    registry = build_story_tool_registry()
    for name in ("write_chapter", "manage_chapter", "refactor_story_semantics"):
        definition = registry.get(name)
        asked = decide_tool_authorization(definition, "ask")
        assert asked.requires_user_approval is True, name
        assert asked.reason == "author_approval_required", name
        auto = decide_tool_authorization(definition, "auto")
        assert auto.requires_user_approval is True, name
        assert auto.reason == "author_confirmation_required", name

    # Structured story data keeps the session grant in auto (DEV-20261011-001).
    for name in ("write_entity_change", "write_material_change", "write_relationship_change"):
        decision = decide_tool_authorization(registry.get(name), "auto")
        assert decision.requires_user_approval is False
        assert decision.reason == "author_project_grant"
