#!/usr/bin/env python3
"""跑故事台评测（HA06 / 计划 §11）并写出可核对的报告。

三个冻结夹具、各自的独立验收器、以及「同批两次运行能不能比」的比较记录，一起写进一份 JSON：
夹具摘要、验收器摘要、harness 制品版本与 sha256、评测策略、脚本 Provider 版本、每例的产物与
耗时。**脚本 Provider 没有真实模型成本**，所以成本一栏写 known=0 并说明原因 —— 不编造估算。

```bash
.venv/bin/python scripts/ha06_story_eval_report.py                     # → build/story-evals/report.json
.venv/bin/python scripts/ha06_story_eval_report.py --out /tmp/report.json
.venv/bin/python scripts/ha06_story_eval_report.py --case story-citation
```

退出码：0 全部夹具通过自己的验收器；1 至少一个夹具没通过（报告里写明理由）；2 环境/导入失败。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

# 输出含中文与非 ASCII 符号：Windows 中文语言区的 stdout 默认是 GBK，一个「↔」就能让仪器
# 在打印自己那条判据时崩掉。编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[1]
DEFAULT_OUT = REPO / "build" / "story-evals" / "report.json"
TESTS_DIR = REPO / "tests"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="report path")
    parser.add_argument("--case", default="", help="run only this case id")
    args = parser.parse_args(argv)

    if str(TESTS_DIR) not in sys.path:
        sys.path.insert(0, str(TESTS_DIR))
    # 仓库根也要进 `sys.path`：文档里那条命令是 `python scripts/ha06_story_eval_report.py`，不带
    # `PYTHONPATH`。这是本仓库脚本的既有规范（`scripts/ha04_dry_run_report.py`、
    # `scripts/ha05_child_resume_probe.py` 同样先插 `REPO`）—— 不插的话独立子进程会
    # `No module named 'backend'`，而那正是文档入口失效的形状（HR06 §8.2）。
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    try:
        from story_evals import STORY_CASES, run_case, story_case_set_digest
        from story_evals.compare import COMPARISON_VERSION, compare_reports
    except Exception as exc:  # pragma: no cover - 环境阻塞要说清楚
        print(f"环境阻塞：无法导入故事台评测协议（{type(exc).__name__}: {exc}）", file=sys.stderr)
        return 2

    wanted = [case for case in STORY_CASES if not args.case or case.case_id == args.case]
    if not wanted:
        print(f"没有叫 {args.case!r} 的夹具；可用的：{[c.case_id for c in STORY_CASES]}", file=sys.stderr)
        return 2

    reports: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="ha06-story-eval-") as work:
        root = Path(work)
        for case in wanted:
            started = time.monotonic()
            report = run_case(case.case_id, root / case.case_id)
            report["elapsed_seconds"] = round(time.monotonic() - started, 3)
            reports.append(report)
            verdict = "PASS" if report["verification"]["passed"] else "FAIL"
            print(f"  {verdict}  {case.case_id}: {report['verification']['reasons'] or '独立验收通过'}")

    comparisons = [
        {
            "pair": [report["case_id"], report["case_id"]],
            "record": compare_reports(report, report),
        }
        for report in reports
    ]
    payload = {
        "suite": reports[0]["protocol"]["suite"] if reports else "",
        "suite_version": reports[0]["protocol"]["suite_version"] if reports else "",
        "case_set_digest": story_case_set_digest(),
        "comparison_version": COMPARISON_VERSION,
        "harness_artifact": reports[0]["harness_artifact"] if reports else {},
        "protocol": reports[0]["protocol"] if reports else {},
        "cost": {
            "known": 0,
            "currency": None,
            "note": "scripted provider: 不调用任何真实 Provider，没有模型成本；真实写作质量仍未验证",
        },
        "reports": reports,
        "comparisons": comparisons,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    failed = [report["case_id"] for report in reports if not report["verification"]["passed"]]
    print(f"报告：{out}")
    print(f"通过 {len(reports) - len(failed)} / {len(reports)}；未通过：{failed or '无'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
