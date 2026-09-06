"""Release-level RAG flow against a local OpenAI-compatible provider stub."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

from storyos.ai.provider import UnconfiguredProvider
from storyos.api.http import api_request
from storyos.jobs.service import get_job
from storyos.jobs.worker import run_once
from storyos.context.rag import retrieve_story_context
from storyos.storage.db import open_project
from storyos.versions.export import backup_artifact


class _RagProviderHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []
    embedding_failure = False
    reranker_failure = False

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append({"path": self.path, "body": body, "authorization": self.headers.get("Authorization")})
        if self.path.endswith("/embeddings"):
            if type(self).embedding_failure:
                self._reply(503, {"error": {"message": "embedding unavailable"}})
                return
            inputs = body.get("input", [])
            vectors = []
            for value in inputs:
                text = str(value).lower()
                vectors.append([1.0, 0.0] if "needle" in text or "semantic target" in text else [0.0, 1.0])
            self._reply(200, {"model": "stub-embedding-revision-2", "data": [{"index": index, "embedding": vector} for index, vector in enumerate(vectors)], "usage": {"prompt_tokens": len(vectors), "total_tokens": len(vectors)}})
            return
        if self.path.endswith("/rerank"):
            if type(self).reranker_failure:
                self._reply(500, {"error": {"message": "reranker unavailable"}})
                return
            documents = list(body.get("documents", []))
            ordered = sorted(documents, key=lambda item: "semantic target" not in str(item.get("text", "")).lower())
            self._reply(200, {"results": [{"id": item["id"], "score": 0.95 - index * 0.1} for index, item in enumerate(ordered)], "usage": {"documents": len(ordered)}})
            return
        self._reply(404, {"error": {"message": "unknown endpoint"}})

    def _reply(self, status: int, payload: dict) -> None:
        response = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, format: str, *args: object) -> None:
        return


def _server():
    _RagProviderHandler.requests = []
    _RagProviderHandler.embedding_failure = False
    _RagProviderHandler.reranker_failure = False
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RagProviderHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_real_rag_provider_stub_closes_settings_index_retrieval_and_fallback(tmp_path: Path):
    server, thread = _server()
    secret = "rag-e2e-secret"
    try:
        session = open_project(tmp_path / "book")
        base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        saved = api_request(
            session,
            "PUT",
            "/api/v1/settings/rag",
            {"mode": "cloud", "profile": "cloud-cn", "model": "stub-embedding", "dimensions": 2, "base_url": base_url, "reranker_model": "stub-reranker", "api_key": secret},
        )
        assert saved.status == 200 and secret not in json.dumps(saved.json)

        tested = api_request(session, "POST", "/api/v1/settings/rag/test", {"mode": "cloud", "model": "stub-embedding", "dimensions": 2, "base_url": base_url, "api_key": secret})
        assert tested.status == 200 and tested.json["dimensions"] == 2 and secret not in json.dumps(tested.json)

        target = api_request(session, "POST", "/api/v1/chapters", {"title": "语义线索", "pov": "A", "body": "semantic target"}).json["chapter"]
        current = api_request(session, "POST", "/api/v1/chapters", {"title": "当前章节", "pov": "A", "body": "ordinary context"}).json["chapter"]
        queued = api_request(session, "POST", "/api/v1/rag/index/rebuild", {"idempotency_key": "rag-e2e-rebuild", "batch_size": 1})
        assert queued.status == 202
        assert run_once(session, worker_id="rag-e2e-worker", provider=UnconfiguredProvider()) is True
        completed = get_job(session, queued.json["job"]["id"])
        assert completed is not None and completed.status == "succeeded"

        bundle = retrieve_story_context(session, chapter_id=current["id"], intent={"query": "needle"}, scope="author", max_chars=12000)
        assert bundle.visible_sources[0]["chapter_id"] == target["id"]
        assert bundle.visible_sources[0]["rerank_score"] == 0.95

        _RagProviderHandler.reranker_failure = True
        fallback = retrieve_story_context(session, chapter_id=current["id"], intent={"query": "needle"}, scope="author", max_chars=12000)
        assert fallback.visible_sources and all("rerank_score" not in item for item in fallback.visible_sources)

        requests = _RagProviderHandler.requests
        embedding_requests = [item for item in requests if item["path"].endswith("/embeddings")]
        rerank_requests = [item for item in requests if item["path"].endswith("/rerank")]
        assert any(item["body"].get("dimensions") == 2 for item in embedding_requests)
        assert any("document: " in value for item in embedding_requests for value in item["body"].get("input", []))
        assert any("query: " in value for item in embedding_requests for value in item["body"].get("input", []))
        assert rerank_requests[0]["body"]["model"] == "stub-reranker"
        assert all(secret not in json.dumps(item["body"]) for item in requests)

        database_bytes = session.database_path.read_bytes()
        backup = backup_artifact(session)
        backup_bytes = Path(session.root / "artifacts" / next(path.name for path in session.root.joinpath("artifacts").iterdir() if path.name.endswith(".zip"))).read_bytes()
        assert secret.encode("utf-8") not in database_bytes
        assert secret.encode("utf-8") not in backup_bytes
        assert backup["kind"] == "backup"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_real_rag_provider_stub_maps_embedding_and_reranker_failures(tmp_path: Path):
    server, thread = _server()
    try:
        session = open_project(tmp_path / "book")
        base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        payload = {"mode": "cloud", "profile": "cloud-cn", "model": "stub-embedding", "dimensions": 2, "base_url": base_url, "reranker_model": "stub-reranker", "api_key": "secret"}
        _RagProviderHandler.embedding_failure = True
        embedding = api_request(session, "POST", "/api/v1/settings/rag/test", payload)
        assert embedding.status == 502 and embedding.json["error"]["code"] == "embedding_error"

        _RagProviderHandler.embedding_failure = False
        _RagProviderHandler.reranker_failure = True
        reranker = api_request(session, "POST", "/api/v1/settings/rag/reranker/test", payload)
        assert reranker.status == 502 and reranker.json["error"]["code"] == "reranker_error"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
