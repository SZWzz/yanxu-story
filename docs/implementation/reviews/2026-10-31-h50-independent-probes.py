"""Offline H50 review counterexamples; no production provider or real vault.

Run explicitly with PYTHONPATH=tests:. and pytest -p vaultguard.
Failures assert the intended contract; they are review evidence, not fixes.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agent_runtime.dispatch_metering import TypedDispatchMeter
from backend.agent_runtime.step_budget import run_with_reservation
from backend.agent_runtime.step_execution import execute_step, prompt_from_manifest
from backend.agent_core.types import AssistantMessage, StopReason
from test_h50_shared_budget import _dispatch, _policy, _scenario
from test_h50_step_execution import _Stream
from yanxu_harness.tasks.budgets import BudgetOwnerRef


@pytest.mark.parametrize("stop_reason", [StopReason.ERROR, StopReason.ABORTED])
def test_provider_failure_does_not_persist_a_completed_step(tmp_path: Path, stop_reason) -> None:
    class Unavailable(_Stream):
        async def result(self):
            return AssistantMessage(
                content=[], stop_reason=stop_reason, error_message="offline injected provider failure"
            )

    async def body(port, budget, claim, approved, story):
        result = await execute_step(
            port,
            binding=claim.binding,
            manifest=SimpleNamespace(materials=()),
            session_id=claim.task.session_id,
            stream_fn=Unavailable(""),
            tools=[],
        )
        assert result["run_version"] == 1, result
        assert result["status"] != "completed", result

    _scenario(tmp_path, body)


def test_new_meter_does_not_authorize_an_already_settled_dispatch(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=2, session_id=claim.task.session_id))
        first = TypedDispatchMeter(port, task_id=claim.task.task_id, run_id=claim.task.run_id)
        reserved = await first.reserve(dispatch_identity="review-dispatch", request_instance="review-request")
        await first.settle(reserved, actual=1)
        reconstructed = TypedDispatchMeter(port, task_id=claim.task.task_id, run_id=claim.task.run_id)
        replay = await reconstructed.reserve(dispatch_identity="review-dispatch", request_instance="review-request")
        assert replay is None, f"settled reservation was returned as a fresh permission: {replay}"

    _scenario(tmp_path, body)


def test_timeout_after_dispatch_does_not_release_its_budget(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story):
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=1, session_id=claim.task.session_id))
        dispatched: list[str] = []

        async def reached_remote_then_lost_response():
            dispatched.append("remote-effect-entered")
            raise TimeoutError("response lost after remote entry")

        with pytest.raises(TimeoutError):
            await run_with_reservation(port, _dispatch(claim, 901), reached_remote_then_lost_response)
        usage = await port.read_typed_budget_usage(root, "model_requests")
        assert dispatched == ["remote-effect-entered"]
        assert usage.used >= 1, usage

    _scenario(tmp_path, body)


def test_required_material_is_not_silently_truncated_for_dispatch() -> None:
    material = SimpleNamespace(source_id="required-chapter", content="A" * 9000, required=True)
    prompt = prompt_from_manifest(SimpleNamespace(materials=(material,)))
    assert material.content in prompt, f"required 9000-byte material reduced to {len(prompt.encode('utf-8'))} bytes"
