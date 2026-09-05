from pathlib import Path

from storyos_v1.api.http import api_request
from storyos_v1.ai.provider import FakeProvider
from storyos_v1.jobs.service import cancel_job, claim_job, create_job, finish_job, get_job, list_events
from storyos_v1.jobs.worker import run_once
from storyos_v1.storage.db import open_project


def test_job_is_persistent_replayable_and_idempotent(tmp_path: Path):
    session = open_project(tmp_path / "book")
    first = create_job(session, task="audit", input={"chapter_id": "ch-1"}, idempotency_key="same")
    again = create_job(session, task="audit", input={"chapter_id": "ch-1"}, idempotency_key="same")
    assert first.id == again.id and first.status == "queued"
    assert list_events(session, first.id)[0]["event_type"] == "queued"
    canceled = cancel_job(session, first.id)
    assert canceled.status == "canceled"
    assert get_job(session, first.id).status == "canceled"


def test_jobs_api_keeps_unknown_outcome_manual(tmp_path: Path):
    session = open_project(tmp_path / "book")
    created = api_request(session, "POST", "/api/v1/jobs", {"task": "audit", "input": {}, "idempotency_key": "job-1"})
    assert created.status == 202
    job_id = created.json["job"]["id"]
    events = api_request(session, "GET", f"/api/v1/jobs/{job_id}/events")
    assert events.status == 200 and events.json["events"][0]["event_type"] == "queued"
    detail = api_request(session, "GET", f"/api/v1/jobs/{job_id}")
    assert detail.status == 200 and detail.json["job"]["status"] == "queued"
    canceled = api_request(session, "POST", f"/api/v1/jobs/{job_id}/cancel", {})
    assert canceled.status == 200 and canceled.json["job"]["status"] == "canceled"


def test_worker_lease_and_completion_are_token_bound(tmp_path: Path):
    session = open_project(tmp_path / "book")
    job = create_job(session, task="draft", input={"prompt": "写一句", "output_mode": "text"}, idempotency_key="worker-1")
    claimed = claim_job(session, worker_id="worker-a")
    assert claimed and claimed[0].id == job.id
    leased, token = claimed
    assert finish_job(session, leased.id, lease_token=token, result={"text": "好"}).status == "succeeded"
    job2 = create_job(session, task="draft", input={"prompt": "写一句", "output_mode": "text"}, idempotency_key="worker-2")
    assert run_once(session, worker_id="worker-b", provider=FakeProvider("完成"))
    assert get_job(session, job2.id).status == "succeeded"
