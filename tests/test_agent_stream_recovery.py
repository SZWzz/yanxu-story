"""T14: the durable event stream must be continuous, then live.

Audit F06 measured a 100-event hole: the first frame read at most 500 durable rows
and then trusted the in-memory queue, so a session with 600 stored events skipped
501–600. The stream is the only thing the UI rebuilds a session from, so a gap is
not a cosmetic bug — the author sees a session that never finished.
"""

import asyncio
import time

import pytest

from backend.agent_service import AgentService
from backend.story_state import StoryStateStore


def _run(coro):
    return asyncio.run(coro)


def _service(tmp_path):
    """The agent store, not the story store: turns and events live on the former."""
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _pid: story_store, lambda _pid: tmp_path, heartbeat_interval=0.02
    )
    return service, service._store("alpha")


def _fill(store, session_id, count):
    turn = store.create_turn(session_id, request_id="req-fill", prompt="填充")
    for index in range(1, count + 1):
        store.append_event(
            session_id,
            turn_id=turn["id"],
            run_id="run-fill",
            attempt_id="",
            event_type="tool_progress",
            status="running",
            payload={"index": index},
        )
    return turn["id"]


def test_a_long_history_is_streamed_without_gaps(tmp_path):
    """600 stored events must arrive as 1..600; today 501–600 vanish."""
    service, store = _service(tmp_path)
    session = service.create_session("alpha")
    _fill(store, session["id"], 600)

    async def exercise():
        stream = service.events_stream("alpha", session["id"])
        sequences = []
        deadline = time.monotonic() + 10
        try:
            while len(sequences) < 600 and time.monotonic() < deadline:
                event = await asyncio.wait_for(stream.__anext__(), timeout=2)
                if event["type"] == "heartbeat":
                    continue
                sequences.append(int(event["sequence"]))
            return sequences
        finally:
            await stream.aclose()

    sequences = _run(exercise())
    assert sequences == list(range(1, 601))


def test_a_live_event_cannot_jump_over_an_unread_page(tmp_path):
    """The audit's F06: 600 stored rows, then one live event.

    Reading the first 500 and then trusting the queue publishes 601 with
    `last = 500`, so 501–600 are skipped and never come back — the durable
    re-read asks for everything after 601. The stream has to stay contiguous.
    """
    service, store = _service(tmp_path)
    session = service.create_session("alpha")
    fill_turn = _fill(store, session["id"], 600)

    async def exercise():
        stream = service.events_stream("alpha", session["id"])
        seen = []
        try:
            first = await asyncio.wait_for(stream.__anext__(), timeout=5)
            seen.append(int(first["sequence"]))
            late = store.append_event(
                session["id"],
                turn_id=fill_turn,
                run_id="run-late",
                attempt_id="",
                event_type="run_finished",
                status="succeeded",
                payload={"late": True},
            )
            service._publish("alpha", session["id"], late)

            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                event = await asyncio.wait_for(stream.__anext__(), timeout=2)
                if event["type"] == "heartbeat":
                    continue
                seen.append(int(event["sequence"]))
                if len(seen) >= 601:
                    break
            return seen
        finally:
            await stream.aclose()

    seen = _run(exercise())
    assert seen == list(range(1, 602)), f"gap of {sorted(set(range(1, 602)) - set(seen))[:5]}…"


def test_a_reconnect_resumes_after_the_last_seen_sequence(tmp_path):
    service, store = _service(tmp_path)
    session = service.create_session("alpha")
    _fill(store, session["id"], 520)

    async def exercise():
        stream = service.events_stream("alpha", session["id"], after=500)
        sequences = []
        deadline = time.monotonic() + 10
        try:
            while len(sequences) < 25 and time.monotonic() < deadline:
                event = await asyncio.wait_for(stream.__anext__(), timeout=2)
                if event["type"] == "heartbeat":
                    continue
                sequences.append(int(event["sequence"]))
            return sequences
        finally:
            await stream.aclose()

    sequences = _run(exercise())
    assert sequences == list(range(501, 501 + len(sequences)))


