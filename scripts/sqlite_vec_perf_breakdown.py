"""Observe exclusive phases inside real warm native dense queries.

Only temporary gate fixtures are written; product source and live vaults are
untouched. Run alone: observers patch module aliases in this process.
This diagnostic is not the production gate and publishes no budget verdict.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import platform
import sqlite3
import sys
import tempfile
import time
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
spec = importlib.util.spec_from_file_location("sqlite_vec_diagnostic_gate", REPO / "scripts/sqlite_vec_retrieval_gate.py")
gate = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gate
spec.loader.exec_module(gate)

import backend.story_rag as story_rag
import backend.story_rag_index_repository as repository
import backend.story_rag_index_service as service
from backend.knowledge_store import KnowledgeStore, _ClosingConnection as _KnowledgeClosingConnection
from backend.story_state import StoryStateStore

PHASES = (
    "walk_dense", "walk_reconcile", "reconcile_other", "query_embed",
    "backend_other", "prepare_native", "temp_ddl", "temp_insert",
    "temp_cleanup", "candidate_sql", "query_other", "snippet_read", "dense_other",
)


class PhaseRecorder:
    """Subtract actual child intervals before recording the parent."""

    def __init__(self, clock=time.perf_counter):
        self.clock = clock
        self.milliseconds = defaultdict(float)
        self.calls = defaultdict(int)
        self._stack = []

    @contextmanager
    def phase(self, name, *, call_name=None, count=True):
        if count:
            self.calls[call_name or name] += 1
        frame = [self.clock(), 0.0]
        self._stack.append(frame)
        try:
            yield
        finally:
            elapsed = self.clock() - frame[0]
            self._stack.pop()
            self.milliseconds[name] += (elapsed - frame[1]) * 1000
            if self._stack:
                self._stack[-1][1] += elapsed


@contextmanager
def instrument_query(store, recorder):
    """Observe both metadata scan aliases and actual repository SQL."""

    def observed(original, phase, call_name=None):
        @wraps(original)
        def wrapper(*args, **kwargs):
            with recorder.phase(phase, call_name=call_name):
                return original(*args, **kwargs)
        return wrapper

    class CandidateCursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchall(self):
            # execute can evaluate only the first row; include remaining stepping.
            with recorder.phase("candidate_sql", count=False):
                return self.cursor.fetchall()

    class MeasuredConnection(_KnowledgeClosingConnection):
        def execute(self, sql, *args, **kwargs):
            if sql == repository.DENSE_CANDIDATE_NATIVE_SQL:
                with recorder.phase("candidate_sql"):
                    cursor = super().execute(sql, *args, **kwargs)
                return CandidateCursor(cursor)
            if sql in (repository._TEMP_PATHS_DDL, repository._TEMP_TOKENS_DDL):
                with recorder.phase("temp_ddl"):
                    return super().execute(sql, *args, **kwargs)
            if sql.startswith("DELETE FROM temp.rag_query_"):
                with recorder.phase("temp_cleanup"):
                    return super().execute(sql, *args, **kwargs)
            return super().execute(sql, *args, **kwargs)

        def executemany(self, sql, *args, **kwargs):
            if sql.startswith("INSERT OR IGNORE INTO temp.rag_query_"):
                with recorder.phase("temp_insert"):
                    return super().executemany(sql, *args, **kwargs)
            return super().executemany(sql, *args, **kwargs)

    def open_connection(self):
        # Same setup/closing policy as KnowledgeStore._open_connection.
        connection = sqlite3.connect(self.db_path, timeout=10, factory=MeasuredConnection)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    owners = (
        (story_rag, "scan_notes", "walk_dense", None),
        (service, "scan_notes", "walk_reconcile", None),
        (story_rag, "ensure_rag_index", "reconcile_other", "reconcile"),
        (story_rag, "_embed_texts", "query_embed", None),
        (repository.RagIndexRepository, "dense_backend", "backend_other", "dense_backend"),
        (repository.RagIndexRepository, "query_dense", "query_other", "query_dense"),
        (repository, "prepare_native", "prepare_native", None),
        (story_rag, "_read_note_text", "snippet_read", None),
    )
    with ExitStack() as stack:
        stack.enter_context(patch.object(KnowledgeStore, "_open_connection", open_connection))
        for owner, name, phase, call_name in owners:
            stack.enter_context(patch.object(owner, name, observed(getattr(owner, name), phase, call_name)))
        yield


def measure_query(root, store):
    recorder = PhaseRecorder()
    with instrument_query(store, recorder):
        with recorder.phase("dense_other"):
            results, trace, index = story_rag._dense_search(root, store, gate.QUERY, limit=10)
    if trace.get("backend") != "sqlite-vec" or trace.get("status") != "succeeded":
        raise ValueError("native query did not succeed; diagnostic refused")
    if index.get("deep_reconciled") or index.get("updated_chunks"):
        raise ValueError("query was not warm; diagnostic refused")
    return {
        "dense_total_ms": round(sum(recorder.milliseconds.values()), 6),
        "exclusive_ms": {name: round(recorder.milliseconds[name], 6) for name in PHASES},
        "calls": dict(recorder.calls), "backend": trace["backend"],
        "result_count": len(results), "warm_updated_chunks": index.get("updated_chunks", 0),
        "deep_reconciled": bool(index.get("deep_reconciled")),
    }


def measure(chunks: int, dimensions: int, *, warmups=3, samples=30):
    if gate.native_availability()["status"] != "ready":
        raise ValueError("native backend unavailable; diagnostic refused")
    if warmups < 0 or samples < 1:
        raise ValueError("warmups must be >= 0 and samples >= 1")
    with tempfile.TemporaryDirectory(prefix="storyide-perfbreak-") as temporary:
        workdir = Path(temporary)
        fixture = gate.build_notes_fixture(workdir / "fixture", chunks=chunks)
        root = fixture["root"]
        store = StoryStateStore(workdir / "vault", project_id=f"break-{chunks}-{dimensions}")
        restore = gate._install_stub(dimensions, set())
        try:
            story_rag.ensure_rag_index(root, store, full=True)
            for _ in range(warmups):
                measure_query(root, store)
            rows = [measure_query(root, store) for _ in range(samples)]
        finally:
            restore()
    return {
        "chunks": chunks, "dimensions": dimensions, "files": fixture["files"],
        "fixture_sha256": fixture["content_sha256"], "backend": "sqlite-vec",
        "samples": rows,
        "stats_ms": {name: gate._stats([row["exclusive_ms"][name] for row in rows], expected=samples) for name in PHASES},
        "dense_total_ms": gate._stats([row["dense_total_ms"] for row in rows], expected=samples),
        "max_accounting_error_ms": round(max(abs(row["dense_total_ms"] - sum(row["exclusive_ms"].values())) for row in rows), 6),
    }


def report_metadata():
    paths = (
        "scripts/sqlite_vec_perf_breakdown.py", "scripts/sqlite_vec_perf_overhead.py",
        "scripts/sqlite_vec_retrieval_gate.py", "backend/story_rag.py",
        "backend/story_rag_index_service.py", "backend/story_rag_index_repository.py",
        "backend/story_rag_native.py", "backend/story_state.py",
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": {"python": platform.python_version(), "platform": platform.platform(), "sqlite": sqlite3.sqlite_version},
        "native": gate.native_availability(),
        "sources": {path: hashlib.sha256((REPO / path).read_bytes()).hexdigest() for path in paths},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    report = {"kind": "storyide-sqlite-vec-perf-breakdown-v2", **report_metadata(),
              "conditions": {"warmups": 3, "samples": 30, "embedding": "controlled-stub", "query_tokens": "production builtin-local guard", "fixture_root_kind": "temporary", "live_vault_touched": False, "accounting": "exclusive phases from each single dense query", "budget_verdict": "not evaluated"},
              "cases": [measure(5000, 384), measure(20000, 768)]}
    if args.out:
        gate._write_report(args.out, report)
    for row in report["cases"]:
        print(json.dumps({"chunks": row["chunks"], "dimensions": row["dimensions"], "dense_total_ms": row["dense_total_ms"], "median_exclusive_ms": {name: stats["median"] for name, stats in row["stats_ms"].items()}, "calls": row["samples"][0]["calls"], "max_accounting_error_ms": row["max_accounting_error_ms"]}))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
