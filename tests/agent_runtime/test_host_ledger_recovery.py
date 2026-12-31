"""宿主账本向包提供强恢复契约：observe / admit 的分区必须如实映射（HA02）。

0.2.0a1 的网关只有在后端实现 `yanxu_harness.tools.execution.RecoverableLedger`（`observe` +
`admit`）时才提供自动恢复保证：不实现也能跑，但**读不回证据**的部署不许声称有这个保证
（`ToolGateway.ledger_recoverable` 就是那个自报开关）。故事台的权威账本是 `AgentStore` 的
operation journal，所以适配层必须把那四个观察分区
（`absent` / `open` / `receipt` / `unavailable`）与四个准入判定
（`admitted` / `existing_open` / `existing_receipt` / `binding_conflict`）映射出来 ——
「账本说没有」与「账本答不上来」导向相反的结论，压成一个布尔就是把一次效果重跑一遍的经典路径。

本文件只碰真实 SQLite 账本、真实适配器和真实网关，不调用模型、不碰真实 vault。
"""

from __future__ import annotations

import asyncio
from dataclasses import replace as replace_context
from pathlib import Path

import pytest

from backend.agent_runtime.harness_ports import HostToolGatewayBackend
from backend.agent_runtime.tools import run_gateway_tool
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import AgentToolContext, ToolDefinition, operation_identity
from backend.story_state import StoryStateStore
from yanxu_harness.errors import ContractError
from yanxu_harness.tools import (
    AdmissionDecision,
    OperationObservation,
    RecoverableLedger,
    ToolInvocation,
    ToolRegistry,
)
from yanxu_harness.tools.execution import EffectState, ToolIntent, ToolReceipt


class _Args:
    """The host tools used here take a free-form mapping; the registry only needs a model."""

    @classmethod
    def model_validate(cls, value):
        return dict(value or {})

    @classmethod
    def model_json_schema(cls):
        return {"type": "object"}


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


def _ledger(tmp_path: Path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="ha02", prompt="做一件事")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id="run-1",
        attempt_id=str(turn.get("current_attempt_id") or ""),
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        operation_journal=journal,
    )
    return journal, context


def _backend(context: AgentToolContext, *, calls: list[str] | None = None) -> HostToolGatewayBackend:
    calls = [] if calls is None else calls

    async def invoke(name: str, tool_context: object, call_id: str, raw_arguments: object) -> object:
        calls.append(name)
        return {"ok": True}

    return HostToolGatewayBackend(
        invoke=invoke,
        context_factory=lambda _context, _intent: context,
    )


def _intent(
    context: AgentToolContext,
    *,
    call_id: str = "call-1",
    arguments: dict | None = None,
    tool_name: str = "write_note",
) -> ToolIntent:
    """The operation id the host gateway itself would use for this call."""

    arguments = dict(arguments if arguments is not None else {"path": "a.md", "content": "x"})
    return ToolIntent(
        operation_id=operation_identity(
            session_id=context.session_id,
            turn_id=context.turn_id,
            tool_call_id=call_id,
            args=arguments,
        ),
        namespace=context.project_id,
        tool_name=tool_name,
        tool_version="1",
        args_hash="sha256:harness-side-fingerprint",
        session_id=context.session_id,
        run_id=context.run_id,
        call_id=call_id,
        raw_arguments=arguments,
    )


def _record(journal: AgentStore, context: AgentToolContext, intent: ToolIntent, status: str, **extra):
    preview = extra.pop("preview", None)
    journal.create_operation(
        operation_id=intent.operation_id,
        turn_id=context.turn_id,
        attempt_id=context.attempt_id,
        tool_call_id=intent.call_id,
        tool_name=intent.tool_name,
        args_hash=extra.pop("args_hash", "") or _host_hash(intent),
        status="planned",
        preview=preview,
    )
    if status != "planned":
        journal.update_operation(intent.operation_id, status=status, **extra)
    return journal.get_operation(intent.operation_id)


def _host_hash(intent: ToolIntent) -> str:
    from backend.agent_tools import _tool_args_hash

    return _tool_args_hash(dict(intent.raw_arguments))


# --- 契约自报 ---------------------------------------------------------------


def test_the_host_backend_offers_the_recoverable_ledger_contract(tmp_path):
    _journal, context = _ledger(tmp_path)
    backend = _backend(context)
    assert isinstance(backend, RecoverableLedger), (
        "宿主账本能读回证据，却不让包看见这个能力 —— 恢复会退化成「无法询问」"
    )


# --- 四个观察分区 -----------------------------------------------------------


