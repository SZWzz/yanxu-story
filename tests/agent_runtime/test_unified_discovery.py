"""TA02：统一工具发现只看部署政策、批次边界与容量。

工具访问简化方案 §5 的合同：

* 申请任何**部署允许**的能力组都不依赖 profile/phase/关键词；
* 同批申请不在本批生效，下一批 Provider 请求才声明；
* 发现本身不创建任何业务记录（候选、正典、提交都不动）；
* 失败组不影响成功组；原因区分 `not_registered` / `not_exposed_by_configuration` / `capacity_limit`；
* 相同拒绝申请反复出现时给出终止动作，不再建状态事件。

先写 RED：实现统一发现政策之前这些用例必须失败。
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_runtime.runner import CoreHarness
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_routing import ROUTING_CAPABILITIES, discoverable_capability_ids
from backend.agent_tool_schemas import RequestToolCapabilitiesArgs
from backend.agent_tools import _request_tool_capabilities, build_story_tool_registry

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import assistant, stepping  # noqa: E402
from backend.agent_core.types import TextContent  # noqa: E402


def text(value: str) -> TextContent:
    return TextContent(text=value)


ALL_TOOL_NAMES = tuple(
    sorted({name for item in ROUTING_CAPABILITIES for name in item.tool_names})
)
CAPABILITIES = {item.id: item for item in ROUTING_CAPABILITIES}


def _definition_or_none(registry, name):
    try:
        return registry.get(name)
    except KeyError:
        return None


def _declaration_modes() -> dict[str, tuple[str, ...]]:
    """Which modes still need an approval for this group's tools (real registry)."""

    from backend.agent_authorization import decide_tool_authorization

    registry = build_story_tool_registry()
    return {
        item.id: tuple(
            mode
            for mode in ("ask", "auto", "full")
            if any(
                (definition := _definition_or_none(registry, name)) is not None
                and decide_tool_authorization(definition, mode).requires_user_approval
                for name in item.tool_names
            )
        )
        for item in ROUTING_CAPABILITIES
    }


DECLARATION_MODES = _declaration_modes()
# One measured cost per group; only its order of magnitude matters for the
# capacity contract.
DECLARATION_TOKENS = {item.id: 1_200 for item in ROUTING_CAPABILITIES}


def _deployment_context(
    *,
    registered_names=None,
    candidate_names=None,
    available_tool_names=(),
    authorization_mode="auto",
    extra_state=None,
    capacity=None,
):
    """A turn context with no profile/phase information at all."""

    registered = list(ALL_TOOL_NAMES if registered_names is None else registered_names)
    candidates = list(registered if candidate_names is None else candidate_names)
    state = {"discovery_calls": 0, "expansion_count": 0, "pending_capability_requests": {}}
    state.update(extra_state or {})
    snapshot = {
        "_tool_routing_runtime_state": state,
        "_tool_routing_capability_tools": {item.id: item.tool_names for item in ROUTING_CAPABILITIES},
        "_tool_routing_capability_policy": {
            item.id: {
                "phases": item.phases,
                "effect_tags": item.effect_tags,
                "approval_modes": DECLARATION_MODES[item.id],
            }
            for item in ROUTING_CAPABILITIES
        },
        "_tool_routing_declaration_tokens": dict(DECLARATION_TOKENS),
        "_tool_routing_candidate_names": candidates,
        "_tool_routing_registered_names": registered,
        # Deployment policy, not a profile-derived eligibility set.
        "_tool_routing_eligible_groups": sorted(
            discoverable_capability_ids(
                registered_names=registered, candidate_names=candidates
            )
        ),
    }
    if capacity is not None:
        snapshot["_tool_routing_capacity"] = capacity
    return AgentToolContext(
        project_id="project",
        session_id="session",
        turn_id="turn",
        run_id="run",
        attempt_id="attempt",
        store=None,
        # 纯路由测试不写盘，但别把**仓库根目录**当默认值 —— 一旦哪天这个
        # helper 被改成会写盘，污染的就是工作树（见 tests/test_test_write_scope.py）。
        notes_root=Path(tempfile.mkdtemp()),
        context_snapshot=snapshot,
        tool_call_id="discover-1",
        available_tool_names=frozenset(available_tool_names),
        authorization_mode=authorization_mode,
    )


