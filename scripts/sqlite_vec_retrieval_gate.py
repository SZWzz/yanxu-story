"""Measure the real StoryIDE retrieval path against a synthetic temporary vault.

This instrument is the shared yardstick for the SQLite + sqlite-vec plan:

* ``--mode baseline`` records what the **current** production path (JSON vectors +
  Python cosine + full-file reconcile) costs on a fixed synthetic layout.  It never
  requires the native extension.
* ``--mode gate`` is the acceptance gate: it refuses to report success unless the
  native ``sqlite-vec`` distance function is actually loaded and the budgets in
  §SV09 are met.  Budget checks land with SV09; until then gate mode exits non-zero.

Hard rules, enforced by ``tests/test_sqlite_vec_retrieval_gate.py``:

* the synthetic fixture may only be built under the system temporary directory;
* every measurement goes through the real public entry points
  (``backend.story_rag.ensure_rag_index`` / ``_dense_search`` / ``retrieve_story_context``);
  only the embedding provider is a declared, in-process stub;
* the report is sanitized: a machine path or credential in a published report is a
  refusal, not something to scrub and hide;
* source digests are read byte-for-byte from disk, so a report names the code it measured.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

REPORT_KIND = "storyide-sqlite-vec-retrieval-gate-v1"
SCRIPT_RELATIVE = "scripts/sqlite_vec_retrieval_gate.py"
RAG_SOURCE_RELATIVE = "backend/story_rag.py"
SOURCE_FILES = (RAG_SOURCE_RELATIVE, SCRIPT_RELATIVE)
DEFAULT_SIZES = (1000, 5000, 20000)
DEFAULT_DIMENSIONS = (384, 768)
CHUNKS_PER_DOCUMENT = 10
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 120
TOP_DOCUMENTS = 10
DEFAULT_WARMUPS = 3
DEFAULT_SAMPLES = 30
QUERY = "人物的星图与秘密 clue-7"
SEED = 20261004
ENTRY_POINTS = (
    "backend.story_rag.ensure_rag_index",
    "backend.story_rag._dense_search",
    "backend.story_rag.retrieve_story_context",
)

# ``_note_chunks`` splits content of exactly this length into exactly
# ``CHUNKS_PER_DOCUMENT`` chunks (stride = CHUNK_SIZE - CHUNK_OVERLAP).
DOCUMENT_CHARS = (CHUNKS_PER_DOCUMENT - 1) * (CHUNK_SIZE - CHUNK_OVERLAP) + CHUNK_SIZE

_ABSOLUTE_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|/(?:home|Users|tmp|var|private|root)(?:/|$))")
_DRIVE_RE = re.compile(r"[A-Za-z]:[\\/]")


def repo_root() -> Path:
    return _REPO_ROOT


def source_digest(relative: str) -> str:
    """SHA-256 of the file's bytes, so the report names the code it measured."""

    return hashlib.sha256((repo_root() / relative).read_bytes()).hexdigest()


def source_digests() -> dict[str, str]:
    return {relative: source_digest(relative) for relative in SOURCE_FILES}


def document_text(index: int) -> str:
    """Deterministic document body of exactly ``DOCUMENT_CHARS`` characters."""

    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("document index must be a non-negative integer")
    header = f"# 人物星图秘密 调查记录 {index:04d}\n"
    unit = (
        f"人物{index}在古老城堡调查星图与秘密，记录 clue-{index % 37} "
        f"与 secret-{(index * 13) % 89} 的线索。\n"
    )
    text = (header + unit * 512)[:DOCUMENT_CHARS]
    if len(text) != DOCUMENT_CHARS:
        raise ValueError("document layout is shorter than the declared chunk stride")
    return text


def _temporary_root() -> Path:
    return Path(tempfile.gettempdir()).resolve()


def _assert_temporary(root: Path) -> Path:
    resolved = Path(root).expanduser().resolve()
    temporary = _temporary_root()
    if resolved != temporary and not resolved.is_relative_to(temporary):
        raise ValueError(
            "refuses to build a fixture outside the system temporary directory; "
            "this instrument never writes into a live vault or the repository"
        )
    return resolved


