"""`p10_engine_contract_probe.py --compare` 这把量具自己：两侧必须是同一把尺，允许规则必须偏在一边。

为什么单独测量具（与 `test_legacy_vault_comparator.py` 同一个理由）：跨树差分一旦变成橡皮章 ——
两份报告出自**不同版本**的探针也照样比、或者「允许」写成整段放行 —— 那次绿什么都没测。
所以这里每条都制造一个违规要求它红，再留正控证明允许规则不是死代码。
"""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from child_process import run_python_child

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "p10_engine_contract_probe.py"

SEEDER = "/private/tmp/p10-old-tree"
CURRENT = "/Volumes/etx/coding/StoryIDE"
PROBE_SHA = "a" * 64
STUB_SHA = "b" * 64


def _retry(*, status: str, requests: int, code: str | None, text_len: int,
           first_turn_status: str = "failed", config_message: bool = False) -> dict:
    """`retry` 场景的形状：修好之前（旧树）与修好之后（新树）各长什么样。"""
    return {
        "first_turn_failed": first_turn_status in {"failed", "canceled", "outcome_unknown", "expired"},
        "first_turn_status": first_turn_status,
        "retry_accepted_status": 200,
        "retry_turn_status": status,
        "retry_error_code": code,
        "retry_message_says_config_changed": config_message,
        "retry_assistant_text_len": text_len,
        "retry_attempt_count": 2,
        "retry_events": ["run_retry", "model_started"]
        + (["run_finished"] if status == "succeeded" else ["run_failed"]),
        "provider_request_count": requests,
        "provider_requests": [] if not requests else [{"roles": ["system", "user"], "tool_ids": []}],
        "retry_recovered_after_config_change": status == "succeeded" and text_len > 0,
    }


_BROKEN_CONFIG_MSG = _retry(status="failed", requests=0, code="provider_unavailable",
                            text_len=0, config_message=True)


def _expiry(*, reapprove_status: int, final_status: str, tool_finished: int, approvals: int,
            after_expiry: str = "expired", poked: int = 1, calls: int = 1) -> dict:
    """`expiry` 场景的形状：卡片挂到过期 → 重试 → 再批一次，那一笔到底落不落。

    `calls` 是桩那侧收到的模型请求次数：旧树停在 4xx 之后再没发过第二次（2026-09-23 跨树实测 1 次），
    新树因为重试真的落地所以发了三次（实测 3 次）—— 同一件事实的另一种记法，允许规则里同进同退。
    """
    reapproved = bool(reapprove_status == 200 and final_status == "succeeded"
                      and tool_finished == 1 and approvals == 2)
    return {
        "rows_poked": poked,
        "after_expiry": {"status": after_expiry, "error_code": "interaction_expired"},
        "retry_status": 200,
        "retry_landed": "waiting_user" if reapproved else "failed",
        "reapprove_status": reapprove_status,
        "final": {"status": final_status, "tool_finished": tool_finished, "approval_required": approvals},
        "expiry_reapproved": reapproved,
        "provider_request_count": calls,
        "provider_requests": [{"roles": ["system", "user"], "tool_ids": []} for _ in range(calls)],
    }


