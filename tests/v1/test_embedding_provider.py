"""Embedding adapters are optional and keep model dimensions isolated."""

import json
import hashlib
from pathlib import Path

from storyos.context.embeddings import FakeEmbeddingProvider, OpenAICompatibleEmbeddingProvider
from storyos.context.rag import index_embeddings
from storyos.storage.db import open_project


def test_embedding_batches_are_task_aware_and_carry_replay_metadata():
    provider = FakeEmbeddingProvider("Qwen3-Embedding-0.6B", 4)
    document = provider.embed(["故事线索"], task="document")
    query = provider.embed(["故事线索"], task="query")

    assert document.vectors != query.vectors
    assert document.input_hashes == (hashlib.sha256("故事线索".encode("utf-8")).hexdigest(),)
    assert query.input_hashes == document.input_hashes
    assert document.model_revision == provider.model
    assert document.usage == {"input_texts": 1, "task": "document"}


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


def test_openai_compatible_embedding_sends_configured_dimensions(monkeypatch):
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return json.dumps({"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3, 0.4]}]}).encode("utf-8")

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        return Response()

    monkeypatch.setattr("storyos.context.embeddings.urllib_request.urlopen", fake_urlopen)
    provider = OpenAICompatibleEmbeddingProvider(base_url="https://embedding.example/v1", model="text-embedding-v4", dimensions=4)
    result = provider.embed(["故事线索"], task="query")

    body = json.loads(calls[0][0].data.decode("utf-8"))
    assert body["dimensions"] == 4
    assert body["input"] == ["query: 故事线索"]
    assert result.usage == {"input_texts": 1}


def test_large_index_stays_within_bounded_embedding_batches(tmp_path: Path):
    session = open_project(tmp_path / "book")

    class RecordingProvider(FakeEmbeddingProvider):
        def __init__(self):
            super().__init__("large-book-model", 8)
            self.batch_sizes = []

        def embed(self, texts, *, task="document"):
            self.batch_sizes.append(len(texts))
            return super().embed(texts, task=task)

    provider = RecordingProvider()
    result = index_embeddings(
        session,
        index_generation="idx-large-book",
        chunks=[{"id": f"chunk-{index}", "text": f"chapter fragment {index}"} for index in range(1000)],
        provider=provider,
        batch_size=64,
    )

    assert result["status"] == "ready"
    assert result["count"] == 1000
    assert provider.batch_sizes == [64] * 15 + [40]


def test_10000_chunk_index_regression_uses_bounded_batches(tmp_path: Path):
    session = open_project(tmp_path / "book")

    class RecordingProvider(FakeEmbeddingProvider):
        def __init__(self):
            super().__init__("ten-thousand-model", 4)
            self.calls = 0

        def embed(self, texts, *, task="document"):
            self.calls += 1
            return super().embed(texts, task=task)

    provider = RecordingProvider()
    result = index_embeddings(
        session,
        index_generation="idx-10k",
        chunks=[{"id": f"chunk-{index}", "text": f"fragment {index}"} for index in range(10000)],
        provider=provider,
        batch_size=256,
    )

    assert result["status"] == "ready"
    assert result["count"] == 10000
    assert provider.calls == 40
