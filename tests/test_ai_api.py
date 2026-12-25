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
        "retrieval_mode": "hybrid",
        "index_scope": "project_notes",
        "cjk_support": True,
        "weights": {"lexical": 0.45, "dense": 0.35, "graph": 0.20},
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


def test_global_embedding_settings_are_available_and_keep_api_keys_redacted(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    defaults = client.get("/api/story/embedding-settings")
    assert defaults.status_code == 200
    assert defaults.json() == {
        "scope": "global",
        "provider": "builtin-local",
        "base_url": "",
        "model": "storyide-local-hash-384-v2",
        "timeout_seconds": 30.0,
        "pool_provider_id": "",
        "has_api_key": False,
        "credential_source": "none",
        "status": "ready",
        "runtime": "builtin",
        "dimensions": 384,
        "secret_storage": "process-memory",
    }

    local = client.put(
        "/api/story/embedding-settings",
        json={"provider": "builtin-local"},
    )
    assert local.status_code == 200
    assert local.json()["provider"] == "builtin-local"
    assert local.json()["model"] == "storyide-local-hash-384-v2"
    assert local.json()["status"] == "ready"

    from backend.story_rag import builtin_local_embeddings

    vectors = builtin_local_embeddings(["潮汐表", "潮汐表"])
    assert len(vectors) == 2
    assert len(vectors[0]) == 384
    assert vectors[0] == vectors[1]
    assert abs(sum(value * value for value in vectors[0]) - 1.0) < 1e-6

    updated = client.put(
        "/api/story/embedding-settings",
        json={
            "provider": "openai-compatible",
            "base_url": "https://embedding.example/v1",
            "model": "text-embedding-3-small",
            "timeout_seconds": 45,
            "api_key": "embedding-secret",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["scope"] == "global"
    assert updated.json()["provider"] == "openai-compatible"
    assert updated.json()["model"] == "text-embedding-3-small"
    assert updated.json()["has_api_key"] is True
    assert updated.json()["status"] == "configured_unverified"
    assert "embedding-secret" not in updated.text

    persisted = client.get("/api/story/embedding-settings")
    assert persisted.status_code == 200
    assert persisted.json()["base_url"] == "https://embedding.example/v1"
    assert persisted.json()["has_api_key"] is True


def test_global_reranker_settings_are_available_and_keep_api_keys_redacted(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    defaults = client.get("/api/story/reranker-settings")
    assert defaults.status_code == 200
    assert defaults.json()["provider"] == "builtin-local"
    assert defaults.json()["model"] == "storyide-local-reranker-v1"
    assert defaults.json()["status"] == "ready"

    updated = client.put(
        "/api/story/reranker-settings",
        json={
            "provider": "openai-compatible",
            "base_url": "https://rerank.example/v1",
            "model": "rerank-v1",
            "api_key": "reranker-secret",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["runtime"] == "remote"
    assert updated.json()["has_api_key"] is True
    assert "reranker-secret" not in updated.text
