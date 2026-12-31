"""Host cancellation, lease recovery and author decisions stay bound to their owner."""
import asyncio

import pytest

from backend.agent_store import AgentConflict
from tests.agent_runtime.test_core_service_flow import _service, _settle, core_script


def test_shutdown_stops_the_lease_heartbeat_during_claimed_preparation(tmp_path, monkeypatch):
    script = core_script(output_text="must not dispatch")
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session_id = service.create_session("alpha")["id"]
    preparing = asyncio.Event()
    heartbeat_tasks = []
    heartbeat = service._heartbeat_attempt

    async def watch_heartbeat(*args):
        heartbeat_tasks.append(asyncio.current_task())
        await heartbeat(*args)

    async def hold_preparation(**kwargs):
        preparing.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(service, "_heartbeat_attempt", watch_heartbeat)
    monkeypatch.setattr(service, "_prepare_claimed_run", hold_preparation)

    async def scenario():
        submission = await service.submit_message(
            "alpha", session_id, request_id="claimed", content="继续写作",
        )
        await asyncio.wait_for(preparing.wait(), timeout=5)
        turn = journal.get_turn(submission.turn["id"])
        assert turn["status"] == "running"
        await service.shutdown(grace_seconds=0)
        assert len(heartbeat_tasks) == 1 and heartbeat_tasks[0].done()
        assert not script.calls
        # The host cannot claim success or assume that a running attempt was
        # harmless. Only the normal expiry recovery may classify its outcome.
        assert journal.get_turn(turn["id"])["status"] == "running"
        with journal._connect() as connection:
            connection.execute(
                "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ?",
                ("2000-01-01T00:00:00Z", turn["current_attempt_id"]),
            )
        (recovered,) = journal.recover_incomplete_turns()
        assert recovered["id"] == turn["id"] and recovered["status"] == "outcome_unknown"
        assert journal.recover_incomplete_turns() == []

    asyncio.run(scenario())


@pytest.fixture
def approval_turn(tmp_path, monkeypatch):
    service, journal, _ = _service(tmp_path, stream=core_script(output_text="unused"), calls={"core": 0})
    session_id = service.create_session("alpha", authorization_mode="ask")["id"]
    turn_id = journal.create_turn(session_id, request_id="approval", prompt="修改文件")["id"]
    scheduled = []
    monkeypatch.setattr(service, "_schedule_turn", lambda *args, **kw: scheduled.append(kw["attempt_id"]))

    def pause(*calls):
        attempt_id = journal.get_turn(turn_id)["current_attempt_id"]
        assert journal.claim_attempt(attempt_id, worker_id="worker")
        items = [
            {"tool_name": "write_file", "tool_call_id": call_id, "args": {"path": path}}
            for call_id, path in calls
        ]
        paused = journal.persist_deferred_interaction(
            turn_id=turn_id, attempt_id=attempt_id, pending={"kind": "approval", "items": items},
            result_history=[],
        )
        return paused["pending_interaction"]["items"]

    def decide(**decision):
        return asyncio.run(service.resolve_interaction("alpha", session_id, turn_id, **decision))

    return journal, pause, decide, scheduled


@pytest.mark.parametrize("selector", ["omitted", "reused-call", "reused-call-no-id"])
def test_replaying_a_decision_cannot_approve_the_next_preview(approval_turn, selector):
    journal, pause, decide, scheduled = approval_turn
    (first,) = pause(("write", "one.md"))
    legacy = {"tool_call_id": "write"} if selector == "reused-call" else {}
    assert decide(approved=True, **legacy)["status"] == "queued"
    call = "another" if selector == "omitted" else "write"
    (second,) = pause((call, "two.md"))
    assert second["interaction_id"] != first["interaction_id"]
    with pytest.raises(ValueError, match="interaction_id"):
        decide(approved=True, **legacy)
    if selector == "reused-call":
        with pytest.raises(AgentConflict, match="version"):
            decide(approved=True, tool_call_id=call, version=first["version"])
    assert journal.get_interaction(second["interaction_id"])["status"] == "pending"
    assert len(scheduled) == 1
    current = {"tool_call_id": call, "version": second["version"]}
    if selector != "reused-call":
        current["interaction_id"] = second["interaction_id"]
    assert decide(approved=False, **current)["status"] == "queued"
    assert journal.get_attempt(scheduled[-1])["deferred_results"][call]["approved"] is False