def test_observe_reports_absence_without_writing_anything(tmp_path):
    journal, context = _ledger(tmp_path)
    backend = _backend(context)
    observed = _run(backend.observe(_intent(context)))
    assert observed.observation is OperationObservation.ABSENT
    assert journal.list_operations(context.turn_id) == [], "一次只读询问不许在宿主账本里留下字"


def test_observe_reports_an_open_intent(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "planned")
    observed = _run(_backend(context).observe(intent))
    assert observed.observation is OperationObservation.OPEN
    assert observed.receipt is None


def test_observe_reports_a_recorded_receipt(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "applied", result={"written": True})
    observed = _run(_backend(context).observe(intent))
    assert observed.observation is OperationObservation.RECEIPT
    assert observed.receipt is not None and observed.receipt.state.value == "succeeded"
    assert observed.reconciled, "已确认成功的回执不需要业务核对"


def test_a_confirmed_failure_is_a_receipt_not_an_open_intent(tmp_path):
    """PTR-R3 的宿主面：账本已确认失败时必须能结算，不能又卡成 uncertain。"""

    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "failed", error={"code": "no_space"})
    observed = _run(_backend(context).observe(intent))
    assert observed.observation is OperationObservation.RECEIPT
    assert observed.receipt is not None and observed.receipt.state.value == "failed"
    assert observed.reconciled, "已确认的失败是终态证据，不该被当成还要核对的未知"


def test_a_proven_non_application_is_absence_so_the_host_may_retry(tmp_path):
    """PTR-R3 的反面：账本**证明**上一笔从未落地时，重跑不会把效果做两遍。

    宿主自己的重试路径就是这种情形（`reconcile_operation(decision="not_applied")` 之后为本次
    retry 另划一个 operation id），所以适配层必须把它读成 absent/ADMITTED，而不是
    “已结算”的 open/receipt。
    """

    journal, context = _ledger(tmp_path)
    intent = _intent(context, tool_name="write_file")
    journal.create_operation(
        operation_id=intent.operation_id,
        turn_id=context.turn_id,
        attempt_id=context.attempt_id,
        tool_call_id=intent.call_id,
        tool_name=intent.tool_name,
        args_hash=_host_hash(intent),
        status="outcome_unknown",
        preview={},
    )
    journal.reconcile_operation(intent.operation_id, decision="not_applied", current_hash=None)

    observed = _run(_backend(context).observe(intent))
    assert observed.observation is OperationObservation.ABSENT
    admitted = _run(_backend(context).admit(intent))
    assert admitted.decision is AdmissionDecision.ADMITTED and admitted.decision.may_run


def test_an_unknown_outcome_stays_uncertain(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "outcome_unknown")
    observed = _run(_backend(context).observe(intent))
    assert observed.observation is OperationObservation.RECEIPT
    assert observed.receipt is not None and observed.receipt.state.value == "unknown"
    assert not observed.reconciled, "未知回执仍需业务证据，不许被当成收敛"


def test_an_unreadable_ledger_is_unavailable_and_never_absence(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)

    def _boom(_operation_id: str):
        raise RuntimeError("ledger 读不动")

    journal.get_operation = _boom  # type: ignore[method-assign]
    observed = _run(_backend(context).observe(intent))
    assert observed.observation is OperationObservation.UNAVAILABLE
    assert "ledger 读不动" in observed.detail


# --- 四个准入判定 -----------------------------------------------------------


def test_admission_allows_a_binding_the_ledger_never_saw(tmp_path):
    journal, context = _ledger(tmp_path)
    admitted = _run(_backend(context).admit(_intent(context)))
    assert admitted.decision is AdmissionDecision.ADMITTED and admitted.decision.may_run
    assert journal.list_operations(context.turn_id) == [], (
        "记 intent 是宿主网关自己的原子写入；适配层不抢这个权威"
    )


def test_admission_reports_an_existing_open_intent(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "planned")
    admitted = _run(_backend(context).admit(intent))
    assert admitted.decision is AdmissionDecision.EXISTING_OPEN
    assert not admitted.decision.may_run


def test_admission_reports_an_existing_receipt_with_its_evidence(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "applied", result={"written": True})
    admitted = _run(_backend(context).admit(intent))
    assert admitted.decision is AdmissionDecision.EXISTING_RECEIPT
    assert admitted.receipt is not None and admitted.receipt.state.value == "succeeded"
    assert not admitted.decision.may_run


