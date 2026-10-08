"""Unicode-aware terms for project-scoped Agent history retrieval."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable


_RUN_RE = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+", re.IGNORECASE)
MAX_HISTORY_QUERY_CHARS = 500
MAX_HISTORY_QUERY_TERMS = 64


def normalize_history_text(value: str) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).casefold()


def history_query_parts(value: str) -> tuple[list[str], list[str], bool]:
    """Return index terms, text fragments to verify, and whether input is too short."""

    raw = str(value or "").strip()
    if len(raw) > MAX_HISTORY_QUERY_CHARS:
        raise ValueError(f"history query exceeds {MAX_HISTORY_QUERY_CHARS} characters")
    normalized = normalize_history_text(raw)
    terms: list[str] = []
    fragments: list[str] = []
    saw_single_cjk = False
    for match in _RUN_RE.finditer(normalized):
        run = match.group(0)
        if not run:
            continue
        fragments.append(run)
        if "\u3400" <= run[0] <= "\u9fff":
            if len(run) == 1:
                saw_single_cjk = True
                continue
            terms.extend(run[index:index + 2] for index in range(len(run) - 1))
        else:
            terms.append(run)
    unique_terms = list(dict.fromkeys(terms))
    if len(unique_terms) > MAX_HISTORY_QUERY_TERMS:
        raise ValueError(f"history query exceeds {MAX_HISTORY_QUERY_TERMS} search terms")
    return unique_terms, fragments, not unique_terms and saw_single_cjk


def history_index_terms(value: str) -> list[str]:
    normalized = normalize_history_text(value)
    terms: list[str] = []
    for match in _RUN_RE.finditer(normalized):
        run = match.group(0)
        if "\u3400" <= run[0] <= "\u9fff":
            if len(run) >= 2:
                terms.extend(run[index:index + 2] for index in range(len(run) - 1))
        else:
            terms.append(run)
    return list(dict.fromkeys(terms))


def history_text_matches(value: str, fragments: Iterable[str]) -> bool:
    normalized = normalize_history_text(value)
    return all(str(fragment) in normalized for fragment in fragments)


def fts_history_expression(terms: Iterable[str]) -> str:
    # Terms contain only normalized CJK bigrams or ASCII words from _RUN_RE.
    return " AND ".join(f'"{term}"' for term in terms)
