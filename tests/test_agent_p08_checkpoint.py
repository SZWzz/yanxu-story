"""0.6.0 P08 第 2 片：checkpoint 落库 + 「先重放已确认结果」按字面成立。

P01 审计对这一段的判词是：产品把「不重复写」的希望押在一把幂等短路上，而计划 §5.1#4 想要的
「先重放已确认结果，再由同一执行器恢复未完成批次」根本没实现。本片把它做成事实：

* checkpoint 是**版本化**的（`schema_version` + `engine_id`），和 interaction / waiting 投影 /
  持久事件在**同一个事务**里落库（§5.1#2），校验不过就整笔回滚；
* 恢复路径先读 journal 里 `applied` 的结果**重放**，只有没落账的调用才交给网关（P07 那座），
  所以「重启后再恢复一次」不会二次落笔；
* 工具/配置指纹或 engine_id 变了就不恢复 —— 拿旧暂停去跑新工具集是另一种重复写。
"""

from __future__ import annotations

import asyncio
import ast
import json
import sqlite3
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import BaseModel

from backend.agent_core.agent_loop import AgentLoopConfig, run_agent_loop_continue
from backend.agent_core.types import (
    AgentContext,
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_database import delete_agent_project_rows
from backend.agent_runtime.checkpoint import (
    as_record,
    checkpoint_from_pause,
    load_checkpoint,
    plan_resume,
    resume_suspended_turn,
    tools_fingerprint,
)
from backend.agent_runtime.tools import run_gateway_tool
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import AgentToolContext, ToolDefinition, build_story_tool_registry
from backend.agent_tool_outcomes import ToolRejected
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_state import StoryStateStore


class _NoteArgs(BaseModel):
    path: str
    content: str = "x"


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


def _paused_turn(tmp_path, *, calls: list[tuple[str, str]]):
    """造一个真的暂停回合：第一笔已执行并 applied，其余留在未执行队列。

    `calls` 是 `(tool_call_id, path)` 列表 —— id 在前，因为下面全部按 id 断言。
    """
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="p08b", prompt="写两笔")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker-1")
    executed: list[tuple[str, str]] = []

    async def handler(ctx, args):
        executed.append((args.path, ctx.tool_call_id))
        # 真的落一次盘：「同一写入不重复」只有对真副作用才成立，返回个 dict 不算。
        (tmp_path / args.path).write_text(args.content, encoding="utf-8")
        return {"written": args.path, "content": args.content}

    registry = build_story_tool_registry()
    registry.register(
        ToolDefinition(
            name="write_note",
            description="Write one workspace note.",
            args_model=_NoteArgs,
            category="workspace.write",
            access="mutate",
            requires_approval=True,
            handler=handler,
        )
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story_store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
        operation_journal=journal,
        worker_id="worker-1",
        lease_token=claimed["lease_token"],
    )
    tool_calls = [ToolCall(id=call_id, name="write_note", arguments={"path": path}) for call_id, path in calls]
    applied_ids: list[str] = []
    for call in tool_calls[:1]:
        result = _run(
            run_gateway_tool(registry, context, name=call.name, tool_call_id=call.id, args=dict(call.arguments))
        )
        applied_ids.append(call.id)
        assert json.loads(result["content"][0].text)["written"] == dict(call.arguments)["path"]
    checkpoint = checkpoint_from_pause(
        run_id=claimed["run_id"],
        tool_calls=tool_calls,
        executed_tool_call_ids=applied_ids,
        pending_tool_call_ids=[call.id for call in tool_calls[1:]],
        transcript=[
            UserMessage(content="写两笔"),
            AssistantMessage(content=list(tool_calls), stop_reason=StopReason.TOOL_USE),
            ToolResultMessage(
                tool_call_id=tool_calls[0].id,
                tool_name=tool_calls[0].name,
                content=[TextContent(text=json.dumps({"written": dict(tool_calls[0].arguments)["path"], "content": "x"}))],
                details={"kind": "ok"},
            ),
        ],
        registry=registry,
        context=context,
    )
    return {
        "story_store": story_store,
        "journal": journal,
        "session": session,
        "turn": turn,
        "attempt": claimed,
        "registry": registry,
        "context": context,
        "tool_calls": tool_calls,
        "applied_ids": applied_ids,
        "checkpoint": checkpoint,
        "executed": executed,
    }


