from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time

import pytest
from fastapi import FastAPI

from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.http.routers import agent as agent_router
from tests.child_process import popen_python_child
from backend.execution_admission import AdmissionError
from backend.story_state import StoryStateStore


def _store(root):
    return AgentStore(StoryStateStore(root, project_id="alpha"))


async def _asgi_request(app, *, method, path, body=None, disconnect_response=False):
    encoded_body = b"" if body is None else json.dumps(body).encode("utf-8")
    incoming = [{"type": "http.request", "body": encoded_body, "more_body": False}]
    sent = []

    async def receive():
        if incoming:
            return incoming.pop(0)
        return {"type": "http.disconnect"}

    async def send(message):
        if disconnect_response and message["type"] == "http.response.start":
            raise OSError(f"client disconnected before response status={message['status']}")
        sent.append(message)

    raw_path = path.encode("ascii")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": raw_path,
        "query_string": b"project_id=alpha",
        "root_path": "",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
        "client": ("testclient", 123),
        "server": ("testserver", 80),
    }
    await app(scope, receive, send)
    status = next(message["status"] for message in sent if message["type"] == "http.response.start")
    response_body = b"".join(
        message.get("body", b"") for message in sent if message["type"] == "http.response.body"
    )
    return status, json.loads(response_body) if response_body else None


def test_submission_is_durable_idempotent_and_binds_the_request_hash(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="durable submission")
    request_hash = hashlib.sha256(b"same normalized request").hexdigest()

    first, created = store.begin_submission(
        session["id"], request_id="request-1", request_hash=request_hash, worker_id="worker-a"
    )
    duplicate, duplicate_created = store.begin_submission(
        session["id"], request_id="request-1", request_hash=request_hash, worker_id="worker-b"
    )

    assert created is True
    assert duplicate_created is False
    assert duplicate["submission_id"] == first["submission_id"]
    assert duplicate["status"] == "preparing"
    assert duplicate["lease_token"] == first["lease_token"]
    with pytest.raises(AgentConflict, match="different payload"):
        store.begin_submission(
            session["id"], request_id="request-1",
            request_hash=hashlib.sha256(b"different request").hexdigest(), worker_id="worker-c",
        )

    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    public = reopened.get_submission(session["id"], "request-1")
    assert public["submission_id"] == first["submission_id"]
    assert public["status"] == "preparing"
    assert "lease_token" not in public
    assert "request_hash" not in public


def test_same_request_id_from_two_processes_schedules_one_preparation_and_turn(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="concurrent durable submission")
    notes = tmp_path / "notes"
    notes.mkdir()
    ready = tmp_path / "ready"
    ready.mkdir()
    gate = tmp_path / "start"
    summary_calls = tmp_path / "summary-calls"
    summary_calls.mkdir()
    script = r"""
import asyncio, json, sys, time
from pathlib import Path
from backend.agent_service import AgentService
from backend.story_state import StoryStateStore

root, session_id, gate_text, summary_calls_text, worker = sys.argv[1:]
root = Path(root)
gate = Path(gate_text)
summary_calls = Path(summary_calls_text)

def store_provider(project_id):
    return StoryStateStore(root, project_id=project_id)

service = AgentService(store_provider, lambda _project_id: root / "notes")
(root / "ready" / f"{worker}.ready").write_text("ready", encoding="utf-8")
while not gate.exists():
    time.sleep(0.002)

async def fake_preparation(self, project_id, current_session_id, request_id, claim, replay):
    # This file stands in for the expensive summarizer. Only a process that owns
    # the durable preparation should reach it.
    (summary_calls / f"{worker}.called").write_text("called", encoding="utf-8")
    self._store(project_id).create_turn(
        current_session_id,
        request_id=request_id,
        prompt=str(replay["content"]),
        submission_id=str(claim["submission_id"]),
        submission_lease_token=str(claim["lease_token"]),
    )

AgentService._run_message_submission = fake_preparation

async def main():
    accepted = await service.start_message_submission(
        "alpha", session_id, request_id="cross-process-same-id", content="同一条作者消息"
    )
    await asyncio.sleep(0.1)
    print(json.dumps({"created": accepted.created, "status": accepted.preparation["status"]}))

asyncio.run(main())
"""
    children = [
        popen_python_child([
            "-c", script, str(tmp_path), session["id"], str(gate), str(summary_calls), worker,
        ])
        for worker in ("worker-a", "worker-b")
    ]
    try:
        deadline = time.monotonic() + 20
        while len(list(ready.glob("*.ready"))) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(list(ready.glob("*.ready"))) == 2
        gate.write_text("go", encoding="utf-8")
        outputs = [child.communicate(timeout=30) for child in children]
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=5)

    assert all(child.returncode == 0 for child in children), [output[1] for output in outputs]
    results = [json.loads(stdout.strip().splitlines()[-1]) for stdout, _stderr in outputs]
    assert sum(bool(item["created"]) for item in results) == 1
    assert len(list(summary_calls.glob("*.called"))) == 1

    reopened = _store(tmp_path)
    turns = reopened.list_turns(session["id"])
    submission = reopened.get_submission(session["id"], "cross-process-same-id")
    assert len(turns) == 1
    assert submission["status"] == "queued"
    assert submission["turn_id"] == turns[0]["id"]


