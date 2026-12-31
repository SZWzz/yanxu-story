"""Batch C audit regressions: Goals (#6, #22), Plans (#18), and Child budgets (#21)."""

from __future__ import annotations

import asyncio
import dataclasses
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend import agent_goals, agent_tool_goals, main
from backend.agent_child_policy import (
    ChildRequest,
    DEFAULT_CHILD_POLICY,
    readonly_tool_subset,
)
from backend.agent_child_runner import ReadonlyChildRunner, _budget_state
from backend.agent_control_store import AgentControlStore
from backend.agent_goal_launcher import AgentServiceRoundLauncher
from backend.agent_plan_service import AgentPlanService, PlanActor
from backend.agent_runtime.plan_execution import ApprovedPlanExecutor
from backend.agent_runtime.step_execution import run_step_with_manifest
from backend.agent_runtime.step_manifest_log import StepManifestLog
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_task_host import AgentTaskHost
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tool_schemas import UpdateGoalArgs
from backend.story_state import StoryStateStore
from yanxu_harness.core.outcome import RunStatus
from yanxu_harness.goals import GoalService, MemoryGoalStore
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef
from yanxu_harness.plans.types import (
    AcceptanceCriterion,
    PlanDefinition,
    PlanRefused,
    PlanStatus,
    StepDefinition,
)
from yanxu_harness.runtime.context import Cancellation
from yanxu_harness.tasks.types import TaskStatus


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _Runtime:
    def __init__(self, root: Path) -> None:
        self.config = {"storage": {"notes_dir": str(root)}}


class _FakeToolDef:
    def __init__(self, name: str, access: str = "read", category: str = "story.read") -> None:
        self.name = name
        self.access = access
        self.category = category


class _FakeRegistry:
    def __init__(self, defs: list[_FakeToolDef]) -> None:
        self._defs = defs

    def definitions(self) -> list[_FakeToolDef]:
        return list(self._defs)


def _envelope() -> ExecutionEnvelope:
    return ExecutionEnvelope(
        profile_ref=VersionedRef("profile:default", "1"),
        workspace_ref=VersionedRef("workspace:alpha", "1"),
        policy_ref=VersionedRef("policy:author", "1"),
        deployment_ref=VersionedRef("deployment:local", "1"),
        budget_ref=VersionedRef("budget:step", "1"),
    )


async def _claim_first_step(tmp_path: Path, story, journal, control, port, svc, *, plan_id: str, session_id: str):
    from backend.agent_runtime.deployment import build_frozen_deployment
    from backend.agent_runtime.execution_binding import (
        HostExecutionBindingResolver,
        live_deployment_facts,
    )
    from backend.agent_runtime.plan_dispatch import claim_ready_step, find_ready_candidate
    from backend.agent_tools import build_story_tool_registry

    ctx = AgentToolContext(
        project_id="alpha",
        session_id=session_id,
        turn_id="plan-wiring",
        run_id="plan-wiring",
        attempt_id="plan-wiring",
        store=story,
        notes_root=tmp_path,
        agent_store=journal,
        workspace_root=tmp_path,
        operation_journal=journal,
        authorization_mode="ask",
        context_snapshot={"scope": "author"},
    )
    registry = build_story_tool_registry()
    deployment = await build_frozen_deployment(
        registry,
        ctx,
        namespace="alpha",
        authorization_scope="author",
        config_revision="v1",
    )
    try:
        facts = live_deployment_facts(
            registry, ctx, workspace_identity="project:alpha", workspace_version="v1"
        )
        envelope = ExecutionEnvelope(
            profile_ref=VersionedRef("profile:default", "1"),
            workspace_ref=VersionedRef(facts.workspace_identity, facts.workspace_version),
            policy_ref=VersionedRef("policy:author", facts.policy_fingerprint),
            deployment_ref=VersionedRef("deployment:local", deployment.fingerprint),
            budget_ref=VersionedRef("budget:step", "1"),
        )
        definition = dataclasses.replace(
            _multi_criterion_plan(plan_id=plan_id, session_id=session_id),
            execution_envelope=envelope,
        )
        draft = await svc.create_candidate(definition, request_id=f"cand-{plan_id}", submit_for_review=True)
        approved = await svc.decide_approval(
            draft.record.plan_id,
            decision="approved",
            decision_id=f"d-{plan_id}",
            expected_control_version=draft.record.control_version,
            request_id=f"appr-{plan_id}",
            draft=draft,
            approval_policy_version="1",
        )
        candidate = await find_ready_candidate(port, "alpha", plan_id=plan_id, step_id="step-a")
        assert candidate is not None
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint
        )
        claim = await claim_ready_step(
            port,
            namespace="alpha",
            plan_id=plan_id,
            step_id="step-a",
            resolver=resolver,
            principal="author:alpha",
            holder="holder-1",
            request_id=f"claim-{plan_id}",
        )
        return approved, claim
    finally:
        await deployment.aclose()


