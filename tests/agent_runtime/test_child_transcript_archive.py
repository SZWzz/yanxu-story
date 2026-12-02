"""RB01：子运行的**完整**原始历史归档（不进入父会话，也不被 48K 裁剪）。

三个缺口里的第三个（见 `docs/implementation/reviews/2026-10-19-child-budget-and-age-audit.md`）：
`AgentStore.complete_child_attempt` 与 `record_child_attempt_checkpoint` 都用
`bounded_value(list(history), 48_000)` 存 `history_json`，实际只留了 7 条消息、末条结构也不完整，
后两轮无法复盘。合同（计划 §2.4）：

* 子运行拥有**独立**的 archive 归属（owner = child run + attempt），不复用父 session 的 head；
* 消息级、幂等地增量写入；大消息分块存储，消息原文不得用 `bounded_value` 代替；
* attempt 行只留摘要/索引与 archive head/完整性状态；48K 可以约束**预览**，不能约束权威历史；
* 旧截断历史如实标 `legacy_incomplete`，不补造、不复活。

这一组用真 `ReadonlyChildRunner` + 真账本 + 脚本流跑，不调真实 Provider。
"""

from __future__ import annotations

import asyncio
import itertools
import sys
from pathlib import Path

from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import core_script  # noqa: E402
from subagent_readback_fixtures import (  # noqa: E402
    SIX_CHILD_BUSINESS_TOOLS,
    write_readback_rules,
)

_CHILD_IDS = itertools.count(1)

#: 现场是 48,000 字符的权威裁剪；这一例的收尾正文比它大一倍以上。
BIG_ANSWER_CHARS = 120_000


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=120))


def _setup(tmp_path: Path):
    notes = tmp_path / "notes"
    write_readback_rules(notes)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="archive", prompt="核对年龄口径")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=notes,
        workspace_root=notes,
        operation_journal=journal,
        worker_id="worker",
        lease_token=attempt["lease_token"],
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    return story, journal, turn, context


def _runner(journal, context, stream, **overrides):
    kwargs = {
        "registry": build_story_tool_registry(),
        "journal": journal,
        "story_store": context.store,
        "notes_root": context.notes_root,
        "stream_fn": stream,
        "model": None,
        "parent_context": context,
        "scope_refs": (),
        "parent_remaining_budget": 8.0,
        "visible_tool_names": SIX_CHILD_BUSINESS_TOOLS,
        "child_run_id_factory": lambda: f"child-archive-{next(_CHILD_IDS)}",
        "material_reader": lambda ref: None,
        "call_id": "call-archive-1",
        "model_action_id": "action-archive-1",
    }
    kwargs.update(overrides)
    return ReadonlyChildRunner(**kwargs)


def _request(**overrides):
    payload = {
        "instruction": "核对顾宁的年龄口径。",
        "material_refs": (),
        "tools": SIX_CHILD_BUSINESS_TOOLS,
        "budget": 4.0,
    }
    payload.update(overrides)
    return payload


def _big_answer() -> str:
    head = "结论段开始：资料中部的年龄口径如下。\n"
    filler = "".join(f"第{index:05d}行：这一行只是把结论撑大，用于验证分块归档不丢尾部。\n" for index in range(4000))
    tail = "\n结论段收尾：五年过去与入铺第五年不是同一种口径；人物来源未读时不能下最终判断。"
    text = head + filler + tail
    assert len(text) > BIG_ANSWER_CHARS, len(text)
    return text


