"""H50-08（第二片）：把 typed 预算接进 `CoreHarness` 的**真实**模型派发。

与第一片的区别：这一格跑的是真实 `harness.run()`，断言的是
「Provider 被调用几次」与「控制库里的 reserved/actual/unknown」对得上，
而不是直接调 meter 的方法。

覆盖：

* 根额度 1：第一跑派发并结算（`actual=1`），第二跑在 Provider 之前被拒
  （`budget_refused`、零第二次调用、`run_usage.requests` 不虚增）；
* 派发成功后 `usage.reserved == 0`（结算释放占用），失败那跑不留下新的占用。

仍未接：上下文溢出 retry 的第二次派发、摘要/决策路由、工具入口计量（H50-08 剩余）。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from backend.agent_harness import HarnessEvent
from backend.agent_runtime.dispatch_metering import TypedDispatchMeter
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, AgentToolRegistry
from backend.story_state import StoryStateStore
from yanxu_harness.tasks.budgets import BudgetOwnerRef

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "agent_core"))
from loop_helpers import assistant, stepping  # noqa: E402
from test_h50_shared_budget import _policy, _scenario  # noqa: E402


class _Sink:
    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        self.events.append(event)

    def of(self, name: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == name]


def _text(text: str):
    from backend.agent_core.types import TextContent

    return TextContent(text=text)


def test_the_second_real_dispatch_is_refused_at_the_budget_without_calling_the_provider(tmp_path: Path) -> None:
    calls: list[Any] = []

    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        session = claim.task.session_id
        await budget.put_budget_policy(_policy(root, limit=1, session_id=session))
        await budget.put_budget_policy(_policy(plan, limit=1, session_id=session))

        journal = AgentStore(story)
        context = AgentToolContext(
            project_id="alpha",
            session_id=session,
            turn_id=claim.task.task_id,
            run_id=claim.task.run_id,
            attempt_id=claim.claim.attempt_id,
            store=story,
            notes_root=tmp_path,
            workspace_root=tmp_path,
            context_snapshot={"scope": "author"},
            authorization_mode="ask",
            operation_journal=journal,
        )
        meter = TypedDispatchMeter(budget, task_id=claim.task.task_id, run_id=claim.task.run_id)

        async def stream(*args: Any, **kwargs: Any):
            calls.append(args)
            return stepping(assistant(_text("写完了。")))

        harness = CoreHarness(AgentToolRegistry(), stream_fn=stream, dispatch_meter=meter)
        first_sink = _Sink()
        first = await harness.run(prompt="写", context=context, on_event=first_sink)
        after_first = await budget.read_typed_budget_usage(root, "model_requests")

        second_sink = _Sink()
        second = await harness.run(prompt="再写", context=context, on_event=second_sink)
        after_second = await budget.read_typed_budget_usage(root, "model_requests")
        return first, first_sink, after_first, second, second_sink, after_second

    first, first_sink, after_first, second, second_sink, after_second = _scenario(tmp_path, body)

    assert len(calls) == 1, f"第二次派发必须被预算拦住，实际调用了 {len(calls)} 次 Provider"
    assert first.status == "completed"
    assert after_first.actual == 1 and after_first.reserved == 0, "成功的派发要结算成 actual 并释放占用"
    assert second.status == "failed"
    assert second.detail["code"] == "budget_refused"
    refusals = [
        event for event in second_sink.of("request_budget") if event.payload.get("dispatch_attempted") is False
    ]
    assert refusals and refusals[0].payload["code"] == "budget_refused"
    assert after_second == after_first, "被拒那一跑不许改变 usage（既不扣也不放）"
