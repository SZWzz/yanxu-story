"""SA05 独立验收：只读评测报告的**产物与计数**复核（不执行待验业务）。

这份测试不调用 `AgentService`、不跑模型、不重放委派逻辑：它只读子进程产出的报告，
并把它与**冻结输入**（`tests/story_evals/child_chain.py` 的用例定义）、
**pin 住的 harness 制品**（`scripts/harness_artifact_pins.py`）和记在报告里的
**读时修订**逐项对账。脚本结果只证明协议/产物/次数，不冒充真实模型写作质量。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tests"))
from child_process import run_python_child  # noqa: E402

from story_evals import child_chain  # noqa: E402


def _harness_pins() -> dict[str, str]:
    spec = importlib.util.spec_from_file_location(
        "harness_pins_for_sa05_test", REPO_ROOT / "scripts" / "harness_artifact_pins.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return {"version": module.HARNESS_VERSION, "sha256": module.HARNESS_WHEEL_SHA256}


def _run_report(tmp_path: Path, *extra: str):
    output = tmp_path / "sa05-report.json"
    child_home = tmp_path / "home"
    child_home.mkdir(parents=True, exist_ok=True)
    result = run_python_child(
        [
            "scripts/sa05_child_eval_report.py",
            "--out",
            str(output),
            *extra,
        ],
        cwd=REPO_ROOT,
        # 不继承 PYTHONPATH：脚本要自己能找齐仓库与 tests（与 HA06 入口同一规范）。
        # 也不继承真实 HOME，避免本机全局模型配置（如 context_window）污染隔离评测。
        env={"PATH": "/usr/bin:/bin", "HOME": str(child_home)},
        timeout=1200,
    )
    return result, output


def _load(output: Path) -> dict:
    assert output.exists(), "报告没有写出来"
    return json.loads(output.read_text(encoding="utf-8"))


def test_the_report_runs_in_a_clean_child_process_and_binds_its_identities(tmp_path):
    result, output = _run_report(tmp_path)
    assert result.returncode == 0, (result.returncode, result.stdout[-2000:], result.stderr[-2000:])
    report = _load(output)

    pins = _harness_pins()
    identities = report["identities"]
    assert identities["harness_version"] == pins["version"]
    assert identities["harness_wheel_sha256"] == pins["sha256"]
    assert identities["suite"] == child_chain.SUITE_NAME
    assert identities["suite_version"] == child_chain.SUITE_VERSION
    assert identities["eval_policy_version"] == child_chain.EVAL_POLICY_VERSION
    assert identities["scripted_provider"] == child_chain.SCRIPTED_PROVIDER
    assert str(identities["host_source_digest"]).startswith("sha256:")
    # 夹具摘要与冻结定义一致（换了输入这里会红）。
    assert identities["fixture_digests"] == {
        case_id: child_chain.case_digest(case_id) for case_id in child_chain.CHILD_CASES
    }
    assert report["cost"]["known"] == 0 and report["cost"]["kind"] == "scripted-provider"


def test_each_case_verdict_matches_the_recorded_artifacts(tmp_path):
    result, output = _run_report(tmp_path)
    assert result.returncode == 0, result.stdout[-2000:]
    report = _load(output)
    assert report["all_passed"] is True
    assert {case["case_id"] for case in report["cases"]} == set(child_chain.CHILD_CASES)

    for case in report["cases"]:
        artifacts = case["artifacts"]
        assert case["passed"] is True and case["reasons"] == []
        assert case["fixture_digest"] == child_chain.case_digest(case["case_id"])
        assert case["verifier"] == child_chain.CHILD_CASES[case["case_id"]]["verifier"]
        assert case["verifier_digest"].startswith("sha256:")
        assert artifacts["status"] == "succeeded"
        # 只读：零业务操作、零待审提案、零 Story Commit。
        assert artifacts["operations"] == 0
        assert artifacts["pending_proposals"] == 0
        assert artifacts["story_commits"] == 0
        assert artifacts["children"], "没有子任务明细"
        assert int(artifacts["child_count"]) == len(artifacts["children"])

        expected = {
            str(key): str(value) for key, value in artifacts["expected_revisions"].items()
        }
        for child in artifacts["children"]:
            assert child["status"] == "succeeded"
            assert int(child["attempt_count"]) == 1
            assert child["attempt_statuses"] == ["succeeded"]
            assert float(child["request_count"]) >= 1
            assert child["sources"], "子任务没有来源"
            for ref, revision in child["version"].items():
                assert ref in expected, f"引用了没请求的资料：{ref}"
                if revision == "unknown":
                    # 这个视角没读到那一条：不是引用，也不该有版本。
                    continue
                assert expected[ref] == revision, f"引用版本不是读时修订：{ref}"
            # 长结论有界：行里只有预览；带 ref 时必须能核对摘要。
            assert len(child["findings"]) <= 8_000
            if child["truncated"]:
                assert str(child["result_ref"]).startswith("sha256:")
                assert len(str(child["result_sha256"])) == 64
        assert int(artifacts["model_requests"]) == int(
            sum(float(child["request_count"]) for child in artifacts["children"])
        )


def test_the_pov_case_keeps_two_distinct_projections(tmp_path):
    result, output = _run_report(tmp_path)
    assert result.returncode == 0, result.stdout[-2000:]
    report = _load(output)
    pov = next(case for case in report["cases"] if case["case_id"] == "child-pov-analysis")
    artifacts = pov["artifacts"]
    assert len(artifacts["children"]) == 2
    viewers = {child["viewer_entity_id"] for child in artifacts["children"]}
    assert len(viewers) == 2 and "" not in viewers
    hidden_ref = artifacts["hidden_ref"]
    saw_it = [
        child
        for child in artifacts["children"]
        if str(child["version"].get(hidden_ref) or "") not in {"", "unknown"}
    ]
    assert len(saw_it) == 1, "只有知道这件事的那个视角才该读到它"
    blind = [child for child in artifacts["children"] if child is not saw_it[0]]
    assert blind and str(blind[0]["version"].get(hidden_ref) or "") == "unknown", "另一个视角不该看到它"
    # 投影不同：一个读到、一个读到 `unknown`（不是同一份材料读两遍）。
    versions = {str(child["version"].get(hidden_ref) or "") for child in artifacts["children"]}
    assert len(versions) == 2 and "unknown" in versions, versions


def test_an_unknown_case_is_refused_with_exit_code_two_and_writes_nothing(tmp_path):
    result, output = _run_report(tmp_path, "--case", "no-such-case")
    assert result.returncode == 2, (result.returncode, result.stdout, result.stderr)
    assert "未知用例" in result.stderr
    assert not output.exists(), "被拒绝的运行仍然写了报告"

def test_two_runs_are_comparable_when_only_the_run_changes(tmp_path):
    """SA-AC15：同版本重复性比较——两趟采集的**身份**一致、逐例判决一致，才允许互为对照。

    比较器只比身份与产物口径，不把时间戳/耗时算进去（它们本来就该不同）。候选版本比较（换宿主或
    harness 制品）需要显式指定唯一实验变量，不在这里冒充。
    """

    first_result, first_path = _run_report(tmp_path / "first")
    second_result, second_path = _run_report(tmp_path / "second")
    assert first_result.returncode == 0 and second_result.returncode == 0
    first = _load(first_path)
    second = _load(second_path)

    assert first["identities"] == second["identities"], "两趟的身份不一致，不能互为对照"
    first_cases = {case["case_id"]: case for case in first["cases"]}
    second_cases = {case["case_id"]: case for case in second["cases"]}
    assert first_cases.keys() == second_cases.keys()
    for case_id, case in first_cases.items():
        other = second_cases[case_id]
        assert case["passed"] == other["passed"], case_id
        assert case["reasons"] == other["reasons"], case_id
        assert case["fixture_digest"] == other["fixture_digest"], case_id
        assert case["verifier_digest"] == other["verifier_digest"], case_id
        # 产物口径：子任务数、状态与引用集合一致（id 每次新建，因此只比形状与内容）。
        left, right = case["artifacts"], other["artifacts"]
        assert left["child_count"] == right["child_count"], case_id
        assert [child["status"] for child in left["children"]] == [
            child["status"] for child in right["children"]
        ], case_id
        # 记录 id 与修订 id 每次新建都不同（内容寻址的随机前缀），所以比**形状**而不是字面值：
        # 引用条数、每条都把「ref@rev」带进结论、以及读到的资料数一致。
        assert len(left["citations"]) == len(right["citations"]), case_id
        # POV 一例里「看不到的那一条」以 `unknown` 出现（没读到就没有版本），其余是真修订。
        assert all(
            "@" in item and (item.split("@")[1].startswith("rev_") or item.endswith("@unknown"))
            for item in left["citations"]
        ), case_id
        assert [len(child["version"]) for child in left["children"]] == [
            len(child["version"]) for child in right["children"]
        ], case_id
        assert left["operations"] == right["operations"] == 0, case_id
        assert left["pending_proposals"] == right["pending_proposals"] == 0, case_id
