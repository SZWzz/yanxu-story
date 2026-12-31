"""The executable tool path: the harness gateway, delegating to the host registry.

Plan §5.4 fixes two mutually exclusive execution backends. This module wires the
**delegated** one into the product path: `run_gateway_tool` no longer calls
`AgentToolRegistry.invoke_tool_neutral` directly — it goes through
:class:`yanxu_harness.tools.ToolGateway`, whose backend calls exactly that same
registry method. The host keeps owning authorization, the argument fingerprint,
the operation journal, the interaction records and the Story Commit path; the
harness layer adds the layer ordering (visibility → validation → policy →
approval → intent → execute → settle) and its status vocabulary.

What this module must not do, and does not:

* **no second intent or approval** — the delegated backend's ``begin()`` writes
  nothing, and the policy is :class:`DelegatingPolicy` (allow), because deciding
  again here would be a second source of truth;
* **no re-classification of the host's control flow** — the host's loop-safety
  signals travel through ``passthrough`` untouched (see
  :class:`~backend.agent_runtime.harness_ports.HostToolGatewayBackend`);
* **no argument rewriting** — the harness's validator is the identity function and
  the intent carries the model's raw arguments, so the host's own
  ``_tool_args_hash`` sees exactly what the model asked for.

The equivalence with the direct call is asserted call-by-call in
``tests/agent_runtime/test_dual_execution_contract.py``.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from typing import Any, Mapping

from pydantic import ValidationError

from yanxu_harness.errors import OutcomeUnknown
from yanxu_harness.runtime import Cancellation, Principal, RunContext, RunIdentity
from yanxu_harness.tools import (
    EffectState,
    InvocationStatus,
    ToolDefinition as HarnessToolDefinition,
    ToolEffect,
    ToolGateway,
    ToolInvocation,
    ToolRegistry,
)
from yanxu_harness.tools.outcomes import (
    ToolArgsInvalid,
    ToolCancelled,
    ToolDeferred,
    ToolRejected,
)

from .harness_ports import AgentStoreApprovalStore, DelegatingPolicy, HostToolGatewayBackend

__all__ = ["HarnessToolPath", "harness_definition_for", "PASSTHROUGH_EXCEPTIONS"]


def _passthrough_exceptions() -> tuple[type[BaseException], ...]:
    """The host's own control-flow signals, resolved lazily.

    Imported here rather than at module import time so this module stays
    importable when the guard module is absent, and so a missing name is a clear
    error instead of a silent empty tuple.
    """
    from ..agent_store import AgentConflict
    from ..agent_tools import (
        AgentOutcomeUnknown,
        AgentLoopCircuitOpen,
        AgentPlanBudgetExceeded,
        AgentPlanPhaseViolation,
    )

    # `AgentConflict` 是帐本/lease 的宿主控制流：掉 lease 的 worker 没有资格结算，
    # 这一笔要停在 running 交给恢复判 unknown，不能被折成「工具执行结果未知」。
    # `AgentOutcomeUnknown` 同样不在这里被 reinterpret：它代表**远端**效果未知，
    # 由 `run_gateway_tool` 换成整停载荷。
    return (
        AgentLoopCircuitOpen,
        AgentPlanBudgetExceeded,
        AgentPlanPhaseViolation,
        AgentConflict,
        AgentOutcomeUnknown,
    )


PASSTHROUGH_EXCEPTIONS: tuple[type[BaseException], ...] = ()


def _budget_identity(value: str) -> str:
    """Keep legacy keys unless a composite exceeds TypedBudgetDispatch's byte limit."""
    raw = value.encode("utf-8")
    return value if len(raw) <= 256 else "tool-sha256:" + hashlib.sha256(raw).hexdigest()


def _effects(definition: Any) -> frozenset[ToolEffect]:
    access = str(getattr(definition, "access", "read") or "read")
    if access == "read":
        return frozenset({ToolEffect.READ})
    if access == "propose":
        return frozenset({ToolEffect.PROPOSE})
    return frozenset({ToolEffect.WRITE})