def build_notes_fixture(root: Path, *, chunks: int) -> dict[str, Any]:
    """Write a deterministic notes vault and describe its declared layout."""

    if isinstance(chunks, bool) or not isinstance(chunks, int) or chunks < CHUNKS_PER_DOCUMENT:
        raise ValueError(f"chunks must be an integer >= {CHUNKS_PER_DOCUMENT}")
    if chunks % CHUNKS_PER_DOCUMENT:
        raise ValueError(f"chunks must be a multiple of {CHUNKS_PER_DOCUMENT}")
    target = _assert_temporary(root)
    notes = target / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    documents = chunks // CHUNKS_PER_DOCUMENT

    entries: list[str] = []
    total_bytes = 0
    for index in range(documents):
        relative = f"notes/doc-{index:04d}.md"
        payload = document_text(index).encode("utf-8")
        path = target / relative
        path.write_bytes(payload)
        total_bytes += len(payload)
        entries.append(f"{relative}\0{hashlib.sha256(payload).hexdigest()}")
    content_hash = hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()
    return {
        "root": notes,
        "documents": documents,
        "files": documents,
        "chunks": chunks,
        "bytes": total_bytes,
        "content_sha256": content_hash,
    }


def controlled_vector(text: str, dimensions: int) -> tuple[float, ...]:
    """Deterministic normalized float vector; declared stub for the embedding step."""

    if isinstance(dimensions, bool) or not isinstance(dimensions, int) or dimensions < 1:
        raise ValueError("dimensions must be a positive integer")
    digest = hashlib.blake2b(str(text).encode("utf-8"), digest_size=32).digest()
    values: list[float] = []
    state = int.from_bytes(digest, "big") or 1
    for _ in range(dimensions):
        state = (state * 6364136223846793005 + 1442695040888963407) % (2**64)
        values.append((state / 2**64) * 2.0 - 1.0)
    norm = math.sqrt(sum(value * value for value in values)) or 1.0
    return tuple(value / norm for value in values)


def native_availability() -> dict[str, Any]:
    """Preflight delegate: the optional adapter owns whether the extra can load here."""

    from backend.story_rag_native import native_status

    try:
        return native_status()
    except ValueError as exc:
        return {"status": "unavailable", "reason": "invalid-policy", "version": None, "detail": str(exc)}


def _stats(samples: Sequence[float], *, expected: int) -> dict[str, Any]:
    values = sorted(float(value) for value in samples)
    if not values:
        raise ValueError("a measured scenario produced no samples")
    rank = max(0, math.ceil(0.95 * len(values)) - 1)
    return {
        "n": len(values),
        "median": round(statistics.median(values), 3),
        "p95": round(values[rank], 3),
        "min": round(values[0], 3),
        "max": round(values[-1], 3),
        "thin_sample": len(values) < expected,
    }


def _install_stub(dimensions: int, calls: set[str]) -> Callable[[], None]:
    """Wrap the real entry points and replace only the embedding provider."""

    import backend.story_rag as story_rag

    original = {
        "ensure_rag_index": story_rag.ensure_rag_index,
        "_dense_search": story_rag._dense_search,
        "retrieve_story_context": story_rag.retrieve_story_context,
        "_embed_texts": story_rag._embed_texts,
    }

    def spy_ensure(notes_root, store, **kwargs):
        calls.add("backend.story_rag.ensure_rag_index")
        return original["ensure_rag_index"](notes_root, store, **kwargs)

    def spy_dense(notes_root, store, query, **kwargs):
        calls.add("backend.story_rag._dense_search")
        return original["_dense_search"](notes_root, store, query, **kwargs)

    def spy_context(notes_root, store, query, **kwargs):
        calls.add("backend.story_rag.retrieve_story_context")
        return original["retrieve_story_context"](notes_root, store, query, **kwargs)

    def stub_embed_texts(store, texts, idf=None):
        return [controlled_vector(str(text), dimensions) for text in texts], "builtin-local"

    story_rag.ensure_rag_index = spy_ensure
    story_rag._dense_search = spy_dense
    story_rag.retrieve_story_context = spy_context
    story_rag._embed_texts = stub_embed_texts

    def restore() -> None:
        story_rag.ensure_rag_index = original["ensure_rag_index"]
        story_rag._dense_search = original["_dense_search"]
        story_rag.retrieve_story_context = original["retrieve_story_context"]
        story_rag._embed_texts = original["_embed_texts"]

    return restore


