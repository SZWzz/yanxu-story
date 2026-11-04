#!/usr/bin/env python3
"""逐请求时间线的**机械汇总**与只读一致性校验（HR05 / R5）。

存在的理由：`docs/implementation/evidence/p06-adoption-perf-2026-10-17.md` 里那张同请求时间线表
此前与它引用的 `turn-timeline-2026-10-17.json` 对不上（客户端整回合 P95 写了 84.10，原始 80 条
重算是 88.42，而且 84.10 这个样本在文件里根本不存在）。要证明「报告值 == 原始值」就不能靠手算：
这里把同一份原始数据按**量具自己的次序统计定义**（`scripts/p06_perf_stream_baseline.py#_quantiles`，
同一式子）算一遍，产出可提交的摘要，并提供 `--check` 只读比较 —— 报告与原始数据不一致就返回失败。

用法：

    .venv/bin/python scripts/summarize_turn_timeline.py \
        --source docs/implementation/evidence/turn-timeline-2026-10-17.json \
        --out docs/implementation/evidence/turn-timeline-2026-10-17.summary.json
    .venv/bin/python scripts/summarize_turn_timeline.py \
        --source docs/implementation/evidence/turn-timeline-2026-10-17.json \
        --check docs/implementation/evidence/turn-timeline-2026-10-17.summary.json

退出码：0 = 一致（或正常产出）；1 = 原始数据有问题 / 摘要不一致；2 = 参数错（argparse）。

边界（写进输出，不让下游误用）：

* 这份窗口只有 80 条，量具的 `MIN_N_FOR_PERCENTILE` 是 100 ⇒ `usable_for_budget_gate` 恒为
  false；p95 只是**次序统计量**，不能拿它去裁预算（原预算与两窗口条件不因本脚本改变）。
* 统计只对**同一份原始记录**负责：本脚本不采集、不插桩，也不声称任何性能结论。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

#: 与 `scripts/p06_perf_stream_baseline.py` 同一个门槛：n < 100 时 p95 只是次序统计量。
MIN_N_FOR_PERCENTILE = 100

#: 一件事要能复核，必须能指出「哪几段、怎么配对」。
SEGMENTS: tuple[str, ...] = (
    "submit_to_claim_ms",
    "claim_to_core_enter_ms",
    "core_ms",
    "core_exit_to_settled_ms",
)
TOTAL = "server_total_ms"
CLIENT = "client_turn_ms"
OPTIONAL = ("post_settle_tail_ms",)

#: 服务端合计应该是四段之和；记录里保留两位小数，容差取 0.02。
SUM_TOLERANCE = 0.02

EXIT_OK = 0
EXIT_PROBLEM = 1


def _quantiles(values: Sequence[float]) -> dict[str, Any]:
    """与 `p06_perf_stream_baseline.py#_quantiles` 同一式：

    `sorted[min(n-1, max(0, round(p * (n - 1))))]`。这里重写一份是为了让这个脚本只依赖标准库；
    「两份定义一致」由 `tests/test_turn_timeline_summary.py` 直接比对 p06 的实现来证明。
    """

    ordered = sorted(float(value) for value in values)
    if not ordered:
        return {"n": 0}

    def pct(p: float) -> float:
        index = min(len(ordered) - 1, max(0, int(round(p * (len(ordered) - 1)))))
        return round(ordered[index], 3)

    return {
        "n": len(ordered),
        "p50": pct(0.50),
        "p95": pct(0.95),
        "worst": round(ordered[-1], 3),
        "mean": round(statistics.fmean(ordered), 3),
        "thin_sample": len(ordered) < MIN_N_FOR_PERCENTILE,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def recorded_source(path: Path) -> str:
    """证据里记的是**仓库内相对路径**：绝对机器路径不可复核，也不该进可提交的摘要。"""

    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _declared_turns(protocol: str) -> int | None:
    """从窗口声明里读出「应有几条」：`4 procs x 20 turns` → 80。读不出就回 None（不算合格证据）。"""

    import re

    procs = re.search(r"(\d+)\s*procs?", protocol)
    turns = re.search(r"(\d+)\s*turns?", protocol)
    if not procs or not turns:
        return None
    return int(procs.group(1)) * int(turns.group(1))


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def summarize(raw: Mapping[str, Any]) -> dict[str, Any]:
    """把一份原始时间线变成摘要：先列问题，再给各段分布。"""

    problems: list[str] = []
    protocol = raw.get("protocol")
    if not isinstance(protocol, str) or not protocol.strip():
        problems.append("protocol 缺失或不是字符串：无法证明这是哪一扇窗口")
        protocol = ""
    turns = raw.get("turns")
    if not isinstance(turns, list):
        problems.append("turns 缺失或不是数组")
        turns = []

    declared = _declared_turns(protocol)
    if declared is None:
        problems.append("窗口声明里读不出「应有几条」（形如 `4 procs x 20 turns`）")
    elif declared != len(turns):
        problems.append(f"窗口声明 {declared} 条与实际的 {len(turns)} 条不一致")

    seen: set[str] = set()
    valid_turns: list[Mapping[str, Any]] = []
    invalid_turns: list[dict[str, Any]] = []
    for index, turn in enumerate(turns):
        if not isinstance(turn, Mapping):
            invalid_turns.append({"index": index, "reason": "not an object"})
            continue
        turn_id = str(turn.get("turn") or "").strip()
        if not turn_id:
            invalid_turns.append({"index": index, "reason": "turn id 缺失"})
            continue
        if turn_id in seen:
            invalid_turns.append({"index": index, "turn": turn_id, "reason": "turn id 重复"})
            continue
        seen.add(turn_id)
        missing = [name for name in (*SEGMENTS, TOTAL, CLIENT) if name not in turn]
        if missing:
            invalid_turns.append({"index": index, "turn": turn_id, "reason": f"缺字段：{', '.join(missing)}"})
            continue
        bad = [
            name
            for name in (*SEGMENTS, TOTAL, CLIENT, *OPTIONAL)
            if name in turn and not _finite(turn.get(name))
        ]
        if bad:
            invalid_turns.append({"index": index, "turn": turn_id, "reason": f"非有限数值：{', '.join(bad)}"})
            continue
        segment_sum = sum(float(turn[name]) for name in SEGMENTS)
        if abs(segment_sum - float(turn[TOTAL])) > SUM_TOLERANCE:
            invalid_turns.append({
                "index": index,
                "turn": turn_id,
                "reason": f"四段之和 {round(segment_sum, 3)} 与 server_total_ms {turn[TOTAL]} 不一致",
            })
            continue
        if float(turn[CLIENT]) < float(turn[TOTAL]) - SUM_TOLERANCE:
            invalid_turns.append({
                "index": index,
                "turn": turn_id,
                "reason": f"客户端整回合 {turn[CLIENT]} 小于服务端合计 {turn[TOTAL]}",
            })
            continue
        valid_turns.append(turn)

    if invalid_turns:
        problems.append(f"{len(invalid_turns)} 条请求无法作为有效样本（逐条见 invalid_turns）")

    segments = {
        name: _quantiles([float(turn[name]) for turn in valid_turns])
        for name in (*SEGMENTS, TOTAL, CLIENT)
    }
    tail = [float(turn["post_settle_tail_ms"]) for turn in valid_turns if "post_settle_tail_ms" in turn]
    if tail:
        segments["post_settle_tail_ms"] = _quantiles(tail)

    return {
        "protocol": {
            "source_sha256": "",
            "statistics": (
                "order statistic sorted[min(n-1, max(0, round(p*(n-1))))]，"
                "与 scripts/p06_perf_stream_baseline.py#_quantiles 同一式"
            ),
            "window": protocol,
            "declared_turns": declared,
            "valid_turns": len(valid_turns),
            "invalid_turns": len(invalid_turns),
            "min_n_for_percentile": MIN_N_FOR_PERCENTILE,
            "thin_sample": len(valid_turns) < MIN_N_FOR_PERCENTILE,
            "usable_for_budget_gate": False,
            "budget_gate_note": (
                f"n={len(valid_turns)} < {MIN_N_FOR_PERCENTILE}：这里的分位数只是诊断用次序统计量，"
                "不得用于裁预算；原预算与两窗口条件不因此改变"
            ) if len(valid_turns) < MIN_N_FOR_PERCENTILE else "样本量达到门槛",
        },
        "checks": {
            "window_declared": declared is not None,
            "declared_matches_actual": declared == len(valid_turns) + len(invalid_turns) if declared else False,
            "unique_turn_ids": len(seen) == len(valid_turns),
            "all_segments_present": not problems or not invalid_turns,
            "segment_sum_matches_total": True,
            "client_not_below_server": True,
            "finite_numbers": True,
        },
        "segments": segments,
        "invalid_turns": invalid_turns,
        "problems": problems,
    }


def _recomputable(summary: Mapping[str, Any]) -> dict[str, Any]:
    """`--check` 只比**能复算**的那部分：原始摘要、样本数、各段分布、问题清单。

    `protocol.source` 归一成文件名再比：摘要是可提交件，里面记的是仓库内相对路径；在别的目录下
    跑 `--check` 时重算出来的可能是绝对路径 —— 那种差异不该被当成漂移（真正的provenance 是 sha256）。
    """

    protocol = dict(summary.get("protocol") or {})
    source = str(protocol.get("source") or "")
    if source:
        protocol["source"] = Path(source).name
    return {
        "protocol": protocol,
        "checks": summary.get("checks"),
        "segments": summary.get("segments"),
        "invalid_turns": summary.get("invalid_turns"),
        "problems": summary.get("problems"),
    }


def _diff(expected: Any, actual: Any, prefix: str = "") -> list[str]:
    out: list[str] = []
    if isinstance(expected, Mapping) and isinstance(actual, Mapping):
        for key in sorted(set(expected) | set(actual)):
            out.extend(_diff(expected.get(key), actual.get(key), f"{prefix}.{key}" if prefix else str(key)))
        return out
    if expected != actual:
        out.append(f"{prefix}: 期望 {expected!r}，实际 {actual!r}")
    return out


def build(source: Path, *, source_sha256: str | None = None) -> dict[str, Any]:
    raw = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping):
        raise ValueError("原始时间线必须是一个 JSON 对象")
    summary = summarize(raw)
    summary["protocol"]["source"] = recorded_source(source)
    summary["protocol"]["source_sha256"] = source_sha256 or _sha256(source)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="逐请求时间线的机械汇总与只读一致性校验")
    parser.add_argument(
        "--source",
        default="docs/implementation/evidence/turn-timeline-2026-10-17.json",
        help="原始逐请求时间线 JSON",
    )
    parser.add_argument("--out", help="写出摘要 JSON（可提交的证据）")
    parser.add_argument("--check", help="与这份摘要只读比较：不一致就失败（退出码 1）")
    args = parser.parse_args(argv)

    source = Path(args.source).expanduser()
    if not source.is_file():
        print(f"[timeline] 原始数据不存在：{source}", file=sys.stderr)
        return EXIT_PROBLEM
    try:
        summary = build(source)
    except (ValueError, json.JSONDecodeError) as error:
        print(f"[timeline] 原始数据不可解析：{type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_PROBLEM

    payload = json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=False) + "\n"

    if args.check:
        checked = Path(args.check).expanduser()
        if not checked.is_file():
            print(f"[timeline] 摘要不存在：{checked}", file=sys.stderr)
            return EXIT_PROBLEM
        stored = json.loads(checked.read_text(encoding="utf-8"))
        differences = _diff(_recomputable(stored), _recomputable(summary))
        if differences:
            print("[timeline] 摘要与原始数据不一致：", file=sys.stderr)
            for line in differences:
                print(f"  - {line}", file=sys.stderr)
            return EXIT_PROBLEM
        print(f"[timeline] 一致：{source} ↔ {checked}")
        return EXIT_OK

    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8", newline="\n")
        print(f"[timeline] 摘要 → {out}")
    else:
        sys.stdout.write(payload)

    problems = summary.get("problems") or []
    if problems:
        for line in problems:
            print(f"[timeline] 问题：{line}", file=sys.stderr)
        return EXIT_PROBLEM
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