def _multi_criterion_plan(*, plan_id: str = "plan-audit", session_id: str = "session-1") -> PlanDefinition:
    return PlanDefinition(
        namespace="alpha",
        session_id=session_id,
        plan_id=plan_id,
        revision=1,
        title="多判据计划",
        goal="验证拒绝多判据与取消收敛。",
        steps=(
            StepDefinition(
                step_id="step-a",
                title="步骤 A",
                instruction="生成候选。",
                acceptance_criteria=(
                    AcceptanceCriterion(
                        criterion_id="crit-1",
                        verifier_id="plan.candidate_min_chars",
                        verifier_version="1",
                        config={"min_chars": 40},
                    ),
                    AcceptanceCriterion(
                        criterion_id="crit-2",
                        verifier_id="plan.candidate_min_chars",
                        verifier_version="1",
                        config={"min_chars": 40},
                    ),
                ),
            ),
        ),
        execution_envelope=_envelope(),
    )


def _approved_world(tmp_path: Path, *, plan_id: str = "plan-audit"):
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(title="audit")
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    port = control.require_orchestration()
    svc = AgentPlanService(control, actor=PlanActor(principal="author:alpha", project_id="alpha"))
    return story, journal, session["id"], control, port, svc


# ---------------------------------------------------------------------------
# #6 Goals: AgentServiceRoundLauncher durable read_outcome + Cancellation + abandon_round
# ---------------------------------------------------------------------------

def test_goal_launcher_read_outcome_reads_durable_turn_across_instances() -> None:
    turns: dict[str, dict[str, Any]] = {
        "req-wait": {"id": "t-wait", "status": "waiting_user", "error_code": "", "error_message": ""},
        "req-ok": {"id": "t-ok", "status": "succeeded", "error_code": "", "error_message": ""},
        "req-run": {"id": "t-run", "status": "running", "error_code": "", "error_message": ""},
    }

    class FakeStore:
        def find_turn_by_request(self, session_id: str, request_id: str):
            return turns.get(request_id)

    class FakeService:
        def _store(self, project_id: str):
            return FakeStore()

    fresh = AgentServiceRoundLauncher(FakeService(), "alpha", "s1")

    async def scenario():
        wait_out = await fresh.read_outcome("req-wait")
        ok_out = await fresh.read_outcome("req-ok")
        run_out = await fresh.read_outcome("req-run")
        miss_out = await fresh.read_outcome("req-missing")
        return wait_out, ok_out, run_out, miss_out

    wait_out, ok_out, run_out, miss_out = asyncio.run(scenario())
    assert wait_out is not None and wait_out.status is RunStatus.SUSPENDED
    assert ok_out is not None and ok_out.status is RunStatus.COMPLETED
    assert run_out is None
    assert miss_out is None


def test_goal_launcher_respects_harness_cancellation_and_cancels_turn() -> None:
    canceled_turns: list[tuple[str, str, str]] = []

    class FakeStore:
        def __init__(self) -> None:
            self.turn = {"id": "t-1", "status": "running", "error_code": "", "error_message": ""}

        def find_turn_by_request(self, session_id: str, request_id: str):
            return self.turn

        def get_turn(self, turn_id: str):
            return self.turn

    class FakeService:
        def __init__(self) -> None:
            self.store = FakeStore()

        def _store(self, project_id: str):
            return self.store

        async def start_message_submission(self, project_id, session_id, *, request_id, content, context=None):
            return SimpleNamespace(turn={"id": "t-1"})

        async def cancel(self, project_id: str, session_id: str, turn_id: str):
            canceled_turns.append((project_id, session_id, turn_id))

    async def scenario():
        goals = GoalService(MemoryGoalStore())
        goal = await goals.create_goal(
            namespace="alpha", session_id="s1", objective="写完", principal="author", request_id="g1"
        )
        token = Cancellation()
        token.cancel("author_stop")
        launcher = AgentServiceRoundLauncher(FakeService(), "alpha", "s1", poll_seconds=0.001, timeout_seconds=1.0)
        return await launcher.launch(goal, 1, "run-1", cancellation=token)

    outcome = asyncio.run(scenario())
    assert outcome.status is RunStatus.CANCELLED
    assert canceled_turns == [("alpha", "s1", "t-1")]