@pytest.mark.parametrize("queue_wins", [False, True])
def test_http_disconnect_reconnect_and_cancel_queue_race_report_durable_state(
    tmp_path, monkeypatch, queue_wins
):
    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session(title="http submission recovery")
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    app = FastAPI()
    app.include_router(agent_router.api_router, prefix="/api")
    monkeypatch.setattr(agent_router, "get_story_agent_service", lambda: service)

    async def exercise():
        preparation_started = asyncio.Event()
        release_preparation = asyncio.Event()
        prepared_turn = asyncio.Event()
        preparation_calls = 0

        async def fake_preparation(project_id, session_id, request_id, claim, replay):
            nonlocal preparation_calls
            preparation_calls += 1
            preparation_started.set()
            await release_preparation.wait()
            turn = service._store(project_id).create_turn(
                session_id,
                request_id=request_id,
                prompt=str(replay["content"]),
                submission_id=str(claim["submission_id"]),
                submission_lease_token=str(claim["lease_token"]),
            )
            prepared_turn.set()
            return turn

        service._run_message_submission = fake_preparation
        request_id = "http-disconnect-reconnect"
        message_path = f"/api/agent/sessions/{session['id']}/messages"
        payload = {"request_id": request_id, "content": "断线后用同一 ID 恢复"}

        try:
            await _asgi_request(
                app, method="POST", path=message_path, body=payload, disconnect_response=True
            )
        except OSError as exc:
            disconnect_error = str(exc)
        else:
            raise AssertionError("the simulated client disconnect was not observed")
        try:
            await asyncio.wait_for(preparation_started.wait(), timeout=2)
        except TimeoutError as exc:
            raise AssertionError({
                "disconnect": disconnect_error,
                "submission": store.get_submission(session["id"], request_id),
                "scheduled_tasks": list(service._submission_tasks),
            }) from exc

        reconnect_status, reconnect_body = await _asgi_request(
            app, method="POST", path=message_path, body=payload
        )
        assert reconnect_status == 202
        assert reconnect_body["created"] is False
        assert reconnect_body["submission"]["status"] == "preparing"
        first = store.get_submission(session["id"], request_id)
        assert reconnect_body["submission"]["submission_id"] == first["submission_id"]
        assert preparation_calls == 1

        cancel_path = f"/api/agent/sessions/{session['id']}/submissions/{request_id}/cancel"
        if queue_wins:
            # The preparation is released immediately before the cancel request;
            # its atomic enqueue commits first, so cancel must report the turn path.
            release_preparation.set()
            cancel_task = asyncio.create_task(
                _asgi_request(app, method="POST", path=cancel_path)
            )
            await asyncio.sleep(0)
            cancel_status, cancel_body = await cancel_task
        else:
            # The cancel request claims the durable row before preparation can enqueue.
            cancel_task = asyncio.create_task(
                _asgi_request(app, method="POST", path=cancel_path)
            )
            await asyncio.sleep(0)
            release_preparation.set()
            cancel_status, cancel_body = await cancel_task

        assert cancel_status == 200
        assert preparation_calls == 1
        turns = store.list_turns(session["id"])
        if queue_wins:
            assert cancel_body["submission"]["status"] == "queued"
            assert cancel_body["turn"]["status"] == "canceled"
            assert len(turns) == 1
            assert turns[0]["status"] == "canceled"
        else:
            assert cancel_body["submission"]["status"] == "canceled"
            assert cancel_body["turn"] is None
            assert turns == []
        # A canceled preparation task can no longer publish a late turn.
        assert prepared_turn.is_set() is queue_wins

    asyncio.run(exercise())


