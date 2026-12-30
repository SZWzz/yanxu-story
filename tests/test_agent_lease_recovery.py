"""AW06 controlled-clock coverage for bounded expired-lease recovery."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.story_state import StoryStateStore


def test_service_rechecks_a_lease_that_expires_after_first_project_access(tmp_path, monkeypatch):
    """A first access before expiry must not permanently exempt the lease from recovery."""
    current = [datetime(2026, 10, 7, 1, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr("backend.agent_store._now", lambda: current[0].isoformat(timespec="microseconds"))

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="expires-later", prompt="正在运行")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="crashed-worker")
    assert claimed is not None
    expiry = current[0] + timedelta(seconds=30)
    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND project_id = ?",
            (expiry.isoformat(timespec="microseconds"), claimed["id"], "alpha"),
        )

    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    assert service.timeline("alpha", session["id"])["turns"][0]["status"] == "running"
    current[0] = expiry + timedelta(seconds=1)

    after_expiry = service.timeline("alpha", session["id"])["turns"][0]

    assert after_expiry["status"] == "outcome_unknown"
    assert after_expiry["error_code"] == "service_restarted"
    with pytest.raises(AgentConflict, match="no longer writable"):
        journal.finalize_terminal(
            attempt_id=claimed["id"],
            status="failed",
            error_code="late_provider_error",
            worker_id="crashed-worker",
            lease_token=claimed["lease_token"],
        )
    assert journal.get_turn(turn["id"])["status"] == "outcome_unknown"


def test_competing_services_recover_once_and_leave_a_live_worker_alone(tmp_path, monkeypatch):
    current = [datetime(2026, 10, 7, 1, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr("backend.agent_store._now", lambda: current[0].isoformat(timespec="microseconds"))

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    expired_session = journal.create_session()
    expired_turn = journal.create_turn(expired_session["id"], request_id="expired", prompt="旧任务")
    expired_attempt = journal.claim_attempt(expired_turn["current_attempt_id"], worker_id="stale-worker")
    assert expired_attempt is not None
    expiry = current[0] + timedelta(seconds=30)
    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND project_id = ?",
            (expiry.isoformat(timespec="microseconds"), expired_attempt["id"], "alpha"),
        )

    live_session = journal.create_session()
    live_turn = journal.create_turn(live_session["id"], request_id="still-live", prompt="活跃任务")
    live_attempt = journal.claim_attempt(live_turn["current_attempt_id"], worker_id="live-worker")
    assert live_attempt is not None

    first_service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    second_service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    assert first_service.timeline("alpha", expired_session["id"])["turns"][0]["status"] == "running"
    assert second_service.timeline("alpha", live_session["id"])["turns"][0]["status"] == "running"

    current[0] = expiry + timedelta(seconds=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        expired_reads = [
            pool.submit(first_service.timeline, "alpha", expired_session["id"]),
            pool.submit(second_service.timeline, "alpha", expired_session["id"]),
        ]
        results = [future.result(timeout=5) for future in expired_reads]
        live_result = second_service.timeline("alpha", live_session["id"])

    assert [result["turns"][0]["status"] for result in results] == ["outcome_unknown"] * 2
    assert live_result["turns"][0]["status"] == "running"
    current_live_attempt = journal.get_attempt(live_attempt["id"])
    assert current_live_attempt["status"] == "running"
    assert current_live_attempt["lease_token"] == live_attempt["lease_token"]
    recovered_events = [
        event for event in journal.list_events(expired_session["id"], limit=500)
        if event.get("turn_id") == expired_turn["id"] and event.get("type") == "run_unknown"
    ]
    assert len(recovered_events) == 1


def test_expired_unknown_turn_no_longer_blocks_a_later_queued_attempt(tmp_path, monkeypatch):
    current = [datetime(2026, 10, 7, 2, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr("backend.agent_store._now", lambda: current[0].isoformat(timespec="microseconds"))

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session()
    earlier = journal.create_turn(session["id"], request_id="earlier", prompt="先前任务")
    earlier_attempt = journal.claim_attempt(earlier["current_attempt_id"], worker_id="stale-worker")
    assert earlier_attempt is not None
    expiry = current[0] + timedelta(seconds=30)
    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND project_id = ?",
            (expiry.isoformat(timespec="microseconds"), earlier_attempt["id"], "alpha"),
        )

    current[0] += timedelta(seconds=1)
    later = journal.create_turn(session["id"], request_id="later", prompt="后续任务")
    assert later["status"] == "queued"
    current[0] = expiry + timedelta(seconds=1)

    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)
    recovered = service.timeline("alpha", session["id"])
    assert next(item for item in recovered["turns"] if item["id"] == earlier["id"])["status"] == "outcome_unknown"
    later_attempt = journal.get_turn(later["id"])["current_attempt_id"]

    claimed = journal.claim_attempt(later_attempt, worker_id="next-worker")

    assert claimed is not None
    assert claimed["status"] == "running"


def test_same_process_expired_lease_is_reported_as_lease_expired(tmp_path, monkeypatch):
    current = [datetime(2026, 10, 7, 3, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr("backend.agent_store._now", lambda: current[0].isoformat(timespec="microseconds"))

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)

    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="same-proc-expired", prompt="同进程租约过期")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id=service.worker_id)
    assert claimed is not None
    journal.create_operation(
        operation_id="op-same-proc-expired",
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        tool_call_id="call-same-proc",
        tool_name="write_chapter",
        args_hash="hash",
        preview={"target": "chapter-1"},
    )
    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_turns SET assistant_text = '部分已输出内容' WHERE id = ? AND project_id = ?",
            (turn["id"], "alpha"),
        )
    expiry = current[0] + timedelta(seconds=30)
    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND project_id = ?",
            (expiry.isoformat(timespec="microseconds"), claimed["id"], "alpha"),
        )

    current[0] = expiry + timedelta(seconds=1)
    recovered_turn = service.timeline("alpha", session["id"])["turns"][0]

    assert recovered_turn["status"] == "outcome_unknown"
    assert recovered_turn["error_code"] == "lease_expired"
    assert "服务重启" not in str(recovered_turn["error_message"] or "")
    assert "租约" in str(recovered_turn["error_message"] or "")

    operations = journal.list_operations(turn["id"])
    assert len(operations) == 1
    assert operations[0]["status"] == "outcome_unknown"
    assert operations[0]["error"]["code"] == "lease_expired"

    unknown_events = [
        event for event in journal.list_events(session["id"], limit=500)
        if event.get("turn_id") == turn["id"] and event.get("type") == "run_unknown"
    ]
    assert len(unknown_events) == 1
    assert unknown_events[0]["payload"]["code"] == "lease_expired"
    assert unknown_events[0]["payload"]["retryable"] is True

    artifacts_page = journal.list_artifacts(session["id"])
    artifacts = artifacts_page["artifacts"] if isinstance(artifacts_page, dict) else artifacts_page
    recovery_artifacts = [item for item in artifacts if item.get("incomplete")]
    assert len(recovery_artifacts) == 1
    assert recovery_artifacts[0]["source_manifest"]["recovery"]["failure_code"] == "lease_expired"


def test_cross_process_expired_lease_stays_service_restarted(tmp_path, monkeypatch):
    current = [datetime(2026, 10, 7, 4, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr("backend.agent_store._now", lambda: current[0].isoformat(timespec="microseconds"))

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)

    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="cross-proc-expired", prompt="跨进程租约过期")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="other-process-worker")
    assert claimed is not None
    expiry = current[0] + timedelta(seconds=30)
    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = ? WHERE id = ? AND project_id = ?",
            (expiry.isoformat(timespec="microseconds"), claimed["id"], "alpha"),
        )

    current[0] = expiry + timedelta(seconds=1)
    recovered_turn = service.timeline("alpha", session["id"])["turns"][0]

    assert recovered_turn["status"] == "outcome_unknown"
    assert recovered_turn["error_code"] == "service_restarted"
    assert "服务重启" in str(recovered_turn["error_message"] or "")


def test_fenced_worker_in_settle_failed_run_warns_and_returns_without_error_traceback(tmp_path, caplog):
    import asyncio
    import logging
    from backend.agent_service import _StreamPhaseState

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    service = AgentService(lambda _project_id: story, lambda _project_id: tmp_path)

    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="fenced-settle", prompt="失租收敛")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id=service.worker_id)
    assert claimed is not None
    with journal._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET worker_id = 'replacement-owner', lease_token = 'replacement-lease' "
            "WHERE id = ? AND project_id = ?",
            (claimed["id"], "alpha"),
        )

    state = _StreamPhaseState(
        assistant_text=["partial"],
        usage={},
        result_history=[],
        continuation_checkpoint=None,
        completion_payload={},
        deferred_events=[],
        assistant_delta_buffer=[],
        assistant_delta_first_emitted=False,
        assistant_delta_flush_task=None,
        assistant_delta_flush_error=None,
        thinking_delta_buffer=[],
        thinking_delta_flush_task=None,
        thinking_delta_flush_error=None,
        heartbeat_task=None,
        context_consumption_payload={},
        context_consumption_recorded=False,
    )

    with caplog.at_level(logging.WARNING, logger="storyide.agent"):
        asyncio.run(
            service._settle_failed_run(
                AgentConflict("agent attempt lease is no longer active"),
                state=state,
                store=journal,
                run_id=claimed["run_id"],
                attempt_id=claimed["id"],
                lease_token=claimed["lease_token"],
                project_id="alpha",
                session_id=session["id"],
                turn_id=turn["id"],
                provider="fixture",
                model="fixture",
                frozen_artifact_spec=None,
                recovery_source_snapshot={},
            )
        )

    current = journal.get_attempt(claimed["id"])
    assert current["status"] == "running"
    assert current["worker_id"] == "replacement-owner"
    assert current["lease_token"] == "replacement-lease"
    assert not any(rec.levelno >= logging.ERROR for rec in caplog.records)
    warnings = [rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert claimed["id"] in warnings[0]
    assert turn["id"] in warnings[0]
    assert service.worker_id in warnings[0]
    assert not any(
        event["type"] in {"run_failed", "run_unknown"}
        for event in journal.list_events(session["id"])
    )
