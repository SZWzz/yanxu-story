"""Approval must stay bound to the server preview even when the model omits revisions."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace

from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import _tool_args_hash, build_story_tool_registry
from backend.story_state import StoryStateStore
from backend.story_record_markdown import sync_story_record


def _context(story: StoryStateStore, notes, request_id: str) -> AgentToolContext:
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="ask")
    turn = journal.create_turn(session["id"], request_id=request_id, prompt="更新故事资料")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="approval-test")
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
        authorization_mode="ask",
        context_snapshot={"scope": "author"},
    )


def _approved(registry, context: AgentToolContext, name: str, args: dict, call_id: str):
    preview = registry.preview_call(name, context, args, operation_id=f"approved-{call_id}")
    return replace(
        context,
        approved_interactions={
            call_id: {"status": "resolved", "args_hash": _tool_args_hash(args), "preview": preview}
        },
    )


def test_legacy_approved_preview_without_baseline_remains_resumable(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    context = _context(story, notes, "approval-legacy-memory")
    registry = build_story_tool_registry()
    # 2026-12-10：情节层要求可判引用；这条用例测的是审批基线，不是记忆语义，
    # 所以走项目层（写进 vault，不需要记录引用）。
    args = {"kind": "workflow", "content": "这本书每章三千字", "layer": "project"}
    approved = _approved(registry, context, "propose_agent_memory", args, "call-legacy-memory")
    binding = dict(approved.approved_interactions["call-legacy-memory"])
    legacy_preview = dict(binding["preview"])
    legacy_preview.pop("approval_baseline", None)
    binding["preview"] = legacy_preview
    approved = replace(approved, approved_interactions={"call-legacy-memory": binding})

    asyncio.run(registry.invoke_tool_neutral("propose_agent_memory", approved, "call-legacy-memory", args))

    operations = context.operation_journal.list_operations(context.turn_id)
    assert len(operations) == 1
    assert operations[0]["status"] == "applied"


def test_old_entity_approval_preserves_new_manual_edit(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="预览时的 A")
    context = _context(story, notes, "approval-entity")
    registry = build_story_tool_registry()
    # Revision is intentionally omitted: the server preview is the authority.
    args = {"action": "update", "entity_id": entity["id"], "summary": "已批准的 B"}
    approved = _approved(registry, context, "stage_entity_change", args, "call-entity")
    baseline = approved.approved_interactions["call-entity"]["preview"]["approval_baseline"]
    assert baseline["target_id"] == entity["id"]
    assert baseline["entity_revision"] == entity["revision_id"]
    assert baseline["args_hash"] == _tool_args_hash(args)
    assert baseline["preview_hash"]
    story.update_entity(
        entity["id"],
        summary="作者后来编辑的 C",
        expected_revision_id=entity["revision_id"],
    )

    try:
        asyncio.run(
            registry.invoke_tool_neutral("stage_entity_change", approved, "call-entity", args)
        )
    except ToolRejected:
        pass

    assert story.get_entity(entity["id"])["summary"] == "作者后来编辑的 C"
    operation = context.operation_journal.list_operations(context.turn_id)[0]
    assert operation["status"] == "applied"
    proposals = story.list_proposals(status="pending")
    assert len(proposals) == 1
    assert proposals[0]["kind"] == "entity_update"
    assert proposals[0]["payload"]["expected_revision_id"] == baseline["entity_revision"]


def test_old_chapter_approval_preserves_external_file_edit(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    note = notes / "chapter.md"
    original = "# 第一章\n\n预览时的 A。\n"
    note.write_text(original, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="第一章",
        content_hash=hashlib.sha256(original.encode("utf-8")).hexdigest(),
        content_length=len(original),
    )
    context = _context(story, notes, "approval-chapter")
    registry = build_story_tool_registry()
    args = {
        "chapter_id": chapter["id"],
        "content": "# 第一章\n\n已批准的 B。\n",
    }
    approved = _approved(registry, context, "write_chapter", args, "call-chapter")
    baseline = approved.approved_interactions["call-chapter"]["preview"]["approval_baseline"]
    assert baseline["chapter_revision_id"] == chapter["current_revision_id"]
    assert baseline["file_fingerprint"] == hashlib.sha256(original.encode("utf-8")).hexdigest()
    authored = "# 第一章\n\n外部编辑器后来写入的 C。\n"
    note.write_text(authored, encoding="utf-8")

    try:
        asyncio.run(registry.invoke_tool_neutral("write_chapter", approved, "call-chapter", args))
    except ToolRejected:
        pass

    assert note.read_text(encoding="utf-8") == authored
    operation = context.operation_journal.list_operations(context.turn_id)[0]
    assert operation["status"] == "stale"


def test_old_managed_entity_approval_preserves_external_source_edit(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="预览时的 A")
    sync_story_record(notes, story, "entity", story.get_entity(entity["id"]))
    rule_document = notes / "人物.md"
    context = _context(story, notes, "approval-source")
    registry = build_story_tool_registry()
    args = {"action": "update", "entity_id": entity["id"], "summary": "已批准的 B"}
    approved = _approved(registry, context, "stage_entity_change", args, "call-source")
    preview_baseline = approved.approved_interactions["call-source"]["preview"]["approval_baseline"]
    original = rule_document.read_text(encoding="utf-8")
    authored = original + "\n作者在预览后补充的文字。\n"
    rule_document.write_text(authored, encoding="utf-8")

    try:
        asyncio.run(registry.invoke_tool_neutral("stage_entity_change", approved, "call-source", args))
    except ToolRejected:
        pass

    assert preview_baseline["source_fingerprint"]
    assert rule_document.read_text(encoding="utf-8") == authored
    assert story.get_entity(entity["id"])["summary"] == "预览时的 A"
    assert context.operation_journal.list_operations(context.turn_id)[0]["status"] == "applied"
    proposals = story.list_proposals(status="pending")
    assert len(proposals) == 1
    assert proposals[0]["kind"] == "entity_update"
    assert proposals[0]["payload"]["expected_source_fingerprint"] == preview_baseline["source_fingerprint"]


def test_old_chapter_proposal_preserves_external_file_edit(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    note = notes / "chapter.md"
    original = "# 第一章\n\n预览时的 A。\n"
    note.write_text(original, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="第一章",
        content_hash=hashlib.sha256(original.encode("utf-8")).hexdigest(),
        content_length=len(original),
    )
    context = _context(story, notes, "approval-chapter-proposal")
    registry = build_story_tool_registry()
    args = {
        "action": "update",
        "chapter_id": chapter["id"],
        "content": "# 第一章\n\n已批准的 B。\n",
    }
    approved = _approved(registry, context, "manage_chapter", args, "call-chapter-proposal")
    authored = "# 第一章\n\n外部编辑器后来写入的 C。\n"
    note.write_text(authored, encoding="utf-8")

    try:
        asyncio.run(
            registry.invoke_tool_neutral(
                "manage_chapter", approved, "call-chapter-proposal", args
            )
        )
    except ToolRejected:
        pass

    assert note.read_text(encoding="utf-8") == authored
    assert context.operation_journal.list_operations(context.turn_id)[0]["status"] == "stale"