def harness_definition_for(definition: Any) -> HarnessToolDefinition:
    """Project one host tool definition onto the harness's declaration.

    Two deliberate non-mappings, both discovered by running the contract tests:

    * **the validator is the identity function** — the host gateway is the
      authority on arguments; a second validator here would either change the raw
      arguments (breaking the host's ``_tool_args_hash``) or duplicate a rule that
      already lives one layer down;
    * **the preview is not the host's preview** — calling the host's preview from
      this layer would run host code *earlier* than it runs today (before the host
      gateway has decided anything), and its failures would surface with different
      types and at a different moment. The host preview stays where it is, inside
      the host gateway; the harness's declaration carries a neutral placeholder
      that says so, and in delegated mode the binding it feeds is inert anyway
      (:class:`DelegatingPolicy` never asks for an approval) while the suspension
      payload the author sees comes from the host's own ``ToolDeferred`` metadata.
    """
    effects = _effects(definition)
    kwargs: dict[str, Any] = {
        "effects": effects,
        "args_validator": lambda arguments: dict(arguments),
        "handler": lambda _context, _arguments: None,  # the host handler runs one layer down
        "description": str(getattr(definition, "description", "") or definition.name),
        "result_char_limit": int(getattr(definition, "max_result_chars", 8000) or 8000),
    }
    if effects != frozenset({ToolEffect.READ}):
        kwargs["preview"] = lambda _harness_context, _arguments: {
            "delegated": True,
            "tool": definition.name,
            "note": "the host gateway computes the authoritative preview",
        }
    # A host tool that owns a live binding (MCP) hands its drift/revocation guard through
    # this bridge; dropping it here is exactly the silent upgrade the frozen definition
    # exists to prevent. The guard is run by :meth:`HarnessToolPath.invoke` *before* the
    # gateway records an intent, never inside a handler.
    guard = getattr(definition, "dispatch_guard", None)
    if callable(guard):
        kwargs["dispatch_guard"] = guard
    return HarnessToolDefinition(str(definition.name), **kwargs)


