"""Provider-neutral Reranker contract and safe fallback behavior."""

from pathlib import Path

from storyos.context.rag import rerank_candidates
from storyos.context.reranker import RerankBatch, RerankRequest


class RecordingReranker:
    name = "test-reranker"
    model = "bge-reranker-v2-m3"

    def __init__(self):
        self.requests: list[RerankRequest] = []

    def rerank(self, request: RerankRequest) -> RerankBatch:
        self.requests.append(request)
        return RerankBatch(
            ranked_ids=("summary", "exact"),
            scores={"summary": 0.91, "exact": 0.62},
            provider=self.name,
            model=self.model,
            usage={"documents": len(request.documents)},
        )


def test_reranker_contract_receives_only_filtered_documents_and_preserves_scores():
    provider = RecordingReranker()
    candidates = [
        {"id": "exact", "score": 8, "text": "exact evidence", "pov": "A"},
        {"id": "summary", "score": 5, "text": "summary evidence", "pov": "A"},
    ]

    ranked = rerank_candidates(candidates, {"query": "mystery"}, provider=provider)

    assert [item["id"] for item in ranked] == ["summary", "exact"]
    assert ranked[0]["rerank_score"] == 0.91
    assert ranked[1]["rerank_score"] == 0.62
    assert provider.requests[0].query == "mystery"
    assert provider.requests[0].documents == (
        {"id": "exact", "text": "exact evidence"},
        {"id": "summary", "text": "summary evidence"},
    )


def test_reranker_provider_failure_falls_back_without_mutating_candidates():
    class BrokenReranker:
        name = "broken"
        model = "broken"

        def rerank(self, request: RerankRequest) -> RerankBatch:
            raise RuntimeError("service unavailable")

    candidates = [{"id": "exact", "score": 8}, {"id": "summary", "score": 5}]
    ranked = rerank_candidates(candidates, {"query": "mystery"}, provider=BrokenReranker())

    assert [item["id"] for item in ranked] == ["exact", "summary"]
    assert all("rerank_score" not in item for item in ranked)


def test_http_reranker_uses_explicit_endpoint_contract(monkeypatch):
    from storyos.context.reranker import HttpRerankerProvider

    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"results":[{"id":"summary","score":0.9},{"id":"exact","score":0.4}],"usage":{"documents":2}}'

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.headers)
        captured["body"] = request.data
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("storyos.context.reranker.urllib_request.urlopen", fake_urlopen)
    provider = HttpRerankerProvider(base_url="https://rerank.example/v1", model="bge-reranker-v2-m3", api_key="secret")
    result = provider.rerank(RerankRequest(query="mystery", documents=({"id": "exact", "text": "evidence"},)))

    assert captured["url"] == "https://rerank.example/v1/rerank"
    assert captured["headers"]["Authorization"] == "Bearer secret"
    assert result.ranked_ids == ("summary", "exact")
    assert result.scores["summary"] == 0.9
