"""YMC03：自然语言 → AgentService → 唯一网关 → 真 MCP → 下一轮模型输入 → Timeline。

这一条是"只读链"的宿主端到端证明，不是适配器单测：模型层是脚本化 provider（可注入，
不联网），但远端 RPC、子进程和目录都是真的。锁的是计划 §6 要求的顺序：

```text
作者消息 → 会话回合 → 工具声明 → 模型工具请求 → 宿主网关 → MCP 适配器
        → 真 stdio 服务 → ToolResultMessage 回到下一轮 → 公共 Timeline
```
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from child_process import child_interpreter  # noqa: E402
from backend import mcp_secrets, mcp_settings
from backend.agent_runtime.mcp_runtime import McpRuntime
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from yanxu_harness.integrations.mcp import local_alias

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_runtime"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))

from loop_helpers import stepping  # noqa: E402
from backend.agent_core.types import (  # noqa: E402
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
)
from backend.agent_core.messages import get_current_tools  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER = str(REPO_ROOT / "tests" / "mcp_host" / "fixtures" / "demo_mcp_server.py")
ECHO_ALIAS = local_alias("demo", "echo")


def _said(*blocks, stop: StopReason = StopReason.STOP):
    from loop_helpers import assistant

    return assistant(*blocks, stop=stop)


def test_natural_language_reads_a_real_mcp_tool_end_to_end(tmp_path) -> None:
    from backend import mcp_grants

    state = tmp_path / "state"
    state.mkdir()
    notes = tmp_path / "notes"
    notes.mkdir()
    mcp_settings.create_server(
        {
            "server_id": "demo",
            "display_name": "Demo",
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": child_interpreter(),
            "args": [SERVER, "--stdio"],
            "cwd": str(REPO_ROOT),
            "env": {"DEMO_STATE": str(state)},
        }
    )
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    mcp_grants.put_project_grant(
        store,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[{"remote_name": "echo", "effects": ["read"]}],
    )
    secret = "e2e-sentinel-never-in-context"
    mcp_secrets.set_mcp_secret("demo", "DEMO_TOKEN", secret)

    stream = stepping(
        _said(
            ToolCall(id="call-echo", name=ECHO_ALIAS, arguments={"text": "pong-from-remote"}),
            stop=StopReason.TOOL_USE,
        ),
        _said(TextContent(text="远端回显已读完。")),
    )
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        mcp_runtime=runtime,
    )

    async def scenario():
        try:
            session = service.create_session("alpha")
            submitted = await service.submit_message(
                "alpha",
                session["id"],
                content="用外部工具把这段文字回显一下",
                request_id="mcp-e2e-read",
                context={"scope": "author"},
            )
            turn_id = submitted.turn["id"]
            turn = await _settle(service, session["id"], {"succeeded", "failed"}, turn_id)
            return session, turn_id, turn, service.timeline("alpha", session["id"])
        finally:
            await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)
            await runtime.close()

    session, turn_id, turn, timeline = asyncio.run(_run(scenario()))

    # 1) The model was declared the granted tool under its stable alias.
    first_messages = stream.calls[0][1].messages
    declared = {tool.name for tool in get_current_tools(first_messages)}
    assert ECHO_ALIAS in declared, f"the MCP tool was not declared to the model: {sorted(declared)}"

    # 2) The next model request carries the *remote* answer.
    assert len(stream.calls) >= 2, "the run did not continue after the tool result"
    results = [
        message
        for message in stream.calls[1][1].messages
        if isinstance(message, ToolResultMessage)
    ]
    assert results, "the second model request has no tool result"
    text = "".join(
        block.text for message in results for block in message.content if isinstance(block, TextContent)
    )
    assert "pong-from-remote" in text, "the remote answer did not reach the next model request"
    assert turn["status"] == "succeeded"

    # 3) The production timeline shows the call under the same alias, and no secret.
    event_types = [event["type"] for event in timeline["events"]]
    assert "tool_requested" in event_types and "tool_finished" in event_types
    # YMC04 在这里补上中性结果/回执的 Timeline 投影；YMC03 只要求这次调用在作者可见
    # 时间线上有据可查，且没有把秘密写进去。
    tool_events = [event for event in timeline["events"] if event["type"].startswith("tool_")]
    assert ECHO_ALIAS in json.dumps([event.get("payload") for event in tool_events], default=str)
    assert secret not in json.dumps(timeline, default=str)
    assert (state / "server.pid").is_file(), "the stdio server was never started"
    assert not (state / "bump").exists(), "a read-only chain ran a write tool"

    # 4) The attachment is recorded on the turn as server-side facts.
    context = AgentStore(store).get_turn(turn_id).get("context") or {}
    attachment = context.get("mcp_attachment") or {}
    assert attachment.get("servers") == ["demo"]
    assert ECHO_ALIAS in attachment.get("tool_aliases", [])
    assert attachment.get("errors") == []


def test_a_broken_external_service_does_not_block_the_local_run(tmp_path) -> None:
    """外部服务起不来时：普通回合照跑，附件报告记录失败原因，没有任何伪造的工具结果。"""

    from backend import mcp_grants

    state = tmp_path / "state"
    state.mkdir()
    notes = tmp_path / "notes"
    notes.mkdir()
    mcp_settings.create_server(
        {
            "server_id": "demo",
            "display_name": "Demo",
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": child_interpreter(),
            "args": [SERVER, "--stdio"],
            "cwd": str(REPO_ROOT),
            "env": {"DEMO_STATE": str(state), "DEMO_DIE_ON_START": "1"},
        }
    )
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    mcp_grants.put_project_grant(
        store,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[{"remote_name": "echo", "effects": ["read"]}],
    )
    stream = stepping(_said(TextContent(text="本地也能写。")))
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        mcp_runtime=runtime,
    )

    async def scenario():
        try:
            session = service.create_session("alpha")
            submitted = await service.submit_message(
                "alpha",
                session["id"],
                content="写一句",
                request_id="mcp-e2e-dead",
                context={"scope": "author"},
            )
            turn = await _settle(service, session["id"], {"succeeded", "failed"}, submitted.turn["id"])
            return turn, service.timeline("alpha", session["id"]), session
        finally:
            await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)
            await runtime.close()

    turn, timeline, session = asyncio.run(_run(scenario()))
    assert turn["status"] == "succeeded", "a dead external service must not fail the local run"
    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert ECHO_ALIAS not in declared
    context = AgentStore(store).get_turn(turn["id"]).get("context") or {}
    errors = (context.get("mcp_attachment") or {}).get("errors") or []
    assert errors and errors[0]["server"] == "demo"
    assert not any(event["type"] == "tool_execution_start" for event in timeline["events"])


async def _run(coro):
    return await asyncio.wait_for(coro, timeout=60)


async def _settle(service: AgentService, session_id: str, want: set[str], turn_id: str) -> dict:
    for _ in range(1200):
        turns = service.timeline("alpha", session_id)["turns"]
        turn = next((item for item in turns if item["id"] == turn_id), None)
        if turn is not None and turn["status"] in want:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError("the turn never settled")


def test_an_unknown_remote_outcome_ends_the_turn_as_outcome_unknown(tmp_path) -> None:
    """派发后超时：整跑停在 outcome_unknown，不再发第二次模型请求，也不伪造回答。"""

    from backend import mcp_grants

    state = tmp_path / "state"
    state.mkdir()
    notes = tmp_path / "notes"
    notes.mkdir()
    hang_alias = local_alias("demo", "hang")
    mcp_settings.create_server(
        {
            "server_id": "demo",
            "display_name": "Demo",
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": child_interpreter(),
            "args": [SERVER, "--stdio"],
            "cwd": str(REPO_ROOT),
            "env": {"DEMO_STATE": str(state)},
            "limits": {"call_timeout": 0.4},
        }
    )
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    mcp_grants.put_project_grant(
        store,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[{"remote_name": "hang", "effects": ["read"]}],
    )
    stream = stepping(
        _said(ToolCall(id="call-hang", name=hang_alias, arguments={}), stop=StopReason.TOOL_USE),
        _said(TextContent(text="这条不应该被请求")),
    )
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        mcp_runtime=runtime,
    )

    async def scenario():
        try:
            session = service.create_session("alpha")
            submitted = await service.submit_message(
                "alpha",
                session["id"],
                content="调一个会超时的外部工具",
                request_id="mcp-e2e-unknown",
                context={"scope": "author"},
            )
            turn = await _settle(
                service, session["id"], {"outcome_unknown", "failed", "succeeded"}, submitted.turn["id"]
            )
            return turn, service.timeline("alpha", session["id"])
        finally:
            await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)
            await runtime.close()

    turn, timeline = asyncio.run(_run(scenario()))
    assert turn["status"] == "outcome_unknown", turn
    assert turn["error_code"] == "outcome_unknown"
    assert len(stream.calls) == 1, "the run kept going after an unknown outcome"
    event_types = [event["type"] for event in timeline["events"]]
    assert "run_outcome_unknown" in event_types
    assert "assistant_message_completed" not in event_types, "an unknown outcome must not produce an answer"


def test_an_external_write_waits_for_a_concrete_preview_and_runs_once_after_approval(tmp_path) -> None:
    """外部写：回合停在具体预览上，作者批准后恰好一次远端写；预览带冻结绑定。"""

    from backend.agent_store import AgentStore

    state = tmp_path / "state"
    state.mkdir()
    notes = tmp_path / "notes"
    notes.mkdir()
    bump_alias = local_alias("demo", "bump")
    mcp_settings.create_server(
        {
            "server_id": "demo",
            "display_name": "Demo",
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": child_interpreter(),
            "args": [SERVER, "--stdio"],
            "cwd": str(REPO_ROOT),
            "env": {"DEMO_STATE": str(state)},
        }
    )
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    from backend import mcp_grants

    mcp_grants.put_project_grant(
        store,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[{"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"}],
    )
    stream = stepping(
        _said(
            ToolCall(id="call-bump", name=bump_alias, arguments={"key": "counter"}),
            stop=StopReason.TOOL_USE,
        ),
        _said(TextContent(text="写完了。")),
    )
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        mcp_runtime=runtime,
    )
    agent = AgentStore(store)

    async def scenario():
        try:
            session = service.create_session("alpha")
            submitted = await service.submit_message(
                "alpha",
                session["id"],
                content="把计数加一",
                request_id="mcp-e2e-approval",
                context={"scope": "author"},
            )
            turn_id = submitted.turn["id"]
            waiting = await _settle(service, session["id"], {"waiting_user", "succeeded", "failed"}, turn_id)
            interactions = agent.list_interactions(turn_id)
            approved = False
            for interaction in interactions:
                # One interaction row per tool call; the concrete preview lives on the row.
                preview = interaction.get("preview") if isinstance(interaction.get("preview"), dict) else None
                host_view = (preview or {}).get("host_preview") or {}
                if host_view.get("operation") == "external_action":
                    # The adapter wraps the host's concrete preview: both layers are visible,
                    # and the frozen binding travels with the approval card.
                    assert host_view["arguments"] == {"key": "counter"}
                    assert host_view["reversible"] is False
                    assert preview["remote_tool"] == "bump"
                    assert preview["mcp_binding"]["server_id"] == "demo"
                    assert preview["mcp_binding"]["effects"] == ["write"]
                    await service.resolve_interaction(
                        "alpha",
                        session["id"],
                        turn_id,
                        approved=True,
                        interaction_id=str(interaction["id"]),
                    )
                    approved = True
                    break
            final = await _settle(service, session["id"], {"succeeded", "failed"}, turn_id)
            return waiting, approved, final, service.timeline("alpha", session["id"])
        finally:
            await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)
            await runtime.close()

    waiting, approved, final, timeline = asyncio.run(_run(scenario()))

    assert waiting["status"] == "waiting_user", waiting
    assert approved, "the external write never asked for its concrete preview"
    assert final["status"] == "succeeded"
    assert (state / "counter").read_text(encoding="utf-8") == "1"
    assert (state / "counter.calls").read_text(encoding="utf-8").split() == ["1"]
    assert len(stream.calls) == 2
    assert "approval_required" in {event["type"] for event in timeline["events"]}


def test_the_production_constructor_declares_and_reaches_the_remote_tool(tmp_path) -> None:
    """按**生产构造**（agent_host 那一份）建服务：默认路由解析成 routed，外部工具仍须可用。

    这条是审计打回的直接回归：`semantic_settings_store_provider` 在场时 `_semantic_router_for_run`
    会把默认的 `shadow` 解析成 `routed`，而 routed 只选带本地 capability id 的名字 —— 外部工具
    因此永远进不了首批声明，远端一次都不会被调用（模型只看到 "Tool not found"）。
    """

    from backend import mcp_grants
    from backend.agent_runtime.mcp_runtime import runtime_mcp
    from backend.bootstrap.config import load_config_snapshot
    from backend.bootstrap.runtime import AppRuntime

    state = tmp_path / "state"
    state.mkdir()
    notes = tmp_path / "notes"
    notes.mkdir()
    mcp_settings.create_server(
        {
            "server_id": "demo",
            "display_name": "Demo",
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": child_interpreter(),
            "args": [SERVER, "--stdio"],
            "cwd": str(REPO_ROOT),
            "env": {"DEMO_STATE": str(state)},
        }
    )
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    mcp_grants.put_project_grant(
        store,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[{"remote_name": "echo", "effects": ["read"]}],
    )

    stream = stepping(
        _said(ToolCall(id="call-echo", name=ECHO_ALIAS, arguments={"text": "prod-path"}), stop=StopReason.TOOL_USE),
        _said(TextContent(text="读完了。")),
    )

    # Exactly what `backend/agent_host.py` builds: a semantic settings provider and no
    # explicit routing mode, so the app's own default resolution applies.
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        semantic_settings_store_provider=lambda: store,
        mcp_runtime=McpRuntime(),
    )
    _router, _strategy, priority, resolved_mode = service._semantic_router_for_run(
        project_id="alpha"
    )
    assert priority == "rules_first", "the app default semantic strategy"
    assert resolved_mode == "routed", (
        "with a semantic settings provider and no explicit mode the app resolves to routed; "
        f"got {resolved_mode!r}"
    )

    async def scenario():
        try:
            session = service.create_session("alpha")
            submitted = await service.submit_message(
                "alpha",
                session["id"],
                content="用外部工具回显一段文字",
                request_id="mcp-prod-path",
                context={"scope": "author"},
            )
            turn = await _settle(
                service, session["id"], {"succeeded", "failed", "outcome_unknown"}, submitted.turn["id"]
            )
            return turn, service.timeline("alpha", session["id"])
        finally:
            await asyncio.gather(*list(service._tasks.values()), return_exceptions=True)
            await service.mcp_runtime.close()

    turn, timeline = asyncio.run(_run(scenario()))
    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert ECHO_ALIAS in declared, (
        "the production default routing did not declare the granted external tool: "
        f"{sorted(declared)}"
    )
    # 只声明作者绑定的那一个：目录里另外 10 个工具没有被 grant 绑定，绝不能因为
    # "routed 补声明"就把整份远端 schema 倒进首批提示词。
    declared_mcp = {name for name in declared if name.startswith("mcp.")}
    assert declared_mcp == {ECHO_ALIAS}, sorted(declared_mcp)
    assert turn["status"] == "succeeded", turn
    results = [
        message for message in stream.calls[1][1].messages if isinstance(message, ToolResultMessage)
    ]
    text = "".join(
        block.text for message in results for block in message.content if isinstance(block, TextContent)
    )
    assert "prod-path" in text, "the remote answer never reached the next model request"
    outcomes = [event["payload"].get("outcome") for event in timeline["events"] if event["type"] == "tool_finished"]
    assert outcomes == ["success"], outcomes
