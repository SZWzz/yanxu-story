from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from dataclasses import replace

import pytest
from pydantic import ValidationError
from typing import get_args

from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_schemas import RequestToolCapabilitiesArgs, ToolCapabilityId
from backend.agent_tool_routing import (
    ROUTING_CAPABILITIES,
    discoverable_capability_ids,
)
from backend.agent_tools import _request_tool_capabilities, build_story_tool_registry


ALL_TOOL_NAMES = tuple(sorted({name for item in ROUTING_CAPABILITIES for name in item.tool_names}))


def _deployment(*_ignored_profiles, **kwargs):
    """TA02: discovery eligibility no longer depends on the classification.

    The positional arguments used to be matched profile ids; they are kept so
    the call sites stay readable, and are deliberately ignored.
    """

    kwargs.setdefault("registered_names", ALL_TOOL_NAMES)
    kwargs.setdefault("candidate_names", ALL_TOOL_NAMES)
    return discoverable_capability_ids(**kwargs)


def _discovery_context(
    eligible_groups,
    *,
    candidate_names=None,
    registered_names=None,
    available_tool_names=(),
    authorization_mode="ask",
):
    all_names = {name for item in ROUTING_CAPABILITIES for name in item.tool_names}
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
        context_snapshot={
            "_tool_routing_runtime_state": {"discovery_calls": 0, "expansion_count": 0},
            "_tool_routing_declaration_tokens": {
                item.id: 1_200 for item in ROUTING_CAPABILITIES
            },
            "_tool_routing_capability_tools": {
                item.id: item.tool_names for item in ROUTING_CAPABILITIES
            },
            "_tool_routing_capability_policy": {
                item.id: {
                    "phases": item.phases,
                    "effect_tags": item.effect_tags,
                    "approval_modes": (
                        ("ask", "auto", "full")
                        if "canon_write" in item.effect_tags and "apply" in item.phases
                        else ("ask",)
                        if "candidate_write" in item.effect_tags
                        else ()
                    ),
                }
                for item in ROUTING_CAPABILITIES
            },
            "_tool_routing_candidate_names": sorted(all_names if candidate_names is None else candidate_names),
            "_tool_routing_registered_names": sorted(all_names if registered_names is None else registered_names),
            "_tool_routing_eligible_groups": sorted(eligible_groups),
        },
        tool_call_id="discover-capability",
        available_tool_names=frozenset(available_tool_names),
        authorization_mode=authorization_mode,
    )


def _discover(context, group):
    return asyncio.run(_request_tool_capabilities(context, RequestToolCapabilitiesArgs(groups=[group])))


def test_capability_discovery_is_a_small_sequential_read_tool():
    definition = build_story_tool_registry().get("request_tool_capabilities")

    assert definition is not None
    assert definition.model_visible is True
    assert definition.access == "read"
    assert definition.sequential is True
    assert definition.requires_approval is False
    assert definition.max_result_chars <= 2_000


def test_discovery_schema_accepts_one_to_three_known_groups_and_rejects_other_authority():
    parsed = RequestToolCapabilitiesArgs(groups=["story.context", "materials.read"])

    assert parsed.groups == ["story.context", "materials.read"]
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=[])
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["story.context", "chapter.read", "materials.read", "story.review"])
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["secret.hidden_tool"])
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["story.context"], tool_names=["write_chapter"])


def test_discovery_schema_rejects_duplicate_groups():
    with pytest.raises(ValidationError):
        RequestToolCapabilitiesArgs(groups=["story.context", "story.context"])


def test_discovery_schema_tracks_every_routable_capability_id():
    capability_ids = {item.id for item in ROUTING_CAPABILITIES}
    assert set(get_args(ToolCapabilityId)) == capability_ids
    schema = build_story_tool_registry().get("request_tool_capabilities").args_model.model_json_schema()
    assert set(schema["properties"]["groups"]["items"]["enum"]) == capability_ids
    assert RequestToolCapabilitiesArgs(groups=["chapter.draft"]).groups == ["chapter.draft"]


