"""HS09 第一片：宿主网关照常当权威，harness 只做委托。

方案 §5.4 要求两种执行后端**互斥**：独立模式由通用后端记 intent/回执，Yanxu 迁移期由宿主
网关完整持有授权与台账，harness **不得**在它外面再记一笔 intent 或再建一个批准。

所以这里断言的不是「能跑通」，而是三条边界：

1. `begin()` 什么都不写（宿主台账才是权威）；
2. `execute()` 只经由 `AgentToolRegistry.invoke_tool_neutral`，宿主的结果原样变成 receipt；
3. 需要批准时 harness 在**调用宿主之前**就挂起 —— 宿主网关一次都没被调用，
   于是不可能出现「第二个批准」。
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from backend.agent_runtime.harness_ports import HostLedgerReader, HostToolGatewayBackend
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolDeferred, ToolRejected
from backend.agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition
from backend.story_state import StoryStateStore
from yanxu_harness.runtime import Principal, RunContext, RunIdentity
from yanxu_harness.tools import (
    ConservativePolicy,
    EffectState,
    InMemoryApprovalStore,
    InvocationStatus,
    ToolGateway,
    ToolInvocation,
    ToolRegistry,
)
from yanxu_harness.tools import ToolDefinition as HarnessToolDefinition
from yanxu_harness.tools.definition import ToolEffect
from yanxu_harness.tools.execution import ToolIntent


class _EchoArgs(BaseModel):
    value: str = "ok"


def run(coro):
    return asyncio.run(coro)


def _host_registry(handler) -> AgentToolRegistry:
    return AgentToolRegistry(
        [
            ToolDefinition(
                name="echo",
                description="Echo one value back.",
                args_model=_EchoArgs,
                category="story.read",
                access="read",
                handler=handler,
            )
        ]
    )


def _host_context(tmp_path: Path) -> AgentToolContext:
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        workspace_root=tmp_path,
    )


def _intent(operation_id: str = "run-1:call-1") -> ToolIntent:
    return ToolIntent(
        operation_id=operation_id,
        namespace="alpha",
        tool_name="echo",
        tool_version="1",
        args_hash="sha256:x",
        call_id="call-1",
        run_id="run-1",
    )


def _delegated(tmp_path: Path, registry: AgentToolRegistry, *, calls: list[str] | None = None):
    calls = calls if calls is not None else []

    async def invoke(name: str, tool_context: Any, call_id: str, raw_args: Any) -> Any:
        calls.append(name)
        return await registry.invoke_tool_neutral(name, tool_context, call_id, raw_args)

    backend = HostToolGatewayBackend(
        invoke=invoke,
        context_factory=lambda _context, _intent: _host_context(tmp_path),
    )
    return backend, calls


# --- 模式声明 ---------------------------------------------------------------


def test_the_delegated_backend_declares_host_ownership(tmp_path):
    backend, _calls = _delegated(tmp_path, _host_registry(lambda _c, _a: {"ok": True}))
    assert backend.ownership == "host"
    assert backend.durable is True


def test_a_backend_that_claims_the_wrong_ownership_is_refused(tmp_path):
    from yanxu_harness.errors import ContractError

    with pytest.raises(ContractError):
        HostToolGatewayBackend(
            invoke=lambda *a: None,  # type: ignore[arg-type]
            context_factory=lambda *a: None,
            ownership="harness",
        )


# --- 不记第二笔 -------------------------------------------------------------


def test_begin_records_nothing_and_calls_no_host_gateway(tmp_path):
    backend, calls = _delegated(tmp_path, _host_registry(lambda _c, _a: {"ok": True}))
    assert run(backend.begin(_intent())) is None
    assert calls == [], "begin() must not reach the host gateway"


def test_settle_is_a_noop_because_the_host_already_committed(tmp_path):
    backend, calls = _delegated(tmp_path, _host_registry(lambda _c, _a: {"ok": True}))
    assert run(backend.settle(_intent_receipt())) is None


def _intent_receipt():
    from yanxu_harness.tools.execution import ToolReceipt

    return ToolReceipt(operation_id="run-1:call-1", state=EffectState.SUCCEEDED, result={})


# --- 结果映射 ---------------------------------------------------------------


def test_a_host_success_becomes_a_succeeded_receipt(tmp_path):
    backend, calls = _delegated(tmp_path, _host_registry(lambda _c, args: {"echo": args.value}))
    receipt = run(backend.execute(_intent(), None, {"value": "hi"}, None))
    assert receipt.state is EffectState.SUCCEEDED
    assert receipt.result == {"echo": "hi"}
    assert calls == ["echo"], "the host gateway is the only call path"


def test_a_pydantic_argument_model_is_accepted(tmp_path):
    backend, _calls = _delegated(tmp_path, _host_registry(lambda _c, args: {"echo": args.value}))
    receipt = run(backend.execute(_intent(), None, _EchoArgs(value="from-model"), None))
    assert receipt.result == {"echo": "from-model"}


def test_a_deferred_call_is_a_state_not_a_failure(tmp_path):
    async def deferred(_ctx, _args):
        raise ToolDeferred(metadata={"kind": "approval", "preview": {"a": 1}})

    backend, _calls = _delegated(tmp_path, _host_registry(deferred))
    receipt = run(backend.execute(_intent(), None, {"value": "x"}, None))
    assert receipt.state is EffectState.DEFERRED
    assert receipt.details == {"kind": "approval", "preview": {"a": 1}}
    # A deferred call is neither settled nor retryable: a human has to decide.
    assert not receipt.settled
    assert not __import__("yanxu_harness.tools.execution", fromlist=["x"]).should_retry(receipt.state)


def test_a_host_rejection_stays_a_rejection(tmp_path):
    async def rejected(_ctx, _args):
        raise ToolRejected("story_state_error: 章节不存在")

    backend, _calls = _delegated(tmp_path, _host_registry(rejected))
    receipt = run(backend.execute(_intent(), None, {"value": "x"}, None))
    assert receipt.state is EffectState.REJECTED
    assert "章节不存在" in receipt.detail


def test_invalid_arguments_from_the_host_stay_invalid(tmp_path):
    async def invalid(_ctx, _args):
        raise ToolArgsInvalid("value 不是字符串")

    backend, _calls = _delegated(tmp_path, _host_registry(invalid))
    # 宿主的 `ToolArgsInvalid` 说的是「改好了再来」；harness 保留这个区分，不折成 FAILED。
    assert run(backend.execute(_intent(), None, {"value": "x"}, None)).state is EffectState.INVALID_ARGS


def test_an_exception_the_host_gateway_classified_is_taken_at_its_word(tmp_path):
    """宿主网关是台账权威，它对处理器异常的判定就是结论，harness 不越过它重新分类。

    `invoke_tool_neutral` 的合同是「意外异常折成一次域内拒绝」—— 所以这里必须是 REJECTED，
    而不是 harness 自己再判成 UNKNOWN。反过来的那种情况见下一条。
    """

    async def boom(_ctx, _args):
        raise RuntimeError("handler exploded after the write")

    backend, _calls = _delegated(tmp_path, _host_registry(boom))
    receipt = run(backend.execute(_intent(), None, {"value": "x"}, None))
    assert receipt.state is EffectState.REJECTED
    assert "exploded" in receipt.detail


def test_an_exception_that_never_reached_the_host_ledger_is_unknown(tmp_path):
    """宿主网关自己炸了（异常越过它）时，harness 只能报 unknown，不能替它下结论。"""

    async def invoke(_name, _ctx, _call_id, _args):
        raise RuntimeError("the host gateway itself failed")

    backend = HostToolGatewayBackend(
        invoke=invoke, context_factory=lambda _c, _i: _host_context(tmp_path)
    )
    receipt = run(backend.execute(_intent(), None, {"value": "x"}, None))
    assert receipt.state is EffectState.UNKNOWN, "an unclassified failure must not be called a failure"
    assert "gateway itself failed" in receipt.detail


# --- 经 harness 网关的照常路径 ---------------------------------------------


def _harness_context() -> RunContext:
    return RunContext(
        identity=RunIdentity(namespace="alpha", session_id="s", run_id="run-1", attempt_id="a1"),
        principal=Principal(subject="author"),
    )


def _read_definition():
    return HarnessToolDefinition(
        "echo",
        "Echo one value back.",
        args_validator=lambda args: _EchoArgs(**args),
        handler=lambda _c, _a: None,  # the delegated backend ignores this handler
    )


def test_the_harness_gateway_delegates_to_the_host_and_runs_once(tmp_path):
    registry = _host_registry(lambda _c, args: {"echo": args.value})
    backend, calls = _delegated(tmp_path, registry)
    gateway = ToolGateway(
        registry=ToolRegistry([_read_definition()]),
        policy=ConservativePolicy(auto_write=True),
        approvals=InMemoryApprovalStore(),
        backend=backend,
    )
    result = run(
        gateway.invoke(
            ToolInvocation(
                call_id="call-1",
                namespace="alpha",
                tool_name="echo",
                arguments={"value": "through the harness"},
                run_id="run-1",
            ),
            _harness_context(),
        )
    )
    assert result.status is InvocationStatus.EXECUTED
    assert result.receipt.result == {"echo": "through the harness"}
    assert calls == ["echo"]


def test_an_approval_gate_stops_before_the_host_is_ever_called(tmp_path):
    """两边各建一个批准才是真的双台账；harness 必须先挂起、且不碰宿主网关。"""
    registry = _host_registry(lambda _c, args: {"echo": args.value})
    backend, calls = _delegated(tmp_path, registry)
    gateway = ToolGateway(
        registry=ToolRegistry(
            [
                HarnessToolDefinition(
                    "echo",
                    "Write one value.",
                    effects=frozenset({ToolEffect.WRITE}),
                    args_validator=lambda args: _EchoArgs(**args),
                    handler=lambda _c, _a: None,
                    preview=lambda _c, args: {"value": args.value},
                )
            ]
        ),
        policy=ConservativePolicy(),
        approvals=InMemoryApprovalStore(),
        backend=backend,
    )
    result = run(
        gateway.invoke(
            ToolInvocation(
                call_id="call-1",
                namespace="alpha",
                tool_name="echo",
                arguments={"value": "needs approval"},
                run_id="run-1",
            ),
            _harness_context(),
        )
    )
    assert result.status is InvocationStatus.AWAITING_APPROVAL
    assert result.receipt is None
    assert calls == [], "the host gateway must not be reached while the harness waits for a decision"


# --- 宿主编账只读投影 -------------------------------------------------------


def _store(tmp_path: Path):
    """The host's real ledger. `create_operation`/`list_interactions` live here,
    not on `StoryStateStore`."""
    from backend.agent_store import AgentStore

    return AgentStore(StoryStateStore(tmp_path, project_id="alpha"))


def test_a_host_operation_status_maps_without_upgrading_unknown(tmp_path):
    from backend.agent_runtime.harness_ports import OPERATION_EFFECT_STATES, receipt_from_operation

    assert set(OPERATION_EFFECT_STATES) == {
        "planned",
        "running",
        "applied",
        "failed",
        "outcome_unknown",
        "reconciled",
        "stale",
    }
    assert receipt_from_operation({"operation_id": "o", "status": "planned"}).state is EffectState.QUEUED
    assert receipt_from_operation({"operation_id": "o", "status": "running"}).state is EffectState.RUNNING
    applied = receipt_from_operation({"operation_id": "o", "status": "applied"})
    assert applied.state is EffectState.SUCCEEDED
    # 宿主把判定记在这一行、载荷记在工具结果消息里；投影只说明载荷在哪里，不伪造空结果。
    assert applied.result["payload_recorded_in_tool_result"] is True
    assert receipt_from_operation(
        {"operation_id": "o", "status": "applied", "result": {"written": "a.md"}}
    ).result == {"written": "a.md"}
    assert receipt_from_operation(
        {"operation_id": "o", "status": "failed", "error_message": "boom"}
    ).state is EffectState.FAILED
    unknown = receipt_from_operation({"operation_id": "o", "status": "outcome_unknown"})
    assert unknown.state is EffectState.UNKNOWN
    assert unknown.needs_reconciliation
    # 已核对的结果仍要区分已执行、未执行和缺少结论。
    assert receipt_from_operation(
        {"operation_id": "o", "status": "reconciled", "result": {"reconciled_as": "applied"}}
    ).state is EffectState.SUCCEEDED


@pytest.mark.parametrize("result", [None, {"via": "evidence"}, {"reconciled_as": "unrecognized"}])
def test_reconciliation_without_a_verdict_stays_unknown(result):
    from backend.agent_runtime.harness_ports import receipt_from_operation

    receipt = receipt_from_operation({"operation_id": "o", "status": "reconciled", "result": result})
    assert receipt.state is EffectState.UNKNOWN
    assert receipt.needs_reconciliation


def test_an_unknown_host_status_is_refused_not_guessed():
    from backend.agent_runtime.harness_ports import receipt_from_operation
    from yanxu_harness.errors import ContractError

    with pytest.raises(ContractError, match="unknown host operation status"):
        receipt_from_operation({"operation_id": "o", "status": "invented"})


def _running_turn(store):
    """A real running attempt: the host's ledger only accepts operations for one."""
    session = store.create_session()
    turn = store.create_turn(session["id"], request_id="ports", prompt="跑一次")
    assert store.claim_attempt(turn["current_attempt_id"], worker_id="worker") is not None
    return turn