def _pause_with(world):
    """把上面那笔暂停按产品的形状落库（interaction + 投影 + 事件 + checkpoint 同事务）。"""
    world["journal"].persist_deferred_interaction(
        turn_id=world["turn"]["id"],
        attempt_id=world["attempt"]["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "kind": "approval",
                    "tool_name": call.name,
                    "tool_call_id": call.id,
                    "args": dict(call.arguments),
                    "preview": {"operation_id": f"op-{call.id}"},
                }
                for call in world["tool_calls"][1:]
            ],
        },
        result_history=[],
        checkpoint=as_record(world["checkpoint"]),
        worker_id="worker-1",
        lease_token=world["attempt"]["lease_token"],
    )


def _resumed_context(world, journal):
    """恢复上下文的真实形状：批准 → 生成 resume attempt → 由新 worker 领用它的 lease。

    暂停那一步会把原 attempt 的 lease 释放掉（`persist_deferred_interaction` 里
    `lease_token = NULL`），所以拿旧 attempt 的 token 去续写 operation 是**应该**被拒的 ——
    测试要复刻产品的交接，不是绕过它。
    """
    interaction = journal.list_interactions(world["turn"]["id"])[0]
    resolved = journal.resolve_interaction(
        turn_id=world["turn"]["id"],
        tool_call_id=interaction["tool_call_id"],
        decision={"approved": True, "reason": ""},
    )
    resume = resolved["resume_attempt"]
    claimed = journal.claim_attempt(resume["id"], worker_id="worker-2")
    return replace(
        world["context"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        worker_id="worker-2",
        lease_token=claimed["lease_token"],
        operation_journal=journal,
    )


def _string_list(module_path: str) -> list[str]:
    """从源码里抽那份表名清单：测试读的是**登记的真相**，不是运行的巧合。"""
    for node in ast.walk(ast.parse(Path(module_path).read_text(encoding="utf-8"))):
        if isinstance(node, (ast.Tuple, ast.List)):
            values = [
                str(elt.value) for elt in node.elts if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            ]
            if any(value.startswith("agent_v2") for value in values):
                return values
    return []


# --- 门禁：新表必须被备份与项目删除覆盖 ----------------------------------------


def test_every_mutating_tool_is_journaled(tmp_path):
    """写工具必须进入审批 operation journal，或有等价的持久、幂等候选账本。

    普通 canon mutation 和 typed proposal 走 `requires_approval` journal。`stage_material_change`
    与 `stage_story_changeset` 只创建 pending 候选，不写正典、不需要第二次审批；proposal 自身以
    operation/idempotency key 持久化，分别由候选重放测试验证重放返回同一 proposal。
    章节分段草稿工具也只写入 session-scoped draft ledger；逐段写入与汇总都是精确重放幂等的，
    不触碰正典，最终仍须走 `write_chapter` 的完整预览与审批。
    """
    registry = build_story_tool_registry()
    durable_proposal_stagers = {
        "stage_material_change",
        "stage_story_changeset",
        "stage_chapter_draft_segment",
        "finalize_chapter_draft",
        # PlotService persists the per-turn creation key and each batch operation
        # before returning a candidate. Approval and manuscript writes stay separate.
        "stage_plot_graph",
        "delegate_staged_task",
        "run_chapter_settlement",
        "run_chapter_seam_review",
        "propose_canon_from_settlement",
        "run_blind_reader_review",
    }
    unjournaled = [
        definition.name
        for definition in registry.definitions()
        if definition.access in {"mutate", "propose"}
        and not definition.requires_approval
        and definition.name not in durable_proposal_stagers
    ]

    assert unjournaled == [], f"这些写工具不落 operation 账，恢复时无从重放：{unjournaled}"
    assert {
        definition.name
        for definition in registry.definitions()
        if definition.access in {"mutate", "propose"}
        and not definition.requires_approval
    } == durable_proposal_stagers
    # 只允许分批建图直接进入候选账本。将本工具改成正典写入时不能沿用同名豁免。
    stage = next(item for item in registry.definitions() if item.name == "stage_plot_graph")
    assert stage.access == "propose" and stage.sequential
    assert stage.side_effects == ("candidate_write",) and not stage.auto_commit_on_approval


def test_every_agent_table_is_covered_by_backup_and_project_deletion(tmp_path):
    """计划点名的那条：新增 checkpoint 表/字段后要同步验证备份恢复与项目删除。

    表名从**实际建出来的库**里读，所以以后再加快照表忘了登记，本条会红 ——
    而不是等用户恢复备份时才发现少一张。
    """
    story = StoryStateStore(tmp_path, project_id="alpha")
    AgentStore(story)
    database = story.agent_db_path
    assert database.is_file(), "Agent 夹具没建出独立 Agent 数据库，本条等于没测"

    with sqlite3.connect(database) as connection:
        rows = list(connection.execute("SELECT name, sql FROM sqlite_master WHERE type='table'"))
        tables = {name for name, _sql in rows if name.startswith("agent_v2")}
        global_metadata = {"agent_v2_schema_meta"}
        project_tables = tables - global_metadata
        project_scoped_tables = set()
        for name in project_tables:
            columns = {
                row[1]
                for row in connection.execute(f'PRAGMA table_info("{name}")')
            }
            if "project_id" in columns:
                project_scoped_tables.add(name)
        if global_metadata & tables:
            metadata_columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(agent_v2_schema_meta)")
            }
            assert "project_id" not in metadata_columns
    assert tables, "没读到任何 agent_v2 表"
    artifact = create_story_backup(story, tmp_path, tmp_path / "agent-tables.zip")
    with zipfile.ZipFile(artifact) as archive:
        agent_database = tmp_path / "backed-up-agent.sqlite3"
        agent_database.write_bytes(archive.read("agent.sqlite3"))
    with sqlite3.connect(agent_database) as connection:
        backed_up = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
            if row[0].startswith("agent_v2")
        }
    deleted = set(delete_agent_project_rows(database, "alpha"))

    assert project_tables - backed_up == set(), f"这些表不在备份清单里，恢复后会静默丢：{sorted(project_tables - backed_up)}"
    assert project_scoped_tables - deleted == set(), (
        f"这些项目表没有由 Agent 删除事务清理：{sorted(project_scoped_tables - deleted)}"
    )


