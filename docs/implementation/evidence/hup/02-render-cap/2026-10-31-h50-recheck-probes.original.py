"""Additional offline boundary checks for the first H50 repair.

Run explicitly with PYTHONPATH=tests:. and pytest -p vaultguard.
These test the repair's public arguments without changing production code.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent_runtime.dispatch_phases import DispatchPhaseLog
from backend.agent_runtime.step_budget import run_with_reservation
from backend.agent_runtime.step_execution import render_manifest_prompt
from test_h50_shared_budget import _dispatch, _policy, _scenario
from yanxu_harness.tasks.budgets import BudgetOwnerRef


@pytest.mark.parametrize("record_entered", [False, True], ids=["empty-phase-log", "durable-entered-overrides-callback"])
def test_uncertain_dispatch_is_not_refunded_when_a_phase_log_is_supplied(
    tmp_path: Path, record_entered: bool
) -> None:
    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=1, session_id=claim.task.session_id))
        phases = DispatchPhaseLog(port.path)
        entered_calls: list[str] = []

        async def response_lost_after_dispatch():
            reservations = await port.read_typed_budget_reservations_for_owner(root)
            reservation = next(item for item in reservations if item.dispatch.dispatch_identity == "dispatch-902")
            entered_calls.append("remote-entered")
            if record_entered:
                phases.record(reservation.reservation_id, "provider_entered")
            raise TimeoutError("offline response-loss boundary")

        with pytest.raises(TimeoutError):
            await run_with_reservation(
                port,
                _dispatch(claim, 902),
                response_lost_after_dispatch,
                phases=phases,
                entered=(lambda: False) if record_entered else None,
            )
        usage = await port.read_typed_budget_usage(root, "model_requests")
        assert entered_calls == ["remote-entered"]
        assert usage.used == 1, usage

    _scenario(tmp_path, body)


def test_render_budget_counts_separators_between_required_materials() -> None:
    materials = (
        SimpleNamespace(source_id="a", content="A", required=True),
        SimpleNamespace(source_id="b", content="B", required=True),
    )
    rendered = render_manifest_prompt(SimpleNamespace(materials=materials), max_bytes=10)
    assert rendered.byte_length <= rendered.budget_bytes, (rendered.text, rendered.byte_length, rendered.budget_bytes)
