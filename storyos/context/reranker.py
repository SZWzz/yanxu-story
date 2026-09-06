"""Provider-neutral reranking contract and a small HTTP adapter.

The adapter deliberately uses an explicit ``POST /rerank`` contract rather
than pretending that every provider speaks chat completions.  The endpoint
accepts ``model``, ``query`` and ``documents`` and returns ranked document IDs
with optional scores.  Retrieval remains deterministic when the adapter is
not configured or returns an invalid/failing response.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Protocol
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit


class RerankerUnavailable(RuntimeError):
    """The selected reranker endpoint is not configured or reachable."""


class RerankerServiceError(RuntimeError):
    """The reranker endpoint returned an unusable response."""


@dataclass(frozen=True)
class RerankRequest:
    query: str
    documents: tuple[dict[str, str], ...]
    top_n: int | None = None

    def __post_init__(self) -> None:
        if not str(self.query).strip():
            raise ValueError("rerank query is required")
        if not self.documents:
            raise ValueError("rerank documents are required")
        ids = [str(document.get("id", "")) for document in self.documents]
        if any(not item for item in ids) or len(ids) != len(set(ids)):
            raise ValueError("rerank document ids must be present and unique")
        if self.top_n is not None and int(self.top_n) < 1:
            raise ValueError("rerank top_n must be positive")


@dataclass(frozen=True)
class RerankBatch:
    ranked_ids: tuple[str, ...]
    scores: dict[str, float]
    provider: str
    model: str
    usage: dict[str, int] | None = None


class RerankerProvider(Protocol):
    name: str
    model: str

    def rerank(self, request: RerankRequest) -> RerankBatch: ...


class HttpRerankerProvider:
    """HTTP adapter for the explicit StoryOS-compatible ``/rerank`` API."""

    name = "http-reranker"

    def __init__(self, *, base_url: str, model: str, api_key: str = "", timeout: float = 30.0):
        value = str(base_url or "").strip().rstrip("/")
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RerankerUnavailable("reranker base_url must be an http(s) URL")
        if parsed.username or parsed.password:
            raise RerankerUnavailable("reranker base_url must not contain credentials")
        if not str(model).strip():
            raise RerankerUnavailable("reranker model is required")
        self.base_url = value
        self.model = str(model).strip()
        self.api_key = str(api_key or "")
        self.timeout = max(1.0, min(float(timeout), 120.0))

    def rerank(self, request: RerankRequest) -> RerankBatch:
        payload: dict[str, Any] = {
            "model": self.model,
            "query": request.query,
            "documents": list(request.documents),
        }
        if request.top_n is not None:
            payload["top_n"] = int(request.top_n)
        endpoint = self.base_url if self.base_url.endswith("/rerank") else f"{self.base_url}/rerank"
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            with urllib_request.urlopen(urllib_request.Request(endpoint, data=body, headers=headers, method="POST"), timeout=self.timeout) as response:
                raw = response.read()
        except urllib_error.HTTPError as exc:
            raise RerankerServiceError(f"reranker returned HTTP {exc.code}") from exc
        except (urllib_error.URLError, TimeoutError, OSError) as exc:
            raise RerankerUnavailable(f"reranker connection failed: {exc}") from exc
        try:
            parsed = json.loads(raw.decode("utf-8"))
            rows = parsed["results"]
            if not isinstance(rows, list):
                raise TypeError("results must be a list")
            ranked_ids: list[str] = []
            scores: dict[str, float] = {}
            for row in rows:
                if not isinstance(row, dict) or not str(row.get("id", "")).strip():
                    raise ValueError("rerank result id is required")
                item_id = str(row["id"])
                if item_id in scores or item_id in ranked_ids:
                    raise ValueError("rerank result ids must be unique")
                ranked_ids.append(item_id)
                if row.get("score") is not None:
                    scores[item_id] = float(row["score"])
            usage = parsed.get("usage") if isinstance(parsed, dict) and isinstance(parsed.get("usage"), dict) else None
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError, OverflowError) as exc:
            raise RerankerServiceError("reranker response did not contain valid results") from exc
        return RerankBatch(tuple(ranked_ids), scores, self.name, self.model, usage=usage)
