"""The public journal owns one lock/connection while focused mixins implement writes."""

from __future__ import annotations

import sqlite3

import pytest

from backend.agent_store import AgentConflict, AgentStore
from backend.story_state import StoryStateStore


@pytest.mark.parametrize(("module", "methods"), [
    ("submissions", ("begin_submission", "update_submission_phase", "retry_submission", "finish_submission")),
    ("attempts", ("claim_attempt", "heartbeat_attempt", "cancel_attempt", "create_retry_attempt")),
    ("interactions", ("persist_deferred_interaction", "resolve_interaction", "expire_due_interactions")),
    ("artifacts", ("list_artifacts", "list_project_artifacts", "revise_artifact", "put_tool_output")),
    ("settlement", ("finalize_success", "finalize_terminal", "recover_incomplete_turns")),
])
def test_journal_uses_one_implementation_for_each_write_path(module, methods):
    for method in methods:
        owners = [base for base in AgentStore.__mro__ if method in vars(base)]
        assert [owner.__module__ for owner in owners] == [f"backend.agent_store_{module}"]
        assert "__init__" not in vars(owners[0])


def _running(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session_id = store.create_session()["id"]
    turn = store.create_turn(session_id, request_id="r1", prompt="写第一章")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    return store, session_id, turn["id"], attempt["id"], {
        "worker_id": "worker", "lease_token": attempt["lease_token"]
    }


@pytest.mark.parametrize("wakeup", [False, True])
def test_first_attempt_failure_rolls_back_the_new_turn(tmp_path, monkeypatch, wakeup):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session_id = store.create_session()["id"]
    insert = store._insert_submit_attempt_connection

    def fail_after_insert(connection, **fields):
        assert connection.in_transaction
        insert(connection, **fields)
        raise RuntimeError("interrupted enqueue")

    monkeypatch.setattr(store, "_insert_submit_attempt_connection", fail_after_insert)
    with pytest.raises(RuntimeError, match="interrupted enqueue"):
        if wakeup:
            store.coalesce_or_create_wakeup_turn(
                session_id, child_run_id="c1", child_role="reader", child_status="succeeded",
                completion="complete", report_section="已阅读", footer="",
            )
        else:
            store.create_turn(session_id, request_id="r1", prompt="读第一章")
    with store._connect() as connection:
        for table in ("agent_v2_turns", "agent_v2_attempts"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_submission_lease_rotation_rejects_a_late_preparer_and_hides_private_fields(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session_id = store.create_session()["id"]
    first, created = store.begin_submission(
        session_id, request_id="r1", request_hash="1" * 64, worker_id="old",
        request_payload={"content": "待处理"}, scope_snapshot={"label": "private"},
    )
    assert created
    store.cancel_submission(session_id, "r1")
    second, created = store.retry_submission(session_id, "r1", worker_id="new")
    assert created and first["submission_id"] == second["submission_id"]
    assert first["lease_token"] != second["lease_token"]
    with pytest.raises(AgentConflict):
        store.finish_submission(first["submission_id"], lease_token=first["lease_token"], status="failed")
    public = store.update_submission_phase(
        second["submission_id"], lease_token=second["lease_token"], status="compacting"
    )
    assert public == store.get_submission(session_id, "r1")
    assert public["preparation_attempt"] == 2
    assert not (public.keys() & {"lease_token", "worker_id", "request_payload", "scope_snapshot", "policy_snapshot"})
    assert store.get_submission_private(session_id, "r1")["scope_snapshot"] == {"label": "private"}


def test_a_completed_attempt_no_longer_grants_a_worker_lease(tmp_path):
    store, session_id, turn_id, attempt_id, lease = _running(tmp_path)
    assert store.is_attempt_lease_valid(attempt_id, **lease)
    result = store.finalize_success(
        attempt_id=attempt_id, assistant_text="正文", result_history=[], artifact={"kind": "draft"}, **lease
    )
    assert not store.is_attempt_lease_valid(attempt_id, **lease)
    assert not store.heartbeat_attempt(attempt_id, **lease)
    with pytest.raises(AgentConflict):
        store.finalize_terminal(attempt_id=attempt_id, status="failed", **lease)
    assert store.get_turn(turn_id)["status"] == "succeeded"
    assert store.get_artifact(result["artifact"]["artifact_id"], session_id=session_id)["content"] == "正文"


def test_artifact_lists_preserve_every_summary_field_without_fetching_bodies(tmp_path, monkeypatch):
    store, session_id, _, attempt_id, lease = _running(tmp_path)
    result = store.finalize_success(
        attempt_id=attempt_id, assistant_text="正文", result_history=[],
        artifact={"kind": "draft", "target_document_id": "doc-1"}, **lease,
    )
    expected = {key: value for key, value in result["artifact"].items() if key != "content"}
    original = store._connect

    def forbid_bodies(action, table, column, _database, _source):
        if action == sqlite3.SQLITE_READ and table == "agent_v2_artifacts" and column == "content_text":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def summary_connection():
        connection = original()
        connection.set_authorizer(forbid_bodies)
        return connection

    monkeypatch.setattr(store, "_connect", summary_connection)
    assert store.list_artifacts(session_id)["artifacts"] == [expected]
    assert store.list_project_artifacts()["artifacts"] == [expected]


@pytest.mark.parametrize("destination", ["history", "approval", "success", "failed"])
def test_snapshot_failure_rolls_back_history_and_the_caller_transaction(tmp_path, monkeypatch, destination):
    store, session_id, turn_id, attempt_id, lease = _running(tmp_path)
    original = store._create_transcript_snapshot_connection
    before = store.list_transcript_entries(session_id)
    initial_attempt = store.get_attempt(attempt_id)

    def fail_after_snapshot(connection, *args, **kwargs):
        assert connection.in_transaction
        original(connection, *args, **kwargs)
        raise RuntimeError("snapshot interrupted")

    monkeypatch.setattr(store, "_create_transcript_snapshot_connection", fail_after_snapshot)
    result_history = [{"role": "assistant", "content": "待审正文"}]
    with pytest.raises(RuntimeError, match="snapshot interrupted"):
        if destination == "history":
            store.save_attempt_history(attempt_id, result_history=result_history)
        elif destination == "approval":
            store.persist_deferred_interaction(
                attempt_id=attempt_id, turn_id=turn_id, result_history=result_history, **lease,
                pending={"kind": "approval", "items": [{"tool_call_id": "c1", "tool_name": "write_chapter"}]},
            )
        elif destination == "success":
            store.finalize_success(
                attempt_id=attempt_id, assistant_text="待审正文", result_history=result_history,
                artifact={"kind": "draft"}, **lease,
            )
        else:
            store.finalize_terminal(
                attempt_id=attempt_id, status="failed", result_history=result_history, **lease,
            )
    assert store.list_transcript_entries(session_id) == before
    assert store.get_attempt(attempt_id) == initial_attempt
    assert store.get_turn(turn_id)["status"] == "running"
    assert store.list_interactions(turn_id) == []
    assert store.list_artifacts(session_id)["artifacts"] == []
    assert store.list_events(session_id) == []
