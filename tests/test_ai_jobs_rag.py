import pytest

from backend.ai import (
    FakeProvider,
    InvalidModelOutput,
    ModelRequest,
    ProviderUnavailable,
    get_model_settings,
    update_model_settings,
)
from backend.story_jobs import DurableJobService, JobError
from backend.story_job_worker import StoryJobWorker
from backend.story_rag import lexical_search, retrieve_story_context, update_rag_settings
from backend.story_state import StoryStateStore


def test_provider_contract_validates_json_and_keeps_settings_redacted(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    public = update_model_settings(
        store,
        provider="fake",
        base_url="https://provider.example/v1",
        model="story-test",
        api_key="never-write-this-secret",
    )

    assert public["provider"] == "fake"
    assert public["has_api_key"] is True
    assert "never-write-this-secret" not in str(public)
    assert "never-write-this-secret" not in store.db_path.read_text(encoding="utf-8", errors="ignore")

    request = ModelRequest(
        task="direction",
        prompt="请给出一个方向。",
        output_mode="json",
        project_id="alpha",
        input_fingerprint="input-1",
    )
    result = FakeProvider('{"direction":"让灯塔成为冲突中心"}').generate(request)
    assert result.status == "succeeded"
    assert result.output["direction"] == "让灯塔成为冲突中心"
    assert get_model_settings(store)["model"] == "story-test"
    assert get_model_settings(StoryStateStore(tmp_path, project_id="beta"))["model"] == "story-test"

    with pytest.raises(InvalidModelOutput):
        FakeProvider("不是 JSON").generate(request)
    with pytest.raises(ProviderUnavailable):
        ModelRequest.offline(request).generate()


def test_durable_jobs_are_idempotent_project_scoped_and_replayable(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    jobs = DurableJobService(store)
    first = jobs.enqueue(
        task="story.direction",
        input={"chapter_id": "chapter-1", "prompt": "方向"},
        idempotency_key="direction:chapter-1:1",
        input_fingerprint="fp-1",
    )
    same = jobs.enqueue(
        task="story.direction",
        input={"chapter_id": "chapter-1", "prompt": "方向"},
        idempotency_key="direction:chapter-1:1",
        input_fingerprint="fp-1",
    )
    assert same["id"] == first["id"]
    assert first["status"] == "queued"

    running, lease = jobs.claim(worker_id="worker-a")
    assert running["status"] == "running"
    assert jobs.heartbeat(running["id"], lease) is True
    completed = jobs.finish(
        running["id"],
        lease,
        result={"direction": "保留悬念"},
    )
    assert completed["status"] == "succeeded"
    assert [event["event_type"] for event in jobs.events(first["id"])] == [
        "queued",
        "running",
        "succeeded",
    ]

    failed = jobs.enqueue(
        task="story.review",
        input={"chapter_id": "chapter-1"},
        idempotency_key="review:chapter-1:1",
    )
    running_failed, failed_lease = jobs.claim(worker_id="worker-a")
    assert running_failed["id"] == failed["id"]
    jobs.finish(failed["id"], failed_lease, error={"code": "timeout"})
    retried = jobs.retry(failed["id"], idempotency_key="review:chapter-1:2")
    assert retried["status"] == "queued"
    assert retried["attempt"] == 2
    assert jobs.get(retried["id"])["attempt"] == 2

    unknown, unknown_lease = jobs.claim(worker_id="worker-a")
    assert unknown["id"] == retried["id"]
    jobs.recover_expired(now="9999-01-01T00:00:00+00:00")
    assert jobs.get(unknown["id"])["status"] == "outcome_unknown"
    with pytest.raises(JobError, match="outcome_unknown"):
        jobs.retry(unknown["id"], idempotency_key="review:chapter-1:3")

    beta = DurableJobService(StoryStateStore(tmp_path, project_id="beta"))
    assert beta.get(first["id"]) is None


def test_cjk_lexical_rag_is_available_without_a_provider(tmp_path):
    notes = tmp_path / "notes"
    (notes / "chapters").mkdir(parents=True)
    (notes / "chapters" / "opening.md").write_text(
        "顾宁在灯塔查看潮汐表。",
        encoding="utf-8",
    )
    (notes / "chapters" / "other.md").write_text("没有相关内容。", encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    update_rag_settings(store, retrieval_mode="lexical")

    results = lexical_search(notes, "潮汐表")
    assert results[0]["path"] == "chapters/opening.md"
    assert results[0]["score"] > 0

    context = retrieve_story_context(notes, store, "灯塔")
    assert context["provider_status"] == "offline"
    assert context["project_id"] == "alpha"
    assert context["results"][0]["path"] == "chapters/opening.md"


def test_hybrid_rag_fuses_local_dense_graph_and_backlinks_with_local_reranking(tmp_path):
    notes = tmp_path / "notes"
    (notes / "chapters").mkdir(parents=True)
    (notes / "设定").mkdir(parents=True)
    (notes / "chapters" / "opening.md").write_text(
        "顾宁回到旧港。\n\n[[设定/灯塔.md]]",
        encoding="utf-8",
    )
    (notes / "设定" / "灯塔.md").write_text(
        "灯塔规则：潮汐改变时，灯火必须熄灭。",
        encoding="utf-8",
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="顾宁", summary="守灯人")
    store.create_chapter(note_path="chapters/opening.md", title="开场", pov_entity_id=entity["id"])

    context = retrieve_story_context(notes, store, "灯塔")

    assert context["retrieval_mode"] == "hybrid"
    assert context["reranker"]["provider"] == "builtin-local"
    assert context["reranker"]["status"] == "succeeded"
    assert context["index"]["chunk_count"] >= 2
    assert any(item["path"] == "设定/灯塔.md" for item in context["results"])
    assert any(
        item["path"] == "chapters/opening.md" and "backlink" in item["channels"]
        for item in context["results"]
    )
    assert any(item["type"] == "entity" and item["label"] == "顾宁" for item in context["graph_results"])


def test_hybrid_rag_can_use_cloud_reranker_contract_without_persisting_key(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    from backend.story_rag import get_reranker_settings, update_reranker_settings

    configured = update_reranker_settings(
        store,
        provider="openai-compatible",
        base_url="https://rerank.example/v1",
        model="rerank-v1",
        api_key="rerank-secret",
    )
    assert configured["provider"] == "openai-compatible"
    assert configured["runtime"] == "remote"
    assert configured["has_api_key"] is True
    assert "rerank-secret" not in str(configured)
    persisted = get_reranker_settings(store)
    assert persisted["base_url"] == "https://rerank.example/v1"
    assert persisted["model"] == "rerank-v1"
    assert persisted["has_api_key"] is True


def test_story_job_worker_records_provider_outcomes_without_mutating_story_state(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="顾宁")
    chapter = store.create_chapter(note_path="第一章.md", title="第一章")
    jobs = DurableJobService(store)
    job = jobs.enqueue(
        task="story.direction",
        input={"prompt": "请给出方向", "output_mode": "json"},
        idempotency_key="worker-offline-1",
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
    )

    result = StoryJobWorker(store, worker_id="test-worker").run_once(job["id"])
    assert result["status"] == "failed"
    assert result["error"]["code"] == "provider_unavailable"
    assert store.get_entity(entity["id"])["name"] == "顾宁"
    assert store.list_facts() == []
