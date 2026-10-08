"""AM21：资料候选工具在 Agent 目录里注册、只暂存，并复用既有审批/提交路径。"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest
from pydantic import ValidationError

from backend.agent_tool_schemas import StageMaterialChangeArgs
from backend.agent_tools import (
    AgentToolContext,
    _tool_args_hash,
    _commit_approved_story_proposal,
    build_story_tool_registry,
)
from backend.agent_store import AgentStore
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_service import MaterialTypeService
from backend.story_state import StoryStateStore
from backend.story_state_base import StoryStateError
from material_fixtures import material_notes, material_store


def _context(tmp_path, *, tool_call_id: str = "call-1"):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={},
        tool_call_id=tool_call_id,
    )
    return store, context


def _stage(store, context, entity, *, summary: str = "候选简介", **extra):
    registry = build_story_tool_registry()
    definition = registry.get("stage_material_change")
    args = definition.args_model(
        entity_id=entity["id"],
        source_revision=store.get_entity(entity["id"])["revision_id"],
        changes={"summary": summary},
        reason="整理",
        **extra,
    )
    return asyncio.run(definition.handler(context, args))


def test_material_candidate_tool_is_registered_as_pending_proposal_only():
    registry = build_story_tool_registry()
    definition = registry.get("stage_material_change")

    assert definition.access == "propose"
    assert definition.requires_approval is False
    assert definition.auto_commit_on_approval is False
    assert definition.category == "story.propose"
    assert definition.args_model is StageMaterialChangeArgs
    visible = {item.name for item in registry.visible_definitions()}
    assert "stage_material_change" in visible


def test_tool_stages_a_pending_candidate_without_touching_canon(tmp_path):
    store, context = _context(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介-内部")
    before = store.get_entity(entity["id"])

    result = _stage(store, context, entity)

    assert result["status"] == "pending"
    assert result["kind"] == "material_update"
    assert result["affected"]["entity_id"] == entity["id"]
    proposal = store.get_proposal(result["proposal_id"])
    assert proposal["status"] == "pending"
    assert store.get_entity(entity["id"])["summary"] == "旧简介-内部"
    assert store.get_entity(entity["id"])["revision_id"] == before["revision_id"]

    # 工具结果不回带 before / after / 全文，也不回带库里的旧值。
    serialized = json.dumps(result, ensure_ascii=False, default=str)
    assert "旧简介-内部" not in serialized
    assert "before" not in result and "after" not in result and "changes" not in result


def test_approving_material_candidate_tool_keeps_the_proposal_pending(tmp_path):
    store, context = _context(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="material-stage", prompt="提出资料修改")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="material-worker")
    tool_call_id = "material-call"
    approved_context = replace(
        context,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
        operation_journal=journal,
    )
    definition = build_story_tool_registry().get("stage_material_change")
    raw_args = {
        "entity_id": entity["id"],
        "source_revision": store.get_entity(entity["id"])["revision_id"],
        "changes": {"summary": "候选简介"},
        "reason": "整理",
    }
    preview = build_story_tool_registry().preview_call(
        "stage_material_change", approved_context, raw_args, operation_id="material-operation"
    )
    approved_context = replace(
        approved_context,
        approved_interactions={
            tool_call_id: {
                "status": "resolved",
                "args_hash": _tool_args_hash(raw_args),
                "preview": preview,
            }
        },
    )

    result = asyncio.run(
        build_story_tool_registry().invoke_tool_neutral(
            "stage_material_change", approved_context, tool_call_id, raw_args
        )
    )

    proposal = store.get_proposal(result["proposal_id"])
    assert result["status"] == "pending"
    assert proposal["status"] == "pending"
    assert store.get_entity(entity["id"])["summary"] == "旧简介"


def test_tool_result_does_not_leak_hidden_extension_values(tmp_path):
    store, context = _context(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    fields = MaterialFieldService(store, material_notes(tmp_path))
    field = fields.create_field("builtin:character", "灵根", "text")
    current = fields.read_values(entity["id"])
    fields.write_values(entity["id"], {field["id"]: "天风雷-绝密"}, current["revision_id"])

    result = _stage(store, context, entity)

    serialized = json.dumps(result, ensure_ascii=False, default=str)
    assert "天风雷-绝密" not in serialized
    assert field["id"] not in serialized


def test_retried_tool_call_returns_the_same_candidate(tmp_path):
    store, context = _context(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")

    first = _stage(store, context, entity)
    second = _stage(store, context, entity)

    assert second["proposal_id"] == first["proposal_id"]
    with store._connect() as connection:
        pending = connection.execute(
            "SELECT COUNT(*) FROM proposals WHERE project_id = ? AND kind = 'material_update'",
            (store.project_id,),
        ).fetchone()[0]
    assert pending == 1


def test_author_only_material_is_refused_without_echoing_its_name(tmp_path):
    store, context = _context(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    type_row = types.create_type("势力设定", base_kind="organization")
    created = types.create_material(type_row["id"], "青云宗", "绝密简介")

    registry = build_story_tool_registry()
    definition = registry.get("stage_material_change")
    args = definition.args_model(entity_id=created["id"], changes={"summary": "候选简介"})

    with pytest.raises(StoryStateError) as exc:
        asyncio.run(definition.handler(context, args))
    assert "青云宗" not in str(exc.value)
    assert "绝密简介" not in str(exc.value)


def test_args_schema_forbids_extra_and_authority_fields():
    with pytest.raises(ValidationError):
        StageMaterialChangeArgs(entity_id="ent_1", changes={}, project_id="alpha")
    with pytest.raises(ValidationError):
        StageMaterialChangeArgs(entity_id="ent_1", changes={}, provider="openai")
    with pytest.raises(ValidationError):
        StageMaterialChangeArgs(entity_id="ent_1", changes={}, model="gpt")
    with pytest.raises(ValidationError):
        StageMaterialChangeArgs(changes={})

    args = StageMaterialChangeArgs(entity_id="ent_1", changes={"summary": "候选"}, reason="整理")
    assert args.source_revision is None
    assert args.reason == "整理"


def test_approved_candidate_commits_through_the_review_path(tmp_path):
    store, context = _context(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")

    result = _stage(store, context, entity)

    committed = _commit_approved_story_proposal(context, result)

    assert committed["status"] == "committed"
    assert committed["affected"]["entity_id"] == entity["id"]
    assert store.get_entity(entity["id"])["summary"] == "候选简介"
    assert [commit["message"] for commit in store.list_commits()][:1] == ["Agent 已确认的故事变更"]


def test_tampered_candidate_payload_is_refused_at_the_review_boundary(tmp_path):
    store, context = _context(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    proposal = store.create_proposal(
        kind="material_update",
        payload={
            "entity_id": entity["id"],
            "changes": {"kind": "chapter"},
            "reason": "被改过的载荷",
        },
        source_revision=store.get_entity(entity["id"])["revision_id"],
    )

    with pytest.raises(Exception) as exc:
        _commit_approved_story_proposal(
            context, {"proposal_id": proposal["id"], "affected": {}}
        )

    assert "kind" in str(exc.value)
    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert store.get_proposal(proposal["id"])["status"] == "pending"
