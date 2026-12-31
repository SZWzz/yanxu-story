"""0.6.0 P09 第 1 片：旧 PydanticAI 历史 → 中立 envelope 的 codec。

夹具是 P01 从真实跑出来的 6 份库快照（`docs/implementation/fixtures/p01-history/`），
不是手写的样本 —— 本文件里所有断言的分拣数都直接从夹具的原始 JSON 现算，避免我把
「我以为的形状」写成第二个真相。

三条最容易在迁移里悄悄丢东西的地方，各有用例：

* **pending 那一批不在 `message_history_json` 里**（`scenario-interaction-expired` 的
  `before_sweep` 会话历史是空的，批次只在 `turns.pending_json` + interaction 行里）。
  只读 history 的实现在这里必然丢审批。
* **重试提示不等于工具结果**。§5.3 点名「不混淆 retry prompt 与真实 tool result」，
  所以怎么归类必须显式记录，不能悄悄改写。
* **证明不了安全的就阻塞**，并把原因写出来：未知的 part_kind、`outcome_unknown`/`running`
  的 operation、pending 却没批次 —— 保持原状态可读，不静默完成。
"""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path

import pytest

from backend.agent_runtime.history import (
    HISTORY_SCHEMA_VERSION,
    MigrationBlocked,
    migrate_history,
)

# 默认读**可提交副本**，不读原件：原件 `docs/implementation/fixtures/` 不进版本库（里面有
# 一次性租约串和机器绝对路径），默认指过去就等于让干净检出里这 15 条用例一起报
# FileNotFoundError —— 而"本地绿、clone 红"是本轮最不该再犯的那种错。
# 想跑原件（生成侧、带确定性变换校验）用 `STORYIDE_FIXTURE_DIR=docs/implementation/fixtures/p01-history`。
FIXTURES = (Path(os.environ["STORYIDE_FIXTURE_DIR"]).expanduser()
            if os.environ.get("STORYIDE_FIXTURE_DIR")
            else Path(__file__).resolve().parents[2] / "docs" / "implementation" / "fixtures-for-commit" / "p01-history")
SCENARIOS = sorted(path.name for path in FIXTURES.glob("scenario-*.json"))


def _scenario(name: str, snapshot: str = "final"):
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    snaps = data["snapshots"]
    label = snapshot if snapshot in snaps else sorted(snaps)[-1]
    rows = snaps[label]["rows"]
    return data, rows


def _rows_to_args(rows):
    """把库快照喂给 codec：它只吃行，不吃 sqlite，也不吃我自己造的假数据。"""
    return {
        "session": rows["agent_v2_sessions"][0],
        "turns": rows["agent_v2_turns"],
        "attempts": rows["agent_v2_attempts"],
        "interactions": rows["agent_v2_interactions"],
        "operations": rows["agent_v2_operations"],
    }


def _legacy_inventory(history_json: str) -> Counter:
    inventory: Counter = Counter()
    for part in json.loads(history_json or "[]"):
        inventory[str(part.get("kind"))] += 1
        for sub in part.get("parts") or []:
            inventory[f"part:{sub.get('part_kind')}"] += 1
    return inventory


# --- 全部夹具：形状与安全 ----------------------------------------------------


