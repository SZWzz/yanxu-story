"""Host ports for the independent Agent Harness: delegation, not duplication.

The harness can own the tool ledger itself (`SqliteExecutionBackend`) or it can
call an existing gateway and store the receipt that gateway returns. This module
is the second mode, and it exists because plan §5.4 forbids the third option —
nesting two durable executors or letting the harness create a second approval for
a call the host is already authorizing.

```text
harness ToolGateway ──► HostToolGatewayBackend ──► AgentToolRegistry.invoke_tool_neutral
                              (ownership="host")          (the only host gateway)
```

Three properties are deliberate:

* ``begin()`` records **nothing**. The host ledger is the authority; writing an
  intent here would be the second ledger the plan forbids. It returns ``None``,
  which tells the harness "run it".
* ``execute()`` calls the host gateway with the *host's* tool context and the
  raw arguments, and returns a receipt built from what the host said. The host's
  authorization, argument fingerprinting, preview freezing, operation idempotency,
  lease/unknown handling and Story Commit path are untouched.
* A deferred call becomes ``EffectState.DEFERRED``, not a failure and not a
  success: suspending for an author is a state, and the harness's own gateway
  turns it into a pending interaction.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterator, Mapping

from yanxu_harness.errors import ContractError
from yanxu_harness.tools.execution import (
    AdmissionDecision,
    AdmissionResult,
    EffectState,
    ObservedOperation,
    OperationObservation,
    ToolIntent,
    ToolReceipt,
)
from yanxu_harness.tools.policy import (
    Approval,
    ApprovalBinding,
    ApprovalStatus,
    PolicyDecision,
    PolicyKind,
)
from yanxu_harness.tools.outcomes import (
    ToolArgsInvalid,
    ToolCancelled,
    ToolDeferred,
    ToolRejected,
    ToolOutcome,
)

from ..agent_store_util import operation_effect
from .neutral_result import NEUTRAL_STATE_TO_EFFECT as _NEUTRAL_TO_EFFECT, neutral_outcome

__all__ = [
    "AgentStoreApprovalStore",
    "DelegatingPolicy",
    "HostLedgerReader",
    "HostToolGatewayBackend",
    "INTERACTION_APPROVAL_STATES",
    "OPERATION_EFFECT_STATES",
    "approval_from_interaction",
    "args_fingerprint",
    "receipt_from_operation",
]

#: What the host gateway is called with. It is the host's own signature, passed in
#: rather than imported, so this module does not depend on the registry's module.
HostInvoke = Callable[[str, Any, str, Mapping[str, Any]], Awaitable[Any]]
#: Builds the host's tool context for one call (project store, roots, approvals, lease...).
HostContextFactory = Callable[[Any, ToolIntent], Any]


def args_fingerprint(arguments: Mapping[str, Any]) -> str:
    """Hash the arguments the way this harness records them.

    The host's own gateway computes its own fingerprint (it has more context:
    project, target versions, operation id). This one exists so a receipt written
    by the harness and a receipt written by the host can be *compared* — which is
    what the shared contract test does.
    """
    payload = json.dumps(dict(arguments), ensure_ascii=False, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class _LedgerLookup:
    """A scoped read. A conflict must never look like a missing operation."""

    row: Mapping[str, Any] | None = None
    conflict: str = ""


@dataclass
class HostToolGatewayBackend:
    """A :class:`~yanxu_harness.tools.execution.ToolExecutionBackend` that delegates.

    ``ownership`` is ``"host"``: the harness must not also record an intent, and
    :meth:`settle` is a no-op because the host already committed its own receipt
    inside the gateway call.
    """

    invoke: HostInvoke
    context_factory: HostContextFactory
    durable: bool = True
    ownership: str = "host"
    #: Exceptions that are the host's own control flow, not a tool outcome —
    #: `AgentLoopCircuitOpen`, `AgentPlanBudgetExceeded`, `AgentPlanPhaseViolation`
    #: and anything similar. They must travel through this backend untouched:
    #: classifying them as "unknown outcome" would turn "stop this run" into
    #: "a tool call whose result we cannot prove", and the host's upper layer
    #: would never see the signal that says to stop. Declaring them is explicit
    #: on purpose — the conservative default (anything unclassified is unknown)
    #: stays in force for everything else.
    passthrough: tuple[type[BaseException], ...] = ()
    #: Receipts observed in this process, for diagnostics and for tests. Never the
    #: authority — the host ledger is.
    observed: list[ToolReceipt] = None  # type: ignore[assignment]
    #: The host journal a *promotion* writes into. `None` means this deployment offers no
    #: write-back: the gateway then reports "no promotion capability" and callers settle the
    #: Run alone (the previous behaviour). Declared explicitly, like the read capability:
    #: a backend that cannot write back must not look like one that can.
    journal_factory: Callable[[], Any] | None = None

    def __post_init__(self) -> None:
        if self.ownership != "host":
            raise ContractError("the delegated backend must declare ownership='host'")
        for item in self.passthrough:
            if not (isinstance(item, type) and issubclass(item, BaseException)):
                raise ContractError(
                    f"passthrough entries must be exception classes, got {item!r}"
                )
        if self.observed is None:
            self.observed = []

    async def begin(self, intent: ToolIntent) -> ToolReceipt | None:
        """Record nothing: the host ledger owns intent and approval for this call.

        Returning ``None`` means "not settled yet, run it". This is deliberately
        not a lookup: the host gateway is itself idempotent per operation id, and
        a second lookup here would be a second source of truth that can disagree.
        """
        return None

    # -- 强恢复契约：把宿主账本读成包的观察分区 --------------------------------
    #
    # 0.2.0a1 的网关只有在后端实现 `RecoverableLedger`（`observe` + `admit`）时才给自动恢复
    # 保证（`ToolGateway.ledger_recoverable` 就是那个自报开关）。故事台的权威账本是 AgentStore
    # 的 operation journal —— 它只为「需要审批或作者动作」的调用落账（`agent_tools` 里那条
    # `requires_approval or access == "author_action"`），所以这里把它读成包要的四个观察分区。
    #
    # **本适配层不写账本。** 记 intent 是宿主网关自己的原子写入（`AgentStore.create_operation`
    # 的 ON CONFLICT + 身份校验，跟一个 `expected_statuses` 的 CAS），抢过来写会在「等作者批准」
    # 与「被拒绝」这两类调用上留下一条永远不会结算的 intent：之后恢复读它就成了 `open`
    # （“可能已经发生”），而实际上什么也没发生。读得回来、且不说谎，比多写一笔强。

    async def observe(self, intent: ToolIntent) -> ObservedOperation:
        """Read one operation's authoritative state. Never writes, never runs a handler."""

        try:
            lookup = self._lookup_operation(intent)
        except Exception as exc:
            return ObservedOperation(
                observation=OperationObservation.UNAVAILABLE,
                operation_id=intent.operation_id,
                detail=f"the host ledger could not be read ({type(exc).__name__}: {exc})",
            )
        if lookup is None or lookup.conflict:
            return ObservedOperation(
                observation=OperationObservation.UNAVAILABLE,
                operation_id=intent.operation_id,
                detail=lookup.conflict if lookup is not None else "this call has no host operation journal",
            )
        row = lookup.row
        if row is None:
            return ObservedOperation(
                observation=OperationObservation.ABSENT,
                operation_id=intent.operation_id,
                detail="the host ledger holds no intent for this binding",
            )
        if operation_effect(row) == "not_applied":
            # 账本用业务证据证明了上一笔**从未落地**（`reconcile_operation(decision="not_applied")`）：
            # 这是“账本确认这里没有效果”，所以按 absent 答 —— 宿主自己的重试路径也是这么判的
            # （agent_tools 会为这种情形重新划一个只属于本次 retry 的 operation id）。
            return ObservedOperation(
                observation=OperationObservation.ABSENT,
                operation_id=intent.operation_id,
                detail="the host ledger proved the previous attempt was never applied",
            )
        state = str(row.get("status") or "")
        if state in _OPEN_OPERATION_STATUSES:
            return ObservedOperation(
                observation=OperationObservation.OPEN,
                operation_id=intent.operation_id,
                intent={"status": state, "tool_name": str(row.get("tool_name") or "")},
                detail=f"the host ledger holds an unsettled intent ({state})",
            )
        return ObservedOperation(
            observation=OperationObservation.RECEIPT,
            operation_id=intent.operation_id,
            receipt=receipt_from_operation(row),
            detail=f"the host ledger recorded {state}",
        )

    async def admit(self, intent: ToolIntent) -> AdmissionResult:
        """Answer "may this call run here?" from the host ledger, without writing to it.

        ``ADMITTED`` means the ledger holds nothing for this binding; the host gateway then
        performs its **own** atomic record-or-read (``create_operation``) and its CAS on the
        status, which is what actually prevents a second execution. A ledger that cannot be
        read is not absence: this raises instead of authorising the call.
        """

        try:
            lookup = self._lookup_operation(intent)
        except Exception as exc:
            raise ContractError(
                f"{intent.operation_id}: the host ledger could not be read ({type(exc).__name__})"
            ) from exc
        if lookup is None:
            # Intentionally journal-free embedded hosts still execute through
            # their own gateway. A failed context lookup never reaches here.
            return AdmissionResult(
                AdmissionDecision.ADMITTED,
                intent.operation_id,
                detail="this call has no host operation journal",
            )
        if lookup.conflict:
            return AdmissionResult(
                AdmissionDecision.BINDING_CONFLICT, intent.operation_id, detail=lookup.conflict,
            )
        row = lookup.row
        if row is None:
            return AdmissionResult(
                AdmissionDecision.ADMITTED,
                intent.operation_id,
                detail=(
                    "the host ledger holds no intent for this binding; the host gateway records "
                    "it atomically when the call runs"
                ),
            )
        if operation_effect(row) == "not_applied":
            return AdmissionResult(
                AdmissionDecision.ADMITTED,
                intent.operation_id,
                detail=(
                    "the host ledger proved the previous attempt was never applied, so running "
                    "this call cannot duplicate an effect"
                ),
            )
        state = str(row.get("status") or "")
        if state in _OPEN_OPERATION_STATUSES:
            return AdmissionResult(
                AdmissionDecision.EXISTING_OPEN,
                intent.operation_id,
                detail=f"an unsettled intent for this binding already exists ({state})",
            )
        return AdmissionResult(
            AdmissionDecision.EXISTING_RECEIPT,
            intent.operation_id,
            receipt=receipt_from_operation(row),
            detail=f"this binding is already settled as {state}",
        )

    async def promote(self, receipt: ToolReceipt, *, evidence: Mapping[str, Any] | None = None) -> ToolReceipt | None:
        """Write a *proven* convergence back into the host ledger.

        The host ledger is the authority, so this is the one place the adapter writes: a run that
        recovered an unproven operation with business evidence must leave that verdict behind, or
        the next reader sees the same open intent again and blocks forever (the other failure mode
        is treating "unknown" as "nothing happened" and running the effect a second time).

        Refusals are deliberate:

        * no journal → ``None`` ("this deployment has no promotion capability");
        * evidence that does not name an outcome, or names ``failed`` without stating that the
          ledger proved non-application → ``ContractError``. A failed handler is *not* proof that
          nothing landed, and the host's ``reconcile_operation`` is the only thing allowed to
          decide that;
        * anything the host store refuses (wrong hash, unsupported tool) propagates untouched:
          the adapter must not soften the authority's refusal into a success.
        """

        # 「没有写回能力」先答，与参数是否完整无关：这种部署本来就不该因为一次提升请求而报错。
        journal = self.journal_factory() if self.journal_factory is not None else None
        if journal is None:
            return None

        evidence = dict(evidence or {})
        state = str(evidence.get("state") or "")
        if state not in {"succeeded", "failed"}:
            raise ContractError(
                f"promotion evidence must name state='succeeded' or state='failed', got {state!r}"
            )

        if state == "succeeded":
            decision = "applied"
        else:
            # A failed *handler* is not proof that the effect never landed. Only evidence that says
            # so — the same wording the host store uses — is accepted.
            decision = str(evidence.get("decision") or "")
            if decision != "not_applied":
                raise ContractError(
                    "promotion evidence with state='failed' must state decision='not_applied'; "
                    "a failed handler alone is not proof the effect never happened"
                )

        current_hash = evidence.get("current_hash")
        reconciled = journal.reconcile_operation(
            receipt.operation_id,
            decision=decision,
            current_hash=None if current_hash is None else str(current_hash),
            result=evidence.get("result"),
        )
        if decision == "not_applied":
            # The ledger proved nothing landed: the model must see that as "no effect", never as a
            # success. (The row itself stays `reconciled`; `observe` reads it as absence.)
            return ToolReceipt(
                operation_id=receipt.operation_id,
                state=EffectState.FAILED,
                detail=str(reconciled.get("message") or "the ledger proved the effect was never applied"),
                details={"host_status": str(reconciled.get("status") or ""), "reconciled": True},
            )
        promoted = receipt_from_operation(reconciled)
        self._record(promoted)
        return promoted

    # -- internals ------------------------------------------------------

    def _lookup_operation(self, intent: ToolIntent) -> _LedgerLookup | None:
        """Use the same identity checks for recovery and dispatch, before interpreting any verdict."""
        context = self.context_factory(None, intent)
        journal = getattr(context, "operation_journal", None)
        if journal is None:
            return None
        for owner in (context, journal):
            if getattr(owner, "project_id", intent.namespace) != intent.namespace:
                return _LedgerLookup(conflict="host project_id differs from the call namespace")
        if intent.session_id and getattr(context, "session_id", intent.session_id) != intent.session_id:
            return _LedgerLookup(conflict="host session_id differs from the call session")
        row = journal.get_operation(intent.operation_id)
        if row is None:
            return _LedgerLookup()

        # Attempts can change on resume. The host turn, call and raw input
        # (including an empty object) must still identify the original effect.
        for field, expected in (
            ("operation_id", intent.operation_id),
            ("project_id", intent.namespace),
            ("turn_id", getattr(context, "turn_id", "")),
            ("tool_name", intent.tool_name),
            ("tool_call_id", intent.call_id),
            ("args_hash", _host_args_hash(intent.raw_arguments)),
        ):
            if str(row.get(field) or "") != expected:
                return _LedgerLookup(conflict=f"the operation is bound to a different call ({field})")
        return _LedgerLookup(row=row)

    async def execute(
        self,
        intent: ToolIntent,
        definition: Any,
        arguments: Any,
        context: Any,
    ) -> ToolReceipt:
        tool_context = self.context_factory(context, intent)
        # Prefer the model's original arguments: the host gateway fingerprints the
        # raw request, so handing it the harness's validated model dump would make
        # the two sides disagree about what was approved (and a filled-in default
        # is enough to break that comparison).
        raw_arguments = dict(intent.raw_arguments) or _as_mapping(arguments)
        try:
            result = await self.invoke(intent.tool_name, tool_context, intent.call_id, raw_arguments)
        except self.passthrough:
            # The host's own control flow: let it through before anything else
            # interprets it. An empty tuple never matches, so the default path is
            # unchanged for backends that declare nothing.
            raise
        except ToolDeferred as exc:
            return self._record(
                ToolReceipt(
                    operation_id=intent.operation_id,
                    state=EffectState.DEFERRED,
                    detail=exc.message or "deferred for an author decision",
                    details=dict(getattr(exc, "metadata", {}) or {}),
                )
            )
        except ToolCancelled as exc:
            return self._record(
                ToolReceipt(
                    operation_id=intent.operation_id, state=EffectState.CANCELLED, detail=str(exc)
                )
            )
        except ToolRejected as exc:
            return self._record(
                ToolReceipt(
                    operation_id=intent.operation_id,
                    state=EffectState.REJECTED,
                    detail=exc.message or str(exc),
                    details=dict(getattr(exc, "details", {}) or {}),
                )
            )
        except ToolArgsInvalid as exc:
            # The host's own vocabulary separates this from a generic failure; the
            # harness keeps the distinction instead of flattening it.
            return self._record(
                ToolReceipt(
                    operation_id=intent.operation_id,
                    state=EffectState.INVALID_ARGS,
                    detail=exc.message or str(exc),
                )
            )
        except ToolOutcome as exc:
            return self._record(
                ToolReceipt(
                    operation_id=intent.operation_id, state=EffectState.REJECTED, detail=str(exc)
                )
            )
        except Exception as exc:  # noqa: BLE001 - the host handler is host code
            # Anything the host gateway did not classify is *unknown*: the call may
            # have reached the outside world before the exception was raised.
            return self._record(
                ToolReceipt(
                    operation_id=intent.operation_id,
                    state=EffectState.UNKNOWN,
                    detail=f"{type(exc).__name__}: {exc}",
                )
            )
        # YMC04：返回值也可能**声称**失败或未知（MCP 适配器的中性结果）。这里同样是 settle，
        # 不能把它一律记成 succeeded —— 那会让「远端说失败」在账本里变成成功。
        neutral = neutral_outcome(result)
        if neutral is not None:
            return self._record(
                ToolReceipt(
                    operation_id=intent.operation_id,
                    state=_NEUTRAL_TO_EFFECT.get(neutral.state, EffectState.UNKNOWN),
                    result=neutral.result,
                    detail=neutral.detail,
                    details=dict(neutral.details or {}),
                )
            )
        return self._record(
            ToolReceipt(
                operation_id=intent.operation_id, state=EffectState.SUCCEEDED, result=result
            )
        )

    async def settle(self, receipt: ToolReceipt) -> None:
        """No-op: the host committed its own receipt inside the gateway call."""
        return None

    # -- internals ------------------------------------------------------

    def _record(self, receipt: ToolReceipt) -> ToolReceipt:
        assert self.observed is not None  # set in __post_init__
        self.observed.append(receipt)
        return receipt


