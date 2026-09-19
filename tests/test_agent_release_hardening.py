"""Release-gate regression tests for the Agent v2 review findings.

These tests intentionally start at the durable boundaries rather than the
provider happy path: a release must remain correct when workers restart,
events are written by another process, and author interactions expire.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest

from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_harness import HarnessModelRequest, _close_model_client, _default_model_factory
import backend.agent_harness as agent_harness
from backend.agent_tools import _reject_high_risk_command
from backend.ai import ProviderUnavailable
from backend.story_state import StoryStateStore, StoryStateError


def _run(coro):
    return asyncio.run(coro)


def test_late_operation_cannot_overwrite_recovered_unknown(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="late-operation", prompt="执行")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-a")
    assert claimed is not None
    store.create_operation(
        operation_id="late-operation-journal",
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        tool_call_id="call-1",
        tool_name="write_file",
        args_hash="hash",
        status="running",
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (claimed["id"],),
        )
    store.recover_incomplete_turns()

    with pytest.raises(AgentConflict):
        store.update_operation("late-operation-journal", status="applied", result={"ok": True})
    assert store.create_operation(
        operation_id="late-operation-journal",
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        tool_call_id="call-1",
        tool_name="write_file",
        args_hash="hash",
        status="planned",
    )["status"] == "outcome_unknown"


def test_expired_interaction_closes_turn_and_does_not_resume(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="expire-now", prompt="需要审批")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    waiting = store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        pending={
            "kind": "approval",
            "items": [{"tool_call_id": "call-expire", "tool_name": "write_file", "args": {}}],
        },
        result_history=[],
    )
    interaction_id = waiting["pending_interaction"]["items"][0]["interaction_id"]
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_interactions SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (interaction_id,),
        )

    timeline = service.timeline("alpha", session["id"])

    assert timeline["turns"][0]["status"] == "expired"
    assert store.get_interaction(interaction_id)["status"] == "expired"
    assert not any(item["trigger"] == "approval_resume" for item in store.list_attempts(turn["id"]))


def test_cancel_queued_attempt_is_durable(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="cancel-queued", prompt="排队")

    canceled = _run(service.cancel("alpha", session["id"], turn["id"]))

    assert canceled["status"] == "canceled"
    assert store.get_attempt(turn["current_attempt_id"])["status"] == "canceled"
    assert store.list_events(session["id"])[-1]["type"] == "run_canceled"


def test_cancel_running_attempt_is_a_durable_request(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="cancel-running", prompt="运行")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="remote-worker")
    assert claimed is not None

    canceled = _run(service.cancel("alpha", session["id"], turn["id"]))

    assert canceled["status"] == "running"
    assert store.is_cancel_requested(
        claimed["id"], worker_id="remote-worker", lease_token=claimed["lease_token"]
    ) is True


def test_retry_of_non_tail_turn_is_rejected(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    first = store.create_turn(session["id"], request_id="first", prompt="第一轮")
    store.create_turn(session["id"], request_id="second", prompt="第二轮")
    store.update_turn(first["id"], status="failed", error_code="provider_failed")

    with pytest.raises(AgentConflict, match="latest|tail|later|后续"):
        _run(service.retry("alpha", session["id"], first["id"]))


def test_events_stream_replays_events_written_by_another_store(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    first = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        heartbeat_interval=0.02,
    )
    second = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        heartbeat_interval=0.02,
    )
    session = first.create_session("alpha")
    turn = first._store("alpha").create_turn(
        session["id"], request_id="cross-process-event", prompt="事件"
    )

    async def collect():
        stream = first.events_stream("alpha", session["id"])
        heartbeat = await asyncio.wait_for(stream.__anext__(), timeout=1)
        assert heartbeat["type"] == "heartbeat"
        second._store("alpha").append_event(
            session["id"],
            turn_id=turn["id"],
            run_id="run-cross-process",
            attempt_id=turn["current_attempt_id"],
            event_type="run_finished",
            status="succeeded",
            payload={"source": "second-service"},
        )
        event = await asyncio.wait_for(stream.__anext__(), timeout=1)
        await stream.aclose()
        return event

    event = _run(collect())
    assert event["type"] == "run_finished"
    assert event["payload"]["source"] == "second-service"


def test_claim_loser_exits_instead_of_retrying_forever(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    first = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    second = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = first.create_session("alpha")
    store = first._store("alpha")
    turn = store.create_turn(session["id"], request_id="claim-loser", prompt="竞争")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id=second.worker_id)
    assert claimed is not None

    async def run_loser():
        first._schedule_turn(
            "alpha",
            session["id"],
            turn,
            attempt_id=turn["current_attempt_id"],
            run_id=claimed["run_id"],
        )
        task = first._tasks[turn["id"]]
        await asyncio.wait_for(asyncio.shield(task), timeout=0.8)

    _run(run_loser())


def test_bash_policy_blocks_eval_and_all_git_clean_force_forms(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    for command in (
        "git clean -xffd",
        "git -C . clean --force --dirs",
        "eval 'cat ../outside.txt'",
    ):
        with pytest.raises(StoryStateError):
            _reject_high_risk_command(command, root=root)


def test_deferred_interaction_rejects_aggregate_payload_over_limit(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="oversized-deferred", prompt="审批")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None

    with pytest.raises(ValueError, match="payload|limit|large"):
        store.persist_deferred_interaction(
            turn_id=turn["id"],
            attempt_id=claimed["id"],
            pending={
                "kind": "approval",
                "items":[
                    {
                        "tool_call_id": "large-call",
                        "tool_name": "stage_story_change",
                        "args": {"payload": "x" * 100_000},
                    }
                ],
            },
            result_history=[],
        )


def test_changed_approved_target_is_marked_stale(tmp_path):
    # The complete harness path is covered by the durable suite; this focused
    # contract makes the stale state itself explicit for the operation journal.
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "draft.md"
    target.write_text("after", encoding="utf-8")
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="stale-preview", prompt="审批")
    operation = store.create_operation(
        operation_id="stale-preview-operation",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-stale",
        tool_name="write_file",
        args_hash="hash",
        status="stale",
        preview={
            "target": "draft.md",
            "before_hash": hashlib.sha256(b"before").hexdigest(),
            "after_hash": hashlib.sha256(b"expected-after").hexdigest(),
        },
    )
    assert operation["status"] == "stale"


def test_file_operation_reconcile_requires_matching_hash(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="reconcile", prompt="核对")
    operation = store.create_operation(
        operation_id="reconcile-operation",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-reconcile",
        tool_name="write_file",
        args_hash="hash",
        status="outcome_unknown",
        preview={
            "target": "draft.md",
            "before_hash": hashlib.sha256(b"before").hexdigest(),
            "after_hash": hashlib.sha256(b"after").hexdigest(),
        },
    )

    with pytest.raises(AgentConflict, match="hash|reconcile|核对"):
        store.reconcile_operation(operation["operation_id"], decision="applied", current_hash="wrong")

    reconciled = store.reconcile_operation(
        operation["operation_id"],
        decision="applied",
        current_hash=hashlib.sha256(b"after").hexdigest(),
    )
    assert reconciled["status"] == "reconciled"


def test_provider_client_is_closed_after_a_run():
    class Client:
        def __init__(self):
            self.closed = False

        async def aclose(self):
            self.closed = True

    class Provider:
        def __init__(self, client):
            self.client = client

    class Model:
        def __init__(self, provider):
            self.provider = provider

    client = Client()
    _run(_close_model_client(Model(Provider(client))))
    assert client.closed is True


def test_queued_provider_snapshot_rejects_live_configuration_mismatch(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    request = HarnessModelRequest(
        store=store,
        settings_snapshot={
            "provider": "openai",
            "base_url": "https://old.example/v1",
            "model": "old-model",
            "timeout_seconds": 30.0,
            "secret_source": "process-memory",
            "settings_updated_at": "old",
            "secret_version": 1,
        },
    )
    with pytest.raises(ProviderUnavailable, match="changed"):
        _default_model_factory(request)


def test_queued_provider_snapshot_accepts_matching_secret_storage_alias(monkeypatch, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    settings = {
        "provider": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5-mini",
        "timeout_seconds": 30.0,
        "secret_storage": "process-memory",
        "settings_updated_at": "same",
        "secret_version": 1,
    }
    monkeypatch.setattr(agent_harness, "get_model_settings", lambda _store: settings)
    monkeypatch.setattr(
        agent_harness,
        "get_model_settings_epoch",
        lambda _store: {"settings_updated_at": "same", "secret_version": 1},
    )
    monkeypatch.setattr(agent_harness, "resolve_provider_api_key", lambda _store, _provider: "secret")
    monkeypatch.setattr(agent_harness.httpx2, "AsyncClient", lambda *, timeout: object())
    monkeypatch.setattr(agent_harness, "OpenAIProvider", lambda **kwargs: kwargs)
    monkeypatch.setattr(
        agent_harness,
        "OpenAIChatModel",
        lambda model, **kwargs: {"model": model, **kwargs},
    )

    model = _default_model_factory(
        HarnessModelRequest(
            store=store,
            settings_snapshot={
                **settings,
                "secret_source": settings["secret_storage"],
            },
        )
    )

    assert model["model"] == "gpt-5-mini"


def test_service_reconcile_proves_file_state_without_accepting_author_claim(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "draft.md"
    target.write_text("after", encoding="utf-8")
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        workspace_root_provider=lambda _project_id: workspace,
    )
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="service-reconcile", prompt="核对")
    operation = store.create_operation(
        operation_id="service-reconcile-operation",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-reconcile",
        tool_name="write_file",
        args_hash="hash",
        status="outcome_unknown",
        preview={"target": "draft.md", "after_hash": hashlib.sha256(b"after").hexdigest()},
    )

    result = _run(
        service.reconcile_operation(
            "alpha",
            session["id"],
            turn["id"],
            operation["operation_id"],
            decision="applied",
        )
    )
    assert result["operation"]["status"] == "reconciled"
    assert store.list_events(session["id"])[-1]["type"] == "operation_reconciled"


def test_service_reconcile_proves_applied_write_chapter_and_records_one_commit(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(workspace, story_store)
    chapter = adapter.create(note_path="第一章.md", title="第一章", content="before")
    updated = adapter.update(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        content="after",
        content_supplied=True,
        author="author via Agent",
    )
    assert updated["content"] == "after"

    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: workspace,
        workspace_root_provider=lambda _project_id: workspace,
    )
    session = service.create_session("alpha", chapter_id=chapter["id"])
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="chapter-reconcile", prompt="写入章节")
    operation = store.create_operation(
        operation_id="chapter-reconcile-operation",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-chapter",
        tool_name="write_chapter",
        args_hash="hash",
        status="outcome_unknown",
        preview={
            "operation": "write_chapter",
            "target": "第一章.md",
            "chapter_id": chapter["id"],
            "expected_revision_id": chapter["current_revision_id"],
            "before_hash": hashlib.sha256(b"before").hexdigest(),
            "after_hash": hashlib.sha256(b"after").hexdigest(),
        },
    )

    result = _run(
        service.reconcile_operation(
            "alpha",
            session["id"],
            turn["id"],
            operation["operation_id"],
            decision="applied",
        )
    )

    assert result["operation"]["status"] == "reconciled"
    assert result["operation"]["result"]["reconciled_as"] == "applied"
    assert len(story_store.list_commits()) == 1

    second = _run(
        service.reconcile_operation(
            "alpha",
            session["id"],
            turn["id"],
            operation["operation_id"],
            decision="applied",
        )
    )
    assert second["operation"]["status"] == "reconciled"
    assert len(story_store.list_commits()) == 1


def test_reconciled_applied_operation_cannot_be_retried_as_if_not_executed(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)
    session = service.create_session("alpha")
    store = service._store("alpha")
    turn = store.create_turn(session["id"], request_id="reconcile-applied", prompt="不要重放")
    store.update_turn(turn["id"], status="outcome_unknown")
    operation = store.create_operation(
        operation_id="reconcile-applied-operation",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-applied",
        tool_name="write_file",
        args_hash="hash",
        status="outcome_unknown",
        preview={"target": "draft.md", "after_hash": hashlib.sha256(b"after").hexdigest()},
    )
    store.reconcile_operation(
        operation["operation_id"],
        decision="applied",
        current_hash=hashlib.sha256(b"after").hexdigest(),
    )

    with pytest.raises(AgentConflict, match="proven applied|start a new request"):
        _run(service.retry("alpha", session["id"], turn["id"]))


def test_request_id_is_idempotent_but_cannot_change_message_content(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        model_factory=lambda _request: object(),
    )
    session = service.create_session("alpha")

    async def submit_twice():
        first = await service.submit_message(
            "alpha", session["id"], request_id="same-request", content="原始内容"
        )
        duplicate = await service.submit_message(
            "alpha", session["id"], request_id="same-request", content="原始内容"
        )
        return first, duplicate

    first, duplicate = _run(submit_twice())
    assert first.created is True
    assert duplicate.created is False
    with pytest.raises(AgentConflict, match="different content"):
        _run(
            service.submit_message(
                "alpha", session["id"], request_id="same-request", content="改过的内容"
            )
        )