def test_a_committed_capability_event_replays_after_its_fanout_wakeup_is_lost(tmp_path):
    """A durable status commit survives a missed live wake-up and reconnects once."""
    service, store = _service(tmp_path)
    session = service.create_session("alpha")
    turn = store.create_turn(session["id"], request_id="req-capability", prompt="读资料")
    service._publish = lambda *_args: None  # simulate a process/client boundary losing the nudge
    committed = service._append(
        "alpha",
        session["id"],
        turn_id=turn["id"],
        run_id="run-capability",
        attempt_id="attempt-capability",
        event_type="capability_status_changed",
        status="active",
        payload={
            "request_id": "req-capability",
            "capability": "materials.read",
            "declaration_state": "active",
            "reason_code": "declaration_effective",
        },
    )

    async def exercise():
        stream = service.events_stream("alpha", session["id"], after=0)
        try:
            delivered = await asyncio.wait_for(stream.__anext__(), timeout=2)
            heartbeat = await asyncio.wait_for(stream.__anext__(), timeout=2)
            return delivered, heartbeat
        finally:
            await stream.aclose()

    delivered, heartbeat = _run(exercise())
    assert delivered["sequence"] == committed["sequence"]
    assert delivered["type"] == "capability_status_changed"
    assert delivered["status"] == "active"
    assert delivered["payload"]["request_id"] == "req-capability"
    assert heartbeat["type"] == "heartbeat"


def test_events_written_between_pages_are_still_delivered_in_order(tmp_path):
    """A page boundary must not lose or duplicate the row that crosses it."""
    service, store = _service(tmp_path)
    session = service.create_session("alpha")
    fill_turn = _fill(store, session["id"], 500)

    async def exercise():
        stream = service.events_stream("alpha", session["id"])
        seen = []
        deadline = time.monotonic() + 15
        try:
            while len(seen) < 501 and time.monotonic() < deadline:
                event = await asyncio.wait_for(stream.__anext__(), timeout=2)
                if event["type"] == "heartbeat":
                    continue
                seen.append(int(event["sequence"]))
                if len(seen) == 500:
                    store.append_event(
                        session["id"],
                        turn_id=fill_turn,
                        run_id="run-late",
                        attempt_id="",
                        event_type="run_finished",
                        status="succeeded",
                        payload={"late": True},
                    )
            return seen
        finally:
            await stream.aclose()

    seen = _run(exercise())
    assert seen == list(range(1, 502))
    assert len(set(seen)) == len(seen)


def test_the_same_event_is_never_yielded_twice(tmp_path):
    """A wake-up nudge may repeat a sequence the durable log already delivered."""
    service, store = _service(tmp_path)
    session = service.create_session("alpha")
    turn = store.create_turn(session["id"], request_id="req-live", prompt="活的")
    event = store.append_event(
        session["id"],
        turn_id=turn["id"],
        run_id="run-live",
        attempt_id="",
        event_type="run_finished",
        status="succeeded",
        payload={"once": True},
    )

    async def exercise():
        stream = service.events_stream("alpha", session["id"])
        seen = []
        deadline = time.monotonic() + 5
        try:
            first = await asyncio.wait_for(stream.__anext__(), timeout=5)
            assert int(first["sequence"]) == int(event["sequence"])
            seen.append(int(first["sequence"]))
            # Now nudge twice with the same row: the client already has it once.
            service._publish("alpha", session["id"], event)
            service._publish("alpha", session["id"], event)
            while time.monotonic() < deadline:
                received = await asyncio.wait_for(stream.__anext__(), timeout=1)
                if received["type"] == "heartbeat":
                    # Stop only after the log is drained and the nudges were consumed.
                    if len(seen) >= 1:
                        break
                    continue
                seen.append(int(received["sequence"]))
            return seen
        finally:
            await stream.aclose()

    seen = _run(exercise())
    assert seen, "the stream delivered nothing"
    assert len(seen) == len(set(seen)), f"duplicated sequences: {seen}"


