"""Small, deterministic retrieval evaluation helpers for the V1.1 baseline."""

from __future__ import annotations

from typing import Any, Iterable

from .embeddings import EmbeddingProvider
from .rag import retrieve_story_context
from .reranker import RerankerProvider
from ..storage.db import ProjectSession


def evaluate_retrieval(
    session: ProjectSession,
    *,
    chapter_id: str,
    cases: Iterable[dict[str, Any]],
    scope: str = "author",
    max_chars: int = 12000,
    embedding_provider: EmbeddingProvider | None = None,
    reranker_provider: RerankerProvider | None = None,
) -> dict[str, Any]:
    """Evaluate fixed query cases without mutating project state.

    Each case accepts ``query``, ``expected_ids`` and optional ``k``. The
    report intentionally uses only standard ranking metrics so it can be
    checked in CI without a model-specific evaluation dependency.
    """

    normalized = list(cases)
    details: list[dict[str, Any]] = []
    hits_at_1 = 0
    reciprocal_rank = 0.0
    hits_at_k = 0
    for case in normalized:
        expected = {str(item) for item in case.get("expected_ids", [])}
        if not expected:
            raise ValueError("evaluation case expected_ids is required")
        query = str(case.get("query", "")).strip()
        if not query:
            raise ValueError("evaluation case query is required")
        k = max(1, int(case.get("k", 1)))
        bundle = retrieve_story_context(
            session,
            chapter_id=chapter_id,
            intent={"query": query},
            scope=scope,
            max_chars=max_chars,
            embedding_provider=embedding_provider,
            reranker_provider=reranker_provider,
        )
        ranked = [str(item["chapter_id"]) for item in bundle.visible_sources]
        first_rank = next((position for position, item_id in enumerate(ranked, start=1) if item_id in expected), None)
        if first_rank == 1:
            hits_at_1 += 1
        if first_rank is not None:
            reciprocal_rank += 1.0 / first_rank
            if first_rank <= k:
                hits_at_k += 1
        details.append({"id": str(case.get("id", len(details) + 1)), "query": query, "ranked_ids": ranked, "expected_ids": sorted(expected), "first_rank": first_rank, "k": k})
    total = len(normalized)
    return {
        "queries": total,
        "hits_at_1": hits_at_1,
        "recall_at_1": hits_at_1 / total if total else 0.0,
        "recall_at_k": hits_at_k / total if total else 0.0,
        "mrr": reciprocal_rank / total if total else 0.0,
        "details": details,
    }
