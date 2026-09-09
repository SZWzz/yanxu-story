from fastapi.testclient import TestClient

from backend import main


def test_ai_jobs_and_rag_are_exposed_by_the_existing_story_api(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    initial_model_settings = client.get("/api/story/model-settings")
    assert initial_model_settings.status_code == 200
    assert initial_model_settings.json()["scope"] == "global"
    configured_without_project = client.put(
        "/api/story/model-settings",
        json={
            "provider": "fake",
            "model": "story-test",
            "base_url": "https://provider.example/v1",
            "api_key": "secret-before-project",
        },
    )
    assert configured_without_project.status_code == 200
    assert configured_without_project.json()["scope"] == "global"
    assert configured_without_project.json()["has_api_key"] is True
    assert "secret-before-project" not in configured_without_project.text
    alpha_notes = tmp_path / ".storyide" / "projects" / "alpha" / "notes"
    alpha_notes.mkdir(parents=True)
    (alpha_notes / "章节.md").write_text("顾宁查看潮汐表。", encoding="utf-8")
    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "中文故事"},
    ).status_code == 200

    settings = client.put(
        "/api/story/model-settings?project_id=alpha",
        json={
            "provider": "fake",
            "model": "story-test",
            "base_url": "https://provider.example/v1",
            "api_key": "secret-that-must-not-return",
        },
    )
    assert settings.status_code == 200
    assert settings.json()["has_api_key"] is True
    assert "secret-that-must-not-return" not in settings.text

    tested = client.post(
        "/api/story/ai/test?project_id=alpha",
        json={
            "task": "direction",
            "prompt": "请给出方向",
            "output_mode": "json",
            "input_fingerprint": "fp-api",
            "fake_response": '{"ok":true}',
        },
    )
    assert tested.status_code == 200
    assert tested.json()["status"] == "succeeded"

    offline_settings = client.put(
        "/api/story/model-settings?project_id=alpha",
        json={"provider": "offline"},
    )
    assert offline_settings.status_code == 200

    beta_project = client.post(
        "/api/story/projects",
        json={"project_id": "beta", "name": "另一个故事"},
    )
    assert beta_project.status_code == 200
    beta_model_settings = client.get("/api/story/model-settings?project_id=beta")
    assert beta_model_settings.status_code == 200
    assert beta_model_settings.json()["scope"] == "global"
    assert beta_model_settings.json()["provider"] == "offline"
    assert beta_model_settings.json()["model"] == "story-test"

    created = client.post(
        "/api/story/jobs?project_id=alpha",
        json={
            "task": "story.direction",
            "input": {"prompt": "方向"},
            "idempotency_key": "direction-api-1",
            "input_fingerprint": "fp-api",
        },
    )
    assert created.status_code == 200
    job_id = created.json()["id"]
    claimed = client.post(
        f"/api/story/jobs/{job_id}/claim?project_id=alpha",
        json={"worker_id": "api-worker"},
    )
    assert claimed.status_code == 200
    assert claimed.json()["job"]["status"] == "running"
    lease = claimed.json()["lease_token"]
    finished = client.post(
        f"/api/story/jobs/{job_id}/finish?project_id=alpha",
        json={"lease_token": lease, "result": {"direction": "保留悬念"}},
    )
    assert finished.status_code == 200
    assert finished.json()["status"] == "succeeded"

    offline_job = client.post(
        "/api/story/jobs?project_id=alpha",
        json={
            "task": "story.direction",
            "input": {"prompt": "离线方向", "output_mode": "json"},
            "idempotency_key": "direction-api-offline-1",
        },
    )
    assert offline_job.status_code == 200
    run_once = client.post(
        f"/api/story/jobs/{offline_job.json()['id']}/run?project_id=alpha",
        json={"worker_id": "api-runner"},
    )
    assert run_once.status_code == 200
    assert run_once.json()["status"] == "failed"
    assert run_once.json()["error"]["code"] == "provider_unavailable"

    rag = client.get("/api/story/rag/search?project_id=alpha&q=潮汐表")
    assert rag.status_code == 200
    assert rag.json()["provider_status"] == "offline"
    assert rag.json()["results"][0]["path"] == "章节.md"

    assert client.get("/api/story/jobs?project_id=default").json()["jobs"] == []


def test_global_rag_settings_are_available_without_project_and_applied_to_search(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    defaults = client.get("/api/story/rag-settings")
    assert defaults.status_code == 200
    assert defaults.json() == {
        "scope": "global",
        "enabled": True,
        "max_results": 20,
        "include_story_data": True,
        "retrieval_mode": "lexical",
        "index_scope": "project_notes",
        "cjk_support": True,
    }

    updated = client.put(
        "/api/story/rag-settings",
        json={"enabled": False, "max_results": 5, "include_story_data": False},
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False
    assert updated.json()["max_results"] == 5
    assert updated.json()["include_story_data"] is False

    created = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "中文故事"},
    )
    assert created.status_code == 200

    disabled = client.get("/api/story/rag/search?project_id=alpha&q=潮汐表")
    assert disabled.status_code == 200
    assert disabled.json()["provider_status"] == "disabled"
    assert disabled.json()["results"] == []
    assert disabled.json()["story_results"] == []

    beta = client.post(
        "/api/story/projects",
        json={"project_id": "beta", "name": "另一个故事"},
    )
    assert beta.status_code == 200
    beta_settings = client.get("/api/story/rag-settings?project_id=beta")
    assert beta_settings.status_code == 200
    assert beta_settings.json() == updated.json()
