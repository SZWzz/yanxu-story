"""Regression checks for diagnostic accounting, independent of latency budgets."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest


def load_breakdown():
    path = Path(__file__).resolve().parents[1] / "scripts/sqlite_vec_perf_breakdown.py"
    spec = importlib.util.spec_from_file_location("perf_breakdown_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_nested_phase_time_is_counted_once():
    perf = load_breakdown()
    ticks = iter([0.0, 0.002, 0.005, 0.010])
    assert hasattr(perf, "PhaseRecorder"), "diagnostics need exclusive nested accounting"
    recorder = perf.PhaseRecorder(clock=lambda: next(ticks))
    with recorder.phase("parent"):
        with recorder.phase("child"):
            pass
    assert recorder.milliseconds == pytest.approx({"parent": 7.0, "child": 3.0})


def test_real_query_counts_shared_scan_and_restores_instrumentation(monkeypatch):
    perf = load_breakdown()
    monkeypatch.delenv("STORYIDE_RAG_BACKEND", raising=False)
    assert hasattr(perf, "instrument_query"), "both module aliases must be observed"
    from backend import story_rag as rag, story_rag_index_repository as repo
    from backend import story_rag_index_service as service

    before = (rag.scan_notes, service.scan_notes, repo.prepare_native, repo.RagIndexRepository.query_dense)
    if perf.gate.native_availability()["status"] != "ready":
        pytest.skip("native extra unavailable; refusal is covered separately")
    report = perf.measure(100, 8, warmups=1, samples=2)
    assert report["backend"] == "sqlite-vec"
    for sample in report["samples"]:
        assert sample["calls"]["walk_dense"] == 1
        assert sample["calls"].get("walk_reconcile", 0) == 0
        assert sample["calls"]["prepare_native"] == 2
        assert sample["calls"]["query_dense"] == 1
        assert sample["calls"]["candidate_sql"] == 1
        assert sample["calls"]["snippet_read"] == sample["result_count"] == 10
        assert sample["warm_updated_chunks"] == 0
        assert sample["deep_reconciled"] is False
        phases = sample["exclusive_ms"]
        assert all(value >= 0 for value in phases.values())
        assert sum(phases.values()) == pytest.approx(sample["dense_total_ms"], abs=0.02)
        assert phases["candidate_sql"] > 0
        assert phases["temp_ddl"] > 0
    assert before == (rag.scan_notes, service.scan_notes, repo.prepare_native, repo.RagIndexRepository.query_dense)


def test_forced_python_policy_is_refused_before_building_fixture(monkeypatch):
    perf = load_breakdown()
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "python")
    def forbidden(*args, **kwargs):
        pytest.fail("native refusal must precede fixture creation")
    monkeypatch.setattr(perf.gate, "build_notes_fixture", forbidden)
    with pytest.raises(ValueError, match="native"):
        perf.measure(100, 8)


def test_failed_query_restores_all_wrappers(tmp_path):
    perf = load_breakdown()
    assert hasattr(perf, "instrument_query"), "instrumentation needs finally restoration"
    from backend import story_rag as rag, story_rag_index_repository as repo
    from backend import story_rag_index_service as service
    from backend.story_state import StoryStateStore
    store = StoryStateStore(tmp_path, project_id="diagnostic-restore")
    before = (rag.scan_notes, service.scan_notes, repo.prepare_native, store._open_connection)
    with pytest.raises(RuntimeError, match="interrupted"):
        with perf.instrument_query(store, perf.PhaseRecorder()):
            raise RuntimeError("interrupted")
    assert before == (rag.scan_notes, service.scan_notes, repo.prepare_native, store._open_connection)


def test_overhead_import_is_idle_and_empty_query_is_separate_from_ddl(monkeypatch):
    perf = load_breakdown()
    monkeypatch.delenv("STORYIDE_RAG_BACKEND", raising=False)
    path = Path(__file__).resolve().parents[1] / "scripts/sqlite_vec_perf_overhead.py"
    spec = importlib.util.spec_from_file_location("perf_overhead_test", path)
    module = importlib.util.module_from_spec(spec)
    # Import must not instantiate a store, build notes, or measure anything.
    from backend.story_state import StoryStateStore
    with monkeypatch.context() as guard:
        def forbidden(*args, **kwargs):
            pytest.fail("importing an instrument must not execute it")
        guard.setattr(StoryStateStore, "__init__", forbidden)
        spec.loader.exec_module(module)
    if perf.gate.native_availability()["status"] != "ready":
        pytest.skip("native extra unavailable")
    result = module.measure(chunks=100, dimensions=8, samples=2)
    assert len(result["calls_per_query"]) == 2
    assert all(row["walk_dense"] == 1 and row.get("walk_reconcile", 0) == 0 for row in result["calls_per_query"])
    assert all(row["prepare_native"] == 2 for row in result["calls_per_query"])
    assert result["temp_ddl_only_ms"]["n"] == 2
    assert result["query_dense_empty_allowlist_total_ms"]["n"] == 2
    assert "temp_ddl_ms" not in result
