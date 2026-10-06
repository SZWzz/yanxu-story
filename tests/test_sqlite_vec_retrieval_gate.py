"""`scripts/sqlite_vec_retrieval_gate.py` 的契约：量具自己先要被量。

SV00 要冻结「改造前真实检索路径」的基线，SV09 要拿同一把尺子判 native 目标预算。
两次比较只有在**夹具、采样口径、走的入口**都一样时才成立，所以这些用例钉的是：

- 合成夹具按固定布局生成（片段数/每篇片段数/分片参数），且**离开临时目录就拒建**；
- 报告的既有 shape、真实 public 入口（`ensure_rag_index`/`_dense_search`/`retrieve_story_context`）
  确实被调用，而不是在量具里另写一遍核函数；
- baseline 不发布任何预算判定，也不假装碰过 live vault；
- 报告经过净化（不含绝对路径）、源码 digest 逐字节取自磁盘；
- 非零退出：size 非法、gate 模式缺 native、gate 尚未实现（SV09 前）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from child_process import run_python_child

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "sqlite_vec_retrieval_gate.py"
RAG_SOURCE = REPO / "backend" / "story_rag.py"


def _load_gate():
    spec = importlib.util.spec_from_file_location("sqlite_vec_retrieval_gate", SCRIPT)
    assert spec and spec.loader, f"missing instrument: {SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["sqlite_vec_retrieval_gate"] = module
    spec.loader.exec_module(module)
    return module


def _run(args: list[str], env: dict[str, str] | None = None) -> tuple[int, str]:
    done = run_python_child([str(SCRIPT), *args], extra_env=env)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


gate = _load_gate()


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    """跑一趟最小 baseline（100 片段 / 8 维 / 3 采样），报告给同族用例共用。"""

    root = tmp_path_factory.mktemp("gate-baseline")
    out = root / "baseline.json"
    code, output = _run([
        "--mode", "baseline", "--sizes", "100", "--dimensions", "8",
        "--samples", "3", "--warmups", "1", "--out", str(out),
    ])
    assert code == 0, output
    assert out.is_file(), output
    text = out.read_text(encoding="utf-8")
    return {"report": json.loads(text), "text": text, "out": out}


def test_the_synthetic_fixture_is_deterministic_and_declares_its_layout(tmp_path):
    """夹具必须能对同一 (chunks) 复现，并且真的按声明的 10 片段/篇被产品分片器读出来。"""

    gate = _load_gate()
    first = tmp_path / "a"
    second = tmp_path / "b"
    one = gate.build_notes_fixture(first, chunks=100)
    two = gate.build_notes_fixture(second, chunks=100)

    assert gate.CHUNKS_PER_DOCUMENT == 10
    assert gate.CHUNK_SIZE == 1200 and gate.CHUNK_OVERLAP == 120
    assert one["chunks"] == 100 and one["documents"] == 10 and one["files"] == 10
    assert one["bytes"] == two["bytes"]
    assert one["content_sha256"] == two["content_sha256"], "同一布局两次生成必须字节一致"

    from backend.story_rag import _note_chunks

    chunks = _note_chunks(first)
    assert len(chunks) == 100, "夹具的声明片段数必须等于产品分片器读出来的数"
    assert {item["path"] for item in chunks} == {f"notes/doc-{index:04d}.md" for index in range(10)}
    assert {item["chunk_index"] for item in chunks} == set(range(10))


def test_the_fixture_refuses_to_build_outside_a_temporary_root(tmp_path):
    """量具只能建临时夹具：把 live vault 当夹具根必须当场拒绝，而不是照着写进去。"""

    gate = _load_gate()
    forbidden = REPO / ".scratch" / "sqlite-vec-gate-must-not-exist"
    with pytest.raises(ValueError, match="temporary"):
        gate.build_notes_fixture(forbidden, chunks=100)
    assert not forbidden.exists(), "拒绝必须发生在建目录之前"


def test_baseline_reports_the_shape_and_the_real_entrypoints_it_drove(baseline):
    report = baseline["report"]
    assert report["kind"] == "storyide-sqlite-vec-retrieval-gate-v1"
    assert report["mode"] == "baseline"
    conditions = report["conditions"]
    assert conditions["entrypoints"] == [
        "backend.story_rag._dense_search",
        "backend.story_rag.ensure_rag_index",
        "backend.story_rag.retrieve_story_context",
    ], "基线必须走真实 public 入口，不能在量具里重写核函数"
    assert conditions["embedding"] == "controlled-stub"
    assert conditions["fixture_root_kind"] == "temporary"
    assert conditions["live_vault_touched"] is False
    assert conditions["warmups"] == 1 and conditions["samples"] == 3
    assert conditions["chunks_per_document"] == 10 and conditions["top_documents"] == 10

    assert report["environment"]["python"].startswith("3.")
    assert report["environment"]["sqlite"]
    assert report["environment"]["backend_policy"] in {"auto", "python"}

    assert len(report["cases"]) == 1
    case = report["cases"][0]
    assert case["chunks"] == 100 and case["dimensions"] == 8 and case["documents"] == 10
    assert case["cold_index_chunks"] == 100 and case["cold_index_provider"] == "builtin-local"
    assert case["cold_index_ms"] > 0
    assert case["dense_trace_status"] == "succeeded"
    assert case["context_provider_status"] == "offline"
    assert case["dense_result_documents"] == 10 and case["context_result_documents"] == 10
    for key in ("dense_ms", "context_ms"):
        stats = case[key]
        assert stats["n"] == 3, (key, stats)
        assert stats["median"] > 0 and stats["p95"] > 0
        assert stats["min"] <= stats["median"] <= stats["max"]
        assert stats["thin_sample"] is False, "样本数达到采样口径时不许标成薄弱样本"


def test_baseline_publishes_no_budget_verdict_and_no_live_vault_claim(baseline):
    report = baseline["report"]
    assert report["verdict"] == "baseline-only", "改造前的基线不是任何预算的通过结论"
    assert "budget" not in report and "budget_check" not in report
    assert report["native"]["status"] in {"ready", "unavailable"}


def test_the_report_is_sanitized_and_never_names_a_machine_path(baseline):
    text = baseline["text"]
    assert str(baseline["out"].parent) not in text
    assert not re.search(r"[A-Za-z]:[\\/]", text), "报告里不许出现盘符绝对路径"
    assert not re.search(r"/(?:home|Users|tmp)/", text), "报告里不许出现 POSIX 绝对路径"
    report = baseline["report"]
    assert report["sources"], "源码 digest 必须随报告留下"


def test_the_instrument_refuses_to_publish_a_report_naming_a_machine_path():
    """净化是拒发，不是擦掉：擦掉之后报告看着干净，但没人知道刚才漏过一次。"""

    gate = _load_gate()
    with pytest.raises(ValueError, match="machine path"):
        gate.sanitize({"case": {"fixture": "C:\\Users\\someone\\vault\\notes"}})
    with pytest.raises(ValueError, match="machine path"):
        gate.sanitize({"note": "/home/someone/vault/notes/a.md"})
    kept = gate.sanitize({"note": "notes/doc-0001.md", "key": None})
    assert kept["note"] == "notes/doc-0001.md"


def test_the_controlled_vector_is_deterministic_and_normalized():
    """stub 必须对同一文本复现、对不同文本分开，而且是单位长度 —— 否则基线不可比。"""

    gate = _load_gate()
    first = gate.controlled_vector("山林与古树", 16)
    again = gate.controlled_vector("山林与古树", 16)
    other = gate.controlled_vector("星舰与坐标", 16)
    assert first == again and first != other
    assert len(first) == 16
    assert pytest.approx(sum(value * value for value in first) ** 0.5, rel=1e-9) == 1.0


def test_source_digests_are_measured_byte_for_byte_from_disk(baseline):
    report = baseline["report"]
    assert set(report["sources"]) == {
        "backend/story_rag.py",
        "scripts/sqlite_vec_retrieval_gate.py",
    }
    assert report["sources"]["backend/story_rag.py"] == hashlib.sha256(RAG_SOURCE.read_bytes()).hexdigest()
    assert report["sources"]["scripts/sqlite_vec_retrieval_gate.py"] == hashlib.sha256(SCRIPT.read_bytes()).hexdigest()


def test_an_illegal_size_is_rejected_before_any_measurement(tmp_path):
    code, output = _run(["--mode", "baseline", "--sizes", "101", "--out", str(tmp_path / "x.json")])
    assert code != 0, output
    assert not (tmp_path / "x.json").exists(), "参数非法时不许留下半份报告"


def test_gate_mode_refuses_a_forced_fallback_instead_of_calling_it_native(tmp_path):
    """`STORYIDE_RAG_BACKEND=python` 下的回退不是 native：gate 不许绿。"""

    out = tmp_path / "gate.json"
    code, output = _run([
        "--mode", "gate", "--sizes", "100", "--dimensions", "8",
        "--samples", "2", "--warmups", "1", "--out", str(out),
    ], env={"STORYIDE_RAG_BACKEND": "python"})
    assert code != 0, output
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["verdict"] == "native-unavailable"
    assert report["gate"]["reason"] == "policy-python"


def _gate_case(**over):
    case = {
        "chunks": 5000, "dimensions": 384, "dense_backend": "sqlite-vec", "dense_backend_reason": None,
        "generation_id": "gen-1", "space_id": "space-1", "warm_text_reads": 2, "warm_updated_chunks": 0,
        "dense_ms": {"n": 30, "median": 20.0, "p95": 25.0, "min": 18.0, "max": 30.0, "thin_sample": False},
    }
    case.update(over)
    return case


def _gate_report(cases=None, correctness=None):
    flags = {flag: True for flag in gate.CORRECTNESS_FLAGS}
    flags.update(correctness or {})
    return {
        "kind": gate.REPORT_KIND, "mode": "gate",
        "cases": [_gate_case()] if cases is None else cases,
        "correctness": flags,
    }


def _gate_baseline(median: float = 200.0):
    return {"cases": [{"chunks": 5000, "dimensions": 384, "dense_ms": {"median": median}}]}


def test_the_gate_passes_a_native_case_inside_budget_and_fast_enough():
    verdict = gate.gate_verdict(_gate_report(), _gate_baseline())
    assert verdict["status"] == "passed", verdict
    assert verdict["baseline_compared"] is True


def test_a_fallback_or_a_missing_identity_cannot_pass_the_gate():
    fallback = gate.gate_verdict(_gate_report([_gate_case(dense_backend="python", dense_backend_reason="import-ModuleNotFoundError")]), None)
    assert any(item["code"] == "backend_not_native" for item in fallback["violations"]), fallback
    anonymous = gate.gate_verdict(_gate_report([_gate_case(generation_id=None, space_id=None)]), None)
    assert sum(1 for item in anonymous["violations"] if item["code"] == "identity_missing") == 1, anonymous


def test_the_published_p95_budget_and_the_five_times_target_are_enforced():
    slow = _gate_case(dense_ms={"n": 30, "median": 60.0, "p95": 61.0, "min": 59.0, "max": 62.0, "thin_sample": False})
    verdict = gate.gate_verdict(_gate_report([slow]), _gate_baseline(median=200.0))
    codes = [item["code"] for item in verdict["violations"]]
    assert "p95_over_budget" in codes, verdict
    assert "speedup_below_target" in codes, verdict
    # 5k 以上才比倍数：1k 那一档不因为“快得不够多”被判失败。
    small = _gate_case(chunks=1000, dense_ms={"n": 30, "median": 40.0, "p95": 45.0, "min": 39.0, "max": 46.0, "thin_sample": False})
    small_verdict = gate.gate_verdict(_gate_report([small]), {"cases": [{"chunks": 1000, "dimensions": 384, "dense_ms": {"median": 50.0}}]})
    assert [item["code"] for item in small_verdict["violations"]] == [], small_verdict


def test_a_warm_query_that_re_reads_unchanged_text_or_re_embeds_cannot_pass():
    verdict = gate.gate_verdict(
        _gate_report([_gate_case(warm_text_reads=gate.WARM_TEXT_READ_LIMIT + 1, warm_updated_chunks=3)]), None
    )
    codes = [item["code"] for item in verdict["violations"]]
    assert "warm_full_text_read" in codes and "warm_reembedded" in codes, verdict


def test_every_correctness_flag_is_required():
    verdict = gate.gate_verdict(_gate_report(correctness={"projects_isolated": False, "excluded_highest_filtered": None}), None)
    codes = [item["code"] for item in verdict["violations"]]
    assert "correctness_projects_isolated" in codes
    assert "correctness_excluded_highest_filtered" in codes


def test_the_correctness_probe_drives_the_real_product_path(tmp_path):
    """探针必须真跑 _dense_search：用假 backend 标签也过不了 correctness 这一组。"""

    results = gate.run_correctness_probe()
    assert set(results) == set(gate.CORRECTNESS_FLAGS), results
    assert all(value is True for value in results.values()), results
    source = SCRIPT.read_text(encoding="utf-8")
    assert "ensure_rag_index" in source and "_dense_search" in source
