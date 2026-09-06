from pathlib import Path

from storyos.api import http
from storyos.context.embeddings import FakeEmbeddingProvider
from storyos.context import settings as rag_settings
from storyos.storage.db import open_project


def test_rag_settings_are_process_local_redacted_and_project_scoped(tmp_path: Path):
    first = open_project(tmp_path / "first")
    second = open_project(tmp_path / "second")

    defaults = http.api_request(first, "GET", "/api/v1/settings/rag")
    assert defaults.status == 200
    assert defaults.json["settings"]["mode"] == "auto"
    assert defaults.json["settings"]["profile"] == "local-lite"
    assert defaults.json["settings"]["storage_scope"] == "project"
    assert defaults.json["settings"]["secret_storage"] in {"os-keychain", "process-memory"}
    assert "api_key" not in defaults.json["settings"]

    saved = http.api_request(
        first,
        "PUT",
        "/api/v1/settings/rag",
        {
            "mode": "cloud",
            "profile": "cloud-cn",
            "model": "text-embedding-v4",
            "dimensions": 1024,
            "base_url": "https://embedding.example/v1",
            "reranker_model": "bge-reranker-v2-m3",
            "api_key": "secret-rag-key",
        },
    )
    assert saved.status == 200
    public = saved.json["settings"]
    assert public["mode"] == "cloud"
    assert public["profile"] == "cloud-cn"
    assert public["has_api_key"] is True
    assert public["api_key_hint"] == "…-key"
    assert "secret-rag-key" not in str(saved.json)

    kept = http.api_request(
        first,
        "PUT",
        "/api/v1/settings/rag",
        {"base_url": "https://embedding.example/v1", "api_key": ""},
    )
    assert kept.json["settings"]["has_api_key"] is True

    other = http.api_request(second, "GET", "/api/v1/settings/rag")
    assert other.json["settings"]["has_api_key"] is False

    cleared = http.api_request(first, "PUT", "/api/v1/settings/rag", {"clear_api_key": True})
    assert cleared.status == 200
    assert cleared.json["settings"]["has_api_key"] is False


def test_rag_settings_reject_invalid_mode_profile_dimensions_and_url(tmp_path: Path):
    session = open_project(tmp_path / "book")
    for payload in (
        {"mode": "remote"},
        {"profile": "unknown"},
        {"dimensions": 0},
        {"base_url": "https://user:password@example.com/v1"},
    ):
        response = http.api_request(session, "PUT", "/api/v1/settings/rag", payload)
        assert response.status == 422
        assert response.json["error"]["code"] == "invalid_payload"


def test_rag_settings_test_reports_provider_metadata_without_exposing_key(tmp_path: Path, monkeypatch):
    session = open_project(tmp_path / "book")
    calls = []

    def fake_provider(values):
        calls.append(values)
        return FakeEmbeddingProvider(model="test-embedding", dimensions=4)

    monkeypatch.setattr(http, "rag_provider_for_values", fake_provider)
    response = http.api_request(
        session,
        "POST",
        "/api/v1/settings/rag/test",
        {
            "mode": "local",
            "profile": "local-lite",
            "model": "test-embedding",
            "dimensions": 4,
            "api_key": "one-time-secret",
        },
    )

    assert response.status == 200
    assert response.json == {
        "ok": True,
        "provider": "fake",
        "model": "test-embedding",
        "dimensions": 4,
        "message": "embedding connection succeeded",
    }
    assert calls[0]["api_key"] == "one-time-secret"
    assert "one-time-secret" not in str(response.json)


def test_cloud_rag_index_requires_an_explicit_base_url(tmp_path: Path):
    session = open_project(tmp_path / "book")
    response = http.api_request(
        session,
        "POST",
        "/api/v1/settings/rag/test",
        {"mode": "cloud", "profile": "cloud-cn", "model": "text-embedding-v4", "dimensions": 1024},
    )
    assert response.status == 503
    assert response.json["error"]["code"] == "embedding_unavailable"


