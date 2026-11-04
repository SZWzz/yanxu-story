"""An intact lease must not be abandoned on a checkpoint read conflict."""
import asyncio

from backend.agent_core.cancellation import CancellationToken
from backend.agent_core.types import UserMessage, message_to_json
from backend.agent_store import AgentConflict
from test_core_service_flow import (
    CORE, StopReason, _resolve_and_wait, _said, _service, _submit_and_wait, _text,
    core_script, stepping, tool_call,
)


def test_checkpoint_preparation_conflict_stops_explicitly_without_a_model_request(tmp_path, monkeypatch):
    script = core_script(output_text="must not dispatch")
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session = service.create_session("alpha")

    def conflict(**kwargs):
        raise AgentConflict("暂停 checkpoint transcript 消息数量不匹配")

    monkeypatch.setattr(service, "_prepare_claimed_run", conflict)
    turn = _submit_and_wait(service, session["id"], "broken-checkpoint", "继续已批准的修改", {"failed", "succeeded"})
    assert turn["status"] == "failed"
    assert turn["error_code"] == "agent_preparation_conflict"
    assert "checkpoint" in turn["error_message"]
    assert "HTTP" not in turn["error_message"]
    assert not script.calls
    events = journal.list_events(session["id"], limit=100)
    failed = [event for event in events if event["type"] == "run_failed"]
    assert len(failed) == 1 and failed[0]["payload"]["retryable"] is False
    assert not any(event["type"] == "run_unknown" for event in events)


def test_fenced_worker_does_not_finalize_another_owners_attempt(tmp_path, monkeypatch):
    script = core_script(output_text="must not dispatch")
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session = service.create_session("alpha")
    turn = journal.create_turn(session["id"], request_id="fenced-preparation", prompt="继续")
    attempt = journal.get_attempt(turn["current_attempt_id"])

    def conflict(**kwargs):
        with journal._connect() as connection:
            connection.execute(
                "UPDATE agent_v2_attempts SET worker_id='replacement-owner', lease_token='replacement-lease' WHERE id=?",
                (attempt["id"],),
            )
        raise AgentConflict("agent attempt lease is no longer active")

    monkeypatch.setattr(service, "_prepare_claimed_run", conflict)
    asyncio.run(service._run_turn(
        "alpha", session["id"], turn["id"], attempt_id=attempt["id"], run_id=attempt["run_id"],
        token=CancellationToken("fenced-test"), provider="fixture", model="fixture", reasoning_effort="none",
    ))
    current = journal.get_attempt(attempt["id"])
    assert current["status"] == "running" and current["worker_id"] == "replacement-owner"
    assert current["lease_token"] == "replacement-lease"
    assert not script.calls
    assert not any(event["type"] in {"run_failed", "run_unknown"} for event in journal.list_events(session["id"]))


def test_approval_resumes_a_large_multipage_checkpoint_and_writes_only_once(tmp_path):
    target = tmp_path / "out.md"
    target.write_text("original", encoding="utf-8")
    script = stepping(
        _said(tool_call("read-before-write", "read_file", {"path": "out.md"}), stop=StopReason.TOOL_USE),
        _said(tool_call("approved-write", "write_file", {"path": "out.md", "content": "approved content"}), stop=StopReason.TOOL_USE),
        _said(_text("written")),
    )
    service, journal, _ = _service(tmp_path, stream=script, calls={"core": 0})
    session = service.create_session("alpha", authorization_mode="ask")
    journal.bind_session_engine(session["id"], engine=CORE)
    journal.update_session_history(session["id"], [
        message_to_json(UserMessage(content=f"Earlier {i}: " + "x" * 1000)) for i in range(588)
    ])
    waiting = _submit_and_wait(service, session["id"], "large-approved-write", "修改 out.md", {"waiting_user", "failed"})
    assert waiting["status"] == "waiting_user"
    assert target.read_text(encoding="utf-8") == "original"
    checkpoint = journal.load_checkpoint_record(waiting["id"])
    assert checkpoint["payload"]["transcript_ref"]["snapshot_message_count"] > 500
    done = _resolve_and_wait(service, session["id"], waiting["id"], {"succeeded", "failed"}, approved=True)
    assert done["status"] == "succeeded", done
    assert target.read_text(encoding="utf-8") == "approved content"
    assert len(script.calls) == 3
    operations = journal.list_operations(waiting["id"])
    assert len(operations) == 1 and operations[0]["status"] == "applied"
    interaction = journal.list_interactions(waiting["id"])[0]
    repeated = _resolve_and_wait(
        service, session["id"], waiting["id"], {"succeeded", "failed"},
        approved=True, interaction_id=interaction["id"], version=interaction["version"],
    )
    assert repeated["status"] == "succeeded" and len(script.calls) == 3
    assert len(journal.list_operations(waiting["id"])) == 1
