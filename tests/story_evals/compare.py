"""版本比较：先证明「可比」，再比结果。

作者要求比较必须绑定**夹具摘要、制品哈希、策略和脚本 Provider 版本**。所以这里的顺序是：
摘要/制品/策略/验收器任一不同 → 直接判 `incomparable` 并列出被拒的理由，绝不把两次不同的问题、
不同运行时或不同策略的运行摆在一起比数字。
"""

from __future__ import annotations

from typing import Any, Mapping

COMPARISON_VERSION = 1

#: 比较记录里必须一致的字段：夹具、验收器、运行时制品、协议（脚本 Provider 与策略）。
_IDENTITY_KEYS = ("case_digest", "verifier_digest", "harness_artifact")
_PROTOCOL_KEYS = ("suite_version", "schema_version", "scripted_provider", "scripted_provider_version", "policy")


def compare_reports(baseline: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    refusals: list[str] = []
    for key in _IDENTITY_KEYS:
        if baseline.get(key) != candidate.get(key):
            refusals.append(key)
    baseline_protocol = dict(baseline.get("protocol") or {})
    candidate_protocol = dict(candidate.get("protocol") or {})
    for key in _PROTOCOL_KEYS:
        if baseline_protocol.get(key) != candidate_protocol.get(key):
            refusals.append(f"protocol.{key}")

    if refusals:
        return {
            "version": COMPARISON_VERSION,
            "case_id": baseline.get("case_id"),
            "comparable": False,
            "refused": sorted(refusals),
            "verdict": "incomparable",
            "reason": "夹具摘要、验收器、运行时制品或协议不一致 —— 这两次不能互相比较",
        }

    baseline_artifacts = dict(baseline.get("artifacts") or {})
    candidate_artifacts = dict(candidate.get("artifacts") or {})
    changed = sorted(
        key
        for key in set(baseline_artifacts) | set(candidate_artifacts)
        if baseline_artifacts.get(key) != candidate_artifacts.get(key)
    )
    baseline_passed = bool((baseline.get("verification") or {}).get("passed"))
    candidate_passed = bool((candidate.get("verification") or {}).get("passed"))
    if baseline_passed != candidate_passed:
        changed_verdict = "verdict-changed"
    elif changed:
        changed_verdict = "artifacts-changed"
    else:
        changed_verdict = "same"
    return {
        "version": COMPARISON_VERSION,
        "case_id": baseline.get("case_id"),
        "comparable": True,
        "refused": [],
        "verdict": changed_verdict,
        "changed_artifacts": changed,
        "baseline_passed": baseline_passed,
        "candidate_passed": candidate_passed,
        "changes": [
            {
                "key": key,
                "baseline": baseline_artifacts.get(key),
                "candidate": candidate_artifacts.get(key),
            }
            for key in changed
        ],
    }
