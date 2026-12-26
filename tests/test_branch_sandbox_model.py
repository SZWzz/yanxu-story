"""Focused TDD tests for Wave 3 real-model branch sandbox (B01, B03)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.story_branch_sandbox import generate_read_only_branches
from backend.story_model_call import ModelCallError
from tests.stub_openai_server import StubProvider
from tests.test_branch_sandbox import _seed_story_fixture


def _configure_model(client: TestClient, base_url: str) -> None:
    resp = client.put(
        "/api/story/model-settings",
        json={
            "provider": "openai",
            "base_url": base_url,
            "model": "stub-branch-model",
            "api_key": "sk-stub-branch",
            "timeout_seconds": 10,
        },
    )
    assert resp.status_code == 200, resp.text


def test_branch_sandbox_template_mode_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    store = main.get_story_store(None)
    _, _, _, ch8, _ = _seed_story_fixture(store, tmp_path)

    resp = client.post(
        f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
        json={"prompt_hint": "茶棚暗战", "mode": "template"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["generation_source"] == "template"
    assert data["fallback_reason"] == "author_selected_template"
    assert len(data["branches"]) >= 2


def test_branch_sandbox_model_mode_uses_stub_and_evaluates_consistency(monkeypatch, tmp_path):
    payload = json.dumps(
        {
            "branches": [
                {
                    "title": "隐蔽换手",
                    "summary": "绕开消耗通行火漆令，借青铜印信话术试探顾遥底线。",
                    "downstream_impact": ["守住顾遥不知情的认知差", "推进青铜印信伏笔"],
                    "suggested_direction": "先试探后留白。",
                    "suggested_beats": [{"title": "茶棚试探", "beat_kind": "opening", "subtext": "话留三分"}],
                },
                {
                    "title": "亮牌硬闯",
                    "summary": "当场出示通行火漆令并带伤强行翻脸突围。",
                    "downstream_impact": ["提前引爆矛盾"],
                    "suggested_direction": "强行破局。",
                    "suggested_beats": [],
                },
            ]
        },
        ensure_ascii=False,
    )
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with StubProvider(text=payload) as stub:
        client = TestClient(main.app)
        store = main.get_story_store(None)
        _, _, _, ch8, _ = _seed_story_fixture(store, tmp_path)
        _configure_model(client, stub.base_url)

        commits_before = store.list_commits()
        revs_before = store.list_chapter_revisions(ch8["id"])

        resp = client.post(
            f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
            json={"prompt_hint": "茶棚破局", "mode": "model"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["generation_source"] == "model"
        assert data["model"] == "stub-branch-model"
        assert data["provider"] == "openai"
        assert data["fallback_reason"] == ""
        assert len(data["branches"]) == 2
        assert data["branches"][0]["status_tag"] == "recommended"
        assert data["branches"][1]["status_tag"] == "high_conflict"
        assert any("通行火漆令" in r for r in data["branches"][1]["consistency_risks"])

        # Strictly read-only to canon & prose.
        assert store.list_commits() == commits_before
        assert store.list_chapter_revisions(ch8["id"]) == revs_before


def test_branch_sandbox_model_mode_fails_explicitly_and_auto_falls_back_transparently(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    store = main.get_story_store(None)
    _, _, _, ch8, _ = _seed_story_fixture(store, tmp_path)

    # 1. Offline provider: mode=model raises 503; mode=auto marks template_fallback.
    fail_offline = client.post(
        f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
        json={"mode": "model"},
    )
    assert fail_offline.status_code == 503
    assert fail_offline.json()["detail"]["code"] == "provider_unavailable"

    auto_offline = client.post(
        f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
        json={"mode": "auto"},
    )
    assert auto_offline.status_code == 200, auto_offline.text
    auto_data = auto_offline.json()
    assert auto_data["generation_source"] == "template_fallback"
    assert auto_data["fallback_reason"] == "provider_unavailable"

    # 2. Invalid JSON from stub: mode=model returns 502; mode=auto falls back explicitly.
    with StubProvider(text="not-valid-json{{{") as stub:
        _configure_model(client, stub.base_url)
        bad_model = client.post(
            f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
            json={"mode": "model"},
        )
        assert bad_model.status_code == 502
        assert bad_model.json()["detail"]["code"] == "provider_invalid_output"

        bad_auto = client.post(
            f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
            json={"mode": "auto"},
        )
        assert bad_auto.status_code == 200
        assert bad_auto.json()["generation_source"] == "template_fallback"
        assert bad_auto.json()["fallback_reason"].startswith("provider_invalid_output")

    # 3. Direct unit check with injected provider_caller failing in model mode.
    def boom_caller(*args, **kwargs):
        raise ModelCallError("provider_failed", "HTTP 500", 502)

    with pytest.raises(ModelCallError) as exc_info:
        generate_read_only_branches(
            store,
            chapter_id=ch8["id"],
            mode="model",
            provider_caller=boom_caller,
        )
    assert exc_info.value.code == "provider_failed"

    # 4. HTTP 500 server -> mode=model fails with 502.
    class Err500(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"error")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Err500)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        _configure_model(client, f"http://127.0.0.1:{srv.server_port}/v1")
        err_resp = client.post(
            f"/api/story/blueprints/chapters/{ch8['id']}/branch-sandbox",
            json={"mode": "model"},
        )
        assert err_resp.status_code == 502
    finally:
        srv.shutdown()
        srv.server_close()