def test_every_scenario_fixture_is_present_and_hashed():
    """6 份缺一不可；少了任何一格，下面那批用例就在替不存在的东西背书。"""
    assert len(SCENARIOS) == 6, SCENARIOS
    manifest = json.loads((FIXTURES / "_manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["files"]) == set(SCENARIOS)
    import hashlib

    for name, digest in manifest["files"].items():
        raw = (FIXTURES / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            # 对不上只有一种合法情况：这是 scripts/prepare_commit_fixtures.py 生成的**清理版**
            # （脱敏过的可提交副本）。它自带原件的 sha256，那就核原件 —— 目的是"我读的还是
            # P01 当初审过的那一份内容"，而不是"文件字节必须等于清单"。
            # 两个哈希都对不上才是真被改过，所以下面两条断言一起把这条缝堵死。
            provenance = json.loads(raw.decode("utf-8")).get("_provenance") or {}
            assert provenance.get("original_sha256") == digest, (
                f"{name} 与 P01 清单不符，也不是带来源印记的清理版：夹具被改过，本文件全部结论要重跑")
            assert provenance.get("generator") == "scripts/prepare_commit_fixtures.py", provenance


@pytest.mark.parametrize("name", SCENARIOS)
def test_migrating_twice_is_identical_and_touches_nothing(name):
    """「增量幂等升级」的字面验收：两遍结果逐字节相同，且旧原文一字未改。"""
    _data, rows = _scenario(name)
    args = _rows_to_args(rows)
    before = json.dumps(args, ensure_ascii=False, sort_keys=True)

    first = migrate_history(**args)
    second = migrate_history(**args)

    assert json.dumps(first.to_record(), sort_keys=True) == json.dumps(second.to_record(), sort_keys=True)
    assert json.dumps(args, ensure_ascii=False, sort_keys=True) == before, "codec 只读；改库的是 migrate_session"


@pytest.mark.parametrize("name", SCENARIOS)
def test_envelope_declares_its_version_and_source_engine(name):
    _data, rows = _scenario(name)
    result = migrate_history(**_rows_to_args(rows))

    assert result.schema_version == HISTORY_SCHEMA_VERSION >= 1
    assert result.source_engine == "pydantic-ai"
    assert result.engine_id == "storyide-agent-core"


@pytest.mark.parametrize("name", SCENARIOS)
def test_no_model_visible_message_loses_a_tool_call_or_a_result(name):
    """每个 tool-call 都要有一个配对的 toolResult；每个 user-prompt 都还在。"""
    _data, rows = _scenario(name)
    history_json = rows["agent_v2_sessions"][0]["message_history_json"]
    inventory = _legacy_inventory(history_json)
    result = migrate_history(**_rows_to_args(rows))

    roles = Counter(message["role"] for message in result.messages)
    tool_calls = sum(
        1
        for message in result.messages
        for block in message.get("content") or []
        if isinstance(block, dict) and block.get("type") == "toolCall"
    )
    assert tool_calls == inventory["part:tool-call"]
    assert roles["toolResult"] == inventory["part:tool-return"]
    assert roles["user"] == inventory["part:user-prompt"]
    assert roles["system"] == (1 if inventory["request"] else 0), "instructions 只成一条 system 消息，且在开头"
    assert not result.messages or result.messages[0]["role"] == "system"


def test_wire_only_fields_are_recorded_as_dropped_not_silently_removed():
    """§5.3：去掉 wire 专有信息要逐项记录，事后能对账。"""
    _data, rows = _scenario("scenario-provider-wire-approval.json")
    result = migrate_history(**_rows_to_args(rows))
    dropped = {item["field"] for item in result.dropped}

    assert {"provider_response_id", "provider_details", "finish_reason"} <= dropped
    blob = json.dumps(result.to_record(), ensure_ascii=False)
    for field in ("provider_details", "provider_response_id"):
        assert f'"{field}":' not in blob.replace('"field": "%s"' % field, "")


def test_usage_zero_is_a_reported_zero_and_missing_is_none():
    """夹具里 TestModel 报的是 output_tokens=0 —— 那是「报了 0」，迁移不许把它改成未知。"""
    _data, rows = _scenario("scenario-approval-pending.json")
    result = migrate_history(**_rows_to_args(rows))
    assistant_with_usage = [m for m in result.messages if m["role"] == "assistant" and m.get("usage")]

    assert assistant_with_usage, "夹具里有两次 response，usage 必须跟着过来"
    usage = assistant_with_usage[0]["usage"]
    assert usage["output"] == 0, "0 是事实，不是缺失"
    assert usage["cache_read"] == 0
    assert usage["cost"] is None, "没报费用就是未知"


def test_thinking_is_dropped_and_recorded_rather_than_carried_into_the_new_provider():
    """原始推理不进新引擎的请求，也不进浏览器；丢了没记录 = 事后没人知道少过什么。"""
    _data, rows = _scenario("scenario-plain-answer.json")
    result = migrate_history(**_rows_to_args(rows))

    def blocks(message):
        content = message.get("content")
        # system 消息的 content 是字符串（core 的形状就是这样）：不能拿它当块列表迭代。
        return content if isinstance(content, list) else []

    assert not any(
        block.get("type") == "thinking" for message in result.messages for block in blocks(message)
    )
    assert all(item["reason"] for item in result.dropped)


# --- pending 批次：不能只转最后一条文本 ----------------------------------------


def test_a_waiting_session_migrates_its_whole_pending_batch():
    """`before_sweep` 会话历史是空的，批次只在 `turns.pending_json` + interaction 行里。

    这是最容易「看起来迁移成功、其实把审批丢了」的形状。
    """
    _data, rows = _scenario("scenario-interaction-expired.json", snapshot="before_sweep")
    assert rows["agent_v2_sessions"][0]["message_history_json"] in ("", "[]", None)
    result = migrate_history(**_rows_to_args(rows))

    assert result.pending is not None
    item = result.pending["items"][0]
    assert item["tool_call_id"] == "p01-call-expired"
    assert item["tool_name"] == "write_file"
    assert item["args"] == {"path": "expired.md", "content": "x"}
    assert item["preview"] == {"operation": "write_file", "target": "expired.md"}
    assert item["version"] >= 1
    assert item["status"] == "pending"


def test_a_question_batch_keeps_its_metadata_and_answer_slot():
    _data, rows = _scenario("scenario-question-pending.json", snapshot="waiting")
    result = migrate_history(**_rows_to_args(rows))
    item = result.pending["items"][0]

    assert item["kind"] == "question"
    assert item["metadata"] == {"question": "a", "options": []}


def test_a_resolved_interaction_carries_the_author_decision_and_the_landed_result():
    """批准的决定 + 已经落盘的那笔结果都要进 envelope，恢复时不用重新问作者。"""
    _data, rows = _scenario("scenario-approval-pending.json")
    result = migrate_history(**_rows_to_args(rows))

    assert result.pending is None, "这个夹具最后一步已经跑完了"
    assert [outcome["tool_call_id"] for outcome in result.migrated_mutations] == ["pyd_ai_tool_call_id__write_file"]
    assert result.migrated_mutations[0]["status"] == "applied"
    assert result.migrated_mutations[0]["args_hash"], "决定绑的参数指纹不能丢"
    assert result.migrated_mutations[0]["result"]["after_hash"]


def test_an_approved_legacy_call_that_never_landed_is_still_owed():
    """批准了、可那一笔从没落地 —— 迁移之后它必须还欠着，否则没人会去执行它。

    旧库实测（`scripts/p10_legacy_vault_proof.py` 读侧 + P01 这份真实快照）：旧引擎在作者批准之后
    **原地**执行那一笔写，所以它留下的中间态是「interaction 已 resolved + `pending_json` 已清空 +
    operation 还没有」。新引擎第一次跑迁移就发生在这之后，于是 `_pending_batch` 只按
    `status == "pending"` 取行的话，重建出来的批次是**空的** —— 批准连带要执行的那笔调用
    在迁移记录里根本不存在，作者点过一次的事情 nobody owes。
    """
    _data, rows = _scenario("scenario-approval-pending.json", snapshot="after_decision")
    interaction = rows["agent_v2_interactions"][0]
    assert (interaction["status"], interaction["tool_call_id"]) == ("resolved", "pyd_ai_tool_call_id__write_file")
    assert rows["agent_v2_operations"] == [], "这份夹具量的就是「批了但没落地」，有 op 就没得测"
    assert not any(str(turn.get("pending_json") or "") for turn in rows["agent_v2_turns"])

    result = migrate_history(**_rows_to_args(rows))

    assert result.pending is not None, "批准过却没落地的调用必须还欠着"
    ids = [str(item["tool_call_id"]) for item in result.pending["items"]]
    assert ids == ["pyd_ai_tool_call_id__write_file"], ids
    assert result.pending["unexecuted_tool_call_ids"] == ("pyd_ai_tool_call_id__write_file",)
    item = result.pending["items"][0]
    assert item["args"] == {"path": "a", "content": "a"}, "参数只能来自 interaction 行那一份权威"
    assert item["args_hash"] == interaction["args_hash"]
    assert item["status"] == "resolved", "状态要如实带着：这是批过了的，不是还在等的"


def test_an_approved_call_that_already_landed_owes_no_second_execution():
    """同一笔写如果台账里已经有 `applied`，迁移不许把它再算成欠执行（那是二次落笔）。"""
    _data, rows = _scenario("scenario-approval-pending.json", snapshot="final")
    assert [op["status"] for op in rows["agent_v2_operations"]] == ["applied"]

    result = migrate_history(**_rows_to_args(rows))

    owed = [str(item["tool_call_id"]) for item in (result.pending["items"] if result.pending else [])]
    assert owed == [], f"已经落地的写不能被算成还欠着：{owed}"


@pytest.mark.parametrize("field", ["turn_id", "args_hash", "tool_name"])
def test_an_applied_operation_with_the_same_call_id_cannot_settle_another_approval(field):
    _data, rows = _scenario("scenario-approval-pending.json")
    operation = rows["agent_v2_operations"][0]
    operation[field] = "another-binding"

    pending = migrate_history(**_rows_to_args(rows)).pending
    assert pending is not None
    assert pending["unexecuted_tool_call_ids"] == (operation["tool_call_id"],)
    assert not pending["items"][0]["landed"]


@pytest.mark.parametrize("verdict", ["applied", "not_applied", "missing"])
def test_migrated_approval_requires_evidence_of_actual_application(verdict):
    _data, rows = _scenario("scenario-approval-pending.json")
    operation = rows["agent_v2_operations"][0]
    operation.update(status="reconciled", result_json=json.dumps({"reconciled_as": verdict}))
    if verdict == "missing":
        with pytest.raises(MigrationBlocked, match="unknown_operation"):
            migrate_history(**_rows_to_args(rows))
        return

    migrated = migrate_history(**_rows_to_args(rows))
    if verdict == "applied":
        assert migrated.pending is None
        assert len(migrated.migrated_mutations) == 1
    else:
        assert migrated.migrated_mutations == ()
        assert migrated.pending["unexecuted_tool_call_ids"] == (operation["tool_call_id"],)


def test_legacy_checkpoint_preserves_the_reconciliation_verdict():
    from backend.agent_runtime.checkpoint import checkpoint_from_legacy_batch

    items = [
        {"tool_name": "write_file", "tool_call_id": key, "args_hash": "args", "landed": [{
            "tool_call_id": key, "status": "reconciled", "result": {"reconciled_as": key},
        }]}
        for key in ("applied", "not_applied")
    ]
    checkpoint = checkpoint_from_legacy_batch(run_id="resume", batch={"items": items}, transcript=[])
    assert checkpoint.executed_tool_call_ids == ("applied",)
    assert checkpoint.unexecuted_tool_call_ids == ("not_applied",)


def test_a_rejected_interaction_is_not_recorded_as_an_executed_mutation(tmp_path):
    _data, rows = _scenario("scenario-rejected-interaction.json")
    result = migrate_history(**_rows_to_args(rows))

    assert result.migrated_mutations == (), "拒绝没有落盘：报成迁移过的写就是伪造一次执行"
    assert result.decisions[0]["decision"] == {"approved": False, "reason": "P01 样本：作者拒绝"}


# --- 阻塞：证明不了安全就不迁 --------------------------------------------------


def test_a_pending_batch_without_reconstructable_args_is_blocked():
    rows = _rows_to_args(_scenario("scenario-interaction-expired.json", snapshot="before_sweep")[1])
    turn = dict(rows["turns"][0])
    turn["pending_json"] = ""
    rows["turns"] = [turn]

    with pytest.raises(MigrationBlocked, match="missing_pending_batch"):
        migrate_history(**rows)


def test_an_unaccounted_mutation_blocks_the_migration():
    """`running`/`outcome_unknown` 的 operation = 写可能已经发生而结果没记账：不许悄悄标完成。"""
    rows = _rows_to_args(_scenario("scenario-approval-pending.json")[1])
    op = dict(rows["operations"][0])
    op["status"] = "outcome_unknown"
    rows["operations"] = [op]

    with pytest.raises(MigrationBlocked, match="unknown_operation"):
        migrate_history(**rows)


def test_an_unknown_part_kind_blocks_instead_of_guessing_a_role():
    rows = _rows_to_args(_scenario("scenario-plain-answer.json")[1])
    session = dict(rows["session"])
    history = json.loads(session["message_history_json"])
    history[0]["parts"].append({"part_kind": "voice-prompt-from-the-void", "content": "?"})
    session["message_history_json"] = json.dumps(history, ensure_ascii=False)
    rows["session"] = session

    with pytest.raises(MigrationBlocked, match="voice-prompt-from-the-void"):
        migrate_history(**rows)


def test_a_blocked_migration_reports_why_and_keeps_the_legacy_rows_readable():
    rows = _rows_to_args(_scenario("scenario-interaction-expired.json", snapshot="after_sweep")[1])
    result = None
    try:
        result = migrate_history(**rows)
    except MigrationBlocked as blocked:
        pytest.fail(f"过期夹具应给出 blocked 结果而不是抛错：{blocked}")

    assert result.status == "blocked"
    # 具体到那一格：挡住续跑的是**已过期审批**本身，不是回合状态。
    # 只写 `in {…}` 会让「看错了格子」的变异活下来（H7 第一轮就是这么留的）。
    assert result.reason == "expired_interaction", result.reason
    assert result.legacy_preserved is True
    assert result.pending is None and result.messages == (), "阻塞时不产出半份 envelope：调用方要么拿到完整迁移，要么拿到原因"


def test_a_retry_prompt_is_never_presented_as_a_successful_tool_result():
    """§5.3 点名的一条：重试提示归类必须显式，不能和真实工具结果混成一件事。"""
    rows = _rows_to_args(_scenario("scenario-plain-answer.json")[1])
    session = dict(rows["session"])
    history = json.loads(session["message_history_json"])
    history.append(
        {
            "kind": "request",
            "instructions": "x",
            "parts": [
                {
                    "part_kind": "retry-prompt",
                    "tool_name": "read_chapter",
                    "tool_call_id": "call-9",
                    "content": "参数不对，重来",
                }
            ],
        }
    )
    session["message_history_json"] = json.dumps(history, ensure_ascii=False)
    rows["session"] = session

    result = migrate_history(**rows)
    retry = [m for m in result.messages if m["role"] == "toolResult" and m["tool_call_id"] == "call-9"]

    assert len(retry) == 1
    assert retry[0]["is_error"] is True, "重试提示是错误事实，不是成功结果"
    assert {"part_kind": "retry-prompt", "rewritten_to": "toolResult(is_error)"} in result.rewritten
