"""Isolated synthetic probe; never imports the app or opens an author vault.

Run using an explicitly selected research interpreter with numpy and sqlite-vec.
This compares the dense scoring kernel, not full StoryIDE retrieval or quality.
"""

from __future__ import annotations

import argparse
import ast
import gc
import hashlib
import importlib.metadata
import json
import platform
import sqlite3
import statistics
import struct
import sys
import tempfile
import time
from pathlib import Path


def load_current_cosine():
    source_path = Path(__file__).resolve().parents[1] / "backend" / "story_rag.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_cosine")
    namespace = {}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source_path), "exec"), namespace)
    segment = ast.get_source_segment(source, function)
    return namespace["_cosine"], hashlib.sha256(segment.encode("utf-8")).hexdigest()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite-vec-packages", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 5000, 20000])
    parser.add_argument("--dimensions", type=int, nargs="+", default=[384, 768])
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if any(size < 100 or size % 10 for size in args.sizes) or args.repeats < 3:
        parser.error("sizes must be multiples of 10 >= 100; repeats must be >= 3")
    if args.sqlite_vec_packages:
        sys.path.insert(0, str(args.sqlite_vec_packages.resolve()))
    import numpy as np
    import sqlite_vec

    cosine, cosine_hash = load_current_cosine()
    report = {
        "kind": "synthetic-dense-kernel-probe-v1",
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(), "sqlite": sqlite3.sqlite_version,
                        "sqlite_vec": importlib.metadata.version("sqlite-vec"), "numpy": np.__version__},
        "conditions": {"seed": 20261004, "repeats": args.repeats, "warmup_queries": 1, "top_documents": 10,
                       "chunks_per_document": 10, "cosine_source_sha256": cosine_hash, "projects": 2,
                       "selected_project_chunks": "chunks column in each case", "total_chunks": "twice selected project",
                       "vectors": "dense normalized random float32, identical across backends",
                       "excluded": ["embedding generation", "Markdown refresh", "lexical/graph", "rerank", "snippet reads", "network"],
                       "baseline": "project SELECT + JSON decoding/float tuples + current _cosine + per-document best + sort",
                       "sqlite_vec": "partition-filtered cosine KNN k=100 + dedupe to top 10 documents",
                       "native_scalar": "ordinary BLOB table + project WHERE + native cosine + GROUP BY document + top 10",
                       "timing": "warm serial samples; medians/max, not a production p95 or cold benchmark"},
        "cases": [],
    }
    with tempfile.TemporaryDirectory(prefix="storyide-vec-probe-") as temporary:
        root = Path(temporary)
        for dimensions in args.dimensions:
            unpacker = struct.Struct(f"{dimensions}f")
            for size in args.sizes:
                rng = np.random.default_rng(20261004 + size + dimensions)
                vectors = rng.standard_normal((size, dimensions)).astype(np.float32)
                vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
                queries = rng.standard_normal((args.repeats + 1, dimensions)).astype(np.float32)
                queries /= np.linalg.norm(queries, axis=1, keepdims=True)
                blobs = [vector.tobytes() for vector in vectors]
                json_vectors = [json.dumps(vector.tolist()) for vector in vectors]
                cached = [(index // 10, tuple(vector.tolist())) for index, vector in enumerate(vectors)]
                connections = {}
                build_ms = {}
                sizes_bytes = {}
                for backend in ("json", "blob", "vec"):
                    db_path = root / f"{backend}-{size}-{dimensions}.sqlite3"
                    db = sqlite3.connect(db_path)
                    connections[backend] = db
                    start = time.perf_counter()
                    if backend == "vec":
                        db.enable_load_extension(True)
                        sqlite_vec.load(db)
                        db.enable_load_extension(False)
                        db.execute(f"CREATE VIRTUAL TABLE chunks USING vec0(id INTEGER PRIMARY KEY, project_id INTEGER PARTITION KEY, embedding float[{dimensions}] distance_metric=cosine)")
                        rows = ((project * size + index, project, blobs[index]) for project in (0, 1) for index in range(size))
                        db.executemany("INSERT INTO chunks(id, project_id, embedding) VALUES (?, ?, ?)", rows)
                    else:
                        db.execute("CREATE TABLE chunks(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, doc_id INTEGER NOT NULL, embedding)")
                        db.execute("CREATE INDEX chunks_project ON chunks(project_id)")
                        values = json_vectors if backend == "json" else blobs
                        rows = ((project * size + index, project, index // 10, values[index]) for project in (0, 1) for index in range(size))
                        db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)", rows)
                    db.commit()
                    build_ms[backend] = round((time.perf_counter() - start) * 1000, 3)
                    sizes_bytes[backend] = db_path.stat().st_size

                connections["blob"].enable_load_extension(True)
                sqlite_vec.load(connections["blob"])
                connections["blob"].enable_load_extension(False)

                def python_search(query, backend):
                    best = {}
                    if backend == "cached_python":
                        rows = cached
                    else:
                        rows = connections[backend].execute("SELECT doc_id, embedding FROM chunks WHERE project_id = 0").fetchall()
                    for doc, encoded in rows:
                        if backend == "json":
                            candidate = tuple(float(value) for value in json.loads(encoded))
                        elif backend == "blob":
                            candidate = unpacker.unpack(encoded)
                        else:
                            candidate = encoded
                        score = max(-1.0, min(1.0, cosine(query, candidate)))
                        if doc not in best or score > best[doc]:
                            best[doc] = score
                    return [doc for doc, _ in sorted(best.items(), key=lambda item: (-item[1], item[0]))[:10]]

                def vector_search(query_blob):
                    rows = connections["vec"].execute("SELECT id, distance FROM chunks WHERE embedding MATCH ? AND k = 100 AND project_id = 0 ORDER BY distance", (query_blob,)).fetchall()
                    assert all(0 <= identifier < size for identifier, _ in rows), "cross-project hit"
                    documents = []
                    seen = set()
                    for identifier, _ in rows:
                        document = identifier // 10
                        if document not in seen:
                            documents.append(document)
                            seen.add(document)
                        if len(documents) == 10:
                            return documents
                    raise AssertionError("fewer than 10 documents")

                def scalar_search(query_blob):
                    return [doc for doc, _ in connections["blob"].execute(
                        "SELECT doc_id, min(vec_distance_cosine(embedding, ?)) AS distance FROM chunks WHERE project_id = 0 GROUP BY doc_id ORDER BY distance, doc_id LIMIT 10",
                        (query_blob,),
                    ).fetchall()]

                timings = {backend: [] for backend in ("json", "blob", "cached_python", "vec", "native_scalar")}
                for query_index, query in enumerate(queries):
                    query_tuple = tuple(query.tolist())
                    results = {}
                    # Rotate order to reduce fixed-order cache/scheduling bias.
                    order = list(timings)
                    rotation = query_index % len(order)
                    order = order[rotation:] + order[:rotation]
                    for backend in order:
                        gc.collect()
                        start = time.perf_counter()
                        if backend == "vec":
                            result = vector_search(query.tobytes())
                        elif backend == "native_scalar":
                            result = scalar_search(query.tobytes())
                        else:
                            result = python_search(query_tuple, backend)
                        elapsed = (time.perf_counter() - start) * 1000
                        results[backend] = result
                        if query_index:
                            timings[backend].append(round(elapsed, 3))
                    assert all(result == results["json"] for result in results.values()), results
                case = {
                    "chunks": size, "dimensions": dimensions, "query_ms": {backend: {"median": round(statistics.median(values), 3), "max": max(values), "samples": values} for backend, values in timings.items()},
                    "database_bytes": sizes_bytes, "build_ms_excluding_vector_serialization": build_ms,
                    "top_10_document_parity": "all queries, including warmup, identical order",
                    "project_filter": "no cross-project hits across all queries",
                }
                report["cases"].append(case)
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(json.dumps({"chunks": size, "dimensions": dimensions, "median_ms": {key: value["median"] for key, value in case["query_ms"].items()}, "database_bytes": sizes_bytes}, ensure_ascii=False), flush=True)
                for db in connections.values():
                    db.close()
                del vectors, queries, cached, blobs, json_vectors
                gc.collect()


if __name__ == "__main__":
    main()
