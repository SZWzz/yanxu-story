"""H50-AC26：budget policy 的建/改都走 CAS，竞争失败不静默沿用旧上限。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.agent_control_store import AgentControlStore
from backend.agent_runtime.typed_budget import TypedBudgetLedger, root_budget_owner
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore
from yanxu_harness.tasks.budgets import BudgetLimit, BudgetPolicySnapshot


def _ledger(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    port = control.require_typed_budgets()
    return control, TypedBudgetLedger(port, namespace="alpha"), port


def test_a_limit_change_uses_the_policy_digest_cas_and_is_recorded(tmp_path: Path) -> None:
    control, ledger, port = _ledger(tmp_path)
    root = "agent_turn_policy"
    try:
        asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=4))
        owner = root_budget_owner("alpha", root)
        first = asyncio.run(port.read_budget_policy(owner))
        assert first is not None
        assert first.limit_for("model_requests").limit == 4
        assert first.limit_for("dispatches").limit == 4

        asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=8))
        second = asyncio.run(port.read_budget_policy(owner))
        assert second is not None
        assert second.digest != first.digest
        assert second.limit_for("model_requests").limit == 8
        changes = asyncio.run(port.read_budget_policy_changes(owner))
        assert any(
            record.previous_digest == first.digest
            and record.policy_digest == second.digest
            and record.actor == "host:agent-service"
            for record in changes
        ), changes
    finally:
        control.close()


def test_a_stale_policy_update_is_refused_and_the_clear_limit_remains(tmp_path: Path) -> None:
    control, ledger, port = _ledger(tmp_path)
    root = "agent_turn_policy_stale"
    try:
        asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=4))
        owner = root_budget_owner("alpha", root)
        first = asyncio.run(port.read_budget_policy(owner))
        assert first is not None
        asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=8))
        second = asyncio.run(port.read_budget_policy(owner))
        assert second is not None

        stale = BudgetPolicySnapshot(
            owner=owner,
            session_id="s",
            policy_version="v1-stale",
            limits=(BudgetLimit(unit="model_requests", limit=99, mode="hard"),),
        )
        with pytest.raises(Exception):
            asyncio.run(
                port.update_budget_policy(
                    stale,
                    expected_policy_digest=first.digest,
                    actor="test",
                    idempotency_key="stale-cas",
                    authorization_ref="test",
                    reason="stale writer must lose",
                )
            )
        after = asyncio.run(port.read_budget_policy(owner))
        assert after is not None and after.digest == second.digest
        assert after.limit_for("model_requests").limit == 8

        # 相同 policy 的重复 ensure 不产生新的 change 记录。
        before_changes = len(asyncio.run(port.read_budget_policy_changes(owner)))
        asyncio.run(ledger.ensure_root(root_task_id=root, session_id="s", limit=8))
        assert len(asyncio.run(port.read_budget_policy_changes(owner))) == before_changes
    finally:
        control.close()
