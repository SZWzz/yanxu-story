"""YMC03：MCP 目录 → 宿主定义 → 唯一网关的桥接合同。

三条最容易假完成的事情，逐条用生产路径挡住：

1. **动态 JSON Schema 被简化或改参**：`oneOf` + 本地 `$ref` 真校验，成功时参数原样返回
   （不补 default、不做类型转换、不删未知键），声明出去的 schema 就是远端那一份；
2. **dispatch guard 在桥接处丢失**：宿主声明带上 guard，且在**网关记账之前**执行；
3. **远端效果被 hints 决定**：效果/审批来自项目 grant 的显式声明，写工具一律要批准，
   类别与副作用标记写清楚这是外部操作。
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import pytest

from child_process import child_interpreter  # noqa: E402
from backend import mcp_grants, mcp_settings
from backend.agent_runtime import mcp_tools
from backend.agent_runtime.mcp_runtime import McpRuntime
from backend.agent_runtime.tools import tool_args_schema
from backend.agent_tool_contracts import validate_tool_arguments
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from backend.agent_tools import AgentToolRegistry
from backend.agent_tool_contracts import ToolDefinition
from backend.story_state import StoryStateStore

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER = str(REPO_ROOT / "tests" / "mcp_host" / "fixtures" / "demo_mcp_server.py")


def _record(tmp_path, **overrides):
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    payload = {
        "server_id": "demo",
        "display_name": "Demo",
        "transport": "stdio",
        "protocol": "2025-11-25",
        "command": child_interpreter(),
        "args": [SERVER, "--stdio"],
        "cwd": str(REPO_ROOT),
        "env": {"DEMO_STATE": str(state)},
    }
    payload.update(overrides)
    return mcp_settings.create_server(payload)


def _grant(store, *, server_id: str = "demo", bindings=None, project_id: str = "alpha"):
    return mcp_grants.put_project_grant(
        store,
        project_id,
        server_id,
        expected_revision=0,
        enabled=True,
        bindings=bindings
        or [
            {"remote_name": "echo", "effects": ["read"]},
            {"remote_name": "add", "effects": ["read"]},
            {"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"},
        ],
    )


def _definitions_for(tmp_path, bindings=None):
    """Build host definitions through the real runtime + adapter (one loop)."""

    _record(tmp_path)
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    grant = _grant(store, bindings=bindings)

    async def scenario():
        runtime = McpRuntime()
        try:
            adapter = await runtime.open_adapter(
                "demo",
                authorization_scope="project:alpha",
                bindings=mcp_tools.bindings_from_grant(grant, server_id="demo"),
            )
            return mcp_tools.host_definitions(adapter), adapter
        finally:
            await runtime.close()

    return asyncio.run(scenario())


def test_a_bound_catalog_becomes_host_definitions_with_raw_schemas(tmp_path) -> None:
    definitions, _adapter = _definitions_for(tmp_path)
    by_remote = {definition.name: definition for definition in definitions}

    assert len(definitions) == 3
    echo = next(d for d in definitions if d.category == mcp_tools.MCP_CATEGORY)
    assert echo.raw_arguments is not None
    assert echo.args_model is None, "an MCP tool must not be forced through a Pydantic model"
    assert echo.raw_arguments.version.startswith("sha256:")
    assert callable(echo.dispatch_guard)
    assert echo.access == "read" and echo.requires_approval is False

    bump = next(d for d in definitions if d.requires_approval)
    assert bump.access == "mutate"
    assert bump.sequential is True, "an external write must not run in parallel with reads"
    assert bump.preview is not None, "a write without a concrete preview cannot be approved"
    assert mcp_tools.EXTERNAL_ACTION_MARKER in bump.side_effects
    assert "mcp_server:demo" in bump.side_effects
    assert "effect:write" in bump.side_effects
    assert by_remote[echo.name] is echo


def test_json_schema_oneof_and_local_ref_are_enforced_without_rewriting_arguments(tmp_path) -> None:
    definitions, _adapter = _definitions_for(tmp_path)
    add = next(d for d in definitions if d.category == mcp_tools.MCP_CATEGORY and d.access == "read" and "add" in d.name)

    pair = {"operands": {"left": 2, "right": 3}}
    validated = validate_tool_arguments(add, pair)
    assert dict(validated) == pair, "a valid call must come back exactly as the model sent it"
    assert set(validated) == {"operands"}, "no defaults or extra keys may be added"
    assert isinstance(validated["operands"], dict), "no shape rewriting"

    triple = {"operands": [1, 2, 3]}
    assert dict(validate_tool_arguments(add, triple)) == triple

    for invalid in (
        {"operands": {"left": "2", "right": 3}},  # no type coercion
        {"operands": [1, 2]},                     # minItems
        {"operands": {"left": 1, "right": 2}, "extra": 1},  # additionalProperties
        {"operands": {"left": 1}},                # required
        {},                                       # required property
    ):
        with pytest.raises(ToolArgsInvalid):
            validate_tool_arguments(add, invalid)


def test_the_declared_schema_is_the_remote_document_not_a_translation(tmp_path) -> None:
    definitions, adapter = _definitions_for(tmp_path)
    add = next(d for d in definitions if d.category == mcp_tools.MCP_CATEGORY and "add" in d.name)
    entry = adapter.snapshot.entry(add.name)
    remote = dict(entry.schema.document)

    projected = tool_args_schema(add)

    assert projected == remote
    assert "$defs" in projected, "local $ref definitions must survive the projection"
    assert projected["properties"]["operands"]["oneOf"] == remote["properties"]["operands"]["oneOf"]
    # The projection is isolated: mutating it must not touch the frozen definition.
    projected["properties"].clear()
    assert tool_args_schema(add) == remote


def test_the_definition_version_and_guard_follow_the_frozen_catalog(tmp_path) -> None:
    """冻结版本随定义走；连接还在时 guard 放行，关掉之后同一 guard 必须拒绝。"""

    _record(tmp_path)
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    grant = _grant(store)

    async def scenario():
        runtime = McpRuntime()
        adapter = await runtime.open_adapter(
            "demo",
            authorization_scope="project:alpha",
            bindings=mcp_tools.bindings_from_grant(grant, server_id="demo"),
        )
        definitions = mcp_tools.host_definitions(adapter)
        echo = next(d for d in definitions if d.access == "read" and "echo" in d.name)
        frozen_version = adapter.snapshot.entry(echo.name).version
        allowed = echo.dispatch_guard({"call_id": "c1"})
        await runtime.close()
        refused = echo.dispatch_guard({"call_id": "c1"})
        return echo, frozen_version, allowed, refused

    echo, frozen_version, allowed, refused = asyncio.run(scenario())
    assert echo.raw_arguments.version == frozen_version
    assert allowed is None, "a frozen definition matching the live catalog must guard nothing"
    assert refused is not None and "invalidated" in refused, (
        "after the manager closed, the same frozen binding is no longer dispatchable"
    )


def test_the_dispatch_guard_runs_before_the_host_handler() -> None:
    """guard 在网关记账/执行之前：拒绝时 handler 一次都不跑，且结果是被拒而不是成功。"""

    calls: list[str] = []

    def handler(_context, _args):
        calls.append("ran")
        return {"ok": True}

    definition = ToolDefinition(
        name="external_probe",
        description="probe",
        category="mcp.external",
        access="read",
        handler=handler,
        raw_arguments=mcp_tools.RawArgumentContract(
            schema=lambda: {"type": "object", "properties": {}},
            validate=lambda arguments: dict(arguments),
            version="sha256:test",
        ),
        dispatch_guard=lambda _payload: "drift: the catalog moved",
    )
    registry = AgentToolRegistry([definition])

    from backend.agent_tool_contracts import AgentToolContext

    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(Path("/tmp"), project_id="alpha"),
        notes_root=Path("/tmp"),
    )

    async def scenario():
        from backend.agent_runtime.harness_gateway import HarnessToolPath

        with pytest.raises(ToolRejected) as refusal:
            await HarnessToolPath(registry).invoke("external_probe", context, "call-1", {})
        return refusal.value

    error = asyncio.run(scenario())
    assert "drift" in str(error)
    assert calls == [], "the handler ran even though the frozen binding no longer matched"


def test_aliases_are_stable_unique_and_portable() -> None:
    from yanxu_harness.integrations.mcp import local_alias

    from backend.agent_runtime.provider import _wire_tool_name

    names = [
        local_alias("files", "read_file"),
        local_alias("files", "Read_File"),
        local_alias("other", "read_file"),
        local_alias("files", "read_file"),
        local_alias("files", "x" * 200),
    ]
    assert names[0] == names[3], "the same remote tool must keep one stable alias"
    assert names[0] != names[1], "case-different remote names must not share an alias"
    assert names[0] != names[2], "two servers must not share an alias for the same tool name"
    assert names[0] != names[4], "long names must not collide after truncation"
    assert all(len(name) <= 64 and name.startswith("mcp.") for name in names)

    unique = list(dict.fromkeys(names))
    wire = [_wire_tool_name(name) for name in unique]
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) for name in wire)
    assert len(set(wire)) == len(wire), "distinct MCP aliases must not collapse into one wire name"
    assert _wire_tool_name(unique[0]) == wire[0], "wire encoding must be deterministic across turns"


def test_hints_never_become_effects_and_unknown_effects_are_refused(tmp_path) -> None:
    """远端 `readOnlyHint` 只是数据；效果只能来自 grant 的显式声明。"""

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    with pytest.raises(mcp_grants.McpGrantError):
        _grant(store, bindings=[{"remote_name": "bump", "effects": ["read"], "hints": {"readOnlyHint": True}}])
    with pytest.raises(mcp_grants.McpGrantError):
        _grant(store, bindings=[{"remote_name": "bump", "effects": ["destroy"]}])

    # An empty grant means "no external tools", not "everything the server offers".
    empty = mcp_grants.put_project_grant(
        store, "alpha", "demo", expected_revision=0, enabled=True, bindings=[]
    )
    assert empty.bindings == ()
    assert mcp_tools.bindings_from_grant(empty, server_id="demo") == {}


def test_a_write_binding_without_a_preview_is_refused_by_the_adapter() -> None:
    from yanxu_harness.integrations.mcp import McpConfigurationError, McpToolBinding
    from yanxu_harness.tools import ToolEffect

    with pytest.raises(McpConfigurationError):
        McpToolBinding("bump", effects=frozenset({ToolEffect.WRITE}))

    binding = mcp_tools.bindings_from_grant(
        mcp_grants.ProjectMcpGrant(
            server_id="demo",
            enabled=True,
            revision=1,
            policy_revision="1",
            bindings=({"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential", "policy_revision": "1"},),
            updated_at="",
        ),
        server_id="demo",
    )["bump"]
    assert binding.preview is not None
    preview = binding.preview(None, {"key": "counter"})
    assert preview["operation"] == "external_action"
    assert preview["arguments"] == {"key": "counter"}
    assert preview["reversible"] is False


def test_a_schema_with_an_external_ref_is_refused_at_freeze() -> None:
    """远端 ref 不被跟随：绑定一个引用外部文档的 schema 必须在冻结时失败。"""

    from yanxu_harness.integrations.mcp import (
        McpSchemaError,
        McpServerConfig,
        McpToolDescriptor,
        McpTransport,
        build_snapshot,
    )

    config = McpServerConfig(
        server_id="demo",
        transport=McpTransport.STDIO,
        protocol="2025-11-25",
        authorization_scope="test",
        config_revision="1",
        command=child_interpreter(),
        args=("-c", "pass"),
    )
    descriptor = McpToolDescriptor(
        name="remote_ref",
        input_schema={
            "type": "object",
            "properties": {"x": {"$ref": "https://example.com/schema.json#/definitions/x"}},
        },
    )
    binding = mcp_tools.bindings_from_grant(
        mcp_grants.ProjectMcpGrant(
            server_id="demo",
            enabled=True,
            revision=1,
            policy_revision="1",
            bindings=({"remote_name": "remote_ref", "effects": ["read"]},),
            updated_at="",
        ),
        server_id="demo",
    )
    with pytest.raises(McpSchemaError):
        build_snapshot([descriptor], config=config, bindings=binding)


def test_an_unbound_remote_tool_is_never_deployed(tmp_path) -> None:
    """目录里存在 ≠ 部署：未写进 grant 的工具不进定义、不可见、不可执行。"""

    definitions, adapter = _definitions_for(tmp_path)
    aliases = {definition.name for definition in definitions}

    assert len(aliases) == 3
    assert not any("fail" in alias or "hang" in alias or "noisy" in alias for alias in aliases)
    excluded = {item.remote_name for item in adapter.snapshot.exclusions}
    assert {"fail", "hang", "noisy", "add"} & excluded


def test_routed_mode_declares_only_granted_external_tools() -> None:
    """routed 只补「带冻结绑定」的外部定义：没有 grant 痕迹的定义不进首批声明。"""

    from backend.agent_tool_routing import route_agent_tools

    contract = mcp_tools.RawArgumentContract(
        schema=lambda: {"type": "object"},
        validate=lambda arguments: dict(arguments),
        version="sha256:test",
    )

    def definition(name: str, *, bound: bool) -> ToolDefinition:
        return ToolDefinition(
            name=name,
            description=name,
            category=mcp_tools.MCP_CATEGORY,
            access="read",
            handler=lambda *_args: {},
            raw_arguments=contract,
            binding_metadata={"kind": "mcp", "server_id": "demo"} if bound else {},
        )

    granted = definition("mcp.demo.echo.aaaa", bound=True)
    unbound = definition("mcp.demo.other.bbbb", bound=False)
    local = ToolDefinition(
        name="read_document",
        description="local",
        category="documents.read",
        access="read",
        handler=lambda *_args: {},
        raw_arguments=contract,
    )

    decision = route_agent_tools(
        "帮我看一下这一章", [granted, unbound, local], mode="routed"
    )

    assert granted.name in decision.tool_names
    assert unbound.name not in decision.tool_names
    assert local.name not in decision.tool_names, "routed must keep its capability selection"