def test_a_notification_that_is_not_in_the_log_cannot_precede_it(tmp_path):
    """Only the log may say what happened next.

    A queue item whose sequence is not in the durable log yet (a lost write, a
    mis-sequenced publisher, a test double) must not become the stream's authority:
    if it were, every row between `last` and it would be jumped over forever.
    """
    service, store = _service(tmp_path)
    session = service.create_session("alpha")
    fill_turn = _fill(store, session["id"], 60)

    async def exercise():
        stream = service.events_stream("alpha", session["id"])
        seen = []
        deadline = time.monotonic() + 6
        try:
            # Register the subscription first: the generator body only runs on the
            # first pull, and a publish with no subscriber is dropped.
            prime = await asyncio.wait_for(stream.__anext__(), timeout=5)
            seen.append(int(prime["sequence"]))
            service._publish(
                "alpha",
                session["id"],
                {
                    "sequence": 900,
                    "type": "run_finished",
                    "status": "succeeded",
                    "turn_id": fill_turn,
                    "run_id": "run-phantom",
                    "attempt_id": "",
                    "payload": {},
                },
            )
            while time.monotonic() < deadline:
                event = await asyncio.wait_for(stream.__anext__(), timeout=1)
                if event["type"] == "heartbeat":
                    # A heartbeat means the log is drained: by then nothing may have
                    # jumped ahead of it, so this is the moment to stop looking.
                    if len(seen) >= 60:
                        break
                    continue
                seen.append(int(event["sequence"]))
            return seen
        finally:
            await stream.aclose()

    seen = _run(exercise())
    assert seen == list(range(1, 61))
    assert 900 not in seen


def test_heartbeats_do_not_advance_the_cursor(tmp_path):
    service, _store = _service(tmp_path)
    session = service.create_session("alpha")

    async def exercise():
        stream = service.events_stream("alpha", session["id"])
        started = time.monotonic()
        first = await asyncio.wait_for(stream.__anext__(), timeout=2)
        between = time.monotonic() - started
        started = time.monotonic()
        second = await asyncio.wait_for(stream.__anext__(), timeout=2)
        gap = time.monotonic() - started
        await stream.aclose()
        return first, second, between, gap

    first, second, between, gap = _run(exercise())
    assert first["type"] == "heartbeat"
    assert first["sequence"] == 0
    assert second["type"] == "heartbeat"
    # The first frame is allowed to be immediate; the ones after it are spaced by the
    # interval. An "always first frame" bug would answer both instantly.
    assert between < 0.5, f"first heartbeat after {between:.2f}s"
    assert gap >= 0.01, f"second heartbeat only {gap * 1000:.0f}ms later: the stream is spinning"


def test_an_idle_session_answers_its_first_frame_immediately(tmp_path):
    """With the shipped 15s heartbeat, an open session looked broken for 15 seconds.

    The browser cannot render "connected" before the first byte flushes, so the first
    frame has to go out at connect time; the interval only spaces the *idle* ones after
    it. This uses the production default on purpose.
    """
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _pid: story_store, lambda _pid: tmp_path)
    assert service.heartbeat_interval == 15.0
    session = service.create_session("alpha")

    async def exercise():
        stream = service.events_stream("alpha", session["id"])
        started = time.monotonic()
        frame = None
        # Collect rather than block on one frame: a regression has to report the
        # latency it caused, not die in the fixture before the assertion runs.
        while time.monotonic() - started < 2.0:
            try:
                frame = await asyncio.wait_for(stream.__anext__(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            except StopAsyncIteration:
                break
            elapsed = time.monotonic() - started
            await stream.aclose()
            return frame, elapsed
        await stream.aclose()
        return frame, time.monotonic() - started

    event, elapsed = _run(exercise())
    assert event is not None, "the idle stream sent nothing at all"
    assert event["type"] == "heartbeat"
    assert event["sequence"] == 0
    assert elapsed < 0.5, f"first frame took {elapsed:.2f}s; the client waits on it"