def test_the_host_ledger_is_readable_in_the_harness_vocabulary(tmp_path):
    store = _store(tmp_path)
    turn = _running_turn(store)
    for operation_id, call_id, status in (
        ("op-applied", "call-1", "applied"),
        ("op-unknown", "call-2", "outcome_unknown"),
        ("op-failed", "call-3", "failed"),
        ("op-planned", "call-4", "planned"),
    ):
        store.create_operation(
            operation_id=operation_id,
            turn_id=turn["id"],
            attempt_id=turn["current_attempt_id"],
            tool_call_id=call_id,
            tool_name="echo",
            args_hash=f"sha256:{call_id}",
            status=status,
        )
    reader = HostLedgerReader(store, namespace="alpha")
    receipts = reader.receipts(turn["id"])
    assert {receipt.operation_id: receipt.state for receipt in receipts} == {
        "op-applied": EffectState.SUCCEEDED,
        "op-unknown": EffectState.UNKNOWN,
        "op-failed": EffectState.FAILED,
        "op-planned": EffectState.QUEUED,
    }
    unknown = reader.unknown_operations(turn["id"])
    assert [receipt.operation_id for receipt in unknown] == ["op-unknown"]
    # 宿主的时间戳是 ISO-8601 字符串，harness 记的是 epoch 秒；投影要能读，且不能因此抛错。
    assert all(receipt.at > 0 for receipt in receipts)
    # 投影是只读的：宿主的行没有被改写。
    assert store.get_operation("op-unknown")["status"] == "outcome_unknown"


