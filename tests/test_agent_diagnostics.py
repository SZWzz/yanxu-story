"""N06 diagnostics: durable cancellation milestones and safe run summaries."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_contracts import public_event, public_turn
from backend.agent_core.types import ToolSpec
from backend.agent_diagnostics import AgentDiagnosticsService
from backend.agent_runtime.tool_exposure import build_tool_exposure_manifest
from backend.agent_store import AgentStore
from backend.agent_tool_routing import route_agent_tools
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore


@pytest.fixture()
def api_client(monkeypatch, tmp_path):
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


def _create_api_project(client, project_id: str) -> None:
    response = client.post(
        "/api/story/projects", json={"project_id": project_id, "name": project_id}
    )
    assert response.status_code == 200, response.text


def test_public_agent_projections_do_not_expose_the_private_routing_manifest():
    manifest = {
        "routing_trace": {"attempt_id": "attempt-private", "semantic_decision": {"status": "ready"}},
        "selected_tool_names": ["read_chapter"],
    }
    turn = public_turn({
        "id": "turn-private",
        "context": {"visible_setting": "kept", "_agent_tool_exposure_manifest": manifest},
    })
    event = public_event({
        "id": "event-private",
        "payload": {"summary": "kept", "details": {"exposure_manifest": manifest}},
    })

    assert turn["context"] == {"visible_setting": "kept"}
    assert event["payload"] == {"summary": "kept", "details": {}}


def test_session_diagnostics_projects_only_the_bounded_trace_for_its_attempt(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="routing-diagnostic", prompt="private author text")
    registry = build_story_tool_registry()
    definitions = registry.visible_definitions()
    decision = route_agent_tools("读一下第三章", definitions, mode="routed")
    selected_names = set(decision.tool_names)
    selected_definitions = [item for item in definitions if item.name in selected_names]
    tool_specs = [
        ToolSpec(
            name=item.name,
            description=item.description,
            parameters=item.args_model.model_json_schema(),
            execute=lambda _args: None,
        )
        for item in selected_definitions
    ]
    attempt_id = str(turn["current_attempt_id"])
    trace = {
        "trace_version": 1,
        "attempt_id": attempt_id,
        "routing_mode": "routed",
        "routing_strategy": "rules",
        "semantic_strategy": "rules_only",
        "router_backend": "",
        "policy_version": "agent-intent-v2",
        "catalog_version": "capability-catalog-v2",
        "history_evidence": ["current_author"],
        "rule_matches": [],
        "semantic_decision": {
            "author_phase": "read",
            "status": "rules_only",
            "fallback_reason": "semantic_rules_only",
            "object_domains": ["story.chapter.canon"],
            "candidate_count": 0,
            "candidate_profile_ids": [],
            "candidates_truncated": False,
            "none_offered": False,
            "request_sent": False,
            "request_status": "not_sent",
            "result_source": "not_called",
            "choice": "",
            "confidence": None,
            "probabilities": [],
            "confidence_threshold": None,
            "margin_threshold": None,
            "observed_margin": None,
            "filtered_profiles": [],
            "replaced_weak_profile_ids": [],
            "retained_explicit_profile_ids": [],
        },
        "final": {
            "profile_ids": list(decision.profile_ids),
            "capability_ids": list(decision.capability_ids),
            "tool_names": sorted(decision.tool_names),
        },
        "duration_ms": 2,
        "truncated": False,
    }
    manifest = build_tool_exposure_manifest(
        decision=decision,
        definitions=selected_definitions,
        tool_specs=tool_specs,
        routing_mode="routed",
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id="routing-run",
        selected_tool_names=sorted(selected_names),
        routing_trace=trace,
    )
    store.update_turn(turn["id"], context={"_agent_tool_exposure_manifest": manifest.to_record()})

    report = AgentDiagnosticsService(story).session_report(session["id"])

    assert report["attempts"][0]["routing_trace"]["attempt_id"] == attempt_id
    assert report["attempts"][0]["routing_trace"]["semantic_decision"]["status"] == "rules_only"
    assert "private author text" not in str(report)
    assert "selected_tool_names" not in str(report)


def test_running_cancel_request_is_persisted_once_without_the_author_reason(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="cancel-diagnostic", prompt="write")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="diagnostic-worker")
    assert attempt is not None

    first = store.cancel_attempt(
        attempt["id"], reason="sk-live-secret /Users/alice/private/story.md"
    )
    second = store.cancel_attempt(
        attempt["id"], reason="sk-another-secret /Users/alice/other.md"
    )

    assert first["requested"] is True
    assert first["event"]["type"] == "run_cancel_requested"
    assert second["requested"] is True
    assert second["event"] is None
    events = store.list_events(session["id"], public=False)
    requests = [event for event in events if event["type"] == "run_cancel_requested"]
    assert len(requests) == 1
    assert requests[0]["payload"] == {}
    assert "sk-live-secret" not in str(requests)
    assert "/Users/alice" not in str(requests)


def _insert_event(
    store: AgentStore,
    *,
    session_id: str,
    turn_id: str,
    attempt_id: str,
    event_type: str,
    status: str,
    created_at: str,
    payload: dict | None = None,
) -> None:
    attempt = store.get_attempt(attempt_id)
    assert attempt is not None
    with store._lock, store._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        store._append_event_connection(
            connection,
            session_id,
            turn_id=turn_id,
            run_id=str(attempt["run_id"]),
            attempt_id=attempt_id,
            event_type=event_type,
            status=status,
            payload=payload or {},
            created_at=created_at,
        )


def test_session_report_is_bounded_to_safe_milestones_and_keeps_unknown_usage_unknown(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService

    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn = store.create_turn(
        session["id"], request_id="diagnostic-safe", prompt="sk-prompt-secret /Users/alice/draft.md"
    )
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="diagnostic-worker")
    assert attempt is not None
    operation = store.create_operation(
        operation_id="operation-diagnostic-safe",
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        tool_call_id="call-1",
        tool_name="write_chapter",
        args_hash="hash",
        preview={"nested": {"token": "sk-preview-secret", "path": "/Users/alice/private.md"}},
    )
    start = datetime(2026, 9, 30, 0, 0, tzinfo=timezone.utc)
    stamp = lambda delta: (start + delta).isoformat(timespec="microseconds")
    _insert_event(
        store,
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        event_type="run_queued",
        status="queued",
        created_at=stamp(timedelta(0)),
    )
    _insert_event(
        store,
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        event_type="run_started",
        status="running",
        created_at=stamp(timedelta(seconds=1)),
    )
    _insert_event(
        store,
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        event_type="assistant_message_delta",
        status="running",
        created_at=stamp(timedelta(seconds=1, milliseconds=500)),
        payload={"text_delta": "sk-event-secret /Users/alice/answer.md"},
    )
    store.cancel_attempt(
        attempt["id"], reason="sk-cancel-secret /Users/alice/cancelled.md"
    )
    store.finalize_terminal(
        attempt_id=attempt["id"],
        status="canceled",
        worker_id="diagnostic-worker",
        lease_token=attempt["lease_token"],
        error_code="canceled",
        error_message="sk-error-secret /Users/alice/failure.md",
    )
    with store._lock, store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET created_at = ?, started_at = ?, completed_at = ?, "
            "error_message = ?, usage_json = NULL WHERE id = ? AND project_id = ?",
            (
                stamp(timedelta(0)),
                stamp(timedelta(seconds=1)),
                stamp(timedelta(seconds=3)),
                "sk-attempt-secret /Users/alice/attempt.md",
                attempt["id"],
                story.project_id,
            ),
        )
        connection.execute(
            "UPDATE agent_v2_turns SET prompt = ?, assistant_text = ?, context_json = ?, "
            "error_message = ? WHERE id = ? AND project_id = ?",
            (
                "sk-turn-secret /Users/alice/prompt.md",
                "sk-answer-secret /Users/alice/answer.md",
                json.dumps({"nested": {"key": "sk-context-secret", "path": "/Users/alice/context.md"}}),
                "sk-turn-error-secret /Users/alice/turn.md",
                turn["id"],
                story.project_id,
            ),
        )
        connection.execute(
            "UPDATE agent_v2_events SET created_at = ? WHERE attempt_id = ? AND type = 'run_cancel_requested'",
            (stamp(timedelta(seconds=2)), attempt["id"]),
        )
        connection.execute(
            "UPDATE agent_v2_events SET created_at = ? WHERE attempt_id = ? AND type = 'run_canceled'",
            (stamp(timedelta(seconds=3)), attempt["id"]),
        )
        connection.execute(
            "UPDATE agent_v2_operations SET preview_json = ?, result_json = ?, error_json = ? "
            "WHERE operation_id = ? AND project_id = ?",
            (
                json.dumps({"nested": {"token": "sk-op-secret", "path": "/Users/alice/preview.md"}}),
                json.dumps({"token": "sk-result-secret", "path": "/Users/alice/result.md"}),
                json.dumps({"message": "sk-operation-error /Users/alice/error.md"}),
                operation["operation_id"],
                story.project_id,
            ),
        )

    report = AgentDiagnosticsService(story).session_report(session["id"])

    assert report["project_id"] == "alpha"
    assert report["attempts_truncated"] is False
    summary = report["attempts"][0]
    assert summary["timing"] == {
        "queue_ms": 1000,
        "run_ms": 2000,
        "first_text_ms": 500,
        "clock_anomaly": False,
    }
    assert summary["cancellation"] == {"state": "converged", "convergence_ms": 1000}
    assert summary["usage"]["state"] == "unknown"
    assert summary["usage"]["input_tokens"] is None
    assert summary["usage"]["cost"] is None
    assert summary["operations"] == [
        {"operation_id": operation["operation_id"], "status": "planned"}
    ]
    assert [event["type"] for event in summary["milestones"]] == [
        "run_queued",
        "run_started",
        "assistant_message_delta",
        "run_cancel_requested",
        "run_canceled",
    ]
    serialized = json.dumps(report, ensure_ascii=False)
    for sensitive in (
        "sk-prompt-secret",
        "sk-preview-secret",
        "sk-cancel-secret",
        "sk-error-secret",
        "sk-event-secret",
        "sk-context-secret",
        "sk-op-secret",
        "sk-result-secret",
        "sk-operation-error",
        "/Users/alice",
    ):
        assert sensitive not in serialized


def test_session_report_marks_backwards_timestamps_as_clock_anomalies(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService

    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="clock-anomaly", prompt="check time")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="diagnostic-worker")
    assert attempt is not None
    with store._lock, store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET created_at = ?, started_at = ?, completed_at = ? "
            "WHERE id = ? AND project_id = ?",
            (
                "2026-09-30T00:00:03+00:00",
                "2026-09-30T00:00:02+00:00",
                "2026-09-30T00:00:01+00:00",
                attempt["id"],
                story.project_id,
            ),
        )

    report = AgentDiagnosticsService(story).session_report(session["id"])

    assert report["attempts"][0]["timing"]["clock_anomaly"] is True
    assert report["attempts"][0]["timing"]["queue_ms"] is None
    assert report["attempts"][0]["timing"]["run_ms"] is None


def test_session_report_marks_event_clock_regression_even_when_attempt_rows_are_ordered(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService

    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="event-clock-anomaly", prompt="check event clock")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="diagnostic-worker")
    assert attempt is not None
    base = datetime.now(timezone.utc) - timedelta(seconds=10)
    stamp = lambda delta: (base + delta).isoformat(timespec="microseconds")
    _insert_event(
        store,
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        event_type="run_queued",
        status="queued",
        created_at=stamp(timedelta(seconds=2)),
    )
    _insert_event(
        store,
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        event_type="run_started",
        status="running",
        created_at=stamp(timedelta(seconds=1)),
    )
    with store._lock, store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET created_at = ?, started_at = ?, completed_at = ? "
            "WHERE id = ? AND project_id = ?",
            (
                stamp(timedelta(0)),
                stamp(timedelta(seconds=3)),
                stamp(timedelta(seconds=5)),
                attempt["id"],
                story.project_id,
            ),
        )

    report = AgentDiagnosticsService(story).session_report(session["id"])

    assert report["attempts"][0]["timing"]["clock_anomaly"] is True


def test_many_text_deltas_cannot_push_lifecycle_milestones_out_of_the_report(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService

    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="many-deltas", prompt="large output")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="diagnostic-worker")
    assert attempt is not None
    start = datetime(2026, 9, 30, 0, 0, tzinfo=timezone.utc)
    stamp = lambda delta: (start + delta).isoformat(timespec="microseconds")
    rows = [
        (1, "run_queued", "queued", stamp(timedelta(0)), "{}"),
        (2, "run_started", "running", stamp(timedelta(seconds=1)), "{}"),
    ]
    rows.extend(
        (
            sequence,
            "assistant_message_delta",
            "running",
            stamp(timedelta(seconds=1, milliseconds=500)),
            json.dumps({"text_delta": f"chunk-{sequence}"}),
        )
        for sequence in range(3, 1103)
    )
    rows.append((1103, "run_finished", "succeeded", stamp(timedelta(seconds=3)), "{}"))
    with store._lock, store._connect() as connection:
        connection.executemany(
            """
            INSERT INTO agent_v2_events
            (session_id, project_id, turn_id, run_id, attempt_id, sequence, type, status, created_at, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    session["id"],
                    story.project_id,
                    turn["id"],
                    attempt["run_id"],
                    attempt["id"],
                    sequence,
                    event_type,
                    status,
                    created_at,
                    payload,
                )
                for sequence, event_type, status, created_at, payload in rows
            ],
        )
        connection.execute(
            "UPDATE agent_v2_attempts SET status = 'succeeded', started_at = ?, completed_at = ? "
            "WHERE id = ? AND project_id = ?",
            (stamp(timedelta(seconds=1)), stamp(timedelta(seconds=3)), attempt["id"], story.project_id),
        )

    report = AgentDiagnosticsService(story).session_report(session["id"])
    summary = report["attempts"][0]

    assert report["milestones_truncated"] is False
    assert [event["type"] for event in summary["milestones"]] == [
        "run_queued",
        "run_started",
        "assistant_message_delta",
        "run_finished",
    ]
    assert summary["timing"]["first_text_ms"] == 500