def _discover(context, *groups):
    return asyncio.run(
        _request_tool_capabilities(context, RequestToolCapabilitiesArgs(groups=list(groups)))
    )


def _rows(result):
    return [
        {key: row[key] for key in ("capability", "status", "resolution")}
        for row in result["groups"]
    ]


def test_discovery_policy_ignores_the_classification_entirely():
    """空/未知/任意 profile 拿到同一份部署可发现集合。"""

    deployment = set(
        discoverable_capability_ids(
            registered_names=ALL_TOOL_NAMES, candidate_names=ALL_TOOL_NAMES
        )
    )

    # 没有任何 profile 分类时，写/采用/命令组都在可申请范围内。
    assert {"materials.write", "materials.apply", "materials.propose"} <= deployment
    assert {"workspace.command", "workspace.write", "chapter.edit"} <= deployment
    # 常驻入口始终可用。
    assert "routing.discovery" in deployment
    # 依赖闭包随注册表展开，而不是按 profile 的 phase 收窄。
    assert CAPABILITIES["materials.write"].requires[0] in deployment


def test_deployment_policy_follows_registration_and_exposure_not_profiles():
    """未注册/配置隐藏的组从可申请集合里消失，其余照旧。"""

    without_command = set(
        discoverable_capability_ids(
            registered_names=[name for name in ALL_TOOL_NAMES if name != "run_bash"],
            candidate_names=ALL_TOOL_NAMES,
        )
    )
    hidden_write = set(
        discoverable_capability_ids(
            registered_names=ALL_TOOL_NAMES,
            candidate_names=[name for name in ALL_TOOL_NAMES if name != "write_entity_change"],
        )
    )

    assert "workspace.command" not in without_command
    assert "materials.write" in without_command
    assert "materials.write" not in hidden_write
    assert "materials.read" in hidden_write


def test_capability_requests_are_not_gated_by_a_missing_profile():
    """没有任务分类、也没有首批资料工具时，仍可申请部署允许的资料组。"""

    context = _deployment_context()

    result = _discover(context, "materials.write", "materials.propose", "materials.apply")

    assert _rows(result) == [
        # This group includes the separate high-risk schema-definition tool.
        # The group hint is conservative; it does not itself authorize a tool.
        {"capability": "materials.write", "status": "requested", "resolution": "needs_approval"},
        {"capability": "materials.propose", "status": "requested", "resolution": "available"},
        {"capability": "materials.apply", "status": "requested", "resolution": "needs_approval"},
    ]
    state = context.context_snapshot["_tool_routing_runtime_state"]
    assert state["pending_capability_requests"]
    assert all(
        row["declaration_state"] == "queued"
        for row in result["groups"]
    )


def test_legacy_profile_gated_refusal_is_no_longer_produced():
    """历史原因码仍可解码，但新回合不再产出 not_eligible_for_turn。"""

    from backend.agent_capability_status import REASON_DEFAULTS, status_fields

    assert "not_eligible_for_turn" in REASON_DEFAULTS
    assert status_fields(declaration_state="blocked", reason_code="not_eligible_for_turn")[
        "reason_code"
    ] == "not_eligible_for_turn"

    context = _deployment_context()
    result = _discover(context, "materials.write")
    assert result["groups"][0]["reason_code"] != "not_eligible_for_turn"


def test_material_groups_and_cross_domain_dependencies_are_declarable():
    context = _deployment_context()

    result = _discover(context, "materials.write", "workspace.read")

    assert _rows(result) == [
        {"capability": "materials.write", "status": "requested", "resolution": "needs_approval"},
        {"capability": "workspace.read", "status": "requested", "resolution": "available"},
    ]
    assert context.context_snapshot["_tool_routing_runtime_state"]["pending_capability_requests"]


def test_failed_group_does_not_block_a_successful_group():
    context = _deployment_context(
        registered_names=[name for name in ALL_TOOL_NAMES if name != "run_bash"],
    )

    result = _discover(context, "workspace.command", "materials.apply")

    assert _rows(result) == [
        {"capability": "workspace.command", "status": "unavailable", "resolution": "not_registered"},
        {"capability": "materials.apply", "status": "requested", "resolution": "needs_approval"},
    ]
    assert result["groups"][0]["next_action"] == "inspect_configuration"
    assert result["groups"][1]["declaration_state"] == "queued"


