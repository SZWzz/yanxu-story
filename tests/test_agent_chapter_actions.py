"""The exposed chapter action contract must match preview and commit behavior."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace

import pytest

from backend.agent_store import AgentStore
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import AgentToolContext, _tool_args_hash, build_story_tool_registry
from backend.story_state import StoryStateStore


def _context(story, notes, request_id, *, authorization_mode="full"):
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode=authorization_mode)
    turn = journal.create_turn(session["id"], request_id=request_id, prompt="整理章节")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="chapter-actions")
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
        authorization_mode=authorization_mode,
    )


def test_create_omitted_content_registers_without_overwriting_and_explicit_content_is_written(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    existing = notes / "existing.md"
    original = "# 作者原文\n\n必须保留。\n"
    existing.write_text(original, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    context = _context(story, notes, "chapter-content")
    registry = build_story_tool_registry()

    async def invoke(call_id, args):
        return await registry.invoke_tool_neutral("manage_chapter", context, call_id, args)

    empty = asyncio.run(
        invoke("create-empty", {"action": "create", "note_path": "empty.md", "title": "空章"})
    )
    registered = asyncio.run(
        invoke("register-existing", {"action": "create", "note_path": "existing.md", "title": "登记"})
    )
    written = asyncio.run(
        invoke(
            "create-with-body",
            {"action": "create", "note_path": "new.md", "title": "新章", "content": "明确正文。"},
        )
    )

    assert empty["status"] == registered["status"] == written["status"] == "committed"
    assert (notes / "empty.md").read_text(encoding="utf-8") == ""
    assert existing.read_text(encoding="utf-8") == original
    assert (notes / "new.md").read_text(encoding="utf-8") == "明确正文。"
    assert story.get_chapter(empty["affected"]["chapter_id"]) is not None
    assert story.get_chapter(registered["affected"]["chapter_id"]) is not None
    assert story.get_chapter(written["affected"]["chapter_id"]) is not None


def test_archive_action_completes_after_the_same_approval_preview(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    body = "# 待归档章节\n\n正文。\n"
    path = notes / "chapter.md"
    path.write_text(body, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="待归档章节",
        status="planned",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    context = _context(story, notes, "chapter-archive", authorization_mode="ask")
    registry = build_story_tool_registry()
    args = {"action": "archive", "chapter_id": chapter["id"]}
    preview = registry.preview_call("manage_chapter", context, args, operation_id="op-archive")
    approved = replace(
        context,
        approved_interactions={
            "archive-call": {
                "status": "resolved",
                "args_hash": _tool_args_hash(args),
                "preview": preview,
            }
        },
    )

    result = asyncio.run(
        registry.invoke_tool_neutral("manage_chapter", approved, "archive-call", args)
    )
    replay = asyncio.run(
        registry.invoke_tool_neutral("manage_chapter", approved, "archive-call", args)
    )

    assert result["status"] == "committed", result
    assert replay["status"] == "committed", replay
    assert story.get_chapter(chapter["id"])["status"] == "archived"
    assert path.read_text(encoding="utf-8") == body


def test_existing_chapter_path_and_cross_project_archive_are_rejected(tmp_path):
    notes = tmp_path / "alpha-notes"
    notes.mkdir()
    body = "# Alpha\n\n保留原文。\n"
    path = notes / "chapter.md"
    path.write_text(body, encoding="utf-8")
    alpha = StoryStateStore(tmp_path / "alpha-vault", project_id="alpha")
    chapter = alpha.create_chapter(
        note_path="chapter.md",
        title="Alpha",
        status="planned",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    alpha_context = _context(alpha, notes, "chapter-path-conflict")
    registry = build_story_tool_registry()

    with pytest.raises(ToolRejected):
        asyncio.run(
            registry.invoke_tool_neutral(
                "manage_chapter",
                alpha_context,
                "duplicate-chapter-path",
                {
                    "action": "create",
                    "note_path": "chapter.md",
                    "title": "不得覆盖",
                    "content": "恶意覆盖。",
                },
            )
        )

    beta_notes = tmp_path / "beta-notes"
    beta_notes.mkdir()
    beta = StoryStateStore(tmp_path / "beta-vault", project_id="beta")
    beta_context = _context(beta, beta_notes, "cross-project-chapter")
    with pytest.raises(ToolRejected):
        asyncio.run(
            registry.invoke_tool_neutral(
                "manage_chapter",
                beta_context,
                "cross-project-archive",
                {"action": "archive", "chapter_id": chapter["id"]},
            )
        )

    assert path.read_text(encoding="utf-8") == body
    assert alpha.get_chapter(chapter["id"])["status"] == "planned"
    assert beta.list_chapters() == []
