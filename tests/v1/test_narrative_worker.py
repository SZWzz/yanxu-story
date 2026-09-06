"""Durable worker execution for typed narrative generation tasks."""

import json
from pathlib import Path

from storyos_v1.ai.provider import FakeProvider, ModelRequest, ModelResult, UnconfiguredProvider
from storyos_v1.ai.narrative_tasks import build_direction_request
from storyos_v1.ai.narrative import get_generation_session
from storyos_v1.api.http import api_request
from storyos_v1.jobs.service import cancel_job, claim_job, create_job, get_job, list_events, retry_job
from storyos_v1.jobs.worker import run_once
from storyos_v1.storage.db import open_project


class UsageProvider:
    name = "usage-test"

    def generate(self, request: ModelRequest) -> ModelResult:
        return ModelResult(
            text=json.dumps(
                {
                    "options": [
                        {
                            "title": "Break the silence",
                            "logline": "The interruption forces a choice.",
                            "beats": ["interrupt", "choose"],
                            "character_impacts": [],
                            "thread_impacts": [],
                            "risks": [],
                            "canon_proposals": [],
                            "next_hook": "A hidden cost appears.",
                        }
                    ]
                }
            ),
            output={
                "options": [
                    {
                        "title": "Break the silence",
                        "logline": "The interruption forces a choice.",
                        "beats": ["interrupt", "choose"],
                        "character_impacts": [],
                        "thread_impacts": [],
                        "risks": [],
                        "canon_proposals": [],
                        "next_hook": "A hidden cost appears.",
                    }
                ]
            },
            provider=self.name,
            model=request.model,
            usage={"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
        )


class NarrativeProvider:
    name = "narrative-test"

    def generate(self, request: ModelRequest) -> ModelResult:
        task = request.metadata["task"]
        if task == "chapter.outline.generate":
            output = {"beats": [{"title": "Confrontation"}], "exit_state": "the choice is made", "proposals": []}
        elif task == "chapter.draft.generate":
            output = "The choice is made."
        else:
            output = {"findings": [{"rule_id": "continuity.timeline", "severity": "warning", "message": "Check the timing.", "source_refs": []}], "proposals": [{"proposal_type": "fact", "payload": {"subject": "hero", "predicate": "knows", "object": "truth"}, "source_refs": []}]}
        text = output if isinstance(output, str) else json.dumps(output)
        return ModelResult(text=text, output=output, provider=self.name, model=request.model, usage={"total_tokens": 3})


class CancelingProvider:
    name = "cancel-test"

    def __init__(self, session, job_id: str):
        self.session = session
        self.job_id = job_id

    def generate(self, request: ModelRequest) -> ModelResult:
        cancel_job(self.session, self.job_id)
        return ModelResult(text="discard me", output="discard me", provider=self.name, model=request.model)


class TimeoutProvider:
    name = "timeout-test"

    def generate(self, request: ModelRequest) -> ModelResult:
        raise TimeoutError("simulated timeout")


def _direction_job_setup(tmp_path: Path, *, include_job: bool = True):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "Direction", "body": "opening"}).json["chapter"]
    card_set = api_request(
        session,
        "POST",
        "/api/v1/card-sets",
        {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 1, "seed": 3},
    ).json["card_set"]
    generation = api_request(
        session,
        "POST",
        "/api/v1/narrative/sessions",
        {"chapter_id": chapter["id"], "card_set_id": card_set["id"]},
    ).json["session"]
    if not include_job:
        return session, generation["id"], None
    request = build_direction_request(generation["context"], card_set, option_count=1)
    job = create_job(
        session,
        task="chapter.direction.generate",
        input={
            "generation_id": generation["id"],
            "context": generation["context"],
            "cards": card_set,
            "option_count": 1,
            "request": request.__dict__,
        },
        idempotency_key="direction-worker-1",
    )
    return session, generation["id"], job


def test_worker_persists_direction_result_and_model_call(tmp_path: Path):
    session, generation_id, job = _direction_job_setup(tmp_path)

    assert run_once(session, worker_id="narrative-worker", provider=UsageProvider()) is True

    completed = get_job(session, job.id)
    assert completed is not None and completed.status == "succeeded"
    assert completed.result["task"] == "chapter.direction.generate"
    generation = get_generation_session(session, generation_id)
    assert generation is not None
    assert generation["directions"][0]["title"] == "Break the silence"

    connection = session.connect()
    try:
        call = connection.execute(
            "SELECT id, provider, model, status, usage_json FROM model_calls WHERE job_id = ?",
            (job.id,),
        ).fetchone()
    finally:
        connection.close()
    assert call is not None
    assert tuple(call)[1:4] == ("usage-test", "narrative-director", "succeeded")
    assert json.loads(call[4])["total_tokens"] == 20
    assert generation["directions"][0]["model_call_id"] == call[0]


