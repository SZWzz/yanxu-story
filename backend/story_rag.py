"""Provider-optional lexical retrieval built on the current note vault.

The baseline deliberately uses no tokenizer or vector service dependency.  It
keeps ASCII tokens plus CJK unigrams/bigrams so Chinese queries work on a
fresh local install, while the result shape leaves room for optional
embedding/reranker channels later.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from .story_state import StoryStateStore
from .utils import validate_path_security


_WORD_RE = re.compile(r"[A-Za-z0-9_\-]+", re.UNICODE)
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
RAG_RETRIEVAL_MODE = "lexical"
RAG_INDEX_SCOPE = "project_notes"
RAG_DEFAULT_MAX_RESULTS = 20
RAG_MAX_RESULTS = 100
RAG_GLOBAL_SCOPE_ID = "__global__"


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
                updated_at TEXT NOT NULL
            )
            """
        )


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
    }


def _public_rag_settings(values: dict[str, Any]) -> dict[str, Any]:
    return {
        "scope": "global",
        "enabled": bool(values["enabled"]),
        "max_results": int(values["max_results"]),
        "include_story_data": bool(values["include_story_data"]),
        "retrieval_mode": RAG_RETRIEVAL_MODE,
        "index_scope": RAG_INDEX_SCOPE,
        "cjk_support": True,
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
) -> dict[str, Any]:
    """Persist validated RAG settings without accepting provider secrets."""

    values = _rag_values(store)
    next_enabled = values["enabled"] if enabled is None else enabled
    next_max_results = values["max_results"] if max_results is None else max_results
    next_include_story_data = values["include_story_data"] if include_story_data is None else include_story_data

    if not isinstance(next_enabled, bool):
        raise ValueError("enabled must be a boolean")
    if isinstance(next_max_results, bool) or not isinstance(next_max_results, int):
        raise ValueError("max_results must be an integer")
    if not 1 <= next_max_results <= RAG_MAX_RESULTS:
        raise ValueError(f"max_results must be between 1 and {RAG_MAX_RESULTS}")
    if not isinstance(next_include_story_data, bool):
        raise ValueError("include_story_data must be a boolean")

    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_rag_settings
            (project_id, enabled, max_results, include_story_data, updated_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT(project_id) DO UPDATE SET
                enabled = excluded.enabled,
                max_results = excluded.max_results,
                include_story_data = excluded.include_story_data,
                updated_at = excluded.updated_at
            """,
            (
                RAG_GLOBAL_SCOPE_ID,
                int(next_enabled),
                next_max_results,
                int(next_include_story_data),
            ),
        )
    return get_rag_settings(store)


def cjk_tokens(value: str) -> set[str]:
    lowered = str(value or "").casefold()
    tokens = {match.group(0) for match in _WORD_RE.finditer(lowered) if len(match.group(0)) >= 2}
    for segment in _CJK_RE.findall(lowered):
        tokens.add(segment)
        tokens.update(segment[index : index + 2] for index in range(max(0, len(segment) - 1)))
        tokens.update(segment)
    return {token for token in tokens if token}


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


def retrieve_story_context(
    notes_root: str | Path,
    store: StoryStateStore,
    query: str,
    *,
    limit: int = 20,
    include_story_data: bool = True,
) -> dict[str, Any]:
    notes = lexical_search(notes_root, query, limit=limit)
    structured = store.search_story(query, limit=limit) if include_story_data else []
    fingerprint = hashlib.sha256(
        (store.project_id + "\0" + str(query) + "\0" + repr(notes) + "\0" + repr(structured)).encode("utf-8")
    ).hexdigest()
    return {
        "project_id": store.project_id,
        "query": str(query or ""),
        "provider_status": "offline",
        "retrieval_mode": "lexical",
        "input_fingerprint": fingerprint,
        "results": notes,
        "story_results": structured,
    }
