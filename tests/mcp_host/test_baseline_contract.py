"""YMC00 基线：钉住已发行的那一份适配器、惰性 SDK 边界，以及宿主侧已知缺口。

这不是新功能的验收。它只把「开工时的事实」变成会红的断言，免得后面有人在
另一份 wheel、另一个 SDK 版本或另一套默认值上写实现，还自称同一方案：

* 运行期只有仓库里那一份固定 wheel（版本、digest、extra 声明都在这条里）；
* 基础安装导入 MCP 适配器**不会**把 SDK 拉起来（`mcp` 关闭时普通启动不需要它）；
* SDK 缺失是 ``McpExtraMissing`` + 可照做的安装提示，不是 ImportError 栈，也不是伪装成 ready；
* 宿主三处已知缺口（``args_model`` 强制、``dispatch_guard`` 不穿透、普通返回值一律 succeeded）
  此刻仍然存在 —— 它们分别是 YMC03/YMC04 的红线；到了那一阶段，本文件的最后三条要反过来写。

YMC01 起新增的用例放在 ``tests/mcp_host/`` 的同级文件里，不并入本文件。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tests"))

from child_process import run_python_child  # noqa: E402

from backend.agent_tool_contracts import ToolDefinition as HostToolDefinition  # noqa: E402
from backend.agent_runtime.harness_gateway import harness_definition_for  # noqa: E402
from backend.agent_runtime.harness_ports import HostToolGatewayBackend  # noqa: E402
from backend.agent_tools import AgentToolRegistry  # noqa: E402
from scripts.harness_artifact_pins import (  # noqa: E402
    HARNESS_IMPORT_NAME,
    HARNESS_SOURCE_COMMIT,
    HARNESS_VERSION,
    HARNESS_VENDOR_DIR,
    HARNESS_WHEEL_FILENAME,
    HARNESS_WHEEL_SHA256,
)


def test_the_runtime_harness_is_the_pinned_wheel() -> None:
    """版本、wheel 字节与来源提交必须是 pin 里那一条，不能是「同名另一个包」。"""

    import importlib.metadata as metadata

    installed = metadata.version("yanxu-harness")
    assert installed == HARNESS_VERSION

    wheel = REPO_ROOT / HARNESS_VENDOR_DIR / HARNESS_WHEEL_FILENAME
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    assert digest == HARNESS_WHEEL_SHA256
    source = json.loads((REPO_ROOT / HARNESS_VENDOR_DIR / "source.json").read_text(encoding="utf-8"))
    assert source["version"] == HARNESS_VERSION
    assert source["source_commit"] == HARNESS_SOURCE_COMMIT


def test_the_pinned_wheel_declares_the_mcp_extra_with_the_lockstep_sdk() -> None:
    """extra 就是 Yanxu 要接的那一口：`mcp==2.3.0` 与 jsonschema 下限。"""

    import zipfile

    wheel = REPO_ROOT / HARNESS_VENDOR_DIR / HARNESS_WHEEL_FILENAME
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        metadata_text = archive.read(name).decode("utf-8")
    requirements = [line.split(": ", 1)[1] for line in metadata_text.splitlines() if line.startswith("Requires-Dist: ")]
    assert any(item.startswith("mcp==2.3.0") for item in requirements)
    assert any(item.startswith("jsonschema>=4.20.0") for item in requirements)
    assert "Provides-Extra: mcp" in metadata_text


def test_importing_the_mcp_adapter_does_not_import_the_sdk() -> None:
    """基础安装的冷启动不得把 SDK 拉起来：只在真正启用时 `load_sdk()`。"""

    result = run_python_child(
        [
            "-c",
            (
                "import json, sys\n"
                f"import {HARNESS_IMPORT_NAME}.integrations.mcp as m\n"
                "print(json.dumps({\n"
                "  'loaded': sorted(name for name in sys.modules if name == 'mcp' or name.startswith('mcp.') or name == 'mcp_types'),\n"
                "  'available': m.sdk_available(),\n"
                "}))\n"
            ),
        ]
    )
    assert result.returncode == 0, result.stderr
    probe = json.loads(result.stdout.strip().splitlines()[-1])
    assert probe["loaded"] == [], "导入适配器就 import 了 SDK；基础安装会因此失去惰性"
    assert isinstance(probe["available"], bool)


def test_a_missing_sdk_is_an_actionable_dependency_state_not_a_fake_ready() -> None:
    """缺失要说「装哪一口」；装了才能拿到 pinned 的两种协议。"""

    from yanxu_harness.integrations.mcp import SUPPORTED_PROTOCOLS, load_sdk, sdk_available
    from yanxu_harness.integrations.mcp.errors import McpExtraMissing

    assert SUPPORTED_PROTOCOLS == ("2025-11-25", "2026-07-28")
    if sdk_available():
        sdk = load_sdk()
        assert set(SUPPORTED_PROTOCOLS) <= set(sdk.supported_protocols())
        return

    with pytest.raises(McpExtraMissing) as excinfo:
        load_sdk()
    assert "yanxu-harness[mcp]" in str(excinfo.value)


def test_host_tool_definitions_offer_two_argument_paths(tmp_path) -> None:
    """YMC03：Pydantic 通道保留为默认，MCP 走原始 JSON Schema 通道；二者恰好其一。"""

    import dataclasses

    from pydantic import BaseModel

    from backend.agent_tool_contracts import RawArgumentContract

    fields = {field.name for field in dataclasses.fields(HostToolDefinition)}
    assert {"args_model", "raw_arguments", "dispatch_guard"} <= fields

    class Args(BaseModel):
        pass

    contract = RawArgumentContract(
        schema=lambda: {"type": "object"},
        validate=lambda arguments: dict(arguments),
        version="sha256:test",
    )
    common = dict(name="probe", description="probe", category="probe", access="read", handler=lambda *_: None)
    with pytest.raises(ValueError):
        HostToolDefinition(**common, args_model=Args, raw_arguments=contract)
    with pytest.raises(ValueError):
        HostToolDefinition(**common)

    pydantic_definition = HostToolDefinition(**common, args_model=Args)
    assert pydantic_definition.raw_arguments is None


def test_the_harness_declaration_carries_the_dispatch_guard() -> None:
    """YMC03：适配器的 `dispatch_guard` 必须穿过宿主桥接；丢掉它等于允许旧定义继续派发。"""

    from pydantic import BaseModel

    class Args(BaseModel):
        pass

    guard = lambda _payload: None  # noqa: E731 - identity is what is asserted
    definition = HostToolDefinition(
        name="probe",
        description="probe",
        args_model=Args,
        category="probe",
        access="read",
        handler=lambda _context, _args: {"ok": True},
        dispatch_guard=guard,
    )
    projected = harness_definition_for(definition)
    assert projected.dispatch_guard is guard


def test_a_returned_neutral_failure_is_not_flattened_into_success(tmp_path) -> None:
    """YMC04（已翻转）：返回值形式的中立 failed/unknown 必须原样进入 receipt。"""

    import asyncio

    from yanxu_harness.tools import ToolIntent
    from yanxu_harness.tools.execution import EffectState, ToolExecutionResult

    async def scenario(state):
        async def invoke(_name, _context, _call_id, _args):
            return ToolExecutionResult(state=state, detail="remote said no")

        backend = HostToolGatewayBackend(
            invoke=invoke, context_factory=lambda _c, _i: _host_context(tmp_path)
        )
        intent = ToolIntent(
            operation_id="alpha:session:turn:call",
            namespace="alpha",
            tool_name="probe",
            tool_version="1",
            args_hash="sha256:x",
            call_id="call",
            run_id="run",
        )
        return await backend.execute(intent, object(), {}, None)

    for state in (EffectState.FAILED, EffectState.UNKNOWN):
        receipt = asyncio.run(scenario(state))
        assert receipt.state is state, "a returned neutral result must reach the receipt unchanged"
        assert receipt.detail == "remote said no"


def _host_context(tmp_path: Path):
    from backend.agent_tool_contracts import AgentToolContext
    from backend.story_state import StoryStateStore

    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        workspace_root=tmp_path,
        operation_journal=None,
    )


def test_the_old_server_exit_stays_independent() -> None:
    """旧方向不因本方案改名/删除：`mcp_server` 仍是外部 AI 操作 Yanxu 的 Server。"""

    spec = importlib.util.find_spec("mcp_server")
    assert spec is not None
    registry = AgentToolRegistry([])
    assert registry.definitions() == ()
