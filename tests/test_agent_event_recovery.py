"""N07 event snapshot, cursor recovery, and safe retention contracts."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore, MAX_AGENT_EVENT_SNAPSHOT_BYTES
from backend.story_backup import create_story_backup, restore_story_backup
from backend.http.routers import agent as agent_routes
from backend.story_state import StoryStateStore


def _event_world(tmp_path, project_id: str = "alpha"):
    store = AgentStore(StoryStateStore(tmp_path, project_id=project_id))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="event-recovery", prompt="继续写作")
    attempt = store.get_attempt(turn["current_attempt_id"])
    assert attempt is not None
    return store, session, turn, attempt


def _append(store, session, turn, attempt, event_type: str, payload=None):
    return store.append_event(
        session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        event_type=event_type,
        status="running",
        payload=payload or {},
    )


def _finish_turn(store, turn, text: str = "持久正文"):
    updated = store.update_turn(turn["id"], status="succeeded", assistant_text=text)
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET status = 'succeeded' WHERE project_id = ? AND id = ?",
            (store.project_id, turn["current_attempt_id"]),
        )
    return updated


@pytest.fixture()
def recovery_api(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    stores: dict[str, StoryStateStore] = {}

    def provider(project_id: str) -> StoryStateStore:
        stores.setdefault(project_id, StoryStateStore(tmp_path, project_id=project_id))
        return stores[project_id]

    service = AgentService(provider, lambda _project_id: tmp_path)
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    with TestClient(main.app) as client:
        yield client, provider


def test_recovery_snapshot_is_project_scoped_and_has_a_session_bound_cursor(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    event = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "雪落"})

    snapshot = store.get_event_recovery_snapshot(session["id"])

    assert snapshot["protocol_version"] == 1
    assert snapshot["project_id"] == "alpha"
    assert snapshot["session_id"] == session["id"]
    assert snapshot["watermark"] == event["sequence"]
    assert snapshot["earliest_replayable_sequence"] == 1
    assert snapshot["cursor"] == store.make_event_cursor(session["id"], event["sequence"])
    assert snapshot["timeline"]["last_sequence"] == event["sequence"]
    assert snapshot["timeline"]["events"] == []
    assert snapshot["timeline"]["session"]["id"] == session["id"]


def test_context_state_tracks_latest_projected_request_and_survives_reopen(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    for request_id, input_tokens in (("request-one", 4_200), ("request-two", 7_300)):
        store.append_event(
            session["id"],
            turn_id=turn["id"],
            run_id=attempt["run_id"],
            attempt_id=attempt["id"],
            event_type="request_budget",
            status="accepted",
            payload={
                "model_request_id": request_id,
                "provider": "test-provider",
                "model": "test-model",
                "context_window": 32_000,
                "estimated_input_tokens": input_tokens,
                "output_reserve": 2_000,
                "safety_reserve": 512,
                "measurement_source": "local_payload_counter",
                "measurement_algorithm": "context_token_estimator_v1",
            },
        )

    reopened = AgentStore(StoryStateStore(tmp_path, project_id=store.project_id))
    timeline = reopened.get_event_recovery_snapshot(session["id"])["timeline"]
    context_state = timeline["context_state"]
    live_timeline = reopened.get_timeline(session["id"])
    latest_budget = next(
        event for event in live_timeline["events"]
        if event["type"] == "request_budget" and event["payload"].get("model_request_id") == "request-two"
    )

    assert context_state["revision"] == 2
    assert context_state["model_request_id"] == "request-two"
    assert context_state["used_input_tokens"] == 7_300
    assert context_state["context_window"] == 32_000
    assert context_state["state"] == "projected"
    assert context_state["measurement_source"] == "local_payload_counter"
    assert context_state["used_input_tokens"] != 4_200 + 7_300
    assert latest_budget["payload"]["context_state"]["used_input_tokens"] == 7_300
    assert latest_budget["payload"]["context_state"]["state"] == "projected"


def test_provider_input_usage_corrects_only_the_matching_latest_request(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    for request_id, input_tokens in (("request-one", 4_200), ("request-two", 7_300)):
        store.append_event(
            session["id"],
            turn_id=turn["id"],
            run_id=attempt["run_id"],
            attempt_id=attempt["id"],
            event_type="request_budget",
            status="accepted",
            payload={
                "model_request_id": request_id,
                "provider": "test-provider",
                "model": "test-model",
                "context_window": 32_000,
                "estimated_input_tokens": input_tokens,
                "output_reserve": 2_000,
                "safety_reserve": 512,
                "measurement_source": "local_payload_counter",
                "measurement_algorithm": "context_token_estimator_v1",
            },
        )

    store.append_event(
        session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        event_type="context_dispatched",
        status="dispatched",
        payload={"model_request_id": "request-two", "request_ordinal": 1},
    )

    corrected = store.append_event(
        session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        event_type="context_usage",
        status="corrected",
        payload={"model_request_id": "request-two", "input_tokens": 8_125, "output_tokens": 900},
    )
    stale = store.append_event(
        session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        event_type="context_usage",
        status="corrected",
        payload={"model_request_id": "request-one", "input_tokens": 4_500, "output_tokens": 700},
    )

    reopened = AgentStore(StoryStateStore(tmp_path, project_id=store.project_id))
    timeline = reopened.get_event_recovery_snapshot(session["id"])["timeline"]
    context_state = timeline["context_state"]

    assert context_state["revision"] == 4
    assert context_state["model_request_id"] == "request-two"
    assert context_state["used_input_tokens"] == 8_125
    assert context_state["measurement_source"] == "provider_usage"
    assert corrected["payload"]["context_state"] == context_state
    assert "context_state" not in stale["payload"]


def test_projected_request_reduces_context_state_at_the_dispatch_boundary(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    store.append_event(
        session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        event_type="request_budget",
        status="accepted",
        payload={
            "model_request_id": "compressed-request",
            "provider": "test-provider",
            "model": "test-model",
            "context_window": 32_000,
            "estimated_input_tokens": 5_200,
            "pre_projection_input_tokens": 27_400,
            "projection_applied": True,
            "checkpoint_version": 3,
            "output_reserve": 2_000,
            "safety_reserve": 512,
            "measurement_source": "local_payload_counter",
            "measurement_algorithm": "context_token_estimator_v1",
        },
    )

    context_state = store.get_event_recovery_snapshot(session["id"])["timeline"]["context_state"]

    assert context_state["state"] == "projected"
    assert context_state["used_input_tokens"] == 5_200
    assert context_state["before_compression_tokens"] == 27_400
    assert context_state["after_compression_tokens"] == 5_200
    assert context_state["checkpoint_version"] == 3


def test_append_event_uses_the_durable_watermark_without_rescanning_rows(tmp_path, monkeypatch):
    store, session, turn, attempt = _event_world(tmp_path)
    first = _append(store, session, turn, attempt, "run_started")
    statements: list[str] = []
    connect = store.story_store._connect

    def traced_connect():
        connection = connect()
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(store.story_store, "_connect", traced_connect)
    second = _append(store, session, turn, attempt, "model_started")

    assert second["sequence"] == first["sequence"] + 1
    assert not any("MAX(sequence)" in statement for statement in statements), statements


def test_recovery_snapshot_contains_the_complete_session_turn_projection(tmp_path):
    store, session, turn, _attempt = _event_world(tmp_path)
    base_created_at = datetime.fromisoformat(turn["created_at"])
    with store._connect() as connection:
        turn_rows = []
        for index in range(101):
            created_at = (base_created_at + timedelta(seconds=index + 1)).isoformat()
            turn_rows.append(
                (
                    f"history-turn-{index:03d}",
                    session["id"],
                    store.project_id,
                    f"history-request-{index:03d}",
                    f"第 {index} 条",
                    created_at,
                    created_at,
                )
            )
        connection.executemany(
            """INSERT INTO agent_v2_turns(
                id, session_id, project_id, request_id, prompt, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'succeeded', ?, ?)""",
            turn_rows,
        )

    snapshot = store.get_event_recovery_snapshot(session["id"])

    assert len(snapshot["timeline"]["turns"]) == 102
    assert snapshot["timeline"]["turns"][0]["prompt"] == "继续写作"
    assert snapshot["timeline"]["turns"][-1]["prompt"] == "第 100 条"


def test_recovery_snapshot_refuses_more_than_the_hard_turn_limit(tmp_path):
    store, session, turn, _attempt = _event_world(tmp_path)
    base_created_at = datetime.fromisoformat(turn["created_at"])
    with store._connect() as connection:
        rows = []
        for index in range(1000):
            created_at = (base_created_at + timedelta(seconds=index + 1)).isoformat()
            rows.append(
                (
                    f"overflow-turn-{index:04d}",
                    session["id"],
                    store.project_id,
                    f"overflow-request-{index:04d}",
                    f"第 {index} 条超限历史",
                    created_at,
                    created_at,
                )
            )
        connection.executemany(
            """INSERT INTO agent_v2_turns(
                id, session_id, project_id, request_id, prompt, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'succeeded', ?, ?)""",
            rows,
        )

    with pytest.raises(AgentConflict, match="1000-turn limit"):
        store.get_event_recovery_snapshot(session["id"])


def test_recovery_snapshot_refuses_to_serialize_more_than_ten_mib(tmp_path):
    store, session, turn, _attempt = _event_world(tmp_path)
    oversized_text = "雪" * 50_000
    assert 75 * len(oversized_text.encode("utf-8")) > MAX_AGENT_EVENT_SNAPSHOT_BYTES
    base_created_at = datetime.fromisoformat(turn["created_at"])
    with store._connect() as connection:
        connection.executemany(
            """INSERT INTO agent_v2_turns(
                id, session_id, project_id, request_id, prompt, status,
                assistant_text, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'succeeded', ?, ?, ?)""",
            [
                (
                    f"oversized-turn-{index:03d}",
                    session["id"],
                    store.project_id,
                    f"oversized-request-{index:03d}",
                    f"第 {index} 条",
                    oversized_text,
                    (base_created_at + timedelta(seconds=index + 1)).isoformat(),
                    (base_created_at + timedelta(seconds=index + 1)).isoformat(),
                )
                for index in range(75)
            ],
        )

    with pytest.raises(AgentConflict, match="10 MiB safety limit"):
        store.get_event_recovery_snapshot(session["id"])


def test_deleted_event_sequences_are_not_reused(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    first = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "旧"})
    with store._connect() as connection:
        connection.execute(
            "DELETE FROM agent_v2_events WHERE project_id = ? AND session_id = ?",
            (store.project_id, session["id"]),
        )

    later = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "新"})

    assert later["sequence"] == first["sequence"] + 1


def test_retention_dry_run_reports_storage_and_compaction_requires_protocol_gate(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    _finish_turn(store, turn)
    _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "可压缩"})
    protected = _append(store, session, turn, attempt, "artifact_applied", {"artifact_id": "keep-me"})

    preview = store.compact_agent_events(session["id"], through_sequence=protected["sequence"])

    assert preview["dry_run"] is True
    assert preview["candidate_event_count"] == 1
    assert preview["deleted_event_count"] == 0
    assert preview["storage_before"]["page_count"] > 0
    with pytest.raises(AgentConflict, match="protocol"):
        store.compact_agent_events(
            session["id"],
            through_sequence=protected["sequence"],
            dry_run=False,
        )


def test_expired_cursor_recovers_from_atomic_snapshot_and_preserves_audit_rows(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    _finish_turn(store, turn, "已持久正文")
    delta = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "旧增量"})
    audit = _append(store, session, turn, attempt, "artifact_applied", {"artifact_id": "artifact-kept"})
    old_cursor = store.make_event_cursor(session["id"], delta["sequence"])

    result = store.compact_agent_events(
        session["id"],
        through_sequence=audit["sequence"],
        dry_run=False,
        compatibility_version=1,
    )

    assert result["deleted_event_count"] == 1
    assert store.list_events(session["id"], public=False)[0]["id"] == audit["id"]
    with pytest.raises(AgentConflict) as caught:
        store.resolve_event_cursor(session["id"], old_cursor)
    recovery = caught.value.recovery
    assert recovery["timeline"]["last_sequence"] == audit["sequence"]
    assert recovery["timeline"]["turns"][0]["id"] == turn["id"]
    assert recovery["timeline"]["turns"][0]["assistant_text"] == "已持久正文"
    assert recovery["compatibility_gate_satisfied"] is True
    with pytest.raises(AgentConflict, match="expired"):
        store.resolve_event_stream_position(session["id"], after=audit["sequence"])
    with pytest.raises(AgentConflict, match="expired"):
        store.resolve_event_stream_position(session["id"], after=0)


def test_failed_compaction_rolls_back_snapshot_and_deletion(tmp_path, monkeypatch):
    store, session, turn, attempt = _event_world(tmp_path)
    _finish_turn(store, turn)
    event = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "保留"})
    before = store.get_event_recovery_snapshot(session["id"])

    def crash():
        raise RuntimeError("injected crash after delete")

    monkeypatch.setattr(store, "_after_event_compaction_delete", crash)
    with pytest.raises(RuntimeError, match="injected crash"):
        store.compact_agent_events(
            session["id"],
            through_sequence=event["sequence"],
            dry_run=False,
            compatibility_version=1,
        )

    assert store.list_events(session["id"], public=False)[0]["sequence"] == event["sequence"]
    after = store.get_event_recovery_snapshot(session["id"])
    assert after["watermark"] == before["watermark"]
    assert after["earliest_replayable_sequence"] == before["earliest_replayable_sequence"]
    with store._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_event_snapshots WHERE project_id = ? AND session_id = ?",
            (store.project_id, session["id"]),
        ).fetchone()[0] == 0


def test_event_cursor_cannot_be_reused_for_another_session(tmp_path):
    store, first_session, turn, attempt = _event_world(tmp_path)
    event = _append(store, first_session, turn, attempt, "assistant_message_delta")
    cursor = store.make_event_cursor(first_session["id"], event["sequence"])
    second = store.create_session()

    with pytest.raises(ValueError, match="session"):
        store.resolve_event_cursor(second["id"], cursor)

    other_project = AgentStore(StoryStateStore(tmp_path, project_id="beta"))
    foreign_session = other_project.create_session()
    with pytest.raises(ValueError, match="project"):
        other_project.resolve_event_cursor(foreign_session["id"], cursor)


def test_event_cursor_project_binding_is_checked_before_epoch_resolution(tmp_path):
    store, session, _turn, _attempt = _event_world(tmp_path, "alpha")
    epoch = store.get_event_recovery_snapshot(session["id"])["epoch"]
    cursor = store._encode_event_cursor("beta", session["id"], epoch, 0)

    with pytest.raises(ValueError, match="project"):
        store.resolve_event_cursor(session["id"], cursor)


def test_active_or_unresolved_turns_block_event_compaction(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "partial"})
    store.update_turn(
        turn["id"],
        status="waiting_user",
        pending_interaction={"kind": "approval", "interaction_id": "approval-1"},
    )

    preview = store.compact_agent_events(session["id"])

    assert preview["candidate_event_count"] == 0
    assert preview["cleanup_blocked_reason"] == "active_or_unresolved_turn"
    assert store.list_events(session["id"], public=False)[0]["type"] == "assistant_message_delta"


def test_compaction_serializes_a_new_event_after_its_snapshot_watermark(tmp_path, monkeypatch):
    store, session, turn, attempt = _event_world(tmp_path)
    _finish_turn(store, turn, "快照正文")
    concurrent_store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    first = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "压缩"})
    started = threading.Event()
    appended = []

    def write_after_snapshot():
        started.set()
        appended.append(_append(concurrent_store, session, turn, attempt, "run_finished"))

    worker = threading.Thread(target=write_after_snapshot)
    monkeypatch.setattr(store, "_after_event_compaction_delete", worker.start)
    result = store.compact_agent_events(
        session["id"],
        through_sequence=first["sequence"],
        dry_run=False,
        compatibility_version=1,
    )
    assert started.wait(1)
    worker.join(timeout=2)

    assert not worker.is_alive()
    assert result["snapshot_watermark"] == first["sequence"]
    assert result["storage_after"]["freelist_pages"] >= result["storage_before"]["freelist_pages"]
    assert "file_size_bytes" in result["storage_after"]
    assert appended[0]["sequence"] == first["sequence"] + 1
    recovery = store.get_event_recovery_snapshot(session["id"])
    assert recovery["watermark"] == appended[0]["sequence"]
    with store._connect() as connection:
        checkpoint = connection.execute(
            "SELECT watermark FROM agent_v2_event_snapshots WHERE project_id = ? AND session_id = ?",
            (store.project_id, session["id"]),
        ).fetchone()
    assert checkpoint["watermark"] == first["sequence"]


def test_v8_upgrade_backfills_sequence_state_without_rewriting_events(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    prior = _append(store, session, turn, attempt, "run_started")
    with store._connect() as connection:
        connection.execute("DROP TABLE agent_v2_event_snapshots")
        connection.execute("DROP TABLE agent_v2_event_state")
        connection.execute("DROP TABLE agent_v2_context_checkpoints")
        connection.execute("DROP TABLE IF EXISTS agent_v2_context_compression_revisions")
        connection.execute("DROP TABLE agent_v2_context_compressions")
        connection.execute("DROP TABLE agent_v2_context_preparations")
        # v13/v14 tables belong to the same rewind: leaving them behind makes the
        # preflight guard read "partially upgraded" and skip the chain under test.
        connection.execute("DROP TABLE IF EXISTS agent_v2_answer_feedback")
        connection.execute("DROP TABLE IF EXISTS agent_v2_author_confirmations")
        connection.execute("DROP TABLE IF EXISTS agent_v2_chapter_drafts")
        connection.execute("DROP TABLE IF EXISTS agent_v2_chapter_draft_segments")
        connection.execute("DROP TABLE IF EXISTS agent_v2_transcript_entries")
        connection.execute("DROP TABLE IF EXISTS agent_v2_transcript_chunks")
        connection.execute("DROP TABLE IF EXISTS agent_v2_transcript_snapshots")
        connection.execute("DROP TABLE IF EXISTS agent_v2_submissions")
        connection.execute("DROP TABLE agent_v2_session_summaries")
        connection.execute("DROP TABLE agent_v2_history_messages")
        connection.execute("DROP TABLE agent_v2_history_terms")
        connection.execute("DROP TABLE agent_v2_history_index_state")
        connection.execute("DROP TABLE agent_v2_history_search_fts")
        connection.execute("DROP INDEX idx_agent_v2_sessions_project_id")
        connection.execute("UPDATE agent_v2_schema_meta SET schema_version = 8 WHERE id = 1")
        connection.execute("DROP TABLE IF EXISTS agent_v2_child_runs")
        # v24 的溯源列同样属于「那个版本不可能有」的东西：留着它，preflight 会正确地拒绝这份
        # 自相矛盾的输入，被测的迁移链就跑不到。
        segment_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_draft_segments")'
            ).fetchall()
        }
        for column in ("turn_id", "attempt_id", "operation_id"):
            if column in segment_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_draft_segments DROP COLUMN {column}"
                )
        draft_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_drafts")'
            ).fetchall()
        }
        # 先拆掉依赖这一列的索引，否则 SQLite 会拒绝 DROP COLUMN
        # （error in index idx_agent_v2_chapter_drafts_task after drop column）。
        connection.execute("DROP INDEX IF EXISTS idx_agent_v2_chapter_drafts_task")
        for column in ("writing_task_id", "draft_version"):
            if column in draft_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_drafts DROP COLUMN {column}"
                )

    upgraded = AgentStore(store.story_store)
    recovery = upgraded.get_event_recovery_snapshot(session["id"])
    with upgraded._connect() as connection:
        connection.execute(
            "DELETE FROM agent_v2_events WHERE project_id = ? AND session_id = ?",
            (upgraded.project_id, session["id"]),
        )
    next_event = _append(upgraded, session, turn, attempt, "run_finished")

    assert recovery["watermark"] == prior["sequence"]
    assert next_event["sequence"] == prior["sequence"] + 1
    assert recovery["epoch"]


def test_compaction_is_project_scoped(tmp_path):
    alpha, alpha_session, alpha_turn, alpha_attempt = _event_world(tmp_path, "alpha")
    beta, beta_session, beta_turn, beta_attempt = _event_world(tmp_path, "beta")
    _finish_turn(alpha, alpha_turn)
    _finish_turn(beta, beta_turn)
    alpha_event = _append(alpha, alpha_session, alpha_turn, alpha_attempt, "assistant_message_delta")
    beta_event = _append(beta, beta_session, beta_turn, beta_attempt, "assistant_message_delta")

    alpha.compact_agent_events(
        alpha_session["id"],
        through_sequence=alpha_event["sequence"],
        dry_run=False,
        compatibility_version=1,
    )

    assert alpha.list_events(alpha_session["id"]) == []
    assert beta.list_events(beta_session["id"])[0]["sequence"] == beta_event["sequence"]


def test_backup_restore_keeps_snapshot_watermark_and_resumable_tail(tmp_path):
    store, session, turn, attempt = _event_world(tmp_path)
    _finish_turn(store, turn, "备份中的完整回答")
    compacted = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "旧流"})
    store.compact_agent_events(
        session["id"],
        through_sequence=compacted["sequence"],
        dry_run=False,
        compatibility_version=1,
    )
    tail = _append(store, session, turn, attempt, "run_finished")
    old_cursor = store.make_event_cursor(session["id"], compacted["sequence"])

    notes = store.story_store.vault_root / ".storyide" / "projects" / "alpha" / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    backup = tmp_path / "event-recovery.zip"
    create_story_backup(store.story_store, notes, backup)
    restored_root = tmp_path / "restored-event-recovery"
    restore_story_backup(backup, restored_root, project_id="alpha")
    restored = AgentStore(StoryStateStore(restored_root, project_id="alpha"))

    snapshot = restored.get_event_recovery_snapshot(session["id"])
    assert snapshot["snapshot_watermark"] == compacted["sequence"]
    assert snapshot["watermark"] == tail["sequence"]
    assert snapshot["epoch"] == store.get_event_recovery_snapshot(session["id"])["epoch"]
    assert restored.resolve_event_cursor(session["id"], old_cursor) == compacted["sequence"]
    assert restored.list_events(session["id"], after=compacted["sequence"])[0]["sequence"] == tail["sequence"]
    assert snapshot["timeline"]["turns"][0]["assistant_text"] == "备份中的完整回答"


def test_recovery_route_scopes_sessions_and_returns_a_recovery_snapshot(recovery_api):
    client, provider = recovery_api
    store = AgentStore(provider("alpha"))
    session = store.create_session()

    own = client.get(f"/api/agent/sessions/{session['id']}/events/recovery?project_id=alpha")
    foreign = client.get(f"/api/agent/sessions/{session['id']}/events/recovery?project_id=beta")

    assert own.status_code == 200, own.text
    assert own.json()["protocol_version"] == 1
    assert own.json()["session_id"] == session["id"]
    assert own.json()["timeline"]["last_sequence"] == own.json()["watermark"] == 0
    assert own.json()["automatic_cleanup_enabled"] is False
    assert foreign.status_code == 404


def test_retention_preview_route_measures_without_mutating(recovery_api):
    client, provider = recovery_api
    store = AgentStore(provider("alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="preview-api", prompt="preview")
    attempt = store.get_attempt(turn["current_attempt_id"])
    assert attempt is not None
    _finish_turn(store, turn)
    event = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "candidate"})

    preview = client.get(
        f"/api/agent/sessions/{session['id']}/events/retention-preview"
        f"?project_id=alpha&through_sequence={event['sequence']}"
    )

    assert preview.status_code == 200, preview.text
    assert preview.json()["dry_run"] is True
    assert preview.json()["candidate_event_count"] == 1
    assert preview.json()["deleted_event_count"] == 0
    assert preview.json()["storage_before"]["page_size_bytes"] > 0
    assert store.list_events(session["id"])[0]["sequence"] == event["sequence"]
    with store._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_v2_event_snapshots WHERE project_id = ? AND session_id = ?",
            (store.project_id, session["id"]),
        ).fetchone()[0] == 0


def test_healthy_event_stream_preflight_does_not_build_recovery_timeline(
    recovery_api, monkeypatch
):
    client, provider = recovery_api
    store = AgentStore(provider("alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="stream-preflight", prompt="继续")
    attempt = store.get_attempt(turn["current_attempt_id"])
    assert attempt is not None
    first = _append(store, session, turn, attempt, "run_started")
    event = _append(store, session, turn, attempt, "model_started")
    cursor = store.make_event_cursor(session["id"], first["sequence"])
    stream_args = {}

    def unexpected_timeline(*_args, **_kwargs):
        raise AssertionError("healthy stream preflight built a full recovery timeline")

    async def one_event(_self, _project_id, _session_id, *, after=0, cursor=None):
        stream_args.update(after=after, cursor=cursor)
        yield event

    monkeypatch.setattr(AgentStore, "_timeline_at_connection", unexpected_timeline)
    monkeypatch.setattr(AgentService, "events_stream", one_event)

    response = client.get(
        f"/api/agent/sessions/{session['id']}/events/stream?project_id=alpha&cursor={cursor}",
        headers={"x-agent-event-protocol": "1"},
    )

    assert response.status_code == 200, response.text
    assert "event: model_started" in response.text
    assert stream_args == {"after": first["sequence"], "cursor": cursor}
    assert f"id: {store.make_event_cursor(session['id'], event['sequence'])}" in response.text


def test_stream_rejects_an_expired_cursor_with_a_snapshot_recovery_dto(recovery_api):
    client, provider = recovery_api
    store = AgentStore(provider("alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="expired-api", prompt="继续")
    attempt = store.get_attempt(turn["current_attempt_id"])
    assert attempt is not None
    _finish_turn(store, turn)
    event = _append(store, session, turn, attempt, "assistant_message_delta", {"text_delta": "压缩正文"})
    stale = store.make_event_cursor(session["id"], event["sequence"] - 1)
    store.compact_agent_events(
        session["id"],
        through_sequence=event["sequence"],
        dry_run=False,
        compatibility_version=1,
    )

    response = client.get(
        f"/api/agent/sessions/{session['id']}/events/stream?project_id=alpha&cursor={stale}",
        headers={"x-agent-event-protocol": "1"},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "event_cursor_expired"
    assert response.json()["detail"]["recovery"]["timeline"]["last_sequence"] == event["sequence"]


def test_list_agent_events_skips_timeline_and_turn_queries(recovery_api, monkeypatch):
    client, provider = recovery_api
    store = AgentStore(provider("alpha"))
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="events-only-1", prompt="一")
    attempt = store.get_attempt(turn["current_attempt_id"])
    assert attempt is not None
    ev1 = _append(store, session, turn, attempt, "run_started")
    ev2 = _append(store, session, turn, attempt, "model_started")
    ev3 = _append(store, session, turn, attempt, "run_finished")
    _finish_turn(store, turn)

    def forbidden_timeline(*_args, **_kwargs):
        raise AssertionError("GET /events must not call get_timeline()")

    monkeypatch.setattr(AgentStore, "get_timeline", forbidden_timeline)
    monkeypatch.setattr(
        AgentStore,
        "_timeline_at_connection",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("GET /events must not build timeline")),
    )

    executed_sql: list[str] = []
    orig_connect = store._connect

    from contextlib import contextmanager

    @contextmanager
    def tracing_connect():
        with orig_connect() as conn:
            conn.set_trace_callback(executed_sql.append)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    monkeypatch.setattr(store, "_connect", tracing_connect)

    page1 = client.get(
        f"/api/agent/sessions/{session['id']}/events?project_id=alpha&after=0&limit=2"
    )
    assert page1.status_code == 200, page1.text
    body1 = page1.json()
    assert set(body1.keys()) == {"session_id", "events", "last_sequence", "has_more", "next_cursor"}
    assert body1["session_id"] == session["id"]
    assert [e["sequence"] for e in body1["events"]] == [ev1["sequence"], ev2["sequence"]]
    assert body1["last_sequence"] == ev2["sequence"]
    assert body1["has_more"] is True
    assert body1["next_cursor"] == ev2["sequence"]

    page2 = client.get(
        f"/api/agent/sessions/{session['id']}/events?project_id=alpha&after={body1['next_cursor']}&limit=2"
    )
    assert page2.status_code == 200, page2.text
    body2 = page2.json()
    assert [e["sequence"] for e in body2["events"]] == [ev3["sequence"]]
    assert body2["last_sequence"] == ev3["sequence"]
    assert body2["has_more"] is False
    assert body2["next_cursor"] == ev3["sequence"]

    foreign = client.get(
        f"/api/agent/sessions/{session['id']}/events?project_id=beta&after=0&limit=2"
    )
    assert foreign.status_code == 404

    for table in ("agent_v2_turns", "agent_v2_attempts", "agent_v2_child_runs", "agent_v2_answer_feedback"):
        assert not any(table in sql for sql in executed_sql), f"unexpected query against {table}: {executed_sql}"


def test_get_timeline_and_recovery_batch_attempts_without_n_plus_one(tmp_path, monkeypatch):
    from contextlib import contextmanager

    store, session, first_turn, _ = _event_world(tmp_path)
    _finish_turn(store, first_turn, "回答 0")
    turns = [first_turn]
    for idx in range(1, 10):
        turn = store.create_turn(session["id"], request_id=f"batch-turn-{idx}", prompt=f"问题 {idx}")
        _finish_turn(store, turn, f"回答 {idx}")
        turns.append(turn)

    def forbidden_list_attempts(*_args, **_kwargs):
        raise AssertionError("timeline must batch attempts instead of calling list_attempts per turn")

    monkeypatch.setattr(store, "list_attempts", forbidden_list_attempts)

    orig_connect = store._connect
    executed_sql: list[str] = []

    @contextmanager
    def tracing_connect():
        with orig_connect() as conn:
            conn.set_trace_callback(executed_sql.append)
            try:
                yield conn
            finally:
                conn.set_trace_callback(None)

    monkeypatch.setattr(store, "_connect", tracing_connect)

    timeline = store.get_timeline(session["id"])
    attempt_queries_timeline = [
        sql for sql in executed_sql if "agent_v2_attempts" in sql and "SELECT * FROM" in sql.upper()
    ]
    assert len(attempt_queries_timeline) == 1, attempt_queries_timeline
    assert "IN (" in attempt_queries_timeline[0].upper()
    total_attempt_selects = [sql for sql in executed_sql if "agent_v2_attempts" in sql and "SELECT" in sql.upper()]
    assert len(total_attempt_selects) <= 2, total_attempt_selects
    assert len(timeline["turns"]) == 10
    for turn in timeline["turns"]:
        assert len(turn["attempts"]) == 1

    executed_sql.clear()
    snapshot = store.get_event_recovery_snapshot(session["id"])
    attempt_queries_recovery = [
        sql for sql in executed_sql if "agent_v2_attempts" in sql and "SELECT * FROM" in sql.upper()
    ]
    assert len(attempt_queries_recovery) == 1, attempt_queries_recovery
    assert "IN (" in attempt_queries_recovery[0].upper()
    total_recovery_selects = [sql for sql in executed_sql if "agent_v2_attempts" in sql and "SELECT" in sql.upper()]
    assert len(total_recovery_selects) <= 2, total_recovery_selects
    assert len(snapshot["timeline"]["turns"]) == 10
    for turn in snapshot["timeline"]["turns"]:
        assert len(turn["attempts"]) == 1

