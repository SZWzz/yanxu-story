"""End-to-end persistence for a configured OpenAI-compatible provider."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

from storyos.ai.settings import update_settings
from storyos.api.http import api_request
from storyos.jobs.service import get_job
from storyos.jobs.worker import run_once_configured
from storyos.storage.db import open_project


class _ProviderHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append({"body": body, "authorization": self.headers.get("Authorization")})
        content = json.dumps(
            {
                "options": [
                    {
                        "title": "Use the hidden key",
                        "logline": "The recovered key forces a choice.",
                        "beats": ["find the key", "choose whether to use it"],
                        "character_impacts": [],
                        "thread_impacts": [],
                        "risks": [],
                        "canon_proposals": [],
                        "next_hook": "The lock is already open.",
                    }
                ]
            }
        )
        response = json.dumps(
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 17, "total_tokens": 28},
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, format: str, *args: object) -> None:
        return


def test_configured_provider_uses_selected_model_and_persists_result(tmp_path: Path):
    _ProviderHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProviderHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        session = open_project(tmp_path / "book")
        chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "Configured provider", "body": "opening"}).json["chapter"]
        card_set = api_request(
            session,
            "POST",
            "/api/v1/card-sets",
            {"chapter_id": chapter["id"], "expected_revision_id": chapter["current_revision_id"], "count": 1, "seed": 7},
        ).json["card_set"]
        generation = api_request(
            session,
            "POST",
            "/api/v1/narrative/sessions",
            {"chapter_id": chapter["id"], "card_set_id": card_set["id"]},
        ).json["session"]
        queued = api_request(
            session,
            "POST",
            f"/api/v1/narrative/sessions/{generation['id']}/directions",
            {"idempotency_key": "configured-provider-direction"},
        )
        assert queued.status == 202

        configured = update_settings(
            session.project_id,
            base_url=f"http://127.0.0.1:{server.server_address[1]}/v1",
            model="selected-model",
            api_key="test-secret",
            session=session,
        )
        assert configured.model == "selected-model"

        assert run_once_configured(session, worker_id="configured-provider-worker") is True
        job = get_job(session, queued.json["job"]["id"])
        assert job is not None and job.status == "succeeded"

        assert len(_ProviderHandler.requests) == 1
        request = _ProviderHandler.requests[0]
        assert request["authorization"] == "Bearer test-secret"
        assert request["body"]["model"] == "selected-model"

        connection = session.connect()
        try:
            call = connection.execute("SELECT model, status, usage_json FROM model_calls WHERE job_id = ?", (job.id,)).fetchone()
        finally:
            connection.close()
        assert call is not None
        assert tuple(call)[:2] == ("selected-model", "succeeded")
        assert json.loads(call[2])["total_tokens"] == 28
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