def measure_case(dimensions: int, chunks: int, *, warmups: int, samples: int) -> dict[str, Any]:
    """Run the current production path on one synthetic layout and time it."""

    import backend.story_rag as story_rag
    from backend.story_rag_index_repository import RagIndexRepository
    from backend.story_state import StoryStateStore

    with tempfile.TemporaryDirectory(prefix="storyide-vec-gate-") as temporary:
        workdir = Path(temporary)
        fixture = build_notes_fixture(workdir / "fixture", chunks=chunks)
        store = StoryStateStore(workdir / "vault", project_id=f"gate-{chunks}-{dimensions}")
        calls: set[str] = set()
        restore = _install_stub(dimensions, calls)
        try:
            start = time.perf_counter()
            # 夹具要一次性建齐：inline 预算（SV05）会把查询时的建库截在 8 文件/64 片段，
            # 而这个仪器量的是密集查询本身，不能把"建库截断"算进暖查询成本。
            cold_index = story_rag.ensure_rag_index(fixture["root"], store, full=True)
            cold_index_ms = (time.perf_counter() - start) * 1000.0

            dense_samples: list[float] = []
            context_samples: list[float] = []
            dense_text_reads: list[int] = []
            context_text_reads: list[int] = []
            warm_updated_chunks = 0
            dense_count = 0
            context_count = 0
            dense_status = "not-run"
            context_status = "not-run"
            dense_backend = "not-run"
            dense_backend_reason: str | None = None
            phase = "not-run"
            generation_id: str | None = None
            space_id: str | None = None
            reads = [0]
            original_read_text = Path.read_text

            def counting_read_text(self, *args, **kwargs):
                if str(fixture["root"]) in str(self):
                    reads[0] += 1
                return original_read_text(self, *args, **kwargs)

            # 暖查询的正文读取必须只来自返回片段的窗口：这一格是量出来的，不是声明的。
            Path.read_text = counting_read_text
            try:
                for iteration in range(warmups + samples):
                    before = reads[0]
                    start = time.perf_counter()
                    dense_results, dense_trace, dense_index = story_rag._dense_search(
                        fixture["root"], store, QUERY, limit=TOP_DOCUMENTS
                    )
                    dense_ms = (time.perf_counter() - start) * 1000.0
                    after_dense = reads[0]
                    start = time.perf_counter()
                    context = story_rag.retrieve_story_context(
                        fixture["root"], store, QUERY, limit=TOP_DOCUMENTS
                    )
                    context_ms = (time.perf_counter() - start) * 1000.0
                    after_context = reads[0]
                    if iteration >= warmups:
                        dense_samples.append(dense_ms)
                        context_samples.append(context_ms)
                        dense_text_reads.append(after_dense - before)
                        context_text_reads.append(after_context - after_dense)
                        warm_updated_chunks += int(dense_index.get("updated_chunks") or 0)
                        dense_count = len(dense_results)
                        context_count = len(context.get("results") or [])
                        dense_status = str(dense_trace.get("status"))
                        context_status = str(context.get("provider_status"))
                        dense_backend = str(dense_trace.get("backend") or "missing")
                        dense_backend_reason = dense_trace.get("backend_reason")
                        phase = str(dense_index.get("phase") or "missing")
                        generation_id = dense_index.get("generation_id")
                        space_id = dense_index.get("space_id")
            finally:
                Path.read_text = original_read_text
            index_store = RagIndexRepository(store).store
            with index_store._connect() as connection:
                vector_bytes = int(connection.execute(
                    "SELECT coalesce(sum(length(embedding_blob)), 0) FROM story_rag_index_vectors"
                ).fetchone()[0])
                token_rows = int(connection.execute(
                    "SELECT count(*) FROM story_rag_index_tokens"
                ).fetchone()[0])
                document_rows = int(connection.execute(
                    "SELECT count(*) FROM story_rag_index_documents"
                ).fetchone()[0])
            index_bytes = int(index_store.db_path.stat().st_size)
        finally:
            restore()

    return {
        "chunks": chunks,
        "dimensions": dimensions,
        "documents": fixture["documents"],
        "notes_bytes": fixture["bytes"],
        "fixture_sha256": fixture["content_sha256"],
        "cold_index_chunks": int(cold_index.get("chunk_count") or 0),
        "cold_index_provider": str(cold_index.get("provider") or ""),
        "cold_index_ms": round(cold_index_ms, 3),
        "cold_deep_reconciled": bool(cold_index.get("deep_reconciled")),
        "cold_reconcile_ms": float(cold_index.get("reconcile_ms") or 0.0),
        "phase": phase,
        "generation_id": generation_id,
        "space_id": space_id,
        "dense_backend": dense_backend,
        "dense_backend_reason": dense_backend_reason,
        "warm_text_reads": max(dense_text_reads) if dense_text_reads else 0,
        "warm_context_text_reads": int(statistics.median(context_text_reads)) if context_text_reads else 0,
        "warm_updated_chunks": warm_updated_chunks,
        "index_bytes": index_bytes,
        "vector_bytes": vector_bytes,
        "token_rows": token_rows,
        "document_rows": document_rows,
        "dense_ms": _stats(dense_samples, expected=samples),
        "context_ms": _stats(context_samples, expected=samples),
        "dense_result_documents": dense_count,
        "context_result_documents": context_count,
        "dense_trace_status": dense_status,
        "context_provider_status": context_status,
        "entrypoints": sorted(calls),
    }


