"""把一份**冻结的** MCP 目录接成宿主 `ToolDefinition`（YMC03）。

桥接点只有这一处，做四件事：

1. **目录 → 定义**：直接用适配器 `definitions()` 的冻结结果（真 JSON-Schema 校验器、
   写工具的同步预览、dispatch guard、结果上限），不重新翻译 schema；
2. **效果 → 宿主访问级别**：效果只能来自项目 grant 的显式声明（`mcp_grants` 已拒绝
   远端 hints）；READ → `read`，PROPOSE/WRITE → 有副作用的 `propose`/`mutate`，
   并且**一律** `requires_approval` —— 外部有副作用工具在 ask/auto/full 三模式下都要
   作者对那一次具体预览的批准（`side_effects` 里带 `mcp_external` 标记，YMC04 据此判定，
   YMC05 让它可解释）。
3. **不冒充本地工具**：类别是 `mcp.external`，副作用带服务/工具来源；名字是适配器算出的
   稳定别名（`mcp.<server>.<tool>.<digest12>`），与本地工具同名会被注册表直接拒绝。
4. **不扩权**：只接项目 grant 里已启用、已显式分类的那几个工具；目录里其余工具留在
   `exclusions`，既不可见也不可执行。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from yanxu_harness.integrations.mcp import (
    McpToolAdapter,
    McpToolBinding,
)
from yanxu_harness.tools import ExecutionMode, ToolEffect

from ..agent_tool_contracts import RawArgumentContract, ToolDefinition
from ..mcp_grants import ProjectMcpGrant

__all__ = [
    "MCP_CATEGORY",
    "EXTERNAL_ACTION_MARKER",
    "McpAttachmentReport",
    "bindings_from_grant",
    "host_definitions",
    "tool_source_effects",
]

MCP_CATEGORY = "mcp.external"
#: Marks a definition whose effect happens *outside* the local story store. The ledger
#: and the approval policy key on this marker, never on a tool-name prefix.
EXTERNAL_ACTION_MARKER = "mcp_external"


@dataclass(frozen=True)
class McpAttachmentReport:
    """Bounded, secret-free facts about one run's external attachment."""

    servers: tuple[str, ...] = ()
    tool_aliases: tuple[str, ...] = ()
    errors: tuple[dict[str, str], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "servers": list(self.servers),
            "tool_aliases": list(self.tool_aliases),
            "errors": [dict(item) for item in self.errors],
        }


def bindings_from_grant(
    grant: ProjectMcpGrant,
    *,
    server_id: str,
    preview_factory: Any = None,
) -> dict[str, McpToolBinding]:
    """Turn one project grant into the host's binding decisions.

    Every binding carries an explicit ``preview`` when it mutates: the harness refuses a
    write binding without one, and the author's approval must bind to *this* call's
    arguments and target, not to a generic "allow writes" flag.
    """

    bindings: dict[str, McpToolBinding] = {}
    for item in grant.bindings:
        remote_name = str(item["remote_name"])
        effects = frozenset(ToolEffect(str(effect)) for effect in item["effects"])
        mutating = bool(effects & {ToolEffect.WRITE, ToolEffect.PROPOSE})
        preview = None
        if mutating:
            preview = (preview_factory or _external_preview_factory)(
                server_id=server_id,
                remote_name=remote_name,
                effects=effects,
            )
        bindings[remote_name] = McpToolBinding(
            remote_name,
            effects=effects,
            execution_mode=ExecutionMode(str(item.get("execution_mode") or "parallel")),
            policy_revision=str(item.get("policy_revision") or grant.policy_revision),
            preview=preview,
        )
    return bindings