def _submission_service(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    service._schedule_turn = lambda *_args, **_kwargs: None
    session_id = service.create_session("alpha")["id"]
    return service, service._store("alpha"), session_id


def test_http_conflicting_replay_does_not_fail_the_original_preparation(tmp_path, monkeypatch):
    service, store, session_id = _submission_service(tmp_path)
    app = FastAPI()
    app.include_router(agent_router.api_router, prefix="/api")
    monkeypatch.setattr(agent_router, "get_story_agent_service", lambda: service)
    path = f"/api/agent/sessions/{session_id}/messages"

    async def exercise():
        async def post(content):
            return await _asgi_request(
                app, method="POST", path=path, body={"request_id": "replay", "content": content}
            )

        status, original = await post("原始消息")
        assert status == 202 and original["created"]
        task = service._submission_tasks[("alpha", session_id, "replay")]
        conflict, _ = await post("另一条消息")
        assert conflict == 409
        await task
        assert store.get_submission(session_id, "replay")["status"] == "queued"
        assert [t["prompt"] for t in store.list_turns(session_id)] == ["原始消息"]

    asyncio.run(exercise())


def test_immediate_preparation_retry_does_not_wait_for_canceled_task_cleanup(tmp_path):
    service, store, session_id = _submission_service(tmp_path)
    key = ("alpha", session_id, "immediate")

    async def exercise():
        await service.start_message_submission("alpha", session_id, request_id=key[2], content="继续")
        original = service._submission_tasks[key]
        await service.cancel_message_submission(*key)
        retry = await service.retry_message_submission(*key)
        assert retry.created and retry.preparation["preparation_attempt"] == 2
        replacement = service._submission_tasks[key]
        assert replacement is not original
        with pytest.raises(asyncio.CancelledError):
            await original
        await replacement
        assert store.get_submission(session_id, key[2])["status"] == "queued"
        assert len(store.list_turns(session_id)) == 1
        assert key not in service._submission_tasks

    asyncio.run(exercise())


def test_late_background_failure_cannot_settle_another_workers_retry(tmp_path):
    service, store, session_id = _submission_service(tmp_path)
    key = ("alpha", session_id, "late")

    async def exercise():
        await service.start_message_submission("alpha", session_id, request_id=key[2], content="继续")
        original = service._submission_tasks[key]
        # A second process can cancel and re-claim the row without canceling this asyncio task.
        other = _store(tmp_path)
        other.cancel_submission(session_id, key[2])
        new_claim, created = other.retry_submission(session_id, key[2], worker_id="other")
        assert created
        await original
        current = store.get_submission_private(session_id, key[2])
        assert current["status"] == "preparing"
        assert current["lease_token"] == new_claim["lease_token"]
        assert store.list_turns(session_id) == []

    asyncio.run(exercise())


def test_background_preparation_uses_the_accepted_payload_even_if_caller_mutates_it(tmp_path):
    service, store, session_id = _submission_service(tmp_path)

    async def exercise():
        context = {"context_version": 2, "source_ids": []}
        await service.start_message_submission(
            "alpha", session_id, request_id="frozen", content="继续", context=context
        )
        context["source_ids"].append("fact:unreviewed")
        await service._submission_tasks[("alpha", session_id, "frozen")]
        assert store.get_submission(session_id, "frozen")["status"] == "queued"
        assert store.find_turn_by_request(session_id, "frozen")["context"]["source_ids"] == []

    asyncio.run(exercise())


def test_author_context_cannot_seed_tool_authority_or_a_custom_agents_memory_directory(tmp_path):
    service, store, _ = _submission_service(tmp_path)
    host_only = {
        "_custom_agent_id": "another-agent",
        "_agent_env_root": str(tmp_path / "other"),
        "_agent_memory_write_mode": "auto",
        "_available_custom_agents": [{"agent_id": "another-agent"}],
        "_agent_tool_exposure_manifest": {"selected_tool_names": ["write_file"]},
        "agent_compressed_context_version": 999,
        "agent_compressed_context_summary": "untrusted",
        "agent_compressed_context_receipts": ["untrusted"],
        "tool_exposure_manifest": {"selected_tool_names": ["write_file"]},
        "principal": "someone-else",
    }
    session_id = service.create_session("alpha", context=host_only)["id"]

    async def exercise():
        await service.start_message_submission(
            "alpha", session_id, request_id="host-only", content="继续",
            context={"context_version": 2, **host_only},
        )
        await service._submission_tasks[("alpha", session_id, "host-only")]

    asyncio.run(exercise())
    submission = store.get_submission_private(session_id, "host-only")
    assert submission["status"] == "queued"
    assert not host_only.keys() & store.get_session(session_id)["context"].keys()
    assert not host_only.keys() & submission["request_payload"]["context"].keys()
    assert not host_only.keys() & store.get_turn(submission["turn_id"])["context"].keys()


@pytest.mark.parametrize("source", ["session", "message", "legacy_session"])
def test_ordinary_submissions_cannot_inherit_plan_or_recovery_authority(tmp_path, source):
    service, store, _ = _submission_service(tmp_path)
    forged = {
        "kind": "planstep", "plan_id": "another-plan", "step_id": "not-this-turn",
        "skill_archive_attachments": [{"archive_id": "unverified"}],
        "recovery_continuation": {"artifact_id": "another-turn"},
        "_agent_tool_exposure_manifest": {"selected_tool_names": ["write_file"]},
    }
    if source == "legacy_session":
        session_id = store.create_session(context=forged)["id"]
    else:
        session_id = service.create_session("alpha", context=forged if source == "session" else {})["id"]

    async def exercise():
        await service.start_message_submission(
            "alpha", session_id, request_id="ordinary", content="继续",
            context=forged if source == "message" else {},
        )
        await service._submission_tasks[("alpha", session_id, "ordinary")]

    asyncio.run(exercise())
    submission = store.get_submission_private(session_id, "ordinary")
    assert submission["status"] == "queued"
    assert not forged.keys() & store.get_turn(submission["turn_id"])["context"].keys()
    assert not forged.keys() & submission["request_payload"]["context"].keys()


def test_preview_uses_server_memory_even_when_session_and_request_contain_a_snapshot(tmp_path):
    service, store, _ = _submission_service(tmp_path)
    forged = {"agent_memory_snapshot": {"fingerprint": "not-verified"}}
    session_id = store.create_session(context=forged)["id"]
    for request in ({}, forged):
        preview = service.preview_context("alpha", session_id, context={"query": "继续", **request})
        assert preview["agent_memory_snapshot"]["fingerprint"] != "not-verified"


def test_write_policy_is_validated_and_part_of_the_immutable_submission(tmp_path):
    service, store, session_id = _submission_service(tmp_path)

    async def exercise():
        async def submit(value):
            return await service.start_message_submission(
                "alpha", session_id, request_id="policy", content="Look at this", context={"write_policy": value}
            )
        with pytest.raises(ValueError, match="write_policy"):
            await submit("always_allow")
        await submit("no_write")
        await service._submission_tasks[("alpha", session_id, "policy")]
        with pytest.raises(AgentConflict):
            await submit("candidate_only")

    asyncio.run(exercise())
    assert store.find_turn_by_request(session_id, "policy")["context"]["write_policy"] == "no_write"


def test_poll_observes_a_preparation_lease_that_expired_after_startup(tmp_path):
    service, store, session_id = _submission_service(tmp_path)
    claim, _ = store.begin_submission(
        session_id, request_id="orphan", request_hash=hashlib.sha256(b"orphan").hexdigest(),
        worker_id="departed",
    )
    assert service.get_message_submission("alpha", session_id, "orphan")["status"] == "preparing"
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_submissions SET lease_expires_at = '2000-01-01T00:00:00Z' WHERE submission_id = ?",
            (claim["submission_id"],),
        )
    status = service.get_message_submission("alpha", session_id, "orphan")
    assert status["status"] == "outcome_unknown"
    assert status["error_code"] == "preparation_lease_expired"
    assert status["turn"] is None
    assert store.list_turns(session_id) == []


