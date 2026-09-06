from pathlib import Path
import json

from storyos.api.http import api_request
from storyos.context.embeddings import EmbeddingUnavailable
from storyos.context.rag import get_embedding_index_status, index_embeddings, rebuild_embedding_index, retrieve_story_context
from storyos.jobs.service import cancel_job, get_job, list_events, retry_job
from storyos.jobs.worker import run_once
from storyos.ai.provider import UnconfiguredProvider
from storyos.storage.db import open_project


class QueryAwareProvider:
    name = "test-vector"
    model = "test-vector-model"
    dimensions = 2

    def __init__(self):
        self.tasks = []

    def embed(self, texts, *, task="document"):
        self.tasks.append(task)
        vectors = []
        for text in texts:
            value = str(text).lower()
            vectors.append([1.0, 0.0] if "needle" in value or "semantic" in value else [0.0, 1.0])
        return type("Batch", (), {"vectors": vectors, "provider": self.name, "model": self.model, "dimensions": self.dimensions, "normalization": "none", "model_revision": self.model, "input_hashes": (), "usage": {"input_texts": len(vectors), "task": task}})()


def test_index_status_activates_one_generation_and_records_content_metadata(tmp_path: Path):
    session = open_project(tmp_path / "book")
    provider = QueryAwareProvider()

    first = index_embeddings(
        session,
        index_generation="idx-v1",
        model_revision="model-r1",
        chunker_version="chunker-v1",
        chunks=[{"id": "chunk-1", "text": "first", "source_ref": {"chapter_id": "ch-1", "revision_id": "rev-1"}}],
        provider=provider,
    )
    assert first["status"] == "ready"
    assert first["content_sha256"]
    assert first["chunker_version"] == "chunker-v1"
    assert get_embedding_index_status(session)["active"]["index_generation"] == "idx-v1"

    index_embeddings(
        session,
        index_generation="idx-v2",
        model_revision="model-r2",
        chunker_version="chunker-v2",
        chunks=[{"id": "chunk-1", "text": "second", "source_ref": {"chapter_id": "ch-1", "revision_id": "rev-2"}}],
        provider=provider,
    )
    status = get_embedding_index_status(session)
    assert status["active"]["index_generation"] == "idx-v2"
    assert [item["index_generation"] for item in status["indexes"]] == ["idx-v2", "idx-v1"]
    assert status["indexes"][0]["content_sha256"] != status["indexes"][1]["content_sha256"]


def test_vector_recall_is_added_after_visibility_filters_and_keeps_fallback(tmp_path: Path):
    session = open_project(tmp_path / "book")
    target = api_request(session, "POST", "/api/v1/chapters", {"title": "语义线索", "pov": "A", "body": "semantic target"}).json["chapter"]
    current = api_request(session, "POST", "/api/v1/chapters", {"title": "当前章", "pov": "A", "body": "current chapter"}).json["chapter"]
    provider = QueryAwareProvider()
    index_embeddings(
        session,
        index_generation="idx-recall",
        chunks=[
            {"id": "target", "text": "语义线索\nsemantic target", "source_ref": {"chapter_id": target["id"], "revision_id": target["current_revision_id"]}},
            {"id": "current", "text": "当前章\ncurrent chapter", "source_ref": {"chapter_id": current["id"], "revision_id": current["current_revision_id"]}},
        ],
        provider=provider,
    )

    bundle = retrieve_story_context(
        session,
        chapter_id=current["id"],
        intent={"query": "needle"},
        scope="author",
        max_chars=12000,
        embedding_provider=provider,
    )

    assert bundle.visible_sources[0]["chapter_id"] == target["id"]
    assert bundle.visible_sources[0]["retrieval_channel"] == "vector"
    assert bundle.visible_sources[0]["vector_score"] > bundle.visible_sources[1]["vector_score"]
    assert provider.tasks == ["document", "query"]


def test_rag_index_status_and_rebuild_routes_are_project_scoped(tmp_path: Path, monkeypatch):
    session = open_project(tmp_path / "book")
    api_request(session, "POST", "/api/v1/chapters", {"title": "第一章", "pov": "A", "body": "正文"})
    provider = QueryAwareProvider()
    from storyos.api import http

    monkeypatch.setattr(http, "rag_provider_for", lambda project_id: provider)
    monkeypatch.setattr("storyos.jobs.worker.rag_provider_for", lambda project_id, **kwargs: provider)
    rebuilt = api_request(session, "POST", "/api/v1/rag/index/rebuild", {"chunker_version": "chunker-v1", "idempotency_key": "rag-rebuild-1"})
    assert rebuilt.status == 202
    job_id = rebuilt.json["job"]["id"]
    assert get_job(session, job_id).status == "queued"
    assert run_once(session, worker_id="rag-worker", provider=UnconfiguredProvider()) is True
    completed = get_job(session, job_id)
    assert completed is not None and completed.status == "succeeded"
    assert completed.result["index"]["status"] == "ready"
    assert any(event["event_type"] == "progress" for event in list_events(session, job_id))
    status = api_request(session, "GET", "/api/v1/rag/index")
    assert status.status == 200
    assert status.json["index"]["active"]["chunker_version"] == "chunker-v1"
    assert status.json["index"]["active"]["chunk_count"] == 1
    assert status.json["index"]["active"]["stale"] is False


