"""0.6.0 P08 第 4 片：三格故障窗口在 core 路径上的行为。

计划 §5.2 点名的窗口里，宿主侧（`tests/test_agent_durability.py`）已经覆盖了重启领用、重复
决定 CAS、迟到 attempt 不许改写 unknown、unknown 不自动重试这些。这里补的是**换到 core 路径
之后**才暴露的三格，因为它们的关系跨了三个模块（网关 / journal / 投影）：

* 作者按了停止之后，**还没开始**的写不许开始 —— 而且要在账本里留下「没开始」这件事，
  不能靠 handler 自觉（今天只有 `run_bash` 自己看 `is_cancelled`）。
* lease 掉了的 worker 把写做没做都不清楚时，账本必须停在**未知**，恢复把它报成 unknown，
  而不是被一个迟到回调写成 applied/failed。
* 反过来，写**已经落下去**然后取消才到：那一笔就是 applied。把真实落盘的写降级成 failed
  或 unknown，等于让作者再按一次「重试」去写第二遍。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import BaseModel

from backend.agent_core.cancellation import CancellationToken
from backend.agent_runtime.checkpoint import resume_suspended_turn
from backend.agent_runtime.event_projection import EventProjector
from backend.agent_runtime.tools import run_gateway_tool
from backend.agent_store import AgentStore
from backend.agent_tool_outcomes import ToolCancelled
from backend.agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition
from backend.story_state import StoryStateStore


class _WriteArgs(BaseModel):
    path: str
    content: str = "x"


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


def _registry(handler):
    return AgentToolRegistry(
        [
            ToolDefinition(
                name="write_note",
                description="Write one workspace note.",
                args_model=_WriteArgs,
                category="workspace.write",
                access="mutate",
                requires_approval=True,
                handler=handler,
            )
        ]
    )


def _running_attempt(tmp_path, *, lease_seconds: float = 60.0):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="windows", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker-1", lease_seconds=lease_seconds)
    return story_store, journal, session, turn, claimed


def _context(tmp_path, journal, story_store, session, turn, claimed, **overrides):
    values = {
        "project_id": "alpha",
        "session_id": session["id"],
        "turn_id": turn["id"],
        "run_id": claimed["run_id"],
        "attempt_id": claimed["id"],
        "store": story_store,
        "notes_root": tmp_path,
        "workspace_root": tmp_path,
        "authorization_mode": "auto",
        "operation_journal": journal,
        "worker_id": "worker-1",
        "lease_token": claimed["lease_token"],
    }
    values.update(overrides)
    return AgentToolContext(**values)


# --- 取消：还没开始的写必须停下 --------------------------------------------------


def test_a_durable_cancel_stops_an_unstarted_write_on_the_core_path(tmp_path):
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path)
    started: list[str] = []

    async def handler(_ctx, args):
        started.append(args.path)
        (tmp_path / args.path).write_text("x", encoding="utf-8")
        return {"written": args.path}

    context = _context(
        tmp_path,
        journal,
        story_store,
        session,
        turn,
        claimed,
        is_cancelled=lambda: True,
    )

    with pytest.raises(ToolCancelled):
        _run(run_gateway_tool(_registry(handler), context, name="write_note", tool_call_id="c1", args={"path": "a.md"}))

    assert started == []
    assert not (tmp_path / "a.md").exists()
    assert journal.list_operations(turn_id=turn["id"]) == [], "没开始的写不留一条待对账的 operation"


def test_cancel_is_a_distinct_fact_from_a_failure_on_the_ledger(tmp_path):
    """取消不能伪装成 failed：`failed` 说的是「这笔尝试没落下去」，作者据此决定要不要重试。"""
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path)
    context = _context(tmp_path, journal, story_store, session, turn, claimed, is_cancelled=lambda: True)

    with pytest.raises(ToolCancelled) as caught:
        _run(run_gateway_tool(_registry(lambda _c, _a: {}), context, name="write_note", tool_call_id="c1", args={"path": "a.md"}))

    assert caught.value.kind == "cancelled"
    assert not (tmp_path / "a.md").exists()


def test_an_uncancelled_run_is_not_blocked_by_the_cancel_predicate(tmp_path):
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path)
    context = _context(tmp_path, journal, story_store, session, turn, claimed, is_cancelled=lambda: False)

    result = _run(run_gateway_tool(_registry(lambda _c, _a: {"ok": True}), context, name="write_note", tool_call_id="c1", args={"path": "a.md"}))

    assert result["details"] == {"kind": "ok"}
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["applied"]


# --- lease 掉了：停在未知，不许被迟到回调改写 ----------------------------------


def test_a_stale_worker_leaves_the_operation_unknown(tmp_path):
    # lease 用真实秒数过期：拿假时钟测判据，等于没测。
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path, lease_seconds=1.0)
    time.sleep(1.1)
    assert journal.is_attempt_lease_valid(claimed["id"], worker_id="worker-1", lease_token=claimed["lease_token"]) is False
    context = _context(tmp_path, journal, story_store, session, turn, claimed)
    started: list[str] = []

    async def handler(_ctx, args):
        started.append(args.path)
        return {"written": args.path}

    with pytest.raises(Exception, match="lease"):
        _run(run_gateway_tool(_registry(handler), context, name="write_note", tool_call_id="c1", args={"path": "a.md"}))

    assert started == [], "掉 lease 的 worker 连执行都不该开始：它的写没有资格进账本"
    rows = journal.list_operations(turn_id=turn["id"])
    # 实测比预想更严：`planned → running` 那一步本身也带 lease 判据，所以掉 lease 的 worker
    # **连这笔都开不出来**，账本停在 planned。写没发生是事实，但恢复仍按未知处理（保守）。
    assert [row["status"] for row in rows] == ["planned"], (
        "掉 lease 的 worker 无权推进这笔的状态；也不能被结算成 applied/failed"
    )
    recovered = journal.recover_incomplete_turns()
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["outcome_unknown"]
    assert any(str(item["id"]) == turn["id"] for item in recovered) or recovered
    assert journal.has_unknown_mutating_operation(turn["id"]) is True


def test_a_cancelled_run_still_reads(tmp_path):
    """停止只拦**写**：读没有副作用，拦它只会让「取消后把已完成的工具结果配对送回模型」做不成。"""
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path)
    reads: list[str] = []
    reader = AgentToolRegistry(
        [
            ToolDefinition(
                name="read_note",
                description="Read one workspace note.",
                args_model=_WriteArgs,
                category="workspace.read",
                access="read",
                handler=lambda _c, args: (reads.append(args.path), {"content": "x"})[1],
            )
        ]
    )
    context = _context(tmp_path, journal, story_store, session, turn, claimed, is_cancelled=lambda: True)

    result = _run(run_gateway_tool(reader, context, name="read_note", tool_call_id="c1", args={"path": "a.md"}))

    assert reads == ["a.md"]
    assert result["details"] == {"kind": "ok"}


# --- 取消之后落地的写：证据优先，不降级 ----------------------------------------


def test_a_write_that_landed_before_the_cancel_stays_applied(tmp_path):
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path)
    token = CancellationToken(run_id=claimed["run_id"])

    async def handler(_ctx, args):
        (tmp_path / args.path).write_text("落下去了", encoding="utf-8")
        token.cancel("作者按了停止")  # 取消正好落在写之后、结算之前
        return {"written": args.path}

    context = _context(tmp_path, journal, story_store, session, turn, claimed, is_cancelled=lambda: token.cancelled)

    result = _run(run_gateway_tool(_registry(handler), context, name="write_note", tool_call_id="c1", args={"path": "a.md"}))

    assert result["details"] == {"kind": "ok"}
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["applied"], (
        "已经落盘的写就是 applied：降级成 failed/unknown 会诱使作者重试同一个文件"
    )
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "落下去了"


def test_a_late_redelivery_after_a_cancel_never_writes_the_same_call_twice(tmp_path):
    """取消之后进程重启、同一笔又被送回来：账本短路成原结果，不重跑副作用。

    这是恢复路径（`plan_resume` 的重放）依赖的底层事实 —— 就算快照判据漏了一次，
    ledger 这一层也不能让同一个 operation 落两次笔。
    """
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path)
    writes: list[str] = []

    async def handler(_ctx, args):
        writes.append(args.content)
        (tmp_path / args.path).write_text(args.content, encoding="utf-8")
        return {"written": args.path, "content": args.content}

    registry = _registry(handler)
    context = _context(tmp_path, journal, story_store, session, turn, claimed)
    args = {"path": "a.md", "content": "第一次"}

    first = _run(run_gateway_tool(registry, context, name="write_note", tool_call_id="c1", args=args))
    second = _run(run_gateway_tool(registry, context, name="write_note", tool_call_id="c1", args=args))

    assert writes == ["第一次"]
    assert second["content"] == first["content"]
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["applied"]
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "第一次"


def test_a_changed_payload_on_a_reused_call_id_is_a_different_write(tmp_path):
    """短路键含参数指纹（P08#1）：换个内容就是另一笔写，必须真的再动一次手。"""
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path)
    writes: list[str] = []

    async def handler(_ctx, args):
        writes.append(args.content)
        return {"written": args.content}

    registry = _registry(handler)
    context = _context(tmp_path, journal, story_store, session, turn, claimed)

    _run(run_gateway_tool(registry, context, name="write_note", tool_call_id="c1", args={"path": "a.md", "content": "一"}))
    _run(run_gateway_tool(registry, context, name="write_note", tool_call_id="c1", args={"path": "a.md", "content": "二"}))

    assert writes == ["一", "二"]
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["applied", "applied"]