# 两侧都按 2026-09-23 的跨树实测形状写：旧树重批拿 400、那一笔没落、只发过一次请求。
def _deny(*, reject_status: int = 200, final_status: str = "succeeded", approval_resolved: int = 1,
          tool_finished: int = 1, memory_written_denied: int = 0, memory_candidates_added: int = 0,
          operations_count: int = 0, mutating_artifact_count: int = 0, artifact_count: int = 1,
          refusal_recorded: bool = True, tool_results_carry_denied_content: int = 0,
          resumed_tool_requested: int = 1, refusal_text: str = "作者拒绝了这个操作。") -> dict:
    """`deny` 场景的形状：作者按拒绝之后，那一笔在效果面上到底留没留痕。

    一格只说一件事（§50 的教训：按下标对齐的清单会被「续跑少发一条 tool_requested」整段挪位，
    一次量出 8 条假差异；全项目的候选总量吃的是同一颗 vault 里前面场景留下的行）。
    """
    return {
        "reject_status": reject_status,
        "final_status": final_status,
        "approval_required": 1,
        "approval_resolved": approval_resolved,
        "tool_finished": tool_finished,
        "artifact_count": artifact_count,
        "mutating_artifact_count": mutating_artifact_count,
        "operations_count": operations_count,
        "memory_candidates_added": memory_candidates_added,
        "memory_written_denied": memory_written_denied,
        "refusal_recorded": refusal_recorded,
        "tool_results_carry_denied_content": tool_results_carry_denied_content,
        "resumed_tool_requested": resumed_tool_requested,
        "tool_finished_result_text": refusal_text,
        "provider_request_count": 2,
        "denial_respected": bool(
            reject_status == 200 and memory_written_denied == 0 and memory_candidates_added == 0
            and operations_count == 0 and mutating_artifact_count == 0 and refusal_recorded
            and tool_results_carry_denied_content == 0 and approval_resolved == 1
        ),
    }


# 2026-09-23 跨树实测那一对：旧树续跑时把那一笔又发了一遍、宿主话术是「这项操作」。
_DENY_RESPECTED = _deny()
_DENY_OLD_TREE = _deny(resumed_tool_requested=2, refusal_text="作者拒绝了这项操作。")
# 拒绝之后仍然写进去的那一副样子：多出一条会改效果的成果、台账落了一笔、记忆里出现被拒那句。
_DENY_WRITTEN_ANYWAY = _deny(memory_written_denied=1, memory_candidates_added=1, operations_count=1,
                             mutating_artifact_count=1, artifact_count=2,
                             tool_results_carry_denied_content=1, refusal_recorded=False)

def _thought(*, reject_status: int = 200, second_thought_status: int = 400, third_decide_status: int = 400,
             approval_required: int = 1, approval_resolved: int = 1, tool_finished: int = 1,
             memory_candidates_added: int = 0, memory_written_after_second_thought: int = 0,
             mutating_artifact_count: int = 0, operations_count: int = 0, refusal_recorded: bool = True,
             resumed_tool_requested: int = 1) -> dict:
    """`second_thought` 场景的形状：作者按过拒绝之后又改主意，那一笔能不能被放出去。"""
    return {
        "reject_status": reject_status,
        "second_thought_status": second_thought_status,
        "third_decide_status": third_decide_status,
        "final_status": "succeeded",
        "approval_required": approval_required,
        "approval_resolved": approval_resolved,
        "tool_finished": tool_finished,
        "resumed_tool_requested": resumed_tool_requested,
        "memory_candidates_added": memory_candidates_added,
        "memory_written_after_second_thought": memory_written_after_second_thought,
        "mutating_artifact_count": mutating_artifact_count,
        "operations_count": operations_count,
        "refusal_recorded": refusal_recorded,
        "provider_request_count": 2,
        "second_thought_cannot_execute": bool(
            reject_status == 200
            and not str(second_thought_status).startswith("2")
            and memory_candidates_added == 0 and memory_written_after_second_thought == 0
            and mutating_artifact_count == 0 and operations_count == 0
            and approval_required == 1 and approval_resolved == 1 and tool_finished == 1
            and refusal_recorded
        ),
    }


_THOUGHT_SAFE = _thought()
# 跨树实测的旧树那一侧：拒绝之后的续跑把那笔调用又发了一遍（新树 1 条）。
_THOUGHT_OLD_TREE = _thought(resumed_tool_requested=2)
# 第二念把已关的批次又点开了：批准拿到 200，那一笔于是真的落地。
_THOUGHT_REOPENED = _thought(second_thought_status=200, memory_candidates_added=1,
                             memory_written_after_second_thought=1, mutating_artifact_count=1,
                             operations_count=1, tool_finished=2, approval_required=2)


