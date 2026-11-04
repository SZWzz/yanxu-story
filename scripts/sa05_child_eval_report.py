#!/usr/bin/env python3
"""SA05：三类只读子任务走真实委派链的评测报告（脚本 Provider，无需真实凭据）。

用法：
    .venv/bin/python scripts/sa05_child_eval_report.py --out /tmp/sa05.json

报告绑定四类身份（夹具/验收器摘要、脚本 Provider/策略版本、harness 制品、宿主源码摘要），
每例给出产物与计数以及独立验收器的判决。真实 Provider 质量不在这里证明——脚本结果只证明
协议、产物与次数；真实模型质量要另行授权跑 canary。
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tests"))

from story_evals import child_chain  # noqa: E402
from story_evals.verifiers import VERIFIERS, verifier_digest  # noqa: E402

# 这个仪器会打印中文（判决行与身份行）：编码自己钉住，不继承语言区（见 tests/test_release_paths.py）。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

FIXTURE_OUTPUT = REPO_ROOT / "docs" / "implementation" / "fixtures" / "sa05-child-eval-report.json"


def build_report() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        results = child_chain.run_all(Path(tmp))
    cases = []
    for result in results:
        verifier = VERIFIERS[result["verifier"]]
        outcome = verifier(result)
        cases.append(
            {
                "case_id": result["case_id"],
                "fixture_digest": result["fixture_digest"],
                "verifier": result["verifier"],
                "verifier_digest": verifier_digest(result["verifier"]),
                "passed": bool(outcome.passed),
                "reasons": list(outcome.reasons),
                "evidence": dict(outcome.evidence),
                "infra_error": bool(outcome.infra_error),
                "artifacts": result,
            }
        )
    identities = child_chain.report_identities()
    return {
        "schema_version": child_chain.REPORT_SCHEMA_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "identities": identities,
        "cost": {
            "kind": "scripted-provider",
            "known": 0.0,
            "currency": "USD",
            "note": "脚本 Provider 不产生真实费用；真实成本需另跑真实 Provider。",
        },
        "cases": cases,
        "all_passed": all(case["passed"] for case in cases),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(FIXTURE_OUTPUT))
    parser.add_argument("--case", action="append", default=[])
    args = parser.parse_args(argv)

    unknown = [case for case in (args.case or []) if case not in child_chain.CHILD_CASES]
    if unknown:
        print(f"未知用例：{unknown}；可用：{sorted(child_chain.CHILD_CASES)}", file=sys.stderr)
        return 2

    if args.case:
        child_chain.CHILD_CASES = {
            case: spec for case, spec in child_chain.CHILD_CASES.items() if case in set(args.case)
        }

    report = build_report()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    for case in report["cases"]:
        verdict = "PASS" if case["passed"] else "FAIL"
        print(f"[{verdict}] {case['case_id']} ({case['verifier']})")
        for reason in case["reasons"]:
            print(f"    - {reason}")
    print(
        f"identities: harness {report['identities']['harness_version']} "
        f"{report['identities']['harness_wheel_sha256'][:12]}… | "
        f"host {report['identities']['host_source_digest'][:19]}… | "
        f"suite {report['identities']['suite_version']} policy {report['identities']['eval_policy_version']}"
    )
    print(f"report: {out}")
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
