"""AM21：资料候选工具在 Agent 目录里注册、只暂存，并复用既有审批/提交路径。"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest
from pydantic import ValidationError

from backend.agent_tool_schemas import ApplyStoryProposalsArgs, StageMaterialChangeArgs
from backend.agent_tools import (
    AgentToolContext,
    _tool_args_hash,
    _commit_approved_story_proposal,
    build_story_tool_registry,
)
from backend.agent_tool_outcomes import ToolDeferred, ToolRejected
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


def _approved_apply_context(registry, context, proposal_ids):
    call_id = str(context.tool_call_id or "call-1")
    raw_args = {"proposal_ids": list(proposal_ids)}
    preview = registry.preview_call(
        "apply_story_proposals", context, raw_args, operation_id="approved-apply"
    )
    manifest = {
        "project_id": context.project_id,
        "session_id": context.session_id,
        "turn_id": context.turn_id,
        "profile_ids": ["materials_apply"],
        "rule_ids": ["materials.apply.v1"],
        "intent_phases": ["apply"],
        "selected_tool_names": ["apply_story_proposals"],
    }
    return replace(
        context,
        context_snapshot={**context.context_snapshot, "tool_exposure_manifest": manifest},
        # TA01: the handler is called directly here, so the frozen preview
        # baseline the gateway would install is supplied explicitly. The route
        # manifest above stays only as protocol-consistency evidence.
        approval_baseline=dict(preview["approval_baseline"]),
        approved_interactions={
            call_id: {
                "status": "resolved",
                "args_hash": preview["approval_baseline"]["args_hash"],
                "preview": preview,
            }
        },
    )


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


def test_reapplying_committed_story_proposal_returns_an_unambiguous_idempotent_receipt(tmp_path):
    store, context = _context(tmp_path)
    proposal = store.create_proposal(
        kind="entity_create",
        payload={"name": "林默"},
        source_revision="story-revision-1",
        operation_id="session-1:turn-1:proposal-1",
    )
    store.set_proposal_status(proposal["id"], "committed")
    registry = build_story_tool_registry()
    args = ApplyStoryProposalsArgs(proposal_ids=[proposal["id"]])
    context = _approved_apply_context(registry, context, args.proposal_ids)

    result = asyncio.run(
        registry.get("apply_story_proposals").handler(context, args)
    )

    assert result["complete"] is True
    assert result["requested_count"] == 1
    assert result["committed_count"] == 0
    assert result["already_committed_count"] == 1
    assert result["failed_count"] == 0
    assert "新写入 0 项" in result["message"]
    assert "之前已采用 1 项" in result["message"]


def test_active_apply_capability_cannot_preview_another_projects_proposal(tmp_path):
    store, context = _context(tmp_path)
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(
        session["id"], request_id="cross-project-apply", prompt="采用这条提案"
    )
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="apply-worker")
    assert attempt is not None
    other_project = StoryStateStore(tmp_path / "vault", project_id="beta")
    other_project.create_project(project_id="beta", name="beta")
    foreign = other_project.create_proposal(
        kind="entity_create",
        payload={"name": "不应跨项目采用"},
        source_revision="story-revision-beta",
        operation_id="session-1:turn-1:beta-proposal",
    )
    context = replace(
        context,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        operation_journal=journal,
        context_snapshot={
            **context.context_snapshot,
            "tool_exposure_manifest": {
                "project_id": "alpha",
                "session_id": session["id"],
                "turn_id": turn["id"],
                "profile_ids": ["materials_apply"],
                "rule_ids": ["materials.apply.v1"],
                "intent_phases": ["apply"],
                "selected_tool_names": ["apply_story_proposals"],
            },
        },
    )
    registry = build_story_tool_registry()

    # TA01: without a server-recorded confirmation there is no approval at all.
    with pytest.raises((ToolDeferred, ToolRejected)):
        asyncio.run(
            registry.invoke_tool_neutral(
                "apply_story_proposals",
                context,
                "cross-project-apply",
                {"proposal_ids": [foreign["id"]]},
            )
        )

    # Even the server-side preview refuses another project's proposal id, which
    # is the lookup that actually enforces project isolation.
    with pytest.raises(StoryStateError, match="proposal_not_found"):
        registry.preview_call(
            "apply_story_proposals",
            context,
            {"proposal_ids": [foreign["id"]]},
            operation_id="cross-project-apply",
        )

    assert store.get_proposal(foreign["id"]) is None
    assert other_project.get_proposal(foreign["id"])["status"] == "pending"
    assert other_project.list_commits() == []
    assert journal.list_operations(turn["id"]) == []


def test_agent_query_story_state_uses_the_shared_query_service(tmp_path):
    from dataclasses import replace

    from pydantic import ValidationError

    from backend.agent_tool_schemas import QueryStoryStateArgs

    store, context = _context(tmp_path)
    person = store.create_entity(kind="character", name="示例人物")
    position = store.create_position(label="渡口之后", ordinal=30)
    event = store.create_event(title="灯标熄灭", position_id=position["id"])
    thread = store.create_thread(title="失踪的账簿", entity_ids=[person["id"]])
    store.add_thread_node(
        thread["id"], stage="progress", event_id=event["id"], position_id=position["id"]
    )
    facts = [
        store.create_fact(
            subject_entity_id=person["id"],
            predicate=f"secret_{index}",
            object_value=f"秘密{index}",
        )
        for index in range(2)
    ]
    for index, fact in enumerate(facts):
        store.record_cognition(
            person["id"], record_type="fact", record_id=fact["id"],
            stance="knows", content=f"知道秘密{index}",
        )
    context = replace(context, context_snapshot={"scope": "author"})
    definition = build_story_tool_registry().get("query_story_state")
    assert definition.access == "read"
    assert definition.requires_approval is False
    with pytest.raises(ValidationError):
        QueryStoryStateArgs(
            entity_id=person["id"], position_id=position["id"], viewer_entity_id=person["id"]
        )

    result = asyncio.run(
        definition.handler(
            context,
            QueryStoryStateArgs(entity_id=person["id"], position_id=position["id"], limit=1),
        )
    )

    events = result["domains"]["canonical"]["timeline"]["events"]
    assert [row["event"]["id"] for row in events] == [event["id"]]
    assert result["project_id"] == "alpha"
    assert result["coverage"]["next_cursor"]
    second = asyncio.run(
        definition.handler(
            context,
            QueryStoryStateArgs(
                entity_id=person["id"], position_id=position["id"], limit=1,
                cursor=result["coverage"]["next_cursor"],
            ),
        )
    )
    assert len(second["domains"]["cognition"]) == 1
    assert second["domains"]["cognition"][0]["id"] != result["domains"]["cognition"][0]["id"]


def test_agent_story_changeset_tools_stage_and_revalidate_one_candidate(tmp_path):
    from dataclasses import replace

    from backend.agent_tool_schemas import StageStoryChangesetArgs, ValidateStoryChangesetArgs

    store, context = _context(tmp_path)
    context = replace(context, context_snapshot={"scope": "author"})
    person = store.create_entity(kind="character", name="示例人物", summary="旧简介")
    registry = build_story_tool_registry()
    stage_definition = registry.get("stage_story_changeset")
    validate_definition = registry.get("validate_story_changeset")
    assert stage_definition.access == "propose"
    assert stage_definition.requires_approval is False
    assert validate_definition.access == "read"
    with pytest.raises(ValidationError):
        StageStoryChangesetArgs(
            actions=[
                {
                    "action_id": "update-summary",
                    "type": "set_material_fields",
                    "entity_id": person["id"],
                    "core": {"summary": "渡口受伤"},
                }
            ],
            intent_category="explicit_write",
        )

    args = StageStoryChangesetArgs(
        actions=[
            {
                "action_id": "update-summary",
                "type": "set_material_fields",
                "entity_id": person["id"],
                "core": {"summary": "渡口受伤"},
            }
        ]
    )
    first = asyncio.run(stage_definition.handler(context, args))
    replayed = asyncio.run(stage_definition.handler(context, args))
    proposal = store.get_proposal(first["proposal_id"])
    validation = asyncio.run(
        validate_definition.handler(
            context, ValidateStoryChangesetArgs(proposal_id=first["proposal_id"])
        )
    )

    assert first["proposal_id"] == replayed["proposal_id"]
    assert proposal["kind"] == "story_changeset"
    assert proposal["payload"]["intent_category"] == "candidate"
    assert validation["status"] == "valid"
    assert validation["actions"][0]["after"]["core"]["summary"] == "渡口受伤"
    assert store.get_entity(person["id"])["summary"] == "旧简介"
    assert store.list_commits() == []


def test_agent_adopts_one_story_changeset_through_the_authorized_review_executor(tmp_path):
    from dataclasses import replace

    from backend.agent_tool_schemas import StageStoryChangesetArgs
    from backend.story_material_operations import get_operation

    store, context = _context(tmp_path)
    context = replace(context, context_snapshot={"scope": "author"})
    person = store.create_entity(kind="character", name="示例人物", summary="旧简介")
    registry = build_story_tool_registry()
    staged = asyncio.run(
        registry.get("stage_story_changeset").handler(
            context,
            StageStoryChangesetArgs(
                actions=[{
                    "action_id": "update-summary",
                    "type": "set_material_fields",
                    "entity_id": person["id"],
                    "core": {"summary": "渡口受伤"},
                }],
            ),
        )
    )
    apply_args = ApplyStoryProposalsArgs(proposal_ids=[staged["proposal_id"]])
    context = _approved_apply_context(registry, context, apply_args.proposal_ids)
    operation_id = "agent-story-changeset-apply"
    operation_args_hash = "agent-story-changeset-args-hash"
    context = replace(
        context,
        operation_id=operation_id,
        approval_baseline={**context.approval_baseline, "args_hash": operation_args_hash},
    )
    before = {item["id"] for item in store.list_commits()}

    applied = asyncio.run(
        registry.get("apply_story_proposals").handler(context, apply_args)
    )

    receipt = get_operation(store, f"story_changeset:{staged['proposal_id']}")
    assert applied["complete"] is True
    assert applied["committed_count"] == 1
    assert len({item["id"] for item in store.list_commits()} - before) == 1
    assert store.get_proposal(staged["proposal_id"])["status"] == "committed"
    assert store.get_entity(person["id"])["summary"] == "渡口受伤"
    assert receipt["result"]["agent_operation_id"] == operation_id
    assert receipt["result"]["agent_operation_args_hash"] == operation_args_hash


def test_partial_story_proposal_apply_receipt_names_failed_and_unattempted_items(tmp_path, monkeypatch):
    store, context = _context(tmp_path)
    proposals = [
        store.create_proposal(
            kind="entity_create",
            payload={"name": f"人物 {index}"},
            source_revision="story-revision-1",
            operation_id=f"session-1:turn-1:proposal-{index}",
        )
        for index in range(1, 4)
    ]
    registry = build_story_tool_registry()
    args = ApplyStoryProposalsArgs(proposal_ids=[row["id"] for row in proposals])
    context = _approved_apply_context(registry, context, args.proposal_ids)

    class _Review:
        def __init__(self, *_args, **_kwargs):
            pass

        def commit_agent_proposal(self, *, proposal_id, message):
            if proposal_id == proposals[1]["id"]:
                raise StoryStateError("proposal apply failed")
            return {"commit": {"id": f"commit-{proposal_id}"}}

    monkeypatch.setattr("backend.agent_tool_proposals.ReviewService", _Review)
    result = asyncio.run(
        registry.get("apply_story_proposals").handler(context, args)
    )

    assert result["complete"] is False
    assert result["requested_count"] == 3
    assert result["committed_count"] == 1
    assert result["already_committed_count"] == 0
    assert result["failed_count"] == 1
    assert result["failed"]["proposal_id"] == proposals[1]["id"]
    assert result["not_attempted_proposal_ids"] == [proposals[2]["id"]]
    assert "新写入 1 项" in result["message"]
    assert "1 项未尝试" in result["message"]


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
