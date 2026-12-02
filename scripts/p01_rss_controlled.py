"""受控启动 RSS 对照（作者 2026-10-17 定）：基线与候选**交错**各 ≥3 次独立冷启动。

协议（写进输出，谁看都能复核）：

* 同机同日、同一个解释器（`.venv/bin/python`）、同一份 `requirements`；两棵树的差异只有代码本身；
* 每一次都是**全新进程**：`import backend.main` → 采样 `ru_maxrss` → 带 lifespan 起 `TestClient`
  → 再采样（时点、单位、完成条件与 `scripts/p01_perf_baseline.py` 一致，都是 KiB 的 `ru_maxrss`）；
* 每次用一个**一次性临时 vault**（`NOTES_DIR`），跑完删掉；不碰 `data/.storyide/`；
* 基线与候选**交错**执行（B,C,B,C,B,C），避免"先跑的那棵赶上机器升温"这种单侧偏差；
* 每次记录跑前/跑后 load1，以及跑期间是否发现并发构建/测试进程；**任一条件不满足就把那一次标成
  invalid 并在报告里留着**（不删不利样本），按需补跑到各 3 次有效；
* 预算仍是 97.6 MiB（= 基线 §3.5 的启动后 RSS）。**波动大就写"结论不足"**，不给一句平均了事。

用法：
    .venv/bin/python scripts/p01_rss_controlled.py \
        --baseline /tmp/baseline-3ee8f4f \
        --candidate . \
        --runs 3 --out /tmp/rss-controlled.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

#: 与 `scripts/p01_perf_baseline.py` 的 app 采样同一时点/单位（KiB，`ru_maxrss`）。
CHILD = r"""
import json, resource, sys, time
def rss_kib():
    # `ru_maxrss` 的单位是**平台相关**的：macOS 是字节，Linux 是 KiB。这里把这条规则显式写出来，
    # 不支持的平台直接拒绝 —— 不把 macOS 那一除 1024 套到 Linux 上（那会把读数缩小 1024 倍）。
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return raw // 1024
    if sys.platform.startswith("linux"):
        return raw
    raise SystemExit("unsupported platform for ru_maxrss units: " + sys.platform)
t0 = time.perf_counter()
import backend.main as module
import_json = round((time.perf_counter() - t0) * 1000, 2)
rss_import = rss_kib()
from fastapi.testclient import TestClient
t1 = time.perf_counter()
with TestClient(module.app) as client:
    startup_ms = round((time.perf_counter() - t1) * 1000, 2)
    rss_startup = rss_kib()
    health = client.get("/health")
