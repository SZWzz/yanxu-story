"""故事台评测协议本身的门：夹具摘要、独立验收器、版本比较（HA06 / 计划 §11）。

这一层不验「模型写得好不好」（真实模型质量仍未验证），它验的是**协议与产物**：
夹具摘要稳定且对改动敏感；脚本流下的三次任务由独立验收器按真实产物判过；比较记录绑定
夹具摘要、验收器摘要、制品哈希、评测策略与脚本 Provider 版本，任何一项不同就拒绝比较。
"""

from __future__ import annotations

import copy

import pytest

from story_evals import (
    COMPARISON_VERSION,
    STORY_CASES,
    case_by_id,
    compare_reports,
    harness_artifact,
    run_case,
    story_case_digest,
    story_case_set_digest,
    verifier_digest,
)
from story_evals import cases as story_cases


def test_every_story_fixture_digest_is_stable_and_changes_with_the_fixture():
    first = story_case_set_digest()
    assert first == story_case_set_digest(), "同一批夹具两次摘要不同，比较器就无法判定可比性"
    for case in STORY_CASES:
        assert story_case_digest(case).startswith("sha256:")
        assert verifier_digest(case.verifier).startswith("sha256:")

    mutated = {name: fixture for name, fixture in story_cases.STORY_FIXTURES.items()}
    original = mutated["story-citation"]
    mutated["story-citation"] = story_cases.StoryFixture(
        name=original.name,
        version=original.version,
        entities=original.entities,
        script={**dict(original.script), "answer": "换一句答案。"},
    )
    previous = story_cases.STORY_FIXTURES
    try:
        story_cases.STORY_FIXTURES = mutated  # type: ignore[assignment]
        assert story_case_set_digest() != first, "换了夹具载荷，整批摘要必须跟着变"
    finally:
        story_cases.STORY_FIXTURES = previous  # type: ignore[assignment]


@pytest.mark.parametrize("case_id", [case.case_id for case in STORY_CASES])
def test_a_story_case_passes_its_own_verifier(case_id, tmp_path):
    report = run_case(case_id, tmp_path)
    verification = report["verification"]
    assert verification["infra_error"] is False, verification
    assert verification["passed"] is True, f"{case_id} 没通过独立验收：{verification['reasons']}"


def test_every_report_binds_fixture_digest_artifact_policy_and_provider(tmp_path):
    report = run_case("story-citation", tmp_path)
    pins = harness_artifact()
    assert report["harness_artifact"] == pins, "报告没有绑定运行时制品（版本 + sha256）"
    assert report["protocol"]["scripted_provider_version"], "没有绑定脚本 Provider 版本"
    assert report["protocol"]["policy"], "没有绑定评测策略"
    assert report["case_digest"] == story_case_digest(case_by_id("story-citation"))
    assert report["verifier_digest"] == verifier_digest("readonly-citation")


def test_the_read_only_case_is_count_stable_across_runs(tmp_path):
    """计数类产物必须可重复：这是「版本比较」能成立的前提（正文里带随机 id 的字段不参与）。"""

    stable_keys = (
        "status",
        "tool_result_count",
        "model_requests",
        "story_commits",
        "operations",
        "pending_proposals",
    )
    first = run_case("story-citation", tmp_path / "run-1")
    second = run_case("story-citation", tmp_path / "run-2")
    assert {key: first["artifacts"][key] for key in stable_keys} == {
        key: second["artifacts"][key] for key in stable_keys
    }


def test_comparison_refuses_anything_it_cannot_compare(tmp_path):
    report = run_case("story-citation", tmp_path)

    same = compare_reports(report, copy.deepcopy(report))
    assert same["version"] == COMPARISON_VERSION
    assert same["comparable"] is True and same["verdict"] == "same"

    other_fixture = copy.deepcopy(report)
    other_fixture["case_digest"] = "sha256:" + "0" * 64
    refused = compare_reports(report, other_fixture)
    assert refused["comparable"] is False and "case_digest" in refused["refused"]

    other_artifact = copy.deepcopy(report)
    other_artifact["harness_artifact"] = {"version": "0.0.0", "sha256": "0" * 64}
    refused = compare_reports(report, other_artifact)
    assert refused["comparable"] is False and "harness_artifact" in refused["refused"]

    other_policy = copy.deepcopy(report)
    other_policy["protocol"]["policy"] = "another-policy/9"
    refused = compare_reports(report, other_policy)
    assert refused["comparable"] is False and "protocol.policy" in refused["refused"]

    other_provider = copy.deepcopy(report)
    other_provider["protocol"]["scripted_provider_version"] = "2"
    refused = compare_reports(report, other_provider)
    assert refused["comparable"] is False and "protocol.scripted_provider_version" in refused["refused"]

    other_verifier = copy.deepcopy(report)
    other_verifier["verifier_digest"] = "sha256:" + "1" * 64
    refused = compare_reports(report, other_verifier)
    assert refused["comparable"] is False and "verifier_digest" in refused["refused"]

    changed = copy.deepcopy(report)
    changed["artifacts"]["operations"] = ["applied"]
    different = compare_reports(report, changed)
    assert different["comparable"] is True and different["verdict"] == "artifacts-changed"
    assert [item["key"] for item in different["changes"]] == ["operations"]
