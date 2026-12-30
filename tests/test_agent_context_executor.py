"""Non-blocking executor offloading and connection_scope isolation for context tools."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from pathlib import Path
from typing import Any

from backend.agent_tool_context import _preview_story_context, get_current_context
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_narrative_workflows import (
    _create_story_card_set,
    _create_story_narrative_run,
    _create_story_setting_run,
    _run_story_narrative,
)
from backend.agent_tool_schemas import (
    CreateCardSetArgs,
    CreateNarrativeRunArgs,
    CreateSettingRunArgs,
    PreviewStoryContextArgs,
    RunNarrativeArgs,
)
from backend.agent_tool_story_reads import _list_story_diagnostics
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore


def _make_ctx(tmp_path: Path, store: StoryStateStore) -> AgentToolContext:
    return AgentToolContext(
        project_id="alpha",
        session_id="session-exec",
        turn_id="turn-exec",
        run_id="run-exec",
        attempt_id="attempt-exec",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "scope": "author",
            "context_window": 8_192,
            "max_output_tokens": 1_024,
            "context_char_budget": 8_000,
        },
    )


def _dummy_bundle(model_input: str = "ctx") -> dict[str, Any]:
    return {
        "fingerprint": "fp-exec",
        "model_input_fingerprint": "mfp-exec",
        "visible_sources": [],
        "manifest": [],
        "coverage_gaps": [],
        "model_input": model_input,
        "budget": {},
        "scene": "chapter_generation",
        "scope": "author",
    }


def test_slow_get_current_context_does_not_block_event_loop_or_cross_threads(tmp_path, caplog):
    store = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _make_ctx(tmp_path, store)
    entered = threading.Event()
    release = threading.Event()
    worker_thread_ids: list[int] = []
    loop_thread_id = threading.get_ident()
    ticks = 0

    def blocking_build(_notes_root, target_store, **_kwargs):
        worker_thread_ids.append(threading.get_ident())
        entered.set()
        # Query inside the worker thread while the outer coroutine holds a connection_scope.
        with target_store._connect() as connection:
            row = connection.execute("SELECT 1 AS ok").fetchone()
            assert row["ok"] == 1
        assert release.wait(timeout=5.0), "event loop did not release worker thread"
        return _dummy_bundle("from-worker")

    async def exercise():
        nonlocal ticks
        with store.connection_scope():
            task = asyncio.create_task(
                get_current_context(ctx, object(), build_context_fn=blocking_build)
            )
            while not entered.is_set():
                await asyncio.sleep(0.01)
            for _ in range(5):
                ticks += 1
                await asyncio.sleep(0.01)
            release.set()
            return await task

    with caplog.at_level(logging.WARNING, logger="storyide.agent"):
        result = asyncio.run(asyncio.wait_for(exercise(), timeout=10.0))

    assert result["model_input"] == "from-worker"
    assert ticks == 5
    assert worker_thread_ids and worker_thread_ids[0] != loop_thread_id


def test_get_current_context_logs_warning_when_build_is_slow(tmp_path, monkeypatch, caplog):
    store = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _make_ctx(tmp_path, store)
    ctx.context_snapshot["query"] = "secret-author-query"

    import backend.agent_tool_context as agent_tool_context
    from types import SimpleNamespace

    clock = iter([100.0, 103.5])
    monkeypatch.setattr(agent_tool_context, "time", SimpleNamespace(monotonic=lambda: next(clock)))

    def slow_build(_notes_root, _store, **_kwargs):
        return _dummy_bundle("sensitive-story-prose")

    with caplog.at_level(logging.WARNING, logger="storyide.agent"):
        result = asyncio.run(
            get_current_context(ctx, object(), build_context_fn=slow_build)
        )

    assert result["fingerprint"] == "fp-exec"
    warnings = [rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING]
    assert warnings, "expected a slow build WARNING log"
    msg = warnings[0]
    assert "alpha" in msg
    assert "3500" in msg
    assert "author" in msg
    assert "secret-author-query" not in msg
    assert "sensitive-story-prose" not in msg


def test_preview_story_context_runs_off_event_loop_thread(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _make_ctx(tmp_path, store)
    loop_thread_id = threading.get_ident()
    seen_threads: list[int] = []

    def probe_build(*_args, **_kwargs):
        seen_threads.append(threading.get_ident())
        with store._connect() as connection:
            assert connection.execute("SELECT 1").fetchone()[0] == 1
        return _dummy_bundle("preview-worker")

    monkeypatch.setattr("backend.agent_tool_context.build_context", probe_build)

    async def exercise():
        with store.connection_scope():
            return await _preview_story_context(ctx, PreviewStoryContextArgs(query="test"))

    result = asyncio.run(exercise())
    assert result["fingerprint"] == "fp-exec"
    assert seen_threads and seen_threads[0] != loop_thread_id


def test_list_story_diagnostics_runs_off_event_loop_thread(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _make_ctx(tmp_path, store)
    loop_thread_id = threading.get_ident()
    seen_threads: list[int] = []

    def probe_diagnostics(*, notes_root):
        seen_threads.append(threading.get_ident())
        with store._connect() as connection:
            assert connection.execute("SELECT 1").fetchone()[0] == 1
        return []

    monkeypatch.setattr(store, "list_diagnostics", probe_diagnostics)

    async def exercise():
        with store.connection_scope():
            return await _list_story_diagnostics(ctx, object())

    result = asyncio.run(exercise())
    assert result["diagnostics"] == []
    assert seen_threads and seen_threads[0] != loop_thread_id


def test_run_story_narrative_runs_worker_off_event_loop_thread(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    ctx = _make_ctx(tmp_path, store)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    run = narrative.create_run(
        chapter_id=None,
        kind="setting",
        author_instruction="test setting",
        context_manifest=_dummy_bundle("manifest"),
        idempotency_key="narrative-exec-test",
    )
    loop_thread_id = threading.get_ident()
    seen_threads: list[int] = []

    class FakeWorker:
        def __init__(self, target_store, **_kwargs):
            self.store = target_store

        def run_once(self, job_id, **_kwargs):
            seen_threads.append(threading.get_ident())
            with self.store._connect() as connection:
                assert connection.execute("SELECT 1").fetchone()[0] == 1
            time.sleep(0.05)
            return {"id": job_id, "task": "setting", "status": "succeeded"}

    async def exercise():
        with store.connection_scope():
            return await _run_story_narrative(
                ctx,
                RunNarrativeArgs(run_id=run["id"]),
                worker_factory=FakeWorker,
            )

    result = asyncio.run(exercise())
    assert result["provider_execution"] == "executed"
    assert seen_threads and seen_threads[0] != loop_thread_id


def test_narrative_context_bundle_tools_run_off_event_loop_thread(tmp_path, monkeypatch):
    from backend.context_builder import build_context as real_build_context

    store = StoryStateStore(tmp_path, project_id="alpha")
    (tmp_path / "ch01.md").write_text("旧正文", encoding="utf-8")
    chapter = store.create_chapter(note_path="ch01.md", title="第一章", content="旧正文")
    ctx = _make_ctx(tmp_path, store)
    loop_thread_id = threading.get_ident()
    seen_threads: list[int] = []

    def probe_build(*args, **kwargs):
        seen_threads.append(threading.get_ident())
        with store._connect() as connection:
            assert connection.execute("SELECT 1").fetchone()[0] == 1
        return real_build_context(*args, **kwargs)

    monkeypatch.setattr("backend.agent_tool_context.build_context", probe_build)

    async def exercise():
        with store.connection_scope():
            await _create_story_card_set(
                ctx,
                CreateCardSetArgs(chapter_id=chapter["id"]),
            )
            await _create_story_narrative_run(
                ctx,
                CreateNarrativeRunArgs(chapter_id=chapter["id"], kind="outline"),
            )
            await _create_story_setting_run(
                ctx,
                CreateSettingRunArgs(author_instruction="设定测试"),
            )

    asyncio.run(exercise())
    assert len(seen_threads) == 3
    assert all(tid != loop_thread_id for tid in seen_threads)
