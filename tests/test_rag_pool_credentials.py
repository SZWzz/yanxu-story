from __future__ import annotations

from backend.provider_credentials import clear_provider_api_key, set_provider_api_key
from backend.story_rag import (
    get_embedding_settings,
    get_reranker_settings,
    update_embedding_settings,
    update_reranker_settings,
)
from backend.story_state import StoryStateStore


def test_embedding_and_reranker_reuse_shared_provider_pool_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("STORYIDE_CREDENTIALS_DIR", str(tmp_path / "creds"))
    monkeypatch.delenv("STORYIDE_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("STORYIDE_RERANKER_API_KEY", raising=False)
    store = StoryStateStore(tmp_path / "story.sqlite3", project_id="alpha")
    set_provider_api_key("siliconflow", "sk-pool-secret")
    try:
        emb = update_embedding_settings(
            store,
            provider="openai-compatible",
            base_url="https://api.siliconflow.cn/v1",
            model="BAAI/bge-m3",
            pool_provider_id="siliconflow",
        )
        assert emb["pool_provider_id"] == "siliconflow"
        assert emb["credential_source"] == "pool"
        assert emb["has_api_key"] is True
        assert emb["secret_storage"] == "credential-pool"

        fetched = get_embedding_settings(store)
        assert fetched["pool_provider_id"] == "siliconflow"
        assert fetched["credential_source"] == "pool"
        assert fetched["has_api_key"] is True

        overridden = update_embedding_settings(store, api_key="sk-override")
        assert overridden["credential_source"] == "override"
        assert overridden["has_api_key"] is True

        cleared = update_embedding_settings(store, clear_api_key=True)
        assert cleared["credential_source"] == "pool"
        assert cleared["has_api_key"] is True

        rer = update_reranker_settings(
            store,
            provider="openai-compatible",
            base_url="https://api.siliconflow.cn/v1",
            model="BAAI/bge-reranker-v2-m3",
            pool_provider_id="siliconflow",
        )
        assert rer["pool_provider_id"] == "siliconflow"
        assert rer["credential_source"] == "pool"
        assert rer["has_api_key"] is True
        assert get_reranker_settings(store)["credential_source"] == "pool"

        detached = update_reranker_settings(store, pool_provider_id="")
        assert detached["pool_provider_id"] == ""
        assert detached["credential_source"] == "none"
        assert detached["has_api_key"] is False
    finally:
        clear_provider_api_key("siliconflow")
