"""0.6.0 P07：StoryIDE 工具网关对 Python core 的那一半。

计划 §8 第 2/3 条在这一层交汇：core 侧要能跑多轮工具任务，而授权判定、args 指纹与
preview 冻结、operation 幂等、lease/unknown 结算**不能重写第二遍**。所以本文件里最重的
一条不是功能用例，而是 `test_the_gateway_body_exists_once` —— 它把「只有一份」变成断言。

结果形状按上游 `agent-loop.ts:767` 的口径：抛异常即失败，模型只看见宿主给的域消息
（`story_state_error: ...`），看不见 Python 类名；挂起不是失败，走 `details` 通道并让
整批 `terminate`。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

import pytest
from pydantic import BaseModel

from backend.agent_core.agent_loop import AgentLoopConfig, run_agent_loop
from backend.agent_core.types import AgentContext, StopReason, TextContent, ToolResultMessage
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolCancelled, ToolDeferred, ToolRejected
from backend.agent_runtime.tools import SUSPEND_KEY, core_tools, run_gateway_tool, stop_for_suspension
from backend.agent_store import AgentStore
from backend.agent_tools import (
    AgentToolContext,
    AgentToolRegistry,
    ApplyPatchArgs,
    ToolDefinition,
    WriteFileArgs,
    _apply_patch,
    _tool_args_hash,
    build_story_tool_registry,
    _write_file,
)
from backend.story_state import StoryStateStore

# core 的脚本流助手住在隔壁目录（两处都没有 __init__.py，pytest 只把自己那条路进 sys.path）。
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import RecordingSink, ScriptedStream, assistant, run, tool_call, user  # noqa: E402


class _EchoArgs(BaseModel):
    value: str = "ok"


class _WriteArgs(BaseModel):
    path: str
    content: str
    expected_hash: str | None = None


class _CountedSchemaArgs(BaseModel):
    value: str
    schema_calls: ClassVar[int] = 0

    @classmethod
    def model_json_schema(cls, *args, **kwargs):
        cls.schema_calls += 1
        return super().model_json_schema(*args, **kwargs)


def _context(tmp_path: Path, **overrides: Any) -> AgentToolContext:
    store = StoryStateStore(tmp_path, project_id="alpha")
    values: dict[str, Any] = {
        "project_id": "alpha",
        "session_id": "session-1",
        "turn_id": "turn-1",
        "run_id": "run-1",
        "attempt_id": "attempt-1",
        "store": store,
        "notes_root": tmp_path,
        "workspace_root": tmp_path,
    }
    values.update(overrides)
    return AgentToolContext(**values)


def test_approved_agent_file_write_uses_the_document_operation_journal(tmp_path):
    from backend.document_service import DocumentService

    context = _context(tmp_path, operation_id="agent-write-operation-1")
    args = WriteFileArgs(path="drafts/scene.md", content="第一稿")

    result = run(_write_file(context, args))

    service = DocumentService(context.store, context.notes_root)
    operation = service.operation_status("agent-write-operation-1")
    assert operation is not None, "Agent write_file must use DocumentService's operation journal"
    assert operation["status"] == "applied"
    assert (tmp_path / "drafts/scene.md").read_text(encoding="utf-8") == "第一稿"
    recorded_result = service.documents.operation_result("agent-write-operation-1")
    assert result["after_hash"] == recorded_result["content_fingerprint"]


def test_agent_file_write_targets_the_workspace_root_when_it_differs_from_notes_root(tmp_path):
    notes_root = tmp_path / "notes"
    workspace_root = tmp_path / "workspace"
    notes_root.mkdir()
    workspace_root.mkdir()
    context = _context(
        tmp_path,
        notes_root=notes_root,
        workspace_root=workspace_root,
        operation_id="agent-write-split-roots-1",
    )

    result = run(_write_file(context, WriteFileArgs(path="draft.md", content="工作区草稿")))

    assert result["path"] == "draft.md"
    assert (workspace_root / "draft.md").read_text(encoding="utf-8") == "工作区草稿"
    assert not (notes_root / "draft.md").exists()


def test_agent_file_write_retry_returns_the_journaled_create_without_rewriting(tmp_path):
    context = _context(tmp_path, operation_id="agent-write-retry-1")
    args = WriteFileArgs(path="drafts/scene.md", content="第一稿")

    first = run(_write_file(context, args))
    path = tmp_path / "drafts/scene.md"
    bytes_after_first = path.read_bytes()
    replay = run(_write_file(context, args))

    assert replay["after_hash"] == first["after_hash"]
    assert path.read_bytes() == bytes_after_first


def test_agent_file_append_retry_does_not_append_the_content_twice(tmp_path):
    context = _context(tmp_path, operation_id="agent-append-retry-1")
    path = tmp_path / "drafts/scene.md"
    path.parent.mkdir()
    path.write_text("第一段\n", encoding="utf-8", newline="")
    expected_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    args = WriteFileArgs(
        path="drafts/scene.md",
        content="第二段\n",
        mode="append",
        expected_hash=expected_hash,
    )

    first = run(_write_file(context, args))
    bytes_after_first = path.read_bytes()
    mtime_after_first = path.stat().st_mtime_ns
    replay = run(_write_file(context, args))

    assert path.read_bytes() == bytes_after_first == "第一段\n第二段\n".encode("utf-8")
    assert path.stat().st_mtime_ns == mtime_after_first
    assert replay["after_hash"] == first["after_hash"]


def test_agent_apply_patch_uses_document_journal_and_replays_without_rewriting(tmp_path):
    from backend.document_service import DocumentService

    context = _context(tmp_path, operation_id="agent-patch-operation-1")
    path = tmp_path / "drafts/scene.md"
    path.parent.mkdir()
    path.write_text("第一稿\n", encoding="utf-8", newline="")
    expected_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    args = ApplyPatchArgs(
        path="drafts/scene.md",
        find="第一稿",
        replace="第二稿",
        expected_hash=expected_hash,
    )

    first = run(_apply_patch(context, args))
    bytes_after_first = path.read_bytes()
    mtime_after_first = path.stat().st_mtime_ns
    replay = run(_apply_patch(context, args))

    operation = DocumentService(context.store, context.notes_root).operation_status(
        "agent-patch-operation-1"
    )
    assert operation is not None and operation["status"] == "applied"
    assert replay["after_hash"] == first["after_hash"]
    assert path.read_bytes() == bytes_after_first
    assert path.stat().st_mtime_ns == mtime_after_first


def _echo_registry(handler: Any) -> AgentToolRegistry:
    return AgentToolRegistry(
        [
            ToolDefinition(
                name="echo",
                description="Echo one value back.",
                args_model=_EchoArgs,
                category="story.read",
                access="read",
                handler=handler,
            )
        ]
    )


# --- 「只有一份网关」的结构守卫 ------------------------------------------------


def test_the_gateway_body_exists_once(tmp_path):
    """闭包只做适配，网关体在 `_invoke_definition` 里；把 body 复制回去就是本条该红的时候。

    只挡「整段搬走/抄第二份」这一种腐坏。往委托**前面**加一条捷径是挡不住的（G1 变异证明
    了这点），那种情况由 `test_both_gateway_faces_refuse_an_unapproved_call_identically` 从行为上挡。
    """
    source = (Path(__file__).resolve().parents[2] / "backend" / "agent_tools.py").read_text(encoding="utf-8")
    # 网关体的文本范围：从 `_invoke_definition` 到下一个方法声明之间，`visible_definitions` 不在内。
    gateway_body = source.split("    async def _invoke_definition(", 1)[1].split("    def visible_definitions(", 1)[0]

    assert source.count("journal.create_operation(") == 1
    assert source.count("async def _invoke_definition(") == 1
    # 授权判定在网关体里只有一处（`stale` 结算在两处 except 里是上游那对重复守卫，不是第二份网关）
    assert gateway_body.count("decide_tool_authorization(") == 1
    assert "await self._invoke_definition(" in source


def test_core_tool_schemas_are_cached_without_sharing_mutable_projection_dicts(tmp_path):
    _CountedSchemaArgs.schema_calls = 0
    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="echo",
                description="Echo one value back.",
                args_model=_CountedSchemaArgs,
                category="story.read",
                access="read",
                handler=lambda _context, _args: {"ok": True},
            )
        ]
    )
    context = _context(tmp_path)

    first = next(item for item in core_tools(registry, context) if item.name == "echo")
    first.parameters["properties"]["value"]["x-test-mutation"] = True
    second = next(item for item in core_tools(registry, context) if item.name == "echo")

    assert _CountedSchemaArgs.schema_calls == 1, "每回合不应重新构造同一参数 schema"
    assert "x-test-mutation" not in second.parameters["properties"]["value"], (
        "某回合修改投影不能污染后续模型请求"
    )


def test_both_gateway_faces_refuse_an_unapproved_call_identically(tmp_path):
    """两个宿主入口 —— 注册表的中立入口与 core 的 `ToolSpec` 投影 —— 必须给同一个事实、同一句话。

    这是「只有一座网关」的行为证明：谁在投影里加一条「先试试直接调 handler」的捷径，core 这侧
    会真的动手写而注册表那侧仍然拒。计数式守卫看不见这种腐坏（G1）。
    """
    written: list[str] = []

    async def mutate(_ctx, args):
        written.append(args.path)
        return {"written": args.path}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="write_file",
                description="Write one workspace file.",
                args_model=_WriteArgs,
                category="workspace.write",
                access="mutate",
                requires_approval=True,
                handler=mutate,
            )
        ]
    )
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="parity", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    context = replace(
        _context(tmp_path, store=story_store),
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        operation_journal=journal,
        authorization_mode="ask",
    )
    raw_args = {"path": "a.md", "content": "x"}

    assert "write_file" in {definition.name for definition in registry.visible_definitions(context)}
    with pytest.raises(ToolRejected) as registry_face:
        run(registry.invoke_tool_neutral("write_file", context, "call-registry", raw_args))
    spec = next(item for item in core_tools(registry, context) if item.name == "write_file")
    with pytest.raises(ToolRejected) as core_face:
        run(spec.execute("call-core", raw_args, None, lambda _p: None))

    assert registry_face.value.message == core_face.value.message
    assert written == []
    assert journal.list_operations(turn_id=turn["id"]) == []


def test_a_non_neutral_handler_exception_is_settled_as_a_rejection(tmp_path):
    """网关对外只承认中立类型：处理器抛出别的类型时，它必须被兜成一次 `ToolRejected`。

    P10 之前这条测的是「框架异常 → 中立类型」的翻译点；翻译点没了之后，剩下的契约更硬：
    任何意外异常都不许原样漏到宿主面，模型看见的是宿主拼的域消息（`_tool_failure_message`）。
    """

    async def boom(_ctx, _args):
        raise RuntimeError("story_state_error: 章节不存在")

    registry = _echo_registry(boom)
    with pytest.raises(ToolRejected) as caught:
        run(registry.invoke_tool_neutral("echo", _context(tmp_path), "call-1", {"value": "x"}))
    assert caught.value.kind == "rejected"
    assert caught.value.message == "story_state_error: 章节不存在"


def test_the_neutral_types_are_the_hosts_own_vocabulary(tmp_path):
    """四种中立结果是宿主自己的类型：既不是框架异常，也不许被网关压成同一种「拒绝」。

    模块归属要指向**权威源码**：这四种类型已经随工具四层迁到独立包，旧路径
    `backend.agent_tool_outcomes` 只是把同名模块对象注册回 `sys.modules` 的别名。对着别名断言
    `__module__` 等于旧路径，等于要求实现留在一份已经搬走的位置。
    """
    registry = _echo_registry(lambda _ctx, _args: {"ok": True})
    context = _context(tmp_path)

    import backend.agent_tool_outcomes as legacy_module
    import yanxu_harness.tools.outcomes as harness_module

    assert legacy_module is harness_module, "旧路径必须与权威实现是同一个模块对象"

    for raised, expected in ((ToolRejected("nope"), ToolRejected), (ToolArgsInvalid("bad"), ToolArgsInvalid)):

        async def handler(_ctx, _args, _exc=raised):
            raise _exc

        reg = _echo_registry(handler)
        with pytest.raises(expected) as caught:
            run(reg.invoke_tool_neutral("echo", context, "call-1", {"value": "x"}))
        assert type(caught.value) is expected
        assert type(caught.value).__module__ == "yanxu_harness.tools.outcomes"
        assert caught.value.kind == expected.kind


def test_a_deferred_call_keeps_its_metadata(tmp_path):
    async def ask(_ctx, _args):
        raise ToolDeferred(metadata={"question": "往哪走？", "options": ["A", "B"]})

    registry = _echo_registry(ask)
    with pytest.raises(ToolDeferred) as caught:
        run(registry.invoke_tool_neutral("echo", _context(tmp_path), "call-1", {"value": "x"}))
    assert caught.value.kind == "deferred"
    assert caught.value.metadata == {"question": "往哪走？", "options": ["A", "B"]}


def test_a_cancelled_run_is_not_reported_as_a_failure(tmp_path):
    async def cancel(_ctx, _args):
        raise ToolCancelled("cancelled")

    registry = _echo_registry(cancel)
    with pytest.raises(ToolCancelled) as caught:
        run(registry.invoke_tool_neutral("echo", _context(tmp_path), "call-1", {"value": "x"}))
    assert caught.value.kind == "cancelled"
    assert not isinstance(caught.value, ToolRejected), "取消与失败在宿主侧是两种事实，不能压成一个"


# --- core 侧的 ToolSpec 投影 ---------------------------------------------------


def test_core_tools_cover_exactly_the_model_visible_set(tmp_path):
    registry = build_story_tool_registry()
    context = _context(tmp_path, authorization_mode="ask")
    full = _context(tmp_path, authorization_mode="full")

    assert {spec.name for spec in core_tools(registry, context)} == {
        definition.name for definition in registry.visible_definitions(context)
    }
    # run_bash 只在 full 下露出来：这条规则不能只在某一座网关的一侧成立
    assert "run_bash" not in {spec.name for spec in core_tools(registry, context)}
    assert "run_bash" in {spec.name for spec in core_tools(registry, full)}


def test_a_spec_carries_the_registered_schema_and_declaration_fields(tmp_path):
    registry = build_story_tool_registry()
    spec = next(item for item in core_tools(registry, _context(tmp_path)) if item.name == "read_chapter")

    assert spec.parameters == registry.get("read_chapter").args_model.model_json_schema()
    assert spec.description == registry.get("read_chapter").description
    assert spec.execute is not None
    assert spec.replay == "never", "未知结果不得重放：outcome_unknown 是宿主事实，不是重试提示"


def test_the_sequential_flag_reaches_the_core_batch_decision(tmp_path):
    registry = build_story_tool_registry()
    specs = {spec.name: spec for spec in core_tools(registry, _context(tmp_path))}

    assert specs["get_current_context"].execution_mode == "sequential"
    assert specs["read_chapter"].execution_mode is None


def test_a_pause_capable_tool_is_sequential_even_if_its_registration_forgot_the_flag(tmp_path):
    """§5.1#5：会停下来等作者的工具必须串行，不管注册的人有没有想起来标 `sequential`。

    并行批次里一笔待批的写会和后面的读同时开跑，checkpoint 就说不清哪几笔已经落了。
    这是结构规则：交给每个工具作者自觉，下一次注册新工具时就会失效 —— 所以由宿主投影
    按 `requires_approval` 兜住，而不是等声明。不暂停的只读工具不必被拖成串行。
    """
    async def read(_ctx: AgentToolContext, args: _EchoArgs) -> dict:
        return {"value": args.value}

    async def write(_ctx: AgentToolContext, args: _WriteArgs) -> dict:
        return {"written": args.path}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="plain_read", description="read", args_model=_EchoArgs,
                category="story.read", access="read", handler=read,
            ),
            ToolDefinition(
                name="plain_write", description="write", args_model=_WriteArgs,
                category="story.propose", access="mutate", requires_approval=True, handler=write,
            ),
        ]
    )
    specs = {spec.name: spec for spec in core_tools(registry, _context(tmp_path))}

    assert specs["plain_write"].execution_mode == "sequential", "能挂起的批次并行跑，checkpoint 就不完整"
    assert specs["plain_read"].execution_mode is None


# --- 执行：成功 / 失败 / 挂起 --------------------------------------------------


def test_execute_returns_the_gateway_result_as_a_core_tool_result(tmp_path):
    registry = _echo_registry(lambda _ctx, args: {"echoed": args.value})
    spec = core_tools(registry, _context(tmp_path))[0]

    result = run(spec.execute("call-1", {"value": "hi"}, None, lambda _p: None))

    assert json.loads(result["content"][0].text) == {"echoed": "hi"}
    assert result["details"]["kind"] == "ok"
    assert result["terminate"] is None


def test_an_unapproved_mutation_is_refused_without_touching_the_workspace(tmp_path):
    """生产形态：service 一定带 journal（`agent_service.py:1549`），审批守卫因此总在。

    顺带记下审计要点：网关的审批绑定检查嵌在 `journal is not None` 里，所以
    `operation_journal=None` 的上下文会绕过审批直接跑 handler —— 旧引擎同样如此，
    不是 P07 引入的。core 路径接入时不许出现没有 journal 的上下文。
    """
    written: list[str] = []

    async def mutate(_ctx, args):
        written.append(args.path)
        return {"written": args.path}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="write_file",
                description="Write one workspace file.",
                args_model=_WriteArgs,
                category="workspace.write",
                access="mutate",
                requires_approval=True,
                handler=mutate,
            )
        ]
    )
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="no-approval", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    context = replace(
        _context(tmp_path),
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story_store,
        operation_journal=journal,
        authorization_mode="ask",
    )
    spec = core_tools(registry, context)[0]

    with pytest.raises(ToolRejected) as caught:
        run(spec.execute("call-1", {"path": "a.md", "content": "x"}, None, lambda _p: None))
    assert "approved interaction" in caught.value.message
    assert written == []
    assert journal.list_operations(turn_id=turn["id"]) == [], "拒绝发生在 create_operation 之前：连 planned 都不该留"


def test_a_rejected_call_becomes_an_error_result_the_model_can_read(tmp_path):
    """宿主契约：模型看见的是域消息（`_tool_failure_message` 拼好的 code+message），不是 Python 类名。"""
    from backend.story_state import StoryStateError

    class _Coded(StoryStateError):
        code = "chapter_not_found"

    async def fail(_ctx, _args):
        raise _Coded("章节不存在")

    registry = _echo_registry(fail)
    tools = core_tools(registry, _context(tmp_path))
    stream = ScriptedStream(assistant(tool_call("c0", "echo", {"value": "x"}), stop=StopReason.TOOL_USE))
    sink = RecordingSink()
    config = AgentLoopConfig(stream_fn=stream, tools=tools)
    new_messages = run(run_agent_loop([user("go")], AgentContext(messages=[], tools=tools), config, None, sink))

    result = [m for m in new_messages if isinstance(m, ToolResultMessage)][0]
    assert result.is_error is True
    assert result.content[0].text == "chapter_not_found: 章节不存在"
    assert "ToolRejected" not in result.content[0].text
    assert sink.count("tool_execution_end") == 1


def test_a_deferred_call_suspends_instead_of_failing(tmp_path):
    async def ask(_ctx, _args):
        raise ToolDeferred(metadata={"question": "往哪走？"})

    registry = _echo_registry(ask)
    spec = core_tools(registry, _context(tmp_path))[0]

    result = run(spec.execute("call-1", {"value": "x"}, None, lambda _p: None))

    assert result["terminate"] is True
    # 挂起载荷带着参数：审批卡片与 `approval_required`/`user_question_required` 事件读的都是这一份，
    # 只带 handler 自己的 metadata 会让作者批准一个看不见的操作。
    assert result["details"][SUSPEND_KEY] == {"question": "往哪走？", "args": {"value": "x"}}
    assert result["details"]["kind"] == "deferred"
    assert isinstance(result["content"][0], TextContent)


def test_a_batch_with_one_suspension_stops_the_loop_after_the_turn(tmp_path):
    """并行批次里只有一个挂起时，上游的 all-terminate 判定不会停 —— 宿主用 should_stop_after_turn 收口。"""

    async def ask(_ctx, _args):
        raise ToolDeferred(metadata={"question": "往哪走？"})

    async def fine(_ctx, _args):
        return {"ok": True}

    deferred = _echo_registry(ask)
    second = AgentToolRegistry(
        [
            ToolDefinition(
                name="echo2",
                description="second",
                args_model=_EchoArgs,
                category="story.read",
                access="read",
                handler=fine,
            )
        ]
    )
    context = _context(tmp_path)
    tools = core_tools(deferred, context) + core_tools(second, context)
    stream = ScriptedStream(
        assistant(
            tool_call("c0", "echo", {"value": "x"}),
            tool_call("c1", "echo2", {"value": "y"}),
            stop=StopReason.TOOL_USE,
        )
    )
    sink = RecordingSink()
    config = AgentLoopConfig(
        stream_fn=stream,
        tools=tools,
        should_stop_after_turn=stop_for_suspension,
    )
    new_messages = run(run_agent_loop([user("go")], AgentContext(messages=[], tools=tools), config, None, sink))

    results = [m for m in new_messages if isinstance(m, ToolResultMessage)]
    assert len(results) == 2, "两笔都要有结果，否则 transcript 里留着悬空 toolCall"
    assert any(SUSPEND_KEY in (m.details or {}) for m in results)
    assert sink.count("turn_start") == 1, "挂起之后不能再发第二次模型请求"
    assert len(stream.calls) == 1


def test_stop_for_suspension_is_false_for_an_ordinary_batch(tmp_path):
    """没有挂起时不能顺手把循环掐了 —— 否则多轮任务在第一次工具之后就再也不回来了。"""
    registry = _echo_registry(lambda _ctx, args: {"echoed": args.value})
    tools = core_tools(registry, _context(tmp_path))
    stream = ScriptedStream(assistant(tool_call("c0", "echo", {"value": "x"}), stop=StopReason.TOOL_USE))
    sink = RecordingSink()
    config = AgentLoopConfig(stream_fn=stream, tools=tools, should_stop_after_turn=stop_for_suspension)
    new_messages = run(run_agent_loop([user("go")], AgentContext(messages=[], tools=tools), config, None, sink))

    assert len(stream.calls) == 2, "第二轮收尾请求必须发出去"
    assert [m.stop_reason for m in new_messages if getattr(m, "role", None) == "assistant"][-1] is StopReason.STOP


def test_run_gateway_tool_is_the_same_path_as_the_spec_execute(tmp_path):
    registry = _echo_registry(lambda _ctx, args: {"echoed": args.value})
    context = _context(tmp_path)

    result = run(run_gateway_tool(registry, context, name="echo", tool_call_id="call-1", args={"value": "z"}))

    assert result["details"]["kind"] == "ok"
    assert json.loads(result["content"][0].text) == {"echoed": "z"}


def test_project_scope_still_comes_from_the_context_not_the_model(tmp_path):
    """模型能挑参数，挑不动 project_id：core 路径同样只能靠 context 带身份。"""
    registry = build_story_tool_registry()
    seen: list[str] = []

    async def spy(ctx, _args):
        seen.append(ctx.project_id)
        return {"ok": True}

    registry.register(
        ToolDefinition(
            name="spy",
            description="spy",
            args_model=_EchoArgs,
            category="story.read",
            access="read",
            handler=spy,
        )
    )
    spec = next(item for item in core_tools(registry, _context(tmp_path)) if item.name == "spy")

    run(spec.execute("call-1", {"value": "x", "project_id": "beta"}, None, lambda _p: None))

    assert seen == ["alpha"]


def test_the_journal_writes_the_applied_operation_through_the_core_path(tmp_path):
    """幂等/记账不能是 PydanticAI 独占的：同一条 auto 路径要在 journal 里留下 applied 且不重放。"""
    calls: list[str] = []

    async def mutate(_ctx, args):
        calls.append(args.value)
        return {"applied": args.value}

    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="mutate_story",
                description="Make one author-scoped mutation.",
                args_model=_EchoArgs,
                category="story.propose",
                access="mutate",
                requires_approval=True,
                handler=mutate,
            )
        ]
    )
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="core-path", prompt="改")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    context = replace(
        _context(tmp_path, authorization_mode="auto"),
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=story_store,
        operation_journal=journal,
    )
    spec = core_tools(registry, context)[0]

    result = run(spec.execute("call-core", {"value": "v"}, None, lambda _p: None))
    replayed = run(spec.execute("call-core", {"value": "v"}, None, lambda _p: None))

    assert json.loads(result["content"][0].text) == {"applied": "v"}
    assert replayed == result
    assert calls == ["v"], "第二次命中 journal 的 applied，不能再动一次手"
    assert [row["status"] for row in journal.list_operations(turn_id=turn["id"])] == ["applied"]


def test_the_adapter_survives_a_repeated_run_of_the_same_call(tmp_path):
    """同 operation_id 再来一次不重放副作用：网关命中 journal 的 applied 直接回原结果。"""
    calls: list[str] = []

    async def mutate(_ctx, args):
        calls.append(args.value)
        return {"applied": args.value}

    registry = _echo_registry(mutate)
    context = _context(tmp_path)

    first = run(registry.invoke_tool_neutral("echo", context, "call-1", {"value": "a"}))
    second = run(registry.invoke_tool_neutral("echo", context, "call-1", {"value": "a"}))

    assert first == second == {"applied": "a"}
    assert calls == ["a", "a"], "没有 journal 时幂等不是网关的职责 —— 这条钉住边界，别让人加假的守卫"


def test_the_preview_hash_binding_is_revalidated_on_the_core_path(tmp_path):
    """§108：批准后文件真的变了，core 路径也必须拒绝，而不是照旧写下去。"""
    target = tmp_path / "draft.md"
    target.write_text("before", encoding="utf-8")
    registry = build_story_tool_registry()
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story_store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="core-cas", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    context = _context(
        tmp_path,
        store=story_store,
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        authorization_mode="ask",
    )
    raw_args = {"path": "draft.md", "content": "after"}
    preview = registry.preview_call("write_file", context, raw_args, operation_id="core-cas")
    bound = replace(
        context,
        approved_interactions={
            "call-write": {"status": "resolved", "args_hash": _tool_args_hash(raw_args), "preview": preview}
        },
        operation_journal=journal,
    )
    spec = next(item for item in core_tools(registry, bound) if item.name == "write_file")

    target.write_text("changed after approval", encoding="utf-8")

    with pytest.raises(ToolRejected) as caught:
        run(spec.execute("call-write", raw_args, None, lambda _p: None))
    assert "approval_stale" in caught.value.message
    assert target.read_text(encoding="utf-8") == "changed after approval"


def test_the_adapter_imports_no_pydantic_ai_types_of_its_own():
    """`agent_runtime.tools` 只认中立类型；P10 之后网关自己也只抛中立类型，翻译点已经不存在。"""
    import ast

    tree = ast.parse(Path("backend/agent_runtime/tools.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert not any("pydantic_ai" in name for name in imported), imported