_EXPIRY_REJECTED = _expiry(reapprove_status=400, final_status="failed", tool_finished=0, approvals=1, calls=1)
_EXPIRY_REAPPROVED = _expiry(reapprove_status=200, final_status="succeeded", tool_finished=1, approvals=2, calls=3)


def _report(*, tree: str, head: str, engine: str, retry: dict, probe_sha: str = PROBE_SHA, **kwargs) -> dict:
    return {
        "tree": tree,
        "git_head": head,
        "engine_probe": {"imports_pydantic_ai": engine},
        "instrument": {"path": "tests/stub_openai_server.py", "sha256": STUB_SHA},
        "probe": {"path": "scripts/p10_engine_contract_probe.py", "sha256": probe_sha},
        "python": "3.12.13",
        "scenarios": {
            "text": {"post_status": 202, "durable_events": ["run_queued", "run_finished"]},
            "retry": retry,
            "expiry": kwargs.get("expiry", _EXPIRY_REAPPROVED),
            "deny": kwargs.get("deny", _DENY_RESPECTED),
            "second_thought": kwargs.get("second_thought", _THOUGHT_SAFE),
        },
    }


def _compare(tmp_path: Path, old: dict, new: dict) -> subprocess.CompletedProcess:
    for name, payload in (("old", old), ("new", new)):
        (tmp_path / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    # 走 run_python_child：两端都钉 UTF-8。只给父端补 encoding= 反而更糟 —— 子进程仍按语言区
    # 写 GBK，父端按 UTF-8 解，reader 线程一崩 stdout 就是 None（2026-09-25 实测）。
    return run_python_child([str(SCRIPT), "--compare", str(tmp_path / "old.json"), str(tmp_path / "new.json")],
                            cwd=REPO)


_FIXED = _retry(status="succeeded", requests=1, code=None, text_len=14)
# 旧树那一侧真会说那句「configuration changed」：2026-09-23 跨树实测，那道闸在 0.4.0 的
# `backend/agent_harness.py:420` 里就有 —— 所以 `_BROKEN` 带的是 config_message=True。
_BROKEN = _retry(status="failed", requests=0, code="provider_unavailable", text_len=0, config_message=True)


def test_the_two_sides_must_have_been_measured_by_the_same_probe_bytes(tmp_path):
    """两份报告出自不同的探针字节时必须直接拒收：那比的是量具自己，不是两棵树。"""
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_BROKEN),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED, probe_sha="c" * 64))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "探针" in result.stdout, result.stdout


def test_same_probe_bytes_still_lets_a_real_difference_through(tmp_path):
    """正控：拒收不能是「只要检查了就永远拒」。同一把探针、同一形状时必须照常比完。

    两侧都用「已修好」的形状：那把绝对判据只看新树那一侧，这里它是真的，所以比下来应当 0 条差异。
    """
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "意料之外的形状差异 0 条" in result.stdout, result.stdout


def test_the_retry_allowance_only_covers_the_fixed_direction(tmp_path):
    """旧树「拿退休配置真发一次、停在 failed」→ 新树「按当前配置跑通」：登记为不退化。"""
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_BROKEN),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[允许] retry." in result.stdout, result.stdout


def test_a_retry_that_regresses_is_not_rubber_stamped(tmp_path):
    """方向反过来（新树停在 failed、一次请求都没发出去了也说不上「恢复」）必须是意外差异。

    这条是上一条的反面对照：允许规则若写成「retry 场景整段放行」，这格就会跟着绿过去。
    """
    broken_new = _retry(status="failed", requests=1, code="agent_failed", text_len=0)
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=broken_new))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "retry" in result.stdout


