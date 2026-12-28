"""Regression tests for the Agent capability audit remediation.

These tests intentionally exercise the server-owned tool boundary rather than
the browser.  They model the author approval that normally happens between a
tool preview and its approved execution.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
import json

import pytest

import backend.agent_tools as agent_tools
import backend.story_review as story_review
from backend.agent_tools import AgentToolContext, _commit_approved_story_proposal, build_story_tool_registry
from backend.agent_runtime.tools import run_gateway_tool
from backend.story_narrative import NarrativeStore
from backend.story_jobs import DurableJobService
from backend.story_job_worker import StoryJobWorker
from backend.story_review import ReviewError
from backend.story_state import StoryStateStore


def _run(coro):
    return asyncio.run(coro)


def _context(tmp_path):
    note = tmp_path / "chapter.md"
    content = "# 第一章\n\n[[林默]]看见了[[顾遥]]。\n"
    note.write_text(content, encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    pov = store.create_entity(kind="character", name="林默")
    participant = store.create_entity(kind="character", name="顾遥")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="completed",
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        content_length=len(content),
        pov_entity_id=pov["id"],
        participant_entity_ids=[participant["id"]],
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"]},
    )
    return store, context, pov, participant, chapter


def test_agent_has_approved_chapter_lifecycle_and_can_create_a_chapter(tmp_path):
    store, context, _pov, _participant, chapter = _context(tmp_path)
    registry = build_story_tool_registry()

    definition = registry.get("manage_chapter")
    assert definition.model_visible is True
    assert definition.requires_approval is True
    assert definition.auto_commit_on_approval is True

    staged = _run(
        definition.handler(
            context,
            definition.args_model(
                action="create",
                note_path="chapter-2.md",
                title="第二章：夜听",
                status="planned",
                content="# 第二章：夜听\n\n夜里有人敲门。\n",
            ),
        )
    )
    assert staged["status"] == "pending"
    committed = _commit_approved_story_proposal(context, staged)
    created = store.get_chapter(committed["affected"]["chapter_id"])

    assert committed["status"] == "committed"
    assert committed["commit_id"]
    assert committed["blueprint_link"] == (
        f"yanxu://blueprint/chapter/{committed['affected']['chapter_id']}"
    )
    assert created is not None
    assert created["title"] == "第二章：夜听"
    assert (tmp_path / "chapter-2.md").read_text(encoding="utf-8").startswith("# 第二章")

    updated = _run(
        definition.handler(
            context,
            definition.args_model(
                action="update",
                chapter_id=created["id"],
                title="第二章：夜听（修订）",
                pov_entity_id=chapter["pov_entity_id"],
                expected_revision_id=created["current_revision_id"],
            ),
        )
    )
    _commit_approved_story_proposal(context, updated)
    assert store.get_chapter(created["id"])["title"] == "第二章：夜听（修订）"


def test_legacy_chapter_proposal_commit_applies_the_metadata_change(tmp_path):
    store, context, _pov, _participant, chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("stage_chapter_change")

    staged = _run(
        definition.handler(
            context,
            definition.args_model(
                action="update",
                chapter_id=chapter["id"],
                title="第一章（修订）",
                content="# 第一章\n\n正文已经被修改。\n",
                expected_revision_id=chapter["current_revision_id"],
            ),
        )
    )
    committed = _commit_approved_story_proposal(context, staged)

    assert committed["commit_id"]
    assert store.get_chapter(chapter["id"])["title"] == "第一章（修订）"
    assert committed["applied"]["chapter"]["title"] == "第一章（修订）"


def test_typed_approval_preview_keeps_after_state_as_a_staged_proposal(tmp_path):
    store, context, pov, _participant, _chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("stage_entity_change")
    args = definition.args_model(
        action="update",
        entity_id=pov["id"],
        name="林默（新版）",
        summary="在旧车站寻找答案",
        expected_updated_at=pov["updated_at"],
    )

    preview = registry.preview_call(
        "stage_entity_change",
        context,
        args.model_dump(exclude_none=True),
        operation_id="session-1:turn-1:entity-preview",
    )

    assert preview["before"]["name"] == "林默"
    assert preview["after"]["name"] == "林默（新版）"
    assert set(preview["changed_fields"]) >= {"name", "summary"}
    assert preview["target"] == pov["id"]
    assert preview["before_hash"]
    assert "after_hash" not in preview


def test_approved_proposal_rolls_back_when_story_commit_creation_fails(tmp_path, monkeypatch):
    store, context, _pov, _participant, _chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("stage_entity_change")
    staged = _run(
        definition.handler(
            context,
            definition.args_model(action="create", kind="character", name="新角色"),
        )
    )

    def fail_commit(**_kwargs):
        raise RuntimeError("commit storage unavailable")

    monkeypatch.setattr(store, "create_commit", fail_commit)
    with pytest.raises(RuntimeError, match="commit storage unavailable"):
        _commit_approved_story_proposal(context, staged)

    assert store.list_entities(query="新角色") == []
    assert store.get_proposal(staged["proposal_id"])["status"] == "pending"


def test_write_chapter_rolls_back_file_and_revision_when_story_commit_fails(tmp_path, monkeypatch):
    store, context, _pov, _participant, chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("write_chapter")
    original = (tmp_path / "chapter.md").read_text(encoding="utf-8")
    original_revisions = store.list_chapter_revisions(chapter["id"])
    args = definition.args_model(
        chapter_id=chapter["id"],
        content="# 第一章\n\n新的正文。\n",
        expected_revision_id=chapter["current_revision_id"],
    )
    preview = registry.preview_call(
        "write_chapter",
        context,
        args.model_dump(),
        operation_id="session-1:turn-1:rollback-write",
    )
    context = replace(
        context,
        approval_baseline=preview["approval_baseline"],
        operation_id="session-1:turn-1:rollback-write",
    )

    def fail_commit(**_kwargs):
        raise RuntimeError("commit storage unavailable")

    monkeypatch.setattr(store, "create_commit", fail_commit)
    with pytest.raises(RuntimeError, match="commit storage unavailable"):
        _run(
            definition.handler(
                context,
                args,
            )
        )

    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == original
    restored = store.get_chapter(chapter["id"])
    assert restored["current_revision_id"] == chapter["current_revision_id"]
    assert store.list_chapter_revisions(chapter["id"]) == original_revisions


def test_chapter_commit_reports_unknown_when_document_rollback_cannot_be_verified(tmp_path, monkeypatch):
    store, context, _pov, _participant, chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    staged = _run(
        registry.get("manage_chapter").handler(
            context,
            registry.get("manage_chapter").args_model(
                action="update",
                chapter_id=chapter["id"],
                title="第一章（修订）",
                content="# 第一章\n\n正文已经被修改。\n",
                expected_revision_id=chapter["current_revision_id"],
            ),
        )
    )

    monkeypatch.setattr(store, "create_commit", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("commit unavailable")))
    monkeypatch.setattr(story_review.ChapterDocumentAdapter, "_restore_content", lambda *_args: None)

    with pytest.raises(ReviewError, match="outcome_unknown"):
        _commit_approved_story_proposal(context, staged)


def test_semantic_refactor_is_visible_and_commits_the_revision(tmp_path):
    store, context, pov, _participant, chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("refactor_story_semantics")
    assert definition.model_visible is True

    staged = _run(
        definition.handler(
            context,
            definition.args_model(
                chapter_id=chapter["id"],
                entity_id=pov["id"],
                replacement="林默本人",
                expected_revision_id=chapter["current_revision_id"],
            ),
        )
    )
    committed = _commit_approved_story_proposal(context, staged)

    assert committed["status"] == "committed"
    assert "林默本人" in (tmp_path / "chapter.md").read_text(encoding="utf-8")
    assert store.get_chapter(chapter["id"])["current_revision_id"] != chapter["current_revision_id"]


def test_agent_can_execute_a_queued_narrative_run_through_worker_boundary(tmp_path, monkeypatch):
    _store, context, _pov, _participant, chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    create = registry.get("create_story_narrative_run")
    created = _run(
        create.handler(
            context,
            create.args_model(chapter_id=chapter["id"], kind="direction"),
        )
    )
    run_id = created["run"]["id"]
    definition = registry.get("run_story_narrative")
    calls = []

    class FakeWorker:
        def __init__(self, _store, **kwargs):
            self.kwargs = kwargs

        def run_once(self, job_id, *, parent_attempt_id=None, parent_lease_token=None):
            calls.append((job_id, parent_attempt_id, parent_lease_token))
            return {"id": job_id, "status": "succeeded"}

    monkeypatch.setattr(agent_tools, "StoryJobWorker", FakeWorker)
    monkeypatch.setattr(
        NarrativeStore,
        "sync_run",
        lambda self, run_id, **_kwargs: {"id": run_id, "status": "succeeded"},
    )

    result = _run(definition.handler(context, definition.args_model(run_id=run_id)))

    assert calls == [(
        created["run"]["job"]["id"], context.attempt_id, context.lease_token
    )]
    assert result["provider_execution"] == "executed"
    assert result["run"]["status"] == "succeeded"


def test_agent_narrative_context_is_scope_safe_and_worker_revalidates_its_private_options(tmp_path, monkeypatch):
    from backend import story_job_worker

    store, context, pov, participant, chapter = _context(tmp_path)
    secret = store.create_fact(
        subject_entity_id=participant["id"],
        predicate="hid",
        object_value="作者未向林默披露的暗号",
        status="active",
    )
    context.context_snapshot.update(
        {
            "scope": "pov",
            "viewer_entity_id": pov["id"],
            "source_ids": [f"fact:{secret['id']}"],
        }
    )
    registry = build_story_tool_registry()
    response = _run(
        run_gateway_tool(
            registry,
            context,
            name="create_story_narrative_run",
            tool_call_id="call-narrative-create",
            args={"chapter_id": chapter["id"], "kind": "direction"},
        )
    )
    created = json.loads("".join(str(getattr(block, "text", "") or "") for block in response["content"]))
    assert "run" in created, created

    run_id = created["run"]["id"]
    assert secret["id"] not in json.dumps(created, ensure_ascii=False)
    stored = NarrativeStore(store, notes_root=tmp_path).get_run(run_id, sync_job=False)
    options = stored["context_manifest"].get("context_options")
    assert isinstance(options, dict), "queued agent runs must keep replayable options on the server"
    assert f"fact:{secret['id']}" in options["source_ids"]
    prompt = json.loads(stored["job"]["input"]["prompt"])
    assert "context_options" not in prompt["context_manifest"]
    leaking_prompt_fields = [
        ("prompt", key) for key, value in prompt.items()
        if secret["id"] in json.dumps(value, ensure_ascii=False)
    ]
    leaking_prompt_fields.extend(
        ("context_manifest", key)
        for key, value in prompt["context_manifest"].items()
        if secret["id"] in json.dumps(value, ensure_ascii=False)
    )
    assert not leaking_prompt_fields, leaking_prompt_fields

    (tmp_path / "chapter.md").write_text("排队后修改的正文，必须在 provider 前拦截。\n", encoding="utf-8")
    provider_calls = []

    class ProviderMustNotRun:
        def generate(self, request):
            provider_calls.append(request)
            raise AssertionError("stale agent context must be rejected before provider send")

    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store: ProviderMustNotRun())
    result = StoryJobWorker(store, worker_id="audit-worker", notes_root=tmp_path).run_once(
        stored["job"]["id"]
    )

    assert result["status"] == "failed"
    assert result["error"]["code"] == "context_preview_stale"
    assert provider_calls == []


def test_agent_reports_when_a_queued_narrative_run_cannot_be_claimed(tmp_path, monkeypatch):
    _store, context, _pov, _participant, chapter = _context(tmp_path)
    registry = build_story_tool_registry()
    create = registry.get("create_story_narrative_run")
    created = _run(
        create.handler(
            context,
            create.args_model(chapter_id=chapter["id"], kind="direction"),
        )
    )
    run_id = created["run"]["id"]
    definition = registry.get("run_story_narrative")

    class BusyWorker:
        def __init__(self, _store, **_kwargs):
            pass

        def run_once(self, _job_id, *, parent_attempt_id=None, parent_lease_token=None):
            return None

    monkeypatch.setattr(agent_tools, "StoryJobWorker", BusyWorker)
    monkeypatch.setattr(
        NarrativeStore,
        "sync_run",
        lambda self, run_id, **_kwargs: {"id": run_id, "status": "queued", "job": {"status": "queued"}},
    )

    result = _run(definition.handler(context, definition.args_model(run_id=run_id)))

    assert result["provider_execution"] == "not_started"
    assert "claim" in result["reason"]


def test_legacy_compatibility_tools_are_explicitly_quarantined():
    registry = build_story_tool_registry()
    legacy = {definition.name for definition in registry.legacy_definitions()}

    assert {
        "stage_chapter_change",
        "stage_semantic_refactor",
        "stage_story_change",
        "create_story_card_set",
        "stage_story_draft_candidate",
        "stage_story_setting_candidates",
        "draw_cards",
    } <= legacy
    assert "run_bash" not in legacy
    assert all(not definition.model_visible for definition in registry.legacy_definitions())


def test_narrative_worker_persists_unexpected_provider_failures_as_unknown(tmp_path, monkeypatch):
    store, context, _pov, _participant, chapter = _context(tmp_path)
    job = DurableJobService(store).enqueue(
        task="story.direction",
        input={"prompt": "给出方向", "output_mode": "json"},
        idempotency_key="unexpected-provider-1",
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
    )

    class UnexpectedProvider:
        def generate(self, _request):
            raise RuntimeError("provider adapter crashed")

    monkeypatch.setattr("backend.story_job_worker.provider_for", lambda _store: UnexpectedProvider())

    result = StoryJobWorker(store, worker_id="audit-worker").run_once(job["id"])

    assert result["status"] == "outcome_unknown"
    assert result["error"]["code"] == "outcome_unknown"