def _as_mapping(arguments: Any) -> Mapping[str, Any]:
    model_dump = getattr(arguments, "model_dump", None)
    if callable(model_dump):
        return dict(model_dump(mode="json"))
    if isinstance(arguments, Mapping):
        return dict(arguments)
    raise ContractError(
        f"the delegated host gateway needs mapping arguments, got {type(arguments).__name__}"
    )


# --- 宿主编账 → harness 词汇的只读投影 ----------------------------------------
#
# 这一层**只读**。宿主的 `agent_v2_operations` / `agent_v2_interactions` 依然是唯一权威；
# 投影出来的 `Approval` / `ToolReceipt` 只是让 harness 侧的诊断、对账和验收能读懂宿主说了什么，
# 而不是替它做决定 —— 所以这里没有任何写方法。

#: 核对状态本身不证明操作成功。只有核对结果能说明写入是否发生。
OPERATION_EFFECT_STATES: dict[str, EffectState] = {
    "planned": EffectState.QUEUED,
    "running": EffectState.RUNNING,
    "applied": EffectState.SUCCEEDED,
    "failed": EffectState.FAILED,
    "outcome_unknown": EffectState.UNKNOWN,
    "reconciled": EffectState.UNKNOWN,
    "stale": EffectState.CANCELLED,
}