def test_goal_launcher_checks_cancellation_while_waiting_for_turn_id() -> None:
    class FakeStore:
        def find_turn_by_request(self, session_id: str, request_id: str):
            return None

    class FakeService:
        def _store(self, project_id: str):
            return FakeStore()

        async def start_message_submission(self, project_id, session_id, *, request_id, content, context=None):
            return SimpleNamespace(turn={})

    async def scenario():
        goals = GoalService(MemoryGoalStore())
        goal = await goals.create_goal(
            namespace="alpha", session_id="s1", objective="写完", principal="author", request_id="g1"
        )
        token = Cancellation()
        token.cancel("stop_early")
        launcher = AgentServiceRoundLauncher(
            FakeService(), "alpha", "s1", poll_seconds=0.001, timeout_seconds=5.0
        )
        return await asyncio.wait_for(
            launcher.launch(goal, 1, "run-early", cancellation=token), timeout=1.0
        )

    outcome = asyncio.run(scenario())
    assert outcome.status is RunStatus.CANCELLED


def test_goal_http_abandon_round_action(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: _Runtime(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/agent/sessions/s-abandon/goal", json={"objective": "推进目标"}
    )
    assert created.status_code == 200
    goal_id = created.json()["goal"]["id"]
    version = created.json()["goal"]["control_version"]

    # Without an open round, abandon_round returns 409.
    refused = client.post(
        "/api/agent/sessions/s-abandon/goal/action",
        json={"action": "abandon_round", "expected_version": version},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == {
        "code": "no_open_round",
        "message": "当前目标没有需要手动结束的任务。",
    }

    # Start a round directly in GoalService to simulate a stuck unresolved round.
    async def begin():
        svc = agent_goals.goal_service_for_runtime()
        return await svc.begin_round(
            "default",
            "s-abandon",
            goal_id=goal_id,
            run_id="run-stuck-1",
            expected_version=version,
            principal="author",
            request_id="begin-1",
        )

    started = asyncio.run(begin())
    abandoned = client.post(
        "/api/agent/sessions/s-abandon/goal/action",
        json={
            "action": "abandon_round",
            "expected_version": started.control_version,
            "reason": "host_restarted",
        },
    )
    assert abandoned.status_code == 200, abandoned.text
    assert abandoned.json()["goal"]["open_run_id"] in ("", None)


# ---------------------------------------------------------------------------
# #22 Goals: preview_update_goal freezes live version; HTTP complete doesn't leak evidence on 409
# ---------------------------------------------------------------------------

def test_preview_update_goal_freezes_live_version_and_enforces_baseline_cas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: _Runtime(tmp_path))

    async def create():
        svc = agent_goals.goal_service_for_runtime()
        return await svc.create_goal(
            namespace="alpha",
            session_id="s-cas",
            objective="原目标",
            principal="author",
            request_id="c-cas",
        )

    created = asyncio.run(create())
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s-cas",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=None,
        notes_root=tmp_path,
    )
    preview = agent_tool_goals.preview_update_goal(ctx, UpdateGoalArgs(action="pause"))
    assert preview["approval_baseline"]["expected_version"] == created.control_version
    assert created.control_version > 0

    # Advance live version after preview.
    async def advance():
        svc = agent_goals.goal_service_for_runtime()
        return await svc.update_goal(
            "alpha",
            "s-cas",
            action="edit",
            expected_version=created.control_version,
            principal="author",
            request_id="edit-1",
            objective="新目标",
        )

    asyncio.run(advance())

    # Executing with frozen baseline must fail CAS instead of silently reading live version.
    exec_ctx = dataclasses.replace(ctx, approval_baseline=preview["approval_baseline"])
    with pytest.raises(ToolRejected) as exc_info:
        asyncio.run(agent_tool_goals.update_goal(exec_ctx, UpdateGoalArgs(action="pause")))
    assert "version" in str(exc_info.value)


