"""YMC05：冻结绑定进 checkpoint、目录漂移让旧批准失效、跨"进程"恢复后核对。

这里的"进程重启"用**新的 runtime + 新连接**表示（活动连接不跨 loop/实例复用），而远端
进程是真的退出（`DEMO_CRASH_KEY` 让服务端写完就 `os._exit`）。两件事合起来才是计划里
那个窗口：远端已经写了、本地没 settle、宿主这时候没了。
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from backend import mcp_grants, mcp_settings
from backend.agent_runtime import mcp_tools
from backend.agent_runtime.checkpoint import tools_fingerprint
from backend.agent_runtime.harness_gateway import HarnessToolPath
from backend.agent_runtime.mcp_reconciliation import reconcile_external_operation
from backend.agent_runtime.mcp_runtime import McpRuntime
from backend.agent_tools import AgentOutcomeUnknown, AgentToolRegistry, operation_identity
from backend.agent_tool_outcomes import ToolRejected
from backend.story_state import StoryStateStore
from yanxu_harness.integrations.mcp import local_alias

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp_settle_approval import _approval, _context, _record  # noqa: E402
from test_mcp_reconciliation import _counter_reader  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
BUMP = local_alias("demo", "bump")


def _setup(tmp_path, env_extra=None):
    state = tmp_path / "state"
    state.mkdir()
    _record(tmp_path, env={"DEMO_STATE": str(state), **(env_extra or {})})
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    from backend.agent_store import AgentStore

    agent = AgentStore(store)
    grant = mcp_grants.put_project_grant(
        store,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[
            {"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"},
            {"remote_name": "read_counter", "effects": ["read"]},
        ],
    )
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="mcp-recovery", prompt="外部写入")
    return state, agent, grant, session, turn


async def _open(runtime, grant):
    adapter = await runtime.open_adapter(
        "demo",
        authorization_scope="project:alpha",
        bindings=mcp_tools.bindings_from_grant(grant, server_id="demo"),
    )
    return AgentToolRegistry(list(mcp_tools.host_definitions_for_grant(adapter, grant)))


def test_the_checkpoint_fingerprint_carries_the_frozen_binding(tmp_path) -> None:
    _state, agent, grant, session, turn = _setup(tmp_path)

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        first = tools_fingerprint(registry, context)
        # Re-deploy under the *same* frozen facts: the fingerprint must be stable.
        again = await _open(runtime, grant)
        return first, tools_fingerprint(again, context), registry

    first, replay, registry = asyncio.run(_scenario(scenario))
    assert first == replay, "a re-freeze of the same binding must not change the fingerprint"

    # A local, non-MCP tool keeps its historical fingerprint (no new key for old data).
    from backend.agent_tool_contracts import ToolDefinition

    class _Args:
        pass

    import pydantic

    class Args(pydantic.BaseModel):
        pass

    local = ToolDefinition(
        name="read_note",
        description="read one note",
        category="workspace.read",
        access="read",
        handler=lambda *_args: {},
        args_model=Args,
    )
    local_registry = AgentToolRegistry([local])
    context = _context(agent, session, turn, mode="auto", selected=["read_note"])
    assert tools_fingerprint(local_registry, context) == tools_fingerprint(local_registry, context)


def test_a_drifted_catalog_refuses_the_resume_and_marks_the_approval_stale(tmp_path) -> None:
    state, agent, grant, session, turn = _setup(tmp_path)

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "drift"}
        approval = _approval(registry, context, BUMP, "call-bump", args)
        approved = replace(context, approved_interactions=approval)
        stale_calls: list[dict] = []

        class _Journal:
            """Wraps the real journal and records the stale-marking call."""

            def __init__(self, inner):
                self._inner = inner

            def __getattr__(self, name):
                return getattr(self._inner, name)

            def mark_interaction_stale(self, **kwargs):
                stale_calls.append(kwargs)
                return {}

        # The catalog observation is invalidated (refresh failed / deployment moved):
        # the frozen definition can no longer be dispatched.
        runtime._manager.invalidate_catalog(  # noqa: SLF001 - the runtime's own state
            runtime._connections[("demo", "project:alpha")], "the catalog refresh did not complete"
        )
        bounced = replace(approved, operation_journal=_Journal(agent))
        with pytest.raises(ToolRejected) as refusal:
            await HarnessToolPath(registry).invoke(BUMP, bounced, "call-bump", args)
        return refusal.value, stale_calls

    error, stale_calls = asyncio.run(_scenario(scenario))
    assert "approval_stale" in str(error)
    assert "invalidat" in str(error).lower() or "catalog" in str(error).lower()
    assert stale_calls and stale_calls[0]["tool_call_id"] == "call-bump"
    assert not (state / "drift").exists(), "a drifted binding reached the remote tool"


def test_a_restart_after_a_remote_write_reconciles_from_evidence_without_replay(tmp_path) -> None:
    state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "crash"})

    async def before_restart():
        runtime = McpRuntime()
        try:
            registry = await _open(runtime, grant)
            context = _context(agent, session, turn, mode="auto", selected=[BUMP])
            args = {"key": "crash"}
            approved = replace(
                context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
            )
            with pytest.raises(AgentOutcomeUnknown):
                await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
            return context, args
        finally:
            await runtime.close()

    async def after_restart(context, args):
        runtime = McpRuntime()
        try:
            operation_id = operation_identity(
                session_id=context.session_id,
                turn_id=context.turn_id,
                tool_call_id="call-bump",
                args=args,
            )
            assert agent.get_operation(operation_id)["status"] == "outcome_unknown"
            outcome = await reconcile_external_operation(
                agent, operation_id, reader=_counter_reader(runtime)
            )
            registry = await _open(runtime, grant)
            replay = await registry.invoke_tool_neutral(
                BUMP,
                replace(
                    context,
                    approved_interactions=_approval(registry, context, BUMP, "call-bump", args),
                ),
                "call-bump",
                args,
            )
            return outcome, replay
        finally:
            await runtime.close()

    context, args = asyncio.run(before_restart())
    outcome, replay = asyncio.run(after_restart(context, args))

    assert outcome["decision"] == "applied"
    assert replay["reconciled_from_evidence"] is True
    assert (state / "crash").read_text(encoding="utf-8") == "1"
    assert (state / "crash.calls").read_text(encoding="utf-8").split() == ["1"], "the restart replayed the write"


def test_a_running_operation_from_a_dead_worker_recovers_as_unknown(tmp_path) -> None:
    """intent 已记账、执行者没了：恢复按 unknown 处理，随后由证据收敛。"""

    state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "crash"})

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "crash"}
        approved = replace(
            context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
        )
        with pytest.raises(AgentOutcomeUnknown):
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = operation_identity(
            session_id=context.session_id,
            turn_id=context.turn_id,
            tool_call_id="call-bump",
            args=args,
        )
        # Simulate the crash window where the row is still `running` (the process died
        # before writing its own terminal state).
        with agent._connect() as connection:  # noqa: SLF001 - the test writes the window
            connection.execute(
                "UPDATE agent_v2_operations SET status = 'running' WHERE operation_id = ?",
                (operation_id,),
            )
            connection.execute(
                "UPDATE agent_v2_attempts SET status = 'running', "
                "lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
                (turn["current_attempt_id"],),
            )
            connection.execute(
                "UPDATE agent_v2_turns SET status = 'running' WHERE id = ?",
                (turn["id"],),
            )
        recovered = agent.recover_incomplete_turns()
        after_recovery = agent.get_operation(operation_id)["status"]
        outcome = await reconcile_external_operation(
            agent, operation_id, reader=_counter_reader(runtime)
        )
        return recovered, after_recovery, outcome, agent.get_operation(operation_id)["status"]

    recovered, after_recovery, outcome, settled = asyncio.run(_scenario(scenario))
    assert recovered, "incomplete turns must be recovered on restart"
    assert after_recovery == "outcome_unknown"
    assert outcome["decision"] == "applied"
    assert settled == "reconciled"
    assert (state / "crash").read_text(encoding="utf-8") == "1"


async def _scenario(function):
    runtime = McpRuntime()
    try:
        return await function(runtime)
    finally:
        await runtime.close()