def test_an_interaction_decision_maps_to_an_approval_or_a_denial():
    from backend.agent_runtime.harness_ports import approval_from_interaction
    from yanxu_harness.tools.policy import ApprovalStatus

    base = {
        "id": "interaction-1",
        "tool_call_id": "call-1",
        "tool_name": "echo",
        "args_hash": "sha256:a",
        "status": "pending",
    }
    pending = approval_from_interaction(
        base, namespace="alpha", tool_version="1", policy_version="p/1"
    )
    assert pending.status is ApprovalStatus.PENDING
    assert pending.binding.call_id == "call-1"
    assert pending.is_open()

    approved = approval_from_interaction(
        {**base, "status": "resolved", "decision": {"approved": True}},
        namespace="alpha",
        tool_version="1",
        policy_version="p/1",
    )
    assert approved.status is ApprovalStatus.APPROVED and approved.is_approved()

    denied = approval_from_interaction(
        {**base, "status": "resolved", "decision": {"approved": False}},
        namespace="alpha",
        tool_version="1",
        policy_version="p/1",
    )
    assert denied.status is ApprovalStatus.DENIED, "「批过又被拒」不能读成「还开着」或「批准」"

    expired = approval_from_interaction(
        {**base, "status": "expired"}, namespace="alpha", tool_version="1", policy_version="p/1"
    )
    assert expired.status is ApprovalStatus.EXPIRED


