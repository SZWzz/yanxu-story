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
    from ..agent_tools import (
        AgentLoopCircuitOpen,
        AgentPlanBudgetExceeded,
        AgentPlanPhaseViolation,
    )

    return (AgentLoopCircuitOpen, AgentPlanBudgetExceeded, AgentPlanPhaseViolation)


PASSTHROUGH_EXCEPTIONS: tuple[type[BaseException], ...] = ()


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

        async def host_call(
            host_name: str, host_context: Any, call_id: str, raw_arguments: Mapping[str, Any]
        ) -> Any:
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
            registry=ToolRegistry([self._definition(name)]),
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
