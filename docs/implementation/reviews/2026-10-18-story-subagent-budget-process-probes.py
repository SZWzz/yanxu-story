"""Independent budget acceptance: run the actual child loop, then os._exit(9).

The Provider is an injected local script; no external network or real vault.
Unlike a precharge-only fixture, the worker records observed Provider calls
after _run_child returns and exits before the completion/usage transaction.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from backend.agent_child_runner import _plan_from_row, _request_from_row
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_child_run_identity import (
    _child_runner, _parent_fixture, suspend_parent_attempt,
)
from child_process import run_python_child
from core_script import core_script


async def _lost_worker(root: Path, limit: int, first_requests: int) -> None:
    story, journal, session, turn, entity, context, parent_attempt = _parent_fixture(root)
    stream = core_script(
        call_tools=["get_material_detail"] if first_requests == 2 else [],
        args_for={"get_material_detail": {"entity_id": entity["id"]}},
        output_text="actual first worker provider result",
    )
    service = AgentService(
        lambda _: story, lambda _: root / "notes",
        stream_fn_factory=lambda **_: stream, registry_factory=build_story_tool_registry,
    )
    service.agent_root_request_limit = limit
    delegator = service._child_delegator_for_run(
        project_id="alpha", session_id=session["id"], store=journal, context=context,
        registry=build_story_tool_registry(), settings={}, provider="",
    )
    started = await delegator.start({
        "instruction": "verify source", "material_refs": [entity["id"]],
        "tools": ["get_material_detail"], "budget": limit,
        "call_id": "process-proof", "model_action_id": "process-proof-action",
    })
    assert started["status"] == "waiting", started
    child_id = started["child_run_id"]
    suspend_parent_attempt(journal, parent_attempt["id"])
    claimed = journal.claim_child_attempt(child_id, worker_id="actual-lost-worker", lease_seconds=1.0)
    assert claimed is not None
    runner = _child_runner(journal, story, root / "notes", context, entity)
    runner.stream_fn = stream
    # RB01：`_run_child` 现在多返回一份完成度事实（第四项）；这一跑不提交终态，
    # 所以照旧按"丢掉的 worker"取证，不因为多一个返回值就改变它验的东西。
    status, _, _, _ = await runner._run_child(
        _plan_from_row(claimed["run"]), _request_from_row(claimed["run"]),
        run_id=claimed["run"]["run_id"], attempt_id=claimed["attempt"]["attempt_id"],
    )
    assert status == "completed" and len(stream.calls) == first_requests
    assert journal.get_child_attempt(claimed["attempt"]["attempt_id"])["status"] == "running"
    proof = {
        "child_id": child_id, "turn_id": turn["id"], "entity_id": entity["id"],
        "first_actual": len(stream.calls), "first_charged": journal.child_charged_requests(child_id),
    }
    (root / "observed-provider.json").write_text(json.dumps(proof), encoding="utf-8")
    os._exit(9)


@pytest.mark.parametrize(("limit", "first_requests"), [(1, 1), (2, 1), (2, 2)])
def test_actual_provider_calls_survive_worker_exit_without_a_free_replay(tmp_path, limit, first_requests):
    result = run_python_child(
        [str(Path(__file__).resolve()), "--lost-worker", str(tmp_path), str(limit), str(first_requests)],
        timeout=30,
    )
    assert result.returncode == 9, (result.returncode, result.stdout, result.stderr)
    proof = json.loads((tmp_path / "observed-provider.json").read_text(encoding="utf-8"))
    assert proof["first_actual"] == proof["first_charged"] == first_requests

    async def recover():
        await asyncio.sleep(1.05)
        story = StoryStateStore(tmp_path / "vault", project_id="alpha")
        journal = AgentStore(story)
        stream = core_script(
            call_tools=["get_material_detail"],
            args_for={"get_material_detail": {"entity_id": proof["entity_id"]}},
            output_text="actual recovery provider result",
        )
        service = AgentService(
            lambda _: story, lambda _: tmp_path / "notes",
            stream_fn_factory=lambda **_: stream, registry_factory=build_story_tool_registry,
        )
        service.agent_root_request_limit = limit
        try:
            await service.run_pending_child_runs("alpha", orphan_grace_seconds=0)
            actual = proof["first_actual"] + len(stream.calls)
            charged = journal.child_charged_requests(proof["child_id"])
            budget = journal.get_root_budget(proof["turn_id"])
            reservations = journal.list_budget_reservations(proof["turn_id"])
            assert len(stream.calls) <= limit - first_requests
            assert actual == charged == budget["used"] <= limit
            assert budget["outstanding_reserved"] == 0
            assert all("capped" not in row["note"] for row in reservations), reservations
            assert journal.list_child_attempts(proof["child_id"])[0]["status"] == "outcome_unknown"
            await service.run_pending_child_runs("alpha", orphan_grace_seconds=0)
            assert proof["first_actual"] + len(stream.calls) == actual
            assert journal.get_root_budget(proof["turn_id"])["used"] == budget["used"]
            print(json.dumps({
                "limit": limit, "first_actual": first_requests, "recovery_actual": len(stream.calls),
                "charged": charged, "used": budget["used"], "capped": False,
            }, sort_keys=True))
        finally:
            await service.shutdown()

    asyncio.run(asyncio.wait_for(recover(), 15))


if __name__ == "__main__" and sys.argv[1:2] == ["--lost-worker"]:
    asyncio.run(_lost_worker(Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])))