#: 未结算的宿主状态：账本里有意向、但没有任何回执能证明效果发生与否。
_OPEN_OPERATION_STATUSES = frozenset({"planned", "running"})


#: 宿主交互状态 → harness 批准状态。`stale` 不是「被拒绝」也不是「还开着」：它是被新版本取代，
#: 所以按过期处理，host 下次必须重新问。
INTERACTION_APPROVAL_STATES: dict[str, ApprovalStatus] = {
    "pending": ApprovalStatus.PENDING,
    "resolved": ApprovalStatus.APPROVED,
    "expired": ApprovalStatus.EXPIRED,
    "stale": ApprovalStatus.EXPIRED,
}

_HARNESS_ONLY_STATUSES = frozenset({"deferred"})


def _valid_approval_decision(row: Mapping[str, Any]) -> bool:
    decision = row.get("decision")
    return row.get("status") != "resolved" or (
        isinstance(decision, Mapping) and isinstance(decision.get("approved"), bool)
    )


def _approval_rows(store: Any, turn_id: str) -> Iterator[Mapping[str, Any]]:
    for row in store.list_interactions(turn_id, include_resolved=True):
        if row.get("kind") == "approval" and _valid_approval_decision(row):
            yield row


def approval_from_interaction(
    row: Mapping[str, Any],
    *,
    namespace: str,
    tool_version: str,
    policy_version: str,
) -> Approval:
    """Project one host interaction row onto an :class:`~yanxu_harness.tools.policy.Approval`.

    The binding is reconstructed from what the host already stores: the tool call
    id, the tool name, the argument fingerprint and the frozen preview hash. A
    resolved interaction whose decision says ``approved: false`` is a denial, not
    an approval — the harness must not have to guess which one it is.
    """
    # Standalone callers historically passed an approval without a kind.
    # The mixed host ledger always requires an explicit kind in _approval_rows.
    if row.get("kind", "approval") != "approval" or not _valid_approval_decision(row):
        raise ContractError("expected an approval interaction with a boolean approved decision when resolved")
    status_value = str(row.get("status") or "pending")
    status = INTERACTION_APPROVAL_STATES.get(status_value)
    if status is None:
        raise ContractError(f"unknown host interaction status {status_value!r}")
    decision = row["decision"] if isinstance(row.get("decision"), Mapping) else {}
    if status is ApprovalStatus.APPROVED:
        status = ApprovalStatus.APPROVED if decision.get("approved") is True else ApprovalStatus.DENIED
    # 交互行本身不存 args hash（那在 operation 行上）；宿主判定用的是
    # `_tool_args_hash(raw_args)`，所以投影要用**同一个**函数算，否则两侧的指纹对不上，
    # 一次已经批准的调用会被读成「参数变了」。
    args_hash = str(row.get("args_hash") or "") or _host_args_hash(row.get("args") or {})
    binding = ApprovalBinding(
        namespace=namespace,
        call_id=str(row.get("tool_call_id") or row.get("id") or ""),
        tool_name=str(row.get("tool_name") or ""),
        tool_version=tool_version,
        args_hash=args_hash or "sha256:unknown-args",
        target_version=row.get("target_version"),
        preview_hash=row.get("preview_hash"),
        policy_version=policy_version,
        expires_at=row.get("expires_at"),
    )
    return Approval(
        binding=binding,
        status=status,
        decided_by=str(decision.get("decided_by") or ""),
        decided_at=row.get("resolved_at"),
        note=str(decision.get("note") or decision.get("answer") or ""),
    )


