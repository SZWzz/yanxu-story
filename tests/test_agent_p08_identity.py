"""0.6.0 P08 第 1 片：attempt 状态与 operation 身份要说得准，才谈得上恢复。

P01 宿主审计点名的两个「挡 P08」缺陷，这里都先立 RED 再修：

1. **attempt 有第四个状态词 `resolved` 没被声明**（`agent_store.py:1530` 实写，
   `ACTIVE/TERMINAL` 两个集合都没有它，`ALLOWED_ATTEMPT_TRANSITIONS` 全仓没人读，
   「活跃」这个词在库里其实写了两份：Python 集合 + partial index 的字面量）。
   后果是一个可对外的行为 bug：批准之后再取消那个已交接的 attempt 会得到 409。
2. **审批模式下 operation 身份不含参数指纹**（`agent_service.py:1287` 的
   `{session}:{turn}:{tool_call_id}`），而 `tool_call_id` 由 provider 决定 —— 同一回合里
   两笔不同参数、恰好复用同一个 call id 的写会撞成同一 operation，第二笔被幂等短路成第一笔
   的结果。auto/full 模式那条式子带 `args_hash[:16]`，所以两种授权模式对「同一笔写」的定义
   本来就不一样。

计划 §5.1 第 3/4 条要的是「决定绑定参数 hash」+「先重放已确认结果」，这两条都排在它前面。
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from pathlib import Path

import pytest

import backend.agent_store as store_module
import backend.agent_store_schema as schema_module
from backend.agent_service import AgentService
from backend.agent_store import (
    ACTIVE_ATTEMPT_STATUSES,
    ATTEMPT_TERMINAL_STATUSES,
    AgentConflict,
    AgentStore,
)
from backend.agent_tools import (
    AgentToolContext,
    _tool_args_hash,
    build_story_tool_registry,
    operation_identity,
)
from backend.story_state import StoryStateStore

STORE_SOURCE = Path(store_module.__file__).read_text(encoding="utf-8")
# Step 4 (DEV-20261002-016) moved the DDL/migration code out of ``agent_store.py``,
# so the partial-index literal now lives in the schema owner module.
SCHEMA_SOURCE = Path(schema_module.__file__).read_text(encoding="utf-8")


def _durable(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="p08", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker-1")
    return story_store, journal, session, turn, claimed


def _tool_context(tmp_path, journal, session, turn, claimed, store, **overrides):
    values = {
        "project_id": "alpha",
        "session_id": session["id"],
        "turn_id": turn["id"],
        "run_id": claimed["run_id"],
        "attempt_id": claimed["id"],
        "store": store,
        "notes_root": tmp_path,
        "workspace_root": tmp_path,
        "operation_journal": journal,
        "worker_id": "worker-1",
        "lease_token": claimed["lease_token"],
    }
    values.update(overrides)
    return AgentToolContext(**values)


def _suspend_one_call(tmp_path, journal, session, turn, claimed, store, *, content: str, tool_call_id: str = "call-1"):
    """把一笔画成产品里真实的暂停形态：running → waiting_user + 一条 pending interaction。"""
    registry = build_story_tool_registry()
    args = {"path": "a.md", "content": content}
    context = _tool_context(tmp_path, journal, session, turn, claimed, store)
    preview = AgentService._tool_preview(registry, context, "write_file", args, tool_call_id)
    persisted = journal.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=claimed["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "kind": "approval",
                    "tool_name": "write_file",
                    "tool_call_id": tool_call_id,
                    "args": args,
                    "preview": preview,
                }
            ],
        },
        result_history=[],
        worker_id="worker-1",
        lease_token=claimed["lease_token"],
    )
    return registry, context, args, preview, persisted


# --- attempt 状态机 ------------------------------------------------------------


def test_every_status_the_writer_produces_is_declared(tmp_path):
    """库里写得出来的状态词，必须落在某一个已声明集合里。"""
    _story_store, journal, session, turn, claimed = _durable(tmp_path)
    _suspend_one_call(tmp_path, journal, session, turn, claimed, _story_store, content="one")
    journal.resolve_interaction(turn_id=turn["id"], tool_call_id="call-1", decision={"approved": True, "reason": ""})

    assert journal.get_attempt(claimed["id"])["status"] == "resolved"
    declared = (
        ACTIVE_ATTEMPT_STATUSES | ATTEMPT_TERMINAL_STATUSES | store_module.HANDED_OFF_ATTEMPT_STATUSES
    )
    assert "resolved" in declared
    assert "resolved" not in ACTIVE_ATTEMPT_STATUSES, "已交接的 attempt 不占着回合，不能被当成还活着"
    assert "resolved" not in ATTEMPT_TERMINAL_STATUSES, "它不是终态：它派生出了下一个 attempt"


def test_the_python_active_set_matches_the_partial_index():
    """「一回合一个活跃 attempt」由 partial index 的字面量强制，那份字面量必须等于 Python 集合。"""
    ddl = SCHEMA_SOURCE.split("idx_agent_v2_attempts_one_active")[1].split(";")[0]
    listed = set(re.findall(r"'([a-z_]+)'", ddl.split("status IN")[1]))

    assert listed == ACTIVE_ATTEMPT_STATUSES, (
        f"同一份词汇写了两遍就会只改一处：index={sorted(listed)} python={sorted(ACTIVE_ATTEMPT_STATUSES)}"
    )


def test_the_transition_table_is_consulted_not_decoration():
    """死表比没表更糟：它读起来像权威。要么参与判定，要么删掉。"""
    mentions = [line for line in STORE_SOURCE.splitlines() if "assert_attempt_transition(" in line]
    call_sites = [line for line in mentions if not line.strip().startswith("def ")]
    # 三个写路径都要查：交接 resolved、落笔 succeeded、取消。这条是**计数**守卫，
    # 只能挡「摘掉一处调用」（S5 可杀），挡不住「把三处都换成别的写法」——
    # 真正让表参与判定的是下面 `test_the_table_decides_whether_a_run_may_finalize`。
    assert len(call_sites) >= 3, f"写路径没全查表：{[line.strip() for line in call_sites]}"

    store_module.assert_attempt_transition("running", "waiting_user")
    store_module.assert_attempt_transition("waiting_user", "resolved")
    store_module.assert_attempt_transition("running", "outcome_unknown")
    with pytest.raises(AgentConflict, match="不是合法迁移"):
        store_module.assert_attempt_transition("succeeded", "running")
    with pytest.raises(AgentConflict, match="不是合法迁移"):
        store_module.assert_attempt_transition("resolved", "running")
    with pytest.raises(AgentConflict, match="未知 attempt 状态"):
        store_module.assert_attempt_transition("paused_for_billing", "running")


def test_the_table_decides_whether_a_run_may_finalize(tmp_path, monkeypatch):
    """把一条合法边从表里摘掉，落笔必须响 —— 这才叫「表参与判定」。"""
    story_store, journal, session, turn, claimed = _durable(tmp_path)
    monkeypatch.setitem(store_module.ALLOWED_ATTEMPT_TRANSITIONS, "running", {"waiting_user"})

    with pytest.raises(AgentConflict, match="不是合法迁移"):
        journal.finalize_success(
            attempt_id=claimed["id"],
            assistant_text="收尾",
            result_history=[],
            worker_id="worker-1",
            lease_token=claimed["lease_token"],
        )


def test_canceling_a_handed_off_attempt_is_an_idempotent_no_op(tmp_path):
    """真实 bug：作者批准之后（原 attempt 成 `resolved`）再点取消，今天会得到 409。"""
    story_store, journal, session, turn, claimed = _durable(tmp_path)
    _suspend_one_call(tmp_path, journal, session, turn, claimed, story_store, content="one")
    journal.resolve_interaction(turn_id=turn["id"], tool_call_id="call-1", decision={"approved": True, "reason": ""})
    before = journal.get_attempt(claimed["id"])

    result = journal.cancel_attempt(claimed["id"], reason="作者反悔")

    assert result["attempt"]["status"] == "resolved"
    assert result["event"] is None
    assert result.get("requested") is False
    after = journal.get_attempt(claimed["id"])
    assert after["version"] == before["version"], "无操作的取消不该推进版本 —— 它不是第二次决定"


# --- operation 身份 ------------------------------------------------------------


def test_operation_identity_carries_the_args_fingerprint():
    first = operation_identity(session_id="s", turn_id="t", tool_call_id="call-1", args={"path": "a.md", "content": "one"})
    same = operation_identity(session_id="s", turn_id="t", tool_call_id="call-1", args={"path": "a.md", "content": "one"})
    other = operation_identity(session_id="s", turn_id="t", tool_call_id="call-1", args={"path": "a.md", "content": "two"})

    assert first == same
    assert first != other, "provider 会复用 call id；参数不进身份就是两笔不同的写撞成同一笔"
    assert first.split(":")[:3] == ["s", "t", "call-1"]


def test_the_service_preview_and_the_gateway_use_the_same_identity(tmp_path):
    """审计「不符 1」：两种授权模式对「同一笔写」的定义必须一致。"""
    story_store, journal, session, turn, claimed = _durable(tmp_path)
    registry = build_story_tool_registry()
    args = {"path": "a.md", "content": "one"}
    context = _tool_context(tmp_path, journal, session, turn, claimed, story_store)
    preview = AgentService._tool_preview(registry, context, "write_file", args, "call-1")

    assert preview["operation_id"] == operation_identity(
        session_id=context.session_id,
        turn_id=context.turn_id,
        tool_call_id="call-1",
        args=args,
    )
    # 网关 auto/full 那条式子现在是同一个函数，不再是第二份拼法
    assert STORE_SOURCE.count('f"{{tool_context.session_id}:') == 0
    gateway_source = Path("backend/agent_tools.py").read_text(encoding="utf-8")
    assert gateway_source.count("operation_identity(") >= 2, "服务侧与网关侧各一处"


def test_a_reused_provider_call_id_executes_the_second_call_fresh(tmp_path):
    """端到端：同 call id、不同参数的第二笔必须真的动手，而不是被短回成第一笔的结果。"""
    story_store, journal, session, turn, claimed = _durable(tmp_path)
    registry = build_story_tool_registry()
    executed: list[str] = []
    original = registry.get("write_file").handler

    async def spy(ctx, args):
        executed.append(args.content)
        return await original(ctx, args)

    registry._definitions["write_file"] = replace(registry.get("write_file"), handler=spy)
    context = _tool_context(tmp_path, journal, session, turn, claimed, story_store)

    for content in ("one", "two"):
        args = {"path": "a.md", "content": content}
        preview = AgentService._tool_preview(registry, context, "write_file", args, "call-reused")
        bound = replace(
            context,
            approved_interactions={
                "call-reused": {
                    "status": "resolved",
                    "args_hash": _tool_args_hash(args),
                    "preview": preview,
                }
            },
        )
        _run(registry.invoke_tool_neutral("write_file", bound, "call-reused", args))

    assert executed == ["one", "two"]
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "two"
    assert len(journal.list_operations(turn_id=turn["id"])) == 2


def _run(coro):
    return asyncio.run(coro)