def test_pending_interactions_survive_a_store_reopen(tmp_path):
    """AC39 的包侧一半：重启后待审不是「消失」，投影读得到。"""
    store = _store(tmp_path)
    turn = _running_turn(store)
    store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "tool_call_id": "call-9",
                    "tool_name": "echo",
                    "args_hash": "sha256:deferred",
                    "preview": {"value": "需要批准"},
                }
            ],
            "batch_id": "batch-1",
            "version": 1,
        },
        result_history=[],
    )
    reopened = _store(tmp_path)
    reader = HostLedgerReader(reopened, namespace="alpha")
    pending = reader.pending_approvals(turn["id"])
    assert len(pending) == 1
    assert pending[0].binding.call_id == "call-9"
    assert pending[0].is_open()


# --- 委托模式：策略与批准都不另建权威 ---------------------------------------


def test_the_delegating_policy_only_decides_visibility():
    from backend.agent_runtime.harness_ports import DelegatingPolicy
    from yanxu_harness.tools import PolicyKind

    policy = DelegatingPolicy()
    decision = policy.decide(
        definition=HarnessToolDefinition(
            "echo", "…", effects=frozenset({ToolEffect.WRITE}),
            args_validator=lambda a: a, handler=lambda _c, _a: None,
            preview=lambda _c, a: a,
        ),
        context=None,
        exposed=True,
    )
    # 写工具在这里也放行：授权是宿主网关的判定，harness 再判一次就是第二个权威。
    assert decision.kind is PolicyKind.ALLOW
    assert "host gateway" in decision.reason
    hidden = policy.decide(definition=HarnessToolDefinition("echo", "…"), context=None, exposed=False)
    assert hidden.kind is PolicyKind.DENY