print(json.dumps({
    "import_main_ms": import_json, "startup_lifespan_ms": startup_ms,
    "rss_after_import_kib": rss_import, "rss_after_startup_kib": rss_startup,
    "health_status": health.status_code, "main_file": module.__file__,
}))
"""

#: 预算（§3.2）：启动后 RSS ≤ 97.6 MiB。
RSS_BUDGET_KIB = 97.6 * 1024

#: 这次算"明显资源竞争"的负载门槛。注意它**不是** p06 的安静门（2.0）：RSS 不像交付延迟那样
#: 被 2 左右的负载扰动，而机器上常驻的桌面进程（浏览器、编辑器）本身就会把 load1 顶到 2 上下 ——
#: 拿 2.0 当门槛会把每一次都判无效，等于测不出东西。所以：负载**如实记录**，只有到了 3.0 这种
#: 明显争抢的程度才把那次标成 invalid。
LOAD1_CONTENTION = 3.0

#: 单次冷启动的硬上限：起不来就记 invalid，不许把整趟测量拖死。
CHILD_TIMEOUT_SECONDS = 120

#: 退出码合同（写进报告，调用方不用猜）：比较成立 / 证据不足 / 起不来。
EXIT_OK = 0
EXIT_INSUFFICIENT = 2
EXIT_ENVIRONMENT = 3

#: 只匹配"这是一条构建/测试命令"的写法，而不是"命令里有这个单词"。
_COMPETING_MARKERS = (
    " -m pytest", " pytest ", "npm run", "npm --prefix", " run test:browser",
    " vite build", " cargo build", " cargo test", " rustc ", "tsc --noEmit",
)


def _load1() -> float:
    try:
        return float(os.getloadavg()[0])
    except OSError:  # pragma: no cover - Windows
        return 0.0


def _competing_processes(repo_roots: tuple[Path, ...] = ()) -> list[str]:
    """跑期间是否有**与本仓库相关**的构建/测试进程。

    为什么要求"与本仓库相关"：机器上常驻的桌面程序（浏览器自带的 node 服务之类）也会命中
    `node` 这种名字，把它们当"并发构建"会让每一次测量都作废、永远得不出结论。判定条件收紧成
    "命令行里出现本仓库路径"，或者出现 pytest 这种只可能是测试的进程。
    """

    try:
        out = subprocess.run(
            ["ps", "-eo", "command"], capture_output=True, text=True, encoding="utf-8", errors="replace"
        ).stdout
    except OSError:  # pragma: no cover
        return []
    roots = tuple(str(root) for root in repo_roots if str(root))
    found = []
    for line in out.splitlines()[1:]:
        lowered = line.lower()
        if "p01_rss_controlled" in lowered or "ps -eo" in lowered:
            continue
        in_repo = any(root and root in line for root in roots)
        # 只认**构建/测试命令本身**（argv 里出现这些词组），不认"命令行里有个叫 node 的进程"：
        # 后者会把常驻桌面程序当并发构建，让每次测量都作废。
        is_build_or_test = any(marker in lowered for marker in _COMPETING_MARKERS)
        if is_build_or_test and (in_repo or "pytest" in lowered):
            found.append(line.strip()[:120])
    return found


def _run_once(label: str, root: Path, python: str, run_index: int) -> dict:
    vault = Path(tempfile.mkdtemp(prefix=f"rss-{label}-{run_index}-"))
    env = {
        **os.environ,
        "NOTES_DIR": str(vault),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(root),
    }
    load_before = _load1()
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            [python, "-u", "-c", CHILD], cwd=str(root), env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=CHILD_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        shutil.rmtree(vault, ignore_errors=True)
        return {
            "tree": label, "root": str(root), "run": run_index,
            "load1_before": round(load_before, 2), "load1_after": round(_load1(), 2),
            "wall_ms": round((time.perf_counter() - started) * 1000, 1),
            "valid": False, "invalid_reason": f"child timeout after {CHILD_TIMEOUT_SECONDS}s",
        }
    except OSError as error:
        shutil.rmtree(vault, ignore_errors=True)
        return {
            "tree": label, "root": str(root), "run": run_index,
            "load1_before": round(load_before, 2), "load1_after": round(_load1(), 2),
            "wall_ms": round((time.perf_counter() - started) * 1000, 1),
            "valid": False, "invalid_reason": f"child spawn failed: {type(error).__name__}: {error}",
        }
    wall = (time.perf_counter() - started) * 1000
    load_after = _load1()
    shutil.rmtree(vault, ignore_errors=True)
    record: dict = {
        "tree": label,
        "root": str(root),
        "run": run_index,
        "load1_before": round(load_before, 2),
        "load1_after": round(load_after, 2),
        "wall_ms": round(wall, 1),
    }
    if proc.returncode != 0:
        record.update({"valid": False, "invalid_reason": "child failed", "stderr": proc.stderr[-400:]})
        return record
    # 空输出 / 坏 JSON / 不是对象：都是「这一次没测出来」的显式原因，不能当有效样本（原来会直接抛异常
    # 或把空行当有效）。
    lines = (proc.stdout or "").strip().splitlines()
    if not lines:
        record.update({"valid": False, "invalid_reason": "child produced no output"})
        return record
    try:
        payload = json.loads(lines[-1])
    except ValueError:
        record.update({
            "valid": False,
            "invalid_reason": "child output is not valid JSON",
            "stdout": (proc.stdout or "")[-400:],
        })
        return record
    if not isinstance(payload, dict):
        record.update({"valid": False, "invalid_reason": "child output is not a JSON object"})
        return record
    record.update(payload)
    health = record.get("health_status")
    if int(health or 0) != 200:
        record.update({"valid": False, "invalid_reason": f"health check failed: {health!r}"})
        return record
    for key in ("rss_after_startup_kib", "rss_after_import_kib"):
        value = record.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            record.update({
                "valid": False,
                "invalid_reason": f"missing or non-numeric rss sample: {key}={value!r}",
            })
            return record
    record["valid"] = True
    load_peak = max(load_before, load_after)
    if load_peak >= LOAD1_CONTENTION:
        record.update({
            "valid": False,
            "invalid_reason": f"load1 peak {load_peak:.2f} ≥ {LOAD1_CONTENTION}（明显资源竞争）",
        })
    competing = _competing_processes((root,))
    if competing:
        record.update({
            "valid": False,
            "invalid_reason": f"concurrent build/test process: {competing[0]}",
            "competing": competing[:3],
        })
    return record


def _summary(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "min": round(min(values), 1),
        "median": round(statistics.median(values), 1),
        "max": round(max(values), 1),
        "range": round(max(values) - min(values), 1),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="controlled startup-RSS comparison (baseline vs candidate)")
    parser.add_argument("--baseline", required=True, help="另一棵树的根（例如 pre-adoption worktree）")
    parser.add_argument("--candidate", default=".", help="候选树根（默认当前仓库）")
    parser.add_argument("--runs", type=int, default=3, help="每棵树要拿到多少次**有效**运行")
    parser.add_argument("--max-attempts", type=int, default=9, help="每棵树最多尝试多少次（无效的不删，只补跑）")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.runs < 1 or args.max_attempts < 1:
        # 不合理的组合不静默抬高上限：直接报参数错（退出码 2 + usage）。
        parser.error("--runs 与 --max-attempts 必须是 >= 1 的整数")

    trees = {"baseline": Path(args.baseline).expanduser().resolve(),
             "candidate": Path(args.candidate).expanduser().resolve()}
    for label, root in trees.items():
        if not (root / "backend" / "main.py").is_file():
            print(f"[rss] {label} 树里没有 backend/main.py：{root}", file=sys.stderr)
            return EXIT_ENVIRONMENT

    records: list[dict] = []
    attempts = {"baseline": 0, "candidate": 0}
    valid = {"baseline": 0, "candidate": 0}
    # 交错：B,C,B,C,… —— 每一轮两棵树各跑一次，谁先谁后按轮次交替。
    order = ["baseline", "candidate"]
    round_index = 0
    while True:
        # **有界退出**：只有还有一棵树「既没够有效次数、又没耗尽尝试」时才继续；两侧都不行时立刻
        # 汇总（原来用 `max(attempts) < max_attempts * 2` 判外层，任一侧耗尽后就不再增计数，永远空转）。
        pending = [
            label for label in trees
            if valid[label] < args.runs and attempts[label] < args.max_attempts
        ]
        if not pending:
            break
        sampled = 0
        for label in (order if round_index % 2 == 0 else list(reversed(order))):
            if label not in pending:
                continue
            attempts[label] += 1
            record = _run_once(label, trees[label], args.python, attempts[label])
            records.append(record)
            sampled += 1
            if record["valid"]:
                valid[label] += 1
            flag = "ok " if record["valid"] else "INVALID"
            print(f"[rss] round {round_index + 1} {label:<9} {flag} "
                  f"rss_startup={record.get('rss_after_startup_kib')} KiB "
                  f"load={record.get('load1_before')}/{record.get('load1_after')}"
                  + ("" if record["valid"] else f"  ({record.get('invalid_reason')})"))
        round_index += 1
        if sampled == 0:  # 保险：不可能发生，但宁可写不足也不要空转
            break

    def tree_values(label: str, key: str) -> list[float]:
        return [r[key] for r in records if r["tree"] == label and r["valid"] and key in r]

    startup = {label: _summary(tree_values(label, "rss_after_startup_kib")) for label in trees}
    imported = {label: _summary(tree_values(label, "rss_after_import_kib")) for label in trees}
    delta = None
    if startup["baseline"]["n"] and startup["candidate"]["n"]:
        delta = {
            "median_kib": round(startup["candidate"]["median"] - startup["baseline"]["median"], 1),
            "max_vs_max_kib": round(startup["candidate"]["max"] - startup["baseline"]["max"], 1),
        }
    report = {
        "protocol": {
            "sampling": "ru_maxrss (KiB) after import backend.main, and after TestClient startup",
            "interleaved": True,
            "runs_requested_per_tree": args.runs,
            "invalid_marked_not_deleted": True,
            "load1_contention_threshold": LOAD1_CONTENTION,
            "load1_is_recorded_per_run": True,
            "rss_budget_kib": round(RSS_BUDGET_KIB, 1),
            "rss_unit": "KiB（ru_maxrss 由子进程按平台归一：macOS 字节 //1024、Linux 原值；其他平台拒绝）",
            "exit_code_contract": {
                "compared": EXIT_OK, "insufficient": EXIT_INSUFFICIENT, "environment": EXIT_ENVIRONMENT,
            },
            "vault": "每棵树每次一个一次性临时 vault，跑完删除；未触碰 data/.storyide/",
        },
        "python": args.python,
        "trees": {label: str(root) for label, root in trees.items()},
        "attempts": attempts,
        "valid_runs": valid,
        "rss_after_startup_kib": startup,
        "rss_after_import_kib": imported,
        "delta": delta,
        "records": records,
        "verdict": _verdict(startup, delta, valid, args.runs),
    }
    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: report[k] for k in ("attempts", "valid_runs", "rss_after_startup_kib", "delta", "verdict")},
                     ensure_ascii=False, indent=1))
    print(f"[rss] 原始记录 → {out}")
    # status ↔ 退出码合同：比较成立 = 0；证据不足 = 2（约定的非零）；起不来 = 3（环境）。
    return EXIT_INSUFFICIENT if report["verdict"]["status"] == "insufficient" else EXIT_OK


def _verdict(startup: dict, delta: dict | None, valid: dict, requested: int) -> dict:
    """**先判证据够不够，再判超没超预算** —— 不给"平均一下就好了"。"""

    if any(valid[label] < requested for label in valid):
        return {"status": "insufficient",
                "reason": f"有效运行不足（需要每棵树 {requested} 次）：{valid}"}
    if not delta:
        return {"status": "insufficient", "reason": "缺一侧数据"}
    spreads = {label: startup[label]["range"] for label in startup}
    worst_spread = max(spreads.values())
    over_budget = {
        label: round(startup[label]["median"] - RSS_BUDGET_KIB, 1) for label in startup
    }
    # 两棵树各自的极差之比跨过 0 时，"谁更高"这件事本身就是噪声。
    if worst_spread > 8 * 1024 and abs(delta["median_kib"]) < worst_spread:
        return {"status": "insufficient",
                "reason": f"波动过大（极差最大 {worst_spread:.0f} KiB ≥ 8 MiB，而中位数差只有 "
                          f"{delta['median_kib']:.0f} KiB）",
                "spreads": spreads, "median_over_budget_kib": over_budget}
    return {
        "status": "candidate_higher" if delta["median_kib"] > 0 else "candidate_lower",
        "median_delta_kib": delta["median_kib"],
        "budget_kib": round(RSS_BUDGET_KIB, 1),
        "candidate_median_over_budget_kib": over_budget["candidate"],
        "baseline_median_over_budget_kib": over_budget["baseline"],
        "spreads": spreads,
    }


if __name__ == "__main__":
    raise SystemExit(main())