def test_configuration_hidden_group_is_reported_as_deployment_not_provider_health():
    context = _deployment_context(
        candidate_names=[name for name in ALL_TOOL_NAMES if name != "write_entity_change"],
    )

    result = _discover(context, "materials.write")

    row = result["groups"][0]
    assert row["reason_code"] == "not_exposed_by_configuration"
    assert row["resolution"] == "deployment_hidden"
    assert "Provider" in result["note"] or "provider" in result["note"]


def test_capacity_limit_is_named_as_capacity():
    """容量不足必须叫 capacity_limit，不能伪装成作者不允许或 Provider 故障。"""

    context = _deployment_context(
        capacity={
            "schema_estimated_tokens": 24_000,
            "max_schema_estimated_tokens": 24_000,
        }
    )

    result = _discover(context, "materials.write")

    row = result["groups"][0]
    assert row["reason_code"] == "capacity_limit"
    assert row["status"] == "unavailable"
    assert row["next_action"] == "stop"
    # The report must not blame the author or claim the provider is down.
    assert "不是作者不允许" in result["next_step"]
    assert "也不是 Provider 或网络故障" in result["next_step"]
    # Capacity is the refusal reason; the independent group-level hint still
    # reports that this mixed group contains an operation requiring approval.
    assert row["approval_requirement"] == "required_by_mode"


def test_capacity_uses_measured_declaration_cost():
    """刚好装得下的组仍然排队；测量的是声明成本，不是固定次数。"""

    context = _deployment_context(
        capacity={
            "schema_estimated_tokens": 0,
            "max_schema_estimated_tokens": 60_000,
        }
    )

    result = _discover(context, "materials.read")

    assert result["groups"][0]["status"] == "requested"


def test_repeated_identical_refusal_stops_without_new_state_events():
    context = _deployment_context(
        registered_names=[name for name in ALL_TOOL_NAMES if name != "run_bash"],
    )

    first = _discover(context, "workspace.command")
    second = _discover(context, "workspace.command")
    third = _discover(context, "workspace.command")

    assert first["groups"][0]["reason_code"] == "not_registered"
    assert second["groups"][0]["reason_code"] == "not_registered"
    assert third["groups"][0]["reason_code"] == "repeated_refusal"
    assert third["groups"][0]["next_action"] == "stop"
    state = context.context_snapshot["_tool_routing_runtime_state"]
    assert state["discovery_calls"] == 3  # counted, but not used as a hard stop
    assert state.get("refusals") == {"workspace.command": 3}


def test_discovery_is_idempotent_for_an_already_active_group():
    context = _deployment_context(
        available_tool_names=CAPABILITIES["materials.read"].tool_names,
    )

    result = _discover(context, "materials.read")

    assert _rows(result) == [
        {"capability": "materials.read", "status": "already_available", "resolution": "available"}
    ]
    assert context.context_snapshot["_tool_routing_runtime_state"].get("refusals") in (None, {})


# ── 批次边界、Provider wire 与业务副作用 ────────────────────────────────────────


def _setup(tmp_path: Path):
    import hashlib

    from backend.agent_store import AgentStore
    from backend.story_state import StoryStateStore

    (tmp_path / "a.md").write_text("海边的信号塔", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="ta02", prompt="补充人物设定")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="ta02-worker")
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


def _run(coro):
    return asyncio.run(coro)


