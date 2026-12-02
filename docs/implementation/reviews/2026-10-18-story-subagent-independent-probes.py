"""Independent SA acceptance regressions; no real provider or author vault.

PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-story-subagent-independent-probes.py

Assertions describe the required behavior and fail on the reviewed implementation.
The orphan test injects the durable fault boundary between provider return and
completion commit; it is an instance-recovery reproduction, not an OS-exit proof.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import replace

from backend.agent_child_runner import _plan_from_row, _request_from_row
from backend.agent_service import AgentService
from backend.agent_tool_schemas import StoryIdArgs
from backend.agent_tool_story_reads import _get_story_fact
from backend.agent_tools import build_story_tool_registry
from tests.agent_runtime.test_child_product_chain import (
    DELEGATION, _TaskScript, _scene, _service,
)
from tests.agent_runtime.test_child_run_identity import (
    _child_runner, _parent_fixture, suspend_parent_attempt,
)
from core_script import core_script


class _PausedChild(_TaskScript):
    """Pause the first child request while the public cancel operation completes."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.ready = asyncio.Event()
        self.release = asyncio.Event()
        self.next_request = asyncio.Event()
        self.child_requests = 0
        self.after_cancel = 0
        self.cancel_done = False

    async def __call__(self, model, context, options=None):
        if DELEGATION not in self._declared(context):
            self.child_requests += 1
            if self.cancel_done:
                self.after_cancel += 1
                self.next_request.set()
            if self.child_requests == 1:
                self.ready.set()
                await self.release.wait()
        result = super().__call__(model, context, options)
        return await result if inspect.isawaitable(result) else result


def test_successful_single_child_cancel_prevents_later_model_requests(tmp_path):
    async def run():
        scene = _scene(tmp_path)
        stream = _PausedChild(
            delegations=[{
                "instruction": "核对资料", "material_refs": [scene["refs"]["legal_fact"]],
                "tools": ["get_story_fact"], "budget": 3,
            }],
            parent_answer="父任务汇总",
        )
        service = _service(tmp_path, scene, stream)
        try:
            submitted = await service.submit_message(
                "alpha", scene["session"]["id"], request_id="review-active-cancel", content="核对资料"
            )
            await asyncio.wait_for(stream.ready.wait(), 8)
            row = scene["journal"].list_child_runs(submitted.turn["id"])[0]
            assert row["status"] == "running"
            cancelled = await service.cancel_child_run(
                "alpha", scene["session"]["id"], submitted.turn["id"], row["child_run_id"]
            )
            assert cancelled["child"]["status"] == "cancelled"
            stream.cancel_done = True
            stream.release.set()
            try:
                await asyncio.wait_for(stream.next_request.wait(), 0.6)
            except asyncio.TimeoutError:
                pass
            observed = stream.after_cancel
        finally:
            stream.release.set()
            await service.shutdown()
        assert observed == 0, f"child dispatched {observed} new model request(s) after cancel returned"

    asyncio.run(asyncio.wait_for(run(), 15))