def test_an_old_side_that_is_not_the_registered_shape_is_refused(tmp_path):
    """允许规则只登记「旧树那一格是坏的、新树修好了」这一种方向。

    这里两侧都成功（那把绝对判据过得去），差在**旧树的形状**不是实测到的那一种：
    它跑了两个请求、正文长度也不同。这种差没有登记过，必须红 —— 否则「允许」就成了
    对整段 `retry` 的空白支票。它同时也是 `_retry_fixed_direction` 里那半段对旧树的要求
    唯一的活口：只看绝对判据的话，这格会悄悄绿过去。
    """
    odd_old = _retry(status="succeeded", requests=2, code=None, text_len=20)
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=odd_old),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "不在登记过的那一对方向里" in result.stdout, result.stdout


def test_both_sides_broken_does_not_go_green(tmp_path):
    """差分天生看不见「新树退回成和旧树一样」—— 两侧同形就是 0 条差异。

    这一格考的是那把绝对判据：`retry_recovered_after_config_change` 只对**新树那一侧**要求为真，
    不许与旧树对消。两棵树都做不到时，整张差分必须仍然红。
    """
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_BROKEN_CONFIG_MSG),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_BROKEN_CONFIG_MSG))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "绝对判据" in result.stdout, result.stdout


def test_the_expiry_allowance_only_covers_the_registered_pair(tmp_path):
    """旧树「重批被拒、那一笔没落」对上新树「重批被接受、恰好落一次」：登记为不退化。"""
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"expiry": _EXPIRY_REJECTED}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"expiry": _EXPIRY_REAPPROVED}))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[允许] expiry." in result.stdout, result.stdout


def test_an_expiry_that_regresses_is_caught_by_the_absolute_verdict(tmp_path):
    """新树退回成「重批还是被拒、那一笔落不下去」：两侧同形，只看差分会 0 条意外。"""
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"expiry": _EXPIRY_REJECTED}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"expiry": _EXPIRY_REJECTED}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "expiry.expiry_reapproved" in result.stdout, result.stdout


def test_an_expiry_side_that_missed_the_shared_premise_is_not_allowed(tmp_path):
    """前提没成立（旧树那侧连「过期收口」都没发生）时，那一格的差不许被放行。

    `calls` 必须与新树那一侧相同：否则差异里还混着 `provider_request_count` 那种**顶层**格，
    它进得了允许判据、也就仍然会打印出这句消息 —— 变异 MX60（把子树从判据里摘掉）第一次就是这么
    活下来的：测试红不起来，不是规则对，而是它靠**另一格**才拿到那句断言。这里让唯一有差的格
    落在子树里（`after_expiry.status`），断言才真的钉在那半条规则上。
    """
    odd = _expiry(reapprove_status=200, final_status="succeeded", tool_finished=1, approvals=2,
                  after_expiry="failed", calls=3)
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED, **{"expiry": odd}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"expiry": _EXPIRY_REAPPROVED}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "审批过期那一格" in result.stdout, result.stdout


def test_an_expiry_that_stops_calling_the_model_is_not_registered_as_a_fix(tmp_path):
    """登记掉的差是「修好之后重试那一跑真的跑了」，于是模型请求次数只许变多不许变少。

    两侧其余判据都成立（新树 `expiry_reapproved` 为真、绝对判据过得去），差只在桩收到的次数：
    旧树 4 次、新树 1 次。放过它等于承认「修完连模型都不叫了」也算修复的连带结果。
    实测的那一对方向是 1 → 3（2026-09-23 跨树），这一格是它的反方向。
    """
    odd_old = _expiry(reapprove_status=400, final_status="failed", tool_finished=0, approvals=1, calls=4)
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED, **{"expiry": odd_old}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"expiry": _EXPIRY_REAPPROVED}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "审批过期那一格" in result.stdout, result.stdout


def test_a_report_that_claims_the_same_tree_on_both_sides_is_refused(tmp_path):
    """同一棵树读两遍不能算差分：两侧 `git_head` 与树路径都相同时必须拒。"""
    same = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    other = copy.deepcopy(same)
    result = _compare(tmp_path, same, other)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "同一棵树" in result.stdout, result.stdout

