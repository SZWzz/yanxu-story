"""Embedding adapters are optional and keep model dimensions isolated."""

from pathlib import Path

from storyos_v1.context.embeddings import FakeEmbeddingProvider
from storyos_v1.context.rag import index_embeddings
from storyos_v1.storage.db import open_project


def test_embedding_model_switch_creates_a_new_index_generation(tmp_path: Path):
    session = open_project(tmp_path / "book")
    first = index_embeddings(
        session,
        index_generation="idx-qwen-1024",
        chunks=[{"id": "chunk-1", "text": "tide"}],
        provider=FakeEmbeddingProvider("Qwen3-Embedding-0.6B", 1024),
    )
    second = index_embeddings(
        session,
        index_generation="idx-openai-1536",
        chunks=[{"id": "chunk-1", "text": "tide"}],
        provider=FakeEmbeddingProvider("text-embedding-3-large", 1536),
    )

    assert first["dimensions"] == 1024
    assert second["dimensions"] == 1536
    assert first["index_generation"] != second["index_generation"]