def test_orphan_recovery_cannot_spend_the_same_single_root_request_twice(tmp_path):
    async def run():
        story, journal, session, turn, entity, context, parent_attempt = _parent_fixture(tmp_path)
        first_stream = core_script(output_text="第一趟 Provider 已返回")
        recovery_stream = core_script(output_text="恢复后的 Provider 已返回")
        first_service = AgentService(
            lambda _: story, lambda _: tmp_path / "notes",
            stream_fn_factory=lambda **_: first_stream, registry_factory=build_story_tool_registry,
        )
        recovered_service = AgentService(
            lambda _: story, lambda _: tmp_path / "notes",
            stream_fn_factory=lambda **_: recovery_stream, registry_factory=build_story_tool_registry,
        )
        first_service.agent_root_request_limit = 1
        recovered_service.agent_root_request_limit = 1
        try:
            delegator = first_service._child_delegator_for_run(
                project_id="alpha", session_id=session["id"], store=journal, context=context,
                registry=build_story_tool_registry(), settings={}, provider="",
            )
            started = await delegator.start({
                "instruction": "分析资料", "material_refs": [entity["id"]],
                "tools": ["get_material_detail"], "budget": 1,
                "call_id": "review-orphan", "model_action_id": "review-action",
            })
            assert started["status"] == "waiting", started
            child_id = started["child_run_id"]
            suspend_parent_attempt(journal, parent_attempt["id"])
            claimed = journal.claim_child_attempt(
                child_id, worker_id="lost-worker", lease_seconds=1.0,
            )
            runner = _child_runner(journal, story, tmp_path / "notes", context, entity)
            runner.stream_fn = first_stream
            status, used, _ = await runner._run_child(
                _plan_from_row(claimed["run"]), _request_from_row(claimed["run"]),
                run_id=claimed["run"]["run_id"], attempt_id=claimed["attempt"]["attempt_id"],
            )
            assert status == "completed" and used == 1
            # Fault injection: do not commit completion; the prior provider call
            # happened under its original lease, then that lease expires.
            await asyncio.sleep(1.05)
            await recovered_service.run_pending_child_runs("alpha", orphan_grace_seconds=0)
            budget = journal.get_root_budget(turn["id"])
            actual_requests = len(first_stream.calls) + len(recovery_stream.calls)
            diagnostic = {
                "actual_requests": actual_requests,
                "root_limit": budget["limit_amount"], "recorded_used": budget["used"],
                "attempt_statuses": [row["status"] for row in journal.list_child_attempts(child_id)],
            }
        finally:
            await first_service.shutdown()
            await recovered_service.shutdown()
        assert actual_requests <= budget["limit_amount"], diagnostic

    asyncio.run(asyncio.wait_for(run(), 15))


def test_pov_child_prompt_contains_belief_projection_instead_of_canon_truth(tmp_path):
    async def run():
        story, journal, session, turn, entity, context, parent_attempt = _parent_fixture(tmp_path)
        fact = story.create_fact(
            subject_entity_id=entity["id"], predicate="treasure",
            object_value="CANON_SECRET_731", status="active",
        )
        story.record_cognition(
            entity["id"], record_type="fact", record_id=fact["id"],
            stance="believes", content="BELIEF_ONLY_842",
        )
        context = replace(context, context_snapshot={"scope": "pov", "viewer_entity_id": entity["id"]})
        normal = await _get_story_fact(context, StoryIdArgs(id=fact["id"]))
        control = json.dumps(normal, ensure_ascii=False)
        assert "BELIEF_ONLY_842" in control and "CANON_SECRET_731" not in control
        stream = core_script(output_text="按人物信念完成分析")
        service = AgentService(
            lambda _: story, lambda _: tmp_path / "notes",
            stream_fn_factory=lambda **_: stream, registry_factory=build_story_tool_registry,
        )
        try:
            delegator = service._child_delegator_for_run(
                project_id="alpha", session_id=session["id"], store=journal, context=context,
                registry=build_story_tool_registry(), settings={}, provider="",
            )
            started = await delegator.start({
                "instruction": "按人物视角分析", "material_refs": [fact["id"]],
                "tools": ["get_story_fact"], "budget": 1,
                "call_id": "review-belief", "model_action_id": "review-belief-action",
            })
            assert started["status"] == "waiting", started
            suspend_parent_attempt(journal, parent_attempt["id"])
            reports = await service.run_pending_child_runs("alpha")
            assert reports[0]["payload"]["status"] == "succeeded", reports
            assert stream.calls
            sent = "\n".join(
                str(getattr(message, "content", ""))
                for call in stream.calls for message in call.messages
            )
        finally:
            await service.shutdown()
        assert "CANON_SECRET_731" not in sent, "canon truth bypassed the normal belief projection"
        assert "BELIEF_ONLY_842" in sent

    asyncio.run(asyncio.wait_for(run(), 15))
