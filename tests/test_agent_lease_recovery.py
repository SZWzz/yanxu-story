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
