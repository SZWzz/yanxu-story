"""Regression tests for the shared Story record/document write boundary."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from backend.agent_store import AgentStore
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tools import _tool_args_hash, build_story_tool_registry
from backend.agent_tool_files import write_file
from backend.agent_tool_schemas import WriteFileArgs
from backend.document_service import DocumentService
from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore
from backend import story_write_coordinator


def _tool_context(story: StoryStateStore, notes: Path, request_id: str) -> AgentToolContext:
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id=request_id, prompt="更新规则文档")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="test-worker")
    assert attempt is not None
    return AgentToolContext(
        project_id=story.project_id,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        authorization_mode="full",
    )


@pytest.mark.parametrize(
    ("kind", "name"),
    [("character", "林默"), ("place", "雾港"), ("term", "潮汐历")],
)
def test_entity_update_survives_rule_resync(tmp_path, kind: str, name: str):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind=kind, name=name, summary="旧简介")
    sync_story_record(notes, story, "entity", entity)
    source = story.get_entity(entity["id"])["metadata"]["story_rule_source"]
    document = notes / source["document_path"]
    operation_id = f"agent-source-{kind}"
    proposal = story.create_proposal(
        kind="entity_update",
        payload={
            "entity_id": entity["id"],
            "expected_revision_id": entity["revision_id"],
            "expected_updated_at": entity["updated_at"],
            "changes": {"summary": "作者批准的新简介"},
        },
        source_revision=entity["revision_id"],
        before=entity,
        commit_message="更新资料简介",
        actor="agent",
        operation_id=operation_id,
    )

    result = ReviewService(story, notes_root=notes).commit_agent_proposal(
        proposal_id=proposal["id"],
        message=f"更新资料简介 [agent-operation:{operation_id}]",
        author="author via Agent",
    )

    assert story.get_entity(entity["id"])["summary"] == "作者批准的新简介"
    assert f"<!-- storyide:entity:{entity['id']} -->" in document.read_text(encoding="utf-8")
    assert "作者批准的新简介" in document.read_text(encoding="utf-8")
    sync_story_rule_documents(notes, story)
    assert story.get_entity(entity["id"])["summary"] == "作者批准的新简介"

    commit = story.get_commit(result["commit"]["id"])
    assert commit is not None
    assert operation_id in commit["message"]
    committed_entity = next(row for row in commit["snapshot"]["entities"] if row["id"] == entity["id"])
    assert committed_entity["summary"] == "作者批准的新简介"


@pytest.mark.parametrize(
    ("proposal_kind", "payload", "record_type", "record_name"),
    [
        (
            "fact_create",
            {
                "action": "create",
                "changes": {
                    "subject_entity_id": "subject-id",
                    "predicate": "知道",
                    "object_value": "潮汐历",
                    "status": "active",
                    "source": "author",
                    "confidence": "confirmed",
                    "notes": "作者确认",
                },
            },
            "fact",
            "作者确认",
        ),
        (
            "thread_create",
            {
                "action": "create",
                "changes": {"title": "灯塔线", "summary": "调查灯塔", "status": "open"},
            },
            "thread",
            "灯塔线",
        ),
    ],
)
def test_typed_record_creation_syncs_its_stable_rule_source(
    tmp_path, proposal_kind: str, payload: dict, record_type: str, record_name: str
):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    subject = story.create_entity(kind="character", name="林默", summary="作者视角")
    changes = dict(payload["changes"])
    if record_type == "fact":
        changes.update(
            subject_entity_id=subject["id"],
            object_entity_id=None,
            evidence=[],
            valid_from=None,
            valid_to=None,
        )
    payload = {**payload, "changes": changes}
    proposal = story.create_proposal(
        kind=proposal_kind,
        payload=payload,
        source_revision="source-revision",
        before={},
        commit_message="创建故事记录",
        actor="agent",
        operation_id=f"create-{record_type}-source",
    )

    result = ReviewService(story, notes_root=notes).commit_agent_proposal(
        proposal_id=proposal["id"],
        message=f"创建 {record_type} [agent-operation:create-{record_type}-source]",
        author="author via Agent",
    )

    if record_type == "fact":
        record = story.list_facts(limit=10)[0]
    else:
        record = story.list_threads(limit=10)[0]
    assert record["metadata"]["story_rule_source"]["entry_key"] == f"{record_type}:{record['id']}"
    source = record["metadata"]["story_rule_source"]
    document = notes / source["document_path"]
    assert f"<!-- storyide:{record_type}:{record['id']} -->" in document.read_text(encoding="utf-8")
    assert story.get_commit(result["commit"]["id"]) is not None


@pytest.mark.parametrize("tool_name", ["write_file", "apply_patch"])
def test_rule_file_write_updates_entity_projection(tmp_path, tool_name: str):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, story, "entity", entity)
    path = notes / "人物.md"
    current = path.read_text(encoding="utf-8")
    context = _tool_context(story, notes, f"{tool_name}-source")
    operation_id = f"source-{tool_name}-operation"

    if tool_name == "write_file":
        args = {
            "path": "人物.md",
            "content": current.replace("- 简介：旧简介", "- 简介：作者写入的新简介"),
            "mode": "replace",
            "expected_hash": hashlib.sha256(current.encode("utf-8")).hexdigest(),
        }
    else:
        args = {
            "path": "人物.md",
            "find": "- 简介：旧简介",
            "replace": "- 简介：作者补丁的新简介",
            "expected_hash": hashlib.sha256(current.encode("utf-8")).hexdigest(),
        }

    result = asyncio.run(
        build_story_tool_registry().invoke_tool_neutral(tool_name, context, operation_id, args)
    )

    expected_summary = "作者写入的新简介" if tool_name == "write_file" else "作者补丁的新简介"
    assert result["path"] == "人物.md"
    assert story.get_entity(entity["id"])["summary"] == expected_summary
    assert f"<!-- storyide:entity:{entity['id']} -->" in path.read_text(encoding="utf-8")
    assert f"- 简介：{expected_summary}" in path.read_text(encoding="utf-8")
    sync_story_rule_documents(notes, story)
    assert story.get_entity(entity["id"])["summary"] == expected_summary

    # The filesystem write itself has a durable, project-scoped operation receipt.
    operation = DocumentService(story, notes).operation_status(result["operation_id"])
    assert operation is not None and operation["status"] == "applied"
    commit = story.get_commit(result["story_commit"]["id"])
    assert commit is not None and result["operation_id"] in commit["message"]
    committed_entity = next(row for row in commit["snapshot"]["entities"] if row["id"] == entity["id"])
    assert committed_entity["summary"] == expected_summary


def test_ambiguous_stable_marker_is_rejected_before_document_write(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, story, "entity", entity)
    path = notes / "人物.md"
    current = path.read_text(encoding="utf-8")
    context = _tool_context(story, notes, "ambiguous-marker")
    args = {
        "path": "人物.md",
        "content": current + current,
        "mode": "replace",
        "expected_hash": hashlib.sha256(current.encode("utf-8")).hexdigest(),
    }

    with pytest.raises(ToolRejected, match="ambiguous stable Story identity"):
        asyncio.run(build_story_tool_registry().invoke_tool_neutral("write_file", context, "call-ambiguous", args))

    assert path.read_text(encoding="utf-8") == current
    assert story.get_entity(entity["id"])["summary"] == "旧简介"
    operation = context.operation_journal.list_operations(context.turn_id)[0]
    assert operation["status"] == "failed"
    assert DocumentService(story, notes).operation_status(operation["operation_id"]) is None


@pytest.mark.parametrize(
    ("restore_succeeds", "expected_status"),
    [(True, "failed"), (False, "outcome_unknown")],
)
def test_rule_file_and_projection_failure_has_an_explicit_operation_outcome(
    tmp_path, monkeypatch, restore_succeeds: bool, expected_status: str
):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, story, "entity", entity)
    path = notes / "人物.md"
    current = path.read_text(encoding="utf-8")
    changed = current.replace("- 简介：旧简介", "- 简介：新简介")
    context = _tool_context(story, notes, "sync-failure")
    monkeypatch.setattr(
        story_write_coordinator,
        "sync_story_rule_documents",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("injected projection failure")),
    )
    if not restore_succeeds:
        monkeypatch.setattr(DocumentService, "_restore_write_if_untouched", lambda *_args, **_kwargs: False)

    with pytest.raises(ToolRejected):
        asyncio.run(
            build_story_tool_registry().invoke_tool_neutral(
                "write_file",
                context,
                "call-sync-failure",
                {
                    "path": "人物.md",
                    "content": changed,
                    "mode": "replace",
                    "expected_hash": hashlib.sha256(current.encode("utf-8")).hexdigest(),
                },
            )
        )

    operation = context.operation_journal.list_operations(context.turn_id)[0]
    assert operation["status"] == expected_status
    reopened = StoryStateStore(tmp_path / "vault", project_id="alpha")
    document_operation = DocumentService(reopened, notes).operation_status(operation["operation_id"])
    assert document_operation is not None and document_operation["status"] == expected_status
    assert AgentStore(reopened).get_operation(operation["operation_id"])["status"] == expected_status
    assert reopened.get_entity(entity["id"])["summary"] == "旧简介"
    assert path.read_text(encoding="utf-8") == (changed if not restore_succeeds else current)


def test_rule_file_operation_replay_returns_the_committed_projection_receipt(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, story, "entity", entity)
    path = notes / "人物.md"
    current = path.read_text(encoding="utf-8")
    args = {
        "path": "人物.md",
        "content": current.replace("- 简介：旧简介", "- 简介：一次提交"),
        "mode": "replace",
        "expected_hash": hashlib.sha256(current.encode("utf-8")).hexdigest(),
    }
    context = replace(_tool_context(story, notes, "replay-rule-sync"), operation_id="stable-operation-id")
    parsed_args = WriteFileArgs.model_validate(args)
    hash_text = lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest()

    first = asyncio.run(
        write_file(context, parsed_args, sha256_text=hash_text, tool_args_hash=_tool_args_hash)
    )
    reopened = StoryStateStore(tmp_path / "vault", project_id="alpha")
    replay_context = replace(context, store=reopened, operation_journal=None)
    replay = asyncio.run(
        write_file(replay_context, parsed_args, sha256_text=hash_text, tool_args_hash=_tool_args_hash)
    )

    assert first["operation_id"] == replay["operation_id"]
    assert replay["story_sync"]["status"] == "synced"
    assert replay["story_commit"]["id"] == first["story_commit"]["id"]
    assert replay["operation_id"] in replay["story_commit"]["message"]
    assert reopened.get_entity(entity["id"])["summary"] == "一次提交"
    assert len(reopened.list_entities(status=None)) == 1
