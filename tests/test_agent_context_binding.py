"""Agent sends and runtime use one author-reviewed, dependency-bound context bundle."""

from __future__ import annotations

import asyncio
import json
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


def test_message_submission_is_durable_before_background_preparation_finishes(tmp_path):
    _story, service, session, _chapter, _fact = _fixture(tmp_path)

    async def exercise():
        started = asyncio.Event()
        release = asyncio.Event()

        async def blocked_prepare(*_args, **_kwargs):
            started.set()
            await release.wait()

        service.submit_message = blocked_prepare
        submission = await service.start_message_submission(
            "alpha", session["id"], request_id="async-preparation",
            content="需要较长上下文整理的输入。", context={"context_version": 2},
        )
        await asyncio.wait_for(started.wait(), timeout=1)
        assert submission.created is True
        assert submission.turn is None
        assert submission.preparation["status"] == "preparing"
        assert service._store("alpha").find_turn_by_request(session["id"], "async-preparation") is None
        status = service.get_message_submission("alpha", session["id"], "async-preparation")
        assert status["status"] == "preparing"
        assert status["turn"] is None

        task = service._submission_tasks[("alpha", session["id"], "async-preparation")]
        release.set()
        await task

    asyncio.run(exercise())


def test_second_submission_waits_and_binds_completed_predecessor_history(tmp_path):
    _story, service, session, _chapter, _fact = _fixture(tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    store = service._store("alpha")
    first_claim, _created = store.begin_submission(
        session["id"], request_id="fifo-first",
        request_hash=service._message_submission_hash({"prompt": "前一条输入"}),
        worker_id="worker-first",
    )
    first_turn = store.create_turn(
        session["id"], request_id="fifo-first", prompt="前一条输入",
        submission_id=first_claim["submission_id"],
        submission_lease_token=first_claim["lease_token"],
    )
    first_attempt = store.claim_attempt(first_turn["current_attempt_id"], worker_id="worker-first")
    assert first_attempt is not None

    async def exercise():
        accepted = await service.start_message_submission(
            "alpha", session["id"], request_id="fifo-second",
            content="后一条输入", context={"context_version": 2},
        )
        assert accepted.created is True
        assert accepted.turn is None
        for _ in range(100):
            current = store.get_submission(session["id"], "fifo-second")
            if current and current["status"] == "waiting_predecessor":
                break
            await asyncio.sleep(0.01)
        else:
            pytest.fail("second submission did not enter waiting_predecessor")

        second_task = service._submission_tasks[("alpha", session["id"], "fifo-second")]
        assert not second_task.done()
        assert store.find_turn_by_request(session["id"], "fifo-second") is None

        first_history = [
            {"role": "user", "content": "前一条输入"},
            {"role": "assistant", "content": "前一条已完成"},
        ]
        store.finalize_success(
            attempt_id=first_attempt["id"],
            assistant_text="前一条已完成",
            result_history=first_history,
            worker_id="worker-first",
            lease_token=first_attempt["lease_token"],
            run_id=first_attempt["run_id"],
            assistant_event_payload={"text": "前一条已完成"},
        )
        archived = store.list_transcript_entries(session["id"])["entries"]
        first_turn_entries = [entry for entry in archived if entry["turn_id"] == first_turn["id"]]
        assert [entry["message"] for entry in first_turn_entries] == [
            {"role": "user", "content": "前一条输入"},
            {"role": "assistant", "content": "前一条已完成"},
        ]

        for _ in range(100):
            current = store.get_submission(session["id"], "fifo-second")
            if current and current["status"] == "queued":
                break
            await asyncio.sleep(0.01)
        else:
            pytest.fail(f"second submission did not enqueue after its predecessor completed: {current!r}")
        await second_task

        second_turn = store.find_turn_by_request(session["id"], "fifo-second")
        with store._connect() as connection:  # noqa: SLF001 - inspect the immutable attempt base
            row = connection.execute(
                "SELECT base_history_json FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (second_turn["current_attempt_id"], "alpha"),
            ).fetchone()
        assert json.loads(row["base_history_json"]) == first_history

    asyncio.run(exercise())


def test_canceling_submission_while_waiting_for_predecessor_never_creates_a_turn(tmp_path):
    _story, service, session, _chapter, _fact = _fixture(tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    store = service._store("alpha")
    first_claim, _created = store.begin_submission(
        session["id"], request_id="cancel-first",
        request_hash=service._message_submission_hash({"prompt": "前一条输入"}),
        worker_id="worker-first",
    )
    first_turn = store.create_turn(
        session["id"], request_id="cancel-first", prompt="前一条输入",
        submission_id=first_claim["submission_id"],
        submission_lease_token=first_claim["lease_token"],
    )
    first_attempt = store.claim_attempt(first_turn["current_attempt_id"], worker_id="worker-first")
    assert first_attempt is not None

    async def exercise():
        accepted = await service.start_message_submission(
            "alpha", session["id"], request_id="cancel-second",
            content="后一条输入", context={"context_version": 2},
        )
        assert accepted.turn is None
        for _ in range(100):
            current = store.get_submission(session["id"], "cancel-second")
            if current and current["status"] == "waiting_predecessor":
                break
            await asyncio.sleep(0.01)
        else:
            pytest.fail("second submission did not enter waiting_predecessor")

        second_task = service._submission_tasks[("alpha", session["id"], "cancel-second")]
        canceled = await service.cancel_message_submission("alpha", session["id"], "cancel-second")
        assert canceled["submission"]["status"] == "canceled"
        with pytest.raises(asyncio.CancelledError):
            await second_task

        store.finalize_terminal(
            attempt_id=first_attempt["id"],
            status="failed",
            result_history=[],
            worker_id="worker-first",
            lease_token=first_attempt["lease_token"],
        )
        await asyncio.sleep(0.05)
        assert store.find_turn_by_request(session["id"], "cancel-second") is None
        assert store.get_submission(session["id"], "cancel-second")["status"] == "canceled"

    asyncio.run(exercise())


def test_follow_up_submission_enqueues_after_predecessor_turn_becomes_outcome_unknown(tmp_path):
    _story, service, session, _chapter, _fact = _fixture(tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    store = service._store("alpha")
    first_claim, _created = store.begin_submission(
        session["id"], request_id="unknown-first",
        request_hash=service._message_submission_hash({"prompt": "前一条输入"}),
        worker_id="worker-first",
    )
    first_turn = store.create_turn(
        session["id"], request_id="unknown-first", prompt="前一条输入",
        submission_id=first_claim["submission_id"],
        submission_lease_token=first_claim["lease_token"],
    )
    first_attempt = store.claim_attempt(first_turn["current_attempt_id"], worker_id="worker-first")
    assert first_attempt is not None
    with store._connect() as connection:  # noqa: SLF001 - expire lease deterministically
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00Z' WHERE id = ? AND project_id = ?",
            (first_attempt["id"], "alpha"),
        )
    recovered = store.recover_incomplete_turns(current_worker_id="worker-first")
    assert len(recovered) == 1
    assert recovered[0]["status"] == "outcome_unknown"

    async def exercise():
        accepted = await service.start_message_submission(
            "alpha", session["id"], request_id="unknown-second",
            content="继续", context={"context_version": 2},
        )
        assert accepted.created is True
        second_task = service._submission_tasks.get(("alpha", session["id"], "unknown-second"))
        if second_task is not None:
            await asyncio.wait_for(second_task, timeout=5.0)
        submission = store.get_submission(session["id"], "unknown-second")
        assert submission is not None
        assert submission["status"] == "queued"
        follow_up = store.find_turn_by_request(session["id"], "unknown-second")
        assert follow_up is not None
        assert follow_up["prompt"] == "继续"

    asyncio.run(exercise())


def test_direct_submission_marks_its_owned_preparation_failed_when_enqueue_raises(tmp_path, monkeypatch):
    _story, service, session, _chapter, _fact = _fixture(tmp_path)
    store = service._store("alpha")

    def fail_enqueue(*_args, **_kwargs):
        raise RuntimeError("injected enqueue failure")

    monkeypatch.setattr(store, "create_turn", fail_enqueue)

    async def exercise():
        with pytest.raises(RuntimeError, match="injected enqueue failure"):
            await service.submit_message(
                "alpha", session["id"], request_id="direct-enqueue-failure", content="提交失败",
            )

    asyncio.run(exercise())

    submission = store.get_submission(session["id"], "direct-enqueue-failure")
    assert submission["status"] == "failed"
    assert submission["turn_id"] is None


def test_submission_request_id_is_bound_to_chapter_and_author_context(tmp_path):
    story, service, session, chapter, _fact = _fixture(tmp_path)
    (tmp_path / "notes" / "other.md").write_text("另一章节。", encoding="utf-8")
    other_chapter = story.create_chapter(
        note_path="other.md", title="另一章", status="drafting"
    )
    service._schedule_turn = lambda *_args, **_kwargs: None
    context = {"context_version": 2, "scene": "chapter_generation"}

    first = asyncio.run(
        service.submit_message(
            "alpha", session["id"], request_id="bound-submission",
            content="同一段输入", chapter_id=chapter["id"], context=context,
        )
    )
    replay = asyncio.run(
        service.submit_message(
            "alpha", session["id"], request_id="bound-submission",
            content="同一段输入", chapter_id=chapter["id"], context=context,
        )
    )

    assert replay.created is False
    assert replay.turn["id"] == first.turn["id"]
    with pytest.raises(AgentConflict, match="different payload"):
        asyncio.run(
            service.submit_message(
                "alpha", session["id"], request_id="bound-submission",
                content="同一段输入", chapter_id=other_chapter["id"], context=context,
            )
        )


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