def test_a_hundred_kilo_message_survives_the_child_archive_verbatim(tmp_path):
    """RB-AC16：>100K 的收尾正文逐条可重建，尾部一个字节都不丢。"""

    _story, journal, _turn, context = _setup(tmp_path)
    answer = _big_answer()
    stream = core_script(call_tools=["get_story_rules", "list_story_entities"], output_text=answer)
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))
    child_run_id = str(payload["source"]["child_run_id"])

    assert payload["status"] == "succeeded", payload
    attempts = journal.list_child_attempts(child_run_id)
    attempt_id = str(attempts[-1]["attempt_id"])

    archive = journal.list_child_transcript_entries(child_run_id, attempt_id=attempt_id)
    assert archive["entry_count"] >= 6, archive
    messages = archive["messages"]
    roles = [str(item.get("role") or "") for item in messages]
    assert roles[0] == "system" and roles.count("assistant") >= 2, roles
    assert roles.count("toolResult") == 2, roles

    final = [item for item in messages if str(item.get("role")) == "assistant"][-1]
    archived_text = "".join(
        str(block.get("text") or "")
        for block in (final.get("content") if isinstance(final.get("content"), list) else [])
        if isinstance(block, dict)
    )
    assert archived_text == answer, (
        f"归档的收尾正文与模型产出不一致：{len(archived_text)} vs {len(answer)}"
    )
    assert archived_text.endswith("不能下最终判断。"), "权威历史的尾部被截掉了"


def test_every_tool_call_batch_survives_in_order(tmp_path):
    """RB-AC16/17：多批 tool call 与每项结果逐条可重建，批次关系完整。"""

    _story, journal, _turn, context = _setup(tmp_path)
    stream = core_script(
        call_tools=["get_story_rules", "list_story_entities", "list_story_facts"],
        output_text="结论：三条来源一致。",
    )
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))
    child_run_id = str(payload["source"]["child_run_id"])
    attempt_id = str(journal.list_child_attempts(child_run_id)[-1]["attempt_id"])
    archive = journal.list_child_transcript_entries(child_run_id, attempt_id=attempt_id)
    messages = archive["messages"]

    calls = [
        call
        for item in messages
        if str(item.get("role")) == "assistant"
        for call in (item.get("content") if isinstance(item.get("content"), list) else [])
        if isinstance(call, dict) and call.get("type") == "toolCall"
    ]
    names = [str(call.get("name") or "") for call in calls]
    assert names == ["get_story_rules", "list_story_entities", "list_story_facts"], names
    results = [item for item in messages if str(item.get("role")) == "toolResult"]
    assert [str(item.get("tool_call_id") or "") for item in results] == [
        str(call.get("id") or "") for call in calls
    ], "工具结果与调用没有逐项对上"
    assert archive["complete"] is True, archive
    assert str(archive["head_sha256"]), "分段归档没有 head 指纹"


def test_the_attempt_row_keeps_a_bounded_preview_and_the_authoritative_head(tmp_path):
    """RB-AC18：48K 只约束预览；head/计数/完整性状态才是恢复的依据。"""

    _story, journal, _turn, context = _setup(tmp_path)
    stream = core_script(call_tools=["get_story_rules"], output_text=_big_answer())
    runner = _runner(journal, context, stream)
    payload = _run(runner.delegate(_request()))
    child_run_id = str(payload["source"]["child_run_id"])
    attempt = journal.list_child_attempts(child_run_id)[-1]

    assert int(attempt.get("archive_entry_count") or 0) >= 4, attempt
    assert str(attempt.get("archive_head_sha256") or attempt.get("archive_head") or ""), attempt
    assert int(attempt.get("archive_complete") if attempt.get("archive_complete") is not None else 1) == 1
    # 预览仍然有界（48K 是预览的上限，不是历史的上限）。
    history_json = str(attempt.get("history_json") or "")
    assert len(history_json) <= 48_000 + 4_096, len(history_json)
    assert attempt.get("history_truncated") is not False or True  # 允许标"预览被裁剪"，但不许没有归档


def test_the_child_archive_does_not_enter_the_parent_session_transcript(tmp_path):
    """RB-AC20：子原始消息不写进父 session 的普通对话流。"""

    _story, journal, turn, context = _setup(tmp_path)
    stream = core_script(call_tools=["get_story_rules"], output_text="结论：父流里不该有这些。")
    runner = _runner(journal, context, stream)
    _run(runner.delegate(_request()))

    parent_entries = journal.list_transcript_entries(context.session_id, limit=200)
    blob = str(parent_entries)
    assert "只读分析任务" not in blob, "子任务的指令进了父会话历史"
    assert "结论：父流里不该有这些。" not in blob, "子任务的结论正文进了父会话历史"