def test_discovery_stages_nothing_until_the_next_batch(tmp_path):
    """同批不生效：申请的组只排队，业务库不动；下一批才声明。"""

    store, _journal, context = _setup(tmp_path)
    registry = build_story_tool_registry()
    harness = CoreHarness(
        registry,
        stream_fn=stepping(assistant(text("ok"))),
        routing_mode="routed",
        routing_strategy="rules",
        semantic_priority="rules_only",
    )
    exposed_context, tools, manifest = _run(
        harness._prepare_exposure(context, "先看一下项目")
    )
    declared_before = {tool.name for tool in tools}
    assert "write_entity_change" not in declared_before

    runtime = exposed_context.context_snapshot["_tool_routing_runtime_state"]
    discovery_context = replace(exposed_context, tool_call_id="call-discover-1")
    discovery = _run(
        _request_tool_capabilities(
            discovery_context,
            RequestToolCapabilitiesArgs(groups=["materials.write"]),
        )
    )
    assert discovery["groups"][0]["declaration_state"] == "queued"
    # The pending request is recorded on the runtime state the runner reads.
    assert runtime["pending_capability_requests"]

    # Nothing business-level happened just by asking for the capability.
    assert store.list_entities() == []
    assert store.list_proposals() == []
    assert store.list_commits() == []

    exposure_state = {"manifest": manifest, "tool_context": exposed_context}
    next_context, next_tools, next_manifest, added_names, outcomes = harness._expand_exposure(
        exposed_context, manifest, ["materials.write"]
    )
    assert exposure_state["manifest"] is manifest
    assert outcomes["materials.write"] is True
    assert {"write_entity_change", "write_material_change"} <= added_names
    # The next batch declares the new tools, and only then.
    assert {tool.name for tool in next_tools} == set(next_manifest.selected_tool_names)
    assert "write_entity_change" in {tool.name for tool in next_tools}
    assert {"write_entity_change", "write_material_change"} <= set(
        next_manifest.selected_tool_names
    )
    assert next_manifest.exposure_version > manifest.exposure_version
    assert store.list_entities() == []
    assert store.list_proposals() == []
    assert store.list_commits() == []


def test_cross_domain_group_expands_in_the_same_next_batch(tmp_path):
    _store, _journal, context = _setup(tmp_path)
    registry = build_story_tool_registry()
    harness = CoreHarness(
        registry,
        stream_fn=stepping(assistant(text("ok"))),
        routing_mode="routed",
        routing_strategy="rules",
        semantic_priority="rules_only",
    )
    _exposed_context, _tools, manifest = _run(
        harness._prepare_exposure(context, "先看一下项目")
    )

    _context, next_tools, next_manifest, added_names, outcomes = harness._expand_exposure(
        _exposed_context, manifest, ["materials.write", "workspace.read"]
    )

    assert outcomes == {"materials.write": True, "workspace.read": True}
    names = {tool.name for tool in next_tools}
    assert {"write_entity_change", "list_directory", "read_file"} <= names
    assert names == set(next_manifest.selected_tool_names)
    assert {"materials.write", "workspace.read"} <= set(next_manifest.capability_ids)


def test_capability_catalog_lists_deployment_groups_without_schemas(tmp_path):
    """§5.1：目录给出稳定 ID、短描述与读/候选/写类别，不给 schema 或秘密。"""

    from backend.agent_harness import instructions_for

    _store, _journal, context = _setup(tmp_path)
    registry = build_story_tool_registry()
    harness = CoreHarness(
        registry,
        stream_fn=stepping(assistant(text("ok"))),
        routing_mode="routed",
        routing_strategy="rules",
        semantic_priority="rules_only",
    )
    exposed, _tools, manifest = _run(harness._prepare_exposure(context, "先看一下项目"))

    catalog = instructions_for(exposed)

    assert "Deployable tool capabilities" in catalog
    for capability_id in ("materials.write", "materials.propose", "materials.apply", "workspace.read"):
        assert f"- {capability_id} [" in catalog
    assert "materials.apply [write, available]" in catalog
    assert "routing.discovery [read, declared]" in catalog
    # No schema dump, no credentials, no provider identity.
    assert '"properties"' not in catalog
    assert "api_key" not in catalog.lower()
    assert manifest.selected_tool_names  # the declared marker came from the manifest


def test_capability_catalog_pages_instead_of_silently_truncating():
    """超限时明确说明省略了多少组，而不是静默截断让模型猜 ID。"""

    from backend.agent_tool_routing import capability_catalog_text

    full = capability_catalog_text(
        discoverable_ids=[item.id for item in ROUTING_CAPABILITIES],
        declared_tool_names=[],
    )
    small = capability_catalog_text(
        discoverable_ids=[item.id for item in ROUTING_CAPABILITIES],
        declared_tool_names=[],
        limit_chars=600,
    )

    assert len(full) > len(small)
    assert "further groups omitted" in small
    for line in small.splitlines():
        if line.startswith("- "):
            assert " [" in line and "] " in line