# --- checkpoint 落库 ----------------------------------------------------------


def test_checkpoint_round_trips_with_its_version_and_engine(tmp_path):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)

    # 真「重启」的形状：换一个 AgentStore 实例读同一库。
    reopened = load_checkpoint(AgentStore(StoryStateStore(tmp_path, project_id="alpha")), world["turn"]["id"])

    assert reopened is not None
    assert reopened.schema_version >= 1
    assert reopened.engine_id == world["checkpoint"].engine_id
    assert reopened.run_id == world["attempt"]["run_id"]
    assert list(reopened.executed_tool_call_ids) == ["call-1"]
    assert list(reopened.unexecuted_tool_call_ids) == ["call-2"]
    assert reopened.resumable is True


def test_a_restored_vault_is_still_resumable_from_its_checkpoint(tmp_path):
    """计划点名的门禁：新表要过备份恢复。这里不是数清单，是真的换一棵库再恢复一次。

    §8 第 3 条的「旧数据恢复不退化」对 checkpoint 的含义很具体：作者换机/回滚之后，
    那一回合还能被认出来「哪笔已落账、哪笔没有」，而不是从头再写一遍。
    """
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    snapshot = create_story_backup(
        world["story_store"],
        tmp_path,
        tmp_path / "snap.zip",
    )
    restored_root = tmp_path / "restored"
    restore_story_backup(snapshot, restored_root, project_id="alpha")
    restored_journal = AgentStore(StoryStateStore(restored_root, project_id="alpha"))
    turn_id = world["turn"]["id"]

    checkpoint = load_checkpoint(restored_journal, turn_id)
    assert checkpoint is not None
    assert list(checkpoint.executed_tool_call_ids) == ["call-1"]
    assert list(checkpoint.unexecuted_tool_call_ids) == ["call-2"]
    assert [row["status"] for row in restored_journal.list_operations(turn_id=turn_id)] == ["applied"]

    context = _resumed_context(world, restored_journal)
    result = _run(
        resume_suspended_turn(
            journal=restored_journal,
            registry=world["registry"],
            context=context,
            turn_id=turn_id,
        )
    )

    assert [call.id for call in result.executed] == ["call-2"]
    assert world["executed"] == [("a.md", "call-1"), ("b.md", "call-2")], "恢复后的库续跑，不该重放已落账的那笔"


