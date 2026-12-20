"""`p10_legacy_vault_proof.py --compare` 这把量具自己：它必须能红，也必须能认出「两侧其实是同一棵树」。

为什么单独测量具而不是只信一次绿：验收 3 那句「旧数据恢复不退化」的证据是一条**跨树差分**
——旧树亲自造库、两棵树各自打开同一份库。差分一旦变成橡皮章（同一棵树读两遍也报 22 格 0 差异、
两侧跑的条件根本不一样也照样比），那次绿就什么都没测。所以下面每条都**制造**一个违规，
要求它红；再留一条正控：合法的真流式增量必须被允许分支接住，否则允许规则是死代码。
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path
from child_process import run_python_child

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "p10_legacy_vault_proof.py"

SEEDER = "/private/tmp/p10-old-tree"
CURRENT = "<REPO>"
PENDING_SESSION = "agent_session_6e74399003384ca8b940bee27145a13a"
QUIET_SESSION = "agent_session_29d764f0407144cd85af30d0cfcb76f7"

_BASE_EVENTS = ["run_queued", "run_started", "model_started", "execution_plan", "tool_requested",
                "approval_required", "run_waiting"]


def _report(*, tree: str, reader: str, event_types: list[str], engine: object) -> dict:
    """一份「读完报告」的形状，逐字段照搬 read() 真正写出的那些键。"""
    return {
        "tree": tree,
        "reader_tree": reader,
        "seeded_by": SEEDER,
        "conditions": {
            "vault": "复制副本后打开；原库只读，不被迁移写脏；data/.storyide 不在射程内",
            "provider": "桩重开在库里记的同一条 base_url（同端口）上",
            "stub": {"tool_plan": [], "text": "夜色压下来，灯塔还在转。"},
            "seed": {"seeded_head": "640cfb4", "provider_port": 55999,
                     "pending_session": PENDING_SESSION, "quiet_session": QUIET_SESSION,
                     "seed_stub": {"tool_plan": [], "text": "夜色压下来，灯塔还在转。"}},
        },
        "session_count": 2,
        "session_keys": ["detail", "id", "title", "turns", "created_at", "updated_at"],
        "sessions": {
            PENDING_SESSION: {"event_types": event_types, "detail_keys": ["id", "turns", "pending",
                                                                         "engine", "created_at", "updated_at"],
                              "engine": engine, "was_pending": True},
            QUIET_SESSION: {"event_types": ["run_queued", "run_started", "model_started", "execution_plan",
                                            "run_usage", "assistant_message_completed", "artifact_staged",
                                            "run_finished"], "detail_keys": ["id"], "engine": None,
                            "was_pending": False},
        },
        "pending_card_still_there": True,
        "approval_payload_keys": ["id", "turn_id", "tool_name", "args", "status"],
        "resume": {
            "resolve_status": 200, "resolve_body_keys": ["turn", "interaction"],
            "frame_events": ["run_started", "tool_finished", "assistant_message_completed", "run_finished"],
            "event_types": ["run_queued", "run_started", "tool_finished", "assistant_message_completed",
                            "run_finished"],
            "tool_pairing": {"requested": ["call_legacy_mem"], "finished": ["call_legacy_mem"],
                             "orphan_finished": [], "unanswered_requested": [], "finished_twice": []},
            "result_shape": {"ok": True}, "memory_rows": 1, "candidate_rows": 1,
            "failure": None, "turn_status": "succeeded",
        },
        "server_log_errors": [],
    }


def _write(tmp_path: Path, name: str, doc: dict) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def _compare(tmp_path: Path, old: dict, new: dict) -> subprocess.CompletedProcess:
    a = _write(tmp_path, "old", old)
    b = _write(tmp_path, "new", new)
    return run_python_child([str(SCRIPT), "--compare", str(a), str(b)], cwd=REPO)


def _with(doc: dict, over: dict) -> dict:
    for path, value in over.items():
        node = doc
        keys = path.split(".")
        for key in keys[:-1]:
            node = node[key]
        node[keys[-1]] = value
    return doc


def test_a_legitimate_cross_tree_diff_is_green(tmp_path):
    """新树多一条真流式增量 + 给会话绑引擎 + 两边 git 短 head 不同：这三处都该被接住。

    最后那处是眼下最容易咬人的：0.6.0 现在整个在版本库外，两棵树报同一条 commit；等 #32 把它
    提交进去，两棵树就会报两条不同的 head —— 那时读者身份若还在契约面上，门禁会为一件好事变红。
    """
    old = _report(tree=SEEDER, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
    new = _report(tree=CURRENT, reader="9c1d2e3", event_types=list(_BASE_EVENTS), engine="core")
    new = _with(new, {
        "resume.event_types": new["resume"]["event_types"] + ["assistant_message_delta", "memory_scope"],
        "resume.frame_events": new["resume"]["frame_events"] + ["assistant_message_delta", "memory_scope"],
        "session_keys": new["session_keys"] + ["attention"],
    })
    _write(tmp_path, "old", old)
    result = _compare(tmp_path, old, new)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "意料之外的差异 0 条" in result.stdout
    assert "[允许]" in result.stdout, "允许分支没被走到 = 它一直是死代码，两棵树真正的差异没人登记"
    assert "memory_scope" in result.stdout, "范围审计事件没有被明确登记"
    assert "attention" in result.stdout, "新增会话摘要字段没有被明确登记"
    assert "两侧读者" in result.stdout, "读者身份要打印出来给人核对，而不是悄悄跳过"


def test_successful_core_resume_event_surface_change_is_green(tmp_path):
    old = _report(tree=SEEDER, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
    new = _report(tree=CURRENT, reader="9c1d2e3", event_types=list(_BASE_EVENTS), engine="core")
    old["resume"]["event_types"].append("artifact_staged")
    old["resume"]["frame_events"].append("artifact_staged")
    new["resume"]["event_types"].extend(["assistant_message_delta", "request_budget"])
    new["resume"]["frame_events"].extend(["assistant_message_delta", "request_budget"])

    result = _compare(tmp_path, old, new)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "request_budget" in result.stdout
    assert "artifact_staged" in result.stdout


def test_legacy_comparator_allowances_reject_unmeasured_additions(tmp_path):
    """R09 实测的三项差异只能按准确形状放行，不能把兼容分支变成通用白名单。"""
    old = _report(tree=SEEDER, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
    new = _report(tree=CURRENT, reader="9c1d2e3", event_types=list(_BASE_EVENTS), engine="core")

    unexpected_event = copy.deepcopy(new)
    unexpected_event["resume"]["event_types"].append("made_up_event")
    result = _compare(tmp_path, copy.deepcopy(old), unexpected_event)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "UNEXPECTED resume.event_types" in result.stdout

    repeated_scope = copy.deepcopy(new)
    repeated_scope["resume"]["event_types"].extend(["memory_scope", "memory_scope"])
    result = _compare(tmp_path, copy.deepcopy(old), repeated_scope)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "UNEXPECTED resume.event_types" in result.stdout

    repeated_budget = copy.deepcopy(new)
    repeated_budget["resume"]["event_types"].extend(["request_budget", "request_budget"])
    result = _compare(tmp_path, copy.deepcopy(old), repeated_budget)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "UNEXPECTED resume.event_types" in result.stdout

    legacy_artifact = copy.deepcopy(old)
    legacy_artifact["resume"]["event_types"].append("artifact_staged")
    legacy_artifact["resume"]["frame_events"].append("artifact_staged")
    changed_result = copy.deepcopy(new)
    changed_result["resume"]["result_shape"] = {"ok": False}
    result = _compare(tmp_path, legacy_artifact, changed_result)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "UNEXPECTED resume.event_types" in result.stdout

    unexpected_session_field = copy.deepcopy(new)
    unexpected_session_field["session_keys"].append("unreviewed_field")
    result = _compare(tmp_path, copy.deepcopy(old), unexpected_session_field)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "UNEXPECTED session_keys" in result.stdout


def test_same_tree_read_twice_is_refused(tmp_path):
    """两侧 reader 是同一棵树时，差异为零是**恒真**，不是证据。"""
    both = _report(tree=CURRENT, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
    result = _compare(tmp_path, copy.deepcopy(both), copy.deepcopy(both))
    assert result.returncode == 2, "同树自比必须拒收：\n" + result.stdout + result.stderr
    assert "同一棵树" in result.stdout


def test_old_side_must_be_the_tree_that_wrote_the_vault(tmp_path):
    """「旧数据」三个字的授权来自造库的那棵树：旧侧不是 seeder 时它没资格当基线。"""
    stranger = _report(tree="/private/tmp/p10-third-tree", reader="640cfb4", event_types=list(_BASE_EVENTS),
                       engine=None)
    current = _report(tree=CURRENT, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
    result = _compare(tmp_path, stranger, current)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "造库" in result.stdout


def test_drifted_conditions_are_refused(tmp_path):
    """两棵树跑的桩内容不一样时，比出来的一致什么都说明不了 —— 必须先拒收。"""
    old = _report(tree=SEEDER, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
    new = _with(_report(tree=CURRENT, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None),
                {"conditions.stub.text": "换了一句正文"})
    result = _compare(tmp_path, old, new)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "条件" in result.stdout


def test_planted_regressions_each_turn_the_diff_red(tmp_path):
    """一条差分门禁若认不出这些形状，它就是在给「不退化」盖章。"""
    old = _report(tree=SEEDER, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)

    def new_tree(**over):
        doc = _report(tree=CURRENT, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
        doc = _with(doc, {"resume.event_types": doc["resume"]["event_types"] + ["assistant_message_delta"],
                          "resume.frame_events": doc["resume"]["frame_events"] + ["assistant_message_delta"]})
        return _with(doc, over)

    cases = {
        "会话少了一条": {"session_count": 1},
        "审批卡不再挂起": {f"sessions.{PENDING_SESSION}.was_pending": False},
        "审批事件读没了": {f"sessions.{PENDING_SESSION}.event_types":
                          [e for e in _BASE_EVENTS if e != "approval_required"]},
        "恢复后工具落了两笔": {"resume.event_types": ["run_queued", "run_started", "tool_finished",
                                              "tool_finished", "assistant_message_completed", "run_finished",
                                              "assistant_message_delta"]},
        "会话被改名": {f"sessions.{PENDING_SESSION}.detail_keys": ["id", "title"]},
        "memory 行数变了": {"resume.memory_rows": 2},
        "候选记忆行数变了": {"resume.candidate_rows": 2},
        "续跑终态不是 succeeded": {"resume.turn_status": "outcome_unknown"},
    }
    for label, over in cases.items():
        result = _compare(tmp_path, copy.deepcopy(old), new_tree(**over))
        assert result.returncode == 1, f"{label} 没有被判为意料之外：\n{result.stdout}{result.stderr}"
        assert "UNEXPECTED" in result.stdout, label
    assert "意料之外的差异 1 条" in result.stdout, "最后一条用例只该差一格：差分不能顺手吞掉别的东西"


def test_conditions_block_reports_what_the_reader_actually_did(tmp_path):
    """读侧的桩配置必须是**记下来的**，不是手写的旁白：旁白曾经写着「一笔 propose_agent_memory」，
    而 read() 实际传的是空计划。验收文档引用 conditions 时不该读到一句假话。"""
    source = SCRIPT.read_text(encoding="utf-8")
    assert '"tool_plan": "一笔' not in source, "conditions.stub 又变回手写旁白了"
    read_body = source.split("def read(")[1]
    call = re.search(r"StubProvider\(text=(\w+), tool_plan=(\w+)", read_body)
    assert call, "read() 传给桩的那两个值得是有名字的变量，否则没法证明记录的就是它"
    text_name, plan_name = call.groups()
    recorded = re.search(r'"stub": \{([^{}]*)\}', read_body)
    assert recorded and f'"tool_plan": {plan_name}' in recorded.group(1) \
        and f'"text": {text_name}' in recorded.group(1), \
        "conditions.stub 要从真正传给 StubProvider 的那两个变量里记"


def test_same_vault_is_proved_by_the_seed_block_not_by_wishful_reading(tmp_path):
    """「两棵树读同一份库」这句话要有格能证：库身份记在 conditions.seed 里，端口/会话 id 一旦
    来自两份不同的种子，条件整块就不相等，差分必须先拒收。"""
    old = _report(tree=SEEDER, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None)
    new = _with(_report(tree=CURRENT, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None),
                {"conditions.seed.quiet_session": "agent_session_其它那份库"})
    result = _compare(tmp_path, old, new)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "条件" in result.stdout
    assert "seed" in result.stdout


def test_the_rerequest_allowance_only_covers_the_measured_shape(tmp_path):
    """允许规则第 2 条（本轮实测到的）：批准续跑时旧树会为**同一笔**工具调用再发一次
    `tool_requested`，新树从 checkpoint 重建批次后直接执行、只发一次。

    2026-09-23 那次跨树实测的形状：旧 17 条 / 新 17 条，两侧 `tool_finished` 各 1 次，id 配对的
    三格（orphan / unanswered / finished_twice）两侧都是空。这条允许一旦写宽，「那一笔请求到底
    还在不在」就没人看着了 —— 所以把它的越界形状逐个钉红。
    """
    def pair(requested, finished, **dirty):
        return {"requested": requested, "finished": finished,
                "orphan_finished": dirty.get("orphan", []),
                "unanswered_requested": dirty.get("unanswered", []),
                "finished_twice": dirty.get("twice", [])}

    old = _with(_report(tree=SEEDER, reader="640cfb4", event_types=list(_BASE_EVENTS), engine=None), {
        "resume.tool_pairing": pair(["call_legacy_mem", "call_legacy_mem"], ["call_legacy_mem"]),
    })

    def new_tree(**over):
        doc = _report(tree=CURRENT, reader="9c1d2e3", event_types=list(_BASE_EVENTS), engine="core")
        doc = _with(doc, {
            "resume.event_types": doc["resume"]["event_types"] + ["assistant_message_delta"],
            "resume.frame_events": doc["resume"]["frame_events"] + ["assistant_message_delta"],
            "resume.tool_pairing": pair(["call_legacy_mem"], ["call_legacy_mem"]),
        })
        return _with(doc, over)

    result = _compare(tmp_path, old, new_tree())
    assert result.returncode == 0, "实测到的那个形状必须被接住：\n" + result.stdout + result.stderr
    assert "同一笔请求不再重复登记 1 次" in result.stdout

    violations = {
        "整笔请求不见了": _with(new_tree(), {
            "resume.tool_pairing": pair([], ["call_legacy_mem"])}),
        "完成的那一笔不见了": _with(new_tree(), {
            "resume.tool_pairing": pair(["call_legacy_mem"], []),
            "resume.event_types": [e for e in new_tree()["resume"]["event_types"] if e != "tool_finished"],
            "resume.frame_events": [e for e in new_tree()["resume"]["frame_events"] if e != "tool_finished"]}),
    }
    for label, doc in violations.items():
        result = _compare(tmp_path, copy.deepcopy(old), doc)
        assert result.returncode == 1, f"{label} 竟被判为允许：\n{result.stdout}"
        assert "UNEXPECTED" in result.stdout, label

    # 两侧都挂着孤儿时，「少一次重发」不能继续被豁免：配对不干净就没有资格谈允许。
    dirty_old = _with(copy.deepcopy(old), {"resume.tool_pairing":
                                          pair(["call_legacy_mem", "call_legacy_mem"], ["call_legacy_mem"],
                                               orphan=["call_legacy_mem"])})
    dirty_new = _with(new_tree(), {"resume.tool_pairing":
                                   pair(["call_legacy_mem"], ["call_legacy_mem"], orphan=["call_legacy_mem"])})
    result = _compare(tmp_path, dirty_old, dirty_new)
    assert result.returncode == 1, "配对不干净时豁免不该生效：\n" + result.stdout
    assert "同一笔请求不再重复登记" not in result.stdout

    # 同一件事在**类型那一格**也要有牙：id 格与配对三格两侧完全相等（挂着同一份孤儿），
    # 只有旧树多一条重发的 tool_requested —— 没有 pairing_clean 这道门，这条就会悄悄走过去。
    dirty = pair(["call_legacy_mem", "call_legacy_mem"], ["call_legacy_mem"], orphan=["call_legacy_mem"])
    rereq_old = _with(copy.deepcopy(old), {
        "resume.tool_pairing": dirty,
        "resume.event_types": old["resume"]["event_types"] + ["tool_requested"],
        "resume.frame_events": old["resume"]["frame_events"] + ["tool_requested"]})
    rereq_new = _with(new_tree(), {"resume.tool_pairing": dirty})
    result = _compare(tmp_path, rereq_old, rereq_new)
    assert result.returncode == 1, "类型格的重发豁免绕过了 pairing_clean 这道门：\n" + result.stdout
    assert "重发" not in result.stdout, result.stdout

    # 只差顺序不算一样：允许规则只按重数放行，同一格重数相同、顺序不同时必须判红。
    reordered = _with(new_tree(), {"resume.event_types": list(reversed(old["resume"]["event_types"]))})
    result = _compare(tmp_path, old, reordered)
    assert result.returncode == 1, "顺序被换、重数不变，必须判红：\n" + result.stdout
    assert "UNEXPECTED resume.event_types" in result.stdout, result.stdout