def test_the_host_approval_store_refuses_to_create_a_second_approval(tmp_path):
    from backend.agent_runtime.harness_ports import AgentStoreApprovalStore
    from yanxu_harness.errors import ContractError
    from yanxu_harness.tools.policy import Approval, ApprovalBinding

    store = _store(tmp_path)
    approvals = AgentStoreApprovalStore(store, turn_id="turn-1", namespace="alpha")
    binding = ApprovalBinding(
        namespace="alpha", call_id="call-1", tool_name="echo", tool_version="1", args_hash="sha256:a"
    )
    with pytest.raises(ContractError, match="second ledger"):
        run(approvals.put(Approval(binding=binding)))
    with pytest.raises(ContractError, match="host's to re-issue"):
        run(approvals.supersede(binding))
    with pytest.raises(ContractError, match="only an author decision"):
        run(approvals.decide("k", __import__("yanxu_harness.tools.policy", fromlist=["x"]).ApprovalStatus.EXPIRED, "a"))


def test_an_approved_write_runs_once_through_the_host_gateway(tmp_path):
    """委托模式全链：harness 网关 → 宿主网关（ask 模式）→ 作者批准 → 一次真实写入。

    这条是把「两种执行后端互斥」从文档变成证据：授权、批准、operation 台账、文档写入
    全部留在宿主，harness 只负责顺序与状态，且**没有**第二笔批准或第二笔 intent。
    """
    from backend.agent_runtime.harness_ports import (
        AgentStoreApprovalStore,
        DelegatingPolicy,
        HostToolGatewayBackend,
    )
    from backend.agent_tools import WriteFileArgs, _preview_write_file, _write_file
    from backend.document_service import DocumentService
    from yanxu_harness.tools.policy import ApprovalStatus

    store = _store(tmp_path)
    turn = _running_turn(store)
    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="write_file",
                description="Write UTF-8 text inside the project workspace.",
                args_model=WriteFileArgs,
                category="workspace.write",
                access="mutate",
                requires_approval=True,
                sequential=True,
                risk_level="medium",
                preview=_preview_write_file,
                handler=_write_file,
            )
        ]
    )
    approvals = AgentStoreApprovalStore(
        store, turn_id=turn["id"], namespace="alpha", policy_version="host-ledger/1"
    )
    calls: list[str] = []

    def host_context(_context, intent):
        return AgentToolContext(
            project_id="alpha",
            session_id=turn["session_id"],
            turn_id=turn["id"],
            run_id="run-1",
            attempt_id=turn["current_attempt_id"],
            store=StoryStateStore(tmp_path, project_id="alpha"),
            notes_root=tmp_path,
            workspace_root=tmp_path,
            authorization_mode="ask",
            operation_id=intent.operation_id,
            # 宿主网关「等作者」的两个前置：没有 operation journal 就没法结算，
            # `defer_unapproved` 不打开时它会直接抛拒绝而不是挂起。宿主 runner/service 里
            # 就是这两处（`runner.py` / `agent_service.py`），委托模式必须把它们照原样传进去。
            operation_journal=store,
            defer_unapproved=True,
        )

    async def invoke(name, tool_context, call_id, raw_args):
        calls.append(name)
        return await registry.invoke_tool_neutral(name, tool_context, call_id, raw_args)

    gateway_ = ToolGateway(
        registry=ToolRegistry(
            [
                HarnessToolDefinition(
                    "write_file",
                    "Write UTF-8 text inside the project workspace.",
                    effects=frozenset({ToolEffect.WRITE}),
                    # 校验器收的是 mapping，不是模型类本身（宿主网关自己再校验一次）。
                    args_validator=lambda arguments: WriteFileArgs(**arguments),
                    handler=lambda _c, _a: None,  # delegated: the host handler runs
                    preview=lambda _c, args: {"path": args.path},
                )
            ]
        ),
        policy=DelegatingPolicy(),
        approvals=approvals,
        backend=HostToolGatewayBackend(invoke=invoke, context_factory=host_context),
    )

    call = ToolInvocation(
        call_id="call-write-1",
        namespace="alpha",
        tool_name="write_file",
        arguments={"path": "drafts/scene.md", "content": "第一稿"},
        run_id="run-1",
        operation_id="op-write-1",
    )

    first = run(gateway_.invoke(call, _harness_context()))
    assert first.status is InvocationStatus.DEFERRED, "ask 模式必须先等作者，而不是写下去"
    assert not first.status.succeeded
    assert calls == ["write_file"], "宿主网关被问了一次"
    assert not (tmp_path / "drafts/scene.md").exists(), "批准前不能有正文"

    # 「谁把挂起落成一条 durable interaction」是宿主 runner/service 的职责（`persist_deferred_interaction`），
    # 委托模式里 harness **不**代劳 —— 这正是 `AgentStoreApprovalStore.put` 会拒绝写入的原因。
    store.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "tool_call_id": "call-write-1",
                    "tool_name": "write_file",
                    "args": {"path": "drafts/scene.md", "content": "第一稿"},
                    # 宿主把 operation id 冻在预览里：批准绑定的就是这一笔，
                    # 恢复时网关从预览取回它去认 journal。
                    "preview": {
                        "operation": "write_file",
                        "path": "drafts/scene.md",
                        "operation_id": "op-write-1",
                    },
                }
            ],
            "batch_id": "batch-write-1",
            "version": 1,
        },
        result_history=[],
    )

    pending = approvals.all()
    assert len(pending) == 1 and pending[0].is_open()
    decided = run(
        approvals.decide(pending[0].binding.key(), ApprovalStatus.APPROVED, "author", note="可以")
    )
    assert decided.is_approved()

    # 恢复时把「哪一笔已经批过」交回网关同样是宿主的活（服务端从已解决交互构造这份映射）。
    resolved = store.list_interactions(turn["id"], include_resolved=True)[0]
    approved_binding = {
        "status": "resolved",
        # 宿主判定用的是 `_tool_args_hash(raw_args)`；投影按同一函数算，两侧指纹才对得上。
        "args_hash": decided.binding.args_hash,
        "preview": dict(resolved.get("preview") or {}),
    }

    def host_context_with_approval(_context, intent):
        return replace(
            host_context(_context, intent),
            approved_interactions={"call-write-1": approved_binding},
            operation_id=intent.operation_id,
        )

    gateway_._backend.context_factory = host_context_with_approval  # type: ignore[attr-defined]

    second = run(gateway_.invoke(call, _harness_context()))
    assert second.status is InvocationStatus.EXECUTED, second.reason
    assert (tmp_path / "drafts/scene.md").read_text(encoding="utf-8") == "第一稿"

    # 台账仍然只有一套：宿主自己的文档 operation 日志，只有一条 applied。
    service = DocumentService(StoryStateStore(tmp_path, project_id="alpha"), tmp_path)
    assert service.operation_status("op-write-1")["status"] == "applied"
    assert (tmp_path / "drafts/scene.md").read_text(encoding="utf-8") == "第一稿"

    # 再问一次：委托模式里幂等是**宿主的**职责（它认 operation id），harness 不需要自己的台账；
    # 这也正是 `begin()` 不写第二笔 intent 仍然安全的原因。
    # 再问一次：宿主账本已经把这一笔记成了 applied，HA02 起 harness **读账本**而不是再问一遍宿主
    # （委托后端实现了 `RecoverableLedger`，`review`/`admit` 能读回证据）。幂等仍由宿主账本保证，
    # 只是这次连宿主网关都不必再进 —— 少一次宿主调用，写入次数不变。
    third = run(gateway_.invoke(call, _harness_context()))
    assert third.status is InvocationStatus.REPLAYED, third.reason
    assert third.receipt is not None and third.receipt.state is EffectState.SUCCEEDED
    assert (tmp_path / "drafts/scene.md").read_text(encoding="utf-8") == "第一稿"
    assert service.operation_status("op-write-1")["status"] == "applied"
    assert calls == ["write_file", "write_file"], (
        "第三问由宿主账本的证据回答，不再进宿主网关；『不被重写』这条由上面的文件内容与状态共同钉住"
    )


