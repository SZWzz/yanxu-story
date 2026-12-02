"""AC32：语义路由（ModelDecision）的模型派发与根 typed 账共用一份额度。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from backend.agent_control_store import AgentControlStore
from backend.agent_runtime.decision_model_router import DecisionModelSemanticRouter
from backend.agent_runtime.typed_budget import TypedBudgetLedger
from backend.agent_service import _RootRequestBudgetGuard
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore


def _router() -> DecisionModelSemanticRouter:
    return DecisionModelSemanticRouter(
        provider="typesafe", model="typesafe/jev", api_key="test-key", timeout_seconds=5,
    )


def _none_payload(body: dict) -> dict:
    return {
        "answers": {
            question_id: {
                "type": "choice",
                "choice": "not_requested",
                "confidence": 0.96,
                "probabilities": {"requested": 0.02, "not_requested": 0.96, "uncertain": 0.02},
            }
            for question_id in body["questions"]
        }
    }


def _ledger(tmp_path: Path) -> TypedBudgetLedger:
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    return TypedBudgetLedger(control.require_typed_budgets(), namespace="alpha")


def test_a_decision_call_spends_one_root_request(tmp_path: Path, monkeypatch) -> None:
    router = _router()
    ledger = _ledger(tmp_path)
    root = "agent_turn_decision"
    asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=5))
    guard = _RootRequestBudgetGuard(ledger, root_task_id=root, task_id="decision", limit=5)
    router.bind_budget_guard(guard)
    calls: list[dict] = []

    def request(body):
        calls.append(body)
        return 200, _none_payload(body)

    monkeypatch.setattr(router, "_request", request)
    outcome = asyncio.run(router.route("看看人物资料", author_phase="read"))

    assert outcome.status == "none", outcome
    assert len(calls) == 1
    balance = asyncio.run(ledger.balance(root_task_id=root, limit=5))
    assert balance["used"] == 1, balance
    assert balance["reserved"] == 0, balance


def test_an_exhausted_root_refuses_the_decision_without_a_request(tmp_path: Path, monkeypatch) -> None:
    router = _router()
    ledger = _ledger(tmp_path)
    root = "agent_turn_decision_full"
    asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=1))
    guard = _RootRequestBudgetGuard(ledger, root_task_id=root, task_id="decision", limit=1)
    first = asyncio.run(guard.reserve())
    assert first is not None
    asyncio.run(guard.settle(first))
    router.bind_budget_guard(guard)
    calls: list[dict] = []

    def request(body):  # pragma: no cover - 不该被调用
        calls.append(body)
        return 200, _none_payload(body)

    monkeypatch.setattr(router, "_request", request)
    outcome = asyncio.run(router.route("看看人物资料", author_phase="read"))

    assert calls == []
    assert outcome.status == "failed"
    assert outcome.fallback_reason == "decision_budget_exhausted"
    balance = asyncio.run(ledger.balance(root_task_id=root, limit=1))
    assert balance["used"] == 1 and balance["reserved"] == 0, balance
