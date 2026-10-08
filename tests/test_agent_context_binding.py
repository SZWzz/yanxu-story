"""Agent sends and runtime use one author-reviewed, dependency-bound context bundle."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from backend.agent_service import AgentService
from backend.agent_store import AgentConflict
from backend.ai import update_model_settings
from backend.http.routers import agent as agent_router
from backend.story_state import StoryStateStore


def _context(store: StoryStateStore, chapter: dict, fact: dict) -> dict:
    return {
        "scene": "chapter_generation",
        "query": "续写灯塔场景",
        "source_ids": [f"fact:{fact['id']}"],
        "excluded_source_ids": [],
        "scope": "pov",
        "story_position_id": None,
        "reader_position_id": None,
    }


def _fixture(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "scene.md").write_text("灯塔的灯熄灭了。", encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = story.create_entity(kind="character", name="巡灯人")
    chapter = story.create_chapter(
        note_path="scene.md", title="灯塔", status="drafting", pov_entity_id=person["id"]
    )
    fact = story.create_fact(
        subject_entity_id=person["id"], predicate="守则", object_value="不能熄灯", status="active"
    )
    story.record_cognition(person["id"], record_type="fact", record_id=fact["id"], stance="knows")
    service = AgentService(lambda _project_id: story, lambda _project_id: notes)
    session = service.create_session("alpha", chapter_id=chapter["id"])
    return story, service, session, chapter, fact


def test_context_preparation_reports_status_and_separate_budget_categories(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)

    breakdown = preview["budget_breakdown"]
    assert preview["status"] == "ready"
    assert breakdown["mode"] == "conservative_default"
    assert breakdown["context_window_source"] == "unknown"
    assert breakdown["provider_context_window"] is None
    assert breakdown["effective_input_tokens"] > 0
    assert breakdown["history_tokens"] >= 0
    assert breakdown["summary_tokens"] >= 0
    assert breakdown["active_memory_tokens"] >= 0
    assert breakdown["system_tools_reserve_tokens"] > 0
    assert breakdown["retrieval_tokens"] >= 0
    assert breakdown["output_reserve_tokens"] > 0
    assert breakdown["user_prompt_tokens"] >= 0


def test_send_rejects_a_preview_when_a_knowledge_dependency_changed(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    original = story.get_fact(fact["id"])
    story.update_fact(
        fact["id"],
        expected_revision_id=original["revision_id"],
        object_value="已经改成新守则",
    )
    context.update(
        context_preparation_id=preview["preparation_id"],
        context_fingerprint=preview["fingerprint"],
    )

    with pytest.raises(AgentConflict, match="preview is stale"):
        asyncio.run(
            service.submit_message(
                "alpha",
                session["id"],
                request_id="stale-context",
                content=context["query"],
                context=context,
            )
        )

    assert service.timeline("alpha", session["id"])["turns"] == []


def test_runtime_preflight_rejects_drift_after_the_send_was_accepted(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    original = story.get_fact(fact["id"])
    story.update_fact(
        fact["id"],
        expected_revision_id=original["revision_id"],
        object_value="运行排队期间的新版本",
    )

    with pytest.raises(AgentConflict, match="preview is stale"):
        service.validate_context_preparation(
            "alpha",
            session_id=session["id"],
            context=context,
            preparation_id=preview["preparation_id"],
            fingerprint=preview["fingerprint"],
            context_window=None,
            max_output_tokens=None,
        )


def test_preparation_rejects_a_changed_knowledge_index_generation(tmp_path, monkeypatch):
    story, service, session, chapter, fact = _fixture(tmp_path)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    monkeypatch.setattr(
        AgentService,
        "_knowledge_generation_for",
        staticmethod(lambda *_args, **_kwargs: "generation-changed"),
    )

    with pytest.raises(AgentConflict, match="preview is stale"):
        service.validate_context_preparation(
            "alpha",
            session_id=session["id"],
            context=context,
            preparation_id=preview["preparation_id"],
            fingerprint=preview["fingerprint"],
            context_window=None,
            max_output_tokens=None,
        )


def test_send_is_blocked_when_required_context_would_be_truncated(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    (tmp_path / "notes" / "scene.md").write_text("潮汐表仍在柜中。\n" * 2_000, encoding="utf-8")
    update_model_settings(story, context_window_override=2_048)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    assert any(
        str(gap.get("kind") or "").startswith("required_")
        for gap in preview["coverage_gaps"]
    ), preview["coverage_gaps"]
    context.update(
        context_preparation_id=preview["preparation_id"],
        context_fingerprint=preview["fingerprint"],
    )
    service._schedule_turn = lambda *_args, **_kwargs: None

    with pytest.raises(AgentConflict, match="required context") as refused:
        asyncio.run(
            service.submit_message(
                "alpha",
                session["id"],
                request_id="required-context-over-budget",
                content=context["query"],
                context=context,
            )
        )

    assert getattr(refused.value, "code", "") == "context_required_budget"
    assert service.timeline("alpha", session["id"])["turns"] == []


def test_context_preview_keeps_event_loop_responsive_while_building(monkeypatch):
    ticks = 0
    progress_during_build: list[bool] = []

    def slow_preview(*_args, **_kwargs):
        before = ticks
        time.sleep(0.05)
        progress_during_build.append(ticks > before)
        return {"session_id": "session"}

    monkeypatch.setattr(
        agent_router,
        "get_story_agent_service",
        lambda: SimpleNamespace(preview_context=slow_preview),
    )

    async def exercise():
        nonlocal ticks
        finished = asyncio.Event()

        async def heartbeat():
            nonlocal ticks
            while not finished.is_set():
                ticks += 1
                await asyncio.sleep(0)

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            await agent_router.preview_agent_context("session", {"context": {}}, "alpha")
        finally:
            finished.set()
            await heartbeat_task

    asyncio.run(exercise())
    assert progress_during_build == [True]


def test_message_submission_keeps_event_loop_responsive_while_building_context(tmp_path):
    _story, service, session, _chapter, _fact = _fixture(tmp_path)
    original_snapshot = service._agent_memory_snapshot_for
    ticks = 0
    progress_during_snapshot: list[bool] = []

    def slow_snapshot(*args, **kwargs):
        before = ticks
        time.sleep(0.05)
        progress_during_snapshot.append(ticks > before)
        return original_snapshot(*args, **kwargs)

    service._agent_memory_snapshot_for = slow_snapshot
    service._context_bundle_for = lambda *_args, **_kwargs: pytest.fail(
        "ordinary submission must not build a RAG context bundle"
    )
    service._schedule_turn = lambda *_args, **_kwargs: None

    async def exercise():
        nonlocal ticks
        finished = asyncio.Event()

        async def heartbeat():
            nonlocal ticks
            while not finished.is_set():
                ticks += 1
                await asyncio.sleep(0)

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="responsive-submit",
                content="续写灯塔场景",
                context={"context_version": 2},
            )
        finally:
            finished.set()
            await heartbeat_task

    asyncio.run(exercise())
    assert progress_during_snapshot == [True]


def test_prepared_submission_uses_the_saved_context_bundle(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    context.update(
        context_preparation_id=preview["preparation_id"],
        context_fingerprint=preview["fingerprint"],
    )
    service._context_bundle_for = lambda *_args, **_kwargs: pytest.fail(
        "submission must use its confirmed context preparation"
    )
    service._schedule_turn = lambda *_args, **_kwargs: None

    submission = asyncio.run(
        service.submit_message(
            "alpha",
            session["id"],
            request_id="prepared-context-submit",
            content=context["query"],
            context=context,
        )
    )
    stored_turn = service._store("alpha").get_turn(submission.turn["id"])

    assert submission.created is True
    assert stored_turn["context"]["prepared_context_snapshot"]["bundle"]["model_input"]
    assert stored_turn["context"]["context_window_source"]


def test_unprepared_message_submission_does_not_build_a_rag_context_bundle(tmp_path):
    _story, service, session, _chapter, _fact = _fixture(tmp_path)

    def unexpected_context_build(*_args, **_kwargs):
        raise AssertionError("ordinary submission must not build a RAG context bundle")

    service._context_bundle_for = unexpected_context_build
    service._schedule_turn = lambda *_args, **_kwargs: None

    submission = asyncio.run(
        service.submit_message(
            "alpha",
            session["id"],
            request_id="fast-unprepared-submit",
            content="先记下灯塔的天气。",
            context={"context_version": 2},
        )
    )

    assert submission.created is True
    assert submission.turn["status"] == "queued"


def test_legacy_selected_context_waits_for_an_author_preview(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)

    with pytest.raises(AgentConflict) as refused:
        asyncio.run(
            service.submit_message(
                "alpha",
                session["id"],
                request_id="legacy-unprepared-context",
                content="续写灯塔场景",
                context=_context(story, chapter, fact),
            )
        )

    assert getattr(refused.value, "code", "") == "waiting_user"
    assert service.timeline("alpha", session["id"])["turns"] == []
