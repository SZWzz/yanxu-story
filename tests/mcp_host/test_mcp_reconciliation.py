"""YMC05：外部 operation 的证据核对（applied / not_applied / 不足）+ A/B/C 批次。

锁的是计划 §4.3 的对账合同：

* 只有**绑定原 operation** 的只读业务证据能收敛 `outcome_unknown`；
* 证据不足/读取失败/身份不符 → 保持 unknown，绝不升级成成功；
* 证明未应用之后，重做要新 attempt/新批准，旧行保留；
* 同一批里 A 已结算、B 未知、C 未发：B 有证据前 C 一次都不发，收敛后 C 恰好一次；
* 已证明 applied 的旧回执直接复用，不再派发。
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from backend import mcp_grants, mcp_settings
from backend.agent_runtime import mcp_tools
from backend.agent_runtime.mcp_reconciliation import (
    EvidenceReading,
    McpReconciliationError,
    reconcile_external_operation,
)
from backend.agent_runtime.mcp_runtime import McpRuntime
from backend.agent_store import AgentStore
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import (
    AgentOutcomeUnknown,
    AgentToolRegistry,
    operation_identity,
)
from backend.story_state import StoryStateStore
from yanxu_harness.integrations.mcp import local_alias

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp_settle_approval import _approval, _context, _record  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER = str(REPO_ROOT / "tests" / "mcp_host" / "fixtures" / "demo_mcp_server.py")
BUMP = local_alias("demo", "bump")
_COUNTER = local_alias("demo", "read_counter")


def _setup(tmp_path, env_extra=None):
    state = tmp_path / "state"
    state.mkdir()
    _record(tmp_path, env={"DEMO_STATE": str(state), **(env_extra or {})})
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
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
    turn = agent.create_turn(session["id"], request_id="mcp-reconcile", prompt="外部写入")
    return state, agent, grant, session, turn


async def _open(runtime, grant):
    adapter = await runtime.open_adapter(
        "demo",
        authorization_scope="project:alpha",
        bindings=mcp_tools.bindings_from_grant(grant, server_id="demo"),
    )
    return AgentToolRegistry(list(mcp_tools.host_definitions_for_grant(adapter, grant)))


def _counter_reader(runtime):
    """A read-only verification call against the *same* server (business evidence)."""

    async def reader(facts):
        result = await runtime.call_read(
            "demo",
            "read_counter",
            {"key": str(facts.args.get("key") or "")},
            authorization_scope="project:alpha",
        )
        payload = dict((result.result or {}).get("structured_content") or {})
        return EvidenceReading(
            state="applied" if payload.get("present") else "not_applied",
            detail=f"count={payload.get('count')}",
            target=str(payload.get("key") or ""),
            server_id=facts.server_id,
            remote_tool=facts.remote_tool,
            args_hash=facts.args_hash,
            observed=payload,
        )

    return reader


def _operation_id(context, call_id: str, args: dict) -> str:
    return operation_identity(
        session_id=context.session_id,
        turn_id=context.turn_id,
        tool_call_id=call_id,
        args=args,
    )


def test_unknown_write_with_evidence_converges_and_reuses_its_receipt(tmp_path) -> None:
    state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "crash"})

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "crash"}
        approval = _approval(registry, context, BUMP, "call-bump", args)
        approved = replace(context, approved_interactions=approval)

        with pytest.raises(AgentOutcomeUnknown):
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = _operation_id(context, "call-bump", args)
        pending = agent.get_operation(operation_id)
        assert pending["status"] == "outcome_unknown"
        assert pending["preview"]["mcp_binding"]["server_id"] == "demo"

        outcome = await reconcile_external_operation(
            agent, operation_id, reader=_counter_reader(runtime)
        )
        settled = agent.get_operation(operation_id)
        replay = await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        blocked_state = agent.has_unknown_outcome_operation(turn["id"])
        return outcome, settled, replay, blocked_state

    outcome, settled, replay, blocked_state = asyncio.run(_run(scenario, grant, tmp_path))

    assert (state / "crash").read_text(encoding="utf-8") == "1"
    assert outcome["decision"] == "applied"
    assert settled["status"] == "reconciled"
    assert settled["result"]["reconciled_as"] == "applied"
    assert replay["reconciled_from_evidence"] is True
    assert blocked_state is False, "a reconciled operation must stop blocking the turn"
    assert (state / "crash.calls").read_text(encoding="utf-8").split() == ["1"], "the receipt reuse re-dispatched"


def test_evidence_of_absence_converges_to_not_applied_and_allows_one_new_attempt(tmp_path) -> None:
    state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "gone"})

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "gone"}
        approval = _approval(registry, context, BUMP, "call-bump", args)
        approved = replace(context, approved_interactions=approval)
        with pytest.raises(AgentOutcomeUnknown):
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = _operation_id(context, "call-bump", args)
        # The business record is gone: this proves the effect was never applied.
        (state / "gone").unlink()
        outcome = await reconcile_external_operation(
            agent, operation_id, reader=_counter_reader(runtime)
        )
        settled = agent.get_operation(operation_id)
        # The reason for the unknown window is fixed before the retry: the same key must
        # answer now, otherwise the retry would crash again and prove nothing.
        mcp_settings.update_server(
            "demo",
            {"env": {"DEMO_STATE": str(state)}},
            expected_revision=mcp_settings.mcp_settings_revision(),
        )
        # A retry is a *new* admission: new call id, new approval, new operation row.
        fresh = await _open(runtime, grant)
        retry_args = {"key": "gone"}
        retry_approval = _approval(fresh, context, BUMP, "call-bump-2", retry_args)
        result = await fresh.invoke_tool_neutral(
            BUMP, replace(context, approved_interactions=retry_approval), "call-bump-2", retry_args
        )
        return outcome, settled, result

    outcome, settled, result = asyncio.run(_run(scenario, grant, tmp_path))

    assert outcome["decision"] == "not_applied"
    assert settled["status"] == "reconciled"
    assert settled["result"]["reconciled_as"] == "not_applied"
    assert (state / "gone").read_text(encoding="utf-8") == "1", "the retry did not run exactly once"
    assert "bumped" in str(result)


def test_evidence_that_names_another_operation_stays_unknown(tmp_path) -> None:
    _state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "crash"})

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "crash"}
        approved = replace(
            context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
        )
        with pytest.raises(AgentOutcomeUnknown):
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = _operation_id(context, "call-bump", args)

        async def wrong_operation(_facts):
            return EvidenceReading(state="applied", args_hash="sha256:another-call")

        outcome = await reconcile_external_operation(agent, operation_id, reader=wrong_operation)
        return outcome, agent.get_operation(operation_id)

    outcome, row = asyncio.run(_run(scenario, grant, tmp_path))
    assert outcome["decision"] == "insufficient"
    assert "does not identify" in outcome["detail"]
    assert row["status"] == "outcome_unknown", "a mismatched evidence must not settle anything"


def test_a_reader_without_a_terminal_reading_keeps_the_operation_unknown(tmp_path) -> None:
    _state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "crash"})

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "crash"}
        approved = replace(
            context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
        )
        with pytest.raises(AgentOutcomeUnknown):
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = _operation_id(context, "call-bump", args)

        async def unsure(_facts):
            return EvidenceReading(state="unknown", detail="the record was unreadable")

        outcome = await reconcile_external_operation(agent, operation_id, reader=unsure)
        return outcome, agent.get_operation(operation_id)

    outcome, row = asyncio.run(_run(scenario, grant, tmp_path))
    assert outcome["decision"] == "insufficient"
    assert row["status"] == "outcome_unknown"


def test_a_reader_failure_is_an_error_not_a_verdict(tmp_path) -> None:
    _state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "crash"})

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])
        args = {"key": "crash"}
        approved = replace(
            context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
        )
        with pytest.raises(AgentOutcomeUnknown):
            await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
        operation_id = _operation_id(context, "call-bump", args)

        async def broken(_facts):
            raise RuntimeError("the verification tool is down")

        with pytest.raises(McpReconciliationError):
            await reconcile_external_operation(agent, operation_id, reader=broken)
        return agent.get_operation(operation_id)

    row = asyncio.run(_run(scenario, grant, tmp_path))
    assert row["status"] == "outcome_unknown"


def test_a_local_operation_cannot_be_reconciled_as_external(tmp_path) -> None:
    _state, agent, _grant, session, turn = _setup(tmp_path)
    agent.create_operation(
        operation_id="local-op",
        turn_id=turn["id"],
        attempt_id=turn["current_attempt_id"],
        tool_call_id="call-x",
        tool_name="write_note",
        args_hash="sha256:x",
        status="outcome_unknown",
        preview={"tool_name": "write_note"},
    )

    async def reader(_facts):  # pragma: no cover - refused before the reader runs
        raise AssertionError("a local operation must not reach the evidence reader")

    with pytest.raises(McpReconciliationError):
        asyncio.run(reconcile_external_operation(agent, "local-op", reader=reader))


def test_a_settled_b_unknown_c_unsent_batch_recovers_in_order(tmp_path) -> None:
    """A 已结算 / B 未知 / C 未发：B 有证据前 C 零次，收敛后 C 恰好一次。"""

    state, agent, grant, session, turn = _setup(tmp_path, {"DEMO_CRASH_KEY": "b"})

    async def scenario(runtime):
        registry = await _open(runtime, grant)
        context = _context(agent, session, turn, mode="auto", selected=[BUMP])

        async def run_one(call_id: str, key: str):
            args = {"key": key}
            approved = replace(
                context,
                approved_interactions=_approval(registry, context, BUMP, call_id, args),
            )
            return await registry.invoke_tool_neutral(BUMP, approved, call_id, args)

        # A — settled.
        await run_one("call-a", "a")
        # B — the server writes and exits without answering.
        with pytest.raises(AgentOutcomeUnknown):
            await run_one("call-b", "b")
        b_operation = _operation_id(context, "call-b", {"key": "b"})
        # C — must not be dispatched while B is unknown (and the remote is dead anyway).
        with pytest.raises(ToolRejected) as blocked:
            await run_one("call-c", "c")
        c_absent_before = not (state / "c").exists()

        outcome = await reconcile_external_operation(
            agent, b_operation, reader=_counter_reader(runtime)
        )
        # A fresh deployment (new connection + catalog) after the reconciliation.
        fresh = await _open(runtime, grant)
        c_args = {"key": "c"}
        c_approval = _approval(fresh, context, BUMP, "call-c", c_args)
        c_result = await fresh.invoke_tool_neutral(
            BUMP, replace(context, approved_interactions=c_approval), "call-c", c_args
        )
        rows = agent.list_operations(turn_id=turn["id"])
        return outcome, blocked.value, c_result, rows, c_absent_before

    outcome, blocked, c_result, rows, c_absent_before = asyncio.run(_run(scenario, grant, tmp_path))

    assert "outcome_unknown" in str(blocked)
    assert c_absent_before, "C was dispatched before B had evidence"
    assert outcome["decision"] == "applied"
    assert "bumped" in str(c_result)
    assert (state / "a").read_text(encoding="utf-8") == "1"
    assert (state / "b").read_text(encoding="utf-8") == "1"
    assert (state / "c").read_text(encoding="utf-8") == "1"
    statuses = {row["tool_name"]: row["status"] for row in rows}
    assert statuses[BUMP] in {"applied", "reconciled"}
    assert {row["status"] for row in rows} <= {"applied", "reconciled"}


async def _run(function, grant, tmp_path):
    runtime = McpRuntime()
    try:
        return await function(runtime)
    finally:
        await runtime.close()


def test_the_service_reconciles_an_external_unknown_with_configured_evidence(tmp_path) -> None:
    """产品入口：作者点「核对」→ 服务端用 grant 里声明的只读工具取证据 → 账本收敛。

    这一条走 `AgentService.reconcile_operation`（HTTP 路由背后那一层），不是直接调库函数：
    审计打回的原因正是"resolver 只存在于单元测试里"。
    """

    from backend import mcp_secrets
    from backend.agent_service import AgentService
    from child_process import child_interpreter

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
            "env": {"DEMO_STATE": str(state), "DEMO_CRASH_KEY": "crash"},
        }
    )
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
            {
                "remote_name": "bump",
                "effects": ["write"],
                "execution_mode": "sequential",
                "verification": {
                    "remote_name": "read_counter",
                    "arguments": {"key": "$key"},
                    "applied_when": {"field": "count", "at_least": 1},
                },
            },
            {"remote_name": "read_counter", "effects": ["read"]},
        ],
    )
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="svc-reconcile", prompt="外部写入")
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        registry_factory=lambda: AgentToolRegistry([]),
        mcp_runtime=runtime,
    )

    async def scenario(runtime):
        try:
            registry = await _open(runtime, grant)
            context = _context(agent, session, turn, mode="auto", selected=[BUMP])
            args = {"key": "crash"}
            approved = replace(
                context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
            )
            with pytest.raises(AgentOutcomeUnknown):
                await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
            operation_id = _operation_id(context, "call-bump", args)
            assert agent.get_operation(operation_id)["status"] == "outcome_unknown"
            # The product entry point: no author decision, the evidence decides.
            result = await service.reconcile_operation(
                "alpha", session["id"], turn["id"], operation_id, decision=None
            )
            row = agent.get_operation(operation_id)
            return result, row, operation_id
        finally:
            await runtime.close()

    result, row, operation_id = asyncio.run(_run(scenario, grant, tmp_path))

    assert result["reconciliation"]["decision"] == "applied"
    assert result["reconciliation"]["evidence"]["source"] == "mcp_read_only_verification"
    assert result["operation"]["status"] == "reconciled"
    assert row["status"] == "reconciled"
    assert row["result"]["reconciled_as"] == "applied"
    assert (state / "crash").read_text(encoding="utf-8") == "1"


def test_the_service_refuses_a_click_when_no_evidence_recipe_exists(tmp_path) -> None:
    """没有核对配方就没有按钮可点：服务端明确拒绝，账本保持 unknown。"""

    from backend.agent_service import AgentService
    from child_process import child_interpreter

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
            "env": {"DEMO_STATE": str(state), "DEMO_CRASH_KEY": "crash"},
        }
    )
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
        bindings=[{"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"}],
    )
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="svc-no-recipe", prompt="外部写入")
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        registry_factory=lambda: AgentToolRegistry([]),
        mcp_runtime=runtime,
    )

    async def scenario(runtime):
        try:
            registry = await _open(runtime, grant)
            context = _context(agent, session, turn, mode="auto", selected=[BUMP])
            args = {"key": "crash"}
            approved = replace(
                context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
            )
            with pytest.raises(AgentOutcomeUnknown):
                await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
            operation_id = _operation_id(context, "call-bump", args)
            from backend.agent_store import AgentConflict

            with pytest.raises(AgentConflict) as refusal:
                await service.reconcile_operation(
                    "alpha", session["id"], turn["id"], operation_id, decision="applied"
                )
            return refusal.value, agent.get_operation(operation_id)
        finally:
            await runtime.close()

    error, row = asyncio.run(_run(scenario, grant, tmp_path))
    assert "no configured verification evidence" in str(error)
    assert row["status"] == "outcome_unknown", "a click without evidence must not settle anything"


def test_insufficient_evidence_keeps_the_operation_unknown_through_the_service(tmp_path) -> None:
    """核对调用本身失败（工具不在/服务挂掉）→ 保持 unknown，并给出 insufficient_evidence。"""

    from backend.agent_service import AgentService
    from child_process import child_interpreter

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
            "env": {"DEMO_STATE": str(state), "DEMO_CRASH_KEY": "crash"},
        }
    )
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
            {
                "remote_name": "bump",
                "effects": ["write"],
                "execution_mode": "sequential",
                "verification": {
                    "remote_name": "read_counter",
                    "arguments": {"key": "$key"},
                    "applied_when": {"field": "count", "at_least": 1},
                },
            }
        ],
    )
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="svc-insufficient", prompt="外部写入")
    runtime = McpRuntime()
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes,
        registry_factory=lambda: AgentToolRegistry([]),
        mcp_runtime=runtime,
    )

    async def scenario(runtime):
        try:
            registry = await _open(runtime, grant)
            context = _context(agent, session, turn, mode="auto", selected=[BUMP])
            args = {"key": "crash"}
            approved = replace(
                context, approved_interactions=_approval(registry, context, BUMP, "call-bump", args)
            )
            with pytest.raises(AgentOutcomeUnknown):
                await registry.invoke_tool_neutral(BUMP, approved, "call-bump", args)
            operation_id = _operation_id(context, "call-bump", args)
            # Break the resolver's target: remove the grant binding used for reading.
            mcp_grants.put_project_grant(
                store,
                "alpha",
                "demo",
                expected_revision=1,
                enabled=True,
                bindings=grant.bindings[0:1],
            )
            from backend.agent_store import AgentConflict

            with pytest.raises(AgentConflict) as refusal:
                await service.reconcile_operation(
                    "alpha", session["id"], turn["id"], operation_id, decision=None
                )
            return refusal.value, agent.get_operation(operation_id)
        finally:
            await runtime.close()

    error, row = asyncio.run(_run(scenario, grant, tmp_path))
    assert "insufficient_evidence" in str(error) or "no configured verification evidence" in str(error)
    assert row["status"] == "outcome_unknown"


def test_the_reconcile_route_accepts_an_evidence_driven_request(monkeypatch) -> None:
    """HTTP 契约：外部操作的核对请求可以不带作者判定（decision=null）。

    路由要原样把 `None` 交给服务层 —— 前端「核对服务端证据」按钮发出去的就是这个形状；
    本地工具仍然要求 applied/not_applied。
    """

    from backend.http.routers import agent as agent_router

    seen: list[dict[str, Any]] = []

    class _Stub:
        async def reconcile_operation(self, project_id, session_id, turn_id, operation_id, *, decision):
            seen.append(
                {
                    "project_id": project_id,
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "operation_id": operation_id,
                    "decision": decision,
                }
            )
            return {"operation": {"operation_id": operation_id}, "turn": {"id": turn_id}}

    monkeypatch.setattr(agent_router, "_agent_project_id", lambda value: value or "alpha")
    monkeypatch.setattr(agent_router, "get_story_agent_service", lambda: _Stub())

    result = asyncio.run(
        agent_router.reconcile_agent_operation(
            "s1", "t1", "op-ext", {"decision": None}, project_id="alpha"
        )
    )

    assert result["operation"]["operation_id"] == "op-ext"
    assert seen == [
        {
            "project_id": "alpha",
            "session_id": "s1",
            "turn_id": "t1",
            "operation_id": "op-ext",
            "decision": None,
        }
    ]


def test_the_reconcile_route_still_forwards_a_local_verdict(monkeypatch) -> None:
    from backend.http.routers import agent as agent_router

    seen: list[str | None] = []

    class _Stub:
        async def reconcile_operation(self, project_id, session_id, turn_id, operation_id, *, decision):
            seen.append(decision)
            return {"operation": {"operation_id": operation_id}, "turn": {"id": turn_id}}

    monkeypatch.setattr(agent_router, "_agent_project_id", lambda value: value or "alpha")
    monkeypatch.setattr(agent_router, "get_story_agent_service", lambda: _Stub())

    asyncio.run(
        agent_router.reconcile_agent_operation(
            "s1", "t1", "op-local", {"decision": "applied"}, project_id="alpha"
        )
    )

    assert seen == ["applied"]


def test_the_recipe_call_must_be_about_the_same_business_object(tmp_path) -> None:
    """核对答案里的对象必须与原调用一致；不一致 = 证据不足，账本保持未知。

    这一条补的是审计指出的"假绑定"：`verification_reader` 不再把 operation 的身份字段
    回填成自己的（那样 `identity_mismatch` 永远不触发），而是用对象交叉比对来证明"这一笔"。
    """

    from backend.agent_runtime.mcp_reconciliation import (
        ExternalOperationFacts,
        McpReconciliationError,
        verification_reader,
    )
    from backend.agent_runtime.mcp_runtime import McpRuntime as _Runtime

    class _FakeResult:
        state = type("S", (), {"value": "succeeded"})()
        result = {"structured_content": {"key": "another-object", "count": 5}}

    class _FakeRuntime:
        async def call_read(self, server_id, remote_name, arguments, *, authorization_scope):
            assert server_id == "demo"
            assert arguments == {"key": "crash"}
            return _FakeResult()

    reader = verification_reader(
        _FakeRuntime(),
        server_id="demo",
        authorization_scope="project:alpha",
        spec={
            "remote_name": "read_counter",
            "arguments": {"key": {"from_argument": "key"}},
            "applied_when": {"field": "count", "at_least": 1},
        },
    )
    facts = ExternalOperationFacts(
        operation_id="op-1",
        tool_name="mcp.demo.bump.x",
        server_id="demo",
        remote_tool="bump",
        alias="mcp.demo.bump.x",
        tool_version="sha256:v",
        args_hash="sha256:a",
        args={"key": "crash"},
        target="bump",
        config_revision="1.0",
        authorization_scope="project:alpha",
        policy_revision="1",
        transport="stdio",
        protocol="2025-11-25",
    )

    with pytest.raises(McpReconciliationError) as refusal:
        asyncio.run(reader(facts))

    assert "different object" in str(refusal.value)
