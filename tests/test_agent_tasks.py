"""N02: durable task/item identity, session links, idempotency, and project scope."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from conftest import submitted_turn, wait_for_submitted_turn
from backend import main
from backend.agent_store import AGENT_SCHEMA_VERSION, AgentStore
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_state import StoryStateError, StoryStateStore


def _drop_post_v8_agent_schema(connection) -> None:
    """Make a current fixture match the historical schema version under test."""

    connection.execute("DROP TABLE IF EXISTS agent_v2_event_snapshots")
    connection.execute("DROP TABLE IF EXISTS agent_v2_event_state")
    connection.execute("DROP TABLE IF EXISTS agent_v2_context_compression_revisions")
    connection.execute("DROP TABLE IF EXISTS agent_v2_submissions")
    connection.execute("DROP TABLE IF EXISTS agent_v2_context_checkpoints")
    connection.execute("DROP TABLE IF EXISTS agent_v2_context_compressions")
    connection.execute("DROP TABLE IF EXISTS agent_v2_context_preparations")
    # v13/v14 tables must be dropped too: a current fixture rewound to an older
    # version number would otherwise look "partially upgraded" to the preflight
    # guard and the migration chain under test would never run.
    connection.execute("DROP TABLE IF EXISTS agent_v2_answer_feedback")
    connection.execute("DROP TABLE IF EXISTS agent_v2_author_confirmations")
    connection.execute("DROP TABLE IF EXISTS agent_v2_transcript_chunks")
    connection.execute("DROP TABLE IF EXISTS agent_v2_transcript_snapshots")
    connection.execute("DROP TABLE IF EXISTS agent_v2_transcript_entries")
    connection.execute("DROP TABLE IF EXISTS agent_v2_chapter_draft_segments")
    connection.execute("DROP TABLE IF EXISTS agent_v2_chapter_drafts")
    connection.execute("DROP TABLE IF EXISTS agent_v2_history_search_fts")
    connection.execute("DROP TABLE IF EXISTS agent_v2_history_terms")
    connection.execute("DROP TABLE IF EXISTS agent_v2_history_messages")
    connection.execute("DROP TABLE IF EXISTS agent_v2_history_index_state")
    # v23 才有的表：回退版本号的夹具也要把它拿掉，否则 preflight 看到的是
    # 「版本说 2/15/20、却带着 v23 的表」这种自相矛盾的输入，被测的迁移链根本跑不到。
    connection.execute("DROP TABLE IF EXISTS agent_v2_child_runs")
    connection.execute("DROP TABLE IF EXISTS agent_v2_session_summaries")
    connection.execute("DROP INDEX IF EXISTS idx_agent_v2_sessions_project_id")


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


def _project(client, project_id: str) -> None:
    response = client.post(
        "/api/story/projects",
        json={"project_id": project_id, "name": project_id.title()},
    )
    assert response.status_code == 200


def _create_task(client, *, project_id="alpha", request_id="task-request-1", items=None):
    _project(client, project_id)
    return client.post(
        f"/api/agent/tasks?project_id={project_id}",
        json={
            "request_id": request_id,
            "title": "多目标续写",
            "items": items
            or [
                {
                    "target_kind": "chapter",
                    "target_id": "chapter-a1",
                    "base_version": "revision-a1-v4",
                    "label": "第一章",
                },
                {
                    "target_kind": "chapter",
                    "target_id": "chapter-a2",
                    "base_version": "revision-a2-v2",
                    "label": "第一章",
                },
                {
                    "target_kind": "document",
                    "target_id": "document-a1",
                    "base_version": "sha256:abc123",
                    "label": "人物关系",
                },
            ],
        },
    )


def _create_task_with_real_chapter(client, tmp_path, *, request_id="resume-task"):
    _project(client, "alpha")
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = story_store.create_chapter(
        note_path="chapters/resume-target.md",
        title="恢复目标",
        content_hash="initial-body",
        content_length=14,
    )
    response = client.post(
        "/api/agent/tasks?project_id=alpha",
        json={
            "request_id": request_id,
            "title": "恢复安全边界",
            "items": [
                {
                    "target_kind": "chapter",
                    "target_id": chapter["id"],
                    "base_version": chapter["current_revision_id"],
                    "label": chapter["title"],
                }
            ],
        },
    )
    assert response.status_code == 201
    return story_store, response.json()["task"], chapter


def _create_session(client, *, project_id="alpha", title="会话", authorization_mode="ask"):
    response = client.post(
        f"/api/agent/sessions?project_id={project_id}",
        json={"title": title, "authorization_mode": authorization_mode},
    )
    assert response.status_code == 200
    return response.json()


def _linked_source_turn(client, tmp_path, task, *, title="来源会话"):
    session = _create_session(client, title=title)
    linked = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": f"link-{session['id']}", "session_id": session["id"]},
    )
    assert linked.status_code == 201
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    turn = store.create_turn(
        session["id"], request_id=f"source-{session['id']}", prompt="合成来源 prompt"
    )
    with store._connect() as connection:
        connection.execute(
            """UPDATE agent_v2_turns
            SET status = 'succeeded', assistant_text = '来源文本第一版', version = version + 1
            WHERE project_id = 'alpha' AND id = ?""",
            (turn["id"],),
        )
    return session, store, store.get_turn(turn["id"])


def test_three_task_items_keep_stable_ids_order_and_idempotent_create(client):
    created = _create_task(client)

    assert created.status_code == 201
    task = created.json()["task"]
    assert task["title"] == "多目标续写"
    assert task["control_version"] == 1
    assert [item["ordinal"] for item in task["items"]] == [0, 1, 2]
    assert [item["target_id"] for item in task["items"]] == [
        "chapter-a1",
        "chapter-a2",
        "document-a1",
    ]
    assert [item["label"] for item in task["items"][:2]] == ["第一章", "第一章"]
    item_ids = [item["item_id"] for item in task["items"]]
    assert len(set(item_ids)) == 3

    repeated = client.post(
        "/api/agent/tasks?project_id=alpha",
        json={
            "request_id": "task-request-1",
            "title": "多目标续写",
            "items": [
                {
                    "target_kind": "chapter",
                    "target_id": "chapter-a1",
                    "base_version": "revision-a1-v4",
                    "label": "第一章",
                },
                {
                    "target_kind": "chapter",
                    "target_id": "chapter-a2",
                    "base_version": "revision-a2-v2",
                    "label": "第一章",
                },
                {
                    "target_kind": "document",
                    "target_id": "document-a1",
                    "base_version": "sha256:abc123",
                    "label": "人物关系",
                },
            ],
        },
    )
    assert repeated.status_code == 200
    assert repeated.json()["task"]["task_id"] == task["task_id"]
    assert [item["item_id"] for item in repeated.json()["task"]["items"]] == item_ids

    fetched = client.get(f"/api/agent/tasks/{task['task_id']}?project_id=alpha")
    assert fetched.status_code == 200
    assert [item["item_id"] for item in fetched.json()["task"]["items"]] == item_ids


def test_task_batch_binds_selected_item_to_existing_turn_and_attempt(client, tmp_path):
    created = _create_task(client)
    assert created.status_code == 201
    task = created.json()["task"]
    session = _create_session(client)
    linked = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "batch-session-link", "session_id": session["id"]},
    )
    assert linked.status_code == 201

    response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={
            "request_id": "batch-request-1",
            "item_ids": [item["item_id"] for item in task["items"]],
        },
    )
    assert response.status_code == 201
    batch = response.json()["batch"]
    assert batch["status"] == "planned"
    assert [item["ordinal"] for item in batch["items"]] == [0, 1, 2]
    assert [item["item_id"] for item in batch["items"]] == [
        item["item_id"] for item in task["items"]
    ]

    request = {
        "request_id": "batch-turn-request-1",
        "content": "为第一项目标准备可审阅草稿。",
        "task_id": task["task_id"],
        "batch_id": batch["batch_id"],
        "item_id": task["items"][0]["item_id"],
    }
    submitted = client.post(
        f"/api/agent/sessions/{session['id']}/messages?project_id=alpha",
        json=request,
    )
    assert submitted.status_code == 202
    # 2026-12-02：提交是异步准备，202 里 `turn` 可以是 null；按产品节奏等它落地。
    turn = wait_for_submitted_turn(
        client, session["id"], "batch-turn-request-1", project_id="alpha"
    )

    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    stored_batch = store.get_task_batch(task["task_id"], batch["batch_id"])
    assert stored_batch is not None
    bound_item = stored_batch["items"][0]
    stored_turn = store.get_turn(turn["id"])
    assert stored_turn is not None
    assert bound_item["turn_id"] == turn["id"]
    assert bound_item["attempt_id"] == stored_turn["current_attempt_id"]
    assert bound_item["run_id"] == store.get_attempt(stored_turn["current_attempt_id"])["run_id"]
    assert [item["turn_id"] for item in stored_batch["items"]] == [turn["id"], None, None]

    repeated = client.post(
        f"/api/agent/sessions/{session['id']}/messages?project_id=alpha",
        json=request,
    )
    assert repeated.status_code == 200
    assert submitted_turn(repeated)["id"] == turn["id"]
    refreshed = store.get_task_batch(task["task_id"], batch["batch_id"])
    assert refreshed is not None
    assert [item["turn_id"] for item in refreshed["items"]] == [turn["id"], None, None]


def test_task_batch_binding_enforces_scope_and_request_idempotency(client, tmp_path):
    created = _create_task(client)
    task = created.json()["task"]
    session = _create_session(client, title="")
    item_ids = [item["item_id"] for item in task["items"]]
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "scope-batch", "item_ids": item_ids},
    )
    assert batch_response.status_code == 201
    batch = batch_response.json()["batch"]

    partial_binding = client.post(
        f"/api/agent/sessions/{session['id']}/messages?project_id=alpha",
        json={"request_id": "partial-batch-binding", "content": "合成 prompt", "task_id": task["task_id"]},
    )
    assert partial_binding.status_code == 400

    request = {
        "request_id": "scope-turn",
        "content": "合成 prompt",
        "task_id": task["task_id"],
        "batch_id": batch["batch_id"],
        "item_id": item_ids[0],
    }
    unlinked = client.post(
        f"/api/agent/sessions/{session['id']}/messages?project_id=alpha", json=request
    )
    assert unlinked.status_code == 409
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    assert store.find_turn_by_request(session["id"], "scope-turn") is None
    assert store.get_session(session["id"])["title"] == ""

    linked = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "scope-session-link", "session_id": session["id"]},
    )
    assert linked.status_code == 201
    submitted = client.post(
        f"/api/agent/sessions/{session['id']}/messages?project_id=alpha", json=request
    )
    assert submitted.status_code == 202
    turn_id = wait_for_submitted_turn(
        client, session["id"], request["request_id"], project_id="alpha"
    )["id"]

    second_batch = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "scope-batch-2", "item_ids": [item_ids[1]]},
    )
    assert second_batch.status_code == 201
    changed_binding = {
        **request,
        "batch_id": second_batch.json()["batch"]["batch_id"],
        "item_id": item_ids[1],
    }
    conflict = client.post(
        f"/api/agent/sessions/{session['id']}/messages?project_id=alpha", json=changed_binding
    )
    assert conflict.status_code == 409
    repeated_batch = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "scope-batch", "item_ids": item_ids},
    )
    assert repeated_batch.status_code == 200
    assert repeated_batch.json()["batch"]["batch_id"] == batch["batch_id"]
    assert store.find_turn_by_request(session["id"], "scope-turn")["id"] == turn_id

    beta_task = _create_task(client, project_id="beta", request_id="beta-batch-task").json()["task"]
    foreign_batch = client.get(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}?project_id=beta"
    )
    foreign_pause = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=beta",
        json={"request_id": "foreign-pause", "expected_control_version": 2},
    )
    foreign_item_batch = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "foreign-batch-item", "item_ids": [beta_task["items"][0]["item_id"]]},
    )
    assert foreign_batch.status_code == 404
    assert foreign_pause.status_code == 404
    assert foreign_item_batch.status_code == 404


def test_pause_requested_survives_store_reopen_and_blocks_queued_attempt_claim(client, tmp_path):
    created = _create_task(client)
    task = created.json()["task"]
    item_id = task["items"][0]["item_id"]
    session = _create_session(client)
    linked = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "pause-session-link", "session_id": session["id"]},
    )
    assert linked.status_code == 201
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "pause-batch", "item_ids": [item_id]},
    )
    assert batch_response.status_code == 201
    batch = batch_response.json()["batch"]

    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    turn = store.create_turn(
        session["id"],
        request_id="pause-turn",
        prompt="合成暂停请求",
        task_id=task["task_id"],
        batch_id=batch["batch_id"],
        item_id=item_id,
    )
    attempt_id = turn["current_attempt_id"]
    request = {"request_id": "pause-request-1", "expected_control_version": 2}
    pause_url = (
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha"
    )
    paused = client.post(pause_url, json=request)
    assert paused.status_code == 200
    assert paused.json()["batch"]["status"] == "paused"
    assert paused.json()["batch"]["control_version"] == 3

    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    durable = reopened.get_task_batch(task["task_id"], batch["batch_id"])
    assert durable is not None
    assert durable["status"] == "paused"
    assert durable["control_version"] == 3
    assert reopened.claim_attempt(attempt_id, worker_id="after-pause") is None
    assert reopened.get_attempt(attempt_id)["status"] == "queued"
    assert reopened.get_turn(turn["id"])["status"] == "queued"

    from backend.agent_service import AgentService

    service = AgentService(
        lambda _project_id: StoryStateStore(tmp_path, project_id="alpha"),
        lambda _project_id: tmp_path,
    )

    async def restart_service():
        await service.start(project_ids=["alpha"])
        await asyncio.sleep(0.05)
        assert not service._task_host.tasks
        await service.shutdown(grace_seconds=0)

    asyncio.run(restart_service())
    after_restart = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    assert after_restart.get_attempt(attempt_id)["status"] == "queued"
    assert after_restart.get_turn(turn["id"])["status"] == "queued"

    repeated = client.post(pause_url, json=request)
    assert repeated.status_code == 200
    assert repeated.json()["batch"]["control_version"] == 3
    changed_payload = client.post(
        pause_url,
        json={"request_id": "pause-request-1", "expected_control_version": 3},
    )
    stale_cas = client.post(
        pause_url,
        json={"request_id": "pause-request-stale", "expected_control_version": 2},
    )
    assert changed_payload.status_code == stale_cas.status_code == 409
    assert reopened.get_task_batch(task["task_id"], batch["batch_id"])["control_version"] == 3


def test_pause_request_leaves_waiting_user_approval_pending(client, tmp_path):
    created = _create_task(client)
    task = created.json()["task"]
    item_id = task["items"][0]["item_id"]
    session = _create_session(client)
    linked = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "approval-pause-link", "session_id": session["id"]},
    )
    assert linked.status_code == 201
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "approval-pause-batch", "item_ids": [item_id]},
    )
    assert batch_response.status_code == 201
    batch = batch_response.json()["batch"]

    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    turn = store.create_turn(
        session["id"],
        request_id="approval-pause-turn",
        prompt="等待作者确认",
        task_id=task["task_id"],
        batch_id=batch["batch_id"],
        item_id=item_id,
    )
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="approval-worker")
    assert attempt is not None
    store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        pending={
            "batch_id": "agent_interaction_batch_fixture",
            "kind": "approval",
            "items": [
                {
                    "tool_call_id": "approval-call",
                    "tool_name": "write_file",
                    "args": {"path": "draft.md", "content": "合成内容"},
                    "preview": {"summary": "review only"},
                }
            ],
        },
        result_history=[],
        worker_id="approval-worker",
        lease_token=attempt["lease_token"],
    )

    pause_url = (
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha"
    )
    paused = client.post(
        pause_url,
        json={"request_id": "approval-pause-request", "expected_control_version": 2},
    )
    assert paused.status_code == 200
    assert paused.json()["batch"]["status"] == "paused"
    interactions = store.list_interactions(turn["id"])
    assert [interaction["status"] for interaction in interactions] == ["pending"]
    assert store.get_attempt(attempt["id"])["status"] == "waiting_user"
    assert store.get_turn(turn["id"])["status"] == "waiting_user"


def test_idle_batch_pause_is_confirmed_paused(client):
    task = _create_task(client).json()["task"]
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "idle-pause-batch", "item_ids": [item["item_id"] for item in task["items"]]},
    )
    assert batch_response.status_code == 201
    batch = batch_response.json()["batch"]

    paused = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha",
        json={"request_id": "idle-pause-request", "expected_control_version": 1},
    )

    assert paused.status_code == 200
    assert paused.json()["batch"]["status"] == "paused"
    assert paused.json()["batch"]["control_version"] == 2


def test_running_batch_pause_waits_for_attempt_boundary(client, tmp_path):
    task = _create_task(client).json()["task"]
    session = _create_session(client)
    assert client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "boundary-link", "session_id": session["id"]},
    ).status_code == 201
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "boundary-batch", "item_ids": [task["items"][0]["item_id"]]},
    )
    batch = batch_response.json()["batch"]
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    turn = store.create_turn(
        session["id"],
        request_id="boundary-turn",
        prompt="合成在途 item",
        task_id=task["task_id"],
        batch_id=batch["batch_id"],
        item_id=task["items"][0]["item_id"],
    )
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="boundary-worker")
    assert attempt is not None
    store.create_operation(
        operation_id="boundary-operation",
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        tool_call_id="boundary-call",
        tool_name="write_file",
        args_hash="boundary-args",
        status="running",
    )

    pause_url = f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha"
    requested = client.post(
        pause_url,
        json={"request_id": "boundary-pause", "expected_control_version": 2},
    )
    assert requested.json()["batch"]["status"] == "pause_requested"
    assert store.get_attempt(attempt["id"])["status"] == "running"
    assert store.settle_task_batch_pause(batch["batch_id"])["status"] == "pause_requested"

    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_operations SET status = 'failed' "
            "WHERE project_id = 'alpha' AND operation_id = 'boundary-operation'"
        )

    store.finalize_terminal(
        attempt_id=attempt["id"],
        status="failed",
        error_code="synthetic_failure",
        error_message="synthetic failure",
        worker_id="boundary-worker",
        lease_token=attempt["lease_token"],
        run_id=attempt["run_id"],
    )
    settled = store.settle_task_batch_pause(batch["batch_id"])

    assert settled["status"] == "paused"


def test_unknown_operation_outcome_keeps_batch_from_resuming(client, tmp_path):
    task = _create_task(client).json()["task"]
    session = _create_session(client)
    assert client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "unknown-link", "session_id": session["id"]},
    ).status_code == 201
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "unknown-batch", "item_ids": [task["items"][0]["item_id"]]},
    )
    batch = batch_response.json()["batch"]
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    turn = store.create_turn(
        session["id"],
        request_id="unknown-turn",
        prompt="合成 unknown 操作",
        task_id=task["task_id"],
        batch_id=batch["batch_id"],
        item_id=task["items"][0]["item_id"],
    )
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="unknown-worker")
    assert attempt is not None
    store.create_operation(
        operation_id="unknown-operation",
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        tool_call_id="unknown-call",
        tool_name="write_file",
        args_hash="unknown-args",
        status="outcome_unknown",
    )
    paused = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha",
        json={"request_id": "unknown-pause", "expected_control_version": 2},
    )
    assert paused.json()["batch"]["status"] == "outcome_unknown"

    resume = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/resume?project_id=alpha",
        json={"request_id": "unknown-resume", "expected_control_version": 3},
    )

    assert resume.status_code == 409
    assert store.get_task_batch(task["task_id"], batch["batch_id"])["status"] == "outcome_unknown"


def test_task_batch_claims_wait_for_earlier_items_to_complete(client, tmp_path):
    task = _create_task(client).json()["task"]
    sessions = [_create_session(client, title=f"序列会话 {index}") for index in range(2)]
    for index, session in enumerate(sessions):
        linked = client.post(
            f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
            json={"request_id": f"serial-link-{index}", "session_id": session["id"]},
        )
        assert linked.status_code == 201
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={
            "request_id": "serial-batch",
            "item_ids": [task["items"][0]["item_id"], task["items"][1]["item_id"]],
        },
    )
    assert batch_response.status_code == 201
    batch = batch_response.json()["batch"]
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    turns = [
        store.create_turn(
            session["id"],
            request_id=f"serial-turn-{index}",
            prompt=f"合成 item {index}",
            task_id=task["task_id"],
            batch_id=batch["batch_id"],
            item_id=task["items"][index]["item_id"],
        )
        for index, session in enumerate(sessions)
    ]

    assert store.claim_attempt(turns[1]["current_attempt_id"], worker_id="later-item") is None
    first = store.claim_attempt(turns[0]["current_attempt_id"], worker_id="first-item")
    assert first is not None
    assert store.claim_attempt(turns[1]["current_attempt_id"], worker_id="later-item") is None

    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET status = 'succeeded', completed_at = 'done' "
            "WHERE project_id = 'alpha' AND id = ?",
            (first["id"],),
        )
        connection.execute(
            "UPDATE agent_v2_turns SET status = 'succeeded' WHERE project_id = 'alpha' AND id = ?",
            (turns[0]["id"],),
        )

    second = store.claim_attempt(turns[1]["current_attempt_id"], worker_id="later-item")
    assert second is not None


def test_resume_task_batch_route_is_idempotent_and_uses_control_cas(client, tmp_path):
    _story_store, task, _chapter = _create_task_with_real_chapter(client, tmp_path)
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "resume-batch", "item_ids": [task["items"][0]["item_id"]]},
    )
    assert batch_response.status_code == 201
    batch = batch_response.json()["batch"]
    paused = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha",
        json={"request_id": "resume-pause", "expected_control_version": 1},
    )
    assert paused.status_code == 200
    assert paused.json()["batch"]["status"] == "paused"

    resume_url = f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/resume?project_id=alpha"
    request = {"request_id": "resume-control", "expected_control_version": 2}
    resumed = client.post(resume_url, json=request)
    repeated = client.post(resume_url, json=request)
    changed_payload = client.post(
        resume_url,
        json={"request_id": "resume-control", "expected_control_version": 3},
    )

    assert resumed.status_code == repeated.status_code == 200
    assert resumed.json()["batch"]["status"] == "queued"
    assert resumed.json()["batch"]["control_version"] == 3
    assert repeated.json()["batch"]["control_version"] == 3
    assert changed_payload.status_code == 409


def test_resume_refuses_a_changed_remaining_target_without_releasing_batch(client, tmp_path):
    story_store, task, chapter = _create_task_with_real_chapter(
        client, tmp_path, request_id="stale-resume-task"
    )
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "stale-resume-batch", "item_ids": [task["items"][0]["item_id"]]},
    )
    batch = batch_response.json()["batch"]
    pause_url = f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha"
    paused = client.post(
        pause_url,
        json={"request_id": "stale-resume-pause", "expected_control_version": 1},
    )
    assert paused.json()["batch"]["status"] == "paused"
    with story_store._connect() as connection:
        connection.execute(
            "UPDATE chapters SET current_revision_id = 'chapter-rev-changed' "
            "WHERE project_id = 'alpha' AND id = ?",
            (chapter["id"],),
        )

    resumed = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/resume?project_id=alpha",
        json={"request_id": "stale-resume-request", "expected_control_version": 2},
    )

    assert resumed.status_code == 409
    durable = AgentStore(story_store).get_task_batch(task["task_id"], batch["batch_id"])
    assert durable["status"] == "paused"
    assert durable["control_version"] == 2


def test_resume_refreshes_queued_attempt_authority_and_wakes_scheduler(client, tmp_path, monkeypatch):
    from backend.agent_service import AgentService

    story_store, task, chapter = _create_task_with_real_chapter(
        client, tmp_path, request_id="auth-resume-task"
    )
    session = _create_session(client, authorization_mode="ask")
    assert client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "auth-resume-link", "session_id": session["id"]},
    ).status_code == 201
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "auth-resume-batch", "item_ids": [task["items"][0]["item_id"]]},
    )
    batch = batch_response.json()["batch"]
    store = AgentStore(story_store)
    turn = store.create_turn(
        session["id"],
        request_id="auth-resume-turn",
        prompt="合成恢复任务",
        task_id=task["task_id"],
        batch_id=batch["batch_id"],
        item_id=task["items"][0]["item_id"],
        config={"authorization_mode": "full"},
    )
    pause_url = f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/pause?project_id=alpha"
    paused = client.post(
        pause_url,
        json={"request_id": "auth-resume-pause", "expected_control_version": 2},
    )
    assert paused.json()["batch"]["status"] == "paused"
    scheduled = []
    monkeypatch.setattr(
        AgentService,
        "_schedule_queued_attempts",
        lambda _self, project_id, *, session_id=None: scheduled.append((project_id, session_id)),
    )

    resumed = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches/{batch['batch_id']}/resume?project_id=alpha",
        json={"request_id": "auth-resume-request", "expected_control_version": 3},
    )

    assert resumed.status_code == 200
    assert scheduled == [("alpha", None)]
    refreshed = store.get_attempt(turn["current_attempt_id"])
    assert refreshed["config"]["authorization_mode"] == "ask"


def test_pause_and_claim_race_serializes_at_the_sqlite_batch_boundary(client, tmp_path):
    created = _create_task(client)
    task = created.json()["task"]
    item_id = task["items"][0]["item_id"]
    session = _create_session(client)
    assert client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={"request_id": "race-session-link", "session_id": session["id"]},
    ).status_code == 201
    batch_response = client.post(
        f"/api/agent/tasks/{task['task_id']}/batches?project_id=alpha",
        json={"request_id": "race-batch", "item_ids": [item_id]},
    )
    assert batch_response.status_code == 201
    batch = batch_response.json()["batch"]
    setup_store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    turn = setup_store.create_turn(
        session["id"],
        request_id="race-turn",
        prompt="并发暂停与 claim",
        task_id=task["task_id"],
        batch_id=batch["batch_id"],
        item_id=item_id,
    )
    attempt_id = turn["current_attempt_id"]

    pause_store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    claim_store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    barrier = Barrier(2)

    def request_pause():
        barrier.wait(timeout=5)
        return pause_store.request_task_batch_pause(
            task["task_id"], batch["batch_id"],
            request_id="race-pause", expected_control_version=2,
        )

    def claim_attempt():
        barrier.wait(timeout=5)
        return claim_store.claim_attempt(attempt_id, worker_id="race-worker")

    with ThreadPoolExecutor(max_workers=2) as pool:
        pause_future = pool.submit(request_pause)
        claim_future = pool.submit(claim_attempt)
        paused, pause_created = pause_future.result(timeout=10)
        claimed = claim_future.result(timeout=10)

    assert pause_created is True
    assert paused["status"] in {"pause_requested", "paused"}
    reopened = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    stored_attempt = reopened.get_attempt(attempt_id)
    assert stored_attempt["status"] in {"queued", "running"}
    assert (claimed is None) == (stored_attempt["status"] == "queued")
    if claimed is not None:
        assert claimed["status"] == "running"
    assert reopened.claim_attempt(attempt_id, worker_id="after-pause") is None


def test_foreign_project_cannot_read_or_probe_task_or_item(client):
    created = _create_task(client)
    task_id = created.json()["task"]["task_id"]
    item_id = created.json()["task"]["items"][0]["item_id"]
    _project(client, "beta")

    foreign_task = client.get(f"/api/agent/tasks/{task_id}?project_id=beta")
    foreign_item = client.get(
        f"/api/agent/tasks/{task_id}/items/{item_id}?project_id=beta"
    )
    assert foreign_task.status_code == foreign_item.status_code == 404
    assert foreign_task.json() == foreign_item.json()


def test_task_create_rejects_duplicate_targets_and_client_project_authority(client):
    duplicate = _create_task(
        client,
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-a1",
                "base_version": "revision-a1-v4",
                "label": "第一章",
            },
            {
                "target_kind": "chapter",
                "target_id": "chapter-a1",
                "base_version": "revision-a1-v4",
                "label": "重复目标",
            },
        ],
    )
    assert duplicate.status_code == 400

    body_project = client.post(
        "/api/agent/tasks?project_id=alpha",
        json={
            "project_id": "beta",
            "request_id": "body-project",
            "title": "不应接受客户端 project_id",
            "items": [
                {
                    "target_kind": "chapter",
                    "target_id": "chapter-a1",
                    "base_version": "revision-a1-v4",
                }
            ],
        },
    )
    assert body_project.status_code == 400


def test_reusing_request_id_with_different_task_payload_is_a_conflict(client):
    created = _create_task(client)
    assert created.status_code == 201
    conflict = client.post(
        "/api/agent/tasks?project_id=alpha",
        json={
            "request_id": "task-request-1",
            "title": "不同的内容",
            "items": [
                {
                    "target_kind": "chapter",
                    "target_id": "chapter-a1",
                    "base_version": "revision-a1-v4",
                    "label": "第一章",
                }
            ],
        },
    )
    assert conflict.status_code == 409


def test_task_payload_utf8_limit_returns_machine_readable_413(client):
    items = []
    for index in range(32):
        suffix = str(index)
        items.append(
            {
                "target_kind": "chapter",
                "target_id": suffix + "😀" * (128 - len(suffix)),
                "base_version": "版" * 128,
                "label": "名" * 160,
            }
        )
    response = _create_task(client, items=items)

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "payload_too_large"
    assert client.get("/api/agent/tasks?project_id=alpha").json()["tasks"] == []


def test_task_can_link_multiple_same_project_sessions_without_copying_history_or_authority(
    client, tmp_path
):
    created = _create_task(client)
    task = created.json()["task"]
    item_id = task["items"][0]["item_id"]
    original = _create_session(
        client, title="原会话", authorization_mode="ask"
    )
    continuation = _create_session(
        client, title="续接会话", authorization_mode="full"
    )
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    original_history = [{"role": "user", "content": "仅存在于原会话"}]
    store.update_session_history(original["id"], original_history)

    linked = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={
            "request_id": "link-original",
            "session_id": original["id"],
            "item_id": item_id,
            "relation": "item_work",
        },
    )
    assert linked.status_code == 201
    link = linked.json()["link"]
    repeated = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={
            "request_id": "link-original",
            "session_id": original["id"],
            "item_id": item_id,
            "relation": "item_work",
        },
    )
    assert repeated.status_code == 200
    assert repeated.json()["link"]["link_id"] == link["link_id"]

    next_link = client.post(
        f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha",
        json={
            "request_id": "link-continuation",
            "session_id": continuation["id"],
            "relation": "continuation",
        },
    )
    assert next_link.status_code == 201
    task_after_links = client.get(
        f"/api/agent/tasks/{task['task_id']}?project_id=alpha"
    ).json()["task"]
    assert [(row["session_id"], row["item_id"]) for row in task_after_links["sessions"]] == [
        (original["id"], item_id),
        (continuation["id"], None),
    ]
    assert "message_history" not in linked.json()["link"]
    assert store.get_session(original["id"])["message_history"] == original_history
    assert store.get_session(continuation["id"])["message_history"] == []
    assert store.get_session(original["id"])["authorization_mode"] == "ask"
    assert store.get_session(continuation["id"])["authorization_mode"] == "full"


def test_task_session_link_rejects_foreign_or_unrelated_resources(client):
    task = _create_task(client).json()["task"]
    alpha_session = _create_session(client, title="Alpha")
    _project(client, "beta")
    beta_session = _create_session(client, project_id="beta", title="Beta")
    endpoint = f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha"

    foreign = client.post(
        endpoint,
        json={"request_id": "foreign-session", "session_id": beta_session["id"]},
    )
    unrelated_item = client.post(
        endpoint,
        json={
            "request_id": "unrelated-item",
            "session_id": alpha_session["id"],
            "item_id": "agent_task_item_from_another_task",
        },
    )
    assert foreign.status_code == unrelated_item.status_code == 404
    assert foreign.json() == unrelated_item.json()


def test_task_session_link_request_id_and_logical_identity_are_idempotent(client):
    task = _create_task(client).json()["task"]
    first = _create_session(client, title="第一会话")
    second = _create_session(client, title="第二会话")
    endpoint = f"/api/agent/tasks/{task['task_id']}/sessions?project_id=alpha"
    first_link = {
        "request_id": "same-link-key",
        "session_id": first["id"],
        "relation": "continuation",
    }
    assert client.post(endpoint, json=first_link).status_code == 201
    different_payload = client.post(
        endpoint,
        json={**first_link, "session_id": second["id"]},
    )
    duplicate_identity = client.post(
        endpoint,
        json={**first_link, "request_id": "different-link-key"},
    )
    assert different_payload.status_code == duplicate_identity.status_code == 409


def test_task_summary_edit_accept_decision_and_source_invalidation(client, tmp_path):
    task = _create_task(client).json()["task"]
    session, store, turn = _linked_source_turn(client, tmp_path, task)
    endpoint = f"/api/agent/tasks/{task['task_id']}/summaries?project_id=alpha"
    create_body = {
        "request_id": "summary-create",
        "item_id": task["items"][0]["item_id"],
        "content_text": "待审的任务摘要",
        "source_turn_id": turn["id"],
        "source_version": turn["version"],
    }
    stale_source = client.post(
        endpoint, json={**create_body, "request_id": "summary-old-source", "source_version": 1}
    )
    assert stale_source.status_code == 409
    assert client.get(endpoint).json()["summaries"] == []
    created = client.post(endpoint, json=create_body)
    assert created.status_code == 201
    summary = created.json()["summary"]
    assert summary["status"] == "pending_review"
    assert summary["source_version"] == str(turn["version"])

    replay = client.post(endpoint, json=create_body)
    conflict = client.post(endpoint, json={**create_body, "content_text": "换了正文"})
    assert replay.status_code == 200
    assert replay.json()["summary"]["summary_id"] == summary["summary_id"]
    assert conflict.status_code == 409

    edit_endpoint = (
        f"/api/agent/tasks/{task['task_id']}/summaries/{summary['summary_id']}?project_id=alpha"
    )
    edited = client.patch(
        edit_endpoint,
        json={
            "request_id": "summary-edit",
            "expected_version": 1,
            "content_text": "作者修订后的摘要",
        },
    )
    assert edited.status_code == 200
    revised_summary = edited.json()["summary"]
    assert revised_summary["revision"] == 2
    assert revised_summary["status"] == "pending_review"
    edited_replay = client.patch(
        edit_endpoint,
        json={
            "request_id": "summary-edit",
            "expected_version": 1,
            "content_text": "作者修订后的摘要",
        },
    )
    assert edited_replay.status_code == 200
    assert edited_replay.json()["summary"]["summary_id"] == revised_summary["summary_id"]
    stale_edit = client.patch(
        edit_endpoint,
        json={
            "request_id": "summary-old-cas",
            "expected_version": 1,
            "content_text": "并发覆盖",
        },
    )
    assert stale_edit.status_code == 409

    accepted = client.post(
        f"/api/agent/tasks/{task['task_id']}/summaries/{revised_summary['summary_id']}/accept?project_id=alpha",
        json={"request_id": "summary-accept", "expected_version": 1},
    )
    assert accepted.status_code == 201
    decision = accepted.json()["decision"]
    assert decision["status"] == "accepted"
    assert decision["source_summary_id"] == revised_summary["summary_id"]
    assert accepted.json()["summary"]["status"] == "accepted"
    accepted_replay = client.post(
        f"/api/agent/tasks/{task['task_id']}/summaries/{revised_summary['summary_id']}/accept?project_id=alpha",
        json={"request_id": "summary-accept", "expected_version": 1},
    )
    assert accepted_replay.status_code == 200
    assert accepted_replay.json()["decision"]["decision_id"] == decision["decision_id"]

    edited_decision = client.patch(
        f"/api/agent/tasks/{task['task_id']}/decisions/{decision['decision_id']}?project_id=alpha",
        json={
            "request_id": "decision-edit",
            "expected_version": 1,
            "content_text": "作者改写并待确认的决定",
        },
    )
    assert edited_decision.status_code == 200
    proposed_decision = edited_decision.json()["decision"]
    assert proposed_decision["status"] == "proposed"
    decision_replay = client.patch(
        f"/api/agent/tasks/{task['task_id']}/decisions/{decision['decision_id']}?project_id=alpha",
        json={
            "request_id": "decision-edit",
            "expected_version": 1,
            "content_text": "作者改写并待确认的决定",
        },
    )
    assert decision_replay.status_code == 200
    assert decision_replay.json()["decision"]["decision_id"] == proposed_decision["decision_id"]
    reaccepted = client.post(
        f"/api/agent/tasks/{task['task_id']}/decisions/{proposed_decision['decision_id']}/accept?project_id=alpha",
        json={"request_id": "decision-accept", "expected_version": 1},
    )
    assert reaccepted.status_code == 200
    assert reaccepted.json()["decision"]["status"] == "accepted"
    assert reaccepted.json()["decision"]["version"] == 2
    reaccepted_replay = client.post(
        f"/api/agent/tasks/{task['task_id']}/decisions/{proposed_decision['decision_id']}/accept?project_id=alpha",
        json={"request_id": "decision-accept", "expected_version": 1},
    )
    assert reaccepted_replay.status_code == 200
    assert reaccepted_replay.json()["decision"]["version"] == 2

    with store._connect() as connection:
        connection.execute(
            """UPDATE agent_v2_turns
            SET assistant_text = '来源文本第二版', version = version + 1
            WHERE project_id = 'alpha' AND id = ?""",
            (turn["id"],),
        )
    summaries = client.get(endpoint).json()["summaries"]
    decisions = client.get(
        f"/api/agent/tasks/{task['task_id']}/decisions?project_id=alpha"
    ).json()["decisions"]
    current_summary = next(row for row in summaries if row["summary_id"] == revised_summary["summary_id"])
    current_decision = next(
        row for row in decisions if row["decision_id"] == proposed_decision["decision_id"]
    )
    assert current_summary["status"] == current_decision["status"] == "stale"
    assert current_summary["stale_reason"] == current_decision["stale_reason"] == "source_version_changed"
    stale_accept = client.post(
        f"/api/agent/tasks/{task['task_id']}/decisions/{proposed_decision['decision_id']}/accept?project_id=alpha",
        json={"request_id": "stale-decision-accept", "expected_version": current_decision["version"]},
    )
    assert stale_accept.status_code == 409

    _project(client, "beta")
    beta_session = _create_session(client, project_id="beta", title="异项目来源")
    beta_store = AgentStore(StoryStateStore(tmp_path, project_id="beta"))
    beta_turn = beta_store.create_turn(
        beta_session["id"], request_id="beta-source", prompt="另一项目 prompt"
    )
    foreign_source = client.post(
        endpoint,
        json={
            "request_id": "foreign-summary-source",
            "content_text": "不应绑定到别的项目",
            "source_turn_id": beta_turn["id"],
            "source_version": beta_turn["version"],
        },
    )
    assert foreign_source.status_code == 404


def test_task_summary_byte_cap_rejects_without_creating_a_candidate(client):
    task = _create_task(client).json()["task"]
    endpoint = f"/api/agent/tasks/{task['task_id']}/summaries?project_id=alpha"
    response = client.post(
        endpoint,
        json={"request_id": "oversized-summary", "content_text": "😀" * 20_000},
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "payload_too_large"
    assert client.get(endpoint).json()["summaries"] == []


def test_task_summary_bound_to_artifact_version_becomes_stale_after_revision(client, tmp_path):
    task = _create_task(client).json()["task"]
    session, store, turn = _linked_source_turn(client, tmp_path, task)
    with store._connect() as connection:
        connection.execute(
            """INSERT INTO agent_v2_artifacts(
                artifact_id, project_id, session_id, turn_id, attempt_id, kind, title,
                artifact_version, content_text, content_sha256, content_chars,
                source_manifest_json, status, incomplete, created_at, updated_at
            ) VALUES (
                'artifact-summary-source', 'alpha', ?, ?, 'attempt-fixture', 'draft', '草稿',
                1, 'artifact source v1', 'sha256-v1', 18, '{}', 'staged', 0, 'v1', 'v1'
            )""",
            (session["id"], turn["id"]),
        )
    endpoint = f"/api/agent/tasks/{task['task_id']}/summaries?project_id=alpha"
    created = client.post(
        endpoint,
        json={
            "request_id": "artifact-summary",
            "content_text": "绑定成果版本的摘要",
            "source_artifact_id": "artifact-summary-source",
            "source_version": 1,
        },
    )
    assert created.status_code == 201
    with store._connect() as connection:
        connection.execute(
            """UPDATE agent_v2_artifacts
            SET artifact_version = 2, content_text = 'artifact source v2', content_sha256 = 'sha256-v2'
            WHERE project_id = 'alpha' AND artifact_id = 'artifact-summary-source'"""
        )
    summary = client.get(endpoint).json()["summaries"][0]
    assert summary["status"] == "stale"
    assert summary["stale_reason"] == "source_version_changed"


def test_agent_schema_v1_upgrade_keeps_existing_session_rows(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session(title="旧会话")

    with store._connect() as connection:
        _drop_post_v8_agent_schema(connection)
        connection.execute("DROP TABLE agent_v2_task_decisions")
        connection.execute("DROP TABLE agent_v2_task_summaries")
        connection.execute("DROP TABLE agent_v2_task_sessions")
        connection.execute("DROP TABLE agent_v2_task_batch_items")
        connection.execute("DROP TABLE agent_v2_task_batches")
        connection.execute("DROP TABLE agent_v2_task_items")
        connection.execute("DROP TABLE agent_v2_tasks")
        connection.execute("DROP TABLE agent_v2_schema_meta")

    upgraded = AgentStore(story_store)
    assert upgraded.get_session(session["id"])["title"] == "旧会话"
    assert AgentStore.get_agent_schema_version(story_store) == AGENT_SCHEMA_VERSION
    assert upgraded.list_tasks() == []


def test_unknown_agent_schema_is_rejected_before_any_schema_write(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    store.create_task(
        request_id="schema-probe",
        title="schema marker",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-a1",
                "base_version": "revision-a1-v1",
                "label": "第一章",
            }
        ],
    )
    database = story_store.agent_db_path
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE agent_v2_schema_meta SET schema_version = 99 WHERE id = 1")
        tables_before = tuple(
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        )

    with pytest.raises(StoryStateError, match="unsupported Agent schema version: 99"):
        AgentStore(story_store)

    with sqlite3.connect(database) as connection:
        tables_after = tuple(
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        )
        version = connection.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone()[0]
        task_count = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_tasks WHERE project_id = 'alpha'"
        ).fetchone()[0]
    assert tables_after == tables_before
    assert version == 99
    assert task_count == 1


def test_agent_schema_v2_link_table_upgrade_preserves_existing_links(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    task, _ = store.create_task(
        request_id="legacy-task-request",
        title="旧任务",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-legacy",
                "base_version": "rev-1",
                "label": "旧目标",
            }
        ],
    )
    session = store.create_session(title="旧关联会话")

    with store._connect() as connection:
        connection.execute("DROP TABLE agent_v2_task_sessions")
        connection.execute(
            """CREATE TABLE agent_v2_task_sessions (
                link_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                session_id TEXT NOT NULL,
                relation TEXT NOT NULL DEFAULT 'continuation',
                created_at TEXT NOT NULL,
                UNIQUE(project_id, link_id),
                UNIQUE(project_id, task_id, item_id, session_id),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            )"""
        )
        connection.execute(
            """INSERT INTO agent_v2_task_sessions(
                link_id, project_id, task_id, session_id, relation, created_at
            ) VALUES ('legacy-link', 'alpha', ?, ?, 'continuation', '2026-09-29T00:00:00Z')""",
            (task["task_id"], session["id"]),
        )
        _drop_post_v8_agent_schema(connection)
        connection.execute(
            "UPDATE agent_v2_schema_meta SET schema_version = 2 WHERE id = 1"
        )

    upgraded = AgentStore(story_store)
    reopened = AgentStore(story_store)
    assert AgentStore.get_agent_schema_version(story_store) == AGENT_SCHEMA_VERSION
    assert reopened.get_task(task["task_id"])["sessions"] == [
        {
            "link_id": "legacy-link",
            "project_id": "alpha",
            "task_id": task["task_id"],
            "item_id": None,
            "session_id": session["id"],
            "relation": "continuation",
            "created_at": "2026-09-29T00:00:00Z",
        }
    ]
    with upgraded._connect() as connection:
        link = connection.execute(
            "SELECT request_id, request_hash FROM agent_v2_task_sessions WHERE link_id = 'legacy-link'"
        ).fetchone()
    assert link["request_id"] == "legacy:legacy-link"
    assert link["request_hash"] == "legacy:legacy-link"


def test_agent_schema_v3_upgrade_preserves_summary_and_decision_rows(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    task, _ = store.create_task(
        request_id="v3-task-request",
        title="v3 task",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-v3",
                "base_version": "rev-v3",
                "label": "v3 chapter",
            }
        ],
    )

    with store._connect() as connection:
        connection.execute("DROP TABLE agent_v2_task_decisions")
        connection.execute("DROP TABLE agent_v2_task_summaries")
        connection.execute(
            """CREATE TABLE agent_v2_task_summaries (
                summary_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending_review',
                content_text TEXT NOT NULL,
                source_turn_id TEXT,
                source_artifact_id TEXT,
                source_version TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, summary_id),
                UNIQUE(project_id, task_id, revision),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id),
                FOREIGN KEY(source_artifact_id) REFERENCES agent_v2_artifacts(artifact_id)
            )"""
        )
        connection.execute(
            """CREATE TABLE agent_v2_task_decisions (
                decision_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'proposed',
                content_text TEXT NOT NULL,
                source_turn_id TEXT,
                source_artifact_id TEXT,
                source_version TEXT,
                accepted_at TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, decision_id),
                UNIQUE(project_id, task_id, revision),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id),
                FOREIGN KEY(source_artifact_id) REFERENCES agent_v2_artifacts(artifact_id)
            )"""
        )
        connection.execute(
            """INSERT INTO agent_v2_task_summaries(
                summary_id, project_id, task_id, revision, status, content_text, created_at, updated_at
            ) VALUES ('v3-summary', 'alpha', ?, 7, 'pending_review', '保留的旧摘要', 'v3', 'v3')""",
            (task["task_id"],),
        )
        connection.execute(
            """INSERT INTO agent_v2_task_decisions(
                decision_id, project_id, task_id, revision, status, content_text, created_at, updated_at
            ) VALUES ('v3-decision', 'alpha', ?, 4, 'proposed', '保留的旧决定', 'v3', 'v3')""",
            (task["task_id"],),
        )
        _drop_post_v8_agent_schema(connection)
        connection.execute(
            "UPDATE agent_v2_schema_meta SET schema_version = 3 WHERE id = 1"
        )

    upgraded = AgentStore(story_store)
    summaries = upgraded.list_task_summaries(task["task_id"])
    decisions = upgraded.list_task_decisions(task["task_id"])
    assert AgentStore.get_agent_schema_version(story_store) == AGENT_SCHEMA_VERSION
    assert summaries[0]["summary_id"] == "v3-summary"
    assert summaries[0]["revision"] == 7
    assert summaries[0]["content_text"] == "保留的旧摘要"
    assert decisions[0]["decision_id"] == "v3-decision"
    assert decisions[0]["revision"] == 4
    assert decisions[0]["content_text"] == "保留的旧决定"
    with upgraded._connect() as connection:
        legacy_request_ids = (
            connection.execute(
                "SELECT request_id FROM agent_v2_task_summaries WHERE summary_id = 'v3-summary'"
            ).fetchone()[0],
            connection.execute(
                "SELECT request_id FROM agent_v2_task_decisions WHERE decision_id = 'v3-decision'"
            ).fetchone()[0],
        )
    assert legacy_request_ids == ("legacy:summary:v3-summary", "legacy:decision:v3-decision")


def test_agent_schema_v4_upgrade_adds_empty_task_batch_tables(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    task, _ = store.create_task(
        request_id="v4-task-request",
        title="v4 task",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-v4",
                "base_version": "rev-v4",
                "label": "v4 chapter",
            }
        ],
    )

    with store._connect() as connection:
        _drop_post_v8_agent_schema(connection)
        connection.execute("DROP TABLE agent_v2_task_batch_controls")
        connection.execute("DROP TABLE agent_v2_task_batch_items")
        connection.execute("DROP TABLE agent_v2_task_batches")
        connection.execute(
            "UPDATE agent_v2_schema_meta SET schema_version = 4 WHERE id = 1"
        )

    upgraded = AgentStore(story_store)
    assert AgentStore.get_agent_schema_version(story_store) == AGENT_SCHEMA_VERSION
    assert upgraded.get_task(task["task_id"])["items"][0]["item_id"] == task["items"][0]["item_id"]
    with upgraded._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_task_batches WHERE project_id = 'alpha'"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_task_batch_items WHERE project_id = 'alpha'"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_task_batch_controls WHERE project_id = 'alpha'"
        ).fetchone()[0] == 0


def test_agent_schema_v5_upgrade_adds_control_ledger_and_preserves_batches(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    task, _ = store.create_task(
        request_id="v5-task-request",
        title="v5 task",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-v5",
                "base_version": "rev-v5",
                "label": "v5 chapter",
            }
        ],
    )
    batch, _ = store.create_task_batch(
        task["task_id"], request_id="v5-batch-request", item_ids=[task["items"][0]["item_id"]]
    )
    with store._connect() as connection:
        _drop_post_v8_agent_schema(connection)
        connection.execute("DROP TABLE agent_v2_task_batch_controls")
        connection.execute(
            "UPDATE agent_v2_schema_meta SET schema_version = 5 WHERE id = 1"
        )

    upgraded = AgentStore(story_store)
    assert AgentStore.get_agent_schema_version(story_store) == AGENT_SCHEMA_VERSION
    preserved = upgraded.get_task_batch(task["task_id"], batch["batch_id"])
    assert preserved is not None
    assert preserved["items"][0]["item_id"] == task["items"][0]["item_id"]
    with upgraded._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_task_batch_controls WHERE project_id = 'alpha'"
        ).fetchone()[0] == 0


def test_agent_schema_v7_upgrade_adds_attempt_lineage_and_backfills_latest_usage(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="v7-usage", prompt="保留旧用量")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    legacy_usage = {
        "requests": 1, "tool_calls": 0, "input_tokens": 13, "output_tokens": 5,
        "total_tokens": 18, "cost": "NaN", "price_version": "untrusted-price", "duration_ms": 31,
        "provider_private": "must-not-be-copied",
    }
    store.finalize_success(
        attempt_id=claimed["id"], assistant_text="旧版成功", result_history=[], usage=legacy_usage,
        worker_id="worker", lease_token=claimed["lease_token"],
    )

    with store._connect() as connection:
        connection.execute("DROP INDEX IF EXISTS idx_agent_v2_attempts_retry_source")
        connection.execute("ALTER TABLE agent_v2_artifacts DROP COLUMN applied_result_json")
        connection.execute("ALTER TABLE agent_v2_attempts DROP COLUMN retry_of_attempt_id")
        connection.execute("ALTER TABLE agent_v2_attempts DROP COLUMN usage_json")
        connection.execute(
            "UPDATE agent_v2_turns SET usage_json = ? WHERE id = ?",
            (json.dumps(legacy_usage, ensure_ascii=False), turn["id"]),
        )
        _drop_post_v8_agent_schema(connection)
        connection.execute("UPDATE agent_v2_schema_meta SET schema_version = 7 WHERE id = 1")

    upgraded = AgentStore(story_store)

    assert AgentStore.get_agent_schema_version(story_store) == AGENT_SCHEMA_VERSION
    attempt = upgraded.get_attempt(claimed["id"])
    assert attempt["usage"] == {
        "requests": 1, "tool_calls": 0, "input_tokens": 13, "max_input_tokens": None,
        "cache_read_tokens": None, "output_tokens": 5,
        "total_tokens": 18, "duration_ms": 31, "cost": None, "price_version": None,
    }
    assert attempt["retry_of_attempt_id"] is None


def test_batch_usage_sums_each_durable_attempt_once_across_retry(tmp_path):
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    task, _ = store.create_task(
        request_id="usage-batch-task",
        title="用量汇总",
        items=[{
            "target_kind": "document", "target_id": "doc-usage", "base_version": "fp-1", "label": "正文",
        }],
    )
    item_id = task["items"][0]["item_id"]
    batch, _ = store.create_task_batch(task["task_id"], request_id="usage-batch-create", item_ids=[item_id])
    session = store.create_session()
    store.link_task_session(
        task["task_id"], request_id="usage-batch-link", session_id=session["id"],
        item_id=item_id, relation="item_work",
    )
    turn = store.create_turn(
        session["id"], request_id="usage-batch-turn", prompt="运行目标",
        task_id=task["task_id"], batch_id=batch["batch_id"], item_id=item_id,
    )
    first = store.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert first is not None
    store.finalize_terminal(
        attempt_id=first["id"], status="failed", error_code="provider_failed", error_message="合成失败",
        usage={"requests": 1, "tool_calls": 0, "input_tokens": 20, "output_tokens": 4, "total_tokens": 24},
        worker_id="worker", lease_token=first["lease_token"],
    )
    retry = store.create_retry_attempt(turn["id"])
    second = store.claim_attempt(retry["id"], worker_id="worker")
    assert second is not None
    store.finalize_success(
        attempt_id=second["id"], assistant_text="完成", result_history=[],
        usage={"requests": 1, "tool_calls": 1, "input_tokens": 10, "output_tokens": 6, "total_tokens": 16},
        worker_id="worker", lease_token=second["lease_token"],
    )

    recovered = store.get_task_batch(task["task_id"], batch["batch_id"])

    assert recovered["usage"] == {
        "state": "partial", "attempts": 2, "reported_attempts": 2, "requests": 2,
        "tool_calls": 1, "input_tokens": 30, "cache_read_tokens": None, "output_tokens": 10,
        "total_tokens": 40, "cost": None, "price_version": None,
    }
    assert recovered["items"][0]["usage"] == recovered["usage"]
    assert recovered["items"][0]["attempts"][1]["retry_of_attempt_id"] == first["id"]


def test_agent_schema_v2_duplicate_unscoped_links_stop_upgrade_without_changes(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    task, _ = store.create_task(
        request_id="duplicate-task-request",
        title="重复关联",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-duplicate",
                "base_version": "rev-1",
                "label": "目标",
            }
        ],
    )
    session = store.create_session(title="重复关联会话")

    with store._connect() as connection:
        connection.execute("DROP TABLE agent_v2_task_sessions")
        connection.execute(
            """CREATE TABLE agent_v2_task_sessions (
                link_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                session_id TEXT NOT NULL,
                relation TEXT NOT NULL DEFAULT 'continuation',
                created_at TEXT NOT NULL,
                UNIQUE(project_id, link_id),
                UNIQUE(project_id, task_id, item_id, session_id),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            )"""
        )
        connection.executemany(
            """INSERT INTO agent_v2_task_sessions(
                link_id, project_id, task_id, session_id, created_at
            ) VALUES (?, 'alpha', ?, ?, '2026-09-29T00:00:00Z')""",
            [
                ("legacy-link-a", task["task_id"], session["id"]),
                ("legacy-link-b", task["task_id"], session["id"]),
            ],
        )
        _drop_post_v8_agent_schema(connection)
        connection.execute(
            "UPDATE agent_v2_schema_meta SET schema_version = 2 WHERE id = 1"
        )
        columns_before = tuple(
            row[1] for row in connection.execute("PRAGMA table_info(agent_v2_task_sessions)")
        )

    with pytest.raises(StoryStateError, match="duplicate task/session links"):
        AgentStore(story_store)

    with store._connect() as connection:
        version = connection.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone()[0]
        columns_after = tuple(
            row[1] for row in connection.execute("PRAGMA table_info(agent_v2_task_sessions)")
        )
        count = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_task_sessions WHERE project_id = 'alpha'"
        ).fetchone()[0]
    assert version == 2
    assert columns_after == columns_before
    assert count == 2


def test_task_data_is_counted_restored_and_deleted_per_project(tmp_path):
    vault = tmp_path / "vault"
    catalog = StoryStateStore(vault, project_id="default")
    catalog.create_project(project_id="alpha", name="Alpha")
    catalog.create_project(project_id="beta", name="Beta")
    alpha_store = AgentStore(StoryStateStore(vault, project_id="alpha"))
    beta_store = AgentStore(StoryStateStore(vault, project_id="beta"))
    alpha_task, created = alpha_store.create_task(
        request_id="alpha-task",
        title="Alpha task",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "alpha-chapter-1",
                "base_version": "alpha-revision-1",
                "label": "第一章",
            },
            {
                "target_kind": "chapter",
                "target_id": "alpha-chapter-2",
                "base_version": "alpha-revision-2",
                "label": "第二章",
            },
            {
                "target_kind": "document",
                "target_id": "alpha-doc-1",
                "base_version": "sha256:alpha",
                "label": "人物关系",
            },
        ],
    )
    assert created is True
    beta_task, _ = beta_store.create_task(
        request_id="beta-task",
        title="Beta task",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "beta-chapter-1",
                "base_version": "beta-revision-1",
                "label": "第一章",
            }
        ],
    )
    alpha_session = alpha_store.create_session(title="Alpha follow-up")
    alpha_batch, batch_created = alpha_store.create_task_batch(
        alpha_task["task_id"],
        request_id="alpha-batch-request",
        item_ids=[item["item_id"] for item in alpha_task["items"]],
    )
    assert batch_created is True
    with alpha_store._connect() as connection:
        first_item_id = alpha_task["items"][0]["item_id"]
        connection.execute(
            """INSERT INTO agent_v2_task_sessions(
                link_id, project_id, task_id, item_id, session_id, relation,
                request_id, request_hash, created_at
            ) VALUES (
                'link-alpha', 'alpha', ?, ?, ?, 'continuation',
                'seed-link-alpha', 'fixture-hash', '2026-09-30T00:00:00Z'
            )""",
            (alpha_task["task_id"], first_item_id, alpha_session["id"]),
        )
        connection.execute(
            """INSERT INTO agent_v2_task_summaries(
                summary_id, project_id, task_id, item_id, revision, status, content_text,
                request_id, request_hash, stale_reason, created_at, updated_at
            ) VALUES (
                'summary-alpha', 'alpha', ?, ?, 1, 'pending_review', '合成摘要',
                'summary-fixture', 'summary-fixture-hash', '', ?, ?
            )""",
            (alpha_task["task_id"], first_item_id, "2026-09-30T00:00:00Z", "2026-09-30T00:00:00Z"),
        )
        connection.execute(
            """INSERT INTO agent_v2_task_decisions(
                decision_id, project_id, task_id, item_id, revision, status, content_text,
                request_id, request_hash, stale_reason, created_at, updated_at
            ) VALUES (
                'decision-alpha', 'alpha', ?, ?, 1, 'proposed', '合成决定',
                'decision-fixture', 'decision-fixture-hash', '', ?, ?
            )""",
            (alpha_task["task_id"], first_item_id, "2026-09-30T00:00:00Z", "2026-09-30T00:00:00Z"),
        )

    alpha_turn = alpha_store.create_turn(
        alpha_session["id"],
        request_id="alpha-batch-turn",
        prompt="合成批次 item turn",
        task_id=alpha_task["task_id"],
        batch_id=alpha_batch["batch_id"],
        item_id=first_item_id,
    )
    alpha_paused_batch, pause_created = alpha_store.request_task_batch_pause(
        alpha_task["task_id"],
        alpha_batch["batch_id"],
        request_id="alpha-batch-pause",
        expected_control_version=2,
    )
    assert pause_created is True
    assert alpha_paused_batch["status"] == "paused"

    backup_path = tmp_path / "alpha.zip"
    alpha_store.story_store.vault_root.mkdir(parents=True, exist_ok=True)
    alpha_notes = alpha_store.story_store.vault_root / ".storyide" / "projects" / "alpha" / "notes"
    alpha_notes.mkdir(parents=True, exist_ok=True)
    create_story_backup(alpha_store.story_store, alpha_notes, backup_path)
    with zipfile.ZipFile(backup_path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["agent_schema_version"] == AGENT_SCHEMA_VERSION
        for table, expected in {
            "agent_v2_tasks": 1,
            "agent_v2_task_items": 3,
            "agent_v2_task_batches": 1,
            "agent_v2_task_batch_items": 3,
            "agent_v2_task_batch_controls": 1,
            "agent_v2_task_sessions": 1,
            "agent_v2_task_summaries": 1,
            "agent_v2_task_decisions": 1,
        }.items():
            assert manifest["counts"][table] == expected

    restored_root = tmp_path / "restored-alpha"
    restore_story_backup(backup_path, restored_root, project_id="alpha")
    restored_store = AgentStore(StoryStateStore(restored_root, project_id="alpha"))
    restored = restored_store.get_task(alpha_task["task_id"])
    assert [item["target_id"] for item in restored["items"]] == [
        "alpha-chapter-1",
        "alpha-chapter-2",
        "alpha-doc-1",
    ]
    assert [link["session_id"] for link in restored["sessions"]] == [alpha_session["id"]]
    assert restored_store.list_task_summaries(alpha_task["task_id"])[0]["content_text"] == "合成摘要"
    assert restored_store.list_task_decisions(alpha_task["task_id"])[0]["content_text"] == "合成决定"
    restored_batch = restored_store.get_task_batch(alpha_task["task_id"], alpha_batch["batch_id"])
    assert restored_batch is not None
    assert [item["item_id"] for item in restored_batch["items"]] == [
        item["item_id"] for item in alpha_task["items"]
    ]
    assert restored_batch["items"][0]["turn_id"] == alpha_turn["id"]
    assert restored_batch["items"][0]["attempt_id"] == alpha_turn["current_attempt_id"]
    assert restored_batch["status"] == "paused"
    assert restored_batch["control_version"] == 3

    from types import SimpleNamespace

    from backend.project_context import ProjectContextRegistry
    from backend.project_service import delete_project

    runtime = SimpleNamespace(
        project_id="default",
        config={"storage": {"notes_dir": str(vault)}},
        project_contexts=ProjectContextRegistry(default_project_id="default"),
    )
    deleted = delete_project(runtime, "alpha", {"confirm": True})
    assert deleted["deleted_rows"]["agent_v2_tasks"] == 1
    assert deleted["deleted_rows"]["agent_v2_task_items"] == 3
    assert deleted["deleted_rows"]["agent_v2_task_batches"] == 1
    assert deleted["deleted_rows"]["agent_v2_task_batch_items"] == 3
    assert deleted["deleted_rows"]["agent_v2_task_batch_controls"] == 1
    for table in (
        "agent_v2_task_sessions",
        "agent_v2_task_summaries",
        "agent_v2_task_decisions",
    ):
        assert deleted["deleted_rows"][table] == 1
    assert beta_store.get_task(beta_task["task_id"]) is not None
