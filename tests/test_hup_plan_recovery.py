"""HUP-07（AC15–16）：真实进程退出后的生产恢复门。

窗口由子进程里的**真实**执行产生：第一步的 run 快照提交后、Task 结算前 `os._exit(9)`。
恢复进程重新打开同一个 vault，从生产入口（`run_plan` → `recover`）收敛：
沿用原 Task/Run/binding，不重复调用 Provider，产物与验收补齐。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from child_process import REPO_ROOT, run_python_child  # noqa: E402

SCRIPT = REPO_ROOT / "tests" / "hup_plan_fault_script.py"


def _run(mode: str, vault: Path, calls: Path):
    return run_python_child(
        [
            str(SCRIPT),
            "--vault",
            str(vault),
            "--calls",
            str(calls),
            "--mode",
            mode,
        ],
        timeout=180,
    )


def test_run_committed_before_task_settlement_recovers_without_a_second_provider_call(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    calls = tmp_path / "calls.log"

    crashed = _run("run_commit_before_settle", vault, calls)
    assert crashed.returncode == 9, crashed.stdout + crashed.stderr
    assert calls.read_text(encoding="utf-8").count("call") == 1

    recovered = _run("recover", vault, calls)
    assert recovered.returncode == 0, recovered.stdout + recovered.stderr
    payload = json.loads(recovered.stdout.strip().splitlines()[-1])
    assert [item["step_id"] for item in payload["outcomes"]] == ["gather"]
    assert payload["outcomes"][0]["acceptance"] == "accepted", payload
    assert payload["plan_status"] == "completed", payload
    assert payload["bindings"] == ["accepted"], payload
    assert payload["artifacts"], "恢复后作者必须能读到产物，而不是只有摘要"
    # 关键：恢复没有第二次 Provider 调用。
    assert payload["calls"] == 1, payload

    again = _run("recover", vault, calls)
    assert again.returncode == 0, again.stdout + again.stderr
    second = json.loads(again.stdout.strip().splitlines()[-1])
    assert second["outcomes"] == [], "已完成/已验收的计划不能再执行一次"
    assert second["calls"] == 1


def test_a_settled_b_unknown_c_unstarted_stays_that_way_after_recovery(tmp_path: Path) -> None:
    """AC34：A 已结算、B 结果未知、C 未开始；A/B 不重发，C 不放行。"""

    vault = tmp_path / "vault"
    vault.mkdir()
    calls = tmp_path / "calls.log"

    crashed = _run("abc_unknown", vault, calls)
    assert crashed.returncode == 9, crashed.stdout + crashed.stderr
    # A 一次 + B 一次（B 已真实调用，但 run 没提交）。
    assert calls.read_text(encoding="utf-8").count("call") == 2

    recovered = _run("recover_abc", vault, calls)
    assert recovered.returncode == 0, recovered.stdout + recovered.stderr
    payload = json.loads(recovered.stdout.strip().splitlines()[-1])
    assert payload["bindings"].get("gather") == "accepted", payload
    assert payload["bindings"].get("outline") != "accepted", payload
    assert "verify" not in payload["bindings"], payload
    assert payload["ready"] == [], "未知的 B 不能重新变成可派发，C 也不能被放行"
    assert payload["plan_status"] != "completed", payload
    # 恢复没有第三次 Provider 调用。
    assert payload["calls"] == 2, payload


def test_a_crash_before_the_manifest_is_published_dispatches_nothing(tmp_path: Path) -> None:
    """AC33：manifest 提交前退出 → 零 Provider；恢复不补派发。"""

    vault = tmp_path / "vault"
    vault.mkdir()
    calls = tmp_path / "calls.log"

    crashed = _run("manifest_before_exit", vault, calls)
    assert crashed.returncode == 9, crashed.stdout + crashed.stderr
    assert not calls.exists() or calls.read_text(encoding="utf-8").strip() == ""

    recovered = _run("recover_manifest", vault, calls)
    assert recovered.returncode == 0, recovered.stdout + recovered.stderr
    payload = json.loads(recovered.stdout.strip().splitlines()[-1])
    assert payload["calls"] == 0, payload
    assert payload["ready"] == [], payload
    assert payload["plan_status"] != "completed", payload


def test_a_crash_before_the_budget_settles_keeps_the_reservation_and_does_not_redispatch(
    tmp_path: Path,
) -> None:
    """AC33：模型已返回、receipt 后 settle 前退出；再恢复不免费重发。"""

    vault = tmp_path / "vault"
    vault.mkdir()
    calls = tmp_path / "calls.log"

    crashed = _run("settle_before_exit", vault, calls)
    assert crashed.returncode == 9, crashed.stdout + crashed.stderr
    assert calls.read_text(encoding="utf-8").count("call") == 1

    recovered = _run("recover_settle", vault, calls)
    assert recovered.returncode == 0, recovered.stdout + recovered.stderr
    payload = json.loads(recovered.stdout.strip().splitlines()[-1])
    assert payload["calls"] == 1, payload
    assert payload["usage"]["reserved"] == 1, payload
    assert payload["usage"]["actual"] == 0, payload
    assert payload["plan_status"] != "completed", payload
