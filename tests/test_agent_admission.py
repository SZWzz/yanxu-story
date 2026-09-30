"""N05 shared capacity, queue backpressure, and payload-unit contracts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_store import AgentStore
from backend.agent_service import AgentService
from backend.execution_admission import AdmissionError
from backend.story_jobs import DurableJobService, JobError
from backend.story_state import StoryStateStore


def _agent(root, project_id: str) -> AgentStore:
    story = StoryStateStore(root, project_id=project_id)
    story.get_project()
    return AgentStore(story)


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


def _create_api_project(client, project_id: str = "alpha") -> None:
    response = client.post(
        "/api/story/projects", json={"project_id": project_id, "name": project_id}
    )
    assert response.status_code == 200, response.text


def test_agent_and_story_job_claims_share_one_global_running_slot(tmp_path):
    alpha = _agent(tmp_path, "alpha")
    beta_story = StoryStateStore(tmp_path, project_id="beta")
    beta_story.get_project()
    session = alpha.create_session()
    turn = alpha.create_turn(session["id"], request_id="shared-slot", prompt="Agent 工作")
    running = alpha.claim_attempt(turn["current_attempt_id"], worker_id="agent-worker")
    assert running is not None

    jobs = DurableJobService(beta_story)
    queued = jobs.enqueue(task="audit", input={"prompt": "Story Job 工作"}, idempotency_key="shared-slot-job")

    assert jobs.claim(worker_id="story-worker", job_id=queued["id"]) is None
    assert jobs.get(queued["id"])["status"] == "queued"

    alpha.finalize_terminal(
        attempt_id=running["id"], status="canceled", worker_id="agent-worker",
        lease_token=running["lease_token"], error_code="canceled", error_message="author canceled",
    )
    claimed = jobs.claim(worker_id="story-worker", job_id=queued["id"])
    assert claimed is not None
    assert claimed[0]["id"] == queued["id"]


def test_story_job_inside_an_agent_attempt_reuses_its_slot(tmp_path):
    alpha = _agent(tmp_path, "alpha")
    alpha_session = alpha.create_session()
    parent_turn = alpha.create_turn(
        alpha_session["id"], request_id="nested-agent", prompt="run narrative tool"
    )
    parent = alpha.claim_attempt(parent_turn["current_attempt_id"], worker_id="agent-worker")
    assert parent is not None

    alpha_story = StoryStateStore(tmp_path, project_id="alpha")
    nested_jobs = DurableJobService(alpha_story)
    nested = nested_jobs.enqueue(
        task="draft", input={"prompt": "nested"}, idempotency_key="nested-story-job"
    )
    assert nested_jobs.claim(worker_id="nested-worker", job_id=nested["id"]) is None
    assert nested_jobs.claim(
        worker_id="nested-worker", job_id=nested["id"],
        parent_attempt_id=parent["id"], parent_lease_token="wrong-lease",
    ) is None
    nested_claim = nested_jobs.claim(
        worker_id="nested-worker", job_id=nested["id"], parent_attempt_id=parent["id"],
        parent_lease_token=parent["lease_token"],
    )
    assert nested_claim is not None and nested_claim[0]["id"] == nested["id"]

    beta_story = StoryStateStore(tmp_path, project_id="beta")
    beta_story.get_project()
    beta_jobs = DurableJobService(beta_story)
    other = beta_jobs.enqueue(
        task="audit", input={"chapter": "other project"}, idempotency_key="nested-other-project"
    )
    assert beta_jobs.claim(worker_id="other-worker", job_id=other["id"]) is None


def test_real_threads_cannot_claim_the_last_global_slot_from_two_projects(tmp_path):
    stores = {project_id: _agent(tmp_path, project_id) for project_id in ("alpha", "beta")}
    queued = {}
    for project_id, store in stores.items():
        session = store.create_session()
        queued[project_id] = store.create_turn(
            session["id"], request_id=f"concurrent-{project_id}", prompt="并发抢全局槽"
        )["current_attempt_id"]

    start = threading.Barrier(2)

    def claim(project_id: str):
        start.wait()
        return stores[project_id].claim_attempt(queued[project_id], worker_id=f"worker-{project_id}")

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(claim, ("alpha", "beta")))

    assert sum(outcome is not None for outcome in outcomes) == 1


def test_agent_admission_rotates_projects_when_one_project_has_a_backlog(tmp_path):
    stores = {
        project_id: StoryStateStore(tmp_path, project_id=project_id)
        for project_id in ("alpha", "beta")
    }
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: tmp_path)
    alpha = service._store("alpha")
    beta = service._store("beta")
    alpha_session = alpha.create_session()
    beta_session = beta.create_session()
    alpha_attempts = [
        alpha.create_turn(alpha_session["id"], request_id=f"alpha-{index}", prompt="large backlog")[
            "current_attempt_id"
        ]
        for index in range(2)
    ]
    beta_attempt = beta.create_turn(
        beta_session["id"], request_id="beta-0", prompt="small project"
    )["current_attempt_id"]

    first = service._claim_agent_attempt_fairly("alpha", alpha_attempts[0])
    assert first is not None and first["id"] == alpha_attempts[0]
    alpha.finalize_terminal(
        attempt_id=first["id"], status="canceled", worker_id=service.worker_id,
        lease_token=first["lease_token"], error_code="canceled", error_message="test release",
    )

    assert service._claim_agent_attempt_fairly("alpha", alpha_attempts[1]) is None, (
        "the large project's next row must wait while beta is due in the project rotation"
    )
    second = service._claim_agent_attempt_fairly("beta", beta_attempt)
    assert second is not None and second["id"] == beta_attempt
    beta.finalize_terminal(
        attempt_id=second["id"], status="canceled", worker_id=service.worker_id,
        lease_token=second["lease_token"], error_code="canceled", error_message="test release",
    )

    third = service._claim_agent_attempt_fairly("alpha", alpha_attempts[1])
    assert third is not None and third["id"] == alpha_attempts[1]


def test_agent_waiting_user_turn_does_not_block_other_project_admission(tmp_path):
    stores = {
        project_id: StoryStateStore(tmp_path, project_id=project_id)
        for project_id in ("alpha", "beta")
    }
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: tmp_path)
    alpha = service._store("alpha")
    beta = service._store("beta")
    alpha_session = alpha.create_session()
    beta_session = beta.create_session()
    waiting_turn = alpha.create_turn(
        alpha_session["id"], request_id="alpha-waiting", prompt="await author"
    )
    waiting_claim = alpha.claim_attempt(waiting_turn["current_attempt_id"], worker_id="test-worker")
    assert waiting_claim is not None
    alpha.persist_deferred_interaction(
        turn_id=waiting_turn["id"],
        attempt_id=waiting_claim["id"],
        pending={"kind": "question", "items": [{"tool_call_id": "question", "tool_name": "ask_user_question", "args": {}}]},
        result_history=[],
    )
    alpha_queued = alpha.create_turn(
        alpha_session["id"], request_id="alpha-after-wait", prompt="waits for author"
    )["current_attempt_id"]
    beta_queued = beta.create_turn(
        beta_session["id"], request_id="beta-ready", prompt="ready to run"
    )["current_attempt_id"]

    claimed = service._claim_agent_attempt_fairly("beta", beta_queued)
    assert claimed is not None and claimed["id"] == beta_queued
    beta.finalize_terminal(
        attempt_id=claimed["id"], status="canceled", worker_id=service.worker_id,
        lease_token=claimed["lease_token"], error_code="canceled", error_message="test release",
    )
    assert service._claim_agent_attempt_fairly("alpha", alpha_queued) is None


def test_queue_full_rejects_before_inserting_a_story_job(tmp_path):
    jobs = {}
    for index in range(4):
        store = StoryStateStore(tmp_path, project_id=f"project-{index}")
        store.get_project()
        jobs[f"project-{index}"] = DurableJobService(store)

    # The frozen N05 default is 200 queued rows globally and 50 per project.
    for project_index, service in enumerate(jobs.values()):
        for job_index in range(50):
            service.enqueue(
                task="audit", input={"index": job_index},
                idempotency_key=f"fill-{project_index}-{job_index}",
            )

    overflow = DurableJobService(StoryStateStore(tmp_path, project_id="overflow"))
    with pytest.raises(AdmissionError) as rejected:
        overflow.enqueue(task="audit", input={"index": 201}, idempotency_key="global-overflow")
    assert rejected.value.code == "capacity_exceeded"

    with overflow.store._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM story_jobs WHERE status = 'queued'"
        ).fetchone()[0] == 200
        assert connection.execute(
            "SELECT COUNT(*) FROM story_job_idempotency WHERE idempotency_key = 'global-overflow'"
        ).fetchone()[0] == 0


def test_job_payload_limit_counts_utf8_bytes_not_python_characters(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    jobs = DurableJobService(store)
    # 180,000 CJK characters fit a character-count limit of 512 Ki, but exceed
    # 512 KiB once encoded as UTF-8.
    with pytest.raises(AdmissionError) as rejected:
        jobs.enqueue(
            task="draft", input={"prompt": "界" * 180_000}, idempotency_key="large-cjk-job"
        )
    assert rejected.value.code == "payload_too_large"

    assert jobs.list(status="queued") == []


def test_agent_session_queue_cap_rejects_without_a_half_turn(tmp_path):
    store = _agent(tmp_path, "alpha")
    session = store.create_session()
    for index in range(32):
        store.create_turn(
            session["id"], request_id=f"queued-{index}", prompt=f"queued prompt {index}"
        )

    with pytest.raises(AdmissionError) as rejected:
        store.create_turn(session["id"], request_id="session-overflow", prompt="must be rejected")
    assert rejected.value.code == "capacity_exceeded"
    assert store.find_turn_by_request(session["id"], "session-overflow") is None
    assert len(store.list_queued_attempts(session_id=session["id"])) == 32
    assert len(store.list_turns(session["id"])) == 32


def test_agent_and_story_jobs_share_the_project_queue_limit(tmp_path, monkeypatch):
    import backend.execution_admission as admission

    monkeypatch.setattr(admission, "MAX_QUEUED_RUNS_GLOBAL", 100)
    monkeypatch.setattr(admission, "MAX_QUEUED_RUNS_PER_PROJECT", 2)
    agent = _agent(tmp_path, "alpha")
    session = agent.create_session()
    agent.create_turn(session["id"], request_id="mixed-agent", prompt="Agent row")
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    jobs = DurableJobService(story_store)
    jobs.enqueue(task="audit", input={"source": "Story Job"}, idempotency_key="mixed-job")

    with pytest.raises(AdmissionError) as rejected:
        jobs.enqueue(task="audit", input={"source": "overflow"}, idempotency_key="mixed-overflow")
    assert rejected.value.code == "capacity_exceeded"
    assert len(agent.list_queued_attempts()) == 1
    assert len(jobs.list(status="queued")) == 1


def test_agent_payload_limit_uses_utf8_bytes_and_rolls_back_the_turn(tmp_path):
    store = _agent(tmp_path, "alpha")
    session = store.create_session()
    with pytest.raises(AdmissionError) as rejected:
        store.create_turn(
            session["id"], request_id="large-cjk-agent", prompt="界" * 180_000
        )
    assert rejected.value.code == "payload_too_large"
    assert store.find_turn_by_request(session["id"], "large-cjk-agent") is None
    assert store.list_queued_attempts(session_id=session["id"]) == []


def test_story_job_queue_overflow_returns_http_429_without_an_idempotency_row(api_client, tmp_path):
    _create_api_project(api_client)
    jobs = DurableJobService(StoryStateStore(tmp_path, project_id="alpha"))
    for index in range(50):
        jobs.enqueue(
            task="audit", input={"index": index}, idempotency_key=f"http-fill-{index}"
        )

    response = api_client.post(
        "/api/story/jobs?project_id=alpha",
        json={"task": "audit", "input": {"index": 51}, "idempotency_key": "http-overflow"},
    )
    assert response.status_code == 429, response.text
    assert response.json()["detail"] == "capacity_exceeded"
    assert jobs.list(status="queued") and len(jobs.list(status="queued")) == 50
    with jobs.store._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM story_job_idempotency WHERE idempotency_key = 'http-overflow'"
        ).fetchone()[0] == 0


def test_story_job_queue_capacity_check_runs_inside_an_immediate_transaction(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    service = DurableJobService(store)
    original_transaction = store.transaction
    requests: list[bool] = []

    def recording_transaction(*, immediate=False):
        requests.append(bool(immediate))
        return original_transaction(immediate=immediate)

    monkeypatch.setattr(store, "transaction", recording_transaction)
    service.enqueue(task="audit", input={"prompt": "serialize queue admission"}, idempotency_key="atomic-queue")
    assert requests == [True], "queue count and insertion must serialize with other admissions"


def test_agent_session_queue_overflow_returns_structured_http_429_without_a_turn(api_client, tmp_path):
    _create_api_project(api_client)
    created = api_client.post("/api/agent/sessions?project_id=alpha", json={"title": ""})
    assert created.status_code == 200, created.text
    session_id = created.json()["id"]
    store = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    for index in range(32):
        store.create_turn(
            session_id, request_id=f"http-agent-fill-{index}", prompt=f"queued {index}"
        )

    response = api_client.post(
        f"/api/agent/sessions/{session_id}/messages?project_id=alpha",
        json={"request_id": "http-agent-overflow", "content": "should be rejected"},
    )
    assert response.status_code == 429, response.text
    assert response.json()["detail"]["code"] == "capacity_exceeded"
    assert store.find_turn_by_request(session_id, "http-agent-overflow") is None
    assert store.get_session(session_id)["title"] == ""


def test_story_job_utf8_payload_overflow_returns_http_413(api_client):
    _create_api_project(api_client)
    response = api_client.post(
        "/api/story/jobs?project_id=alpha",
        json={"task": "draft", "input": {"prompt": "界" * 180_000}, "idempotency_key": "http-large"},
    )
    assert response.status_code == 413, response.text
    assert response.json()["detail"] == "payload_too_large"


def test_story_job_with_missing_lease_is_recovered_and_does_not_hold_capacity(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    jobs = DurableJobService(store)
    legacy_running = jobs.enqueue(
        task="audit", input={"chapter": "legacy"}, idempotency_key="legacy-running"
    )
    first_claim = jobs.claim(worker_id="worker-a", job_id=legacy_running["id"])
    assert first_claim is not None
    queued = jobs.enqueue(
        task="audit", input={"chapter": "next"}, idempotency_key="after-legacy"
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_jobs SET lease_expires_at = NULL WHERE id = ? AND project_id = ?",
            (legacy_running["id"], store.project_id),
        )

    recovered_claim = jobs.claim(worker_id="worker-b", job_id=queued["id"])
    assert recovered_claim is not None, "a running row without a lease must not occupy capacity forever"
    assert jobs.get(legacy_running["id"])["status"] == "outcome_unknown"


def test_expired_story_job_in_another_project_does_not_hold_the_global_slot(tmp_path):
    alpha_store = StoryStateStore(tmp_path, project_id="alpha")
    alpha_store.get_project()
    alpha_jobs = DurableJobService(alpha_store)
    expired = alpha_jobs.enqueue(
        task="audit", input={"chapter": "expired"}, idempotency_key="cross-project-expired"
    )
    assert alpha_jobs.claim(worker_id="worker-a", job_id=expired["id"])
    with alpha_store._connect() as connection:
        connection.execute(
            "UPDATE story_jobs SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (expired["id"],),
        )

    beta = _agent(tmp_path, "beta")
    session = beta.create_session()
    turn = beta.create_turn(session["id"], request_id="after-expired-job", prompt="new project")
    claimed = beta.claim_attempt(turn["current_attempt_id"], worker_id="worker-b")
    assert claimed is not None, "another project's expired lease must not retain the global slot"


def test_agent_row_without_a_lease_does_not_hold_another_projects_global_slot(tmp_path):
    alpha = _agent(tmp_path, "alpha")
    session = alpha.create_session()
    turn = alpha.create_turn(session["id"], request_id="legacy-no-lease", prompt="legacy running row")
    running = alpha.claim_attempt(turn["current_attempt_id"], worker_id="worker-a")
    assert running is not None
    with alpha.story_store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = NULL WHERE id = ?",
            (running["id"],),
        )

    beta_store = StoryStateStore(tmp_path, project_id="beta")
    beta_store.get_project()
    beta_jobs = DurableJobService(beta_store)
    queued = beta_jobs.enqueue(
        task="audit", input={"chapter": "new"}, idempotency_key="after-no-lease-agent"
    )
    claimed = beta_jobs.claim(worker_id="worker-b", job_id=queued["id"])
    assert claimed is not None, "a legacy running row without an active lease cannot retain capacity"


def test_expired_agent_lease_cannot_be_renewed_or_used_as_an_active_lease(tmp_path):
    store = _agent(tmp_path, "alpha")
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="expired-agent", prompt="expired")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-a")
    assert claimed is not None
    with store.story_store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (claimed["id"],),
        )

    assert store.is_attempt_lease_valid(
        claimed["id"], worker_id="worker-a", lease_token=claimed["lease_token"]
    ) is False
    assert store.heartbeat_attempt(
        claimed["id"], worker_id="worker-a", lease_token=claimed["lease_token"]
    ) is False


def test_agent_lease_without_expiry_is_not_valid_for_late_writes(tmp_path):
    store = _agent(tmp_path, "alpha")
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="null-agent-lease", prompt="no lease")
    claimed = store.claim_attempt(turn["current_attempt_id"], worker_id="worker-a")
    assert claimed is not None
    with store.story_store._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = NULL WHERE id = ?",
            (claimed["id"],),
        )

    assert store.is_attempt_lease_valid(
        claimed["id"], worker_id="worker-a", lease_token=claimed["lease_token"]
    ) is False
    assert store.heartbeat_attempt(
        claimed["id"], worker_id="worker-a", lease_token=claimed["lease_token"]
    ) is False


def test_expired_story_job_lease_cannot_be_renewed_or_finalized_late(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    jobs = DurableJobService(store)
    job = jobs.enqueue(task="audit", input={"chapter": "late"}, idempotency_key="expired-late")
    claimed = jobs.claim(worker_id="worker-a", job_id=job["id"])
    assert claimed is not None
    _row, token = claimed
    with store._connect() as connection:
        connection.execute(
            "UPDATE story_jobs SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (job["id"],),
        )

    assert jobs.heartbeat(job["id"], token) is False
    with pytest.raises(JobError, match="lease_invalid"):
        jobs.finish(job["id"], token, result={"late": True})
    assert jobs.get(job["id"])["status"] == "running"
