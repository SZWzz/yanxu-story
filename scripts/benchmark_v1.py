#!/usr/bin/env python3
"""Run a reproducible, offline RAG baseline over versioned Chinese fixtures.

The vector mode deliberately uses the deterministic fake provider and is
reported as synthetic. It measures StoryIDE indexing/retrieval plumbing, not
the quality or latency of a real embedding model. Pass ``--reranker-url`` only
when an explicitly authorized reranker endpoint is available.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Keep the script runnable directly from a source checkout without requiring
# an editable install.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from storyos.api.http import api_request
from storyos.context.embeddings import FakeEmbeddingProvider
from storyos.context.rag import rebuild_embedding_index, retrieve_story_context
from storyos.context.reranker import HttpRerankerProvider
from storyos.storage.db import open_project


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def _fixture(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("chapters"), list) or not isinstance(data.get("queries"), list):
        raise ValueError("fixture must contain chapters and queries arrays")
    return data


def _run_mode(root: Path, fixture: dict[str, Any], mode: str, reranker_url: str | None) -> dict[str, Any]:
    session = open_project(root / mode)
    chapter_ids: dict[str, str] = {}
    for item in fixture["chapters"]:
        created = api_request(session, "POST", "/api/v1/chapters", {"title": item["title"], "pov": "作者", "body": item["body"]})
        if created.status != 201:
            raise RuntimeError(created.json)
        chapter_ids[str(item["title"])] = created.json["chapter"]["id"]
    current = api_request(session, "POST", "/api/v1/chapters", {"title": "当前工作章", "pov": "作者", "body": "准备继续写作。"}).json["chapter"]["id"]

    embedding = None
    indexing_ms = None
    if mode == "vector":
        embedding = FakeEmbeddingProvider("benchmark-deterministic", 8)
        started = time.perf_counter()
        rebuild_embedding_index(session, provider=embedding, model_revision=embedding.model)
        indexing_ms = (time.perf_counter() - started) * 1000
    reranker = None
    if mode == "reranker":
        if not reranker_url:
            return {"mode": mode, "status": "not_configured", "reason": "pass --reranker-url to run an authorized reranker"}
        reranker = HttpRerankerProvider(base_url=reranker_url, model="storyos-benchmark-reranker")

    answerable = [item for item in fixture["queries"] if item.get("answerable", True)]
    hits_at_1 = 0
    hits_at_k = 0
    reciprocal_rank = 0.0
    query_ms: list[float] = []
    details: list[dict[str, Any]] = []
    for item in fixture["queries"]:
        started = time.perf_counter()
        bundle = retrieve_story_context(session, chapter_id=current, intent={"query": item["query"]}, scope="author", embedding_provider=embedding, reranker_provider=reranker)
        query_ms.append((time.perf_counter() - started) * 1000)
        ranked = [str(row["chapter_id"]) for row in bundle.visible_sources]
        expected_id = chapter_ids.get(str(item.get("expected_title")))
        if item.get("answerable", True):
            rank = next((index for index, chapter_id in enumerate(ranked, start=1) if chapter_id == expected_id), None)
            if rank == 1:
                hits_at_1 += 1
            if rank is not None:
                reciprocal_rank += 1.0 / rank
                if rank <= max(1, int(item.get("k", 1))):
                    hits_at_k += 1
            details.append({"id": item["id"], "query": item["query"], "expected": item.get("expected_title"), "rank": rank, "top": ranked[:5]})
        else:
            details.append({"id": item["id"], "query": item["query"], "expected": None, "abstained": not bool(ranked), "top": ranked[:5]})
    no_answer = [row for row in details if row.get("expected") is None]
    return {
        "mode": mode,
        "status": "measured",
        "provider_note": "synthetic deterministic embedding" if mode == "vector" else "lexical deterministic ranking" if mode == "lexical" else "authorized HTTP reranker",
        "queries": len(answerable),
        "recall_at_1": hits_at_1 / len(answerable) if answerable else 0.0,
        "recall_at_k": hits_at_k / len(answerable) if answerable else 0.0,
        "mrr": reciprocal_rank / len(answerable) if answerable else 0.0,
        "no_answer_cases": len(no_answer),
        "no_answer_abstentions": sum(1 for row in no_answer if row["abstained"]),
        "no_answer_false_positive_rate": sum(1 for row in no_answer if not row["abstained"]) / len(no_answer) if no_answer else 0.0,
        "indexing_ms": indexing_ms,
        "query_p50_ms": statistics.median(query_ms) if query_ms else 0.0,
        "query_p95_ms": _percentile(query_ms, 0.95),
        "details": details,
    }


def main() -> int:
    parser = argparse.ArgumentParser(prog="benchmark_v1")
    parser.add_argument("--fixture", type=Path, default=Path("tests/v1/fixtures/writing_journey_zh.json"))
    parser.add_argument("--mode", choices=("all", "lexical", "vector", "reranker"), default="all")
    parser.add_argument("--reranker-url", default="")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    fixture = _fixture(args.fixture)
    modes = ("lexical", "vector", "reranker") if args.mode == "all" else (args.mode,)
    with tempfile.TemporaryDirectory(prefix="storyos-benchmark-") as temporary:
        started = time.perf_counter()
        report = {
            "fixture": str(args.fixture),
            "fixture_title": fixture.get("title", ""),
            "hardware": {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version()},
            "synthetic_warning": "fake vector mode is plumbing-only; it must not be used as real model quality or end-to-end performance evidence",
            "modes": [_run_mode(Path(temporary), fixture, mode, args.reranker_url or None) for mode in modes],
        }
        report["elapsed_ms"] = (time.perf_counter() - started) * 1000
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
