from pathlib import Path
import json

from storyos.api.http import api_request
from storyos.context.evaluation import evaluate_retrieval
from storyos.context.rag import get_embedding_index_status, index_embeddings
from storyos.context.embeddings import FakeEmbeddingProvider
from storyos.storage.db import open_project


def test_fixed_queries_report_recall_and_mrr(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapters = {}
    for title, body in (("港口来信", "harbor letter and salt envelope"), ("旧档案", "archive key and sealed room"), ("当前章节", "quiet scene")):
        chapter = api_request(session, "POST", "/api/v1/chapters", {"title": title, "pov": "A", "body": body}).json["chapter"]
        chapters[title] = chapter["id"]

    report = evaluate_retrieval(
        session,
        chapter_id=chapters["当前章节"],
        cases=[
            {"id": "letter", "query": "harbor letter", "expected_ids": [chapters["港口来信"]], "k": 1},
            {"id": "archive", "query": "archive key", "expected_ids": [chapters["旧档案"]], "k": 3},
        ],
    )

    assert report["queries"] == 2
    assert report["hits_at_1"] == 2
    assert report["recall_at_1"] == 1.0
    assert report["mrr"] == 1.0


def test_rag_fixture_set_reports_a_stable_quality_baseline(tmp_path: Path):
    fixtures = json.loads((Path(__file__).parent / "fixtures" / "rag_queries.json").read_text(encoding="utf-8"))
    session = open_project(tmp_path / "book")
    chapters = {}
    for key, title, body in (
        ("ch-letter", "港口来信", "harbor letter and a salt-stained envelope"),
        ("ch-archive", "旧档案", "the archive key opens a sealed records room"),
        ("ch-tide", "潮汐记录", "the tide clock records the missing boat"),
        ("ch-current", "当前章节", "a quiet scene before the next decision"),
    ):
        chapters[key] = api_request(session, "POST", "/api/v1/chapters", {"title": title, "pov": "A", "body": body}).json["chapter"]["id"]

    report = evaluate_retrieval(
        session,
        chapter_id=chapters["ch-current"],
        cases=[{**fixture, "expected_ids": [chapters[fixture["expected_chapter"]]]} for fixture in fixtures],
    )

    assert report["queries"] == 20
    assert report["recall_at_1"] == 1.0
    assert report["mrr"] == 1.0


def test_chinese_queries_are_tokenized_for_lexical_retrieval(tmp_path: Path):
    session = open_project(tmp_path / "book")
    target = api_request(session, "POST", "/api/v1/chapters", {"title": "潮汐表", "pov": "作者", "body": "沈遥在午夜查看潮汐表。"}).json["chapter"]
    current = api_request(session, "POST", "/api/v1/chapters", {"title": "当前章", "pov": "作者", "body": "她继续向前走。"}).json["chapter"]
    report = evaluate_retrieval(
        session,
        chapter_id=current["id"],
        cases=[{"id": "zh", "query": "潮汐表", "expected_ids": [target["id"]], "k": 1}],
    )
    assert report["recall_at_1"] == 1.0


def test_stale_status_is_explicit_and_does_not_auto_enqueue_a_job(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapter = api_request(session, "POST", "/api/v1/chapters", {"title": "旧稿", "pov": "A", "body": "stable text"}).json["chapter"]
    provider = FakeEmbeddingProvider("test-model", 4)
    index_embeddings(
        session,
        index_generation="idx-stale",
        chunks=[{"id": "old", "text": "旧稿\nstable text", "source_ref": {"chapter_id": chapter["id"], "revision_id": chapter["current_revision_id"]}}],
        provider=provider,
    )
    changed = api_request(session, "PUT", f"/api/v1/chapters/{chapter['id']}", {"expected_revision_id": chapter["current_revision_id"], "title": "新稿", "pov": "A", "body": "changed text"})
    assert changed.status == 200

    response = api_request(session, "GET", "/api/v1/rag/index")
    assert response.status == 200
    assert response.json["index"]["rebuild_recommended"] is True
    assert response.json["index"]["active"]["stale"] is True