def test_admission_refuses_an_operation_id_bound_to_another_call(tmp_path):
    """PTR-R1 的宿主面：身份对不上时不许派发，也不许拿别人那笔的回执。"""

    journal, context = _ledger(tmp_path)
    recorded = _intent(context, arguments={"path": "a.md", "content": "x"})
    _record(journal, context, recorded, "applied", result={"written": True})
    other = _intent(context, call_id="call-1", arguments={"path": "b.md", "content": "y"})
    # 同一个 operation id，但绑定的是另一次调用（参数不同）。
    object.__setattr__(other, "operation_id", recorded.operation_id)
    admitted = _run(_backend(context).admit(other))
    assert admitted.decision is AdmissionDecision.BINDING_CONFLICT
    assert not admitted.decision.may_run


def test_admission_refuses_when_the_ledger_cannot_be_read(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)

    def _boom(*_args, **_kwargs):
        raise AgentConflict("operation identity conflict")

    journal.get_operation = _boom  # type: ignore[method-assign]
    with pytest.raises((ContractError, AgentConflict)):
        _run(_backend(context).admit(intent))


# --- 网关按账本证据走，而不是「重跑一遍」 -----------------------------------


def _gateway(context: AgentToolContext, backend: HostToolGatewayBackend):
    from yanxu_harness.tools import ToolGateway
    from backend.agent_runtime.harness_ports import AgentStoreApprovalStore, DelegatingPolicy

    from backend.agent_runtime.harness_gateway import harness_definition_for

    definition = ToolDefinition(
        name="write_note",
        description="写一条笔记",
        args_model=_Args,
        category="workspace.write",
        access="mutate",
        requires_approval=True,
        handler=lambda _context, _args: {"ok": True},
    )
    gateway = ToolGateway(
        registry=ToolRegistry([harness_definition_for(definition)]),
        policy=DelegatingPolicy(),
        approvals=AgentStoreApprovalStore(
            context.operation_journal, turn_id=context.turn_id, namespace=context.project_id
        ),
        backend=backend,
    )
    invocation = ToolInvocation(
        call_id="call-1",
        namespace=context.project_id,
        tool_name="write_note",
        arguments={"path": "a.md", "content": "x"},
        run_id=context.run_id,
        session_id=context.session_id,
        operation_id=_intent(context).operation_id,
    )
    return gateway, invocation


def test_the_gateway_advertises_automatic_recovery_only_when_the_ledger_can_be_read(tmp_path):
    _journal, context = _ledger(tmp_path)
    gateway, _invocation = _gateway(context, _backend(context))
    assert gateway.ledger_recoverable is True


def test_review_reads_the_host_receipt_instead_of_running_the_tool(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "applied", result={"written": True})
    calls: list[str] = []
    gateway, invocation = _gateway(context, _backend(context, calls=calls))

    reviewed = _run(gateway.review(invocation, context))
    assert reviewed is not None and reviewed.status.value == "replayed"
    assert calls == [], "恢复路径只读账本，不许再执行一次效果"


def test_review_never_reads_an_open_intent_as_absence(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "planned")
    calls: list[str] = []
    gateway, invocation = _gateway(context, _backend(context, calls=calls))

    reviewed = _run(gateway.review(invocation, context))
    assert reviewed is not None and reviewed.status.value == "unknown", (
        "有一条未结算的 intent 时，「可能已经发生」比「没发生」安全得多"
    )
    assert calls == []


def test_review_proves_absence_so_the_caller_may_dispatch(tmp_path):
    _journal, context = _ledger(tmp_path)
    gateway, invocation = _gateway(context, _backend(context))
    assert _run(gateway.review(invocation, context)) is None


def test_a_bound_write_is_not_run_twice_through_the_full_gateway(tmp_path):
    """准入判定接进真实网关后，第二次调用不许再落到 handler。"""

    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "applied", result={"written": True})
    calls: list[str] = []

    result = _run(
        run_gateway_tool(
            _registry_with_write_note(calls),
            context,
            name="write_note",
            tool_call_id="call-1",
            args={"path": "a.md", "content": "x"},
        )
    )
    assert calls == [], "恢复路径只读账本，不许再执行一次效果"
    replayed = result.get("content") or []
    assert replayed and "written" in str(getattr(replayed[0], "text", replayed[0])), (
        f"应当读到宿主账本里的回执，而不是重跑：{result!r}"
    )