def test_diagnostics_rejects_a_session_owned_by_another_project(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta_session = AgentStore(beta).create_session()

    with pytest.raises(KeyError, match="agent session not found"):
        AgentDiagnosticsService(alpha).session_report(beta_session["id"])


def test_report_counts_recovery_as_unknown_and_keeps_global_capacity_identity_free(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService
    from backend.story_jobs import DurableJobService

    alpha_story = StoryStateStore(tmp_path, project_id="alpha")
    alpha_store = AgentStore(alpha_story)
    alpha_session = alpha_store.create_session()

    beta_story = StoryStateStore(tmp_path, project_id="beta")
    beta_store = AgentStore(beta_story)
    beta_session = beta_store.create_session()
    beta_turn = beta_store.create_turn(
        beta_session["id"], request_id="foreign-active", prompt="never returned"
    )
    beta_attempt = beta_store.claim_attempt(
        beta_turn["current_attempt_id"], worker_id="foreign-worker"
    )
    assert beta_attempt is not None
    queued_job = DurableJobService(beta_story).enqueue(
        task="audit", input={"prompt": "also not returned"}, idempotency_key="diag-capacity"
    )

    report = AgentDiagnosticsService(alpha_story).session_report(alpha_session["id"])

    assert report["capacity"]["occupancy"]["global"] == {"active": 1, "queued": 1}
    assert report["capacity"]["occupancy"]["project"] == {"active": 0, "queued": 0}
    assert report["capacity"]["occupancy"]["session"] == {"active": 0, "queued": 0}
    serialized = json.dumps(report)
    for foreign_id in (beta_session["id"], beta_turn["id"], beta_attempt["id"], queued_job["id"]):
        assert foreign_id not in serialized


def test_report_counts_restarted_unknown_attempts_without_relabeling_them_as_success(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService

    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="restart-unknown", prompt="restore safely")
    attempt = store.claim_attempt(turn["current_attempt_id"], worker_id="diagnostic-worker")
    assert attempt is not None
    store.finalize_terminal(
        attempt_id=attempt["id"],
        status="outcome_unknown",
        worker_id="diagnostic-worker",
        lease_token=attempt["lease_token"],
        error_code="service_restarted",
        error_message="worker disappeared",
    )

    report = AgentDiagnosticsService(story).session_report(session["id"])

    assert report["recovery_count"] == 1
    assert report["attempts"][0]["status"] == "outcome_unknown"
    assert report["attempts"][0]["recovered_after_restart"] is True
    assert report["attempts"][0]["recovered_after_lease_expiry"] is False
    assert report["attempts"][0]["usage"]["state"] == "unknown"


def test_report_distinguishes_lease_expired_from_service_restarted(tmp_path):
    from backend.agent_diagnostics import AgentDiagnosticsService

    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    turn_restart = store.create_turn(session["id"], request_id="diag-restart", prompt="restart")
    attempt_restart = store.claim_attempt(turn_restart["current_attempt_id"], worker_id="w1")
    assert attempt_restart is not None
    store.finalize_terminal(
        attempt_id=attempt_restart["id"],
        status="outcome_unknown",
        worker_id="w1",
        lease_token=attempt_restart["lease_token"],
        error_code="service_restarted",
        error_message="service restarted",
    )

    turn_lease = store.create_turn(session["id"], request_id="diag-lease", prompt="lease")
    attempt_lease = store.claim_attempt(turn_lease["current_attempt_id"], worker_id="w1")
    assert attempt_lease is not None
    store.finalize_terminal(
        attempt_id=attempt_lease["id"],
        status="outcome_unknown",
        worker_id="w1",
        lease_token=attempt_lease["lease_token"],
        error_code="lease_expired",
        error_message="lease expired",
    )

    report = AgentDiagnosticsService(story).session_report(session["id"])
    by_attempt = {item["attempt_id"]: item for item in report["attempts"]}

    assert report["recovery_count"] == 2
    assert by_attempt[attempt_restart["id"]]["recovered_after_restart"] is True
    assert by_attempt[attempt_restart["id"]]["recovered_after_lease_expiry"] is False
    assert by_attempt[attempt_lease["id"]]["recovered_after_restart"] is False
    assert by_attempt[attempt_lease["id"]]["recovered_after_lease_expiry"] is True


def test_diagnostics_read_failure_does_not_block_durable_turn_creation(tmp_path, monkeypatch):
    from backend.agent_diagnostics import AgentDiagnosticsService

    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    diagnostics = AgentDiagnosticsService(story)
    original_connect = story._connect

    def broken_read():
        raise OSError("diagnostics storage unavailable")

    monkeypatch.setattr(story, "_connect", broken_read)
    with pytest.raises(OSError, match="diagnostics storage unavailable"):
        diagnostics.session_report(session["id"])
    monkeypatch.setattr(story, "_connect", original_connect)

    turn = store.create_turn(session["id"], request_id="write-still-works", prompt="继续写")
    assert turn["status"] == "queued"


def test_diagnostics_http_route_is_project_scoped_and_read_only(api_client, tmp_path):
    _create_api_project(api_client, "alpha")
    _create_api_project(api_client, "beta")
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta_store = AgentStore(beta)
    beta_session = beta_store.create_session()
    before = beta_store.get_timeline(beta_session["id"])

    own = api_client.get(
        f"/api/agent/sessions/{beta_session['id']}/diagnostics?project_id=beta"
    )
    foreign = api_client.get(
        f"/api/agent/sessions/{beta_session['id']}/diagnostics?project_id=alpha"
    )

    assert own.status_code == 200, own.text
    assert own.json()["project_id"] == "beta"
    after = beta_store.get_timeline(beta_session["id"])
    assert after["last_sequence"] == before["last_sequence"]
    assert foreign.status_code == 404
    assert foreign.json()["detail"] == "agent session not found"
