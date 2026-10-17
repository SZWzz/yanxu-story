"""把 `npm --prefix frontend run test:browser` 的原始输出折成一页可比的证据。

为什么要有这一步：浏览器门的结论是"184 passed / 34 failed / 2 did not run，且失败集合与上次逐条相同"。
"逐条相同"如果靠人眼比 34 个 `spec:line:col`，迟早会看漏；这里把它折成
**失败集合摘要**（排序后 `spec:line:col` 的 sha256）与计数，两次运行摘要相同就是同一组失败。

用法：
    npm --prefix frontend run test:browser > /tmp/gate.log 2>&1
    .venv/bin/python scripts/browser_gate_summary.py /tmp/gate.log \
        --note "后端改动之后复跑" --out docs/implementation/evidence/browser-gate-<date>.txt
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):  # 输出含中文与 ✘：Windows 中文区默认 GBK
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ANSI = re.compile(r"\x1b\[[0-9;]*m")
CASE = re.compile(r"^\s*✘\s+(\d+)\s+(\S+\.spec\.ts):(\d+):(\d+)\s+(.*)$")
COUNTS = {
    "failed": re.compile(r"^\s*(\d+) failed"),
    "did_not_run": re.compile(r"^\s*(\d+) did not run"),
    "passed": re.compile(r"^\s*(\d+) passed \(([^)]+)\)"),
}


def summarize(text: str) -> dict:
    plain = ANSI.sub("", text)
    counts: dict[str, object] = {}
    for line in plain.splitlines():
        for key, pattern in COUNTS.items():
            match = pattern.match(line)
            if match:
                counts[key] = match.group(1) if key != "passed" else f"{match.group(1)} passed ({match.group(2)})"
    cases = []
    for line in plain.splitlines():
        match = CASE.match(line)
        if match:
            index, spec, line_no, col, title = match.groups()
            cases.append({"index": int(index), "ref": f"{spec}:{line_no}:{col}", "title": title.strip()})
    digest = hashlib.sha256("\n".join(sorted(case["ref"] for case in cases)).encode("utf-8")).hexdigest()
    return {"counts": counts, "cases": cases, "digest": digest}


def render(report: dict, *, note: str, source: str) -> str:
    counts = report["counts"]
    lines = [
        f"# 浏览器门当次完整统计（{note}）",
        f"  来源：{source}",
        f"  {counts.get('failed', '?')} failed",
        f"  {counts.get('did_not_run', '?')} did not run",
        f"  {counts.get('passed', '?')}",
        "",
        f"失败集合摘要（排序后 spec:line:col 的 sha256）：{report['digest']}",
        "同两趟的摘要相同 = 同一组失败；摘要不同才需要逐条看下面的名单。",
        "",
        "## 失败用例（按名字）",
    ]
    lines.extend(f"  ✘ {case['index']:>4} {case['ref']} › {case['title']}" for case in report["cases"])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="browser gate log -> comparable summary")
    parser.add_argument("log")
    parser.add_argument("--note", default="npm --prefix frontend run test:browser")
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    source = Path(args.log)
    report = summarize(source.read_text(encoding="utf-8", errors="replace"))
    if not report["cases"]:
        print(f"[browser-summary] 没解析到任何失败用例：{source} 是不是没有失败，或日志被截断了？", file=sys.stderr)
        return 2
    output = render(report, note=args.note, source=str(source))
    if args.out:
        Path(args.out).write_text(output, encoding="utf-8", newline="\n")
        print(f"[browser-summary] {len(report['cases'])} 条失败，摘要 {report['digest'][:16]}… → {args.out}")
    else:
        print(output, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