def receipt_from_operation(row: Mapping[str, Any]) -> ToolReceipt:
    """Project one host operation row onto a :class:`ToolReceipt`.

    ``outcome_unknown`` stays ``UNKNOWN``: this function must never be the place
    where an unproven effect becomes a proven one.
    """
    status_value = str(row.get("status") or "")
    state = OPERATION_EFFECT_STATES.get(status_value)
    if state is None:
        raise ContractError(f"unknown host operation status {status_value!r}")
    result = row.get("result")
    if status_value == "reconciled":
        verdict = operation_effect(row)
        state = EffectState.FAILED if verdict == "not_applied" else OPERATION_EFFECT_STATES[verdict]
    if state is EffectState.SUCCEEDED and result is None:
        # The host records the *verdict* on this row and the payload in the tool
        # result message. The projection says where the payload is rather than
        # inventing an empty one, and it does not downgrade a proven success.
        result = {"host_status": status_value, "payload_recorded_in_tool_result": True}
    return ToolReceipt(
        operation_id=str(row.get("operation_id") or ""),
        state=state,
        result=result,
        detail=str(row.get("error_message") or row.get("detail") or status_value),
        external_id=row.get("external_id"),
        details={"host_status": status_value},
        at=_timestamp(row.get("updated_at") or row.get("created_at")),
    )


