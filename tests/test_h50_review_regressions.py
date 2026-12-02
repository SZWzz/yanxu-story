"""H50 独立复核（2026-10-31）发现缺陷的回归：R-H50-01…04 + 调用方检查。

原反例在 `docs/implementation/reviews/2026-10-31-h50-independent-probes.py`，不是默认收集的一部分；
这里把同样的合同钉进 `tests/`，并把复核要求的行为写成断言：

* R-H50-01 Provider ERROR/ABORTED 不得持久化成 `completed`，也不得据此解锁后继 Step；
* R-H50-02 重建计量器后，已结算的 dispatch 身份不能再被当作本次派发权；
* R-H50-03 已进入执行后的失败/超时不能整笔退款；只有明确"未派发"才释放；
* R-H50-04 required 材料只能完整保留或在派发前明确拒绝，optional 丢弃要带原因。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.agent_core.types import AssistantMessage, StopReason
from backend.agent_harness import HarnessEvent
from backend.agent_runtime.dispatch_metering import TypedDispatchMeter
from backend.agent_runtime.step_budget import run_with_reservation
from backend.agent_runtime.step_execution import (
    material_disposition,
    prompt_from_manifest,
    render_manifest_prompt,
)
from backend.agent_runtime.step_execution import execute_step
from yanxu_harness.context.step_context import StepContextRefused
from yanxu_harness.plans.types import PlanRefused
from yanxu_harness.tasks.budgets import BudgetOwnerRef

from test_h50_shared_budget import _dispatch, _policy, _scenario
from test_h50_step_execution import _Stream


# -- R-H50-01：Provider 失败/取消不是完成 ---------------------------------------------


@pytest.mark.parametrize("stop_reason", [StopReason.ERROR, StopReason.ABORTED])
def test_provider_failure_does_not_persist_a_completed_step(
    tmp_path: Path, stop_reason: StopReason
) -> None:
    captured: dict[str, Any] = {}

    class Unavailable(_Stream):
        async def result(self):
            return AssistantMessage(
                content=[], stop_reason=stop_reason, error_message="offline injected provider failure"
            )

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        state = await execute_step(
            port,
            binding=claim.binding,
            manifest=SimpleNamespace(materials=()),
            session_id=claim.task.session_id,
            stream_fn=Unavailable(""),
            tools=[],
        )
        stored = await port.load_run(claim.binding.run_id)
        captured["state"] = state
        captured["stored"] = dict(getattr(stored, "state", None) or {})

    _scenario(tmp_path, body)
    state = captured["state"]

    assert state["run_version"] == 1, state
    assert state["status"] != "completed", state
    expected = "failed" if stop_reason is StopReason.ERROR else "cancelled"
    assert state["status"] == expected, state
    # 结构化终态：不是从最后一条消息或"列表正常返回"推断出来的。
    assert state["loop_stop"] == ("model_error" if stop_reason is StopReason.ERROR else "aborted"), state
    assert state["stop_reason"] == stop_reason.value, state
    assert captured["stored"]["status"] == expected, "持久状态必须与返回的状态一致"


def test_a_failed_run_does_not_unlock_the_next_step(tmp_path: Path) -> None:
    from backend.agent_runtime.step_run import complete_task
    from test_h50_step_context_manifest import _Chapters, _serve
    from yanxu_harness.plans.acceptance import (
        AcceptanceCoordinator,
        AcceptanceResult,
        EvidenceSnapshot,
        VerificationDecision,
        VerifierRegistry,
    )

    class Unavailable(_Stream):
        async def result(self):
            return AssistantMessage(
                content=[], stop_reason=StopReason.ERROR, error_message="provider_offline: offline"
            )

    async def body(store, assembler, plan_id, binding_id) -> None:  # noqa: ANN001
        bindings = await store.read_plan_bindings("alpha", plan_id)
        binding = tuple(bindings)[0]
        task = await store.read_task(binding.task_id)
        state = await execute_step(
            store,
            binding=binding,
            manifest=SimpleNamespace(materials=()),
            session_id=task.session_id,
            stream_fn=Unavailable(""),
            tools=[],
        )
        assert state["status"] == "failed"
        # 即使调用方（错误地）把 Task 推到 completed，验收也必须按 run 终态拒绝。
        await complete_task(store, binding.task_id, reason="work_completed")

        verifiers = VerifierRegistry()

        async def verifier(criterion, evidence) -> VerificationDecision:  # noqa: ANN001
            return VerificationDecision(AcceptanceResult.ACCEPTED, "candidate_present")

        verifiers.register("plan.candidate_present", "1", verifier)

        async def reader(inner_binding, task, run) -> EvidenceSnapshot:  # noqa: ANN001
            return EvidenceSnapshot(
                namespace=inner_binding.namespace,
                plan_id=inner_binding.plan_id,
                revision=inner_binding.revision,
                step_id=inner_binding.step_id,
                binding_id=inner_binding.binding_id,
                task_id=task.task_id,
                run_id=run.run_id,
                run_version=run.version,
                evidence_refs=("artifact:gathered",),
                payload={"candidate": "gathered-notes"},
            )

        coordinator = AcceptanceCoordinator(store, reader, verifiers)
        with pytest.raises(PlanRefused) as excinfo:
            await coordinator.accept_step(
                "alpha", plan_id, "gather", request_id="req-accept", principal="author:alpha"
            )
        assert excinfo.value.reason_code in {"run_not_completed", "run_failed"}, excinfo.value
        page = await store.read_ready_steps("alpha")
        assert not [item for item in page.candidates if item.step_id == "outline"]

    _serve(tmp_path, body, chapters=_Chapters({}))


# -- R-H50-02：重放不授权 -------------------------------------------------------------


def test_new_meter_does_not_authorize_an_already_settled_dispatch(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=2, session_id=claim.task.session_id))
        first = TypedDispatchMeter(port, task_id=claim.task.task_id, run_id=claim.task.run_id)
        reserved = await first.reserve(dispatch_identity="review-dispatch", request_instance="review-request")
        assert reserved is not None
        await first.settle(reserved, actual=1)

        # 同一进程内的第二把计量器：`_seen` 是空的，持久账才是唯一判据。
        reconstructed = TypedDispatchMeter(port, task_id=claim.task.task_id, run_id=claim.task.run_id)
        replay = await reconstructed.reserve(
            dispatch_identity="review-dispatch", request_instance="review-request"
        )
        # 同一实例重放同样不授权。
        same_instance = await first.reserve(
            dispatch_identity="review-dispatch", request_instance="review-request"
        )
        usage = await budget.read_typed_budget_usage(root, "model_requests")
        return replay, same_instance, usage

    replay, same_instance, usage = _scenario(tmp_path, body)
    assert replay is None, f"已结算的预留被当成新的派发权：{replay}"
    assert same_instance is None
    assert usage.actual == 1 and usage.reserved == 0 and usage.unknown == 0, usage


def test_a_reserved_identity_authorizes_only_one_meter(tmp_path: Path) -> None:
    """两个计量器抢同一身份：至多一个拿到派发权，另一个只能阻塞。"""

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=2, session_id=claim.task.session_id))
        left = TypedDispatchMeter(port, task_id=claim.task.task_id, run_id=claim.task.run_id)
        right = TypedDispatchMeter(port, task_id=claim.task.task_id, run_id=claim.task.run_id)
        outcomes = [
            await left.reserve(dispatch_identity="shared", request_instance="shared-request"),
            await right.reserve(dispatch_identity="shared", request_instance="shared-request"),
        ]
        usage = await budget.read_typed_budget_usage(root, "model_requests")
        return outcomes, usage

    outcomes, usage = _scenario(tmp_path, body)
    assert sum(1 for item in outcomes if item is not None) == 1, outcomes
    assert usage.reserved == 1, usage


def test_the_core_harness_does_not_call_the_provider_on_a_replayed_dispatch(tmp_path: Path) -> None:
    """R-H50-02 的调用方一侧：reserve 返回 None 时必须当成"没派发"。"""

    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_store import AgentStore
    from backend.agent_tools import AgentToolContext, AgentToolRegistry

    calls: list[Any] = []
    events: list[HarnessEvent] = []

    class _ReplayingMeter:
        async def reserve(self, **_kwargs: Any) -> None:
            return None

        async def settle(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("a replayed dispatch has nothing to settle")

        async def unknown(self, *_args: Any, **_kwargs: Any) -> None:
            raise AssertionError("a replayed dispatch never reached the provider")

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        context = AgentToolContext(
            project_id="alpha",
            session_id=claim.task.session_id,
            turn_id=claim.task.task_id,
            run_id=claim.task.run_id,
            attempt_id=claim.claim.attempt_id,
            store=story,
            notes_root=tmp_path,
            workspace_root=tmp_path,
            context_snapshot={"scope": "author"},
            authorization_mode="ask",
            operation_journal=AgentStore(story),
        )

        async def stream(*args: Any, **kwargs: Any):
            calls.append(args)
            raise AssertionError("被拒的重放不该调用 Provider")

        async def on_event(event: HarnessEvent) -> None:
            events.append(event)

        harness = CoreHarness(AgentToolRegistry(), stream_fn=stream, dispatch_meter=_ReplayingMeter())
        return await harness.run(prompt="写", context=context, on_event=on_event)

    outcome = _scenario(tmp_path, body)
    assert calls == [], "reserve 返回 None 之后仍然调用了 Provider"
    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == "dispatch_replayed", outcome.detail
    refusals = [
        event
        for event in events
        if event.type == "request_budget" and event.payload.get("dispatch_attempted") is False
    ]
    assert refusals and refusals[0].payload["code"] == "dispatch_replayed", events


# -- R-H50-03：已派发后的失败不退款 ---------------------------------------------------


def test_timeout_after_dispatch_keeps_the_reservation_charged(tmp_path: Path) -> None:
    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=1, session_id=claim.task.session_id))
        dispatched: list[str] = []

        async def reached_remote_then_lost_response() -> None:
            dispatched.append("remote-effect-entered")
            raise TimeoutError("response lost after remote entry")

        with pytest.raises(TimeoutError):
            await run_with_reservation(
                port,
                _dispatch(claim, 901),
                reached_remote_then_lost_response,
                entered=lambda: bool(dispatched),
            )
        usage = await port.read_typed_budget_usage(root, "model_requests")
        return dispatched, usage

    dispatched, usage = _scenario(tmp_path, body)
    assert dispatched == ["remote-effect-entered"]
    assert usage.unknown == 1, usage
    assert usage.used >= 1, usage


def test_a_failure_without_dispatch_evidence_stays_charged(tmp_path: Path) -> None:
    """没有"未派发"证据时，默认按未知占额——退款需要证据，不是默认。"""

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=2, session_id=claim.task.session_id))

        async def explode() -> None:
            raise RuntimeError("provider down")

        with pytest.raises(RuntimeError):
            await run_with_reservation(port, _dispatch(claim, 902), explode)
        return await port.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.unknown == 1 and usage.actual == 0 and usage.reserved == 0, usage
    assert usage.used == 1, usage


def test_proved_non_dispatch_releases_the_reservation(tmp_path: Path) -> None:
    """退款要的是**明确**的未派发事实，不是"entered 探针说 False"。"""

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=2, session_id=claim.task.session_id))

        async def refused_before_the_model() -> None:
            raise RuntimeError("the dispatch guard refused before the request")

        with pytest.raises(RuntimeError):
            await run_with_reservation(
                port,
                _dispatch(claim, 903),
                refused_before_the_model,
                not_dispatched=lambda: True,
            )
        return await port.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.reserved == 0 and usage.unknown == 0 and usage.actual == 0, usage
    assert usage.used == 0, usage


# -- R-H50-04：required 材料不被静默截断 ----------------------------------------------


def test_required_material_is_not_silently_truncated_for_dispatch() -> None:
    material = SimpleNamespace(
        source_id="required-chapter", content="A" * 9000, required=True, source_digest="sha256:" + "0" * 64
    )
    prompt = prompt_from_manifest(SimpleNamespace(materials=(material,)))
    assert material.content in prompt, f"required 9000-byte material reduced to {len(prompt.encode('utf-8'))} bytes"


def test_required_material_larger_than_the_requested_budget_is_refused_not_lifted() -> None:
    """显式 `max_bytes` 是调用者上限：required 放不下就在派发前拒绝，不抬高自报预算。

    RRR-H50-04A：旧实现把 budget 抬到 required 成本后照样返回 12 字节，等于把调用者的
    10 字节上限改写成 12；正确的做法是拒绝（required 不裁剪，也不越权）。
    """

    material = SimpleNamespace(source_id="required-chapter", content="A" * 9000, required=True)
    with pytest.raises(StepContextRefused) as excinfo:
        render_manifest_prompt(SimpleNamespace(materials=(material,)), max_bytes=8000)
    assert excinfo.value.reason_code == "required_material_render_total_exceeded"

    # 在调用者上限内时同样完整保留，不裁剪。
    allowed = render_manifest_prompt(SimpleNamespace(materials=(material,)), max_bytes=32000)
    assert material.content in allowed.text
    assert allowed.byte_length <= allowed.budget_bytes <= allowed.requested_budget_bytes
    assert allowed.budget_lifted_for_required is False


def test_optional_material_over_budget_is_dropped_with_a_reason() -> None:
    required = SimpleNamespace(source_id="required", content="必需的正文", required=True)
    optional = SimpleNamespace(source_id="optional-log", content="B" * 40000, required=False)
    rendered = render_manifest_prompt(
        SimpleNamespace(materials=(required, optional)), max_bytes=32768
    )
    assert required.content in rendered.text
    assert optional.content not in rendered.text, "optional 超预算应整条丢弃，而不是静默截半"
    assert material_disposition(rendered, "optional-log") == ("dropped", "render_byte_limit")
    assert material_disposition(rendered, "required") == ("kept", "")


def test_the_run_state_binds_the_rendered_prompt_the_provider_received(tmp_path: Path) -> None:
    """耐久关联：run 快照里的 rendered digest 必须与实送提示词逐字节一致。"""

    import hashlib

    captured: dict[str, Any] = {}

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        material = SimpleNamespace(source_id="chapter", content="雨落在旧站台。" * 500, required=True)
        manifest = SimpleNamespace(materials=(material,))
        stream = _Stream("读完了。")
        state = await execute_step(
            port,
            binding=claim.binding,
            manifest=manifest,
            session_id=claim.task.session_id,
            stream_fn=stream,
            tools=[],
        )
        captured["sent"] = getattr(stream.calls[0][0], "content", "")
        captured["state"] = state
        # 源内容可独立重算：正文没有被裁剪。
        captured["content"] = material.content

    _scenario(tmp_path, body)
    sent = captured["sent"]
    state = captured["state"]
    content = captured["content"]
    assert content in sent
    expected = "sha256:" + hashlib.sha256(sent.encode("utf-8")).hexdigest()
    assert state["rendered_prompt_digest"] == expected
    assert state["rendered_prompt_bytes"] == len(sent.encode("utf-8"))
    assert any(item["source_id"] == "chapter" and item["disposition"] == "kept" for item in state["material_decisions"])


# -- R-H50-01 续：deferred 与取消也是结构化终态 ---------------------------------------


def test_a_deferred_provider_leaves_the_step_suspended_with_its_operation(tmp_path: Path) -> None:
    captured: dict[str, Any] = {}

    class Deferred(_Stream):
        async def result(self):
            return AssistantMessage(content=[], stop_reason=StopReason.DEFERRED)

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        captured["state"] = await execute_step(
            port,
            binding=claim.binding,
            manifest=SimpleNamespace(materials=()),
            session_id=claim.task.session_id,
            stream_fn=Deferred(""),
            tools=[],
        )

    _scenario(tmp_path, body)
    state = captured["state"]
    assert state["status"] == "suspended", state
    assert state["loop_stop"] == "suspended", state
    assert state["unresolved_operations"], "暂停必须留下未收尾操作，验收才能拒绝放行"
    assert state["pending_interaction"]["kind"] == "deferred"


def test_a_run_cancelled_before_dispatch_is_not_recorded_as_completed(tmp_path: Path) -> None:
    from types import SimpleNamespace as _Namespace

    captured: dict[str, Any] = {}
    called: list[int] = []

    class _MustNotStream:
        async def __call__(self, model, ctx, options=None):  # noqa: ANN001
            called.append(1)
            raise AssertionError("取消后的这一跑不该调用 Provider")

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        captured["state"] = await execute_step(
            port,
            binding=claim.binding,
            manifest=SimpleNamespace(materials=()),
            session_id=claim.task.session_id,
            stream_fn=_MustNotStream(),
            tools=[],
            cancellation_token=_Namespace(cancelled=True),
        )

    _scenario(tmp_path, body)
    state = captured["state"]
    assert called == []
    assert state["status"] == "cancelled", state
    assert state["loop_stop"] == "aborted", state


def test_a_required_artifact_material_is_refused_before_dispatch() -> None:
    """引用型 required 材料没有内联正文：不能"看不见就算发过了"。"""

    material = SimpleNamespace(
        source_id="required-artifact",
        content=None,
        required=True,
        artifact_ref=SimpleNamespace(artifact_id="sha256:" + "1" * 64),
        source_digest="sha256:" + "1" * 64,
    )
    with pytest.raises(StepContextRefused) as excinfo:
        render_manifest_prompt(SimpleNamespace(materials=(material,)))
    assert excinfo.value.reason_code == "required_material_not_inlined"


def test_an_optional_artifact_material_is_dropped_with_a_reason() -> None:
    material = SimpleNamespace(
        source_id="optional-artifact",
        content=None,
        required=False,
        artifact_ref=SimpleNamespace(artifact_id="sha256:" + "2" * 64),
        source_digest="sha256:" + "2" * 64,
    )
    rendered = render_manifest_prompt(SimpleNamespace(materials=(material,)))
    assert material_disposition(rendered, "optional-artifact") == ("dropped", "artifact_not_inlined")


def test_a_material_the_manifest_dropped_is_not_rendered_back_in() -> None:
    """manifest 已提交的丢弃决定是权威：渲染不能因为"它有正文"又塞回去。"""

    kept = SimpleNamespace(source_id="kept", content="保留的正文", required=True, material_id="m-kept")
    dropped = SimpleNamespace(source_id="dropped", content="应当被丢弃的正文", required=False, material_id="m-dropped")
    decisions = (
        SimpleNamespace(material_id="m-kept", disposition="kept", reason_code=""),
        SimpleNamespace(material_id="m-dropped", disposition="dropped", reason_code="source_not_current"),
    )
    rendered = render_manifest_prompt(
        SimpleNamespace(materials=(kept, dropped), decisions=decisions), max_bytes=32768
    )
    assert kept.content in rendered.text
    assert dropped.content not in rendered.text
    assert material_disposition(rendered, "dropped") == ("dropped", "source_not_current")


# -- RR-H50-03（第二次复验）：退款证据必须区分 entered / 明确未派发 / 未知 -------------


def test_an_empty_phase_log_does_not_refund_an_uncertain_dispatch(tmp_path: Path) -> None:
    """阶段日志里没有 entered ≠ 明确未派发：没有正面证据就保持 unknown 占额。"""

    from backend.agent_runtime.dispatch_phases import DispatchPhaseLog

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=1, session_id=claim.task.session_id))
        phases = DispatchPhaseLog(port.path)

        async def lost_response() -> None:
            raise TimeoutError("offline response-loss boundary")

        with pytest.raises(TimeoutError):
            await run_with_reservation(port, _dispatch(claim, 911), lost_response, phases=phases)
        return await port.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.used == 1, usage
    assert usage.reserved == 0 and usage.actual == 0, usage


def test_a_durable_entered_fact_outranks_a_false_entered_callback(tmp_path: Path) -> None:
    """持久 provider_entered 是正面证据：过期的 False 回调不许把它覆盖成退款。"""

    from backend.agent_runtime.dispatch_phases import DispatchPhaseLog

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=1, session_id=claim.task.session_id))
        phases = DispatchPhaseLog(port.path)

        async def entered_then_lost() -> None:
            reservations = await port.read_typed_budget_reservations_for_owner(root)
            reservation = next(
                item for item in reservations if item.dispatch.dispatch_identity == "dispatch-912"
            )
            phases.record(reservation.reservation_id, "provider_entered")
            raise TimeoutError("offline response-loss after provider entry")

        with pytest.raises(TimeoutError):
            await run_with_reservation(
                port,
                _dispatch(claim, 912),
                entered_then_lost,
                phases=phases,
                entered=lambda: False,  # 过期/矛盾的探针：不许覆盖持久正面证据
            )
        return await port.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.used == 1, usage


def test_an_explicit_not_dispatched_fact_releases_the_reservation(tmp_path: Path) -> None:
    """只有**明确**的未派发事实（durable `not_dispatched` 阶段）才退款。"""

    from backend.agent_runtime.dispatch_phases import DispatchPhaseLog

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        plan = BudgetOwnerRef(kind="plan", namespace="alpha", owner_id=approved.plan_id)
        for owner in (root, plan):
            await budget.put_budget_policy(_policy(owner, limit=1, session_id=claim.task.session_id))
        phases = DispatchPhaseLog(port.path)

        async def refused_before_connecting() -> None:
            reservations = await port.read_typed_budget_reservations_for_owner(root)
            reservation = next(
                item for item in reservations if item.dispatch.dispatch_identity == "dispatch-913"
            )
            phases.mark_not_dispatched(reservation.reservation_id, note="guard refused pre-connect")
            raise RuntimeError("dispatch guard refused")

        with pytest.raises(RuntimeError):
            await run_with_reservation(
                port, _dispatch(claim, 913), refused_before_connecting, phases=phases
            )
        return await port.read_typed_budget_usage(root, "model_requests")

    usage = _scenario(tmp_path, body)
    assert usage.used == 0, usage
    assert usage.reserved == 0 and usage.unknown == 0 and usage.actual == 0, usage


def test_release_unless_entered_keeps_an_unresolved_reservation_charged(tmp_path: Path) -> None:
    """恢复 helper 与 `run_with_reservation` 同一条规则：缺证据不退款。"""

    from backend.agent_runtime.dispatch_phases import DispatchPhaseLog, release_unless_entered

    captured: dict[str, Any] = {}

    async def body(port, budget, claim, approved, story) -> None:  # noqa: ANN001
        root = BudgetOwnerRef(kind="task_root", namespace="alpha", owner_id=claim.task.root_task_id)
        await budget.put_budget_policy(_policy(root, limit=5, session_id=claim.task.session_id))
        log = DispatchPhaseLog(port.path)

        silent = await port.reserve_typed_budget_dispatch(_dispatch(claim, 1))
        captured["silent"] = await release_unless_entered(port, log, silent.reservation_id)

        proven = await port.reserve_typed_budget_dispatch(_dispatch(claim, 2))
        log.mark_not_dispatched(proven.reservation_id)
        captured["proven"] = await release_unless_entered(port, log, proven.reservation_id)
        captured["usage"] = await budget.read_typed_budget_usage(root, "model_requests")

    _scenario(tmp_path, body)
    assert captured["silent"] == "settled_unknown", captured["silent"]
    assert captured["proven"] == "released", captured["proven"]
    assert captured["usage"].unknown == 1 and captured["usage"].used == 1, captured["usage"]


# -- RR-H50-04（第二次复验）：渲染预算必须计入分隔符 -----------------------------------


def test_render_budget_counts_separator_bytes() -> None:
    """分隔符计入预算：两条 required 的最终文本 12 字节，10 字节上限必须拒绝。"""

    materials = (
        SimpleNamespace(source_id="a", content="A", required=True),
        SimpleNamespace(source_id="b", content="B", required=True),
    )
    with pytest.raises(StepContextRefused) as excinfo:
        render_manifest_prompt(SimpleNamespace(materials=materials), max_bytes=10)
    assert excinfo.value.reason_code == "required_material_render_total_exceeded"

    rendered = render_manifest_prompt(SimpleNamespace(materials=materials), max_bytes=12)
    assert rendered.text == "[a]\nA\n\n[b]\nB"
    assert rendered.byte_length == 12 == rendered.requested_budget_bytes
    assert rendered.budget_lifted_for_required is False


def test_optional_token_budget_reserves_later_required_material() -> None:
    """RRR-H50-04B：optional 的 token 取舍必须按**最终组合**估算，含后置 required。"""

    from backend.agent_runtime.request_budget import estimate_context_tokens

    materials = (
        SimpleNamespace(source_id="optional", content="A" * 100, required=False),
        SimpleNamespace(source_id="required", content="B" * 100, required=True),
    )
    rendered = render_manifest_prompt(SimpleNamespace(materials=materials), max_bytes=1000, max_tokens=40)
    assert "B" * 100 in rendered.text
    assert estimate_context_tokens(rendered.text) <= 40, rendered.to_record()
    assert material_disposition(rendered, "optional") == ("dropped", "render_byte_limit")
    assert rendered.estimated_tokens <= rendered.token_budget

    # 等值边界：预算刚好等于最终组合的估算时，optional 仍可保留（不是提前保守丢弃）。
    exact = estimate_context_tokens("[required]\n" + "B" * 100)
    keeps_required_only = render_manifest_prompt(
        SimpleNamespace(materials=(materials[1],)), max_bytes=1000, max_tokens=exact
    )
    assert keeps_required_only.text == "[required]\n" + "B" * 100
    assert exact == keeps_required_only.estimated_tokens


def test_required_overflow_is_refused_at_the_hard_ceiling() -> None:
    """required 不能被裁剪；超过硬上限（默认 32 KiB）时在派发前拒绝。"""

    material = SimpleNamespace(source_id="huge", content="A" * 40000, required=True)
    with pytest.raises(StepContextRefused) as excinfo:
        render_manifest_prompt(SimpleNamespace(materials=(material,)), max_bytes=8000)
    assert excinfo.value.reason_code == "required_material_render_total_exceeded"


# -- R-H50-05 文档纠正对应：Step 渲染复用宿主真实的 ContextPolicy 预算 ------------------


def test_the_render_token_budget_reuses_the_host_context_policy() -> None:
    """token 上限来自 `ContextPolicy`（窗口 − 预留 − 安全余量），不是另发明一套口径。"""

    from backend.agent_context_policy import resolve_context_policy

    policy = resolve_context_policy(12_000, output_tokens=4_000)
    threshold = policy.trigger_threshold
    assert threshold == 12_000 - policy.reserve_tokens - policy.safety_tokens
    assert threshold < 10_000, "这个窗口要小到装不下 optional 材料，否则测不到取舍"

    required = SimpleNamespace(source_id="required", content="正文" * 10, required=True)
    optional = SimpleNamespace(source_id="optional", content="资料" * 5_000, required=False)
    rendered = render_manifest_prompt(
        SimpleNamespace(materials=(required, optional)), max_tokens=threshold
    )
    # 必需材料完整保留；海量 optional 被 token 预算挡掉。
    assert required.content in rendered.text
    assert optional.content not in rendered.text
    assert material_disposition(rendered, "optional") == ("dropped", "render_byte_limit")
    assert rendered.estimated_tokens <= threshold
    assert rendered.token_budget == threshold


def test_a_required_material_over_the_token_budget_is_refused() -> None:
    required = SimpleNamespace(source_id="huge", content="字" * 100, required=True)
    with pytest.raises(StepContextRefused) as excinfo:
        render_manifest_prompt(SimpleNamespace(materials=(required,)), max_tokens=50)
    assert excinfo.value.reason_code == "required_material_render_token_budget_exceeded"


def test_optional_material_is_kept_only_when_it_fits_with_its_separator() -> None:
    """边界正解：`[a]\\nA` + 2 字节分隔符 + `[b]\\nBB` = 13 字节，12 字节预算装不下。"""

    materials = (
        SimpleNamespace(source_id="a", content="A", required=True),
        SimpleNamespace(source_id="b", content="BB", required=False),
    )
    fits = render_manifest_prompt(SimpleNamespace(materials=materials), max_bytes=13)
    over = render_manifest_prompt(SimpleNamespace(materials=materials), max_bytes=12)
    assert "BB" in fits.text and fits.byte_length == 13
    assert "BB" not in over.text and over.byte_length == 5
    assert material_disposition(over, "b") == ("dropped", "render_byte_limit")