# §SV09 验收预算：native 暖查询 dense p95（毫秒）、同机同夹具相对改造前的中位数倍数，
# 以及暖查询允许的正文读取上限（只能来自返回片段的窗口）。
DENSE_P95_BUDGET_MS = {(5000, 384): 50.0, (20000, 768): 150.0}
MIN_DENSE_SPEEDUP = 5.0
MIN_SPEEDUP_CHUNKS = 5000
WARM_TEXT_READ_LIMIT = TOP_DOCUMENTS
CORRECTNESS_FLAGS = (
    "local_token_rule_kept",
    "excluded_highest_filtered",
    "long_chapter_keeps_second_document",
    "projects_isolated",
    "changed_source_not_answered",
)


def gate_verdict(report: dict[str, Any], baseline: dict[str, Any] | None = None) -> dict[str, Any]:
    """Pure budget/identity verdict: no native label, no pass."""

    violations: list[dict[str, Any]] = []
    cases = report.get("cases") or []
    if not cases:
        violations.append({"code": "no_cases"})
    for case in cases:
        key = [int(case.get("chunks") or 0), int(case.get("dimensions") or 0)]
        if case.get("dense_backend") != "sqlite-vec":
            violations.append({"code": "backend_not_native", "case": key,
                               "backend": case.get("dense_backend"),
                               "reason": case.get("dense_backend_reason")})
        budget = DENSE_P95_BUDGET_MS.get((key[0], key[1]))
        if budget is not None and float(case["dense_ms"]["p95"]) > budget:
            violations.append({"code": "p95_over_budget", "case": key,
                               "p95_ms": case["dense_ms"]["p95"], "budget_ms": budget})
        if int(case.get("warm_text_reads") or 0) > WARM_TEXT_READ_LIMIT:
            violations.append({"code": "warm_full_text_read", "case": key,
                               "reads": int(case.get("warm_text_reads") or 0),
                               "limit": WARM_TEXT_READ_LIMIT})
        if int(case.get("warm_updated_chunks") or 0) != 0:
            violations.append({"code": "warm_reembedded", "case": key,
                               "updated_chunks": int(case.get("warm_updated_chunks") or 0)})
        if not case.get("generation_id") or not case.get("space_id"):
            violations.append({"code": "identity_missing", "case": key})

    if baseline:
        previous = {
            (int(item.get("chunks") or 0), int(item.get("dimensions") or 0)): item
            for item in baseline.get("cases") or []
        }
        for case in cases:
            key = (int(case.get("chunks") or 0), int(case.get("dimensions") or 0))
            old = previous.get(key)
            if old is None or key[0] < MIN_SPEEDUP_CHUNKS:
                continue
            old_median = float((old.get("dense_ms") or {}).get("median") or 0.0)
            new_median = float(case["dense_ms"]["median"])
            speedup = (old_median / new_median) if new_median else float("inf")
            case["dense_speedup_vs_baseline"] = round(speedup, 3)
            if speedup < MIN_DENSE_SPEEDUP:
                violations.append({"code": "speedup_below_target", "case": list(key),
                                   "speedup": round(speedup, 3), "target": MIN_DENSE_SPEEDUP})

    correctness = report.get("correctness") or {}
    for flag in CORRECTNESS_FLAGS:
        if correctness.get(flag) is not True:
            violations.append({"code": f"correctness_{flag}", "value": correctness.get(flag)})

    return {
        "status": "passed" if not violations else "failed",
        "violations": violations,
        "budgets": {
            "dense_p95_ms": {f"{key[0]}x{key[1]}": value for key, value in DENSE_P95_BUDGET_MS.items()},
            "min_dense_speedup": MIN_DENSE_SPEEDUP,
            "min_speedup_chunks": MIN_SPEEDUP_CHUNKS,
            "warm_text_read_limit": WARM_TEXT_READ_LIMIT,
        },
        "baseline_compared": bool(baseline),
    }