def test_discovery_eligibility_is_deployment_policy_not_profile_matching():
    """同一份部署可见面上，任何分类结果都得到同一个可申请集合。"""

    read_groups = set(_deployment("chapter_read"))
    propose_groups = set(_deployment("materials_propose"))
    apply_groups = set(_deployment("chapter_apply"))
    no_match_groups = set(_deployment())
    unknown_groups = set(_deployment("unrecognized_profile"))

    assert read_groups == propose_groups == apply_groups == no_match_groups == unknown_groups
    assert {"chapter.edit", "materials.propose", "materials.write", "materials.apply"} <= no_match_groups
    assert {"routing.discovery", "chapter.read", "materials.read", "workspace.read"} <= no_match_groups
    assert {"workspace.write", "workspace.command"} <= no_match_groups
    assert {
        "chapter.read", "story.context", "materials.read", "workspace.read",
    } <= no_match_groups
    # 依赖闭包随注册表展开，而不是按 profile 的阶段收窄。
    assert set(
        next(item for item in ROUTING_CAPABILITIES if item.id == "materials.write").requires
    ) <= no_match_groups


def test_a_partly_exposed_group_is_not_discoverable_as_a_unit():
    hidden = _deployment(
        candidate_names=[name for name in ALL_TOOL_NAMES if name != "write_entity_change"],
    )
    missing = _deployment(
        registered_names=[name for name in ALL_TOOL_NAMES if name != "run_bash"],
    )

    assert "materials.write" not in hidden
    assert "materials.read" in hidden
    assert "workspace.command" not in missing
    assert "materials.write" in missing


@pytest.mark.parametrize("phase", ["apply", "propose"])
def test_partial_material_capability_result_tells_agent_to_continue_with_available_apply(phase):
    """一组已生效、另一组新申请的混合回执：各自独立，且下一批可继续。"""

    capabilities = {item.id: item for item in ROUTING_CAPABILITIES}
    active_group = "materials.apply" if phase == "apply" else "materials.propose"
    pending_group = "materials.propose" if phase == "apply" else "materials.apply"
    available_tool_names = frozenset(
        (*capabilities["materials.read"].tool_names, *capabilities[active_group].tool_names)
    )
    context = _discovery_context(_deployment(), available_tool_names=available_tool_names)

    result = asyncio.run(
        _request_tool_capabilities(
            context,
            RequestToolCapabilitiesArgs(groups=["materials.propose", "materials.apply"]),
        )
    )
    rows = {
        row["capability"]: (row["status"], row["declaration_state"], row["reason_code"])
        for row in result["groups"]
    }

    # 已生效的那组是 active；未生效的那组只是排队，不会被拒绝。
    assert rows[active_group] == ("already_available", "active", "already_declared")
    assert rows[pending_group] == ("requested", "queued", "awaiting_batch_boundary")
    state = context.context_snapshot["_tool_routing_runtime_state"]
    assert state["pending_capability_requests"]


def test_unavailable_group_is_reported_as_deployment_policy_not_provider_health():
    context = _discovery_context(
        _deployment(),
        candidate_names=[name for name in ALL_TOOL_NAMES if name != "stage_entity_change"],
        available_tool_names=next(item.tool_names for item in ROUTING_CAPABILITIES if item.id == "materials.read"),
    )
    state = context.context_snapshot["_tool_routing_runtime_state"]

    result = asyncio.run(
        _request_tool_capabilities(
            context,
            RequestToolCapabilitiesArgs(groups=["materials.propose"]),
        )
    )

    assert {key: result["groups"][0][key] for key in ("capability", "status", "resolution")} == {
        "capability": "materials.propose",
        "status": "unavailable",
        "resolution": "deployment_hidden",
    }
    assert result["groups"][0]["reason_code"] == "not_exposed_by_configuration"
    assert result["groups"][0]["next_action"] == "inspect_configuration"
    assert "not evidence that a service is down" in result["note"]
    assert state["discovery_calls"] == 1
    assert state.get("pending_capability_requests") in (None, {})


