"""Production-boundary diagnostics formalized from the agent workflow reviews."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.agent_service import AgentService
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import AgentToolContext, _tool_args_hash, build_story_tool_registry
from backend.agent_core.messages import content_text
from backend.context_prep import prepare_task_context
from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_state import StoryStateStore
from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall
from core_script import core_script
from stub_openai_server import StubProvider, requests_seen
from backend.ai import update_model_settings

sys.path.insert(0, str(Path(__file__).resolve().parent / "agent_core"))
from loop_helpers import stepping  # noqa: E402


def _tool_context(story: StoryStateStore, notes, request_id: str, *, authorization_mode="full") -> AgentToolContext:
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode=authorization_mode)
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
        authorization_mode=authorization_mode,
    )


def _approved_context(registry, context, name: str, args: dict, call_id: str):
    preview = registry.preview_call(name, context, args, operation_id=f"op-{call_id}")
    return replace(
        context,
        approved_interactions={
            call_id: {"status": "resolved", "args_hash": _tool_args_hash(args), "preview": preview}
        },
    )


def _prepare_context(service: AgentService, project_id: str, session_id: str, content: str, context=None):
    request_context = {**dict(context or {}), "query": content}
    preview = service.preview_context(project_id, session_id, context=request_context)
    return {
        **request_context,
        "context_preparation_id": preview["preparation_id"],
        "context_fingerprint": preview["fingerprint"],
    }


async def _settle(service: AgentService, session_id: str, turn_id: str, terminal: set[str]):
    for _ in range(500):
        turn = next(
            row for row in service.timeline("alpha", session_id)["turns"]
            if row["id"] == turn_id
        )
        if turn["status"] in terminal:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError(f"turn {turn_id} did not settle: {turn}")


def test_agent_entity_update_stays_staged_through_rule_resync(tmp_path):
    """Interaction approval authorizes staging; canon still waits for proposal commit."""
    vault = tmp_path / "vault"
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(vault, project_id="alpha")
    person = story.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, story, "entity", person)

    script = core_script(
        call_tools=["stage_entity_change"],
        args_for={
            "stage_entity_change": {
                "action": "update",
                "entity_id": person["id"],
                "summary": "作者批准的新简介",
                "commit_message": "更新人物简介",
            }
        },
        output_text="已更新人物简介。",
    )
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: script,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def submit_approve_and_wait():
        prepared_context = _prepare_context(
            service, "alpha", session["id"], "更新人物简介", {"scope": "author"}
        )
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="entity-rule-resync", content="更新人物简介",
            context=prepared_context,
        )
        waiting = await _settle(service, session["id"], submitted.turn["id"], {"waiting_user", "failed"})
        assert waiting["status"] == "waiting_user", waiting
        await service.resolve_interaction("alpha", session["id"], submitted.turn["id"], approved=True)
        return await _settle(service, session["id"], submitted.turn["id"], {"succeeded", "failed"})

    done = asyncio.run(submit_approve_and_wait())
    assert done["status"] == "succeeded", done
    assert story.get_entity(person["id"])["summary"] == "旧简介"
    pending = story.list_proposals(status="pending")
    assert len(pending) == 1
    assert pending[0]["kind"] == "entity_update"
    assert pending[0]["payload"]["changes"]["summary"] == "作者批准的新简介"

    sync_story_rule_documents(notes, story)

    assert story.get_entity(person["id"])["summary"] == "旧简介"
    assert "旧简介" in (notes / "人物.md").read_text(encoding="utf-8")
    assert story.list_proposals(status="pending") == pending


def test_rule_file_write_updates_entity_projection(tmp_path):
    """An authorized Agent save of 人物.md must synchronize the structured record."""
    vault = tmp_path / "vault"
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(vault, project_id="alpha")
    person = story.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, story, "entity", person)
    path = notes / "人物.md"
    current = path.read_text(encoding="utf-8")
    updated = current.replace("- 简介：旧简介", "- 简介：文件新简介")
    context = _tool_context(story, notes, "rule-file-write")

    result = asyncio.run(
        build_story_tool_registry().invoke_tool_neutral(
            "write_file",
            context,
            "call-rule-file-write",
            {
                "path": "人物.md",
                "content": updated,
                "mode": "replace",
                "expected_hash": hashlib.sha256(current.encode("utf-8")).hexdigest(),
            },
        )
    )

    assert result["path"] == "人物.md"
    assert path.read_text(encoding="utf-8") == updated
    assert story.get_entity(person["id"])["summary"] == "文件新简介"


def test_rule_patch_updates_entity_projection(tmp_path):
    """An authorized Agent patch to 人物.md must synchronize the structured record."""
    vault = tmp_path / "vault"
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(vault, project_id="alpha")
    person = story.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, story, "entity", person)
    path = notes / "人物.md"
    current = path.read_text(encoding="utf-8")
    old = "- 简介：旧简介"
    new = "- 简介：补丁新简介"
    context = _tool_context(story, notes, "rule-patch-write")

    result = asyncio.run(
        build_story_tool_registry().invoke_tool_neutral(
            "apply_patch",
            context,
            "call-rule-patch-write",
            {
                "path": "人物.md",
                "find": old,
                "replace": new,
                "expected_hash": hashlib.sha256(current.encode("utf-8")).hexdigest(),
            },
        )
    )

    assert result["path"] == "人物.md"
    assert path.read_text(encoding="utf-8") == current.replace(old, new)
    assert story.get_entity(person["id"])["summary"] == "补丁新简介"


def test_old_entity_approval_preserves_new_manual_edit(tmp_path):
    """The approval snapshot, not a fresh proposal-time read, bounds the write."""
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = story.create_entity(kind="character", name="林默", summary="预览时的 A")
    context = _tool_context(story, notes, "stale-entity", authorization_mode="ask")
    registry = build_story_tool_registry()
    args = {"action": "update", "entity_id": person["id"], "summary": "已批准的 B"}
    bound = _approved_context(registry, context, "stage_entity_change", args, "call-stale-entity")
    story.update_entity(person["id"], summary="作者后来编辑的 C", expected_revision_id=person["revision_id"])

    try:
        asyncio.run(registry.invoke_tool_neutral("stage_entity_change", bound, "call-stale-entity", args))
    except ToolRejected:
        pass

    assert story.get_entity(person["id"])["summary"] == "作者后来编辑的 C"


def test_old_chapter_approval_preserves_external_file_edit(tmp_path):
    """A file edit after preview is a conflict even before chapter metadata moves."""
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
    context = _tool_context(story, notes, "stale-chapter", authorization_mode="ask")
    registry = build_story_tool_registry()
    args = {
        "chapter_id": chapter["id"],
        "content": "# 第一章\n\n已批准的 B。\n",
        "expected_revision_id": chapter["current_revision_id"],
    }
    bound = _approved_context(registry, context, "write_chapter", args, "call-stale-chapter")
    authored = "# 第一章\n\n外部编辑器后来写入的 C。\n"
    note.write_text(authored, encoding="utf-8")

    try:
        asyncio.run(registry.invoke_tool_neutral("write_chapter", bound, "call-stale-chapter", args))
    except ToolRejected:
        pass

    assert note.read_text(encoding="utf-8") == authored


def test_retry_does_not_repeat_a_staged_entity_create(tmp_path, monkeypatch):
    """A provider error after staging resumes without duplicating the pending proposal."""
    vault = tmp_path / "vault"
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(vault, project_id="alpha")
    args = {
        "action": "create",
        "kind": "character",
        "name": "重试不能复制的人物",
        "summary": "一次创建",
        "commit_message": "创建人物",
    }
    first = stepping(
        AssistantMessage(
            content=[ToolCall(id="call-create-first", name="stage_entity_change", arguments=args)],
            stop_reason=StopReason.TOOL_USE,
        )
    )
    failed_after_write = stepping(
        AssistantMessage(
            content=[TextContent(text="暂存流文本")],
            stop_reason=StopReason.ERROR,
            error_message="provider_unavailable: injected outage",
        )
    )
    retry = core_script(
        call_tools=["stage_entity_change"],
        args_for={"stage_entity_change": args},
        output_text="恢复完成。",
    )
    resumed_turns: list[str] = []
    submitted_turn_ids: list[str] = []
    original_resume = CoreHarness.resume

    async def record_resume(self, **kwargs):
        resumed_turns.append(str(kwargs.get("turn_id") or ""))
        return await original_resume(self, **kwargs)

    monkeypatch.setattr(CoreHarness, "resume", record_resume)
    stream_calls = 0
    def stream_factory(**_kwargs):
        nonlocal stream_calls
        stream_calls += 1
        return first if stream_calls == 1 else failed_after_write if stream_calls == 2 else retry

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=stream_factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def run_and_retry():
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="retry-after-write", content="创建人物并完成任务"
        )
        submitted_turn_ids.append(submitted.turn["id"])
        waiting = await _settle(service, session["id"], submitted.turn["id"], {"waiting_user", "failed"})
        assert waiting["status"] == "waiting_user", waiting
        await service.resolve_interaction("alpha", session["id"], submitted.turn["id"], approved=True)
        failed = await _settle(service, session["id"], submitted.turn["id"], {"failed", "succeeded"})
        assert failed["status"] == "failed", failed
        assert story.list_entities(query="重试不能复制的人物", status=None) == []
        proposals = story.list_proposals(status="pending")
        assert len(proposals) == 1
        assert proposals[0]["kind"] == "entity_create"
        assert proposals[0]["payload"]["entity"]["name"] == "重试不能复制的人物"
        await service.retry("alpha", session["id"], submitted.turn["id"])
        return await _settle(service, session["id"], submitted.turn["id"], {"failed", "succeeded"})

    retried = asyncio.run(run_and_retry())

    assert retried["status"] == "succeeded", retried
    assert story.list_entities(query="重试不能复制的人物", status=None) == []
    proposals = story.list_proposals(status="pending")
    assert len(proposals) == 1
    assert proposals[0]["kind"] == "entity_create"
    assert proposals[0]["payload"]["entity"]["name"] == "重试不能复制的人物"
    assert len(retry.calls) == 1, "retry must continue from the durable write receipt without asking for it again"
    retry_results = [
        message for message in retry.calls[0].messages
        if getattr(message, "tool_call_id", None) == "call-create-first"
    ]
    assert len(retry_results) == 1, retry.calls[0].messages
    assert not retry.requested_names, "the retry model response must continue after the applied create result"
    assert resumed_turns == submitted_turn_ids * 2, (
        "the approval resume and explicit retry must both go through the AW05 batch assembler"
    )


def test_same_batch_read_result_survives_approval_once(tmp_path):
    """Resume the same assistant read+write batch with exactly one original read result."""
    notes = tmp_path / "notes"
    notes.mkdir()
    path = notes / "out.md"
    original = "旧的一版。"
    path.write_text(original, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    args = {
        "path": "out.md",
        "content": "新的正文。",
        "expected_hash": hashlib.sha256(original.encode("utf-8")).hexdigest(),
    }
    script = core_script(
        call_tools=["read_file", "write_file"],
        args_for={"read_file": {"path": "out.md"}, "write_file": args},
        output_text="已经写好了。",
    )
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: script,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def submit_and_approve():
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="same-batch-resume", content="改写 out.md",
            context={"scope": "author"},
        )
        waiting = await _settle(service, session["id"], submitted.turn["id"], {"waiting_user", "failed"})
        assert waiting["status"] == "waiting_user", waiting
        await service.resolve_interaction("alpha", session["id"], submitted.turn["id"], approved=True)
        return await _settle(service, session["id"], submitted.turn["id"], {"succeeded", "failed"})

    done = asyncio.run(submit_and_approve())
    assert done["status"] == "succeeded", done
    assert path.read_text(encoding="utf-8") == "新的正文。"
    resumed_messages = script.calls[-1].messages
    read_results = [
        message for message in resumed_messages
        if getattr(message, "tool_call_id", None) == "call-0"
    ]
    assert len(read_results) == 1, [
        (getattr(message, "tool_call_id", None), getattr(message, "is_error", None), str(getattr(message, "content", "")))
        for message in resumed_messages
        if getattr(message, "tool_call_id", None)
    ]
    assert not read_results[0].is_error
    assert original in str(read_results[0].content)


def test_restart_rechecks_a_lease_that_expires_after_startup(tmp_path):
    """A lease skipped during startup must still be recovered after it expires."""
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="late-expiry", prompt="正在运行的任务")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="crashed-worker", lease_seconds=3600)
    assert attempt is not None
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)

    first_read = service.timeline("alpha", session["id"])
    assert first_read["turns"][0]["status"] == "running"
    expired_at = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
    with AgentStore(story)._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND project_id = ?",
            (expired_at, attempt["id"], "alpha"),
        )

    after_expiry = service.timeline("alpha", session["id"])["turns"][0]

    assert after_expiry["status"] == "outcome_unknown"
    assert after_expiry["error_code"] == "service_restarted"


def test_manage_chapter_archive_matches_exposed_schema(tmp_path):
    """A schema-accepted archive action must survive preview and approved execution."""
    notes = tmp_path / "notes"
    notes.mkdir()
    note = notes / "chapter.md"
    content = "# 第一章\n\n归档前正文。\n"
    note.write_text(content, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="planned",
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        content_length=len(content),
    )
    context = _tool_context(story, notes, "archive-chapter", authorization_mode="ask")
    registry = build_story_tool_registry()
    args = {"action": "archive", "chapter_id": chapter["id"]}
    bound = _approved_context(registry, context, "manage_chapter", args, "call-archive-chapter")

    result = asyncio.run(
        registry.invoke_tool_neutral("manage_chapter", bound, "call-archive-chapter", args)
    )

    assert result["status"] == "committed"
    assert story.get_chapter(chapter["id"])["status"] == "archived"


def test_manage_chapter_create_accepts_omitted_optional_content(tmp_path):
    """Creating a deliberately empty chapter through the exposed contract creates an empty file."""
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    context = _tool_context(story, notes, "empty-chapter", authorization_mode="full")
    registry = build_story_tool_registry()
    args = {"action": "create", "note_path": "chapter-empty.md", "title": "空章节", "status": "planned"}

    result = asyncio.run(
        registry.invoke_tool_neutral("manage_chapter", context, "call-empty-chapter", args)
    )

    chapter_id = result["affected"]["chapter_id"]
    assert result["status"] == "committed"
    assert story.get_chapter(chapter_id)["title"] == "空章节"
    assert (notes / "chapter-empty.md").read_text(encoding="utf-8") == ""


def test_manage_chapter_create_without_content_preserves_an_existing_file(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    existing = notes / "chapter-existing.md"
    original = "# 已有正文\n\n登记时不应覆盖。\n"
    existing.write_text(original, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    context = _tool_context(story, notes, "register-existing-chapter", authorization_mode="full")
    registry = build_story_tool_registry()
    args = {
        "action": "create",
        "note_path": "chapter-existing.md",
        "title": "已有章节",
        "status": "planned",
    }

    result = asyncio.run(
        registry.invoke_tool_neutral("manage_chapter", context, "call-register-existing", args)
    )

    assert result["status"] == "committed"
    assert story.get_chapter(result["affected"]["chapter_id"])["title"] == "已有章节"
    assert existing.read_text(encoding="utf-8") == original


def test_provider_length_output_is_not_a_complete_success(tmp_path):
    """A provider LENGTH stop cannot stage an applicable complete continuation."""
    notes = tmp_path / "notes"
    notes.mkdir()
    body = "# 第一章\n\n现有正文。\n"
    (notes / "chapter.md").write_text(body, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="第一章",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    length_stream = stepping(
        AssistantMessage(content=[TextContent(text="未完成的半篇续写")], stop_reason=StopReason.LENGTH)
    )
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: length_stream,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", chapter_id=chapter["id"])

    async def submit_and_wait():
        context = {"workflow": "continue_chapter", "chapter_id": chapter["id"]}
        prepared_context = _prepare_context(service, "alpha", session["id"], "接着往下写", context)
        submitted = await service.submit_message(
            "alpha",
            session["id"],
            request_id="length-is-incomplete",
            content="接着往下写",
            context=prepared_context,
        )
        return await _settle(
            service, session["id"], submitted.turn["id"], {"succeeded", "failed", "canceled", "outcome_unknown"}
        )

    turn = asyncio.run(submit_and_wait())
    artifacts = service.list_artifacts("alpha", session["id"])["artifacts"]

    assert length_stream.calls, "the injected provider LENGTH response must reach the production stream path"
    assert turn["status"] != "succeeded", turn
    assert turn["error_code"] == "output_incomplete", turn
    incomplete = next(
        artifact
        for artifact in artifacts
        if artifact["kind"] == "chapter_continuation"
    )
    assert incomplete["status"] == "staged", incomplete
    assert incomplete["incomplete"] is True, incomplete
    assert incomplete["applicable"] is False, incomplete
    refusal = service.apply_artifact(
        "alpha",
        session["id"],
        incomplete["artifact_id"],
        artifact_version=incomplete["artifact_version"],
        request_id="apply-length-partial",
    )
    assert refusal["status"] == "incomplete", refusal
    still_staged = next(
        artifact
        for artifact in service.list_artifacts("alpha", session["id"])["artifacts"]
        if artifact["artifact_id"] == incomplete["artifact_id"]
    )
    assert still_staged["status"] == "staged", still_staged


def test_private_relationship_cannot_reach_model_through_prepared_author_context(tmp_path):
    """Global private visibility applies before author-view context reaches a model request."""
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    shen = story.create_entity(kind="character", name="示例人物")["id"]
    deng = story.create_entity(kind="character", name="示例人物丙")["id"]
    secret = "只有作者知道示例人物与示例人物丙其实是同父异母的兄弟"
    relationship = story.create_relationship(
        source_entity_id=shen,
        target_entity_id=deng,
        relation_type="siblings",
        visibility="private",
        notes=secret,
    )
    source_id = f"relationship:{relationship['id']}"
    script = core_script(call_tools=["get_current_context"], output_text="上下文已检查。")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: script,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def submit_and_wait():
        context = {"scope": "author", "source_ids": [source_id], "query": "作者知道"}
        prepared_context = _prepare_context(service, "alpha", session["id"], "检查私密资料", context)
        submitted = await service.submit_message(
            "alpha",
            session["id"],
            request_id="private-author-context",
            content="检查私密资料",
            context=prepared_context,
        )
        return await _settle(service, session["id"], submitted.turn["id"], {"succeeded", "failed"})

    turn = asyncio.run(submit_and_wait())
    assert turn["status"] == "succeeded", turn
    assert len(script.calls) >= 2, "the second model request must receive the tool result"
    actual_request = "\n".join(content_text(message.content) for message in script.calls[-1].messages)

    assert secret not in actual_request
    assert "示例人物 siblings 示例人物丙" not in actual_request


def test_author_context_preserves_note_unique_embedded_canon_and_manifest(tmp_path):
    """Author view keeps the note-only body of an allowed canon marker and reports it as included."""
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = story.create_entity(kind="character", name="顾宁")
    fact = story.create_fact(
        subject_entity_id=person["id"],
        predicate="keeps",
        object_value="她把旧钥匙留在桌上",
        status="active",
    )
    note_only = "这本笔记独有的细节：钥匙上刻着三道潮汐纹。"
    (notes / "author-note.md").write_text(
        f"<!-- storyide:fact:{fact['id']} -->\n{note_only}\n", encoding="utf-8"
    )

    prepared = prepare_task_context(
        story,
        task_type="check",
        notes_root=str(notes),
        purpose="author_view",
        fixed_source_ids=["note:author-note.md"],
        budget={"max_chars": 6000, "max_tokens": 2400},
    )

    source_id = "note:author-note.md"
    note_rows = [row for row in prepared["included"] if row.get("source_id") == source_id]
    omitted_rows = [row for row in prepared["omitted"] if row.get("source_id") == source_id]
    assert note_rows, f"fixed note was withheld instead of preserving its author-only body: {omitted_rows}"
    assert note_only in prepared["model_input"]
    assert int(note_rows[0].get("embedded_withheld") or 0) == 0
    assert not omitted_rows


def test_author_file_read_is_rechecked_before_the_next_pov_request(tmp_path):
    """A file-only author read must not ride into a later character-POV request."""
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    shen = story.create_entity(kind="character", name="示例人物")["id"]
    chapter_body = "# 第一章\n\n灯塔在雨里转动。\n"
    (notes / "chapter.md").write_text(chapter_body, encoding="utf-8")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        pov_entity_id=shen,
        content_hash=hashlib.sha256(chapter_body.encode("utf-8")).hexdigest(),
        content_length=len(chapter_body),
    )
    private_text = "AUTHOR_FILE_ONLY_SENTINEL_4d82c1"
    (notes / "人物.md").write_text(f"# 示例人物\n\n{private_text}\n", encoding="utf-8")
    first = core_script(
        call_tools=["read_file"], args_for={"read_file": {"path": "人物.md"}}, output_text="读完了。"
    )
    second = core_script(output_text="继续。")
    scripts = [first, second]
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: scripts.pop(0),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="full")

    async def submit_both_turns():
        author = await service.submit_message(
            "alpha", session["id"], request_id="author-file-read", content="读取人物资料",
            context={"scope": "author"},
        )
        first_done = await _settle(service, session["id"], author.turn["id"], {"succeeded", "failed"})
        assert first_done["status"] == "succeeded", first_done
        pov = await service.submit_message(
            "alpha", session["id"], request_id="pov-after-file-read", content="继续这一章",
            context={"scope": "pov", "chapter_id": chapter["id"]},
        )
        return await _settle(service, session["id"], pov.turn["id"], {"succeeded", "failed"})

    second_turn = asyncio.run(submit_both_turns())
    assert second_turn["status"] == "succeeded", second_turn
    actual_request = "\n".join(content_text(message.content) for message in second.calls[0].messages)

    assert private_text not in actual_request


@pytest.mark.parametrize(
    "tool_order, decision_order",
    [
        (("write_file", "ask_user_question"), ["question", "approval"]),
        (("ask_user_question", "write_file"), ["approval", "question"]),
    ],
)
def test_same_batch_question_and_approval_resume_with_one_terminal_result(
    tmp_path, tool_order, decision_order
):
    """Both decision orders preserve the author answer and one result per call in the next request."""
    notes = tmp_path / "notes"
    notes.mkdir()
    target = notes / "out.md"
    original = "旧的一版。"
    target.write_text(original, encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    write_args = {
        "path": "out.md",
        "content": "按作者的选择改写。",
        "mode": "replace",
        "expected_hash": hashlib.sha256(original.encode("utf-8")).hexdigest(),
    }
    question_args = {"question": "接下来让人物追查哪条线？", "options": ["灯塔", "码头"]}
    script = core_script(
        call_tools=tool_order,
        args_for={"write_file": write_args, "ask_user_question": question_args},
        output_text="已经按作者的决定继续。",
    )
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: script,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    journal = AgentStore(story)
    session = service.create_session("alpha", authorization_mode="ask")
    answer = "由作者决定：让她追查灯塔"

    async def resolve_all():
        submitted = await service.submit_message(
            "alpha", session["id"], request_id=f"mixed-{tool_order[0]}", content="继续这段故事",
            context={"scope": "author"},
        )
        waiting = await _settle(service, session["id"], submitted.turn["id"], {"waiting_user", "failed"})
        pending_items = list((waiting.get("pending_interaction") or {}).get("items") or [])
        assert {item["kind"] for item in pending_items} == {"approval", "question"}, pending_items
        for kind in decision_order:
            item = next(row for row in pending_items if row["kind"] == kind)
            if kind == "approval":
                await service.resolve_interaction(
                    "alpha", session["id"], submitted.turn["id"],
                    interaction_id=item["interaction_id"], approved=True,
                )
            else:
                await service.resolve_interaction(
                    "alpha", session["id"], submitted.turn["id"],
                    interaction_id=item["interaction_id"], answer=answer,
                )
        done = await _settle(service, session["id"], submitted.turn["id"], {"succeeded", "failed"})
        return submitted.turn["id"], done, pending_items

    turn_id, done, pending_items = asyncio.run(resolve_all())
    assert done["status"] == "succeeded", done
    assert target.read_text(encoding="utf-8") == "按作者的选择改写。"
    interactions = journal.list_interactions(turn_id)
    assert {item["kind"] for item in interactions} == {"approval", "question"}, interactions
    question_row = next(item for item in interactions if item["kind"] == "question")
    assert (question_row.get("decision") or {}).get("answer") == answer, question_row
    assert len(pending_items) == 2

    actual_request = "\n".join(content_text(message.content) for message in script.calls[-1].messages)
    assert actual_request.count(answer) == 1, actual_request
    tool_results = [message for message in script.calls[-1].messages if getattr(message, "tool_call_id", None)]
    assert {message.tool_call_id for message in tool_results} == {"call-0", "call-1"}, tool_results
    assert all(sum(item.tool_call_id == message.tool_call_id for item in tool_results) == 1 for message in tool_results)


def test_small_window_large_chinese_request_is_rejected_before_provider_dispatch(tmp_path):
    """A 4k model window must reject the complete Chinese prompt and tool schema before HTTP dispatch."""
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()

    with StubProvider(text="已收到。", model_id="small-window-writer") as provider:
        update_model_settings(
            story,
            provider="openai",
            base_url=provider.base_url,
            model="small-window-writer",
            api_key="sk-local-stub-only",
            context_window_override=4096,
        )
        service = AgentService(lambda _project_id: story, lambda _project_id: notes)
        session = service.create_session("alpha", authorization_mode="full")

        async def submit_and_wait():
            submitted = await service.submit_message(
                "alpha",
                session["id"],
                request_id="oversized-final-wire-request",
                content="请结合已有工具与全部上下文分析：" + "海" * 6_000,
                context={"scope": "author"},
            )
            return await _settle(service, session["id"], submitted.turn["id"], {"succeeded", "failed"})

        turn = asyncio.run(submit_and_wait())
        sent = requests_seen()

    first_payload = (sent[0].get("body") or {}) if sent else {}
    summary = {
        "turn_status": turn["status"],
        "error_code": turn.get("error_code"),
        "provider_request_count": len(sent),
        "provider_tool_count": len(first_payload.get("tools") or []),
        "full_chinese_prompt_present": "海" * 6_000 in json.dumps(first_payload, ensure_ascii=False),
    }
    assert turn["status"] == "failed", summary
    assert turn["error_code"] == "request_budget_exceeded", turn
    assert sent == [], f"oversized final request escaped the local budget gate: {sent}"


def test_freshly_approved_chapter_write_control_remains_usable(tmp_path):
    """A fresh approved chapter write remains usable while stale approvals are hardened."""
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = story.create_entity(kind="character", name="章内人物", summary="原简介")
    chapter_body = "# 第二章\n\n旧章节正文。\n"
    chapter_file = notes / "chapter.md"
    chapter_file.write_text(chapter_body, encoding="utf-8")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="第二章",
        status="drafting",
        content_hash=hashlib.sha256(chapter_body.encode("utf-8")).hexdigest(),
        content_length=len(chapter_body),
    )
    new_body = "# 第二章\n\n作者批准的新章节正文。\n"
    context = _tool_context(story, notes, "control-chapter", authorization_mode="ask")
    registry = build_story_tool_registry()
    args = {
        "chapter_id": chapter["id"],
        "content": new_body,
        "expected_revision_id": chapter["current_revision_id"],
    }
    bound = _approved_context(registry, context, "write_chapter", args, "call-control-chapter")
    result = asyncio.run(
        registry.invoke_tool_neutral("write_chapter", bound, "call-control-chapter", args)
    )

    assert result["status"] == "committed"
    assert chapter_file.read_text(encoding="utf-8") == new_body
    assert story.get_chapter(chapter["id"])["current_revision_id"] != chapter["current_revision_id"]
    assert story.get_entity(person["id"])["summary"] == "原简介"


def test_normal_agent_character_create_and_draft_save_control_remain_usable(tmp_path):
    """The ordinary Agent create and draft-save paths remain available as the positive control."""
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    create = core_script(
        call_tools=["stage_entity_change"],
        args_for={
            "stage_entity_change": {
                "action": "create",
                "kind": "character",
                "name": "仍可创建的人物",
                "summary": "正常路径简介",
                "commit_message": "创建人物",
            }
        },
        output_text="人物已创建。",
    )
    save = core_script(
        call_tools=["write_file"],
        args_for={"write_file": {"path": "draft.md", "content": "作者的普通草稿。", "mode": "replace"}},
        output_text="草稿已保存。",
    )
    scripts = [create, save]
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: scripts.pop(0),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="full")
    draft_session = service.create_session("alpha", authorization_mode="full")

    async def run_controls():
        create_context = _prepare_context(
            service, "alpha", session["id"], "创建人物", {"scope": "author"}
        )
        created = await service.submit_message(
            "alpha", session["id"], request_id="control-character-create", content="创建人物",
            context=create_context,
        )
        create_done = await _settle(service, session["id"], created.turn["id"], {"succeeded", "failed"})
        assert create_done["status"] == "succeeded", create_done
        draft_context = _prepare_context(
            service, "alpha", draft_session["id"], "保存一份草稿", {"scope": "author"}
        )
        saved = await service.submit_message(
            "alpha", draft_session["id"], request_id="control-draft-save", content="保存一份草稿",
            context=draft_context,
        )
        return await _settle(service, draft_session["id"], saved.turn["id"], {"succeeded", "failed"})

    saved = asyncio.run(run_controls())

    assert saved["status"] == "succeeded", saved
    assert story.list_entities(query="仍可创建的人物", status=None) == []
    proposals = story.list_proposals(status="pending")
    assert len(proposals) == 1
    assert proposals[0]["kind"] == "entity_create"
    assert proposals[0]["payload"]["entity"]["name"] == "仍可创建的人物"
    assert (notes / "draft.md").read_text(encoding="utf-8") == "作者的普通草稿。"


def test_project_scoped_tool_cannot_update_an_entity_from_another_project(tmp_path):
    """The actual tool gateway resolves the record through the supplied project's store."""
    alpha_notes = tmp_path / "alpha-notes"
    beta_notes = tmp_path / "beta-notes"
    alpha_notes.mkdir()
    beta_notes.mkdir()
    alpha = StoryStateStore(tmp_path / "alpha-vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "beta-vault", project_id="beta")
    person = alpha.create_entity(kind="character", name="只属于 Alpha", summary="Alpha 原值")
    context = _tool_context(beta, beta_notes, "cross-project-update")
    registry = build_story_tool_registry()
    args = {"action": "update", "entity_id": person["id"], "summary": "Beta 不得写入"}

    with pytest.raises(ToolRejected):
        asyncio.run(
            registry.invoke_tool_neutral("stage_entity_change", context, "call-cross-project", args)
        )

    assert alpha.get_entity(person["id"])["summary"] == "Alpha 原值"
    assert beta.get_entity(person["id"]) is None
