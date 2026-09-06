"""Optional embedding adapters with explicit model and dimension metadata."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Protocol, Sequence
from urllib import error as urllib_error
from urllib import request as urllib_request


_EMBEDDING_TASKS = frozenset({"document", "query"})


def _task_inputs(texts: Sequence[str], task: str) -> tuple[list[str], tuple[str, ...], str]:
    task = str(task or "document").strip().lower()
    if task not in _EMBEDDING_TASKS:
        raise ValueError("embedding task must be document or query")
    raw = [str(text) for text in texts]
    hashes = tuple(hashlib.sha256(text.encode("utf-8")).hexdigest() for text in raw)
    return [f"{task}: {text}" for text in raw], hashes, task


class EmbeddingUnavailable(RuntimeError):
    """The selected local model or remote service is unavailable."""


class EmbeddingServiceError(RuntimeError):
    """The embedding service returned an unusable response."""


@dataclass(frozen=True)
class EmbeddingBatch:
    vectors: list[list[float]]
    provider: str
    model: str
    dimensions: int
    normalization: str = "none"
    usage: dict[str, int] | None = None
    model_revision: str = ""
    input_hashes: tuple[str, ...] = ()


class EmbeddingProvider(Protocol):
    name: str
    model: str
    dimensions: int

    def embed(self, texts: Sequence[str], *, task: str = "document") -> EmbeddingBatch: ...


class FakeEmbeddingProvider:
    """Deterministic provider used by tests; it never imports ML packages."""

    name = "fake"

    def __init__(self, model: str, dimensions: int):
        if not model.strip() or dimensions < 1:
            raise ValueError("model and positive dimensions are required")
        self.model = model
        self.dimensions = int(dimensions)

    def embed(self, texts: Sequence[str], *, task: str = "document") -> EmbeddingBatch:
        prepared, input_hashes, task = _task_inputs(texts, task)
        vectors: list[list[float]] = []
        for text in prepared:
            seed = hashlib.sha256(f"{self.model}\0{text}".encode("utf-8")).digest()
            values = [((seed[index % len(seed)] / 255.0) * 2.0) - 1.0 for index in range(self.dimensions)]
            vectors.append(values)
        return EmbeddingBatch(vectors, self.name, self.model, self.dimensions, usage={"input_texts": len(vectors), "task": task}, model_revision=self.model, input_hashes=input_hashes)


class LocalEmbeddingProvider:
    """Lazy local adapter; optional transformers dependencies load only on use."""

    name = "local"

    def __init__(self, *, model: str, model_path: str | None = None, dimensions: int = 1024):
        self.model = model
        self.model_path = str(model_path or "").strip()
        self.dimensions = int(dimensions)

    def embed(self, texts: Sequence[str], *, task: str = "document") -> EmbeddingBatch:
        prepared, input_hashes, task = _task_inputs(texts, task)
        if self.model_path and not Path(self.model_path).exists():
            raise EmbeddingUnavailable(f"local embedding model not found: {self.model_path}")
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]
        except ImportError as exc:
            raise EmbeddingUnavailable("sentence-transformers is not installed") from exc
        try:
            model = SentenceTransformer(self.model_path or self.model)
            raw = model.encode(prepared, normalize_embeddings=False)
            vectors = [[float(value) for value in row] for row in raw]
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise EmbeddingUnavailable(f"local embedding failed: {exc}") from exc
        dimensions = len(vectors[0]) if vectors else self.dimensions
        if any(len(vector) != dimensions for vector in vectors):
            raise EmbeddingServiceError("local embedding vectors have inconsistent dimensions")
        return EmbeddingBatch(vectors, self.name, self.model, dimensions, usage={"input_texts": len(vectors), "task": task}, model_revision=self.model, input_hashes=input_hashes)


class OpenAICompatibleEmbeddingProvider:
    """Cloud adapter for OpenAI-compatible `/embeddings` endpoints."""

    name = "openai-compatible"

    def __init__(self, *, base_url: str, model: str, api_key: str = "", dimensions: int = 0, timeout: float = 30.0):
        if not str(base_url).strip() or not str(model).strip():
            raise EmbeddingUnavailable("embedding provider is not configured")
        self.base_url = str(base_url).rstrip("/")
        self.model = str(model).strip()
        self.api_key = str(api_key or "")
        self.dimensions = int(dimensions or 0)
        self.timeout = max(1.0, min(float(timeout), 120.0))

    def embed(self, texts: Sequence[str], *, task: str = "document") -> EmbeddingBatch:
        prepared, input_hashes, _ = _task_inputs(texts, task)
        request_payload: dict[str, Any] = {"model": self.model, "input": prepared}
        if self.dimensions:
            request_payload["dimensions"] = self.dimensions
        body = json.dumps(request_payload, ensure_ascii=False).encode("utf-8")
        endpoint = self.base_url if self.base_url.endswith("/embeddings") else f"{self.base_url}/embeddings"
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            with urllib_request.urlopen(urllib_request.Request(endpoint, data=body, headers=headers, method="POST"), timeout=self.timeout) as response:
                raw = response.read()
        except urllib_error.HTTPError as exc:
            raise EmbeddingServiceError(f"embedding provider returned HTTP {exc.code}") from exc
        except (urllib_error.URLError, TimeoutError, OSError) as exc:
            raise EmbeddingUnavailable(f"embedding provider connection failed: {exc}") from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
            rows = sorted(payload["data"], key=lambda item: item.get("index", 0))
            vectors = [[float(value) for value in row["embedding"]] for row in rows]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise EmbeddingServiceError("embedding response did not contain data embeddings") from exc
        dimensions = len(vectors[0]) if vectors else self.dimensions
        if any(len(vector) != dimensions for vector in vectors):
            raise EmbeddingServiceError("embedding vectors have inconsistent dimensions")
        if self.dimensions and dimensions != self.dimensions:
            raise EmbeddingServiceError(f"embedding dimensions changed: expected {self.dimensions}, got {dimensions}")
        raw_usage = payload.get("usage") if isinstance(payload, dict) else None
        usage = dict(raw_usage) if isinstance(raw_usage, dict) else {"input_texts": len(vectors)}
        usage.setdefault("input_texts", len(vectors))
        model_revision = str(payload.get("model", self.model) or self.model)
        return EmbeddingBatch(vectors, self.name, self.model, dimensions, usage=usage, model_revision=model_revision, input_hashes=input_hashes)


def create_embedding_provider(settings: dict[str, Any]) -> EmbeddingProvider:
    """Create an adapter without importing optional local ML dependencies."""

    profile = str(settings.get("profile", settings.get("embedding_profile", "local-lite"))).strip().lower()
    if profile.startswith("cloud") or settings.get("provider") in {"cloud", "openai-compatible"}:
        default_model = "text-embedding-3-large" if profile in {"cloud-openai", "cloud-openai-compatible"} else "text-embedding-v4"
        model = str(settings.get("model", default_model))
        workspace_id = str(settings.get("workspace_id", settings.get("workspaceId", ""))).strip()
        default_base = f"https://{workspace_id}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1" if workspace_id and model == "text-embedding-v4" else "https://api.openai.com/v1"
        return OpenAICompatibleEmbeddingProvider(
            base_url=str(settings.get("base_url", default_base)),
            model=model,
            api_key=str(settings.get("api_key", "")),
            dimensions=int(settings.get("dimensions", 0) or 0),
            timeout=float(settings.get("timeout", 30.0)),
        )
    model = str(settings.get("model", "Qwen3-Embedding-0.6B" if profile == "local-lite" else "BAAI/bge-m3"))
    dimensions = int(settings.get("dimensions", 1024 if profile == "local-lite" else 1024))
    return LocalEmbeddingProvider(model=model, model_path=settings.get("model_path"), dimensions=dimensions)