def test_discovery_resolution_distinguishes_deployment_registration_capacity_and_approval():
    all_names = {name for item in ROUTING_CAPABILITIES for name in item.tool_names}
    propose_names = set(next(item.tool_names for item in ROUTING_CAPABILITIES if item.id == "materials.propose"))
    apply_names = set(next(item.tool_names for item in ROUTING_CAPABILITIES if item.id == "materials.apply"))

    deployment_hidden = _discover(
        _discovery_context(
            _deployment("materials_propose",),
            candidate_names=all_names - {next(iter(propose_names))},
        ),
        "materials.propose",
    )
    not_registered = _discover(
        _discovery_context(
            _deployment("materials_propose",),
            registered_names=all_names - {next(iter(propose_names))},
        ),
        "materials.propose",
    )
    needs_approval = _discover(
        _discovery_context(
            _deployment("materials_apply",),
            available_tool_names=apply_names,
            authorization_mode="auto",
        ),
        "materials.apply",
    )
    available = _discover(
        _discovery_context(
            _deployment("materials_propose",),
            authorization_mode="auto",
        ),
        "materials.propose",
    )

    assert not_registered["groups"][0]["resolution"] == "not_registered"
    assert deployment_hidden["groups"][0]["resolution"] == "deployment_hidden"
    assert not_registered["groups"][0]["resolution"] == "not_registered"
    assert needs_approval["groups"][0]["resolution"] == "needs_approval"
    assert available["groups"][0]["resolution"] == "available"


def test_old_call_and_expansion_counters_no_longer_stop_a_request():
    """TA02：3 次调用 / 2 次扩展不再是否决理由。"""

    eligible = _deployment("materials_propose")
    call_limit_context = _discovery_context(eligible)
    call_limit_state = call_limit_context.context_snapshot["_tool_routing_runtime_state"]
    call_limit_state["discovery_calls"] = 9

    call_limited = _discover(call_limit_context, "materials.propose")

    expansion_limit_context = _discovery_context(eligible)
    expansion_limit_state = expansion_limit_context.context_snapshot["_tool_routing_runtime_state"]
    expansion_limit_state["expansion_count"] = 7

    expansion_limited = _discover(expansion_limit_context, "materials.propose")

    assert call_limited["groups"][0]["status"] == "requested"
    assert call_limited["groups"][0]["declaration_state"] == "queued"
    assert expansion_limited["groups"][0]["status"] == "requested"
    assert expansion_limited["groups"][0]["declaration_state"] == "queued"
    assert call_limit_state["pending_capability_requests"]
    assert expansion_limit_state["pending_capability_requests"]


def test_repeated_refusal_is_terminal_after_the_second_identical_rejection():
    context = _discovery_context(
        _deployment(),
        registered_names=[name for name in ALL_TOOL_NAMES if name != "run_bash"],
    )

    rows = [_discover(context, "workspace.command")["groups"][0] for _ in range(3)]

    assert rows[0]["reason_code"] == "not_registered"
    assert rows[0]["next_action"] == "inspect_configuration"
    assert rows[1]["reason_code"] == "not_registered"
    assert rows[2]["reason_code"] == "repeated_refusal"
    assert rows[2]["next_action"] == "stop"
    assert context.context_snapshot["_tool_routing_runtime_state"]["refusals"] == {
        "workspace.command": 3
    }


def test_discovery_includes_both_readers_by_default_and_preserves_legacy_slot_filters():
    current = set(_deployment("chapter_read", context_reader_slot="current"))
    preview = set(_deployment("chapter_read", context_reader_slot="preview"))
    comparison = set(_deployment("context_compare", context_reader_slot="compare"))

    assert comparison == set(_deployment("chapter_read"))
    assert "story.context.preview" not in current
    assert "story.context.preview" in preview
    assert {"story.context", "story.context.preview"} <= comparison


def test_domain_substitute_blocking_moved_from_discovery_to_execution():
    """TA02/§5.4：发现不再按替代组抑制（那是首批排序），而执行层仍拦住旁路。"""

    discoverable = set(_deployment("chapter_apply"))
    capabilities = {item.id: item for item in ROUTING_CAPABILITIES}

    # 首批排序仍保留替代组元数据，供推荐排序使用。
    assert {"workspace.command", "workspace.write"} <= set(capabilities["chapter.edit"].forbidden_substitutes)
    # 但发现不因此拒绝通用组；旁路由执行层的资源/路径政策负责。
    assert {"workspace.command", "workspace.write"} <= discoverable
    from backend.agent_tool_files import reject_direct_chapter_write

    assert callable(reject_direct_chapter_write)