def test_expired_preparation_does_not_block_later_author_messages(tmp_path):
    service, store, session_id = _submission_service(tmp_path)
    first, _ = store.begin_submission(
        session_id, request_id="lost", request_hash=hashlib.sha256(b"lost").hexdigest(),
        worker_id="departed",
    )

    async def exercise():
        await service.start_message_submission("alpha", session_id, request_id="next", content="继续")
        task = service._submission_tasks[("alpha", session_id, "next")]
        for _ in range(100):
            if store.get_submission(session_id, "next")["status"] == "waiting_predecessor":
                break
            await asyncio.sleep(0.01)
        else:
            pytest.fail("the live predecessor was bypassed")
        with store._connect() as connection:
            connection.execute(
                "UPDATE agent_v2_submissions SET lease_expires_at = '2000-01-01T00:00:00Z' WHERE submission_id = ?",
                (first["submission_id"],),
            )
        await asyncio.wait_for(task, timeout=3)
        assert store.get_submission(session_id, "lost")["status"] == "outcome_unknown"
        assert store.get_submission(session_id, "next")["status"] == "queued"
        assert [t["request_id"] for t in store.list_turns(session_id)] == ["next"]

    asyncio.run(exercise())


def test_final_turn_and_submission_queue_transition_share_one_transaction(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="atomic submission")
    submission, _created = store.begin_submission(
        session["id"], request_id="atomic-request",
        request_hash=hashlib.sha256(b"atomic").hexdigest(), worker_id="worker-a",
    )

    def transcript_state():
        with store._connect() as connection:  # noqa: SLF001 - assert enqueue transaction rollback
            head = connection.execute(
                """SELECT transcript_head_revision, transcript_committed_sequence,
                          transcript_head_sha256 FROM agent_v2_sessions WHERE id = ?""",
                (session["id"],),
            ).fetchone()
            entries = connection.execute(
                "SELECT COUNT(*) FROM agent_v2_transcript_entries WHERE session_id = ?",
                (session["id"],),
            ).fetchone()[0]
            snapshots = connection.execute(
                "SELECT COUNT(*) FROM agent_v2_transcript_snapshots WHERE session_id = ?",
                (session["id"],),
            ).fetchone()[0]
        return tuple(head), entries, snapshots

    transcript_before = transcript_state()
    with store._connect() as connection:  # noqa: SLF001 - inject a final-transaction failure
        connection.execute(
            """CREATE TRIGGER fail_submission_enqueue
            BEFORE UPDATE OF status ON agent_v2_submissions
            WHEN NEW.status = 'queued'
            BEGIN SELECT RAISE(ABORT, 'injected submission enqueue failure'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected submission enqueue failure"):
        store.create_turn(
            session["id"], request_id="atomic-request", prompt="原始输入",
            submission_id=submission["submission_id"],
            submission_lease_token=submission["lease_token"],
        )

    assert store.find_turn_by_request(session["id"], "atomic-request") is None
    assert store.list_turns(session["id"]) == []
    assert store.get_submission(session["id"], "atomic-request")["status"] == "preparing"
    assert transcript_state() == transcript_before


@pytest.mark.parametrize("checkpoint", ["history", "deferred", "terminal"])
def test_durable_author_message_is_not_duplicated_in_attempt_checkpoints(tmp_path, checkpoint):
    store = _store(tmp_path)
    session = store.create_session(title=f"author transcript {checkpoint}")
    submission, _created = store.begin_submission(
        session["id"], request_id=f"author-{checkpoint}",
        request_hash=hashlib.sha256(checkpoint.encode()).hexdigest(), worker_id="worker-a",
    )
    turn = store.create_turn(
        session["id"], request_id=f"author-{checkpoint}", prompt="作者原文",
        submission_id=submission["submission_id"],
        submission_lease_token=submission["lease_token"],
    )
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-a")
    assert attempt is not None
    history = [
        {"role": "user", "content": "作者原文", "timestamp": 123},
        {"role": "assistant", "content": "模型回复"},
    ]

    if checkpoint == "history":
        store.save_attempt_history(attempt["id"], result_history=history)
    elif checkpoint == "deferred":
        store.persist_deferred_interaction(
            turn_id=turn["id"],
            attempt_id=attempt["id"],
            pending={
                "kind": "approval",
                "items": [{"tool_call_id": "approval-1", "tool_name": "write_file", "args": {}}],
            },
            result_history=history,
            worker_id="worker-a",
            lease_token=attempt["lease_token"],
        )
    else:
        store.finalize_terminal(
            attempt_id=attempt["id"],
            status="failed",
            result_history=history,
            worker_id="worker-a",
            lease_token=attempt["lease_token"],
        )

    archived = store.list_transcript_entries(session["id"])["entries"]
    turn_messages = [entry["message"] for entry in archived if entry["turn_id"] == turn["id"]]
    assert turn_messages == [
        {"role": "user", "content": "作者原文"},
        {"role": "assistant", "content": "模型回复"},
    ]


def test_final_enqueue_archives_author_entry_in_the_attempt_snapshot(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="atomic transcript submission")
    submission, _created = store.begin_submission(
        session["id"], request_id="transcript-request",
        request_hash=hashlib.sha256(b"transcript").hexdigest(), worker_id="worker-a",
    )

    turn = store.create_turn(
        session["id"], request_id="transcript-request", prompt="原始作者输入",
        submission_id=submission["submission_id"],
        submission_lease_token=submission["lease_token"],
    )

    with store._connect() as connection:
        session_head = connection.execute(
            """SELECT transcript_head_revision, transcript_committed_sequence,
                      transcript_head_sha256
            FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
            (session["id"], "alpha"),
        ).fetchone()
        entry = connection.execute(
            """SELECT entry_id, turn_id, attempt_id, role, payload_json
            FROM agent_v2_transcript_entries
            WHERE project_id = ? AND session_id = ? AND turn_id = ?""",
            ("alpha", session["id"], turn["id"]),
        ).fetchone()
        attempt = connection.execute(
            "SELECT id, transcript_snapshot_id FROM agent_v2_attempts WHERE id = ?",
            (turn["current_attempt_id"],),
        ).fetchone()
        snapshot = connection.execute(
            """SELECT head_revision, committed_sequence, head_sha256,
                      source_turn_id, source_attempt_id
            FROM agent_v2_transcript_snapshots
            WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
            ("alpha", session["id"], attempt["transcript_snapshot_id"] if attempt else None),
        ).fetchone()

    assert entry is not None
    assert entry["entry_id"] == f"turn:{turn['id']}:author"
    assert entry["turn_id"] == turn["id"]
    assert entry["attempt_id"] == turn["current_attempt_id"]
    assert entry["role"] == "user"
    assert json.loads(entry["payload_json"]) == {
        "role": "user", "content": "原始作者输入",
    }
    assert attempt is not None and attempt["transcript_snapshot_id"]
    assert snapshot is not None
    assert snapshot["source_turn_id"] == turn["id"]
    assert snapshot["source_attempt_id"] == turn["current_attempt_id"]
    assert snapshot["head_revision"] == session_head["transcript_head_revision"]
    assert snapshot["committed_sequence"] == session_head["transcript_committed_sequence"]
    assert snapshot["head_sha256"] == session_head["transcript_head_sha256"]


def test_cancel_and_explicit_retry_fence_the_previous_preparation_lease(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="retry submission")
    request_hash = hashlib.sha256(b"retryable").hexdigest()
    request_payload = {"content": "继续写", "context": {"scene": "chapter_generation"}}
    first, _created = store.begin_submission(
        session["id"], request_id="retry-request", request_hash=request_hash,
        request_payload=request_payload, worker_id="worker-a",
    )

    canceled = store.cancel_submission(session["id"], "retry-request")
    assert canceled["status"] == "canceled"
    retried, created = store.retry_submission(
        session["id"], "retry-request", worker_id="worker-b"
    )

    assert created is True
    assert retried["status"] == "preparing"
    assert retried["preparation_attempt"] == 2
    assert retried["lease_token"] != first["lease_token"]
    assert retried["request_payload"] == request_payload
    with pytest.raises(AgentConflict, match="lease"):
        store.finish_submission(
            first["submission_id"], lease_token=first["lease_token"], status="failed"
        )


def test_preparation_reserves_capacity_without_double_counting_its_queued_turn(tmp_path, monkeypatch):
    import backend.execution_admission as admission

    monkeypatch.setattr(admission, "MAX_QUEUED_RUNS_GLOBAL", 4)
    monkeypatch.setattr(admission, "MAX_QUEUED_RUNS_PER_PROJECT", 4)
    monkeypatch.setattr(admission, "MAX_QUEUED_RUNS_PER_SESSION", 1)
    store = _store(tmp_path)
    session = store.create_session(title="preparation capacity")
    request_hash = hashlib.sha256(b"capacity").hexdigest()
    first, _created = store.begin_submission(
        session["id"], request_id="capacity-1", request_hash=request_hash,
        worker_id="worker-a",
    )

    turn = store.create_turn(
        session["id"], request_id="capacity-1", prompt="准备后入队",
        submission_id=first["submission_id"],
        submission_lease_token=first["lease_token"],
    )

    assert store.get_submission(session["id"], "capacity-1")["status"] == "queued"
    assert store.get_submission(session["id"], "capacity-1")["turn_id"] == turn["id"]
    with pytest.raises(AdmissionError, match="session scope"):
        store.begin_submission(
            session["id"], request_id="capacity-2",
            request_hash=hashlib.sha256(b"capacity-2").hexdigest(), worker_id="worker-b",
        )


def test_submission_predecessor_blocks_until_prior_preparation_or_turn_is_terminal(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="submission fifo")
    first, _created = store.begin_submission(
        session["id"], request_id="fifo-1",
        request_hash=hashlib.sha256(b"fifo-1").hexdigest(), worker_id="worker-a",
    )
    second, _created = store.begin_submission(
        session["id"], request_id="fifo-2",
        request_hash=hashlib.sha256(b"fifo-2").hexdigest(), worker_id="worker-b",
    )

    predecessor = store.get_blocking_submission_predecessor(session["id"], "fifo-2")
    assert predecessor["submission_id"] == first["submission_id"]
    assert predecessor["status"] == "preparing"
    store.finish_submission(
        first["submission_id"], lease_token=first["lease_token"], status="failed",
        error_code="injected", error_message="已知失败",
    )
    assert store.get_blocking_submission_predecessor(session["id"], "fifo-2") is None
    store.finish_submission(
        second["submission_id"], lease_token=second["lease_token"], status="failed",
        error_code="injected", error_message="已知失败",
    )

    queued_first, _created = store.retry_submission(
        session["id"], "fifo-1", worker_id="worker-c",
    )
    first_turn = store.create_turn(
        session["id"], request_id="fifo-1", prompt="前一条消息",
        submission_id=queued_first["submission_id"],
        submission_lease_token=queued_first["lease_token"],
    )
    # Insert another request after the prior one has been retried/enqueued.
    third, _created = store.begin_submission(
        session["id"], request_id="fifo-3",
        request_hash=hashlib.sha256(b"fifo-3").hexdigest(), worker_id="worker-d",
    )
    predecessor = store.get_blocking_submission_predecessor(session["id"], "fifo-3")
    assert predecessor["submission_id"] == queued_first["submission_id"]
    assert predecessor["turn_id"] == first_turn["id"]
    assert predecessor["turn_status"] == "queued"

    with store._connect() as connection:  # noqa: SLF001 - mark the predecessor terminal deterministically
        connection.execute(
            "UPDATE agent_v2_turns SET status = 'completed' WHERE id = ? AND project_id = ?",
            (first_turn["id"], "alpha"),
        )
    assert store.get_blocking_submission_predecessor(session["id"], "fifo-3") is None

    for terminal_status in ("outcome_unknown", "expired"):
        with store._connect() as connection:  # noqa: SLF001 - terminal turns must not permanently block follow-up submissions
            connection.execute(
                "UPDATE agent_v2_turns SET status = ? WHERE id = ? AND project_id = ?",
                (terminal_status, first_turn["id"], "alpha"),
            )
        assert store.get_blocking_submission_predecessor(session["id"], "fifo-3") is None

    other_session = store.create_session(title="independent submission fifo")
    independent, _created = store.begin_submission(
        other_session["id"], request_id="fifo-independent",
        request_hash=hashlib.sha256(b"fifo-independent").hexdigest(), worker_id="worker-e",
    )
    assert independent["submission_id"]
    assert store.get_blocking_submission_predecessor(other_session["id"], "fifo-independent") is None


def test_expired_preparation_is_marked_outcome_unknown_without_automatic_retry(tmp_path):
    store = _store(tmp_path)
    session = store.create_session(title="orphaned preparation")
    submission, _created = store.begin_submission(
        session["id"], request_id="orphaned", request_hash=hashlib.sha256(b"orphaned").hexdigest(),
        worker_id="worker-a",
    )
    with store._connect() as connection:  # noqa: SLF001 - expire the lease deterministically
        connection.execute(
            "UPDATE agent_v2_submissions SET lease_expires_at = '2000-01-01T00:00:00Z' WHERE submission_id = ?",
            (submission["submission_id"],),
        )

    recovered = store.recover_incomplete_submissions()

    assert recovered == 1
    status = store.get_submission(session["id"], "orphaned")
    assert status["status"] == "outcome_unknown"
    assert status["turn_id"] is None