def test_a_rejected_checkpoint_rolls_back_the_entire_pause(tmp_path):
    """§5.1#2：interaction + checkpoint + waiting 投影 + 事件是一个原子事实，不能只落一半。"""
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    before_events = len(world["journal"].list_events(world["session"]["id"]))

    with pytest.raises(Exception, match="engine_id"):
        world["journal"].persist_deferred_interaction(
            turn_id=world["turn"]["id"],
            attempt_id=world["attempt"]["id"],
            pending={
                "kind": "approval",
                "items": [
                    {
                        "kind": "approval",
                        "tool_name": "write_note",
                        "tool_call_id": "call-2",
                        "args": {"path": "b.md"},
                        "preview": {},
                    }
                ],
            },
            result_history=[],
            checkpoint={**as_record(world["checkpoint"]), "engine_id": ""},
            worker_id="worker-1",
            lease_token=world["attempt"]["lease_token"],
        )

    assert world["journal"].list_interactions(world["turn"]["id"]) == []
    assert load_checkpoint(world["journal"], world["turn"]["id"]) is None
    assert len(world["journal"].list_events(world["session"]["id"])) == before_events
    assert world["journal"].get_attempt(world["attempt"]["id"])["status"] == "running", (
        "投影没落成就还是 running —— 半条暂停比没有暂停更难恢复"
    )


# --- 恢复：先重放，再执行未执行的 ---------------------------------------------


def test_resume_replays_the_confirmed_result_instead_of_executing_again(tmp_path):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    _resumed_context(world, journal)

    plan = plan_resume(
        journal,
        load_checkpoint(journal, world["turn"]["id"]),
        turn_id=world["turn"]["id"],
        tools_fingerprint=world["checkpoint"].tools_fingerprint,
    )

    assert [call.id for call in plan.unexecuted] == ["call-2"]
    assert len(plan.replayed_results) == 1
    assert plan.replayed_results[0].tool_call_id == "call-1"
    assert json.loads(plan.replayed_results[0].content[0].text) == {"written": "a.md", "content": "x"}, (
        "重放的是 journal 里那份已确认结果，不是重新拼出来的近似"
    )


def test_resume_executes_only_the_unexecuted_call_after_a_restart(tmp_path):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    context = _resumed_context(world, journal)

    result = _run(
        resume_suspended_turn(
            journal=journal,
            registry=world["registry"],
            context=context,
            turn_id=world["turn"]["id"],
        )
    )

    assert result.complete is True
    assert [call.id for call in result.executed] == ["call-2"]
    # 能走到这一步就说明 `resume_suspended_turn` 现算的工具指纹与暂停时存的那份相等：
    # 换 worker、重开库都不该改变工具集，改了就必须被 plan_resume 拒掉。
    resumed_checkpoint = load_checkpoint(journal, world["turn"]["id"])
    assert resumed_checkpoint.tools_fingerprint == tools_fingerprint(world["registry"], context)
    assert world["executed"] == [("a.md", "call-1"), ("b.md", "call-2")], "已 applied 的那笔不许再动手"
    assert (tmp_path / "b.md").read_text(encoding="utf-8") == "x"