def test_losing_the_lease_after_the_write_lands_stays_unsettled(tmp_path):
    """写落下去之后 lease 才掉：这一笔**不结算**。账本宁可停在未知，也不让一个已经不持有
    lease 的 worker 往别人可能接手的那笔上写结论。"""
    story_store, journal, session, turn, claimed = _running_attempt(tmp_path, lease_seconds=1.0)
    token = CancellationToken(run_id=claimed["run_id"])

    async def handler(_ctx, args):
        (tmp_path / args.path).write_text("落下去了", encoding="utf-8")
        time.sleep(1.1)  # 写完之后 lease 过期
        return {"written": args.path}

    context = _context(tmp_path, journal, story_store, session, turn, claimed)

    with pytest.raises(Exception, match="lease"):
        _run(run_gateway_tool(_registry(handler), context, name="write_note", tool_call_id="c1", args={"path": "a.md"}))

    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "落下去了"
    # 实测：执行前 lease 还在，所以笔已经开成 `running`；写落完之后 lease 过期，结算被拒 ——
    # 停在 running 就是「写可能已发生而结果没记账」那一格，恢复负责把它报成 unknown。
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["running"]
    journal.recover_incomplete_turns()
    assert journal.has_unknown_mutating_operation(turn["id"]) is True, "真实落盘 + 没记账 = unknown，让作者先核对工作区"


def test_the_projector_reports_cancellation_without_inventing_a_duration(tmp_path):
    """P09 接线时最容易走偏的一件小事：时长要用宿主那次 run 的时钟。"""
    projector = EventProjector(started_at=time.monotonic() - 2.0)
    projector.note_request(None)

    payload = projector.usage_payload()

    assert 1_900 <= payload["duration_ms"] <= 2_600
    assert payload["requests"] == 1
    assert payload["input_tokens"] is None