def run_correctness_probe() -> dict[str, bool]:
    """Correctness probe over the real product path (not a re-implementation)."""

    import backend.story_rag as story_rag
    from backend.story_state import StoryStateStore

    results = {flag: False for flag in CORRECTNESS_FLAGS}
    with tempfile.TemporaryDirectory(prefix="storyide-vec-correctness-") as temporary:
        workdir = Path(temporary)
        notes_a = workdir / "a"
        notes_b = workdir / "b"
        for root in (notes_a, notes_b):
            for folder in ("keep", "secret"):
                (root / folder).mkdir(parents=True)
        (notes_a / "long").mkdir()
        (notes_a / "tiny").mkdir()
        (notes_a / "keep" / "a.md").write_text("灯塔指引归航。", encoding="utf-8")
        (notes_a / "secret" / "b.md").write_text("灯塔潮汐灯火。", encoding="utf-8")
        (notes_b / "keep" / "a.md").write_text("贝塔灯塔的绿灯规则。", encoding="utf-8")
        (notes_a / "long" / "long.md").write_text("灯塔潮汐灯火。\n" * 20000, encoding="utf-8")
        (notes_a / "tiny" / "tiny.md").write_text("灯塔指引归航。", encoding="utf-8")
        store_a = StoryStateStore(workdir / "vault", project_id="probe-alpha")
        store_b = StoryStateStore(workdir / "vault", project_id="probe-beta")

        # 用产品自带的本地特征哈希，不用随机 stub：这里的排名断言需要可预测的共同词元效果。
        calls: set[str] = set()
        frozen: dict[str, Any] = {}
        original_ensure = story_rag.ensure_rag_index
        try:
            story_rag.ensure_rag_index(notes_a, store_a, full=True)
            story_rag.ensure_rag_index(notes_b, store_b, full=True)

            # 本地特征哈希那一臂：零重合不发入场券。
            empty, _, _ = story_rag._dense_search(notes_a, store_a, "zzzz-no-overlap", limit=5)
            results["local_token_rule_kept"] = empty == []

            # 得分最高的隐藏来源必须先在资格层被挡下（对照里把长章节也排除，次序才可预测）。
            control, _, _ = story_rag._dense_search(
                notes_a, store_a, "灯塔潮汐灯火", limit=10, exclude_paths=[notes_a / "long"]
            )
            filtered, _, _ = story_rag._dense_search(
                notes_a, store_a, "灯塔潮汐灯火", limit=10,
                exclude_paths=[notes_a / "secret", notes_a / "long"],
            )
            control_paths = [str(item.get("path") or "") for item in control]
            filtered_paths = [str(item.get("path") or "") for item in filtered]
            results["excluded_highest_filtered"] = (
                bool(control_paths) and control_paths[0] == "secret/b.md" and "secret/b.md" not in filtered_paths
            )

            # 超长章节不得挤掉第二篇（把其他来源排除掉，只让这两篇竞争，次序才可预测）。
            both, _, _ = story_rag._dense_search(
                notes_a, store_a, "灯塔潮汐灯火", limit=2,
                exclude_paths=[notes_a / "keep", notes_a / "secret"],
            )
            results["long_chapter_keeps_second_document"] = "tiny/tiny.md" in [
                str(item.get("path") or "") for item in both
            ]

            # 同名文件不串项目。
            dense_a, _, _ = story_rag._dense_search(notes_a, store_a, "灯塔", limit=5)
            dense_b, _, _ = story_rag._dense_search(notes_b, store_b, "灯塔", limit=5)
            snippets_a = " ".join(str(item.get("snippet") or "") for item in dense_a)
            snippets_b = " ".join(str(item.get("snippet") or "") for item in dense_b)
            results["projects_isolated"] = "贝塔" in snippets_b and "贝塔" not in snippets_a

            # 快照之后正文变了：宁可不答，也不拿旧向量配新原文。
            frozen["index"] = story_rag.ensure_rag_index(notes_a, store_a)
            story_rag.ensure_rag_index = lambda notes_root, store, **kwargs: frozen["index"]
            (notes_a / "tiny" / "tiny.md").write_text("信标整夜没灭。", encoding="utf-8")
            stale, _, _ = story_rag._dense_search(notes_a, store_a, "灯塔", limit=5)
            results["changed_source_not_answered"] = all(
                str(item.get("path") or "") != "tiny/tiny.md" for item in stale
            )
        finally:
            story_rag.ensure_rag_index = original_ensure
    return results


