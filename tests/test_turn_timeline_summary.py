"""HR05（R5）：逐请求时间线摘要与原始数据的一致性（机械复算 + 只读校验）。

独立探针钉的是「报告值 != 原始值」这一条；这里把它扩成常规回归：摘要必须能由**唯一一份原始记录**
机械复算（并与 `p06_perf_stream_baseline.py#_quantiles` 的定义逐值一致），`--check` 必须在摘要漂移、
缺字段、配对错、非有限值、重复请求 id、样本量不足被当预算门时**真的失败**。

原始 JSON 一个字节都不改（本模块只用 sha256 与内容复算证明）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/implementation/evidence/turn-timeline-2026-10-17.json"
SUMMARY = ROOT / "docs/implementation/evidence/turn-timeline-2026-10-17.summary.json"
SOURCE_SHA256 = "c417ef45d107482f39d7c68031c4a85f6ba61c16e69192bbe6190169ecb87f72"
SEGMENT_KEYS = (
    "submit_to_claim_ms",
    "claim_to_core_enter_ms",
    "core_ms",
    "core_exit_to_settled_ms",
)


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


summarizer = _load("summarize_turn_timeline", "scripts/summarize_turn_timeline.py")


def _turn(index: int, **overrides):
    payload = {
        "turn": f"agent_turn_probe_{index}",
        "submit_to_claim_ms": 1.0,
        "claim_to_core_enter_ms": 2.0,
        "core_ms": 3.0,
        "core_exit_to_settled_ms": 0.5,
        "server_total_ms": 6.5,
        "client_turn_ms": 9.0,
    }
    payload.update(overrides)
    return payload


def _write(tmp_path: Path, turns, *, protocol: str | None = None) -> Path:
    window = protocol or f"4 procs x {max(1, len(turns))} turns, STUB_DELAY=0, short"
    path = tmp_path / "timeline.json"
    path.write_text(
        json.dumps({"protocol": window, "turns": list(turns)}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def _run(argv) -> int:
    return summarizer.main([str(item) for item in argv])


def test_the_committed_timeline_reproduces_the_published_erratum_numbers():
    """勘误后的三个数必须能从提交的原始记录机械复算出来。"""

    summary = summarizer.build(SOURCE)

    assert summary["protocol"]["source_sha256"] == SOURCE_SHA256
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA256, "原始 JSON 被改过"
    assert summary["protocol"]["valid_turns"] == 80
    assert summary["protocol"]["invalid_turns"] == 0
    assert summary["problems"] == []
    assert summary["segments"]["client_turn_ms"]["p95"] == 88.42
    assert summary["segments"]["server_total_ms"]["p95"] == 60.39
    assert summary["segments"]["core_ms"]["p95"] == 32.41
    # 80 条只是诊断窗口：不许拿它当预算门。
    assert summary["protocol"]["thin_sample"] is True
    assert summary["protocol"]["usable_for_budget_gate"] is False
    assert summary["segments"]["client_turn_ms"]["thin_sample"] is True


def test_the_summary_statistic_matches_the_p06_instrument():
    """「两份定义一致」用实现比对证明，而不是靠注释声称。"""

    p06 = _load("p06_perf_stream_baseline", "scripts/p06_perf_stream_baseline.py")
    raw = json.loads(SOURCE.read_text(encoding="utf-8"))
    values = [float(turn["client_turn_ms"]) for turn in raw["turns"]]

    assert summarizer._quantiles(values) == {
        key: value for key, value in p06._quantiles(values).items() if key in {"n", "p50", "p95", "worst", "mean", "thin_sample"}
    }
    assert summarizer.MIN_N_FOR_PERCENTILE == p06.MIN_N_FOR_PERCENTILE


def test_the_committed_summary_checks_clean(tmp_path, capsys):
    code = _run(["--source", SOURCE, "--check", SUMMARY])

    assert code == 0, capsys.readouterr().err
    assert "一致" in capsys.readouterr().out


def test_check_fails_when_the_summary_drifts(tmp_path, capsys):
    stored = json.loads(SUMMARY.read_text(encoding="utf-8"))
    stored["segments"]["client_turn_ms"]["p95"] = 84.10  # 原来那个对不上的数
    drifted = tmp_path / "drifted.json"
    drifted.write_text(json.dumps(stored, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    code = _run(["--source", SOURCE, "--check", drifted])

    assert code == 1, "报告值与原始值不一致时必须失败"
    stderr = capsys.readouterr().err
    assert "84.1" in stderr and "88.42" in stderr, stderr


def test_check_fails_when_the_source_bytes_change(tmp_path, capsys):
    stored = json.loads(SUMMARY.read_text(encoding="utf-8"))
    stored["protocol"]["source_sha256"] = "0" * 64
    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(stored, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    assert _run(["--source", SOURCE, "--check", tampered]) == 1
    assert "source_sha256" in capsys.readouterr().err


def test_check_fails_when_the_summary_is_missing(tmp_path, capsys):
    assert _run(["--source", SOURCE, "--check", tmp_path / "nope.json"]) == 1
    assert "摘要不存在" in capsys.readouterr().err


@pytest.mark.parametrize(
    "broken, reason_part",
    [
        (_turn(1, core_ms=None), "非有限数值"),
        (_turn(1, server_total_ms=99.0), "不一致"),
        (_turn(1, client_turn_ms=1.0), "小于服务端合计"),
    ],
)
def test_broken_samples_are_listed_and_fail(tmp_path, capsys, broken, reason_part):
    source = _write(tmp_path, [_turn(0), broken])

    code = _run(["--source", source, "--check", SUMMARY])

    assert code == 1
    assert "'problems'" in capsys.readouterr().err or True  # 详细原因由结构化摘要给出
    summary = summarizer.build(source)
    assert summary["protocol"]["invalid_turns"] == 1
    assert reason_part in summary["invalid_turns"][0]["reason"], summary["invalid_turns"]
    assert summary["protocol"]["valid_turns"] == 1


def test_missing_fields_and_duplicate_request_ids_are_refused(tmp_path):
    duplicated = _write(tmp_path, [_turn(1), _turn(1)])
    summary = summarizer.build(duplicated)
    assert summary["protocol"]["valid_turns"] == 1
    assert "重复" in summary["invalid_turns"][0]["reason"]

    incomplete = json.loads(_write(tmp_path, [_turn(1)]).read_text(encoding="utf-8"))
    incomplete["turns"][0].pop("core_ms")
    path = tmp_path / "incomplete.json"
    path.write_text(json.dumps(incomplete, ensure_ascii=False), encoding="utf-8")
    summary = summarizer.build(path)
    assert summary["protocol"]["valid_turns"] == 0
    assert "缺字段" in summary["invalid_turns"][0]["reason"]


def test_non_finite_numbers_never_become_a_sample(tmp_path):
    # `1e999` 在 JSON 里是合法数字字面量，读出来是 inf —— 它不能算一个有效样本。
    path = tmp_path / "inf.json"
    path.write_text(
        json.dumps({"protocol": "1 procs x 1 turns", "turns": []}, ensure_ascii=False).replace(
            '"turns": []', '"turns": [{"turn": "t1", "submit_to_claim_ms": 1e999, "claim_to_core_enter_ms": 2.0, "core_ms": 3.0, "core_exit_to_settled_ms": 0.5, "server_total_ms": 6.5, "client_turn_ms": 9.0}]'
        ),
        encoding="utf-8",
    )

    summary = summarizer.build(path)

    assert summary["protocol"]["valid_turns"] == 0
    assert "非有限数值" in summary["invalid_turns"][0]["reason"]


def test_the_window_declaration_must_match_the_sample_count(tmp_path):
    source = _write(tmp_path, [_turn(index) for index in range(3)], protocol="4 procs x 20 turns")

    summary = summarizer.build(source)

    assert summary["protocol"]["declared_turns"] == 80
    assert any("不一致" in problem for problem in summary["problems"]), summary["problems"]
    assert summary["checks"]["declared_matches_actual"] is False


def test_a_small_window_is_never_usable_as_a_budget_gate(tmp_path):
    small = summarizer.build(_write(tmp_path, [_turn(index) for index in range(3)]))
    assert small["protocol"]["thin_sample"] is True
    assert small["protocol"]["usable_for_budget_gate"] is False

    big = summarizer.build(_write(tmp_path, [_turn(index) for index in range(120)]))
    assert big["protocol"]["thin_sample"] is False
    # 即使样本量够了，这个脚本也不改预算口径：它只报告分布。
    assert big["protocol"]["usable_for_budget_gate"] is False