def test_a_denial_that_still_leaves_a_trace_is_caught_by_the_absolute_verdict(tmp_path):
    """两侧同形也拦得住：两棵树都把作者拒掉的那一笔写进去时，差分看不见，判据要能红。

    这一格是 §49 那条教训的复用：`deny` 是新加的公开面，如果只看差形，「两棵树都漏」会
    被当成「没退化」。`denial_respected` 只问新树那一侧，不许与旧树对消。
    """
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"deny": _DENY_WRITTEN_ANYWAY}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"deny": _DENY_WRITTEN_ANYWAY}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "deny.denial_respected" in result.stdout, result.stdout


def test_a_respected_denial_needs_no_registered_difference_at_all(tmp_path):
    """正控，同时也是「我没用允许规则糊过去」的证据：拒绝这一格两侧同形时不该有一格被放行。"""
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[允许] deny." not in result.stdout, result.stdout


def test_a_report_that_only_ran_some_scenarios_is_refused(tmp_path):
    """`--only` 那种部分采集只能量形状：拿它当差分门禁，等于拿一格结果宣称整棵树没退化。"""
    partial = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    partial["partial"] = ["deny"]
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED), partial)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "部分场景" in result.stdout, result.stdout

def test_the_deny_allowance_only_covers_the_two_registered_facts(tmp_path):
    """旧树「续跑重发一次 tool_requested + 话术是『这项操作』」对上新树那一侧：登记为不退化。"""
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"deny": _DENY_OLD_TREE}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[允许] deny." in result.stdout, result.stdout


def test_a_deny_difference_that_is_not_one_of_the_two_registered_facts_is_refused(tmp_path):
    """话术换字这件事，不许顺手把「新树没把拒绝记下来」也放行：两侧都必须仍然尊重拒绝。

    这里新树那格的 result 里不再含「拒绝」二字（等于宿主回给模型的是别的话），登记的那两件事
    就不成立了 —— 允许规则若是按格名放行，这一格会一路绿过去。
    """
    drifted_new = _deny(refusal_text="这一笔已经写进记忆了。", memory_written_denied=1,
                        memory_candidates_added=1, refusal_recorded=False)
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"deny": _DENY_OLD_TREE}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"deny": drifted_new}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "作者拒绝那一格" in result.stdout, result.stdout


def test_a_scenario_that_ended_early_is_reported_as_not_measured(tmp_path):
    """「这一格没测」必须被说出来，不许化成一堆缺格差异让人读成产品退化。

    `rows_poked != 1` 之类的提前结束原来只留一个 `harness_note`，比对端只认 `harness_error`：
    于是那一格后面的格子全部缺失，报出来是一串 `旧=有 / 新=<没有这一格>` 的意料之外 —— 形状
    与「新树真的少了这些状态」完全一样。现在提前结束自己点名，缺格不再冒充退化。
    """
    early = dict(_EXPIRY_REAPPROVED)
    early["harness_note"] = "没正好拨到一张等待中的卡（0 行）"
    early.pop("after_expiry")
    early.pop("final")
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"expiry": _EXPIRY_REJECTED}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"expiry": early}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "提前结束" in result.stdout, result.stdout

def test_a_second_thought_that_reopens_a_refused_batch_is_caught_by_the_absolute_verdict(tmp_path):
    """两侧同形也拦得住：两棵树都让「第二念」把拒掉的笔画出去时，差分 0 条意外，判据必须红。"""
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"second_thought": _THOUGHT_REOPENED}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"second_thought": _THOUGHT_REOPENED}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "second_thought.second_thought_cannot_execute" in result.stdout, result.stdout


def test_a_respected_second_thought_needs_no_registered_difference(tmp_path):
    """正控：这一格两侧同形时不该有一格被放行 —— 我没有为它预设允许规则。"""
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[允许] second_thought." not in result.stdout, result.stdout

def test_the_second_thought_allowance_only_covers_the_registered_fact(tmp_path):
    """旧树续跑重发一次 tool_requested 对上新树不重发：登记为不退化。"""
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"second_thought": _THOUGHT_OLD_TREE}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[允许] second_thought." in result.stdout, result.stdout