def _report(mode: str, cases: list[dict[str, Any]], *, warmups: int, samples: int) -> dict[str, Any]:
    driven: set[str] = set()
    for case in cases:
        driven.update(case.get("entrypoints") or [])
    return {
        "kind": REPORT_KIND,
        "mode": mode,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "native": native_availability(),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "sqlite": sqlite3.sqlite_version,
            "backend_policy": os.environ.get("STORYIDE_RAG_BACKEND", "auto"),
        },
        "sources": source_digests(),
        "conditions": {
            "seed": SEED,
            "query": QUERY,
            "chunks_per_document": CHUNKS_PER_DOCUMENT,
            "chunk_size": CHUNK_SIZE,
            "chunk_overlap": CHUNK_OVERLAP,
            "top_documents": TOP_DOCUMENTS,
            "warmups": warmups,
            "samples": samples,
            "entrypoints": sorted(driven),
            "expected_entrypoints": list(ENTRY_POINTS),
            "embedding": "controlled-stub",
            "fixture_root_kind": "temporary",
            "live_vault_touched": False,
            "excluded": [
                "embedding network latency",
                "live vault",
                "author text",
                "sqlite-vec native distance (baseline mode)",
            ],
        },
        "cases": cases,
    }


def sanitize(report: dict[str, Any]) -> dict[str, Any]:
    """Refuse to publish a report that names a machine path; never scrub silently."""

    text = json.dumps(report, ensure_ascii=False)
    if _ABSOLUTE_PATH_RE.search(text) or _DRIVE_RE.search(text):
        raise ValueError("refusing to publish an unsanitized report: it names a machine path")
    return report