def test_goal_http_complete_409_does_not_persist_author_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_goals, "current_runtime", lambda: _Runtime(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/agent/sessions/s-ev/goal", json={"objective": "完成章节"}
    )
    goal_id = created.json()["goal"]["id"]
    v1 = created.json()["goal"]["control_version"]

    # Bump version to v2.
    paused = client.post(
        "/api/agent/sessions/s-ev/goal/action",
        json={"action": "pause", "expected_version": v1},
    )
    assert paused.status_code == 200
    assert paused.json()["goal"]["control_version"] > v1

    # Attempt complete with confirm=True and stale expected_version=v1.
    stale = client.post(
        "/api/agent/sessions/s-ev/goal/action",
        json={
            "action": "complete",
            "confirm": True,
            "summary": "误确认",
            "expected_version": v1,
        },
    )
    assert stale.status_code == 409

    # Evidence store must contain zero rows.
    rows = agent_goals.goal_evidence_for_runtime().list("default", "s-ev", goal_id)
    assert rows == []


# ---------------------------------------------------------------------------
# #18 Plans (5 deterministic faults & deadlocks)
# ---------------------------------------------------------------------------

def test_draft_plan_closes_failed_task_without_time_attribute_error(tmp_path: Path) -> None:
    from backend.agent_plan_draft import PlanDraftError
    from core_script import core_script

    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session(title="draft")
    session_id = session["id"]

    scripts = [core_script(error="provider_boom")]
    service = AgentService(
        store_provider=lambda _pid: story,
        notes_root_provider=lambda _pid: tmp_path,
        workspace_root_provider=lambda _pid: tmp_path,
        stream_fn_factory=lambda *a, **kw: scripts.pop(0),
    )
    service._provider_snapshot = lambda _pid: {"provider": "fake", "model": "fake-model"}  # type: ignore[method-assign]

    with pytest.raises(PlanDraftError):
        asyncio.run(service.draft_plan("alpha", session_id, "拟定三步计划"))

    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    try:
        task = asyncio.run(control.require_typed_budgets().read_task(f"plan-draft:{session_id}"))
    finally:
        control.close()
    assert task is not None
    assert task.status is TaskStatus.FAILED


def test_reject_step_with_multiple_criteria_advances_control_version(tmp_path: Path) -> None:
    from core_script import core_script

    story, journal, session_id, control, port, svc = _approved_world(tmp_path)
    scripts = [core_script(output_text="太短。")]
    service = AgentService(
        store_provider=lambda _pid: story,
        notes_root_provider=lambda _pid: tmp_path,
        workspace_root_provider=lambda _pid: tmp_path,
        stream_fn_factory=lambda *a, **kw: scripts.pop(0),
    )
    service._provider_snapshot = lambda _pid: {"provider": "fake", "model": "fake-model"}  # type: ignore[method-assign]
    try:
        async def scenario():
            envelope = await service.build_plan_execution_envelope("alpha")
            definition = dataclasses.replace(
                _multi_criterion_plan(plan_id="plan-audit", session_id=session_id),
                execution_envelope=envelope,
            )
            draft = await svc.create_candidate(definition, request_id="cand-1", submit_for_review=True)
            approved = await svc.decide_approval(
                draft.record.plan_id,
                decision="approved",
                decision_id="d-1",
                expected_control_version=draft.record.control_version,
                request_id="appr-1",
                draft=draft,
            )
            await service.run_plan("alpha", approved.record.plan_id, max_steps=1)
            snap = await svc.read(approved.record.plan_id)
            rejected = await svc.reject_step(
                approved.record.plan_id,
                "step-a",
                expected_control_version=snap.record.control_version,
                request_id="rej-1",
                reason="needs_revision",
            )
            acceptances = await svc.acceptances(approved.record.plan_id)
            return rejected, acceptances

        rejected, acceptances = asyncio.run(scenario())
        assert len(acceptances) >= 2
        rejected_rows = [item for item in acceptances if item.result.value == "rejected"]
        assert len(rejected_rows) == 2
        assert rejected is not None
    finally:
        control.close()