def test_worker_persists_outline_draft_and_audit_artifacts(tmp_path: Path):
    session, generation_id, _ = _direction_job_setup(tmp_path, include_job=False)
    generation = get_generation_session(session, generation_id)
    assert generation is not None

    jobs = [
        create_job(
            session,
            task="chapter.outline.generate",
            input={"generation_id": generation_id, "context": generation["context"], "decision": {"selected_ids": ["direction-1"]}},
            idempotency_key="outline-worker-1",
        ),
        create_job(
            session,
            task="chapter.draft.generate",
            input={"generation_id": generation_id, "context": generation["context"], "outline": {"beats": ["Confrontation"]}},
            idempotency_key="draft-worker-1",
        ),
        create_job(
            session,
            task="chapter.continuity.audit",
            input={"generation_id": generation_id, "context": generation["context"], "draft": "The choice is made."},
            idempotency_key="audit-worker-1",
        ),
    ]
    for job in jobs:
        assert run_once(session, worker_id="narrative-worker", provider=NarrativeProvider()) is True
        assert get_job(session, job.id).status == "succeeded"

    refreshed = get_generation_session(session, generation_id)
    assert refreshed is not None
    assert {draft["kind"] for draft in refreshed["drafts"]} == {"outline", "draft"}
    connection = session.connect()
    try:
        audit = connection.execute("SELECT id FROM audit_reports WHERE project_id = ?", (session.project_id,)).fetchone()
        finding = connection.execute("SELECT audit_id, status FROM findings WHERE audit_id = ?", (audit[0],)).fetchone()
        proposal = connection.execute("SELECT proposal_type, status FROM proposals WHERE project_id = ?", (session.project_id,)).fetchone()
    finally:
        connection.close()
    assert audit is not None and tuple(finding) == (audit[0], "active")
    assert tuple(proposal) == ("fact", "pending")


def test_worker_records_typed_provider_failures(tmp_path: Path):
    session, _, direction_job = _direction_job_setup(tmp_path)
    assert run_once(session, worker_id="narrative-worker", provider=UnconfiguredProvider()) is True
    failed = get_job(session, direction_job.id)
    assert failed is not None and failed.status == "failed"
    assert failed.error["code"] == "provider_unavailable"

    invalid_job = create_job(
        session,
        task="chapter.direction.generate",
        input={"generation_id": "generation-missing", "context": {"model_input": "context"}, "cards": {"cards": [{}]}, "option_count": 1},
        idempotency_key="invalid-worker-1",
    )
    assert run_once(session, worker_id="narrative-worker", provider=FakeProvider("not-json")) is True
    invalid = get_job(session, invalid_job.id)
    assert invalid is not None and invalid.status == "failed"
    assert invalid.error["code"] == "invalid_model_output"

    timeout_job = create_job(
        session,
        task="draft",
        input={"prompt": "write", "output_mode": "text"},
        idempotency_key="timeout-worker-1",
    )
    assert run_once(session, worker_id="narrative-worker", provider=TimeoutProvider()) is True
    timed_out = get_job(session, timeout_job.id)
    assert timed_out is not None and timed_out.status == "failed"
    assert timed_out.error["code"] == "provider_timeout"


def test_cancelled_provider_result_is_discarded(tmp_path: Path):
    session = open_project(tmp_path / "book")
    job = create_job(session, task="draft", input={"prompt": "write", "output_mode": "text"}, idempotency_key="cancel-worker-1")
    assert run_once(session, worker_id="narrative-worker", provider=CancelingProvider(session, job.id)) is True
    canceled = get_job(session, job.id)
    assert canceled is not None and canceled.status == "canceled" and canceled.result is None

    connection = session.connect()
    try:
        call = connection.execute("SELECT status FROM model_calls WHERE job_id = ?", (job.id,)).fetchone()
    finally:
        connection.close()
    assert tuple(call) == ("canceled",)


def test_failed_narrative_job_can_be_manually_retried(tmp_path: Path):
    session, _, job = _direction_job_setup(tmp_path)
    assert run_once(session, worker_id="narrative-worker", provider=UnconfiguredProvider()) is True
    retried = retry_job(session, job.id, idempotency_key="retry-worker-1")
    assert retried.status == "queued" and retried.attempt == 2
    assert run_once(session, worker_id="narrative-worker", provider=UsageProvider()) is True
    completed = get_job(session, retried.id)
    assert completed is not None and completed.status == "succeeded"


def test_expired_worker_lease_becomes_manual_unknown_outcome(tmp_path: Path):
    session = open_project(tmp_path / "book")
    job = create_job(session, task="draft", input={"prompt": "write", "output_mode": "text"}, idempotency_key="restart-worker-1")
    claimed = claim_job(session, worker_id="old-worker", lease_seconds=60)
    assert claimed is not None
    with session.transaction() as connection:
        connection.execute("UPDATE jobs SET lease_expires_at = '2000-01-01 00:00:00' WHERE id = ?", (job.id,))

    assert claim_job(session, worker_id="new-worker") is None
    recovered = get_job(session, job.id)
    assert recovered is not None and recovered.status == "outcome_unknown"
    assert list_events(session, job.id)[-1]["event_type"] == "outcome_unknown"
