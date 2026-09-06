"""L07 real-provider journey through import, narrative jobs, canon and backup."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

from storyos.ai import settings as model_settings
from storyos.api.http import api_request
from storyos.jobs.service import get_job
from storyos.jobs.worker import run_once_configured
from storyos.storage.db import open_project


class JourneyProviderHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        length = int(self.headers.get("Content-Length", "0"))
        request = json.loads(self.rfile.read(length).decode("utf-8"))
        prompt = str(request["messages"][0]["content"])
        if prompt.startswith("Build a chapter outline"):
            content = {"beats": [{"title": "雾中的选择", "purpose": "让线索转成行动"}], "exit_state": "沈遥决定进入封存库", "proposals": []}
        elif prompt.startswith("Write a chapter draft"):
            content = "沈遥把潮汐表压在信封上，沿着没有灯的堤岸走向封存库。"
        elif prompt.startswith("Audit this draft"):
            content = {"findings": [], "proposals": []}
        else:
            content = {
                "options": [
                    {
                        "title": "沿着潮汐追查",
                        "logline": "沈遥把旧信和潮汐表放在同一张桌上。",
                        "beats": ["找到潮汐表", "决定进入封存库"],
                        "character_impacts": [],
                        "thread_impacts": [],
                        "risks": ["可能惊动顾宁"],
                        "canon_proposals": [],
                        "next_hook": "封存库在午夜开放。",
                    }
                ]
            }
        self.__class__.requests.append({"model": request.get("model"), "prompt": prompt})
        body = json.dumps({"choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)}}], "usage": {"total_tokens": 7}}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class MemorySecretStore:
    name = "test-memory"
    durable = False

    def __init__(self):
        self.values = {}

    def get(self, account):
        return self.values.get(account, "")

    def set(self, account, value):
        self.values[account] = value

    def delete(self, account):
        self.values.pop(account, None)


def _run_next(session, job_id: str):
    assert run_once_configured(session, worker_id="l07-journey") is True
    job = get_job(session, job_id)
    assert job is not None and job.status == "succeeded", job.error if job else "missing job"
    return job


def test_three_chapter_writing_journey_uses_real_http_provider_and_restores_backup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(model_settings, "_SECRET_STORE", MemorySecretStore())
    model_settings._SETTINGS.clear()
    JourneyProviderHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), JourneyProviderHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        session = open_project(tmp_path / "book")
        fixture = json.loads((Path(__file__).parent / "fixtures" / "writing_journey_zh.json").read_text(encoding="utf-8"))
        source = "\n\n".join(f"# {chapter['title']}\n{chapter['body']}" for chapter in fixture["chapters"])
        preview = api_request(session, "POST", "/api/v1/imports/preview", {"content": source})
        assert preview.status == 200 and len(preview.json["preview"]["chunks"]) == 3
        imported = api_request(session, "POST", f"/api/v1/imports/{preview.json['import_id']}/apply", {"selected_ordinals": [1, 2, 3], "idempotency_key": "l07-import"})
        assert imported.status == 201
        chapters = api_request(session, "GET", "/api/v1/chapters").json["chapters"]
        assert len(chapters) == 3

        configured = model_settings.update_settings(
            session.project_id,
            base_url=f"http://127.0.0.1:{server.server_address[1]}/v1",
            model="journey-stub",
            api_key="test-only-key",
            session=session,
        )
        assert configured.model == "journey-stub"

        chapter = chapters[0]
        cards = api_request(session, "POST", "/api/v1/card-sets", {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 3, "seed": 11})
        generation = api_request(session, "POST", "/api/v1/narrative/sessions", {"chapter_id": chapter["id"], "card_set_id": cards.json["card_set"]["id"]}).json["session"]
        queued = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation['id']}/directions", {"idempotency_key": "l07-directions"})
        direction_job = _run_next(session, queued.json["job"]["id"])
        assert direction_job.result["artifact"]["directions"]
        refreshed = api_request(session, "GET", f"/api/v1/narrative/sessions/{generation['id']}").json["session"]
        direction = refreshed["directions"][0]
        decision = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation['id']}/decision", {"selected_ids": [direction["id"]], "locked_beats": [], "merged_payload": None})
        assert decision.status == 200

        queued = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation['id']}/outline", {"decision_id": decision.json["decision"]["id"], "idempotency_key": "l07-outline"})
        outline_job = _run_next(session, queued.json["job"]["id"])
        refreshed = api_request(session, "GET", f"/api/v1/narrative/sessions/{generation['id']}").json["session"]
        outline = next(item for item in refreshed["drafts"] if item["kind"] == "outline")
        assert outline_job.result["artifact"]["draft"]["kind"] == "outline"

        queued = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation['id']}/draft", {"draft_run_id": outline["id"], "idempotency_key": "l07-draft"})
        draft_job = _run_next(session, queued.json["job"]["id"])
        refreshed = api_request(session, "GET", f"/api/v1/narrative/sessions/{generation['id']}").json["session"]
        draft = next(item for item in refreshed["drafts"] if item["kind"] == "draft")
        assert "封存库" in draft_job.result["artifact"]["draft"]["result"]

        queued = api_request(session, "POST", f"/api/v1/narrative/sessions/{generation['id']}/audit", {"draft_run_id": draft["id"], "idempotency_key": "l07-audit"})
        audit_job = _run_next(session, queued.json["job"]["id"])
        assert audit_job.result["artifact"]["audit"]["report"]["findings"] == []

        applied = api_request(session, "POST", f"/api/v1/narrative/drafts/{draft['id']}/apply", {"expected_revision_id": chapter["current_revision_id"], "idempotency_key": "l07-apply"})
        assert applied.status == 201
        current_revision = applied.json["revision"]["id"]

        first_entity = api_request(session, "POST", "/api/v1/entities", {"name": "沈遥", "type": "character"}).json["entity"]
        second_entity = api_request(session, "POST", "/api/v1/entities", {"name": "顾宁", "type": "character"}).json["entity"]
        fact = api_request(session, "POST", "/api/v1/proposals", {"proposal_type": "fact", "payload": {"subject": "沈遥", "predicate": "enters", "object": "封存库"}, "input_revision": current_revision}).json["proposal"]
        relation = api_request(session, "POST", "/api/v1/proposals", {"proposal_type": "relation", "payload": {"from": "沈遥", "to": "顾宁", "type": "怀疑"}, "input_revision": current_revision}).json["proposal"]
        review = api_request(session, "POST", "/api/v1/audits", {"run_rules": True, "chapter_revision_id": current_revision, "selected_proposal_ids": [fact["id"], relation["id"]]})
        assert review.status == 201 and review.json["audit"]["status"] == "completed"
        project = api_request(session, "GET", "/api/v1/project").json
        committed = api_request(session, "POST", "/api/v1/commits", {"chapter_id": chapter["id"], "chapter_revision_id": current_revision, "audit_id": review.json["audit"]["id"], "selected_proposal_ids": [fact["id"], relation["id"]], "expected_workspace_revision": project["workspace_revision"], "idempotency_key": "l07-commit"})
        assert committed.status == 201

        backup = api_request(session, "POST", "/api/v1/exports", {"kind": "backup"})
        assert backup.status == 202
        restored = api_request(session, "POST", "/api/v1/backups/restore", {"artifact_id": backup.json["artifact"]["id"], "target_name": "restored"})
        assert restored.status == 201
        restored_session = open_project(Path(restored.json["restore"]["target_path"]))
        restored_chapters = api_request(restored_session, "GET", "/api/v1/chapters").json["chapters"]
        assert len(restored_chapters) == 3
        assert api_request(restored_session, "GET", "/api/v1/health").json["ok"] is True

        assert {"direction", "outline", "draft", "audit"} <= {
            "outline" if item["prompt"].startswith("Build a chapter outline") else "draft" if item["prompt"].startswith("Write a chapter draft") else "audit" if item["prompt"].startswith("Audit this draft") else "direction"
            for item in JourneyProviderHandler.requests
        }
        assert first_entity["name"] == "沈遥" and second_entity["name"] == "顾宁"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
