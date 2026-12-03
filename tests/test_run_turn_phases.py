"""Phase lock for staging ``AgentService._run_turn`` (step 5, 2026-10-02).

``_run_turn`` was one 870-line coroutine that admits an attempt, assembles the
context, relays the provider stream, persists tool events and closes the turn.
Step 5 lifts those phases into methods (admission, context assembly, provider
stream, tool-event handling, persistence, terminal settle).  That is a
*refactor*, so the gate is behavioural:

* the persisted event-type sequence and terminal status stay fixed, including
  the AW07 ``request_budget`` event added before each model dispatch;
* the phases must actually be used (each lifted phase method is called during a
  turn) -- otherwise "staging" would be a rename with the old block still inline.

Three scenarios: a normal streamed answer, a refused (incomplete) provider
configuration, and an author cancellation while the provider holds the request.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from backend.agent_service import AgentService  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.ai import update_model_settings  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from stub_openai_server import StubProvider  # noqa: E402

ANSWER_TEXT = "脚步声停在门口，她没有抬头。"
# Longer than one 24-char stub chunk, so the batch scheduler is exercised too.
LONG_ANSWER_TEXT = "脚步声停在门口，她没有抬头，只是把手指从书页上移开，像在确认那一页还留在原来的位置。"
TERMINAL_STATUSES = {"succeeded", "failed", "canceled", "outcome_unknown"}
PHASE_METHODS = (
    "_admit_claimed_attempt",
    "_prepare_claimed_run",
    "_drive_harness",
    "_handle_harness_event",
    "_schedule_assistant_delta_flush",
    "_flush_assistant_delta_buffer",
    "_settle_run_result",
    "_settle_canceled_run",
    "_settle_failed_run",
)


def _wired(tmp_path: Path, base_url: str, *, api_key: str = "sk-stub-test"):
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    update_model_settings(
        store,
        provider="openai",
        base_url=base_url,
        model="stub-writer",
        api_key=api_key,
        timeout_seconds=5.0,
    )
    service = AgentService(lambda _pid: store, lambda _pid: root)
    return store, service


def _events(store: StoryStateStore, session_id: str) -> list[str]:
    return [str(row.get("type") or "") for row in AgentStore(store).list_events(session_id)]


def _await_terminal(service: AgentService, session_id: str, store: StoryStateStore) -> dict[str, Any]:
    async def exercise() -> tuple[dict[str, Any], list[str]]:
        await service.submit_message("alpha", session_id, request_id="req-phase", content="写一段")
        for _ in range(600):
            timeline = service.timeline("alpha", session_id)
            turn = timeline["turns"][0]
            if turn["status"] in TERMINAL_STATUSES:
                return turn, _events(store, session_id)
            await asyncio.sleep(0.01)
        raise AssertionError("回合没有在预期时间内进入终态")

    return asyncio.run(exercise())


def _cancel_terminal(service: AgentService, session_id: str, store: StoryStateStore) -> dict[str, Any]:
    async def exercise() -> tuple[dict[str, Any], list[str]]:
        await service.submit_message("alpha", session_id, request_id="req-cancel", content="写一段")
        for _ in range(600):
            turn = service.timeline("alpha", session_id)["turns"][0]
            if turn["status"] == "running":
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("回合没有进入 running，无法取消")
        await service.cancel("alpha", session_id, turn["id"])
        for _ in range(600):
            turn = service.timeline("alpha", session_id)["turns"][0]
            if turn["status"] in TERMINAL_STATUSES:
                return turn, _events(store, session_id)
            await asyncio.sleep(0.01)
        raise AssertionError("取消的回合没有在预期时间内进入终态")

    return asyncio.run(exercise())


def _projection(
    tmp_path: Path,
    *,
    answer: str | None = ANSWER_TEXT,
    api_key: str = "sk-stub-test",
    cancel: bool = False,
) -> dict[str, Any]:
    if answer is None:
        store, service = _wired(tmp_path, "http://127.0.0.1:1/v1", api_key="")
        session = service.create_session("alpha")
        turn, events = _await_terminal(service, session["id"], store)
    else:
        with StubProvider(text=answer, delay_seconds=0.4 if cancel else 0.0) as stub:
            store, service = _wired(tmp_path, stub.base_url, api_key=api_key)
            session = service.create_session("alpha")
            if cancel:
                turn, events = _cancel_terminal(service, session["id"], store)
            else:
                turn, events = _await_terminal(service, session["id"], store)
    attempt = (turn.get("attempts") or [{}])[0]
    return {
        "turn_status": turn["status"],
        "attempt_status": attempt.get("status"),
        "attempt_error_code": attempt.get("error_code"),
        "events": events,
    }


def test_run_turn_phases_keep_the_same_event_sequence_and_terminal(tmp_path) -> None:
    observed = {
        "success": _projection(tmp_path / "success"),
        "refused": _projection(tmp_path / "refused", answer=None),
        "canceled": _projection(tmp_path / "canceled", cancel=True),
    }
    if os.environ.get("TURN_PHASE_CAPTURE"):
        print(json.dumps(observed, ensure_ascii=True, indent=1, sort_keys=True))
        return
    assert observed["success"] == GOLDEN["success"]
    assert observed["refused"] == GOLDEN["refused"]

    # Cancellation can race the core's execution_plan and request_budget events:
    # the service exposes the running turn before the harness emits them. Keep
    # the event set and terminal ordering stable without pinning that race.
    canceled = observed["canceled"]
    assert {key: value for key, value in canceled.items() if key != "events"} == {
        key: value for key, value in GOLDEN["canceled"].items() if key != "events"
    }
    events = canceled["events"]
    assert events[:3] == ["run_queued", "run_started", "model_started"]
    assert events[-1] == "run_canceled"
    # 取消与 execution_plan/request_budget 是**并发**的：上一版把「中间恰好 3 个事件」写死，
    # 等于把竞态的一个落点当成合同；实测这一跑取消先落，两个事件都没来得及发。
    # 要守的是：取消请求在终态之前、且中间不出现别的事件。
    middle = events[3:-1]
    assert "run_cancel_requested" in middle, middle
    assert set(middle) <= {"run_cancel_requested", "execution_plan", "request_budget"}, middle


def test_the_lifted_phase_methods_are_used_by_a_turn(tmp_path, monkeypatch) -> None:
    """Staging is only staging if the coroutine calls the phases."""
    calls: dict[str, int] = {name: 0 for name in PHASE_METHODS}
    for name in PHASE_METHODS:
        original = getattr(AgentService, name)

        def wrapper(self, *args, __original=original, __name=name, **kwargs):
            calls[__name] += 1
            return __original(self, *args, **kwargs)

        assert callable(original), f"AgentService.{name} 还没落地"
        monkeypatch.setattr(AgentService, name, wrapper)

    with StubProvider(text=LONG_ANSWER_TEXT) as stub:
        store, service = _wired(tmp_path / "success", stub.base_url)
        session = service.create_session("alpha")
        _await_terminal(service, session["id"], store)

    store, service = _wired(tmp_path / "refused", "http://127.0.0.1:1/v1", api_key="")
    session = service.create_session("alpha")
    _await_terminal(service, session["id"], store)

    with StubProvider(text=ANSWER_TEXT, delay_seconds=0.4) as stub:
        store, service = _wired(tmp_path / "canceled", stub.base_url)
        session = service.create_session("alpha")
        _cancel_terminal(service, session["id"], store)

    for name in PHASE_METHODS:
        assert calls[name] >= 1, f"{name} 在整回合里一次都没被调用"


# A plain answer remains in the timeline and does not create an artifact event.
#: 2026-12-02 重抓（`TURN_PHASE_CAPTURE=1`）：新增的 `context_dispatched`、
#: `provider_stream_diagnostics`、`context_usage` 都是**只增不改**的可观测事件，
#: `attempt_status` / `turn_status` / 终态顺序未变；上一版抓取早于这三类事件。
GOLDEN: dict[str, Any] = json.loads(
    "{\"canceled\": {\"attempt_error_code\": \"canceled\", \"attempt_status\": \"canceled\", \"events\": [\"run_queued\", \"run_started\", \"model_started\", \"run_cancel_requested\", \"execution_plan\", \"run_canceled\"], \"turn_status\": \"canceled\"}, \"refused\": {\"attempt_error_code\": \"provider_unavailable\", \"attempt_status\": \"failed\", \"events\": [\"run_queued\", \"run_started\", \"model_started\", \"execution_plan\", \"request_budget\", \"context_dispatched\", \"provider_stream_diagnostics\", \"run_failed\"], \"turn_status\": \"failed\"}, \"success\": {\"attempt_error_code\": null, \"attempt_status\": \"succeeded\", \"events\": [\"run_queued\", \"run_started\", \"model_started\", \"execution_plan\", \"request_budget\", \"context_dispatched\", \"assistant_message_delta\", \"provider_stream_diagnostics\", \"context_usage\", \"run_usage\", \"assistant_message_completed\", \"run_finished\"], \"turn_status\": \"succeeded\"}}"
)