def _host_args_hash(arguments: Mapping[str, Any]) -> str:
    """Use the host's own argument fingerprint so both sides agree on one call."""
    from ..agent_tools import _tool_args_hash

    return _tool_args_hash(dict(arguments or {}))


def _timestamp(value: Any) -> float:
    """The host stores ISO-8601 strings; the harness records epoch seconds.

    A malformed timestamp becomes ``0.0`` rather than an exception: a display
    value must not be able to break a reconciliation read.
    """
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value)
    try:
        return float(text)
    except ValueError:
        pass
    from datetime import datetime

    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


@dataclass
class HostLedgerReader:
    """Read the host's own ledger in the harness's vocabulary. Read-only."""

    store: Any
    namespace: str
    tool_version_of: Callable[[str], str] = lambda _name: "1"
    policy_version: str = "host-ledger/1"

    def approvals(self, turn_id: str) -> tuple[Approval, ...]:
        """Only typed approvals, including their latest valid decisions."""
        return tuple(
            approval_from_interaction(
                row,
                namespace=self.namespace,
                tool_version=self.tool_version_of(str(row.get("tool_name") or "")),
                policy_version=self.policy_version,
            )
            for row in _approval_rows(self.store, turn_id)
        )

    def pending_approvals(self, turn_id: str) -> tuple[Approval, ...]:
        """The ones still waiting — what a restart must not lose."""
        return tuple(item for item in self.approvals(turn_id) if item.is_open())

    def receipts(self, turn_id: str) -> tuple[ToolReceipt, ...]:
        return tuple(receipt_from_operation(row) for row in self.store.list_operations(turn_id))

    def unknown_operations(self, turn_id: str) -> tuple[ToolReceipt, ...]:
        """Operations whose outcome cannot be proven: they need business evidence."""
        return tuple(
            receipt
            for receipt in self.receipts(turn_id)
            if receipt.state is EffectState.UNKNOWN
        )


