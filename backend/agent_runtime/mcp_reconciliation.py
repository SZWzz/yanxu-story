"""外部 operation 的证据核对（YMC05）。

`outcome_unknown` 只能被**业务证据**收敛，不能被「服务重新上线」「目录没变」或作者点一下
「继续」当成成功。这一层提供三分结论，并把结论写回唯一宿主账本（`reconcile_operation` 的
CAS 路径），不新开审批、不新开账本。

三分：

* ``applied``：证据绑定了**原 operation**（server/remote tool/args 指纹/target 都对得上）且
  显示效果已发生 → 账本收敛为 applied，旧回执此后直接复用，不再派发；
* ``not_applied``：同样的绑定条件成立但证据显示没有记录 → 账本收敛为 not_applied；
  要重做必须**新 attempt + 新具体批准**，旧行保留；
* ``insufficient``：没有核对能力、读取失败、或证据不指向这一笔 → **保持 unknown**，
  不给任何“当作成功”的捷径。

读取者（reader）是一个显式的宿主适配器：它必须调用**已批准的只读工具**，并且在自己的
`EvidenceReading` 里带上它核对的身份（没带也可以，但带了就必须与 operation 一致）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Awaitable, Callable, Mapping

__all__ = [
    "EvidenceReading",
    "verification_reader",
    "ExternalOperationFacts",
    "McpReconciliationError",
    "REQUIRED_BINDING_KEYS",
    "reconcile_external_operation",
]

#: A frozen external binding must carry at least these keys to be reconcilable.
REQUIRED_BINDING_KEYS = frozenset(
    {
        "kind",
        "server_id",
        "remote_tool",
        "alias",
        "tool_version",
        "config_revision",
        "authorization_scope",
    }
)
_TERMINAL_READINGS = frozenset({"applied", "not_applied"})
_UNSETTLED_STATUSES = frozenset({"planned", "running", "outcome_unknown"})
MAX_DETAIL_CHARS = 600


class McpReconciliationError(RuntimeError):
    """The operation cannot be reconciled as asked (never silently "kept unknown")."""


@dataclass(frozen=True)
class ExternalOperationFacts:
    """What the operation itself binds: the identity evidence must match."""

    operation_id: str
    tool_name: str
    server_id: str
    remote_tool: str
    alias: str
    tool_version: str
    args_hash: str
    args: Mapping[str, Any]
    target: str
    config_revision: str
    authorization_scope: str
    policy_revision: str
    transport: str
    protocol: str

    @classmethod
    def from_operation(cls, row: Mapping[str, Any]) -> "ExternalOperationFacts":
        preview = row.get("preview") if isinstance(row.get("preview"), Mapping) else {}
        if not preview:
            preview = _json(row.get("preview_json"), {})
        binding = (preview or {}).get("mcp_binding") if isinstance(preview, Mapping) else None
        if not isinstance(binding, Mapping) or not REQUIRED_BINDING_KEYS <= set(binding):
            raise McpReconciliationError(
                f"{row.get('operation_id')}: this operation has no frozen MCP binding, "
                "so it cannot be reconciled as an external call"
            )
        arguments = preview.get("arguments") if isinstance(preview, Mapping) else None
        return cls(
            operation_id=str(row.get("operation_id") or ""),
            tool_name=str(row.get("tool_name") or ""),
            server_id=str(binding["server_id"]),
            remote_tool=str(binding["remote_tool"]),
            alias=str(binding["alias"]),
            tool_version=str(binding["tool_version"]),
            args_hash=str(row.get("args_hash") or ""),
            args=dict(arguments) if isinstance(arguments, Mapping) else {},
            target=str(preview.get("target") or binding.get("remote_tool") or ""),
            config_revision=str(binding["config_revision"]),
            authorization_scope=str(binding["authorization_scope"]),
            policy_revision=str(binding.get("policy_revision") or ""),
            transport=str(binding.get("transport") or ""),
            protocol=str(binding.get("protocol") or ""),
        )


@dataclass(frozen=True)
class EvidenceReading:
    """One read-only observation, optionally naming the operation it is about.

    ``state`` must be ``applied`` / ``not_applied`` to be terminal; anything else
    (including ``unknown``) is "not enough evidence" and leaves the ledger untouched.
    """

    state: str
    detail: str = ""
    target: str = ""
    server_id: str = ""
    remote_tool: str = ""
    args_hash: str = ""
    observed: Mapping[str, Any] = field(default_factory=dict)

    def identity_mismatch(self, facts: ExternalOperationFacts) -> str:
        """Which identity field disagrees with the operation, or ""."""

        for label, actual, wanted in (
            ("server_id", self.server_id, facts.server_id),
            ("remote_tool", self.remote_tool, facts.remote_tool),
            ("args_hash", self.args_hash, facts.args_hash),
        ):
            if actual and actual != wanted:
                return f"{label}: evidence names {actual!r}, the operation is {wanted!r}"
        return ""


EvidenceReader = Callable[[ExternalOperationFacts], Awaitable[EvidenceReading]]


def _substitute_arguments(
    spec: Mapping[str, Any], facts: ExternalOperationFacts
) -> dict[str, Any]:
    """Build the verification call's arguments from the operation's own arguments."""

    arguments: dict[str, Any] = {}
    for name, rule in dict(spec.get("arguments") or {}).items():
        if not isinstance(rule, Mapping):
            raise McpReconciliationError(f"verification argument {name!r} is malformed")
        if "from_argument" in rule:
            source = str(rule["from_argument"])
            if source not in facts.args:
                raise McpReconciliationError(
                    f"verification needs argument {source!r}, which the approved call did not carry"
                )
            arguments[name] = facts.args[source]
        else:
            arguments[name] = rule.get("literal")
    return arguments


def _observed_field(payload: Any, field: str) -> Any:
    """Read ``field`` from the verification answer (dot path allowed, missing -> None)."""

    current = payload
    for part in field.split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        else:
            return None
    return current


def _judge(rule: Mapping[str, Any], payload: Any) -> tuple[bool, str]:
    field = str(rule.get("field") or "")
    observed = _observed_field(payload, field) if field else payload
    if "at_least" in rule:
        threshold = rule["at_least"]
        if isinstance(observed, bool) or not isinstance(observed, (int, float)):
            raise McpReconciliationError(
                f"the verification answer has no numeric {field or 'value'} ({observed!r})"
            )
        applied = observed >= threshold
        return applied, f"{field or 'value'}={observed} (at_least {threshold})"
    expected = rule["equals"]
    applied = observed == expected
    return applied, f"{field or 'value'}={observed!r} (equals {expected!r})"


def verification_reader(
    runtime: Any,
    *,
    server_id: str,
    authorization_scope: str,
    spec: Mapping[str, Any],
) -> EvidenceReader:
    """The host's evidence resolver: one **read-only** call to the configured verification tool.

    This is the production path: the recipe comes from the project grant (frozen into the
    operation's `mcp_binding`), the call goes through the same MCP runtime/scope, and the
    judgement is a simple, declared comparison — never an interpretation of prose. A call
    that cannot complete raises, so the caller keeps the operation unknown.
    """

    async def reader(facts: ExternalOperationFacts) -> EvidenceReading:
        arguments = _substitute_arguments(spec, facts)
        result = await runtime.call_read(
            server_id,
            str(spec["remote_name"]),
            arguments,
            authorization_scope=authorization_scope,
        )
        state_name = getattr(getattr(result, "state", None), "value", "")
        if state_name != "succeeded":
            raise McpReconciliationError(
                f"the verification tool answered {state_name or 'nothing'} rather than a result"
            )
        payload = dict((getattr(result, "result", None) or {}).get("structured_content") or {})
        if not payload:
            raise McpReconciliationError("the verification tool returned no structured evidence")
        # 宿主能真正核对的"这一笔"是**对象**，不是远端自报的 id：核对调用由原 operation 的
        # 冻结配方驱动（同 server/scope），实参从原调用复制，所以这里再要求答案里同名对象的
        # 值与原调用一致。远端不回声对象时无法交叉核对 —— 那就不假装核对过。
        for name, value in arguments.items():
            if name in payload and payload[name] != value:
                raise McpReconciliationError(
                    f"the verification answer is about a different object "
                    f"({name}={payload[name]!r}, the approved call had {value!r})"
                )
        applied, detail = _judge(dict(spec["applied_when"]), payload)
        return EvidenceReading(
            state="applied" if applied else "not_applied",
            detail=detail,
            target=str(payload.get("key") or payload.get("target") or ""),
            # 刻意**不**回填 operation 的 server/tool/args 指纹：核对工具并不上报它们，
            # 回填等于让"身份校验"永远通过（审计指出的假绑定）。真正的绑定由
            # `reconcile_external_operation` 从冻结 operation 读取并由上面这层对象比对补强。
            observed=payload,
        )

    return reader


async def reconcile_external_operation(
    journal: Any,
    operation_id: str,
    *,
    reader: EvidenceReader,
    expected_target: str = "",
) -> dict[str, Any]:
    """Ask one reader, then converge the ledger only on a bound, terminal reading.

    Returns ``{"decision": ...}`` where ``decision`` is one of
    ``applied`` / ``not_applied`` / ``insufficient`` / ``unchanged``. An exception from
    the reader is surfaced as :class:`McpReconciliationError` and **never** changes the
    ledger: "I could not check" is not evidence.
    """

    row = journal.get_operation(operation_id)
    if row is None:
        raise McpReconciliationError(f"{operation_id}: no such operation")
    status = str(row.get("status") or "")
    if status not in _UNSETTLED_STATUSES:
        return {
            "operation_id": operation_id,
            "decision": "unchanged",
            "status": status,
            "detail": "the operation is already settled",
        }
    facts = ExternalOperationFacts.from_operation(row)

    try:
        reading = await reader(facts)
    except Exception as exc:  # noqa: BLE001 - a failed read is "no evidence", not a verdict
        raise McpReconciliationError(
            f"{operation_id}: the evidence reader failed ({type(exc).__name__}: {exc})"
        ) from exc

    if not isinstance(reading, EvidenceReading):
        raise McpReconciliationError(
            f"{operation_id}: the evidence reader must return an EvidenceReading"
        )
    mismatch = reading.identity_mismatch(facts)
    if mismatch:
        return _insufficient(operation_id, status, f"evidence does not identify this operation ({mismatch})")
    if expected_target and reading.target and reading.target != expected_target:
        return _insufficient(
            operation_id,
            status,
            f"evidence target {reading.target!r} does not match {expected_target!r}",
        )
    state = str(reading.state or "").strip().lower()
    if state not in _TERMINAL_READINGS:
        return _insufficient(
            operation_id,
            status,
            f"evidence is not terminal ({state or 'empty'})",
        )

    evidence = {
        "source": "mcp_read_only_verification",
        "identity": "operation_frozen_recipe",
        "state": state,
        "target": reading.target,
        "detail": reading.detail[:MAX_DETAIL_CHARS],
        "observed": dict(reading.observed or {}),
    }
    # No local file hash exists for an external call: the evidence *is* the proof, and
    # the store's CAS on the open status is what keeps a late result from overwriting it.
    reconciled = journal.reconcile_operation(
        operation_id,
        decision=state,
        current_hash=None,
        result={"reconciled_as": state, "evidence": evidence},
    )
    return {
        "operation_id": operation_id,
        "decision": state,
        "status": str((reconciled or {}).get("status") or "reconciled"),
        "detail": reading.detail[:MAX_DETAIL_CHARS],
        "evidence": evidence,
        "event": (reconciled or {}).get("event") if isinstance(reconciled, Mapping) else None,
    }


def _insufficient(operation_id: str, status: str, reason: str) -> dict[str, Any]:
    return {
        "operation_id": operation_id,
        "decision": "insufficient",
        "status": status,
        "detail": reason[:MAX_DETAIL_CHARS],
        "evidence": {},
    }


def _json(value: Any, default: Any) -> Any:
    if isinstance(value, (Mapping, list)):
        return value
    if not isinstance(value, str) or not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default