def run_baseline(sizes: Sequence[int], dimensions: Sequence[int], *, warmups: int, samples: int) -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    for dims in dimensions:
        for size in sizes:
            case = measure_case(dims, size, warmups=warmups, samples=samples)
            cases.append(case)
            print(
                f"baseline case chunks={case['chunks']} dimensions={case['dimensions']} "
                f"dense_median_ms={case['dense_ms']['median']} context_median_ms={case['context_ms']['median']}",
                flush=True,
            )
    report = _report("baseline", cases, warmups=warmups, samples=samples)
    report["verdict"] = "baseline-only"
    return report


def run_gate(
    sizes: Sequence[int], dimensions: Sequence[int], *, warmups: int, samples: int,
    baseline_path: Path | None = None,
) -> dict[str, Any]:
    native = native_availability()
    if native["status"] != "ready":
        report = _report("gate", [], warmups=warmups, samples=samples)
        report["verdict"] = "native-unavailable"
        report["gate"] = {"status": "refused", "reason": native["reason"]}
        return report
    cases = [
        measure_case(dims, size, warmups=warmups, samples=samples)
        for dims in dimensions for size in sizes
    ]
    report = _report("gate", cases, warmups=warmups, samples=samples)
    report["correctness"] = run_correctness_probe()
    baseline: dict[str, Any] | None = None
    if baseline_path is not None:
        baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
        report["baseline"] = {
            "instrument": (baseline.get("provenance") or {}).get("instrument"),
            "generated_at": baseline.get("generated_at"),
            "cases": sorted(
                f"{int(case.get('chunks') or 0)}x{int(case.get('dimensions') or 0)}"
                for case in baseline.get("cases") or []
            ),
        }
    verdict = gate_verdict(report, baseline)
    report["verdict"] = "gate-passed" if verdict["status"] == "passed" else "gate-failed"
    report["gate"] = verdict
    return report


def _write_report(path: Path, report: dict[str, Any]) -> None:
    payload = sanitize(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _positive_ints(values: Sequence[str], *, name: str, multiple: int, minimum: int, parser: argparse.ArgumentParser) -> list[int]:
    numbers: list[int] = []
    for raw in values:
        try:
            number = int(raw)
        except (TypeError, ValueError):
            parser.error(f"{name} must be integers: {raw!r}")
        if number < minimum or (multiple and number % multiple):
            parser.error(f"{name} must be >= {minimum} and multiples of {multiple}: {raw!r}")
        numbers.append(number)
    return numbers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("baseline", "gate"), required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=list(DEFAULT_SIZES))
    parser.add_argument("--dimensions", type=int, nargs="+", default=list(DEFAULT_DIMENSIONS))
    parser.add_argument("--warmups", type=int, default=DEFAULT_WARMUPS)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args(argv)

    if args.samples < 1 or args.warmups < 0:
        parser.error("--samples must be >= 1 and --warmups >= 0")
    if any(size < 100 or size % 10 for size in args.sizes):
        parser.error("--sizes must be multiples of 10 and >= 100")
    if any(dimension < 8 for dimension in args.dimensions):
        parser.error("--dimensions must be >= 8")

    if args.mode == "baseline":
        report = run_baseline(args.sizes, args.dimensions, warmups=args.warmups, samples=args.samples)
    else:
        report = run_gate(
            args.sizes, args.dimensions, warmups=args.warmups, samples=args.samples,
            baseline_path=args.baseline,
        )
    _write_report(args.out, report)
    print(json.dumps({
        "mode": report["mode"],
        "verdict": report["verdict"],
        "native": report["native"]["status"],
        "violations": len((report.get("gate") or {}).get("violations") or []),
        "cases": [{"chunks": case["chunks"], "dimensions": case["dimensions"],
                   "dense_median_ms": case["dense_ms"]["median"],
                   "dense_p95_ms": case["dense_ms"]["p95"],
                   "dense_backend": case.get("dense_backend"),
                   "warm_text_reads": case.get("warm_text_reads"),
                   "speedup": case.get("dense_speedup_vs_baseline")} for case in report["cases"]],
    }, ensure_ascii=False))
    if report["mode"] == "gate":
        return 0 if report["verdict"] == "gate-passed" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
