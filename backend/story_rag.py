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
) -> dict[str, Any]:
    notes = lexical_search(notes_root, query, limit=limit)
    structured = store.search_story(query, limit=limit)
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
