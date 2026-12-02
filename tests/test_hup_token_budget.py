"""H50-AC31：可信窗口/输出上界产生 token hard limit；缺失时未知，不伪造零。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from backend.agent_control_store import AgentControlStore
from backend.agent_runtime.typed_budget import (
    TypedBudgetLedger,
    root_budget_owner,
    trusted_token_bounds,
)
from backend.agent_service import AgentService, _RootRequestBudgetGuard
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from core_script import core_script


def test_only_trusted_window_and_output_produce_a_token_upper_bound() -> None:
    assert trusted_token_bounds(
        SimpleNamespace(context_window=1000, max_output_tokens=200)
    ) == (1000, 200)
    assert trusted_token_bounds(
        SimpleNamespace(context_window=1000, max_output_tokens=None)
    ) is None
    assert trusted_token_bounds(SimpleNamespace(context_window=0, max_output_tokens=200)) is None
    assert trusted_token_bounds(SimpleNamespace()) is None


def _ledger(tmp_path: Path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)
    control = AgentControlStore(story, enable_typed_budgets=True)
    port = control.require_typed_budgets()
    return control, TypedBudgetLedger(port, namespace="alpha"), port


def test_the_guard_reserves_and_settles_the_trusted_token_ceiling(tmp_path: Path) -> None:
    control, ledger, port = _ledger(tmp_path)
    root = "agent_turn_tokens"
    try:
        asyncio.run(
            ledger.ensure_root(
                root_task_id=root, session_id="s", limit=4, token_bounds=(1000, 200)
            )
        )
        owner = root_budget_owner("alpha", root)
        policy = asyncio.run(port.read_budget_policy(owner))
        assert policy is not None and policy.limit_for("input_tokens").limit == 4000
        assert policy.limit_for("output_tokens").limit == 800
        assert (
            policy.limit_for("input_tokens").hard_bound_ref
            == "provider:context_window*agent_root_request_limit"
        )

        guard = _RootRequestBudgetGuard(
            ledger, root_task_id=root, task_id="t", limit=4, token_bounds=(1000, 200)
        )
        reservation = asyncio.run(guard.reserve())
        assert reservation is not None and len(reservation["token_reservation_ids"]) == 2
        asyncio.run(guard.settle(reservation))
        inputs = asyncio.run(ledger.balance(root_task_id=root, limit=4, unit="input_tokens"))
        outputs = asyncio.run(ledger.balance(root_task_id=root, limit=4, unit="output_tokens"))
        assert inputs["used"] == 1000 and inputs["reserved"] == 0, inputs
        assert outputs["used"] == 200 and outputs["reserved"] == 0, outputs
    finally:
        control.close()


def test_an_exhausted_token_ceiling_refuses_the_request_without_spending_it(tmp_path: Path) -> None:
    control, ledger, port = _ledger(tmp_path)
    root = "agent_turn_tokens_full"
    try:
        asyncio.run(
            ledger.ensure_root(
                root_task_id=root, session_id="s", limit=1, token_bounds=(100, 50)
            )
        )
        guard = _RootRequestBudgetGuard(
            ledger, root_task_id=root, task_id="t", limit=4, token_bounds=(1000, 200)
        )
        assert asyncio.run(guard.reserve()) is None
        requests = asyncio.run(ledger.balance(root_task_id=root, limit=4))
        inputs = asyncio.run(ledger.balance(root_task_id=root, limit=4, unit="input_tokens"))
        assert requests["used"] == 0 and requests["reserved"] == 0, requests
        assert inputs["used"] == 0 and inputs["reserved"] == 0, inputs
    finally:
        control.close()


def test_a_real_turn_with_trusted_settings_spends_the_token_ceiling(tmp_path: Path) -> None:
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    AgentStore(story)

    def factory(**_kwargs):
        return core_script(output_text="答完了。")

    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=factory,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    original = service._provider_snapshot
    service._provider_snapshot = lambda project_id, **kwargs: {  # type: ignore[method-assign]
        **original(project_id, **kwargs),
        "context_window": 12000,
        "max_output_tokens": 256,
    }

    async def run() -> dict:
        session = service.create_session("alpha")
        preview = service.preview_context(
            "alpha", session["id"], context={"query": "写一句", "scope": "author"}
        )
        submitted = await service.submit_message(
            "alpha",
            session["id"],
            request_id="req-token",
            content="写一句",
            context={
                "query": "写一句",
                "scope": "author",
                "context_preparation_id": preview["preparation_id"],
                "context_fingerprint": preview["fingerprint"],
            },
        )
        for _ in range(1500):
            turn = next(
                row
                for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == submitted.turn["id"]
            )
            if turn["status"] in {"succeeded", "failed", "waiting_user"}:
                ledger = await service._budget_ledger("alpha")
                inputs = await ledger.balance(
                    root_task_id=submitted.turn["id"], limit=32, unit="input_tokens"
                )
                outputs = await ledger.balance(
                    root_task_id=submitted.turn["id"], limit=32, unit="output_tokens"
                )
                return {"turn": turn, "inputs": inputs, "outputs": outputs}
            await asyncio.sleep(0.01)
        raise AssertionError("turn did not settle")

    result = asyncio.run(asyncio.wait_for(run(), timeout=60))
    assert result["turn"]["status"] == "succeeded", result["turn"]
    assert result["inputs"]["used"] == 12000, result["inputs"]
    assert result["outputs"]["used"] == 256, result["outputs"]
    assert result["inputs"]["reserved"] == 0 and result["outputs"]["reserved"] == 0, result