def test_resume_records_a_rejected_approved_call_as_a_tool_result(tmp_path, monkeypatch):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    context = _resumed_context(world, journal)

    async def reject_approved_call(*_args, **_kwargs):
        raise ToolRejected("approval_stale: approved preview integrity changed; reapproval required")

    monkeypatch.setattr("backend.agent_runtime.checkpoint.run_gateway_tool", reject_approved_call)
    result = _run(
        resume_suspended_turn(
            journal=journal,
            registry=world["registry"],
            context=context,
            turn_id=world["turn"]["id"],
        )
    )

    assert result.complete is True
    assert [call.id for call in result.executed] == ["call-2"]
    assert result.results[0]["is_error"] is True
    assert result.results[0]["content"][0].text == (
        "approval_stale: approved preview integrity changed; reapproval required"
    )


def test_resuming_the_same_pause_twice_writes_once(tmp_path):
    """双向幂等：第二次恢复既不能重跑已执行的，也不能把未执行的再写一遍。

    关键在于判定不只看 checkpoint（它记的是「暂停那一刻长什么样」），还以 journal 的
    `applied` 为准 —— 事实优先于快照。
    """
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    context = _resumed_context(world, journal)

    def resume():
        return _run(
            resume_suspended_turn(
                journal=journal,
                registry=world["registry"],
                context=context,
                turn_id=world["turn"]["id"],
            )
        )

    first = resume()
    second = resume()

    assert [call.id for call in first.executed] == ["call-2"]
    assert second.executed == (), "第二次恢复应当全部命中重放，一笔都不重新执行"
    assert world["executed"] == [("a.md", "call-1"), ("b.md", "call-2")]
    assert [row["status"] for row in journal.list_operations(turn_id=world["turn"]["id"])] == [
        "applied",
        "applied",
    ], "两次恢复只留两笔各自的账，不是四笔"
    assert (tmp_path / "b.md").read_text(encoding="utf-8") == "x"


def test_a_tool_that_is_deferred_again_does_not_settle_the_resume_batch(tmp_path, monkeypatch):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    context = _resumed_context(world, journal)

    async def defer_again(*_args, **_kwargs):
        return {
            "content": [TextContent(text="需要刷新审批")],
            "details": {"storyide_suspend": {"kind": "approval", "args": {"path": "b.md"}}},
            "is_error": False,
        }

    monkeypatch.setattr("backend.agent_runtime.checkpoint.run_gateway_tool", defer_again)
    result = _run(
        resume_suspended_turn(
            journal=journal,
            registry=world["registry"],
            context=context,
            turn_id=world["turn"]["id"],
        )
    )

    assert result.complete is False, "再次挂起的工具结果不是终结结果，不能据此请求模型"
    assert result.executed == ()
    assert result.blocked_reasons


def test_resume_refuses_a_checkpoint_it_cannot_match(tmp_path):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    record = journal.load_checkpoint_record(world["turn"]["id"])
    native = record["payload"]["tools_fingerprint"]

    with pytest.raises(AgentConflict, match="engine_id"):
        plan_resume(journal, {**record, "engine_id": "other"}, turn_id=world["turn"]["id"], tools_fingerprint=native)
    with pytest.raises(AgentConflict, match="工具集"):
        plan_resume(journal, record, turn_id=world["turn"]["id"], tools_fingerprint="moved-on")
    with pytest.raises(AgentConflict, match="schema_version"):
        plan_resume(
            journal,
            {**record, "schema_version": 9_999},
            turn_id=world["turn"]["id"],
            tools_fingerprint=native,
        )


def test_resume_refuses_changed_config_instructions_or_knowledge_policy(tmp_path):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    captured = replace(
        world["checkpoint"],
        config_fingerprint="config-v1",
        instructions_fingerprint="instructions-v1",
        policy_fingerprint="policy-v1",
    )
    expected = {
        "turn_id": world["turn"]["id"],
        "tools_fingerprint": captured.tools_fingerprint,
    }

    for key, value, label in (
        ("config_fingerprint", "config-v2", "配置"),
        ("instructions_fingerprint", "instructions-v2", "指令"),
        ("policy_fingerprint", "policy-v2", "知识政策"),
    ):
        with pytest.raises(AgentConflict, match=label):
            plan_resume(
                journal,
                as_record(captured),
                **expected,
                **{key: value},
            )