def _external_preview_factory(*, server_id: str, remote_name: str, effects: frozenset[ToolEffect]):
    def preview(_context: Any, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        return {
            "operation": "external_action",
            "server": server_id,
            "remote_tool": remote_name,
            "arguments": dict(arguments or {}),
            "effects": sorted(effect.value for effect in effects),
            "reversible": False,
            "note": (
                "this call has an effect outside the local story store; "
                "the remote service decides what happens and this is not a local diff"
            ),
        }

    return preview


def verifications_from_grant(grant: ProjectMcpGrant) -> dict[str, dict[str, Any]]:
    """The evidence recipes a project configured, keyed by the *write* tool's remote name.

    They live beside the bindings (the vendored `McpToolBinding` carries effects and preview
    only), and travel into the frozen metadata so an approval, the operation row and a
    recovered run all see the same recipe.
    """

    recipes: dict[str, dict[str, Any]] = {}
    for item in grant.bindings:
        verification = item.get("verification")
        if isinstance(verification, Mapping):
            recipes[str(item["remote_name"])] = dict(verification)
    return recipes


def tool_source_effects(binding: McpToolBinding, *, server_id: str, remote_name: str) -> tuple[str, ...]:
    """The catalog metadata that says where an effect happens."""

    return (
        EXTERNAL_ACTION_MARKER,
        f"mcp_server:{server_id}",
        f"mcp_remote_tool:{remote_name}",
        *(f"effect:{effect.value}" for effect in sorted(binding.effects, key=lambda e: e.value)),
    )


def host_definitions(
    adapter: McpToolAdapter,
    *,
    server_id: str | None = None,
    verifications: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[ToolDefinition, ...]:
    """Every bound remote tool as a host definition under its stable alias."""

    snapshot = adapter.snapshot
    server = server_id or snapshot.server_id
    definitions: list[ToolDefinition] = []
    for entry in snapshot.entries:
        remote = snapshot.entry(entry.alias)
        if remote is None:  # pragma: no cover - entries come from this snapshot
            continue
        binding = remote.binding
        harness_definition = adapter.definitions(only=[remote.alias])[0]
        mutating = binding.mutating
        access = "read"
        if ToolEffect.WRITE in binding.effects:
            access = "mutate"
        elif ToolEffect.PROPOSE in binding.effects:
            access = "propose"
        definitions.append(
            ToolDefinition(
                name=harness_definition.name,
                description=harness_definition.description,
                category=MCP_CATEGORY,
                access=access,  # type: ignore[arg-type]
                handler=harness_definition.handler,  # type: ignore[arg-type]
                # External effects always need the author's approval for *that* call,
                # in every authorization mode; local tools keep their own policy.
                requires_approval=mutating,
                sequential=mutating or harness_definition.execution_mode == ExecutionMode.SEQUENTIAL,
                max_result_chars=int(binding.result_char_limit),
                risk_level="high" if mutating else "medium",
                preview=harness_definition.preview if mutating else None,
                auto_commit_on_approval=False,
                side_effects=tool_source_effects(
                    binding, server_id=server, remote_name=remote.remote_name
                ),
                raw_arguments=RawArgumentContract(
                    schema=harness_definition.args_schema,  # type: ignore[arg-type]
                    validate=harness_definition.args_validator,  # type: ignore[arg-type]
                    version=entry.version,
                ),
                dispatch_guard=harness_definition.dispatch_guard,
                binding_metadata=_frozen_binding_metadata(
                    adapter,
                    remote.remote_name,
                    entry.alias,
                    entry.version,
                    binding,
                    verification=(verifications or {}).get(remote.remote_name),
                ),
            )
        )
    return tuple(definitions)


async def attach_project_mcp_tools(
    registry: Any,
    *,
    store: Any,
    project_id: str,
    runtime: Any,
    authorization_scope: str | None = None,
) -> dict[str, Any]:
    """Attach this project's granted external tools to the run's single registry.

    Failures are *recorded and skipped*, never fatal: an external service that is down
    must not stop local writing or the local tools. Each server is independent, and a
    tool whose alias collides with a local one is refused instead of shadowing it.
    """

    scope = authorization_scope or f"project:{project_id}"
    servers: list[str] = []
    aliases: list[str] = []
    errors: list[dict[str, str]] = []
    from .. import mcp_grants

    grants = mcp_grants.list_project_grants(store, project_id)
    for grant in grants:
        if not grant.enabled or not grant.bindings:
            continue
        try:
            bindings = bindings_from_grant(grant, server_id=grant.server_id)
        except Exception as exc:  # noqa: BLE001 - a bad stored grant is a recorded refusal
            errors.append(
                {
                    "server": grant.server_id,
                    "code": "binding_invalid",
                    "message": f"{type(exc).__name__}: {exc}"[:300],
                }
            )
            continue
        try:
            adapter = await runtime.open_adapter(
                grant.server_id, authorization_scope=scope, bindings=bindings
            )
            definitions = host_definitions_for_grant(adapter, grant)
        except Exception as exc:  # noqa: BLE001 - external failure, local tools keep working
            code = str(exc).split(":", 1)[0] if isinstance(exc, RuntimeError) else type(exc).__name__
            errors.append(
                {
                    "server": grant.server_id,
                    "code": code[:64],
                    "message": f"{type(exc).__name__}: {exc}"[:300],
                }
            )
            continue
        servers.append(grant.server_id)
        for definition in definitions:
            try:
                registry.register(definition)
            except ValueError as exc:
                errors.append(
                    {
                        "server": grant.server_id,
                        "code": "alias_conflict",
                        "message": str(exc)[:300],
                    }
                )
                continue
            aliases.append(definition.name)
    return {"servers": servers, "tool_aliases": aliases, "errors": errors}


def _frozen_binding_metadata(
    adapter: McpToolAdapter,
    remote_name: str,
    alias: str,
    version: str,
    binding: McpToolBinding,
    *,
    verification: Any = None,
) -> dict[str, Any]:
    """Non-secret facts a recovered run must re-check (never credentials or handles)."""

    snapshot = adapter.snapshot
    try:
        from .. import mcp_secrets

        secret_revision = mcp_secrets.mcp_secret_revision(snapshot.server_id)
    except Exception:  # noqa: BLE001 - metadata must not make a definition unbuildable
        secret_revision = -1
    return {
        "kind": "mcp",
        "server_id": snapshot.server_id,
        "remote_tool": remote_name,
        "alias": alias,
        "tool_version": version,
        "effects": sorted(effect.value for effect in binding.effects),
        "policy_revision": binding.policy_revision,
        "protocol": snapshot.protocol,
        "transport": snapshot.transport,
        "config_revision": snapshot.config_revision,
        "authorization_scope": snapshot.authorization_scope,
        "secret_revision": secret_revision,
        # 核对配方随冻结绑定一起走：审批卡、operation 与恢复都看到同一份（不含秘密）。
        **({"verification": dict(verification)} if verification else {}),
    }


def host_definitions_for_grant(
    adapter: McpToolAdapter, grant: ProjectMcpGrant
) -> tuple[ToolDefinition, ...]:
    """The one shape both production and tests use: frozen bindings + their recipes."""

    return host_definitions(
        adapter,
        server_id=grant.server_id,
        verifications=verifications_from_grant(grant),
    )


def register_definitions(registry: Any, definitions: Iterable[ToolDefinition]) -> list[str]:
    """Register into the one host registry; a name clash is a refusal, not an overwrite."""

    registered: list[str] = []
    for definition in definitions:
        registry.register(definition)
        registered.append(definition.name)
    return registered