def test_exact_replay_during_a_later_pause_does_not_resolve_it(approval_turn):
    journal, pause, decide, scheduled = approval_turn
    (first,) = pause(("write-1", "one.md"))
    identity = {"interaction_id": first["interaction_id"], "tool_call_id": "write-1", "version": 1}
    decide(approved=True, **identity)
    (second,) = pause(("write-2", "two.md"))
    assert decide(approved=True, **identity)["status"] == "waiting_user"
    with pytest.raises(AgentConflict):
        decide(approved=False, **identity)
    with pytest.raises(AgentConflict):
        decide(approved=True, reason="换一条理由", **identity)
    assert journal.get_interaction(second["interaction_id"])["status"] == "pending"
    assert len(scheduled) == 1


def test_multiple_approvals_in_one_batch_resume_once_after_every_decision(approval_turn):
    journal, pause, decide, scheduled = approval_turn
    first, second = pause(("write-1", "one.md"), ("write-2", "two.md"))
    with pytest.raises(ValueError, match="interaction_id"):
        decide(approved=True)
    for _ in range(2):
        assert decide(approved=True, interaction_id=first["interaction_id"])["status"] == "waiting_user"
    assert not scheduled
    assert decide(approved=False, tool_call_id=second["tool_call_id"])["status"] == "queued"
    assert len(scheduled) == 1
    decisions = journal.get_attempt(scheduled[0])["deferred_results"]
    assert {key: value["approved"] for key, value in decisions.items()} == {"write-1": True, "write-2": False}


@pytest.mark.parametrize("mode", ["direct", "background", "before-first-step", "replacement-lease"])
def test_canceled_preparation_releases_only_its_own_submission(tmp_path, monkeypatch, mode):
    script = core_script(output_text="接着写。")
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session_id = service.create_session("alpha")["id"]
    request_id = "interrupted"
    preparing = asyncio.Event()
    wait = service._wait_for_submission_predecessors

    async def hold_first(store, session, request, claim):
        if request == request_id:
            preparing.set()
            await asyncio.Event().wait()
        return await wait(store, session, request, claim)

    monkeypatch.setattr(service, "_wait_for_submission_predecessors", hold_first)

    async def scenario():
        payload = {"request_id": request_id, "content": "原始消息"}
        if mode == "direct":
            task = asyncio.create_task(service.submit_message("alpha", session_id, **payload))
        else:
            await service.start_message_submission("alpha", session_id, **payload)
            task = service._submission_tasks[("alpha", session_id, request_id)]
        if mode != "before-first-step":
            await asyncio.wait_for(preparing.wait(), timeout=5)
        if mode == "replacement-lease":
            journal.cancel_submission(session_id, request_id)
            replacement, created = journal.retry_submission(session_id, request_id, worker_id="other")
            assert created
        if mode == "background":
            await service.shutdown(grace_seconds=0)
        else:
            task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        record = journal.get_submission_private(session_id, request_id)
        assert record["turn_id"] is None and not script.calls
        if mode == "replacement-lease":
            assert record["status"] == "preparing"
            assert record["lease_token"] == replacement["lease_token"]
            return
        assert record["status"] == "canceled"
        assert not record["lease_token"]
        # A new request need not wait out the abandoned five-minute FIFO slot.
        if mode == "background":
            await service.start(["alpha"])
        following = await asyncio.wait_for(
            service.submit_message("alpha", session_id, request_id="following", content="下一条消息"),
            timeout=5,
        )
        done = await _settle(service, session_id, {"succeeded", "failed"}, following.turn["id"])
        assert done["status"] == "succeeded" and len(script.calls) == 1
        await service.shutdown()

    asyncio.run(scenario())