def test_a_cancelled_call_is_never_rerun_and_leaves_no_operation(tmp_path):
    """PTR-R2 的宿主面：取消边界必须在**工具重派发之前**生效。

    包的 PTR-R2 管的是「恢复中的等候与剩馀调用处于同一个期限/取消边界」；宿主这一侧对应的是
    网关在真正执行前查一次 `is_cancelled`（`agent_tools` 里那条 `access != "read"` 的检查）。
    这条把那个顺序钉住：取消之后既没有 handler 调用，也不该留下一条 ready-to-run 的 operation。
    """

    journal, context = _ledger(tmp_path)
    calls: list[str] = []
    cancelled = replace_context(
        context,
        authorization_mode="full",
        is_cancelled=lambda: True,
    )
    with pytest.raises(Exception) as _raised:  # ToolCancelled 或宿主翻好的取消回包
        _run(
            run_gateway_tool(
                _registry_with_write_note(calls),
                cancelled,
                name="write_note",
                tool_call_id="call-1",
                args={"path": "a.md", "content": "x"},
            )
        )
    assert calls == []
    assert journal.list_operations(context.turn_id) == [], "取消的调用不该在账本里留下待执行意图"


def _registry_with_write_note(calls: list[str] | None = None):
    from backend.agent_tools import AgentToolRegistry

    registry = AgentToolRegistry()

    async def handler(_context, _args):
        if calls is not None:
            calls.append("write_note")
        return {"ok": True}

    registry.register(
        ToolDefinition(
            name="write_note",
            description="写一条笔记",
            args_model=_Args,
            category="workspace.write",
            access="mutate",
            requires_approval=True,
            handler=handler,
        )
    )
    return registry


# --- 证据提升（promote）：把已证明的收敛写回宿主账本 ---------------------------


def test_promotion_is_unavailable_when_the_backend_has_no_journal():
    """没有账本可写就不假装能提升：返回 None（网关据此回退到旧行为）。"""

    backend = HostToolGatewayBackend(
        invoke=lambda *a: None, context_factory=lambda *a: None, journal_factory=None  # type: ignore[arg-type]
    )
    assert _run(backend.promote(ToolReceipt(operation_id="op-1", state=EffectState.UNKNOWN))) is None


def test_successful_evidence_promotes_an_open_intent_into_a_receipt(tmp_path):
    journal, context = _ledger(tmp_path)
    # 宿主只对文档类写与 story changeset 提供自动核对，所以这里用其中一种。
    intent = _intent(context, tool_name="write_file")
    _record(journal, context, intent, "outcome_unknown", result=None, preview={})
    backend = _promotable(context)

    promoted = _run(backend.promote(ToolReceipt(operation_id=intent.operation_id, state=EffectState.UNKNOWN),
                                    evidence={"state": "succeeded", "source": "author-confirmed", "detail": "作者确认已写入"}))
    assert promoted is not None and promoted.state is EffectState.SUCCEEDED
    observed = _run(backend.observe(intent))
    assert observed.observation is OperationObservation.RECEIPT
    assert observed.reconciled, "提升之后必须读回一条可结算的回执，否则恢复还会卡在同一个地方"


def test_failed_evidence_requires_an_explicit_non_application_decision(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "outcome_unknown", preview={})
    backend = _promotable(context)

    with pytest.raises(ContractError):
        _run(backend.promote(ToolReceipt(operation_id=intent.operation_id, state=EffectState.FAILED),
                             evidence={"state": "failed", "source": "provider"}))
    assert _run(backend.observe(intent)).observation in {
        OperationObservation.RECEIPT,
        OperationObservation.OPEN,
    }, "拒绝提升时账本不许被改动"


def test_a_proven_non_application_reads_back_as_absence_instead_of_success(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context, tool_name="write_file")
    _record(journal, context, intent, "outcome_unknown", preview={})
    backend = _promotable(context)

    promoted = _run(
        backend.promote(
            ToolReceipt(operation_id=intent.operation_id, state=EffectState.FAILED),
            evidence={"state": "failed", "decision": "not_applied", "source": "store-revision"},
        )
    )
    assert promoted is not None and promoted.state is EffectState.FAILED, (
        "「已证明没落地」不能给模型一份成功回执"
    )
    observed = _run(backend.observe(intent))
    assert observed.observation is OperationObservation.ABSENT
    assert _run(backend.admit(intent)).decision is AdmissionDecision.ADMITTED


def test_promotion_with_an_unknown_outcome_is_refused_before_touching_the_ledger(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "outcome_unknown", preview={})
    backend = _promotable(context)
    with pytest.raises(ContractError):
        _run(backend.promote(ToolReceipt(operation_id=intent.operation_id, state=EffectState.UNKNOWN),
                             evidence={"source": "guess"}))
    assert str(_run(backend.observe(intent)).observation.value) in {"receipt", "open"}