@pytest.mark.parametrize("decision", [
    {"approved": "false"}, {"approved": 1}, {}, {"approved": True, "decision": "reject"},
])
def test_plan_interaction_requires_an_explicit_boolean_decision(monkeypatch, decision):
    from fastapi import HTTPException
    from backend.http.routers import agent_plans

    calls = []

    async def resolve(*args, **kwargs):
        calls.append(kwargs)
        return kwargs

    monkeypatch.setattr(agent_plans, "get_story_agent_service", lambda: SimpleNamespace(
        resolve_plan_step_interaction=resolve,
    ))
    with pytest.raises(HTTPException) as caught:
        asyncio.run(agent_plans.resolve_plan_step_interaction(
            "alpha", "plan", "step", {"interaction_id": "item", **decision},
        ))
    assert caught.value.status_code == 422
    assert not calls
    result = asyncio.run(agent_plans.resolve_plan_step_interaction(
        "alpha", "plan", "step", {"interaction_id": "item", "approved": False, "tool_call_id": ""},
    ))
    assert result["approved"] is False


def test_resolve_plan_step_interaction_skips_old_rejected_binding(tmp_path: Path) -> None:
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session_id = journal.create_session(title="plan")["id"]

    # Create two planstep turns: old (closed/rejected) and new (waiting_user).
    old_turn = journal.create_turn(
        session_id=session_id,
        request_id="ps-old",
        prompt="old",
        context={"kind": "planstep", "plan_id": "plan-1", "step_id": "step-a"},
    )
    journal.close_planstep_turn(old_turn["id"], status="failed", error_code="rejected")

    new_turn = journal.create_turn(
        session_id=session_id,
        request_id="ps-new",
        prompt="new",
        context={"kind": "planstep", "plan_id": "plan-1", "step_id": "step-a"},
    )
    claimed = journal.claim_attempt(new_turn["current_attempt_id"], worker_id="w-test")
    assert claimed is not None
    journal.persist_deferred_interaction(
        turn_id=new_turn["id"],
        attempt_id=claimed["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "interaction_id": "int-new",
                    "tool_call_id": "call-new",
                    "kind": "approval",
                    "title": "确认",
                    "preview": {"summary": "允许写入", "approval_baseline": {"k": "v"}},
                    "tool_name": "write_file",
                    "args": {"path": "a.md"},
                }
            ],
        },
        result_history=[],
        checkpoint={
            "engine_id": "core",
            "schema_version": 1,
            "outcome_status": "suspended",
            "payload": {"messages": [], "pending": {"tool_call_id": "call-new"}},
        },
        usage={},
        worker_id="w-test",
        lease_token=claimed["lease_token"],
    )

    class FakeBinding:
        def __init__(self, step_id: str, run_id: str, binding_status: str) -> None:
            self.step_id = step_id
            self.run_id = run_id
            self.binding_status = binding_status

    class FakePort:
        async def read_plan_bindings(self, namespace: str, plan_id: str):
            return [
                FakeBinding("step-a", "run-old", "rejected"),
                FakeBinding("step-a", "run-new", "admitted"),
            ]

        async def load_run(self, run_id: str):
            if run_id == "run-old":
                return SimpleNamespace(state={"status": "failed", "planstep_turn_id": old_turn["id"]})
            return SimpleNamespace(state={"status": "suspended", "planstep_turn_id": new_turn["id"]})

    class FakeControl:
        def __init__(self, *a, **kw) -> None:
            pass

        def require_orchestration(self):
            return FakePort()

        def close(self) -> None:
            pass

    service = AgentService(
        store_provider=lambda _pid: story,
        notes_root_provider=lambda _pid: tmp_path,
        workspace_root_provider=lambda _pid: tmp_path,
    )
    # Simulate process restart: in-memory map is empty.
    service._planstep_turns.clear()

    import backend.agent_control_store as acs

    original = acs.AgentControlStore
    acs.AgentControlStore = FakeControl  # type: ignore[assignment]
    try:
        with pytest.raises((KeyError, ValueError)):
            asyncio.run(service.resolve_plan_step_interaction(
                "alpha", "plan-1", "step-a", approved=True,
                interaction_id="int-old", tool_call_id="call-new", schedule=False,
            ))
        assert journal.get_interaction("int-new")["status"] == "pending"
        service._planstep_turns.clear()
        resolved = asyncio.run(
            service.resolve_plan_step_interaction(
                "alpha",
                "plan-1",
                "step-a",
                approved=True,
                interaction_id="int-new",
                tool_call_id="call-new",
                schedule=False,
            )
        )
    finally:
        acs.AgentControlStore = original  # type: ignore[assignment]

    assert resolved["turn_id"] == new_turn["id"]
    assert resolved["approved"] is True