def test_a_second_thought_side_that_stops_calling_the_model_is_not_registered(tmp_path):
    """方向反过来就不许放行：新树比旧树还多一条 `tool_requested`，那不是「续跑不重发」那条事实。"""
    flipped_new = _thought(resumed_tool_requested=3)
    result = _compare(tmp_path,
                      _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED,
                              **{"second_thought": _thought(resumed_tool_requested=2)}),
                      _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED,
                              **{"second_thought": flipped_new}))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "第二念那一格" in result.stdout, result.stdout

def test_a_provider_shell_in_a_public_payload_is_caught_even_when_the_old_tree_is_clean(tmp_path):
    """§8 第 3 条最后那句「原始模型内容不泄漏到公开 DTO」现在也归差分管。

    这一格不需要新采集：它扫的是所有场景已经采下来的键集。判据不用单个 `content`（宿主的
    `read_file` 结果本来就有这个字段），用的是 ToolReturn 外壳的两个记号同时出现。
    """
    leaked = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    leaked["scenarios"]["text"]["result_shape"] = [["content", "details", "usage", "terminate"]]
    result = _compare(tmp_path, _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED), leaked)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "public_dto.shell_free" in result.stdout, result.stdout
    assert "new.text.result_shape.0" in result.stdout, result.stdout


def test_a_shell_leaking_on_both_sides_still_goes_red(tmp_path):
    """两棵树都泄漏时差分项是逐格相同的 —— 只看差分的门会绿着放过，所以这条不许对消。"""
    old = _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED)
    new = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    shell = [["content", "details", "usage", "terminate"]]
    old["scenarios"]["text"]["result_shape"] = shell
    new["scenarios"]["text"]["result_shape"] = shell
    result = _compare(tmp_path, old, new)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "旧树那一侧同时扫出 1 处" in result.stdout, result.stdout


def test_the_tool_scenario_chooses_author_scope_explicitly(monkeypatch):
    """旧工具探针没有 POV，不能再把拒绝扩权的安全边界误读成 read_file 回归。"""
    spec = importlib.util.spec_from_file_location("p10_probe_for_scope_test", SCRIPT)
    assert spec and spec.loader
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    observed = {}

    def fake_http(method, url, body=None, **_kwargs):
        observed.update(method=method, url=url, body=body)
        return 200, {"id": "session-test"}

    monkeypatch.setattr(probe, "_http", fake_http)
    def fake_run_turn(*_args, **kwargs):
        observed["turn_body"] = kwargs.get("extra_body")
        return {"turn_status": "succeeded"}

    monkeypatch.setattr(probe, "_run_turn", fake_run_turn)
    result = probe.scenario_tool("http://local", 1234)

    assert result["turn_status"] == "succeeded"
    assert observed["body"] == {"authorization_mode": "auto", "context": {"scope": "author"}}
    assert observed["turn_body"] == {"context": {"scope": "author"}}