@dataclass
class HarnessToolPath:
    """Runs one host tool call through the harness gateway.

    One instance per registry; the per-call state (the host tool context, the run
    context, the invocation) is built inside :meth:`invoke`.
    """

    registry: Any
    passthrough: tuple[type[BaseException], ...] = ()

    def _definition(self, name: str) -> HarnessToolDefinition:
        return harness_definition_for(self.registry.get(name))

    def _run_context(self, tool_context: Any, operation_id: str) -> RunContext:
        namespace = str(getattr(tool_context, "project_id", "") or "unknown-project")
        # The host tracks cancellation through `is_cancelled`/`worker_id`/`lease_token`
        # inside its own gateway, so this layer only forwards a cancellation token
        # when the caller already handed it one of *ours*: inventing a token here
        # would make this path believe it can stop a run the host is running.
        cancellation = getattr(tool_context, "cancellation_token", None)
        optional = {"cancellation": cancellation} if isinstance(cancellation, Cancellation) else {}
        return RunContext(
            identity=RunIdentity(
                namespace=namespace,
                session_id=str(getattr(tool_context, "session_id", "") or "session"),
                run_id=str(getattr(tool_context, "run_id", "") or "run"),
                attempt_id=str(getattr(tool_context, "attempt_id", "") or "attempt"),
                operation_id=operation_id,
            ),
            principal=Principal(subject="author"),
            labels={"tool_call_id": str(getattr(tool_context, "tool_call_id", "") or "")},
            **optional,
        )

    async def invoke(
        self, name: str, tool_context: Any, tool_call_id: str, arguments: Mapping[str, Any]
    ) -> Any:
        """Return the handler's result, or raise the host's neutral outcome.

        The exception vocabulary is the host's own (`agent_tool_outcomes`), so the
        caller cannot tell this apart from the direct registry call — which is the
        point, and is asserted by the dual-path contract test.
        """
        passthrough = self.passthrough or _passthrough_exceptions()
        declaration = self._definition(name)
        operation_id = str(getattr(tool_context, "operation_id", "") or "")
        if not operation_id:
            # 用宿主自己的 operation 身份（session:turn:tool_call_id:参数指纹）：宿主账本按这个 id
            # 落库，包的恢复路径也按 `ToolInvocation.operation_id` 去问账本 —— 两边用同一个 id
            # 才谈得上「读回证据」。`tool_call_id` 单独当 id 不行：provider 会在不同回合重用它。
            from ..agent_tools import operation_identity

            operation_id = operation_identity(
                session_id=str(getattr(tool_context, "session_id", "") or ""),
                turn_id=str(getattr(tool_context, "turn_id", "") or ""),
                tool_call_id=str(tool_call_id),
                args=dict(arguments),
            )
        run_context = self._run_context(tool_context, operation_id)

        # Drift / revocation refusal runs *before* admission: a frozen definition that no
        # longer matches the live catalog must produce zero remote dispatch and zero
        # journal intent, and the author's pending approval must stay explainable.
        guard = declaration.dispatch_guard
        if callable(guard):
            refusal = guard(
                {
                    "call_id": str(tool_call_id),
                    "tool_name": name,
                    "arguments": dict(arguments),
                    "operation_id": operation_id,
                }
            )
            if refusal:
                # 漂移/撤权使原审批失效：先撤掉那条等待（作者能看懂为什么），再以
                # approval_stale 拒绝。远端零次、后续模型请求零次。
                journal = getattr(tool_context, "operation_journal", None)
                mark_stale = getattr(journal, "mark_interaction_stale", None)
                if callable(mark_stale):
                    try:
                        mark_stale(
                            turn_id=str(getattr(tool_context, "turn_id", "") or ""),
                            tool_call_id=str(tool_call_id),
                            reason=f"the frozen MCP binding no longer matches the live catalog: {refusal}",
                        )
                    except Exception:  # noqa: BLE001 - no interaction row is not an error
                        pass
                raise ToolRejected(f"approval_stale: {refusal}")

        replay_guard = {"refused": False}

        async def host_call(
            host_name: str, host_context: Any, call_id: str, raw_arguments: Mapping[str, Any]
        ) -> Any:
            if replay_guard["refused"]:
                # 理论上到不了：只读重放必须由 `admit` 命中已结算回执后短路。真到了这里
                # 说明回执在预检之后消失了 —— 宁可拒绝，也不能无派发权执行一次。
                raise ToolRejected(
                    "budget_refused: the applied receipt vanished before the read-only replay"
                )
            return await self.registry.invoke_tool_neutral(
                host_name, host_context, call_id, dict(raw_arguments)
            )

        backend = HostToolGatewayBackend(
            invoke=host_call,
            context_factory=lambda _context, _intent: tool_context,
            passthrough=tuple(passthrough),
            # 恢复路径需要把「已证明的收敛」写回宿主账本（网关的 promote）。没有 journal 的
            # 调用（例如没有 operation journal 的嵌入用法）仍然只是没有这个能力，不是错误。
            journal_factory=lambda: getattr(tool_context, "operation_journal", None),
        )
        gateway = ToolGateway(
            registry=ToolRegistry([declaration]),
            policy=DelegatingPolicy(),
            approvals=AgentStoreApprovalStore(
                getattr(tool_context, "operation_journal", None),
                turn_id=str(getattr(tool_context, "turn_id", "") or ""),
                namespace=str(getattr(tool_context, "project_id", "") or "unknown-project"),
            )
            if getattr(tool_context, "operation_journal", None) is not None
            else _NoApprovals(),
            backend=backend,
        )
        # AC32：工具入口也走同一份 typed 账（unit=`dispatches`）。预留拿不到派发权
        # 就零远端调用；成功/远端失败结算；等作者/被拒/参数非法没有真实派发，释放；
        # 取消/未知持续占额，不做免费重试。
        meter = getattr(tool_context, "dispatch_meter", None)
        reservation = None
        replay_only = False
        if meter is not None:
            # R-HUP-R2：先按原身份核对宿主账本。同一 operation（含参数指纹/作用域/
            # attempt）的**已证明成功**回执可以直接只读重放：不消耗新额度，也不调用
            # handler。不是 applied / 缺回执 / 身份不符才进入新派发。
            if _applied_receipt_for(
                tool_context,
                operation_id=operation_id,
                name=name,
                arguments=arguments,
            ):
                replay_only = True
                replay_guard["refused"] = True
            else:
                # 同一个 operation 的**重放**（同一 attempt）沿用同一派发身份；审批恢复/
                # 重试是新 attempt、也是真正的新派发，身份必须不同 —— 否则上一 attempt
                # 已释放的 reservation 会被幂等读回，批准后的写入反而被预算拒绝。
                dispatch_attempt = str(getattr(tool_context, "attempt_id", "") or "")
                reservation = await meter.reserve(
                    dispatch_identity=_budget_identity(
                        f"tool:{operation_id}:{dispatch_attempt}"
                        if dispatch_attempt
                        else f"tool:{operation_id}"
                    ),
                    request_instance=_budget_identity(operation_id),
                )
                if reservation is None:
                    raise ToolRejected(
                        "budget_refused: 本回合工具调用配额已用尽，无法继续执行新工具。"
                        "请停止调用工具，基于已有结果总结已完成进展并列出未完成项。"
                    )
        try:
            result = await gateway.invoke(
                ToolInvocation(
                    call_id=str(tool_call_id),
                    namespace=run_context.identity.namespace,
                    tool_name=name,
                    arguments=dict(arguments),
                    run_id=run_context.identity.run_id,
                    session_id=run_context.identity.session_id,
                    operation_id=operation_id,
                ),
                run_context,
            )
        except BaseException:
            if reservation is not None:
                await meter.unknown(reservation, "tool_outcome_unknown")
            raise
        if reservation is not None:
            status = result.status
            if status in (InvocationStatus.EXECUTED, InvocationStatus.REPLAYED, InvocationStatus.FAILED):
                await meter.settle(reservation)
            elif status in (
                InvocationStatus.DEFERRED,
                InvocationStatus.DENIED,
                InvocationStatus.INVALID_ARGS,
            ):
                await meter.release(reservation, note="tool_not_dispatched")
            else:
                # CANCELLED / UNKNOWN：无法证明没有远端效果，持续占额。
                await meter.unknown(reservation, "tool_outcome_unknown")
        elif replay_only and result.status is not InvocationStatus.REPLAYED:
            # 只读重放却拿到别的状态：账本在预检与调用之间变了，不能把结果当成功，
            # 也不能在没有派发权的情况下执行。显式拒绝（unknown 保持 unknown 词汇）。
            if result.status is InvocationStatus.UNKNOWN:
                raise OutcomeUnknown(
                    result.operation_id or operation_id,
                    result.reason or "the applied receipt could not be re-read",
                )
            raise ToolRejected(
                "budget_refused: no readable applied receipt for this operation"
            )
        return _translate(result, name)


