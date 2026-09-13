"""Provider-optional hybrid retrieval built on the current note vault.

The retrieval contract intentionally fuses note text, local/remote vectors,
the project knowledge graph and derived backlinks. The local vector and
reranker runtimes are deterministic standard-library baselines, not silently
downloaded pretrained models; remote providers are explicit adapters with
redacted secrets and observable fallback states.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from threading import RLock
from typing import Any, Mapping
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlsplit

from .story_state import StoryStateError, StoryStateStore
from .utils import validate_path_security


_WORD_RE = re.compile(r"[A-Za-z0-9_\-]+", re.UNICODE)
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
RAG_RETRIEVAL_MODES = {"lexical", "hybrid"}
RAG_RETRIEVAL_MODE = "hybrid"
RAG_INDEX_SCOPE = "project_notes"
RAG_DEFAULT_MAX_RESULTS = 20
RAG_MAX_RESULTS = 100
RAG_GLOBAL_SCOPE_ID = "__global__"
EMBEDDING_PROVIDERS = {"builtin-local", "openai-compatible"}
EMBEDDING_LEGACY_PROVIDERS = {"offline"}
EMBEDDING_LOCAL_MODEL = "storyide-local-hash-384"
EMBEDDING_LOCAL_DIMENSIONS = 384
EMBEDDING_DEFAULT_TIMEOUT = 30.0
RERANKER_PROVIDERS = {"builtin-local", "openai-compatible"}
RERANKER_LOCAL_MODEL = "storyide-local-reranker-v1"
RERANKER_DEFAULT_TIMEOUT = 30.0
_EMBEDDING_SECRET_VALUES: dict[str, str] = {}
_RERANKER_SECRET_VALUES: dict[str, str] = {}
_EMBEDDING_SETTINGS_LOCK = RLock()


def _ensure_rag_settings_table(store: StoryStateStore) -> None:
    """Create the global RAG settings table on first use.

    RAG settings intentionally live beside the existing Story state database,
    while the retrieval implementation remains a standard-library lexical
    index.  Creating this small table lazily keeps existing project databases
    backward compatible without introducing a second settings store.
    """

    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_rag_settings (
                project_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1,
                max_results INTEGER NOT NULL DEFAULT 20,
                include_story_data INTEGER NOT NULL DEFAULT 1,
                retrieval_mode TEXT NOT NULL DEFAULT 'hybrid',
                lexical_weight REAL NOT NULL DEFAULT 0.45,
                dense_weight REAL NOT NULL DEFAULT 0.35,
                graph_weight REAL NOT NULL DEFAULT 0.20,
                updated_at TEXT NOT NULL
            )
            """
        )
        columns = {row[1] for row in connection.execute("PRAGMA table_info(story_rag_settings)")}
        migrations = {
            "retrieval_mode": "ALTER TABLE story_rag_settings ADD COLUMN retrieval_mode TEXT NOT NULL DEFAULT 'hybrid'",
            "lexical_weight": "ALTER TABLE story_rag_settings ADD COLUMN lexical_weight REAL NOT NULL DEFAULT 0.45",
            "dense_weight": "ALTER TABLE story_rag_settings ADD COLUMN dense_weight REAL NOT NULL DEFAULT 0.35",
            "graph_weight": "ALTER TABLE story_rag_settings ADD COLUMN graph_weight REAL NOT NULL DEFAULT 0.20",
        }
        for name, statement in migrations.items():
            if name not in columns:
                connection.execute(statement)


