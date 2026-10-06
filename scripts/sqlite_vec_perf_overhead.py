"""Native call counts and isolated SQL DDL timings on a temporary gate fixture.

Importing this instrument executes no measurement. Empty-allowlist latency is
reported as a whole query, never as DDL-only cost.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sqlite_vec_perf_breakdown as breakdown
from backend.story_rag_index_contracts import config_id, encode_vector, notes_root_key
from backend.story_rag_index_repository import RagIndexRepository, _TEMP_PATHS_DDL, _TEMP_TOKENS_DDL
from backend.story_rag_native import prepare_native
from backend.story_state import StoryStateStore


def measure(*, chunks=20000, dimensions=768, samples=5):
    gate = breakdown.gate
    if gate.native_availability()["status"] != "ready":
        raise ValueError("native backend unavailable; diagnostic refused")
    if samples < 1:
        raise ValueError("samples must be >= 1")
    with tempfile.TemporaryDirectory(prefix="storyide-overhead-") as temporary:
        workdir = Path(temporary)
        fixture = gate.build_notes_fixture(workdir / "fixture", chunks=chunks)
        root = fixture["root"]
        store = StoryStateStore(workdir / "vault", project_id="overhead")
        restore = gate._install_stub(dimensions, set())
        try:
            breakdown.story_rag.ensure_rag_index(root, store, full=True)
            for _ in range(3):
                breakdown.measure_query(root, store)
            rows = [breakdown.measure_query(root, store) for _ in range(samples)]
            load_ms, ddl_ms, empty_ms = [], [], []
            for _ in range(samples):
                connection = sqlite3.connect(store.db_path)
                try:
                    start = time.perf_counter()
                    resolution = prepare_native(connection)
                    load_ms.append((time.perf_counter() - start) * 1000)
                    if resolution["backend"] != "sqlite-vec":
                        raise ValueError("native loading failed; diagnostic refused")
                    start = time.perf_counter()
                    connection.execute(_TEMP_PATHS_DDL)
                    connection.execute(_TEMP_TOKENS_DDL)
                    ddl_ms.append((time.perf_counter() - start) * 1000)
                finally:
                    connection.close()
            repo = RagIndexRepository(store)
            status = repo.read_status(notes_root_key(root), config_id(breakdown.story_rag.embedding_spec(store)))
            vectors, _provider = breakdown.story_rag._embed_texts(store, [gate.QUERY])
            blob = encode_vector(list(vectors[0]), dimensions)
            tokens = sorted(breakdown.story_rag.cjk_tokens(gate.QUERY))
            for _ in range(samples):
                start = time.perf_counter()
                hits = repo.query_dense(generation_id=status["active_generation"], space_id=status["space_id"], query_blob=blob,
                                       allowed_paths=[], query_tokens=tokens, limit=10, backend="sqlite-vec")
                empty_ms.append((time.perf_counter() - start) * 1000)
                if hits:
                    raise ValueError("empty allowlist unexpectedly returned hits")
            return {"chunks": chunks, "dimensions": dimensions, "files": fixture["files"],
                    "fixture_sha256": fixture["content_sha256"], "backend": "sqlite-vec",
                    "calls_per_query": [row["calls"] for row in rows],
                    "prepare_native_fresh_connection_ms": gate._stats(load_ms, expected=samples),
                    "temp_ddl_only_ms": gate._stats(ddl_ms, expected=samples),
                    "query_dense_empty_allowlist_total_ms": gate._stats(empty_ms, expected=samples)}
        finally:
            restore()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    report = {"kind": "storyide-sqlite-vec-perf-overhead-v2", **breakdown.report_metadata(),
              "conditions": {"warmups": 3, "samples": 5, "embedding": "controlled-stub", "query_tokens": "production builtin-local guard", "fixture_root_kind": "temporary", "live_vault_touched": False, "empty_allowlist_is_ddl_only": False},
              "measurement": measure()}
    if args.out:
        breakdown.gate._write_report(args.out, report)
    print(json.dumps(report["measurement"]))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