class _NoApprovals:
    """A store that refuses every write: delegated mode never records approvals here."""

    async def get(self, key: str) -> None:
        return None

    async def put(self, approval: Any) -> Any:
        raise ToolRejected(
            "delegated mode: the host records its own interaction; "
            "the harness never creates a second approval"
        )

    async def supersede(self, binding: Any) -> Any:
        raise ToolRejected("delegated mode: a superseded question is the host's to re-issue")

    async def decide(self, key: str, status: Any, decided_by: str, note: str = "") -> Any:
        raise ToolRejected("delegated mode: decisions are recorded through the host store")


def _applied_receipt_for(
    tool_context: Any,
    *,
    operation_id: str,
    name: str,
    arguments: Mapping[str, Any],
) -> bool:
    """R-HUP-R2：这一笔是否只是读取同一 operation 的**已证明成功**回执。

    只读宿主账本，不写、不派发、不消耗额度。任何不确定（读不出、不是 applied、
    参数指纹/工具名/作用域/attempt 身份不符）都返回 False —— 调用方随后按
    "没有派发权"拒绝。`unknown` 与缺证据永远不会被这里当成成功。
    """

    journal = getattr(tool_context, "operation_journal", None)
    get = getattr(journal, "get_operation", None)
    if not callable(get):
        return False
    try:
        row = get(str(operation_id))
    except Exception:  # noqa: BLE001 - 读不出账本就是"没有可读回执"
        return False
    if not isinstance(row, Mapping):
        return False
    status = str(row.get("status") or "")
    result = row.get("result")
    applied = status == "applied" or (
        status == "reconciled"
        and isinstance(result, Mapping)
        and str(result.get("reconciled_as") or "") == "applied"
    )
    if not applied:
        return False
    from ..agent_tools import _tool_args_hash

    required = {
        "tool_name": str(name),
        "args_hash": _tool_args_hash(dict(arguments or {})),
        "turn_id": str(getattr(tool_context, "turn_id", "") or ""),
        "project_id": str(getattr(tool_context, "project_id", "") or ""),
    }
    actual = {key: str(row.get(key) or "") for key in required}
    for key, wanted in required.items():
        if actual[key] != wanted:
            return False
    for key in ("session_id", "attempt_id"):
        wanted = str(getattr(tool_context, key, "") or "")
        stored = str(row.get(key) or "")
        if wanted and stored and stored != wanted:
            return False
    return True


def _translate(result: Any, tool_name: str) -> Any:
    """Turn the harness's invocation result back into the host's vocabulary."""
    status = result.status
    if status is InvocationStatus.EXECUTED or status is InvocationStatus.REPLAYED:
        return result.receipt.result
    if status is InvocationStatus.DEFERRED:
        raise ToolDeferred(
            result.reason or "waiting for the author",
            metadata=dict(result.receipt.details) if result.receipt is not None else {},
        )
    if status is InvocationStatus.DENIED:
        raise ToolRejected(result.reason or f"{tool_name} was refused")
    if status is InvocationStatus.INVALID_ARGS:
        raise ToolArgsInvalid(result.reason or f"{tool_name}: invalid arguments")
    if status is InvocationStatus.CANCELLED:
        raise ToolCancelled(result.reason or "cancelled before the tool ran")
    if status is InvocationStatus.FAILED:
        raise ToolRejected(result.reason or f"{tool_name} failed")
    if status is InvocationStatus.UNKNOWN:
        # The host gateway classifies its own failures, so an unproven outcome here
        # means the harness layer itself could not settle — fail loudly rather than
        # hand the caller a guess.
        raise OutcomeUnknown(result.operation_id, result.reason)
    if status is InvocationStatus.AWAITING_APPROVAL:  # pragma: no cover - policy is allow
        raise ToolDeferred(result.reason or "waiting for the author", metadata={})
    raise ToolRejected(f"{tool_name}: unexpected gateway status {status!r}")  # pragma: no cover


def run(coro: Any) -> Any:  # pragma: no cover - convenience for scripts
    return asyncio.run(coro)