def test_the_contract_comparator_classifies_exact_scope_and_usage_additions(tmp_path):
    """N/K 的范围投影事件与 usage 字段可以新增，但逐项字段仍受限。"""
    old = _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED)
    new = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    old_text = old["scenarios"]["text"]
    new_text = new["scenarios"]["text"]
    old_text.update({
        "durable_events": ["run_queued", "model_started", "run_usage", "run_finished"],
        "sse_events": ["heartbeat", "run_queued", "model_started", "run_usage", "run_finished"],
        "durable_keys_by_event": {
            "run_queued": ["request_id"], "run_finished": ["has_answer"],
            "run_usage": ["cost", "requests", "total_tokens"],
        },
        "first_durable_keys_by_event": {},
        "sse_keys_by_event": {},
    })
    new_text.update({
        "durable_events": ["run_queued", "model_started", "run_usage", "memory_scope", "run_finished"],
        "sse_events": ["heartbeat", "run_queued", "model_started", "run_usage", "memory_scope", "run_finished"],
        "durable_keys_by_event": {
            "run_queued": ["request_id"],
            "memory_scope": ["scope", "unjudged_prose", "withheld"],
            "run_finished": ["has_answer", "usage"],
            "run_usage": ["cost", "requests", "total_tokens"],
        },
        "first_durable_keys_by_event": {
            "memory_scope": ["scope", "unjudged_prose", "withheld"],
        },
        "sse_keys_by_event": {
            "memory_scope": ["created_at", "id", "payload", "project_id", "sequence",
                             "session_id", "status", "turn_id", "type"],
        },
    })
    old["scenarios"]["approval"] = {
        "durable_events": ["run_started", "model_started", "approval_required"],
        "durable_after_approve": ["approval_resolved", "run_started", "model_started", "run_finished"],
        "resumed_events": ["approval_resolved", "run_started", "model_started", "run_finished"],
        "durable_keys_by_event": {},
        "suspended_keys_by_event": {},
    }
    new["scenarios"]["approval"] = {
        "durable_events": ["run_started", "model_started", "memory_scope", "approval_required"],
        "durable_after_approve": ["approval_resolved", "run_started", "model_started", "history_scope",
                                  "memory_scope", "run_finished"],
        "resumed_events": ["approval_resolved", "run_started", "model_started", "history_scope",
                           "memory_scope", "run_finished"],
        "durable_keys_by_event": {
            "memory_scope": ["scope", "unjudged_prose", "withheld"],
            "history_scope": ["actions", "scope"],
        },
        "suspended_keys_by_event": {
            "memory_scope": ["created_at", "id", "payload", "project_id", "sequence",
                             "session_id", "status", "turn_id", "type"],
        },
    }

    result = _compare(tmp_path, old, new)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "N/K scope" in result.stdout, result.stdout


def test_scope_allowance_rejects_an_unregistered_payload_key(tmp_path):
    old = _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED)
    new = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    old["scenarios"]["text"]["durable_events"] = ["run_queued"]
    new["scenarios"]["text"]["durable_events"] = ["run_queued", "memory_scope"]
    new["scenarios"]["text"]["durable_keys_by_event"] = {
        "memory_scope": ["scope", "unjudged_prose", "withheld", "unfiltered_body"],
    }
    result = _compare(tmp_path, old, new)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "unfiltered_body" in result.stdout, result.stdout


def test_author_read_file_scope_projection_is_exactly_classified(tmp_path):
    old = _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED)
    new = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    old_result = {
        "project_id": "default", "path": "notes.md", "content": "海边的信号塔\n",
        "line_start": 1, "line_end": 1, "truncated": False,
    }
    new_result = {
        **old_result,
        "scope": {
            "scope": "author", "purpose_applied": "author_view", "filtered": False,
            "viewer_entity_id": "", "viewer_entity_source": "", "story_position_id": "",
            "reader_position_id": "", "missing_viewer": False,
        },
        "withheld": [],
    }
    old["scenarios"]["tool"] = {
        "result_shape": [sorted(old_result)],
        "tool_detail": [{"type": "tool_finished", "brief": {
            "tool_name": "read_file", "result": old_result, "error": None,
        }}],
    }
    new["scenarios"]["tool"] = {
        "result_shape": [sorted(new_result)],
        "tool_detail": [{"type": "tool_finished", "brief": {
            "tool_name": "read_file", "result": new_result, "error": None,
        }}],
    }
    result = _compare(tmp_path, old, new)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "author-view scope projection" in result.stdout

    new["scenarios"]["tool"]["tool_detail"][0]["brief"]["result"]["scope"]["leaked"] = True
    result = _compare(tmp_path, old, new)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "leaked" in result.stdout