def _rag_values(store: StoryStateStore) -> dict[str, Any]:
    _ensure_rag_settings_table(store)
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_rag_settings WHERE project_id = ?",
            (RAG_GLOBAL_SCOPE_ID,),
        ).fetchone()
        if row is None:
            # A prior development build stored this configuration per project.
            # Promote the latest row so upgrading keeps one global preference
            # without introducing a second settings database.
            legacy_row = connection.execute(
                """
                SELECT * FROM story_rag_settings
                WHERE project_id <> ?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (RAG_GLOBAL_SCOPE_ID,),
            ).fetchone()
            if legacy_row:
                legacy_values = dict(legacy_row)
                connection.execute(
                    """
                    INSERT OR IGNORE INTO story_rag_settings
                    (project_id, enabled, max_results, include_story_data, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        RAG_GLOBAL_SCOPE_ID,
                        legacy_values["enabled"],
                        legacy_values["max_results"],
                        legacy_values["include_story_data"],
                        legacy_values["updated_at"],
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM story_rag_settings WHERE project_id = ?",
                    (RAG_GLOBAL_SCOPE_ID,),
                ).fetchone()
    if row:
        return dict(row)
    return {
        "project_id": RAG_GLOBAL_SCOPE_ID,
        "enabled": 1,
        "max_results": RAG_DEFAULT_MAX_RESULTS,
        "include_story_data": 1,
        "retrieval_mode": RAG_RETRIEVAL_MODE,
        "lexical_weight": 0.45,
        "dense_weight": 0.35,
        "graph_weight": 0.20,
    }


def _public_rag_settings(values: dict[str, Any]) -> dict[str, Any]:
    return {
        "scope": "global",
        "enabled": bool(values["enabled"]),
        "max_results": int(values["max_results"]),
        "include_story_data": bool(values["include_story_data"]),
        "retrieval_mode": str(values.get("retrieval_mode") or RAG_RETRIEVAL_MODE),
        "index_scope": RAG_INDEX_SCOPE,
        "cjk_support": True,
        "weights": {
            "lexical": float(values.get("lexical_weight", 0.45)),
            "dense": float(values.get("dense_weight", 0.35)),
            "graph": float(values.get("graph_weight", 0.20)),
        },
    }


def get_rag_settings(store: StoryStateStore) -> dict[str, Any]:
    """Return safe, global RAG settings for the UI."""

    return _public_rag_settings(_rag_values(store))


def update_rag_settings(
    store: StoryStateStore,
    *,
    enabled: bool | None = None,
    max_results: int | None = None,
    include_story_data: bool | None = None,
    retrieval_mode: str | None = None,
    lexical_weight: float | None = None,
    dense_weight: float | None = None,
    graph_weight: float | None = None,
) -> dict[str, Any]:
    """Persist validated RAG settings without accepting provider secrets."""

    values = _rag_values(store)
    next_enabled = bool(values["enabled"]) if enabled is None else enabled
    next_max_results = values["max_results"] if max_results is None else max_results
    next_include_story_data = bool(values["include_story_data"]) if include_story_data is None else include_story_data
    next_retrieval_mode = str(values.get("retrieval_mode") or RAG_RETRIEVAL_MODE) if retrieval_mode is None else str(retrieval_mode).strip().lower()
    next_lexical_weight = float(values.get("lexical_weight", 0.45) if lexical_weight is None else lexical_weight)
    next_dense_weight = float(values.get("dense_weight", 0.35) if dense_weight is None else dense_weight)
    next_graph_weight = float(values.get("graph_weight", 0.20) if graph_weight is None else graph_weight)

    if not isinstance(next_enabled, bool):
        raise ValueError("enabled must be a boolean")
    if isinstance(next_max_results, bool) or not isinstance(next_max_results, int):
        raise ValueError("max_results must be an integer")
    if not 1 <= next_max_results <= RAG_MAX_RESULTS:
        raise ValueError(f"max_results must be between 1 and {RAG_MAX_RESULTS}")
    if not isinstance(next_include_story_data, bool):
        raise ValueError("include_story_data must be a boolean")
    if next_retrieval_mode not in RAG_RETRIEVAL_MODES:
        raise ValueError(f"retrieval_mode must be one of {sorted(RAG_RETRIEVAL_MODES)}")
    weights = (next_lexical_weight, next_dense_weight, next_graph_weight)
    if any(not math.isfinite(item) or item < 0 for item in weights) or sum(weights) <= 0:
        raise ValueError("retrieval weights must be finite, non-negative, and not all zero")

    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_rag_settings
            (project_id, enabled, max_results, include_story_data, retrieval_mode,
             lexical_weight, dense_weight, graph_weight, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(project_id) DO UPDATE SET
                enabled = excluded.enabled,
                max_results = excluded.max_results,
                include_story_data = excluded.include_story_data,
                retrieval_mode = excluded.retrieval_mode,
                lexical_weight = excluded.lexical_weight,
                dense_weight = excluded.dense_weight,
                graph_weight = excluded.graph_weight,
                updated_at = excluded.updated_at
            """,
            (
                RAG_GLOBAL_SCOPE_ID,
                int(next_enabled),
                next_max_results,
                int(next_include_story_data),
                next_retrieval_mode,
                next_lexical_weight,
                next_dense_weight,
                next_graph_weight,
            ),
        )
    return get_rag_settings(store)


def _ensure_embedding_settings_table(store: StoryStateStore) -> None:
    """Create the global Embedding settings table."""

    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_embedding_settings (
                scope_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL DEFAULT 'builtin-local',
                base_url TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                timeout_seconds REAL NOT NULL DEFAULT 30,
                updated_at TEXT NOT NULL
            )
            """
        )


def _embedding_settings_key(store: StoryStateStore) -> str:
    return str(store.db_path.resolve())


def _normalize_embedding_provider(value: Any) -> str:
    provider = str(value or "builtin-local").strip().lower()
    if provider in EMBEDDING_LEGACY_PROVIDERS:
        return "builtin-local"
    return provider


def _embedding_values(store: StoryStateStore) -> dict[str, Any]:
    _ensure_embedding_settings_table(store)
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_embedding_settings WHERE scope_id = ?",
            (RAG_GLOBAL_SCOPE_ID,),
        ).fetchone()
    if row:
        values = dict(row)
        values["provider"] = _normalize_embedding_provider(values.get("provider"))
        if values["provider"] == "builtin-local" and not str(values.get("model") or "").strip():
            values["model"] = EMBEDDING_LOCAL_MODEL
        return values
    return {
        "scope_id": RAG_GLOBAL_SCOPE_ID,
        "provider": "builtin-local",
        "base_url": "",
        "model": EMBEDDING_LOCAL_MODEL,
        "timeout_seconds": EMBEDDING_DEFAULT_TIMEOUT,
    }