# --- 宿主控制流不是工具结果 -------------------------------------------------


class _HostLoopCircuitOpen(Exception):
    """Stand-in for the host's loop-safety signals (`AgentLoopCircuitOpen` etc.).

    它们是**控制流**，不是工具结果：宿主上层会把它们翻成一次「这一跑到此为止」的回执，
    而不是一次失败的工具调用。委托后端如果把它们归成 `UNKNOWN`，那条路就断了。
    """


def test_a_host_control_flow_exception_must_not_be_swallowed_as_unknown(tmp_path):
    """`passthrough` 里的异常必须原样穿过去。

    RED 记录：没有这个参数时，委托后端把所有非中立异常都判成 `EffectState.UNKNOWN`
    （委托模式的保守默认），于是宿主的循环安全信号会变成「结果未知的工具调用」——
    上层再也看不到「停止这一跑」的判定。这条把那个坑钉住。
    """

    async def raises(_name, _ctx, _call_id, _args):
        raise _HostLoopCircuitOpen("计划预算用尽")

    backend = HostToolGatewayBackend(
        invoke=raises,
        context_factory=lambda _c, _i: _host_context(tmp_path),
        passthrough=(_HostLoopCircuitOpen,),
    )
    with pytest.raises(_HostLoopCircuitOpen, match="计划预算用尽"):
        run(backend.execute(_intent(), None, {"value": "x"}, None))
    assert backend.observed == [], "穿过去的异常不该被记成一张收据"


def test_an_undeclared_exception_is_still_unknown(tmp_path):
    """不声明就还是 UNKNOWN —— 保守默认不变，只是可以显式豁免控制流。"""

    async def raises(_name, _ctx, _call_id, _args):
        raise _HostLoopCircuitOpen("没声明")

    backend = HostToolGatewayBackend(invoke=raises, context_factory=lambda _c, _i: _host_context(tmp_path))
    receipt = run(backend.execute(_intent(), None, {"value": "x"}, None))
    assert receipt.state is EffectState.UNKNOWN


def test_a_passthrough_class_is_type_checked(tmp_path):
    """传进来的必须是异常类，否则运行时才发现就太晚。"""
    from yanxu_harness.errors import ContractError

    with pytest.raises(ContractError, match="passthrough"):
        HostToolGatewayBackend(
            invoke=lambda *a: None,  # type: ignore[arg-type]
            context_factory=lambda *a: None,
            passthrough=(object,),  # type: ignore[arg-type]
        )