# --- 委托模式下的策略与批准 -----------------------------------------------
#
# 两种执行后端互斥，策略面也一样：委托模式里**宿主网关自己判定授权**，harness 再判一次
# 就是第二个批准权威。所以这里给出的是一个明确「不判」的策略，以及一个把决定**写回宿主**
# 的批准端口 —— 后者没有 put/supersede：宿主在 deferred 那一刻已经创建了交互，harness
# 再建一笔就是双台账。


@dataclass(frozen=True)
class DelegatingPolicy:
    """A policy for delegated mode: the host gateway makes the decisions.

    The only thing the harness still decides here is *visibility*: a tool the
    deployment did not expose must not have its schema probed. Everything else —
    whether a write needs an approval, whether a grant covers it, whether a
    command is high risk — is decided inside the host gateway, and re-deciding it
    here would be a second source of truth that can disagree with the ledger.
    """

    policy_version: str = "host-delegated/1"

    def decide(self, *, definition: Any, context: Any, exposed: bool) -> PolicyDecision:
        if not exposed:
            return PolicyDecision(
                PolicyKind.DENY,
                f"{definition.name} is not exposed by this deployment",
                self.policy_version,
            )
        return PolicyDecision(PolicyKind.ALLOW, "decided by the host gateway", self.policy_version)