def _promotable(context: AgentToolContext) -> HostToolGatewayBackend:
    return HostToolGatewayBackend(
        invoke=lambda *a: None,  # type: ignore[arg-type]
        context_factory=lambda _context, _intent: context,
        journal_factory=lambda: context.operation_journal,
    )


@pytest.mark.parametrize("foreign", ["arguments", "session", "project", "turn", "tool", "call"])
def test_recovery_and_admission_validate_the_same_call_before_reading_evidence(tmp_path, foreign):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    _record(journal, context, intent, "applied", result={"written": "private"})
    if foreign == "turn":
        other = journal.create_turn(context.session_id, request_id="second", prompt="另一个回合")
        context = replace_context(context, turn_id=other["id"])
    else:
        overrides = {
            "arguments": {"raw_arguments": {"path": "other.md"}},
            "session": {"session_id": "different-session"},
            "project": {"namespace": "beta"},
            "tool": {"tool_name": "different_tool"},
            "call": {"call_id": "different-call"},
        }
        intent = replace_context(intent, **overrides[foreign])
    backend = _backend(context)
    observed = _run(backend.observe(intent))
    assert observed.observation is OperationObservation.UNAVAILABLE
    assert observed.receipt is None
    assert _run(backend.admit(intent)).decision is AdmissionDecision.BINDING_CONFLICT


def test_failed_context_resolution_cannot_be_treated_as_no_journal(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context)
    backend = _backend(context)

    def unavailable(*_args):
        raise RuntimeError("context unavailable")

    backend.context_factory = unavailable
    assert _run(backend.observe(intent)).observation is OperationObservation.UNAVAILABLE
    with pytest.raises(ContractError):
        _run(backend.admit(intent))
    assert not journal.list_operations(context.turn_id)


def test_empty_raw_arguments_use_the_host_fingerprint_on_replay(tmp_path):
    journal, context = _ledger(tmp_path)
    intent = _intent(context, arguments={})
    _record(journal, context, intent, "applied", result={"ok": True})
    backend = _backend(context)
    assert _run(backend.observe(intent)).observation is OperationObservation.RECEIPT
    assert _run(backend.admit(intent)).decision is AdmissionDecision.EXISTING_RECEIPT


def test_host_ledger_reader_never_reports_non_application_as_a_success(tmp_path):
    from backend.agent_runtime.harness_ports import HostLedgerReader

    journal, context = _ledger(tmp_path)
    intent = _intent(context, tool_name="write_file")
    _record(journal, context, intent, "outcome_unknown")
    journal.reconcile_operation(intent.operation_id, decision="not_applied", current_hash=None)

    reader = HostLedgerReader(journal, context.project_id)
    receipt, = reader.receipts(context.turn_id)
    assert receipt.state is EffectState.FAILED
    assert receipt.result["reconciled_as"] == "not_applied"
    assert _run(_backend(context).observe(intent)).observation is OperationObservation.ABSENT


def test_non_application_is_not_a_completed_write_when_the_checkpoint_is_missing(tmp_path):
    from backend.agent_service import AgentEngineBlocked, AgentService

    journal, context = _ledger(tmp_path)
    service = AgentService(lambda _: context.store, lambda _: tmp_path)
    intent = _intent(context, tool_name="write_file")
    interaction = {
        "kind": "approval", "status": "resolved", "decision": {"approved": True},
        "turn_id": context.turn_id, "tool_name": intent.tool_name,
        "tool_call_id": intent.call_id, "args_hash": _host_hash(intent),
    }
    _record(journal, context, intent, "outcome_unknown")
    journal.reconcile_operation(intent.operation_id, decision="not_applied", current_hash=None)
    with pytest.raises(AgentEngineBlocked):
        service._require_approved_batch_is_resumable(journal, context.turn_id, [interaction])


@pytest.mark.parametrize("verdict,blocks,applied", [
    (None, True, False), ({"reconciled_as": "bad"}, True, False), (["invalid"], True, False),
    ({"reconciled_as": "not_applied"}, False, False), ({"reconciled_as": "applied"}, False, True),
])
def test_only_explicit_reconciliation_unblocks_mutation_and_classifies_retries(tmp_path, verdict, blocks, applied):
    journal, context = _ledger(tmp_path)
    _record(journal, context, _intent(context), "reconciled", result=verdict)
    assert journal.has_unknown_outcome_operation(context.turn_id) is blocks
    assert journal.has_unknown_mutating_operation(context.turn_id) is (blocks or applied)
    assert journal.has_reconciled_applied_operation(context.turn_id) is applied