def test_run_step_with_manifest_refuses_drift_before_publish_and_dispatch() -> None:
    events: list[str] = []

    class FakeManifest:
        def __init__(self, digest: str) -> None:
            self.digest = digest
            self.binding_id = "b-1"
            self.items = ()
            self.dropped = ()
            self.instruction = "do work"
            self.budget = SimpleNamespace(max_total_bytes=4096)

    class FakeAssembler:
        async def assemble(self, **kwargs):
            events.append("assemble")
            return FakeManifest("sha256:drifted")

    class FakeLog:
        def publish(self, manifest):
            events.append("publish")

    async def fake_runner(**kwargs):
        events.append("dispatch")
        return {"status": "completed"}

    binding = SimpleNamespace(
        binding_id="b-1",
        run_id="r-1",
        namespace="alpha",
        plan_id="p-1",
        step_id="s-1",
        revision=1,
    )

    with pytest.raises(PlanRefused) as exc_info:
        asyncio.run(
            run_step_with_manifest(
                SimpleNamespace(),
                assembler=FakeAssembler(),
                manifest_log=FakeLog(),
                binding=binding,
                session_id="session-1",
                step_runner=fake_runner,
                expected_manifest_digest="sha256:baseline",
            )
        )

    assert exc_info.value.reason_code == "step_context_drift"
    assert events == ["assemble"]


def test_agent_task_host_cancel_plan_cancels_registered_token() -> None:
    host = AgentTaskHost()
    seen_tokens: list[Any] = []

    async def scenario():
        async def runner(project_id: str, plan_id: str, token: Any):
            seen_tokens.append(token)
            await asyncio.sleep(5.0)

        scheduled = host.schedule_plan("alpha", "plan-x", run_plan=runner)
        assert scheduled is True
        await asyncio.sleep(0.01)
        assert host.cancel_plan("alpha", "plan-x") is True
        assert seen_tokens and seen_tokens[0].cancelled is True
        await host.shutdown(grace_seconds=0.5)

    asyncio.run(scenario())


def test_finalize_cancellation_if_quiet_converges_suspended_step(tmp_path: Path) -> None:
    story, journal, session_id, control, port, svc = _approved_world(tmp_path, plan_id="plan-cancel")
    try:
        async def scenario():
            approved, claim = await _claim_first_step(
                tmp_path, story, journal, control, port, svc, plan_id="plan-cancel", session_id=session_id
            )
            turn = journal.create_turn(
                session_id=session_id,
                request_id="ps-cancel",
                prompt="step",
                context={"plan_id": approved.record.plan_id, "step_id": "step-a"},
            )
            await port.save_run(
                claim.binding.run_id,
                {
                    "run_id": claim.binding.run_id,
                    "namespace": "alpha",
                    "session_id": session_id,
                    "status": "suspended",
                    "planstep_turn_id": turn["id"],
                },
                expected_version=None,
            )
            task = await port.read_task(claim.binding.task_id)
            await port.save_task(
                task.transition(
                    TaskStatus.WAITING,
                    reason="awaiting_external_fact",
                    waiting_for="approval",
                    at=time.time(),
                )
            )
            snap = await svc.read(approved.record.plan_id)
            cancelling = await svc.cancel(
                approved.record.plan_id,
                reason="author_cancelled",
                expected_control_version=snap.record.control_version,
                request_id="cancel-1",
            )
            assert cancelling.record.status is PlanStatus.CANCELLING

            closed_turns: list[tuple[str, str, str]] = []

            class FakePlanStepHost:
                def close_planstep_turn(self, project_id, turn_id, *, status, text="", error_code="", error_message=""):
                    closed_turns.append((project_id, turn_id, status))

            executor = ApprovedPlanExecutor(
                store=port,
                namespace="alpha",
                principal="author:alpha",
                holder="holder-1",
                material_resolver=None,
                manifest_log=StepManifestLog(tmp_path / "manifests.jsonl"),
                binding_resolver=None,
                deployment_facts=lambda: None,
                deployment_fingerprint="fp",
                deployed_open=lambda: True,
                step_runner_factory=lambda **kw: None,
                evidence_reader=lambda *a, **kw: None,
                planstep=FakePlanStepHost(),
            )
            finalized = await executor.finalize_cancellation_if_quiet(approved.record.plan_id)
            final_snap = await svc.read(approved.record.plan_id)
            final_task = await port.read_task(claim.binding.task_id)
            final_run = await port.load_run(claim.binding.run_id)
            return finalized, final_snap, final_task, final_run, closed_turns, turn["id"]

        finalized, final_snap, final_task, final_run, closed_turns, turn_id = asyncio.run(scenario())
        assert finalized is not None
        assert final_snap.record.status is PlanStatus.CANCELLED
        assert final_task.status is TaskStatus.CANCELLED
        assert final_run.state["status"] == "cancelled"
        assert closed_turns == [("alpha", turn_id, "cancelled")]
    finally:
        control.close()


