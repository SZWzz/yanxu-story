"""P01 性能基线：在当前（PydanticAI）运行时上取「切换前」的对照数字。

用法：
    <interpreter> scripts/p01_perf_baseline.py [--reps 7] [--label requirements-venv]

每个样本都起一个全新子进程（冷启动），测：
    import backend.main 墙钟、其 RSS、import backend.agent_harness 墙钟、
    带 lifespan 的 TestClient 启动墙钟与 RSS、首个 GET /health 墙钟。
数据目录用 NOTES_DIR 指到 /tmp 下的一次性 vault，绝不触碰 data/.storyide/。
原始结果写 docs/implementation/fixtures/p01-perf/，文档只引用汇总。
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / "docs" / "implementation" / "fixtures" / "p01-perf"

CHILD = r"""
import json, resource, sys, time
out = {}
mode = sys.argv[1]

def rss_kib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024

if mode == "module":
    # 每个模块单独起一个冷进程：否则先 import 过的模块会让后一个测出 0.0ms（假数据）。
    target = sys.argv[2]
    base = sys.argv[3] if len(sys.argv) > 3 else ""
    if base:
        t0 = time.perf_counter()
        __import__(base)
        out["base_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        out["base_rss_kib"] = rss_kib()
    t0 = time.perf_counter()
    __import__(target)
    out["target"] = target
    out["module_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    out["module_rss_kib"] = rss_kib()

elif mode == "app":
    t0 = time.perf_counter()
    import backend.main as m
    out["import_main_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    out["rss_after_import_kib"] = rss_kib()
    t0 = time.perf_counter()
    from starlette.testclient import TestClient
    with TestClient(m.app) as client:
        out["startup_lifespan_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        out["rss_after_startup_kib"] = rss_kib()
        t1 = time.perf_counter()
        r = client.get("/health")
        out["health_ms"] = round((time.perf_counter() - t1) * 1000, 2)
        out["health_status"] = r.status_code
print(json.dumps(out))
"""

# (target, base) —— base 为 None 表示冷进程里只载这一个模块。
# 关心的不是「import backend.main 总共多慢」，而是其中多少归 PydanticAI：
# 那部分正是 P10 移除旧循环后应当省下来的。
# P10 换过一遍探针：`pydantic_ai` / `httpx` 两格量的是「被替换掉的那一段」，旧循环移除后它们
# 在生产依赖里已经不存在（干净环境 import 会失败），继续留着只会产出一行 error 冒充数据。
# 现在测的是替代品本身：core 的循环 + 宿主接线 + Provider 适配器。P01 那两份旧数字留在
# perf 基线文档 §3.5 的原始 JSON 里对照，不改写历史。
MODULE_PROBES = [
    ("fastapi", None),
    ("backend.agent_core.agent_loop", None),
    ("backend.agent_runtime.runner", None),
    ("backend.agent_harness", None),
    ("backend.main", None),
]


def load_avg() -> list[float]:
    return [round(x, 2) for x in os.getloadavg()]


def run_one(python: str, vault: Path, mode: str, extra: list[str]) -> dict:
    env = {**os.environ, "NOTES_DIR": str(vault), "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONIOENCODING": "utf-8"}
    started = time.perf_counter()
    r = subprocess.run(
        [python, "-c", CHILD, mode, *extra], cwd=str(REPO), env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    wall = (time.perf_counter() - started) * 1000
    if r.returncode != 0:
        return {"mode": mode, "extra": extra, "error": r.stderr.strip()[-400:],
                "wall_ms": round(wall, 1)}
    data = json.loads(r.stdout.strip().splitlines()[-1])
    data["wall_ms"] = round(wall, 1)
    return data


def pctl(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return round(s[i], 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=7)
    ap.add_argument("--label", default="current")
    args = ap.parse_args()

    python = sys.executable
    vault = Path(tempfile.mkdtemp(prefix=f"p01perf-{args.label}-"))
    load_before = load_avg()

    cold: dict[str, list[dict]] = {}
    app: list[dict] = []
    for rep in range(args.reps):
        for target, base in MODULE_PROBES:
            extra = [target] if base is None else [target, base]
            cold.setdefault(target, []).append(run_one(python, vault, "module", extra))
        app.append(run_one(python, vault, "app", []))
    load_after = load_avg()
    shutil.rmtree(vault, ignore_errors=True)

    failures = [s for rows in list(cold.values()) + [app] for s in rows if "error" in s]

    def agg(rows: list[dict], key: str) -> dict:
        vals = [s[key] for s in rows[1:] if key in s and isinstance(s[key], (int, float))]
        return {"p50": pctl(vals, 0.5), "max": round(max(vals), 2) if vals else None, "n": len(vals)}

    summary = {"module_import": {}, "app": {}}
    for target, rows in cold.items():
        summary["module_import"][target] = {
            "ms": agg(rows, "module_ms"),
            "rss_kib": agg(rows, "module_rss_kib"),
        }
    for key in ("import_main_ms", "startup_lifespan_ms", "health_ms",
                "rss_after_import_kib", "rss_after_startup_kib"):
        summary["app"][key] = agg(app, key)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    record = {
        "label": args.label,
        "python": platform.python_version(),
        "interpreter": python,
        "machine": f"{platform.machine()} / macOS {platform.mac_ver()[0]} / {os.cpu_count()} cores",
        "load_avg_before": load_before,
        "load_avg_after": load_after,
        "reps_requested": args.reps,
        "reps_ok_app": len([s for s in app if "error" not in s]),
        "failures": len(failures),
        "method": "每样本全新冷进程、每模块单独一进程（避免已载入模块测出 0）；丢弃首次；RSS=ru_maxrss（macOS 单位 KiB）",
        "summary": summary,
        "samples": {"module_import": cold, "app": app},
    }
    path = OUT_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.label}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")

    print(f"环境：{args.label}  python {record['python']}  {record['machine']}")
    print(f"负载 前{load_before} 后{load_after}   失败样本 {len(failures)}")
    print("\n单模块冷载入（P50 / max）：")
    for target, _ in MODULE_PROBES:
        v = summary["module_import"].get(target, {})
        ms, rss = v.get("ms", {}), v.get("rss_kib", {})
        print(f"  {target:24s} {ms.get('p50')}/{ms.get('max')} ms   RSS {rss.get('p50')} KiB")
    print("\n应用侧：")
    for key, label in (("import_main_ms", "import backend.main"),
                       ("startup_lifespan_ms", "TestClient 带 lifespan 启动"),
                       ("health_ms", "首个 GET /health"),
                       ("rss_after_import_kib", "导入后 RSS (KiB)"),
                       ("rss_after_startup_kib", "启动后 RSS (KiB)")):
        v = summary["app"][key]
        print(f"  {label:26s} {v['p50']:>8}/{v['max']:<8}")
    print(f"原始数据 → {path.relative_to(REPO)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