def _validate_embedding_base_url(value: str) -> str:
    normalized = str(value or "").strip().rstrip("/")
    if not normalized:
        return ""
    parsed = urlsplit(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("base_url must be an http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("base_url must not contain credentials")
    return normalized


def _public_embedding_settings(values: dict[str, Any], *, has_api_key: bool) -> dict[str, Any]:
    provider = _normalize_embedding_provider(values.get("provider"))
    is_builtin = provider == "builtin-local"
    model = str(values.get("model") or (EMBEDDING_LOCAL_MODEL if is_builtin else ""))
    configured = is_builtin or bool(values.get("base_url") and model)
    return {
        "scope": "global",
        "provider": provider,
        "base_url": "" if is_builtin else str(values.get("base_url") or ""),
        "model": model,
        "timeout_seconds": float(values.get("timeout_seconds") or EMBEDDING_DEFAULT_TIMEOUT),
        "has_api_key": bool(has_api_key),
        "status": "ready" if is_builtin else ("configured_unverified" if configured else "unconfigured"),
        "runtime": "builtin" if is_builtin else "remote",
        "dimensions": EMBEDDING_LOCAL_DIMENSIONS if is_builtin else None,
        "secret_storage": "process-memory",
    }


def get_embedding_settings(store: StoryStateStore) -> dict[str, Any]:
    """Return safe global Embedding settings without the secret."""

    with _EMBEDDING_SETTINGS_LOCK:
        values = _embedding_values(store)
        key = _embedding_settings_key(store)
        has_key = bool(_EMBEDDING_SECRET_VALUES.get(key) or os.getenv("STORYIDE_EMBEDDING_API_KEY", ""))
        return _public_embedding_settings(values, has_api_key=has_key)


def update_embedding_settings(
    store: StoryStateStore,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Persist global Embedding connection metadata and keep its key in memory."""

    with _EMBEDDING_SETTINGS_LOCK:
        values = _embedding_values(store)
        next_provider = _normalize_embedding_provider(provider if provider is not None else values["provider"])
        if next_provider not in EMBEDDING_PROVIDERS:
            raise ValueError(f"unsupported embedding provider: {next_provider}")
        if next_provider == "builtin-local":
            next_base_url = ""
            next_model = EMBEDDING_LOCAL_MODEL
        else:
            next_base_url = _validate_embedding_base_url(
                str(base_url if base_url is not None else values.get("base_url", ""))
            )
            next_model = str(model if model is not None else values.get("model", "")).strip()
        next_timeout = float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds", EMBEDDING_DEFAULT_TIMEOUT))
        if not 1 <= next_timeout <= 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        key = _embedding_settings_key(store)
        if clear_api_key:
            _EMBEDDING_SECRET_VALUES.pop(key, None)
        elif api_key:
            _EMBEDDING_SECRET_VALUES[key] = str(api_key)
        with store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_embedding_settings
                (scope_id, provider, base_url, model, timeout_seconds, updated_at)
                VALUES (?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(scope_id) DO UPDATE SET
                    provider = excluded.provider,
                    base_url = excluded.base_url,
                    model = excluded.model,
                    timeout_seconds = excluded.timeout_seconds,
                    updated_at = excluded.updated_at
                """,
                (RAG_GLOBAL_SCOPE_ID, next_provider, next_base_url, next_model, next_timeout),
            )
        values.update(
            provider=next_provider,
            base_url=next_base_url,
            model=next_model,
            timeout_seconds=next_timeout,
        )
        return _public_embedding_settings(
            values,
            has_api_key=bool(_EMBEDDING_SECRET_VALUES.get(key) or os.getenv("STORYIDE_EMBEDDING_API_KEY", "")),
        )


def _ensure_reranker_settings_table(store: StoryStateStore) -> None:
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_reranker_settings (
                scope_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL DEFAULT 'builtin-local',
                base_url TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                timeout_seconds REAL NOT NULL DEFAULT 30,
                updated_at TEXT NOT NULL
            )
            """
        )


def _reranker_settings_key(store: StoryStateStore) -> str:
    return str(store.db_path.resolve())


def _reranker_values(store: StoryStateStore) -> dict[str, Any]:
    _ensure_reranker_settings_table(store)
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_reranker_settings WHERE scope_id = ?",
            (RAG_GLOBAL_SCOPE_ID,),
        ).fetchone()
    if row:
        return dict(row)
    return {
        "scope_id": RAG_GLOBAL_SCOPE_ID,
        "provider": "builtin-local",
        "base_url": "",
        "model": RERANKER_LOCAL_MODEL,
        "timeout_seconds": RERANKER_DEFAULT_TIMEOUT,
    }


def _public_reranker_settings(values: Mapping[str, Any], *, has_api_key: bool) -> dict[str, Any]:
    provider = str(values.get("provider") or "builtin-local").strip().lower()
    is_builtin = provider == "builtin-local"
    model = str(values.get("model") or (RERANKER_LOCAL_MODEL if is_builtin else ""))
    configured = is_builtin or bool(values.get("base_url") and model)
    return {
        "scope": "global",
        "provider": provider,
        "base_url": "" if is_builtin else str(values.get("base_url") or ""),
        "model": model,
        "timeout_seconds": float(values.get("timeout_seconds") or RERANKER_DEFAULT_TIMEOUT),
        "has_api_key": bool(has_api_key),
        "status": "ready" if is_builtin else ("configured_unverified" if configured else "unconfigured"),
        "runtime": "builtin" if is_builtin else "remote",
        "secret_storage": "process-memory",
    }


def get_reranker_settings(store: StoryStateStore) -> dict[str, Any]:
    with _EMBEDDING_SETTINGS_LOCK:
        values = _reranker_values(store)
        key = _reranker_settings_key(store)
        return _public_reranker_settings(
            values,
            has_api_key=bool(_RERANKER_SECRET_VALUES.get(key) or os.getenv("STORYIDE_RERANKER_API_KEY", "")),
        )


def update_reranker_settings(
    store: StoryStateStore,
    *,
    provider: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    with _EMBEDDING_SETTINGS_LOCK:
        values = _reranker_values(store)
        next_provider = str(provider if provider is not None else values.get("provider") or "builtin-local").strip().lower()
        if next_provider not in RERANKER_PROVIDERS:
            raise ValueError(f"unsupported reranker provider: {next_provider}")
        if next_provider == "builtin-local":
            next_base_url = ""
            next_model = RERANKER_LOCAL_MODEL
        else:
            next_base_url = _validate_embedding_base_url(str(base_url if base_url is not None else values.get("base_url", "")))
            next_model = str(model if model is not None else values.get("model", "")).strip()
            if not next_base_url or not next_model:
                raise ValueError("remote reranker requires base_url and model")
        next_timeout = float(timeout_seconds if timeout_seconds is not None else values.get("timeout_seconds", RERANKER_DEFAULT_TIMEOUT))
        if not 1 <= next_timeout <= 120:
            raise ValueError("timeout_seconds must be between 1 and 120")
        key = _reranker_settings_key(store)
        if clear_api_key:
            _RERANKER_SECRET_VALUES.pop(key, None)
        elif api_key:
            _RERANKER_SECRET_VALUES[key] = str(api_key)
        with store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_reranker_settings
                (scope_id, provider, base_url, model, timeout_seconds, updated_at)
                VALUES (?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(scope_id) DO UPDATE SET
                    provider = excluded.provider,
                    base_url = excluded.base_url,
                    model = excluded.model,
                    timeout_seconds = excluded.timeout_seconds,
                    updated_at = excluded.updated_at
                """,
                (RAG_GLOBAL_SCOPE_ID, next_provider, next_base_url, next_model, next_timeout),
            )
        values.update(provider=next_provider, base_url=next_base_url, model=next_model, timeout_seconds=next_timeout)
        return _public_reranker_settings(
            values,
            has_api_key=bool(_RERANKER_SECRET_VALUES.get(key) or os.getenv("STORYIDE_RERANKER_API_KEY", "")),
        )


def cjk_tokens(value: str) -> set[str]:
    lowered = str(value or "").casefold()
    tokens = {match.group(0) for match in _WORD_RE.finditer(lowered) if len(match.group(0)) >= 2}
    for segment in _CJK_RE.findall(lowered):
        tokens.add(segment)
        tokens.update(segment[index : index + 2] for index in range(max(0, len(segment) - 1)))
        tokens.update(segment)
    return {token for token in tokens if token}


def builtin_local_embedding(text: str, *, dimensions: int = EMBEDDING_LOCAL_DIMENSIONS) -> tuple[float, ...]:
    """Return one deterministic, normalized vector without external runtimes.

    This is a lightweight feature-hashing embedding, not a downloaded
    pretrained language model.  Naming it explicitly keeps the offline
    capability honest while giving the provider contract a usable local
    vector implementation on every supported install.
    """

    if isinstance(dimensions, bool) or not isinstance(dimensions, int) or dimensions < 8:
        raise ValueError("dimensions must be an integer greater than or equal to 8")
    tokens = sorted(cjk_tokens(text))
    if not tokens and str(text or "").strip():
        tokens = [str(text).strip().casefold()]
    vector = [0.0] * dimensions
    for token in tokens:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=16).digest()
        first_index = int.from_bytes(digest[:8], "big") % dimensions
        second_index = int.from_bytes(digest[8:], "big") % dimensions
        weight = 1.0 + min(len(token), 8) / 8.0
        vector[first_index] += weight
        vector[second_index] -= weight if digest[0] & 1 else -weight
    norm = sum(value * value for value in vector) ** 0.5
    if norm == 0:
        return tuple(vector)
    return tuple(value / norm for value in vector)