def test_legacy_resume_may_omit_new_fingerprints_but_must_match_saved_config(tmp_path):
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    _resumed_context(world, journal)
    legacy = replace(
        world["checkpoint"],
        tools_fingerprint="",
        instructions_fingerprint="",
        policy_fingerprint="",
    )

    with pytest.raises(AgentConflict, match="配置"):
        plan_resume(
            journal,
            as_record(replace(legacy, config_fingerprint="config-v1")),
            turn_id=world["turn"]["id"],
            tools_fingerprint="current-tools",
            config_fingerprint="config-v2",
            instructions_fingerprint="current-instructions",
            policy_fingerprint="current-policy",
        )

    compatible = plan_resume(
        journal,
        as_record(replace(legacy, config_fingerprint="")),
        turn_id=world["turn"]["id"],
        tools_fingerprint="current-tools",
        config_fingerprint="current-config",
        instructions_fingerprint="current-instructions",
        policy_fingerprint="current-policy",
    )
    assert [call.id for call in compatible.unexecuted] == ["call-2"]


def test_resume_does_not_continue_from_an_assistant_tail(tmp_path):
    """§5.1#4 的字面要求：配对完成之前低层 continue 必须被拒，配平之后才从工具结果续跑。"""
    world = _paused_turn(tmp_path, calls=[("call-1", "a.md"), ("call-2", "b.md")])
    _pause_with(world)
    journal = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    _resumed_context(world, journal)
    plan = plan_resume(
        journal,
        load_checkpoint(journal, world["turn"]["id"]),
        turn_id=world["turn"]["id"],
        tools_fingerprint=world["checkpoint"].tools_fingerprint,
    )

    async def never(_model, _context, _options):  # 本条只测拒绝形状，不发请求
        raise AssertionError("不该发请求")

    assistant_tail = AgentContext(messages=[*plan.transcript, AssistantMessage(stop_reason=StopReason.TOOL_USE)])
    with pytest.raises(ValueError, match="Cannot continue from message role"):
        _run(run_agent_loop_continue(assistant_tail, AgentLoopConfig(stream_fn=never), None, None))

    paired = AgentContext(messages=[*plan.transcript, *plan.replayed_results])
    assert paired.messages[-1].role == "toolResult", "尾部必须是已配对的工具结果，恢复才从这儿续"
    assert not any(getattr(m, "role", None) == "assistant" and m.stop_reason is StopReason.TOOL_USE
                   and not plan.replayed_results for m in paired.messages)


def test_a_rejected_call_during_resume_becomes_an_error_result_for_the_model(tmp_path):
    """恢复时**在网关时刻**被拒的一笔：要作为错误结果回到模型，而不是把整个回合炸掉。

    和「作者点拒绝」不同：那种拒绝在装配阶段（`assemble_resume_messages`）就结算成终态了。
    这里走的是另一条：装配通过 → 真正执行时网关拒绝（例如批准之后预览过期、租约失效）。
    `resume_suspended_turn` 里的 `except (ToolArgsInvalid, ToolCancelled, ToolRejected)` 就是为它兜底的。
    """

    world = _paused_turn(tmp_path, calls=[("first", "first.md"), ("second", "second.md")])
    _pause_with(world)

    async def reject(_ctx, _args):
        raise ToolRejected("到期了：这一笔不能再写")

    definition = world["registry"].get("write_note")
    # `register` 拒绝重名，所以这里直接替换注册表里的那条定义（只在本用例里生效）。
    world["registry"]._definitions["write_note"] = replace(definition, handler=reject)  # noqa: SLF001

    context = _resumed_context(world, world["journal"])
    outcome = _run(
        resume_suspended_turn(
            journal=world["journal"],
            registry=world["registry"],
            context=context,
            turn_id=world["turn"]["id"],
        )
    )

    assert outcome.complete is True, outcome.blocked_reasons
    assert [call.id for call in outcome.executed] == ["second"]
    assert len(outcome.results) == 1
    assert outcome.results[0]["is_error"] is True
    assert "到期了" in str(outcome.results[0]["content"])
    assert not (tmp_path / "second.md").exists(), "被拒的那一笔不许落盘"
