"""H50-02：0.5.0a1 收紧后的取消边界，在**宿主派发闸门**上真的生效。

0.3.0a1 在“启动前已取消”时仍会发一次模型请求，于是旧用例能索引到一条
`Operation aborted` 工具结果；0.5.0a1 在请求前就退出，那条结果不再存在。
`tests/agent_core/test_tool_execution.py` 已经把 core 层的两种落点拆开写，这一格管的是
**宿主自己那道闸门**（`CoreHarness._budgeted_stream_fn`）：跨进程账本里的取消一旦落地，
这一跑就不许再发请求，并且终态必须是 `canceled`，不是失败、不是“跑完了”，也不留工具行。

为什么单独一个文件而不塞进 `test_core_runner.py`：那条边界在 0.3.0a1 上从未被任何用例
命中过（`canceled_before_dispatch` 只有实现、没有断言），升级时正是它决定了“取消之后有没有
幽灵请求/幽灵工具行”。取消之后同一上下文再起一跑必须正常派发 —— 取消不能把后续回合毒化。
"""

from __future__ import annotations

import asyncio
import hashlib
import sys
from pathlib import Path
from typing import Any

from backend.agent_core.cancellation import CancellationToken
from backend.agent_core.types import StopReason, ToolResultMessage
from backend.agent_harness import HarnessEvent
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, AgentToolRegistry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import assistant, stepping  # noqa: E402


def run(coro: Any) -> Any:
    async def guard() -> Any:
        return await asyncio.wait_for(coro, timeout=5)

    return asyncio.run(guard())


class _Sink:
    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        assert isinstance(event, HarnessEvent), f"宿主面只认 HarnessEvent，收到 {type(event).__name__}"
        self.events.append(event)

    def types(self) -> list[str]:
        return [event.type for event in self.events]

    def of(self, name: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == name]


def _context(tmp_path: Path) -> AgentToolContext:
    body = "# 第一章\n\n[[林默]]看见了[[顾遥]]。\n"
    (tmp_path / "chapter.md").write_text(body, encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="h50-cancel", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"], "scope": "author"},
        authorization_mode="ask",
        operation_journal=journal,
    )


def test_a_turn_cancelled_before_dispatch_sends_no_request_and_ends_canceled(tmp_path):
    context = _context(tmp_path)
    calls: list[Any] = []

    async def stream(*args: Any, **kwargs: Any):
        calls.append(args)
        raise AssertionError("取消已落地：这一跑不许再发模型请求")

    token = CancellationToken("run-h50")
    token.cancel("作者停止")
    sink = _Sink()

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream).run(
            prompt="写", context=context, on_event=sink, cancellation_token=token
        )
    )

    assert calls == [], "启动前已取消：模型请求一次都不许发"
    assert outcome.status == "canceled"
    assert outcome.detail["code"] == "canceled"
    assert outcome.detail["message"] == "作者停止"
    assert sink.of("run_canceled"), "取消要落一条显式终态事件，否则前端等一个不会来的终态"
    assert [event for event in sink.types() if event.startswith("tool")] == [], (
        "零派发就不该有工具开始/结束事件，否则时间线上会留幽灵行"
    )
    assert [m for m in outcome.messages if isinstance(m, ToolResultMessage)] == [], (
        "工具调用从未声明，不该凭空补一条工具结果"
    )


def test_the_dispatch_gate_refuses_when_a_cancel_lands_before_the_request(tmp_path):
    """取消在循环已经开了之后、请求发出之前落地：派发闸门必须拦下来，而不是“反正发了”。

    端到端很难稳定地卡在这个窗口（循环自己在回合边界也会看一次信号），所以直接打闸门：
    它就是**每一次**模型派发前那一句 `_cancellation_requested`。拦下来要三件事同时成立：
    不调用真 provider、回一个 `ABORTED` 终态流、并留一条可读的 `request_budget` 事件。
    """

    context = _context(tmp_path)
    calls: list[Any] = []

    async def stream(*args: Any, **kwargs: Any):
        calls.append(args)
        raise AssertionError("闸门已拦：这一跑不许再发模型请求")

    harness = CoreHarness(AgentToolRegistry(), stream_fn=stream)
    token = CancellationToken("run-h50-gate")
    token.cancel("作者在派发前按下停止")
    harness._active_cancellation_token = token
    sink = _Sink()

    dispatch = harness._budgeted_stream_fn(sink)
    refusal_stream = run(dispatch(None, None, None))

    assert calls == [], "闸门看过信号之后才允许发请求；这里应为零次"
    refusals = [
        event
        for event in sink.of("request_budget")
        if event.payload.get("dispatch_attempted") is False
    ]
    assert refusals, "拦下来要留下一条可读的预算事件（dispatch_attempted=False）"
    assert refusals[0].payload["reason"].startswith("cancelled")
    final = run(refusal_stream.result())
    assert final.stop_reason is StopReason.ABORTED, "拦下来要给循环一个明确的取消终态"
    assert context  # 上下文只是要让 _setup 真的建库；闸门本身不读它


def test_a_fresh_turn_after_a_cancelled_one_dispatches_normally(tmp_path):
    """取消只作用于那一跑：换一个未取消的信号，同一上下文必须照常派发一次。"""

    context = _context(tmp_path)
    canceled_calls: list[Any] = []

    async def canceled_stream(*args: Any, **kwargs: Any):
        canceled_calls.append(args)
        raise AssertionError("取消已落地：这一跑不许再发模型请求")

    token = CancellationToken("run-h50-a")
    token.cancel("作者停止")
    first = run(
        CoreHarness(AgentToolRegistry(), stream_fn=canceled_stream).run(
            prompt="写", context=context, on_event=_Sink(), cancellation_token=token
        )
    )
    assert canceled_calls == []
    assert first.status == "canceled"

    fresh = stepping(assistant(_text("取消了，但新回合照样能写。")))
    second = run(
        CoreHarness(AgentToolRegistry(), stream_fn=fresh).run(
            prompt="写", context=context, on_event=_Sink(), cancellation_token=CancellationToken("run-h50-b")
        )
    )

    assert len(fresh.calls) == 1, "取消过的上下文再起一跑必须正常派发"
    assert second.status == "completed"


def _text(text: str):
    from backend.agent_core.types import TextContent

    return TextContent(text=text)