def builtin_local_embeddings(
    texts: list[str], *, dimensions: int = EMBEDDING_LOCAL_DIMENSIONS
) -> list[tuple[float, ...]]:
    """Embed a batch using the built-in local provider."""

    return [builtin_local_embedding(text, dimensions=dimensions) for text in texts]


def _ensure_rag_index_table(store: StoryStateStore) -> None:
    with store._connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS story_rag_chunks (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                path TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                content_hash TEXT NOT NULL,
                text TEXT NOT NULL,
                embedding_json TEXT NOT NULL,
                embedding_provider TEXT NOT NULL DEFAULT 'builtin-local',
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, path, chunk_index)
            )
            """
        )
        columns = {row[1] for row in connection.execute("PRAGMA table_info(story_rag_chunks)")}
        if "embedding_provider" not in columns:
            connection.execute(
                "ALTER TABLE story_rag_chunks ADD COLUMN embedding_provider TEXT NOT NULL DEFAULT 'builtin-local'"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_story_rag_chunks_project_path ON story_rag_chunks(project_id, path)"
        )


def _note_chunks(notes_root: str | Path) -> list[dict[str, Any]]:
    root = Path(notes_root).expanduser().resolve()
    if not root.exists():
        return []
    chunks: list[dict[str, Any]] = []
    chunk_size = 1200
    overlap = 120
    for path in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        if not path.is_file() or not validate_path_security(str(root), path):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        relative = path.relative_to(root).as_posix()
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if not content:
            parts = [""]
        else:
            parts = []
            start = 0
            while start < len(content):
                parts.append(content[start : start + chunk_size])
                if start + chunk_size >= len(content):
                    break
                start += chunk_size - overlap
        for index, text in enumerate(parts):
            chunks.append({
                "id": f"note:{relative}#chunk-{index}",
                "path": relative,
                "chunk_index": index,
                "content_hash": content_hash,
                "text": text,
            })
    return chunks


def _embedding_endpoint(base_url: str) -> str:
    normalized = str(base_url or "").rstrip("/")
    return normalized if normalized.endswith("/embeddings") else f"{normalized}/embeddings"


def _remote_embeddings(store: StoryStateStore, texts: list[str]) -> list[tuple[float, ...]]:
    values = _embedding_values(store)
    key = _embedding_settings_key(store)
    api_key = _EMBEDDING_SECRET_VALUES.get(key) or os.getenv("STORYIDE_EMBEDDING_API_KEY", "")
    if not api_key:
        raise ValueError("embedding provider is configured without an API key")
    payload = json.dumps({"model": values.get("model", ""), "input": texts}, ensure_ascii=False).encode("utf-8")
    request = urllib_request.Request(
        _embedding_endpoint(str(values.get("base_url") or "")),
        data=payload,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "StoryIDE/0.4",
        },
        method="POST",
    )
    try:
        with urllib_request.urlopen(request, timeout=float(values.get("timeout_seconds") or EMBEDDING_DEFAULT_TIMEOUT)) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib_error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise ValueError("embedding provider unavailable") from exc
    rows = data.get("data") if isinstance(data, Mapping) else None
    if not isinstance(rows, list) or len(rows) != len(texts):
        raise ValueError("embedding provider returned an invalid vector batch")
    rows = sorted(rows, key=lambda item: int(item.get("index", 0)) if isinstance(item, Mapping) else 0)
    vectors: list[tuple[float, ...]] = []
    for row in rows:
        embedding = row.get("embedding") if isinstance(row, Mapping) else None
        if not isinstance(embedding, list) or not embedding or any(not isinstance(value, (int, float)) for value in embedding):
            raise ValueError("embedding provider returned an invalid vector")
        vectors.append(tuple(float(value) for value in embedding))
    return vectors


def _embed_texts(store: StoryStateStore, texts: list[str]) -> tuple[list[tuple[float, ...]], str]:
    values = _embedding_values(store)
    provider = str(values.get("provider") or "builtin-local")
    if provider == "builtin-local":
        return builtin_local_embeddings(texts), "builtin-local"
    if provider == "openai-compatible":
        return _remote_embeddings(store, texts), "openai-compatible"
    raise ValueError(f"unsupported embedding provider: {provider}")


def ensure_rag_index(notes_root: str | Path, store: StoryStateStore) -> dict[str, Any]:
    """Build or refresh the project-local chunk/vector index lazily."""

    _ensure_rag_index_table(store)
    expected = _note_chunks(notes_root)
    with store._connect() as connection:
        existing_rows = connection.execute(
            "SELECT * FROM story_rag_chunks WHERE project_id = ?",
            (store.project_id,),
        ).fetchall()
    existing = {(row["path"], int(row["chunk_index"])): dict(row) for row in existing_rows}
    provider = str(_embedding_values(store).get("provider") or "builtin-local")
    missing = []
    for item in expected:
        existing_item = existing.get((item["path"], item["chunk_index"]))
        if (
            existing_item is None
            or existing_item["content_hash"] != item["content_hash"]
            or existing_item["embedding_provider"] != provider
        ):
            missing.append(item)
    vectors, used_provider = _embed_texts(store, [item["text"] for item in missing]) if missing else ([], provider)
    vector_by_id = {item["id"]: vector for item, vector in zip(missing, vectors)}
    now = _now_rag()
    with store._connect() as connection:
        expected_keys = {(item["path"], item["chunk_index"]) for item in expected}
        for row in existing_rows:
            key = (row["path"], int(row["chunk_index"]))
            if key not in expected_keys:
                connection.execute(
                    "DELETE FROM story_rag_chunks WHERE id = ? AND project_id = ?",
                    (row["id"], store.project_id),
                )
        for item in missing:
            vector = vector_by_id[item["id"]]
            # Chunk ids are derived from the note path, so the same note name
            # in two projects would otherwise collide with the table's global
            # primary key. The retrieval key remains project/path/chunk while
            # the stored row id is explicitly project-scoped.
            database_id = f"{store.project_id}:{item['id']}"
            connection.execute(
                """
                INSERT INTO story_rag_chunks
                (id, project_id, path, chunk_index, content_hash, text, embedding_json, embedding_provider, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, path, chunk_index) DO UPDATE SET
                    id = excluded.id,
                    content_hash = excluded.content_hash,
                    text = excluded.text,
                    embedding_json = excluded.embedding_json,
                    embedding_provider = excluded.embedding_provider,
                    updated_at = excluded.updated_at
                """,
                (
                    database_id, store.project_id, item["path"], item["chunk_index"],
                    item["content_hash"], item["text"], json.dumps(vector), used_provider, now,
                ),
            )
    return {
        "project_id": store.project_id,
        "chunk_count": len(expected),
        "updated_chunks": len(missing),
        "provider": used_provider,
        "dimensions": len(vectors[0]) if vectors else (len(json.loads(existing_rows[0]["embedding_json"])) if existing_rows else EMBEDDING_LOCAL_DIMENSIONS),
    }


def _now_rag() -> str:
    # Keep this module independent from the narrative timestamp helper.
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    numerator = sum(a * b for a, b in zip(left, right))
    left_norm = sum(value * value for value in left) ** 0.5
    right_norm = sum(value * value for value in right) ** 0.5
    return numerator / (left_norm * right_norm) if left_norm and right_norm else 0.0


def _snippet(content: str, query: str, *, width: int = 180) -> str:
    folded = content.casefold()
    position = folded.find(query.casefold())
    if position < 0:
        return content[:width].replace("\n", " ")
    start = max(0, position - width // 3)
    return content[start : start + width].replace("\n", " ")


def lexical_search(notes_root: str | Path, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
    query = str(query or "").strip()
    if not query:
        return []
    if not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    root = Path(notes_root).expanduser().resolve()
    query_tokens = cjk_tokens(query)
    results: list[dict[str, Any]] = []
    if not root.exists():
        return []
    for path in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        if not path.is_file() or not validate_path_security(str(root), path):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        content_tokens = cjk_tokens(content)
        overlap = query_tokens & content_tokens
        phrase_bonus = 5 if query.casefold() in content.casefold() else 0
        score = len(overlap) * 2 + phrase_bonus
        if score <= 0:
            continue
        relative = path.relative_to(root).as_posix()
        results.append(
            {
                "id": f"note:{relative}",
                "type": "note",
                "path": relative,
                "title": path.stem,
                "score": score,
                "matched_terms": sorted(overlap),
                "snippet": _snippet(content, query),
                "source": "note-index-lexical",
                "content_fingerprint": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            }
        )
    results.sort(key=lambda item: (-float(item["score"]), item["path"]))
    return results[:limit]


def _read_note_text(notes_root: str | Path, relative_path: str) -> str:
    root = Path(notes_root).expanduser().resolve()
    candidate = (root / str(relative_path).replace("\\", "/")).resolve()
    if not candidate.is_file() or not validate_path_security(str(root), candidate):
        return ""
    try:
        return candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def _graph_node_path(node: Mapping[str, Any]) -> str:
    node_type = str(node.get("type") or "")
    if node_type == "note":
        return str(node.get("path") or "").replace("\\", "/")
    if node_type == "chapter":
        return str(node.get("note_path") or "").replace("\\", "/")
    source_ref = str(node.get("source_ref") or "")
    if source_ref.startswith("note:"):
        return source_ref.split(":", 1)[1].replace("\\", "/")
    return ""


def _graph_retrieval(
    notes_root: str | Path,
    store: StoryStateStore,
    query: str,
    *,
    seed_paths: set[str],
) -> dict[str, Any]:
    """Retrieve graph neighborhood and expose backlinks as a scored channel."""

    try:
        # Local import avoids the story_knowledge -> story_rag import cycle.
        from .story_knowledge import build_unified_graph

        graph = build_unified_graph(
            notes_root,
            store,
            view="unified",
            limit=1000,
            depth=3,
        )
    except (OSError, ValueError, StoryStateError) as exc:
        return {
            "notes": {},
            "graph_results": [],
            "trace": {"status": "unavailable", "error": "graph_unavailable", "detail": str(exc)},
        }

    nodes = {str(item.get("id")): dict(item) for item in graph.get("nodes", []) if item.get("id")}
    edges = [dict(item) for item in graph.get("edges", [])]
    query_tokens = cjk_tokens(query)
    query_folded = str(query or "").casefold()
    matched: dict[str, float] = {}
    for node_id, node in nodes.items():
        haystack = " ".join(
            str(node.get(key) or "")
            for key in ("label", "path", "note_path", "source_ref", "snippet")
        )
        metadata = node.get("metadata") or {}
        haystack += " " + json.dumps(metadata, ensure_ascii=False)
        haystack_folded = haystack.casefold()
        overlap = len(query_tokens & cjk_tokens(haystack)) if query_tokens else 0
        if query_folded and (query_folded in haystack_folded or overlap):
            matched[node_id] = min(1.0, 0.55 + overlap * 0.12 + (0.35 if query_folded in haystack_folded else 0.0))

    for path in seed_paths:
        node_id = f"note:{path}"
        if node_id in nodes:
            matched.setdefault(node_id, 0.72)

    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if source not in nodes or target not in nodes:
            continue
        adjacency.setdefault(source, set()).add(target)
        adjacency.setdefault(target, set()).add(source)

    selected: dict[str, float] = dict(matched)
    frontier = set(matched)
    for hop in range(1, 4):
        next_frontier = {
            neighbor
            for node_id in frontier
            for neighbor in adjacency.get(node_id, set())
            if neighbor not in selected
        }
        for node_id in next_frontier:
            selected[node_id] = max(selected.get(node_id, 0.0), 0.72 / (hop + 1))
        frontier = next_frontier

    note_evidence: dict[str, dict[str, Any]] = {}

    def add_note(path: str, score: float, channel: str, evidence: Mapping[str, Any]) -> None:
        if not path:
            return
        item = note_evidence.setdefault(path, {"score": 0.0, "channels": set(), "graph_evidence": []})
        item["score"] = max(float(item["score"]), float(score))
        item["channels"].add(channel)
        if evidence not in item["graph_evidence"]:
            item["graph_evidence"].append(dict(evidence))

    for node_id, score in selected.items():
        path = _graph_node_path(nodes[node_id])
        if path:
            add_note(path, score, "graph", {"node_id": node_id, "type": nodes[node_id].get("type", "")})

    matched_ids = set(matched)
    for edge in edges:
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if source not in nodes or target not in nodes:
            continue
        source_path = _graph_node_path(nodes[source])
        target_path = _graph_node_path(nodes[target])
        edge_type = str(edge.get("type") or "")
        evidence = {
            "edge_id": edge.get("id", ""),
            "edge_type": edge_type,
            "source": source,
            "target": target,
        }
        if edge_type in {"wikilink", "markdown_link"}:
            # The source note is a backlink of the matched target note.
            if target in matched_ids or target_path in seed_paths:
                add_note(source_path, 0.9, "backlink", {**evidence, "direction": "incoming"})
            if source in matched_ids:
                add_note(target_path, 0.62, "graph", {**evidence, "direction": "outgoing"})
        elif source in selected or target in selected:
            if source_path:
                add_note(source_path, selected.get(source, 0.25), "graph", evidence)
            if target_path:
                add_note(target_path, selected.get(target, 0.25), "graph", evidence)

    graph_results: list[dict[str, Any]] = []
    for node_id, score in sorted(selected.items(), key=lambda item: (-item[1], item[0])):
        node = dict(nodes[node_id])
        node["graph_score"] = round(float(score), 6)
        node["channels"] = ["graph"]
        graph_results.append(node)

    for item in note_evidence.values():
        item["channels"] = sorted(item["channels"])
        item["graph_evidence"] = item["graph_evidence"][:12]

    backlink_count = int((graph.get("dimensions") or {}).get("backlinks", {}).get("count", 0))
    return {
        "notes": note_evidence,
        "graph_results": graph_results,
        "trace": {
            "status": "succeeded",
            "node_count": len(nodes),
            "edge_count": len(edges),
            "backlink_count": backlink_count,
            "matched_node_count": len(matched),
        },
    }


def _dense_search(
    notes_root: str | Path,
    store: StoryStateStore,
    query: str,
    *,
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    try:
        index = ensure_rag_index(notes_root, store)
        query_vector, provider = _embed_texts(store, [query])
        vector = query_vector[0]
        with store._connect() as connection:
            rows = connection.execute(
                "SELECT path, chunk_index, text, embedding_json FROM story_rag_chunks WHERE project_id = ?",
                (store.project_id,),
            ).fetchall()
        best: dict[str, dict[str, Any]] = {}
        for row in rows:
            try:
                candidate_vector = tuple(float(value) for value in json.loads(row["embedding_json"]))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            similarity = max(-1.0, min(1.0, _cosine(vector, candidate_vector)))
            score = max(0.0, (similarity + 1.0) / 2.0)
            path = str(row["path"])
            current = best.get(path)
            if current is None or score > current["dense_score"]:
                best[path] = {
                    "id": f"note:{path}",
                    "type": "note",
                    "path": path,
                    "title": Path(path).stem,
                    "score": score,
                    "dense_score": score,
                    "snippet": str(row["text"] or "")[:180].replace("\n", " "),
                    "source": "note-index-dense",
                    "chunk_index": int(row["chunk_index"]),
                }
        results = sorted(best.values(), key=lambda item: (-float(item["dense_score"]), item["path"]))[:limit]
        return results, {
            "status": "succeeded",
            "provider": provider,
            "result_count": len(results),
        }, index
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return [], {
            "status": "unavailable",
            "provider": str(_embedding_values(store).get("provider") or "builtin-local"),
            "error": "embedding_unavailable",
            "detail": str(exc),
        }, {"project_id": store.project_id, "chunk_count": 0, "updated_chunks": 0, "status": "unavailable"}


def _reranker_endpoint(base_url: str) -> str:
    normalized = str(base_url or "").rstrip("/")
    return normalized if normalized.endswith("/rerank") else f"{normalized}/rerank"


def _remote_rerank(store: StoryStateStore, query: str, candidates: list[dict[str, Any]]) -> list[float]:
    values = _reranker_values(store)
    key = _reranker_settings_key(store)
    api_key = _RERANKER_SECRET_VALUES.get(key) or os.getenv("STORYIDE_RERANKER_API_KEY", "")
    if not api_key:
        raise ValueError("reranker provider is configured without an API key")
    documents = [
        {"id": item.get("id", ""), "text": f"{item.get('title', '')}\n{item.get('snippet', '')}"}
        for item in candidates
    ]
    payload = json.dumps(
        {
            "model": values.get("model", ""),
            "query": query,
            "documents": documents,
            "top_n": len(documents),
            "return_documents": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib_request.Request(
        _reranker_endpoint(str(values.get("base_url") or "")),
        data=payload,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "StoryIDE/0.4",
        },
        method="POST",
    )
    try:
        with urllib_request.urlopen(request, timeout=float(values.get("timeout_seconds") or RERANKER_DEFAULT_TIMEOUT)) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib_error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise ValueError("reranker provider unavailable") from exc
    rows = data.get("results", data.get("data")) if isinstance(data, Mapping) else None
    if not isinstance(rows, list):
        raise ValueError("reranker provider returned an invalid result list")
    scores = [float("-inf")] * len(candidates)
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        try:
            index = int(row.get("index"))
            score = row.get("relevance_score", row.get("score"))
            if 0 <= index < len(scores) and isinstance(score, (int, float)):
                scores[index] = float(score)
        except (TypeError, ValueError):
            continue
    if not any(math.isfinite(score) for score in scores):
        raise ValueError("reranker provider returned no usable scores")
    return scores


def _rerank_candidates(
    store: StoryStateStore,
    query: str,
    candidates: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    values = _reranker_values(store)
    provider = str(values.get("provider") or "builtin-local")
    model = str(values.get("model") or (RERANKER_LOCAL_MODEL if provider == "builtin-local" else ""))
    if not candidates:
        return [], {"provider": provider, "model": model, "status": "skipped", "fallback": False, "reason": "no_candidates"}
    if provider == "builtin-local":
        query_tokens = cjk_tokens(query)
        for item in candidates:
            text_tokens = cjk_tokens(f"{item.get('title', '')} {item.get('snippet', '')}")
            overlap = len(query_tokens & text_tokens) / max(1, len(query_tokens))
            phrase = 1.0 if query.casefold() in str(item.get("snippet", "")).casefold() else 0.0
            item["rerank_score"] = round(
                0.62 * float(item.get("fused_score", item.get("score", 0.0)))
                + 0.23 * overlap
                + 0.15 * phrase,
                6,
            )
        candidates.sort(key=lambda item: (-float(item["rerank_score"]), item.get("path", "")))
        return candidates, {"provider": provider, "model": model, "status": "succeeded", "fallback": False}
    try:
        scores = _remote_rerank(store, query, candidates)
        for item, score in zip(candidates, scores):
            item["rerank_score"] = score if math.isfinite(score) else float(item.get("fused_score", 0.0))
        candidates.sort(key=lambda item: (-float(item.get("rerank_score", 0.0)), item.get("path", "")))
        return candidates, {"provider": provider, "model": model, "status": "succeeded", "fallback": False}
    except (OSError, ValueError, TypeError) as exc:
        candidates.sort(key=lambda item: (-float(item.get("fused_score", 0.0)), item.get("path", "")))
        return candidates, {
            "provider": provider,
            "model": model,
            "status": "unavailable",
            "fallback": True,
            "reason": "fused_order",
            "error": str(exc),
        }


def _hybrid_note_retrieval(
    notes_root: str | Path,
    store: StoryStateStore,
    query: str,
    *,
    limit: int,
    settings: Mapping[str, Any],
) -> dict[str, Any]:
    lexical = lexical_search(notes_root, query, limit=min(200, max(limit * 5, 50)))
    dense, dense_trace, index = _dense_search(notes_root, store, query, limit=min(200, max(limit * 5, 50)))
    seed_paths = {str(item.get("path") or "") for item in lexical + dense if item.get("path")}
    graph = _graph_retrieval(notes_root, store, query, seed_paths=seed_paths)
    merged: dict[str, dict[str, Any]] = {}

    def ensure(path: str) -> dict[str, Any]:
        return merged.setdefault(path, {"path": path, "lexical_score": 0.0, "dense_score": 0.0, "graph_score": 0.0, "channels": set(), "graph_evidence": []})

    for item in lexical:
        path = str(item.get("path") or "")
        if not path:
            continue
        target = ensure(path)
        target["lexical_score"] = max(float(target["lexical_score"]), float(item.get("score", 0.0)))
        target["channels"].add("lexical")
        target["matched_terms"] = item.get("matched_terms", [])
        target["snippet"] = item.get("snippet", "")
    for item in dense:
        path = str(item.get("path") or "")
        if not path:
            continue
        target = ensure(path)
        target["dense_score"] = max(float(target["dense_score"]), float(item.get("dense_score", item.get("score", 0.0))))
        target["channels"].add("dense")
        target.setdefault("snippet", item.get("snippet", ""))
    for path, evidence in graph.get("notes", {}).items():
        target = ensure(path)
        target["graph_score"] = max(float(target["graph_score"]), float(evidence.get("score", 0.0)))
        target["channels"].update(evidence.get("channels", []))
        target["graph_evidence"] = evidence.get("graph_evidence", [])

    lexical_max = max((float(item["lexical_score"]) for item in merged.values()), default=1.0)
    dense_max = max((float(item["dense_score"]) for item in merged.values()), default=1.0)
    graph_max = max((float(item["graph_score"]) for item in merged.values()), default=1.0)
    weights = {
        "lexical": float(settings.get("lexical_weight", 0.45)),
        "dense": float(settings.get("dense_weight", 0.35)),
        "graph": float(settings.get("graph_weight", 0.20)),
    }
    total_weight = sum(weights.values()) or 1.0
    results: list[dict[str, Any]] = []
    for path, item in merged.items():
        content = _read_note_text(notes_root, path)
        lexical_score = float(item["lexical_score"]) / lexical_max if lexical_max else 0.0
        dense_score = float(item["dense_score"]) / dense_max if dense_max else 0.0
        graph_score = float(item["graph_score"]) / graph_max if graph_max else 0.0
        fused = (weights["lexical"] * lexical_score + weights["dense"] * dense_score + weights["graph"] * graph_score) / total_weight
        channels = set(item["channels"])
        result = {
            "id": f"note:{path}",
            "type": "note",
            "path": path,
            "title": Path(path).stem,
            "score": round(fused, 6),
            "fused_score": fused,
            "lexical_score": round(lexical_score, 6),
            "dense_score": round(dense_score, 6),
            "graph_score": round(graph_score, 6),
            "channels": sorted(channels),
            "graph_evidence": item.get("graph_evidence", [])[:12],
            "matched_terms": item.get("matched_terms", []),
            "snippet": item.get("snippet") or _snippet(content, query),
            "source": "note-index-hybrid",
            "content_fingerprint": hashlib.sha256(content.encode("utf-8")).hexdigest() if content else "",
        }
        results.append(result)
    results, reranker = _rerank_candidates(store, query, results)
    return {
        "results": results[:limit],
        "graph_results": graph.get("graph_results", []),
        "reranker": reranker,
        "index": index,
        "trace": {
            "mode": "hybrid",
            "channels": ["lexical", "dense", "graph", "backlink"],
            "lexical": {"status": "succeeded", "result_count": len(lexical)},
            "dense": dense_trace,
            "graph": graph.get("trace", {}),
        },
    }


def retrieve_story_context(
    notes_root: str | Path,
    store: StoryStateStore,
    query: str,
    *,
    limit: int = 20,
    include_story_data: bool = True,
) -> dict[str, Any]:
    settings = _rag_values(store)
    query = str(query or "").strip()
    mode = str(settings.get("retrieval_mode") or RAG_RETRIEVAL_MODE)
    if mode not in RAG_RETRIEVAL_MODES:
        mode = RAG_RETRIEVAL_MODE
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    effective_limit = min(limit, int(settings.get("max_results") or RAG_DEFAULT_MAX_RESULTS))
    if not bool(settings.get("enabled", 1)):
        return {
            "project_id": store.project_id,
            "query": query,
            "provider_status": "disabled",
            "retrieval_mode": mode,
            "input_fingerprint": "",
            "results": [],
            "story_results": [],
            "graph_results": [],
            "reranker": {"provider": "", "model": "", "status": "skipped", "fallback": False, "reason": "rag_disabled"},
            "index": {"project_id": store.project_id, "chunk_count": 0, "status": "skipped"},
            "trace": {"mode": mode, "status": "disabled"},
        }
    if mode == "hybrid" and query:
        hybrid = _hybrid_note_retrieval(notes_root, store, query, limit=effective_limit, settings=settings)
        notes = hybrid["results"]
    else:
        notes = lexical_search(notes_root, query, limit=effective_limit)
        hybrid = {
            "results": notes,
            "graph_results": [],
            "reranker": {"provider": "builtin-local", "model": RERANKER_LOCAL_MODEL, "status": "skipped", "fallback": False, "reason": "lexical_mode"},
            "index": {"project_id": store.project_id, "chunk_count": 0, "status": "skipped"},
            "trace": {"mode": mode, "channels": ["lexical"], "lexical": {"status": "succeeded", "result_count": len(notes)}},
        }
    structured = store.search_story(query, limit=effective_limit) if include_story_data else []
    fingerprint = hashlib.sha256(
        (store.project_id + "\0" + query + "\0" + repr(notes) + "\0" + repr(structured)).encode("utf-8")
    ).hexdigest()
    return {
        "project_id": store.project_id,
        "query": str(query or ""),
        "provider_status": "offline",
        "retrieval_mode": mode,
        "input_fingerprint": fingerprint,
        "results": notes,
        "story_results": structured,
        "graph_results": hybrid["graph_results"],
        "reranker": hybrid["reranker"],
        "index": hybrid["index"],
        "trace": hybrid["trace"],
        "embedding_provider": str(_embedding_values(store).get("provider") or "builtin-local"),
    }