def test_rag_rebuild_cancellation_keeps_previous_generation_and_marks_build(tmp_path: Path, monkeypatch):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "第一章", "pov": "A", "body": "正文"}).json["chapter"]
    provider = QueryAwareProvider()
    index_embeddings(
        session,
        index_generation="idx-existing",
        chunks=[{"id": "existing", "text": "旧索引", "source_ref": {"chapter_id": chapter["id"], "revision_id": chapter["current_revision_id"]}}],
        provider=provider,
    )
    created = api_request(session, "POST", "/api/v1/rag/index/rebuild", {"idempotency_key": "rag-cancel-1"})
    job_id = created.json["job"]["id"]

    class CancelingProvider(QueryAwareProvider):
        def embed(self, texts, *, task="document"):
            cancel_job(session, job_id)
            return super().embed(texts, task=task)

    monkeypatch.setattr("storyos.jobs.worker.rag_provider_for", lambda project_id, **kwargs: CancelingProvider())
    assert run_once(session, worker_id="rag-cancel-worker", provider=UnconfiguredProvider()) is True

    canceled = get_job(session, job_id)
    assert canceled is not None and canceled.status == "canceled"
    status = get_embedding_index_status(session)
    assert status["active"]["index_generation"] == "idx-existing"
    assert any(item["status"] == "canceled" for item in status["indexes"])


def test_rag_rebuild_failure_can_be_manually_retried(tmp_path: Path, monkeypatch):
    session = open_project(tmp_path / "book")
    api_request(session, "POST", "/api/v1/chapters", {"title": "第一章", "pov": "A", "body": "正文"})
    created = api_request(session, "POST", "/api/v1/rag/index/rebuild", {"idempotency_key": "rag-retry-1"})
    job_id = created.json["job"]["id"]
    def unavailable_provider(project_id, **kwargs):
        raise EmbeddingUnavailable("embedding unavailable")

    monkeypatch.setattr("storyos.jobs.worker.rag_provider_for", unavailable_provider)
    assert run_once(session, worker_id="rag-retry-worker", provider=UnconfiguredProvider()) is True
    failed = get_job(session, job_id)
    assert failed is not None and failed.status == "failed" and failed.error["code"] == "embedding_unavailable"

    retried = retry_job(session, job_id, idempotency_key="rag-retry-2")
    monkeypatch.setattr("storyos.jobs.worker.rag_provider_for", lambda project_id, **kwargs: QueryAwareProvider())
    assert run_once(session, worker_id="rag-retry-worker", provider=UnconfiguredProvider()) is True
    completed = get_job(session, retried.id)
    assert completed is not None and completed.status == "succeeded"


def test_rebuild_reuses_unchanged_chunks_and_embeds_only_new_content(tmp_path: Path):
    session = open_project(tmp_path / "book")
    api_request(session, "POST", "/api/v1/chapters", {"title": "第一章", "pov": "A", "body": "harbor letter"})
    api_request(session, "POST", "/api/v1/chapters", {"title": "第二章", "pov": "A", "body": "forest bell"})

    class CountingProvider(QueryAwareProvider):
        def __init__(self):
            super().__init__()
            self.calls = []

        def embed(self, texts, *, task="document"):
            self.calls.append((list(texts), task))
            return super().embed(texts, task=task)

    provider = CountingProvider()
    first = rebuild_embedding_index(session, provider=provider, batch_size=8)
    assert first["count"] == 2
    assert len(provider.calls) == 1
    assert len(provider.calls[0][0]) == 2

    api_request(session, "POST", "/api/v1/chapters", {"title": "第三章", "pov": "A", "body": "mountain key"})
    second = rebuild_embedding_index(session, provider=provider, batch_size=8)
    assert second["count"] == 3
    assert len(provider.calls) == 2
    assert len(provider.calls[1][0]) == 1
    assert "第三章" in provider.calls[1][0][0]


def test_fixed_rag_query_fixtures_keep_recall_at_one(tmp_path: Path):
    fixture_path = Path(__file__).with_name("fixtures") / "rag_queries.json"
    fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))
    session = open_project(tmp_path / "book")
    chapters = {}
    for item in [
        ("ch-letter", "港口来信", "harbor letter and a salt-stained envelope"),
        ("ch-archive", "旧档案", "the archive key opens a sealed records room"),
        ("ch-tide", "潮汐记录", "the tide clock records the missing boat"),
        ("ch-current", "当前章节", "a quiet scene before the next decision"),
    ]:
        created = api_request(session, "POST", "/api/v1/chapters", {"title": item[1], "pov": "A", "body": item[2]}).json["chapter"]
        chapters[item[0]] = created["id"]

    hits = 0
    for fixture in fixtures:
        bundle = retrieve_story_context(
            session,
            chapter_id=chapters["ch-current"],
            intent={"query": fixture["query"]},
            scope="author",
            max_chars=12000,
        )
        top_ids = [item["chapter_id"] for item in bundle.visible_sources[: fixture["k"]]]
        if chapters[fixture["expected_chapter"]] in top_ids:
            hits += 1
    assert hits / len(fixtures) == 1.0