def test_candidate_capabilities_cannot_auto_adopt_after_tool_approval():
    registry = build_story_tool_registry()
    proposal_tools = [
        registry.get(name)
        for name in (
            "stage_entity_change",
            "stage_relationship_change",
            "stage_fact_change",
            "stage_material_change",
            "stage_thread_change",
        )
    ]

    assert all("candidate_write" in item.side_effects for item in proposal_tools)
    assert all(item.auto_commit_on_approval is False for item in proposal_tools)


def test_discovery_v1_distinguishes_queued_from_available_and_request_identity_survives_resume():
    context = _discovery_context(
        _deployment("materials_apply",),
        authorization_mode="auto",
    )
    first = _discover(context, "materials.apply")["groups"][0]
    resumed = _discover(replace(context, run_id="run-2", attempt_id="attempt-2"), "materials.apply")["groups"][0]

    assert first["status"] == "requested"  # legacy wire value remains compatible
    assert first["resolution"] == "needs_approval"  # kept as the legacy compatibility mapping
    assert first["status_schema_version"] == 1
    assert first["declaration_state"] == "queued"
    assert first["reason_code"] == "awaiting_batch_boundary"
    assert first["approval_requirement"] == "required_by_mode"
    assert first["next_action"] == "wait_batch"
    assert first["request_id"] == resumed["request_id"]
    assert first["source_tool_call_id"] == context.tool_call_id


def test_discovery_v1_reports_active_before_limits_and_keeps_mixed_groups_independent():
    apply_tools = next(item.tool_names for item in ROUTING_CAPABILITIES if item.id == "materials.apply")
    read_tools = next(item.tool_names for item in ROUTING_CAPABILITIES if item.id == "materials.read")
    context = _discovery_context(
        _deployment("chapter_read",),
        available_tool_names=read_tools,
    )
    state = context.context_snapshot["_tool_routing_runtime_state"]
    state.update(discovery_calls=9, expansion_count=7)

    rows = asyncio.run(
        _request_tool_capabilities(
            context,
            RequestToolCapabilitiesArgs(groups=["materials.read", "materials.apply"]),
        )
    )["groups"]

    read, apply = rows
    assert read["declaration_state"] == "active"
    assert read["reason_code"] == "already_declared"
    assert read["next_action"] == "continue"
    # 旧 3/2 计数器不再否决；未生效的组只是排队。
    assert apply["declaration_state"] == "queued"
    assert apply["reason_code"] == "awaiting_batch_boundary"
    assert apply["next_action"] == "wait_batch"


def test_discovery_v1_distinguishes_missing_metadata_from_capacity_status():
    eligible = _deployment("materials_propose")
    missing = _discovery_context(eligible)
    missing.context_snapshot.pop("_tool_routing_capability_policy")
    capacity_limited = _discovery_context(eligible)
    capacity_limited.context_snapshot["_tool_routing_capacity"] = {
        "schema_estimated_tokens": 24_000,
        "max_schema_estimated_tokens": 24_000,
    }

    unknown_row = _discover(missing, "materials.propose")["groups"][0]
    capacity_row = _discover(capacity_limited, "materials.propose")["groups"][0]

    assert unknown_row["declaration_state"] == "unknown"
    assert unknown_row["reason_code"] == "routing_metadata_missing"
    assert unknown_row["next_action"] == "inspect_status"
    assert capacity_row["declaration_state"] == "blocked"
    assert capacity_row["reason_code"] == "capacity_limit"
    assert capacity_row["next_action"] == "stop"


def test_discovery_without_tool_call_identity_does_not_claim_a_queued_request():
    context = replace(
        _discovery_context(_deployment("materials_propose",)),
        tool_call_id=None,
    )

    row = _discover(context, "materials.propose")["groups"][0]

    assert row["declaration_state"] == "unknown"
    assert row["reason_code"] == "routing_metadata_missing"
    assert row["next_action"] == "inspect_status"
    assert context.context_snapshot["_tool_routing_runtime_state"].get("pending_capability_requests") in (None, {})
