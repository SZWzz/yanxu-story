"""H50-06（第一片）：执行绑定 resolver、派发前漂移/撤权闸门。

用真实宿主事实（可见工具、授权模式、策略指纹、工作区）构造包的
`ExecutionDeploymentDescriptor`，再用**同一个** `CoreHarness(dispatch_guard=...)` 入口验证：

* 部署没变 → 允许派发；
* 撤权 → `authorization_revoked`，Provider 零调用，落 `dispatch_refused` 事件；
* 工具可见性漂移 → `deployment_drift`，同样零外调；
* 批准时写的引用版本与现在不符 → resolver 拒绝（不许按当前配置回填旧身份）；
* 包的 `ExecutionBindingDispatch`（协议包装）与本实现结论一致。

一个由实测得到的约束：`ExtensionDeployment` 归**打开它的 event loop** 所有
（`ExtensionOwnerMismatch`），所以每个用例把「装配 → 检查 → 关闭」放在同一个
`asyncio.run` 里 —— 这不是测试写法偏好，而是包的生命周期合同（H50-05 的 owned/borrowed
清理必须照这个来）。

尚未接：binding 与 execution Task 的同事务持久绑定、工具派发前同一条 guard、
以及"撤权后仍可读取/结算旧 receipt"的跨进程用例（见模块 docstring）。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

import pytest

from backend.agent_harness import HarnessEvent
from backend.agent_runtime.deployment import build_frozen_deployment
from backend.agent_runtime.execution_binding import (
    HostExecutionBindingGuard,
    HostExecutionBindingResolver,
    live_deployment_facts,
    make_dispatch_guard,
)
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore
from yanxu_harness.plans.bindings import (
    ExecutionBindingDispatch,
    ExecutionBindingRefused,
    ExecutionBindingReferences,
    ExecutionBindingRequest,
    VersionedRef,
    step_binding_id,
)

sys.path.insert(0, str(Path(__file__).resolve().parent / "agent_core"))


class _Sink:
    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        self.events.append(event)

    def types(self) -> list[str]:
        return [event.type for event in self.events]

    def of(self, name: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == name]


def _context(tmp_path: Path) -> AgentToolContext:
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="h50-binding", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"scope": "author"},
        authorization_mode="ask",
        operation_journal=journal,
    )


def _request(
    *, profile_version: str = "1", workspace_version: str = "v1", deployment_fingerprint: str = "1"
) -> ExecutionBindingRequest:
    return ExecutionBindingRequest(
        namespace="alpha",
        session_id="session-1",
        plan_id="plan-h50",
        revision=1,
        step_id="gather",
        binding_id=step_binding_id("alpha", "plan-h50", 1, "gather", ""),
        retries_binding_id="",
        definition_digest="a" * 64,
        envelope_digest="b" * 64,
        references=ExecutionBindingReferences(
            profile_ref=VersionedRef("profile:default", profile_version),
            workspace_ref=VersionedRef("workspace:alpha", workspace_version),
            policy_ref=VersionedRef("policy:author", "1"),
            deployment_ref=VersionedRef("deployment:local", deployment_fingerprint),
            budget_ref=VersionedRef("budget:step", "1"),
        ),
        principal_ref="author:alpha",
    )


def _with_deployment(
    tmp_path: Path,
    body: Callable[[Any, Any, Any, Any], Awaitable[Any]],
) -> Any:
    """在**同一个 event loop** 里装配、检查、关闭（部署归打开它的 loop 所有）。"""

    async def scenario() -> Any:
        context = _context(tmp_path)
        registry = build_story_tool_registry()
        deployment = await build_frozen_deployment(
            registry, context, namespace="alpha", authorization_scope="author", config_revision="v1"
        )
        try:
            facts = live_deployment_facts(
                registry, context, workspace_identity="project:alpha", workspace_version="v1"
            )
            return await body(deployment, facts, context, registry)
        finally:
            await deployment.aclose()

    async def guarded() -> Any:
        return await asyncio.wait_for(scenario(), timeout=15)

    return asyncio.run(guarded())


def test_a_stable_deployment_resolves_and_allows_dispatch(tmp_path: Path) -> None:
    async def body(deployment, facts, context, registry):
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint, profile_version="1"
        )
        binding = await resolver.resolve(_request(deployment_fingerprint=deployment.fingerprint))
        assert binding.actual.deployment_fingerprint == deployment.fingerprint
        assert binding.actual.tool_visibility_fingerprint == facts.tool_visibility_fingerprint()

        guard = HostExecutionBindingGuard(
            lambda: facts, deployment_fingerprint=deployment.fingerprint, authorized=lambda: True
        )
        assert guard.check_sync(binding) == "", "部署没变、授权在，闸门必须放行"
        dispatch = ExecutionBindingDispatch(binding, guard, lambda: binding.actual)
        await dispatch.check_model_dispatch()
        return True

    assert _with_deployment(tmp_path, body) is True


def test_revocation_blocks_the_real_dispatch_with_zero_provider_calls(tmp_path: Path) -> None:
    async def body(deployment, facts, context, registry):
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint
        )
        binding = await resolver.resolve(_request(deployment_fingerprint=deployment.fingerprint))
        calls: list[Any] = []

        async def stream(*args: Any, **kwargs: Any):
            calls.append(args)
            raise AssertionError("撤权之后不许发模型请求")

        harness = CoreHarness(
            registry,
            stream_fn=stream,
            dispatch_guard=make_dispatch_guard(
                binding,
                facts_for=lambda: facts,
                deployment_fingerprint=deployment.fingerprint,
                authorized=lambda: False,
            ),
        )
        sink = _Sink()
        outcome = await harness.run(prompt="写", context=context, on_event=sink)
        return outcome, calls, sink

    outcome, calls, sink = _with_deployment(tmp_path, body)
    assert calls == [], "闸门拒绝之后 Provider 一次都不许被调用"
    assert outcome.status == "failed"
    assert outcome.detail["code"] == "authorization_revoked"
    refusals = [
        event for event in sink.of("request_budget") if event.payload.get("dispatch_attempted") is False
    ]
    assert refusals and refusals[0].payload["code"] == "authorization_revoked"


def test_tool_visibility_drift_blocks_the_real_dispatch(tmp_path: Path) -> None:
    async def body(deployment, facts, context, registry):
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint
        )
        binding = await resolver.resolve(_request(deployment_fingerprint=deployment.fingerprint))
        trimmed = registry.visible_definitions(context)[:5]

        class _Trimmed:
            def visible_definitions(self, _context):
                return trimmed

        live = live_deployment_facts(
            _Trimmed(), context, workspace_identity="project:alpha", workspace_version="v1"
        )
        calls: list[Any] = []

        async def stream(*args: Any, **kwargs: Any):
            calls.append(args)
            raise AssertionError("部署漂移之后不许发模型请求")

        harness = CoreHarness(
            registry,
            stream_fn=stream,
            dispatch_guard=make_dispatch_guard(
                binding,
                facts_for=lambda: live,
                deployment_fingerprint=deployment.fingerprint,
                authorized=lambda: True,
            ),
        )
        sink = _Sink()
        outcome = await harness.run(prompt="写", context=context, on_event=sink)
        return outcome, calls

    outcome, calls = _with_deployment(tmp_path, body)
    assert calls == []
    assert outcome.status == "failed"
    assert outcome.detail["code"] == "deployment_drift"


def test_the_resolver_refuses_an_envelope_whose_reference_version_drifted(tmp_path: Path) -> None:
    async def body(deployment, facts, context, registry):
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint, profile_version="1"
        )
        with pytest.raises(ExecutionBindingRefused) as refusal:
            await resolver.resolve(
                _request(profile_version="9", deployment_fingerprint=deployment.fingerprint)
            )
        return refusal.value

    refusal = _with_deployment(tmp_path, body)
    assert refusal.reason_code == "reference_drift"


def test_the_package_dispatch_wrapper_reaches_the_same_verdict(tmp_path: Path) -> None:
    async def body(deployment, facts, context, registry):
        resolver = HostExecutionBindingResolver(
            lambda: facts, deployment_fingerprint=deployment.fingerprint
        )
        binding = await resolver.resolve(_request(deployment_fingerprint=deployment.fingerprint))
        guard = HostExecutionBindingGuard(
            lambda: facts, deployment_fingerprint=deployment.fingerprint, authorized=lambda: False
        )
        dispatch = ExecutionBindingDispatch(binding, guard, lambda: binding.actual)
        with pytest.raises(ExecutionBindingRefused) as refusal:
            await dispatch.check_tool_dispatch()
        return refusal.value

    refusal = _with_deployment(tmp_path, body)
    assert refusal.reason_code == "authorization_revoked"
