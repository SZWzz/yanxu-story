"""Whole-book memory retrieval keeps hard visibility boundaries."""

from pathlib import Path

from storyos_v1.ai.provider import ModelRequest, ModelResult
from storyos_v1.api.http import api_request
from storyos_v1.context.rag import retrieve_story_context, rerank_candidates
from storyos_v1.storage.db import open_project


class FailingProvider:
    name = "failing"

    def generate(self, request: ModelRequest) -> ModelResult:
        raise RuntimeError("provider unavailable")


def test_retrieval_keeps_early_foreshadowing_in_a_late_chapter(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapters = []
    for index in range(10):
        chapters.append(
            api_request(
                session,
                "POST",
                "/api/v1/chapters",
                {"title": f"Chapter {index + 1}", "pov": "A", "body": f"chapter {index + 1} body"},
            ).json["chapter"]
        )
    thread = api_request(
        session,
        "POST",
        "/api/v1/threads",
        {"payload": {"label": "thread-1", "first_seen_chapter": 1, "last_seen_chapter": 4}},
    ).json["thread"]

    bundle = retrieve_story_context(
        session,
        chapter_id=chapters[-1]["id"],
        intent={"thread_ids": [thread["id"]], "entities": []},
        max_chars=12000,
    )

    assert thread["id"] in bundle.manifest["threads"]
    assert any(source["chapter_id"] == chapters[0]["id"] for source in bundle.visible_sources)


def test_pov_and_future_filters_run_before_llm_reranking(tmp_path: Path):
    session = open_project(tmp_path / "book")
    chapters = [
        api_request(session, "POST", "/api/v1/chapters", {"title": "One", "pov": "A", "body": "visible"}).json["chapter"],
        api_request(session, "POST", "/api/v1/chapters", {"title": "Two", "pov": "A", "body": "visible"}).json["chapter"],
        api_request(session, "POST", "/api/v1/chapters", {"title": "Three", "pov": "A", "body": "target"}).json["chapter"],
        api_request(session, "POST", "/api/v1/chapters", {"title": "Four", "pov": "A", "body": "future secret"}).json["chapter"],
        api_request(session, "POST", "/api/v1/chapters", {"title": "Other", "pov": "B", "body": "other pov"}).json["chapter"],
    ]

    bundle = retrieve_story_context(session, chapter_id=chapters[2]["id"], intent={"entities": ["entity-1"]}, scope="pov", max_chars=12000)

    assert all(source["display_order"] <= 3 for source in bundle.visible_sources)
    assert all(source["pov"] == "A" for source in bundle.visible_sources)


def test_reranker_failure_falls_back_to_deterministic_order():
    candidates = [{"id": "exact", "score": 8}, {"id": "summary", "score": 5}]
    assert [item["id"] for item in rerank_candidates(candidates, {"query": "mystery"}, provider=FailingProvider())] == ["exact", "summary"]