# ---------------------------------------------------------------------------
# #21 Child policy & runner: release grant on refusal, _budget_state durable, exclude external/plugin
# ---------------------------------------------------------------------------

def test_readonly_tool_subset_excludes_mcp_external_and_plugin() -> None:
    registry = _FakeRegistry(
        [
            _FakeToolDef("read_note", access="read", category="story.read"),
            _FakeToolDef("mcp_read", access="read", category="mcp.external"),
            _FakeToolDef("plugin_read", access="read", category="plugin"),
            _FakeToolDef("fs_read", access="read", category="workspace.read"),
        ]
    )
    subset = readonly_tool_subset(
        registry, ("read_note", "mcp_read", "plugin_read", "fs_read")
    )
    assert subset == ("read_note",)


def test_budget_state_uses_durable_value_when_charged_is_none() -> None:
    plan = SimpleNamespace(budget_amount=4.0, budget_unit="model_requests")
    row = {"budget_requested": 4.0, "budget_reserved": 4.0, "budget_used": 2.0}
    state = _budget_state(row, plan, 1.0, {}, charged=None)
    assert state["charged"] == 2.0
    assert state["remaining"] == 2.0


def test_child_runner_releases_reserved_grant_when_admission_refused() -> None:
    settled: list[tuple[str, str, float | None, str]] = []

    class FakeJournal:
        def register_child_run_admitted(self, **kwargs):
            return None, False, "too-many-children-for-parent", "limit reached"

    async def reserver(spawn_identity: str, amount: float) -> str:
        return "res-123"

    async def settler(spawn_identity: str, state: str, actual: float | None, note: str) -> None:
        settled.append((spawn_identity, state, actual, note))

    registry = _FakeRegistry(
        [
            _FakeToolDef("read_note", access="read", category="story.read"),
            _FakeToolDef("read_artifact", access="read", category="protocol.read"),
        ]
    )
    # Match ARTIFACT_READ_TOOL_NAME dynamically.
    from backend.agent_runtime.artifact_read_tool import ARTIFACT_READ_TOOL_NAME

    registry = _FakeRegistry(
        [
            _FakeToolDef("read_note", access="read", category="story.read"),
            _FakeToolDef(ARTIFACT_READ_TOOL_NAME, access="read", category="protocol.read"),
        ]
    )
    runner = ReadonlyChildRunner(
        registry=registry,
        journal=FakeJournal(),
        story_store=None,
        notes_root=Path("/tmp"),
        stream_fn=None,
        model=None,
        parent_context=AgentToolContext(
            project_id="alpha",
            session_id="s1",
            turn_id="t1",
            run_id="r1",
            attempt_id="a1",
            store=None,
            notes_root=Path("/tmp"),
        ),
        call_id="c1",
        model_action_id="m1",
        scope_fact={"mode": "author", "project_id": "alpha", "verified": True},
        scope_refs=("ref-1",),
        parent_remaining_budget=10.0,
        visible_tool_names=("read_note", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child-1",
        policy=DEFAULT_CHILD_POLICY,
        grant_reserver=reserver,
        grant_settler=settler,
    )
    # Bypass scope_fact schema validation by stubbing _registration_scope_fact.
    runner._registration_scope_fact = lambda request=None: ({"mode": "author"}, "", "")  # type: ignore[method-assign]

    result = asyncio.run(
        runner.start(
            {
                "call_id": "c1",
                "instruction": "分析人物",
                "material_refs": ["ref-1"],
                "requested_tools": ["read_note"],
                "budget_amount": 2.0,
            }
        )
    )
    assert result["status"] == "refused"
    assert result["code"] == "too-many-children-for-parent"
    assert len(settled) == 1
    assert settled[0][1] == "released"
    assert settled[0][3] == "too-many-children-for-parent"