@dataclass
class AgentStoreApprovalStore:
    """The host's interaction table as an :class:`ApprovalStore`. The host stays the writer.

    * ``get`` projects one host interaction into an :class:`Approval`.
    * ``decide`` records the author's decision **through the host's own
      ``resolve_interaction``** (CAS on the interaction version, plus whatever
      resume bookkeeping the host does). The harness never writes an approval row
      of its own.
    * ``put`` / ``supersede`` refuse: the host created the interaction when it
      deferred, so creating another one here would be a second approval ledger.
    """

    store: Any
    turn_id: str
    namespace: str
    tool_version_of: Callable[[str], str] = lambda _name: "1"
    policy_version: str = "host-ledger/1"

    async def get(self, key: str) -> Approval | None:
        for row in _approval_rows(self.store, self.turn_id):
            approval = self._project(row)
            if approval.binding.key() == key:
                return approval
        return None

    async def put(self, approval: Approval) -> Approval:
        raise ContractError(
            "delegated mode: the host records its own interaction when it defers; "
            "creating another approval here would be a second ledger"
        )

    async def supersede(self, binding: ApprovalBinding) -> Approval:
        raise ContractError(
            "delegated mode: a superseded question is the host's to re-issue "
            "(it owns the interaction row and its version)"
        )

    async def decide(
        self, key: str, status: ApprovalStatus, decided_by: str, note: str = ""
    ) -> Approval:
        if status is not ApprovalStatus.APPROVED and status is not ApprovalStatus.DENIED:
            raise ContractError(
                "only an author decision (approved/denied) can be recorded here"
            )
        for row in _approval_rows(self.store, self.turn_id):
            approval = self._project(row)
            if approval.binding.key() != key:
                continue
            decision = {
                "approved": status is ApprovalStatus.APPROVED,
                "decided_by": decided_by,
            }
            if note:
                decision["note"] = note
            resolved = self.store.resolve_interaction(
                turn_id=self.turn_id,
                interaction_id=row.get("id"),
                version=row.get("version"),
                decision=decision,
            )
            return self._project(resolved or row)
        raise ContractError(f"{key}: no host interaction matches this approval")

    def all(self) -> tuple[Approval, ...]:
        return tuple(self._project(row) for row in _approval_rows(self.store, self.turn_id))

    def _project(self, row: Mapping[str, Any]) -> Approval:
        return approval_from_interaction(
            row,
            namespace=self.namespace,
            tool_version=self.tool_version_of(str(row.get("tool_name") or "")),
            policy_version=self.policy_version,
        )
