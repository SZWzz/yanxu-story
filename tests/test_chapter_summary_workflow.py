"""Focused TDD tests for Wave 2 chapter summary workflow (S01–S02)."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import context_builder
from backend import main
from backend.story_blueprint_rules import (
    BlueprintValidationError,
    chapter_contract_patch,
    normalize_chapter_content,
)
from tests.stub_openai_server import StubProvider


def _make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    return TestClient(main.app)


def _create_chapter(client: TestClient, project_id: str, title: str = "第一章 旧站台", content: str = "雨夜，林砚站在废弃站台边，手里攥着半张车票。") -> dict:
    resp = client.post(
        f"/api/story/chapters?project_id={project_id}",
        json={"note_path": f"chapters/{title}.md", "title": title, "content": content, "status": "completed"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _configure_model(client: TestClient, project_id: str, base_url: str, *, api_key: str = "sk-stub", timeout: int = 10) -> None:
    resp = client.put(
        f"/api/story/model-settings?project_id={project_id}",
        json={
            "provider": "openai",
            "base_url": base_url,
            "model": "stub-summary-model",
            "api_key": api_key,
            "timeout_seconds": timeout,
        },
    )
    assert resp.status_code == 200, resp.text


def test_blueprint_rules_normalize_and_validate_summary():
    normalized = normalize_chapter_content({"kind": "chapter", "title": "第一章", "summary": "  林砚抵达旧站台。  "})
    assert normalized["summary"] == "林砚抵达旧站台。"
    patch = chapter_contract_patch(normalized)
    assert patch["summary"] == "林砚抵达旧站台。"

    with pytest.raises(BlueprintValidationError) as exc_info:
        normalize_chapter_content({"kind": "chapter", "title": "第一章", "summary": "字" * 501})
    assert exc_info.value.code == "summary_too_long"


def test_chapter_summary_patch_cas_length_and_isolation(tmp_path, monkeypatch):
    with _make_client(tmp_path, monkeypatch) as client:
        project_id = client.get("/api/config").json()["story"]["projectId"]
        chapter = _create_chapter(client, project_id)

        # Too long rejected without silent truncation.
        too_long = client.patch(
            f"/api/story/chapters/{chapter['id']}?project_id={project_id}",
            json={
                "expected_revision_id": chapter["current_revision_id"],
                "contract": {"summary": "长" * 501},
            },
        )
        assert too_long.status_code in (400, 422)

        # Valid save succeeds and trims whitespace.
        ok = client.patch(
            f"/api/story/chapters/{chapter['id']}?project_id={project_id}",
            json={
                "expected_revision_id": chapter["current_revision_id"],
                "contract": {"summary": "  林砚在旧站台拾到半张车票，决定追查源头。  "},
            },
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["contract"]["summary"] == "林砚在旧站台拾到半张车票，决定追查源头。"

        # Stale CAS revision rejected.
        stale = client.patch(
            f"/api/story/chapters/{chapter['id']}?project_id={project_id}",
            json={
                "expected_revision_id": "rev_stale_000",
                "contract": {"summary": "应被拒绝"},
            },
        )
        assert stale.status_code in (400, 409)
        assert "revision" in stale.text.lower()

        # Cross-project isolation.
        other = client.post("/api/story/projects", json={"project_id": "other-proj", "name": "other-proj"})
        assert other.status_code == 200, other.text
        other_pid = other.json()["id"]
        cross = client.patch(
            f"/api/story/chapters/{chapter['id']}?project_id={other_pid}",
            json={"contract": {"summary": "越界"}},
        )
        assert cross.status_code == 404


def test_propose_chapter_summary_with_stub_provider_is_read_only(tmp_path, monkeypatch):
    draft_text = "林砚在雨夜旧站台发现半张车票，并隐约听见列车进站声；他决定暂不告知周叔，准备次日查清票根来历。"
    with StubProvider(text=draft_text) as stub, _make_client(tmp_path, monkeypatch) as client:
        project_id = client.get("/api/config").json()["story"]["projectId"]
        chapter = _create_chapter(client, project_id)
        _configure_model(client, project_id, stub.base_url)

        resp = client.post(
            f"/api/story/chapters/{chapter['id']}/summary/propose?project_id={project_id}",
            json={},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["chapter_id"] == chapter["id"]
        assert data["revision_id"] == chapter["current_revision_id"]
        assert data["summary_draft"] == draft_text
        assert data["staged"] is True
        assert data["char_count"] == len(draft_text)
        assert data["model"] == "stub-summary-model"
        assert data["provider"] == "openai"

        # Database contract.summary MUST remain untouched.
        refetched = client.get(f"/api/story/chapters/{chapter['id']}?project_id={project_id}").json()
        assert not (refetched.get("contract") or {}).get("summary")


def test_propose_chapter_summary_explicit_error_states(tmp_path, monkeypatch):
    # 1. Offline / unconfigured provider -> provider_unavailable (503)
    with _make_client(tmp_path, monkeypatch) as client:
        project_id = client.get("/api/config").json()["story"]["projectId"]
        chapter = _create_chapter(client, project_id)
        offline_resp = client.post(
            f"/api/story/chapters/{chapter['id']}/summary/propose?project_id={project_id}",
            json={},
        )
        assert offline_resp.status_code == 503
        assert offline_resp.json()["detail"]["code"] == "provider_unavailable"

    # 2. Provider returning empty output -> provider_invalid_output
    with StubProvider(text="   ") as stub, _make_client(tmp_path / "empty", monkeypatch) as client:
        project_id = client.get("/api/config").json()["story"]["projectId"]
        chapter = _create_chapter(client, project_id)
        _configure_model(client, project_id, stub.base_url)
        resp = client.post(
            f"/api/story/chapters/{chapter['id']}/summary/propose?project_id={project_id}",
            json={},
        )
        assert resp.status_code == 502
        assert resp.json()["detail"]["code"] == "provider_invalid_output"

    # 3. Provider returning HTTP 500 -> explicit error
    class ErrHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"boom"}')

    srv = ThreadingHTTPServer(("127.0.0.1", 0), ErrHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        err_base = f"http://127.0.0.1:{srv.server_port}/v1"
        with _make_client(tmp_path / "err500", monkeypatch) as client:
            project_id = client.get("/api/config").json()["story"]["projectId"]
            chapter = _create_chapter(client, project_id)
            _configure_model(client, project_id, err_base)
            resp = client.post(
                f"/api/story/chapters/{chapter['id']}/summary/propose?project_id={project_id}",
                json={},
            )
            assert resp.status_code == 502
            assert resp.json()["detail"]["code"] == "provider_failed"
    finally:
        srv.shutdown()
        srv.server_close()

    # 4. Provider timeout -> 504 provider_timeout
    class SlowHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            time.sleep(2.0)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": "late"}}]}).encode("utf-8"))

    slow_srv = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    t2 = threading.Thread(target=slow_srv.serve_forever, daemon=True)
    t2.start()
    try:
        slow_base = f"http://127.0.0.1:{slow_srv.server_port}/v1"
        with _make_client(tmp_path / "slow", monkeypatch) as client:
            project_id = client.get("/api/config").json()["story"]["projectId"]
            chapter = _create_chapter(client, project_id)
            _configure_model(client, project_id, slow_base, timeout=1)
            resp = client.post(
                f"/api/story/chapters/{chapter['id']}/summary/propose?project_id={project_id}",
                json={},
            )
            assert resp.status_code == 504
            assert resp.json()["detail"]["code"] == "provider_timeout"
    finally:
        slow_srv.shutdown()
        slow_srv.server_close()


def test_context_builder_window_and_summary_source_metadata(tmp_path):
    assert context_builder.CHAPTER_SUMMARY_WINDOW == 12
    from backend.story_state import StoryStateStore

    store = StoryStateStore(tmp_path / "vault", project_id="default")
    notes_dir = tmp_path / "vault"
    notes_dir.mkdir(parents=True, exist_ok=True)
    last_chapter = None
    for idx in range(1, 16):
        rel = f"chapters/ch{idx:02d}.md"
        full = notes_dir / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(f"# 第{idx}章\n\n开头段落{idx}\n\n结尾段落{idx}", encoding="utf-8")
        contract = {"summary": f"作者确认摘要{idx}"} if idx % 2 == 0 else {}
        last_chapter = store.create_chapter(note_path=rel, title=f"第{idx}章", status="completed", contract=contract)

    result = context_builder.build_context(
        notes_dir,
        store,
        scene="chapter_generation",
        chapter_id=last_chapter["id"] if last_chapter else None,
        scope="author",
    )
    all_sources = result.get("manifest") or []
    summary_sources = [s for s in all_sources if s["type"] == "chapter_summary"]
    assert len(summary_sources) == 12
    sources_by_title = {s["label"]: s.get("summary_source") for s in summary_sources}
    assert sources_by_title["第12章"] == "author_confirmed"
    assert sources_by_title["第13章"] == "auto_excerpt"
