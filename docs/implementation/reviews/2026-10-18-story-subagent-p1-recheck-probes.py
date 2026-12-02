"""Independent follow-up: recovered children must use their remaining grant.

No production edits, real provider calls, or author vault access. The fault is
injected after model execution and before its completion transaction, as in the
original review. This is not an OS-exit test.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.agent_child_runner import _plan_from_row, _request_from_row
from backend.agent_service import AgentService
from backend.agent_tools import build_story_tool_registry
from tests.agent_runtime.test_child_run_identity import (
    _child_runner, _parent_fixture, suspend_parent_attempt,
)
from core_script import core_script


@pytest.mark.parametrize("first_requests", [1, 2])
def test_recovery_cannot_reissue_the_full_two_request_grant(tmp_path, first_requests):
    async def run():
        story, journal, session, turn, entity, context, parent_attempt = _parent_fixture(tmp_path)
        tool_args = {"get_material_detail": {"entity_id": entity["id"]}}
        first_stream = core_script(
            call_tools=["get_material_detail"] if first_requests == 2 else [],
            args_for=tool_args, output_text="first provider completed",
        )
        recovery_stream = core_script(
            call_tools=["get_material_detail"], args_for=tool_args,
            output_text="recovered provider completed",
        )
        services = [
            AgentService(
                lambda _: story, lambda _: tmp_path / "notes",
                stream_fn_factory=lambda _stream=stream, **_: _stream,
                registry_factory=build_story_tool_registry,
            )
            for stream in (first_stream, recovery_stream)
        ]
        for service in services:
            service.agent_root_request_limit = 2
        try:
            delegator = services[0]._child_delegator_for_run(
                project_id="alpha", session_id=session["id"], store=journal, context=context,
                registry=build_story_tool_registry(), settings={}, provider="",
            )
            started = await delegator.start({
                "instruction": "read and verify", "material_refs": [entity["id"]],
                "tools": ["get_material_detail"], "budget": 2,
                "call_id": "recheck-two-request-grant", "model_action_id": "recheck-action",
            })
            assert started["status"] == "waiting", started
            child_id = started["child_run_id"]
            suspend_parent_attempt(journal, parent_attempt["id"])
            claimed = journal.claim_child_attempt(child_id, worker_id="lost-worker", lease_seconds=1.0)
            assert claimed is not None
            runner = _child_runner(journal, story, tmp_path / "notes", context, entity)
            runner.stream_fn = first_stream
            status, used, _ = await runner._run_child(
                _plan_from_row(claimed["run"]), _request_from_row(claimed["run"]),
                run_id=claimed["run"]["run_id"], attempt_id=claimed["attempt"]["attempt_id"],
            )
            assert status == "completed" and used == first_requests
            assert len(first_stream.calls) == first_requests
            # Provider calls occurred, but their completion/usage was not committed.
            await asyncio.sleep(1.05)
            await services[1].run_pending_child_runs("alpha", orphan_grace_seconds=0)
            budget = journal.get_root_budget(turn["id"])
            diagnostic = {
                "first_actual": len(first_stream.calls),
                "recovery_actual": len(recovery_stream.calls),
                "root_limit": budget["limit_amount"], "root_used": budget["used"],
                "attempts": [
                    {"status": row["status"], "usage": row["usage"]}
                    for row in journal.list_child_attempts(child_id)
                ],
                "reservations": journal.list_budget_reservations(turn["id"]),
            }
            actual = len(first_stream.calls) + len(recovery_stream.calls)
        finally:
            for service in services:
                await service.shutdown()
        assert actual <= budget["limit_amount"], json.dumps(diagnostic, ensure_ascii=False, sort_keys=True)

    asyncio.run(asyncio.wait_for(run(), 15))