def test_reranker_connection_test_uses_explicit_endpoint_contract(tmp_path: Path, monkeypatch):
    session = open_project(tmp_path / "book")
    calls = []

    class FakeReranker:
        name = "fake-reranker"
        model = "bge-reranker-v2-m3"

        def rerank(self, request):
            calls.append(request)
            return type("Batch", (), {"provider": self.name, "model": self.model})()

    monkeypatch.setattr(http, "reranker_for_values", lambda values: FakeReranker())
    response = http.api_request(
        session,
        "POST",
        "/api/v1/settings/rag/reranker/test",
        {"mode": "cloud", "base_url": "https://rerank.example/v1", "reranker_model": "bge-reranker-v2-m3", "api_key": "secret"},
    )

    assert response.status == 200
    assert response.json == {"ok": True, "provider": "fake-reranker", "model": "bge-reranker-v2-m3", "message": "reranker connection succeeded"}
    assert calls[0].documents == ({"id": "test", "text": "StoryOS RAG connection test"},)


def test_non_secret_rag_settings_survive_engine_restart_without_db_key(tmp_path: Path, monkeypatch):
    project_root = tmp_path / "book"
    session = open_project(project_root)
    saved = http.api_request(
        session,
        "PUT",
        "/api/v1/settings/rag",
        {"mode": "local", "profile": "local-quality", "model": "test-model", "dimensions": 8, "model_path": "/models/test"},
    )
    assert saved.status == 200

    connection = session.connect()
    try:
        raw = connection.execute("SELECT rag_settings_json FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()[0]
    finally:
        connection.close()
    assert "test-model" in raw
    assert "api_key" not in raw

    rag_settings._SETTINGS.clear()
    restarted = open_project(project_root)
    loaded = http.api_request(restarted, "GET", "/api/v1/settings/rag")
    assert loaded.json["settings"]["mode"] == "local"
    assert loaded.json["settings"]["profile"] == "local-quality"
    assert loaded.json["settings"]["model"] == "test-model"
    assert loaded.json["settings"]["storage_scope"] == "project"
    provider = rag_settings.provider_for(restarted.project_id, session=restarted)
    assert provider.model == "test-model"
    assert provider.model_path == "/models/test"


def test_rag_key_uses_secret_store_and_never_enters_project_json(tmp_path: Path, monkeypatch):
    class DurableFakeStore:
        name = "os-keychain"
        durable = True

        def __init__(self):
            self.values = {}

        def get(self, account):
            return self.values.get(account, "")

        def set(self, account, value):
            self.values[account] = value

        def delete(self, account):
            self.values.pop(account, None)

    store = DurableFakeStore()
    monkeypatch.setattr(rag_settings, "_SECRET_STORE", store)
    project_root = tmp_path / "book"
    session = open_project(project_root)
    response = http.api_request(session, "PUT", "/api/v1/settings/rag", {"model": "test-model", "api_key": "durable-secret"})
    assert response.status == 200
    assert response.json["settings"]["secret_storage"] == "os-keychain"

    connection = session.connect()
    try:
        raw = connection.execute("SELECT rag_settings_json FROM project_meta WHERE project_id = ?", (session.project_id,)).fetchone()[0]
    finally:
        connection.close()
    assert "durable-secret" not in raw

    rag_settings._SETTINGS.clear()
    restarted = open_project(project_root)
    loaded = http.api_request(restarted, "GET", "/api/v1/settings/rag")
    assert loaded.json["settings"]["has_api_key"] is True


def test_rag_copy_does_not_reuse_original_key_slot(tmp_path: Path, monkeypatch):
    class DurableFakeStore:
        name = "os-keychain"
        durable = True

        def __init__(self):
            self.values = {}

        def get(self, account):
            return self.values.get(account, "")

        def set(self, account, value):
            self.values[account] = value

        def delete(self, account):
            self.values.pop(account, None)

    store = DurableFakeStore()
    monkeypatch.setattr(rag_settings, "_SECRET_STORE", store)
    original = open_project(tmp_path / "original")
    http.api_request(original, "PUT", "/api/v1/settings/rag", {"model": "embedding", "api_key": "original-key"})
    copied = open_project(tmp_path / "copy")
    with copied.transaction() as connection:
        connection.execute("UPDATE project_meta SET project_id = ?", (original.project_id,))
    rag_settings._SETTINGS.clear()
    loaded = http.api_request(open_project(tmp_path / "copy"), "GET", "/api/v1/settings/rag")
    assert loaded.json["settings"]["has_api_key"] is False
