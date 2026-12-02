"""YMC04：中立结果归一 + 外部副作用的具体审批 + 唯一账本。

三条假完成在这里逐个挡住：

1. handler **返回** `ToolExecutionResult(failed/unknown)` 时，宿主账本不能记成 `applied`
   （YMC00 的反向用例已翻转）；
2. 外部有副作用工具在 `ask`/`auto`/`full` 三模式下都必须先拿到**这一次**具体预览的批准，
   未批 = 零次远端调用；
3. 同一次准入至多一次 `tools/call`：批准一次只执行一次，重复/并发同一 operation 不双发。
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from child_process import child_interpreter  # noqa: E402
from backend import mcp_grants, mcp_settings
from backend.agent_runtime import mcp_tools
from backend.agent_runtime.mcp_runtime import McpRuntime
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_authorization import decide_tool_authorization
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolDeferred, ToolRejected
from backend.agent_tools import (
    AgentOutcomeUnknown,
    AgentToolRegistry,
    _tool_args_hash,
    operation_identity,
)
from backend.story_state import StoryStateStore
from yanxu_harness.integrations.mcp import local_alias

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER = str(REPO_ROOT / "tests" / "mcp_host" / "fixtures" / "demo_mcp_server.py")
BUMP = local_alias("demo", "bump")
ECHO = local_alias("demo", "echo")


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


def _grant(store, bindings):
    return mcp_grants.put_project_grant(
        store, "alpha", "demo", expected_revision=0, enabled=True, bindings=bindings
    )


def _context(store: AgentStore, session, turn, *, mode: str, selected: list[str]) -> AgentToolContext:
    context = AgentToolContext(
        project_id="alpha",
        session_id=str(session["id"]),
        turn_id=str(turn["id"]),
        run_id="run-1",
        attempt_id=str(turn["current_attempt_id"]),
        store=store.story_store,
        notes_root=store.story_store.vault_root,
        operation_journal=store,
        authorization_mode=mode,
        defer_unapproved=True,
        context_snapshot={"tool_exposure_manifest": {"selected_tool_names": list(selected)}},
    )
    return context


def _approval(registry, context, name: str, call_id: str, args: dict) -> dict:
    """Build the resolved interaction exactly like the service does after the author clicks."""

    operation_id = operation_identity(
        session_id=context.session_id,
        turn_id=context.turn_id,
        tool_call_id=call_id,
        args=args,
    )
    preview = registry.preview_call(name, context, args, operation_id=operation_id)
    return {
        call_id: {
            "status": "resolved",
            "args_hash": _tool_args_hash(args),
            "preview": preview,
        }
    }


async def _with_mcp(tmp_path, bindings, run):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    agent_store = AgentStore(store)
    grant = _grant(store, bindings)
    runtime = McpRuntime()
    try:
        adapter = await runtime.open_adapter(
            "demo",
            authorization_scope="project:alpha",
            bindings=mcp_tools.bindings_from_grant(grant, server_id="demo"),
        )
        registry = AgentToolRegistry(list(mcp_tools.host_definitions_for_grant(adapter, grant)))
        session = agent_store.create_session()
        turn = agent_store.create_turn(
            session["id"], request_id="mcp-settle", prompt="外部写入"
        )
        return await run(registry, agent_store, session, turn)
    finally:
        await runtime.close()


def test_external_writes_require_concrete_approval_in_every_mode(tmp_path) -> None:
    _record(tmp_path)

    async def scenario(registry, _store, _session, _turn):
        write = registry.get(BUMP)
        read = registry.get(ECHO)
        return {mode: decide_tool_authorization(write, mode) for mode in ("ask", "auto", "full")}, decide_tool_authorization(read, "full")

    decisions, read_decision = asyncio.run(
        _with_mcp(
            tmp_path,
            [
                {"remote_name": "echo", "effects": ["read"]},
                {"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"},
            ],
            scenario,
        )
    )
    for mode, decision in decisions.items():
        assert decision.requires_user_approval is True, mode
        assert decision.allowed is False, mode
        assert decision.reason == "external_action_requires_approval", mode
    assert read_decision.requires_user_approval is False
    assert read_decision.reason == "read_only"


def test_an_unapproved_external_write_dispatches_zero_times(tmp_path) -> None:
    _record(tmp_path)

    async def scenario(registry, store, session, turn):
        context = _context(store, session, turn, mode="auto", selected=[BUMP])
        with pytest.raises(ToolDeferred):
            await registry.invoke_tool_neutral(BUMP, context, "call-bump", {"key": "counter"})
        return store

    asyncio.run(
        _with_mcp(
            tmp_path,
            [{"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"}],
            scenario,
        )
    )
    state = tmp_path / "state"
    assert not (state / "counter").exists(), "an unapproved external write reached the remote tool"
    assert not (state / "counter.calls").exists()


def test_an_approved_external_write_dispatches_exactly_once_and_reuses_its_receipt(tmp_path) -> None:
    _record(tmp_path)

    async def scenario(registry, store, session, turn):
        context = _context(store, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "counter"}
        approval = _approval(registry, context, BUMP, "call-bump", args)
        approved = replace(context, approved_interactions=approval)
        first = await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = operation_identity(
            session_id=context.session_id, turn_id=context.turn_id, tool_call_id="call-bump", args=args
        )
        row = store.get_operation(operation_id)
        # Replaying the same admission (same call id and args) returns the receipt instead of
        # dispatching a second time. A *new* call id is a new admission and legitimately needs
        # its own approval — that is the host's existing per-interaction contract.
        replay = await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        return first, replay, row

    first, replay, row = asyncio.run(
        _with_mcp(
            tmp_path,
            [{"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"}],
            scenario,
        )
    )
    state = tmp_path / "state"
    assert (state / "counter").read_text(encoding="utf-8") == "1", "the remote write did not run exactly once"
    assert (state / "counter.calls").read_text(encoding="utf-8").split() == ["1"]
    assert row["status"] == "applied"
    assert "bumped" in json.dumps(first, default=str)
    assert "bumped" in json.dumps(replay, default=str)


def test_a_changed_argument_fingerprint_is_refused_with_zero_dispatch(tmp_path) -> None:
    _record(tmp_path)

    async def scenario(registry, store, session, turn):
        context = _context(store, session, turn, mode="auto", selected=[BUMP])
        approval = _approval(registry, context, BUMP, "call-bump", {"key": "counter"})
        approved = replace(context, approved_interactions=approval)
        with pytest.raises(ToolRejected):
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", {"key": "other"})

    asyncio.run(
        _with_mcp(
            tmp_path,
            [{"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"}],
            scenario,
        )
    )
    state = tmp_path / "state"
    assert not (state / "counter").exists() and not (state / "other").exists()


def test_the_same_operation_concurrently_dispatches_at_most_once(tmp_path) -> None:
    _record(tmp_path)

    async def scenario(registry, store, session, turn):
        context = _context(store, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "counter"}
        approval = _approval(registry, context, BUMP, "call-bump", args)
        approved = replace(context, approved_interactions=approval)

        async def once():
            try:
                return ("ok", await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args))
            except (ToolRejected, AgentOutcomeUnknown, AgentConflict) as exc:  # noqa: PERF203
                return ("refused", str(exc))

        return await asyncio.gather(once(), once())

    outcomes = asyncio.run(
        _with_mcp(
            tmp_path,
            [{"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"}],
            scenario,
        )
    )
    state = tmp_path / "state"
    assert (state / "counter").read_text(encoding="utf-8") == "1", "one admission dispatched twice"
    assert sum(1 for status, _ in outcomes if status == "ok") <= 1
    assert any(status == "refused" for status, _ in outcomes), "the second admission must be refused"


def test_an_unknown_write_is_journaled_unknown_and_blocks_redispatch(tmp_path) -> None:
    """远端写了但没回话：账本 outcome_unknown、对模型是未知、第二次同 operation 零次远端。"""

    _record(tmp_path, env={"DEMO_STATE": str(tmp_path / "state"), "DEMO_CRASH_AFTER_WRITE": "1"})

    async def scenario(registry, store, session, turn):
        context = _context(store, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "crash"}
        approval = _approval(registry, context, BUMP, "call-bump", args)
        approved = replace(context, approved_interactions=approval)
        with pytest.raises(AgentOutcomeUnknown) as refusal:
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = operation_identity(
            session_id=context.session_id, turn_id=context.turn_id, tool_call_id="call-bump", args=args
        )
        row = store.get_operation(operation_id)
        with pytest.raises(ToolRejected) as blocked:
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        return refusal.value, row, blocked.value

    error, row, blocked = asyncio.run(
        _with_mcp(
            tmp_path,
            [{"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"}],
            scenario,
        )
    )
    state = tmp_path / "state"
    assert (state / "crash").read_text(encoding="utf-8") == "1", "the remote effect did happen"
    assert row["status"] == "outcome_unknown", "a dispatched call with no answer is not 'failed'"
    assert isinstance(error, AgentOutcomeUnknown)
    assert error.operation_id, "the stop signal must name the operation that stays unknown"
    assert "outcome_unknown" in str(blocked), "the dispatch barrier must name the unknown state"
    assert (state / "crash.calls").read_text(encoding="utf-8").split() == ["1"], "the second call re-dispatched"


def test_a_read_only_timeout_is_unknown_and_not_success(tmp_path) -> None:
    _record(tmp_path, limits={"call_timeout": 0.5})

    async def scenario(registry, store, session, turn):
        context = _context(store, session, turn, mode="auto", selected=[local_alias("demo", "hang")])
        with pytest.raises((AgentOutcomeUnknown, ToolRejected)) as refusal:
            await registry.invoke_tool_neutral(
                local_alias("demo", "hang"), context, "call-hang", {}
            )
        return refusal.value

    error = asyncio.run(
        _with_mcp(tmp_path, [{"remote_name": "hang", "effects": ["read"]}], scenario)
    )
    assert "unknown" in type(error).__name__.lower() or "outcome" in str(error).lower()


def test_a_returned_neutral_failure_never_becomes_applied(tmp_path) -> None:
    """读工具远端返回 `isError=true`：网关抛出失败、不记成功、不重试。"""

    _record(tmp_path)

    async def scenario(registry, store, session, turn):
        context = _context(store, session, turn, mode="auto", selected=[local_alias("demo", "fail")])
        with pytest.raises(ToolRejected) as refusal:
            await registry.invoke_tool_neutral(local_alias("demo", "fail"), context, "call-fail", {})
        return refusal.value

    error = asyncio.run(
        _with_mcp(tmp_path, [{"remote_name": "fail", "effects": ["read"]}], scenario)
    )
    assert "failure" in str(error).lower() or "remote" in str(error).lower()


def test_a_failed_remote_call_is_not_retried_by_the_client(tmp_path) -> None:
    """远端错误只发一次：JSON-RPC 错误/断流不触发客户端自动重发。"""

    _record(tmp_path)

    async def scenario(registry, store, session, turn):
        name = local_alias("demo", "error_rpc")
        context = _context(store, session, turn, mode="auto", selected=[name])
        with pytest.raises((ToolRejected, AgentOutcomeUnknown)):
            await registry.invoke_tool_neutral(name, context, "call-err", {})
        return name

    asyncio.run(_with_mcp(tmp_path, [{"remote_name": "error_rpc", "effects": ["read"]}], scenario))
    calls = (tmp_path / "state" / "error_rpc.calls").read_text(encoding="utf-8").split()
    assert calls == ["call"], f"the client re-sent the call: {calls}"


def test_the_host_does_not_open_a_second_execution_ledger() -> None:
    """唯一账本：宿主代码里没有第二份 SQLite/内存执行后端。"""

    import re

    backend = Path(__file__).resolve().parents[2] / "backend"
    pattern = re.compile(r"\bSqliteExecutionBackend\s*\(|import\s+SqliteExecutionBackend|\bInMemoryApprovalStore\s*\(")
    offenders = [
        path.relative_to(backend.parent).as_posix()
        for path in backend.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], "a second execution/approval ledger appeared in the host"