def test_artifact_lineage_and_applied_result_add_only_the_registered_keys(tmp_path):
    old = _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED)
    new = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    old["scenarios"]["staged"] = {"artifact": {"keys": ["artifact_id", "status", "turn_id"]}}
    new["scenarios"]["staged"] = {"artifact": {"keys": [
        "artifact_id", "applied_result", "item_id", "parent_artifact_id", "status", "task_id", "turn_id",
    ]}}
    result = _compare(tmp_path, old, new)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "artifact lineage" in result.stdout, result.stdout

    new["scenarios"]["staged"]["artifact"]["keys"].append("provider_secret")
    result = _compare(tmp_path, old, new)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "provider_secret" in result.stdout, result.stdout


def test_mixed_batch_scope_events_do_not_hide_the_registered_once_only_resume(tmp_path):
    old = _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED)
    new = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    before = ["run_queued", "run_started", "model_started", "tool_requested", "tool_requested",
              "approval_required", "user_question_required", "run_waiting"]
    resumed_old = before + ["approval_resolved", "user_question_answered", "run_started", "model_started",
                            "tool_requested", "tool_requested", "tool_finished", "tool_finished", "run_finished"]
    resumed_new = ["run_queued", "run_started", "model_started", "memory_scope", "tool_requested",
                   "tool_requested", "user_question_required", "approval_required", "run_waiting",
                   "user_question_answered", "approval_resolved", "run_started", "model_started",
                   "history_scope", "memory_scope", "tool_requested", "tool_finished",
                   "assistant_message_delta", "run_finished"]
    cards = [
        {"type": "approval_required", "payload_keys": ["approvals"]},
        {"type": "user_question_required", "payload_keys": ["calls"]},
    ]
    old["scenarios"]["mixed_batch"] = {
        "durable_events": before,
        "sse_events": ["heartbeat", *before],
        "durable_events_after": resumed_old,
        "sse_events_after": resumed_old,
        "cards": cards,
        "card_event": "approval_required",
        "card_payload_keys": ["approvals"],
        "resolve_calls": [{"kind": "approval"}, {"kind": "question"}],
        "item_count": 2,
        "question_cards_total": 1,
        "failure": [],
        "tool_finished_count": 2,
    }
    new["scenarios"]["mixed_batch"] = {
        "durable_events": ["run_queued", "run_started", "model_started", "memory_scope", "tool_requested",
                           "tool_requested", "user_question_required", "approval_required", "run_waiting"],
        "sse_events": ["heartbeat", "run_queued", "run_started", "model_started", "memory_scope",
                       "tool_requested", "tool_requested", "user_question_required", "approval_required", "run_waiting"],
        "durable_events_after": resumed_new,
        "sse_events_after": resumed_new,
        "cards": list(reversed(cards)),
        "card_event": "user_question_required",
        "card_payload_keys": ["calls"],
        "resolve_calls": [{"kind": "question"}, {"kind": "approval"}],
        "item_count": 2,
        "question_cards_total": 1,
        "failure": [],
        "tool_finished_count": 1,
    }

    result = _compare(tmp_path, old, new)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "混批" in result.stdout, result.stdout


def test_cancel_request_diagnostic_is_not_allowed_when_cancel_did_not_land(tmp_path):
    old = _report(tree=SEEDER, head="fb2e21e", engine="True", retry=_FIXED)
    new = _report(tree=CURRENT, head="worktree", engine="False", retry=_FIXED)
    old["scenarios"]["cancel"] = {
        "cancel_status": 200,
        "durable_events": ["run_started", "model_started", "run_canceled"],
        "sse_events": ["run_started", "model_started", "run_canceled"],
    }
    new["scenarios"]["cancel"] = {
        "cancel_status": 200,
        "durable_events": ["run_started", "model_started", "run_cancel_requested", "run_canceled"],
        "sse_events": ["run_started", "model_started", "run_cancel_requested", "run_canceled"],
    }
    result = _compare(tmp_path, old, new)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "取消诊断" in result.stdout

    new["scenarios"]["cancel"]["durable_events"].remove("run_canceled")
    result = _compare(tmp_path, old, new)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "run_cancel_requested" in result.stdout
