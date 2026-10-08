"""0.6.0 P09 第 3 片 3b 第 1 步：Python core 驱动一次回合，产出与旧 harness 同形的宿主面。

这一步**不碰服务**：先让 `CoreHarness` 自己满足三条硬要求，再谈接线。

* **产品事件词汇一字不改**。浏览器、时间线、SSE 与 `append_event` 吃的是
  `agent_harness.HarnessEvent` 那一套类型；`EventProjector` 已经证明了 core→这套词汇的
  映射（P08#3），本文件钉的是**投影之外**的两条：`execution_plan` 与
  `assistant_message_completed` —— 少发一条，时间线就少一段而没人报错。
* **宿主事实必须原样带出**：挂起批次是中立 dict（服务层落 durable interaction 吃的形状），
  transcript 是 core 消息（可 `message_to_json` 往返），终态用 `HOST_TERMINAL_STATUSES` 五个值。
  这里不许出现任何 PydanticAI 类型 —— 出现了 P10 就拔不掉。
* **失败/取消不许被写成成功**。旧 harness 在这两格上有既有的产品语义（不产生
  `assistant_message_completed`、不返回文本、失败不报 usage），换引擎不能悄悄放宽。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from backend.agent_core.messages import (
    content_text,
    create_initial_system_message,
    get_current_tools,
    to_tool_declaration,
)
from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    SystemMessage,
    TextContent,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
    message_from_json,
    message_to_json,
)
from backend.agent_harness import HarnessEvent, instructions_for
from backend.agent_runtime.extensions import base_only, core_tools_for
from backend.agent_runtime import runner as runner_module
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_semantic_router import SemanticRouteOutcome
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tools import (
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolLoopGuard,
    _tool_args_hash,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent_core"))
from loop_helpers import ScriptedStream, stepping  # noqa: E402


def run(coro: Any) -> Any:
    async def guard() -> Any:
        return await asyncio.wait_for(coro, timeout=5)

    return asyncio.run(guard())


class _Sink:
    """宿主面只收 `HarnessEvent`：收到 core 原生事件就该在这里炸，而不是让服务层去认。"""

    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        assert isinstance(event, HarnessEvent), f"宿主面只认 HarnessEvent，收到 {type(event).__name__}"
        self.events.append(event)

    def types(self) -> list[str]:
        return [event.type for event in self.events]

    def of(self, name: str) -> list[HarnessEvent]:
        return [event for event in self.events if event.type == name]


def _text(text: str) -> TextContent:
    return TextContent(text=text)


def _call(call_id: str, name: str, arguments: dict) -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=arguments)


def _said(*blocks: Any, stop: StopReason = StopReason.STOP, usage: Usage | None = None, error: str | None = None) -> AssistantMessage:
    return AssistantMessage(
        content=list(blocks), stop_reason=stop, usage=usage if usage is not None else Usage(), error_message=error
    )


def _setup(tmp_path: Path):
    (tmp_path / "a.md").write_text("海边的信号塔", encoding="utf-8")
    body = "# 第一章\n\n[[林默]]看见了[[顾遥]]。\n"
    (tmp_path / "chapter.md").write_text(body, encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_entity(kind="character", name="林默")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        content_hash=hashlib.sha256(body.encode("utf-8")).hexdigest(),
        content_length=len(body),
    )
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="p09-3b", prompt="写")
    claimed = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=claimed["run_id"],
        attempt_id=claimed["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"], "scope": "author"},
        authorization_mode="ask",
        operation_journal=journal,
    )
    return store, journal, chapter, context


def _harness(context: AgentToolContext, stream: Any) -> CoreHarness:
    return CoreHarness(build_story_tool_registry(), stream_fn=stream)


def _approve(registry, context, name: str, raw_args: dict, tool_call_id: str):
    """作者点「批准」时宿主绑的东西：preview + args 指纹 + 同一个 operation_id。"""
    preview = registry.preview_call(name, context, raw_args, operation_id=f"op-{tool_call_id}")
    return replace(
        context,
        approved_interactions={
            tool_call_id: {"status": "resolved", "args_hash": _tool_args_hash(raw_args), "preview": preview}
        },
    )


CALL_ID = "call-1"


# --- 事件词汇与终态 ------------------------------------------------------------


def _frames_for(*chunks: str) -> list[dict]:
    """core 的流协议：每帧都带 `partial`，并以 `done` 收尾。

    少一个 `partial` 就没有 `message_update`（`_stream_assistant_response` 只在拿到
    partial 时才发增量），delta 通路会「测试全绿而浏览器一个字都不动」。
    """
    frames: list[dict] = [{"type": "start", "partial": AssistantMessage(content=[], stop_reason=StopReason.PENDING)}]
    accumulated: list[Any] = []
    for chunk in chunks:
        accumulated = [*accumulated, _text(chunk)]
        frames.append(
            {
                "type": "text_delta",
                "text_delta": chunk,
                "partial": AssistantMessage(content=list(accumulated), stop_reason=StopReason.PENDING),
            }
        )
    frames.append({"type": "done"})
    return frames


def test_a_plain_answer_projects_the_legacy_event_vocabulary(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = ScriptedStream(
        _said(_text("信号塔亮着。")),
        frames=_frames_for("信号塔", "亮着。"),
    )
    sink = _Sink()

    outcome = run(_harness(context, stream).run(prompt="塔亮着吗？", context=context, on_event=sink))

    assert outcome.status == "completed"
    assert outcome.output == "信号塔亮着。"
    # 这两条是投影器不管、必须由 runner 自己发的：少了就是时间线上悄悄少一段。
    assert sink.types()[0] == "execution_plan", sink.types()
    assert sink.types().count("assistant_message_delta") == 2, sink.types()
    assert [event.payload["text"] for event in sink.of("assistant_message_completed")] == ["信号塔亮着。"]
    assert sink.of("run_usage")
    assert "run_failed" not in sink.types() and "run_canceled" not in sink.types()


def test_a_provider_error_becomes_a_failed_outcome_without_an_answer(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我先说一半"), stop=StopReason.ERROR, error="provider_unavailable: 上游 502"))
    sink = _Sink()

    outcome = run(_harness(context, stream).run(prompt="塔亮着吗？", context=context, on_event=sink))

    assert outcome.status == "failed", "error 终态不许被当成 completed"
    assert outcome.output is None, "半个回答不是答案"
    assert outcome.detail["code"] == "provider_unavailable"
    assert outcome.usage["requests"] == 1
    assert outcome.usage["input_tokens"] is None and outcome.usage["output_tokens"] is None
    assert sink.of("run_failed") and not sink.of("assistant_message_completed")
    assert not sink.of("run_usage"), "失败的一回合不报 usage —— 报了就像跑完了一样"


def test_a_cancelled_run_is_canceled_and_says_so(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("别信这条"), stop=StopReason.ABORTED, error="已取消"))
    sink = _Sink()

    outcome = run(_harness(context, stream).run(prompt="塔亮着吗？", context=context, on_event=sink))

    assert outcome.status == "canceled"
    assert outcome.output is None
    assert sink.of("run_canceled") and not sink.of("assistant_message_completed")


def test_usage_the_provider_never_reported_stays_unknown(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("答")))
    sink = _Sink()

    run(_harness(context, stream).run(prompt="答一次", context=context, on_event=sink))

    usage = sink.of("run_usage")[0].payload
    assert usage["requests"] == 1, "请求数是宿主自己数的，与厂商报不报无关"
    assert usage["input_tokens"] is None and usage["output_tokens"] is None, "没报就是未知，不是 0"


def test_a_reported_usage_comes_through_as_numbers_not_zeros(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("答"), usage=Usage(input=7, output=2, total_tokens=9, cost={"total": 0.5})))
    sink = _Sink()

    run(_harness(context, stream).run(prompt="答一次", context=context, on_event=sink))

    usage = sink.of("run_usage")[0].payload
    assert (usage["input_tokens"], usage["output_tokens"], usage["total_tokens"]) == (7, 2, 9)


# --- 工具：同一座网关 ----------------------------------------------------------


def test_resuming_a_transcript_that_already_carries_its_system_message_adds_no_second_one(tmp_path):
    """checkpoint/envelope 里的 transcript 开头就有那条 system 声明；再补一条就是把指令说两遍，
    还会让「工具集变了没有」这个判定从「已提交 vs 可执行」变成看不懂的形状。"""
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    enabled = base_only()
    tools = core_tools_for(registry, context, enabled=enabled)
    prior = [
        message_to_json(create_initial_system_message("旧的指令", [to_tool_declaration(t) for t in tools])),
        message_to_json(UserMessage(content="上一问")),
    ]
    stream = stepping(_said(_text("这一答")))
    sink = _Sink()

    run(
        CoreHarness(registry, stream_fn=stream, enabled_extensions=enabled).run(
            prompt="再问", context=context, on_event=sink, message_history=prior
        )
    )

    sent = stream.calls[0][1].messages
    assert [m.content for m in sent if isinstance(m, SystemMessage)] == ["旧的指令"]


def test_a_declined_approval_is_not_asked_again(tmp_path):
    """作者点过「拒绝」的那一笔：把拒绝原样交给模型，而不是再生成一次同样的审批。

    重新提问等于把作者的拒绝吞掉 —— 而审批卡片在浏览器侧是可以被反复弹出的。
    """
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    args = {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"}
    declined = replace(context, declined_interactions={CALL_ID: {"reason": "这个人物的名字不对。"}})
    stream = stepping(
        _said(_call(CALL_ID, "stage_entity_change", args), stop=StopReason.TOOL_USE),
        _said(_text("那我换个名字。")),
    )
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="建个人物", context=declined, on_event=sink))

    assert outcome.status == "completed" and outcome.pending is None
    assert not sink.of("approval_required"), "被拒的调用不许再变成一次审批请求"
    results = [m for m in stream.calls[1][1].messages if isinstance(m, ToolResultMessage)]
    assert results[-1].is_error is True and "名字不对" in results[-1].content[0].text
    assert journal.list_operations(turn_id=declined.turn_id) == []


def test_validation_preserves_the_arguments_the_author_froze(tmp_path):
    """core 的校验只判「能不能」，不许顺手补默认值。
    审批指纹是按作者看到的那份参数算的：校验器一旦把 `model_dump()` 的补全结果回传，
    指纹就变，每一笔批准过的写都会以「参数与预览不一致」被拒 —— 而且只在换引擎之后才看得见。
    """
    from backend.agent_runtime.tools import argument_validator_for
    from backend.agent_tools import _tool_args_hash

    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    raw = {"path": "a.md", "content": "x"}
    spec = next(tool for tool in core_tools_for(registry, context, enabled=base_only()) if tool.name == "write_file")

    validated = argument_validator_for(registry)(spec, raw)

    assert validated == raw, f"校验器改了参数集：多出来 {sorted(set(validated) - set(raw))}"
    assert _tool_args_hash(validated) == _tool_args_hash(raw)


def test_events_reach_the_browser_while_the_run_is_still_going(tmp_path):
    """事件必须**当场**发出，不是攒到回合结束一起吐。

    投影器只保证「翻译成哪一条」，不保证「什么时候发」。攒到结尾的实现在这里会露出来：
    第二次模型请求发生时，第一回合的 `tool_requested` 应该已经在浏览器侧了。
    """
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(_call(CALL_ID, "read_file", {"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("读完了")),
    )
    sink = _Sink()
    seen_at_request: list[int] = []

    async def observe(model: Any, ctx: Any, options: Any = None) -> Any:
        seen_at_request.append(len(sink.events))
        return await stream(model, ctx, options)

    outcome = run(CoreHarness(registry, stream_fn=observe).run(prompt="读文件", context=context, on_event=sink))

    assert outcome.status == "completed"
    assert len(seen_at_request) == 2, seen_at_request
    assert seen_at_request[1] >= 2, f"第二次请求时事件还没落地：{seen_at_request}"


def test_a_read_tool_runs_through_the_shared_gateway_and_returns_to_the_model(tmp_path):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(_call(CALL_ID, "read_file", {"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("读完了")),
    )
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="读文件", context=context, on_event=sink))

    assert len(stream.calls) == 2, "工具结果没回到模型就只是单轮"
    results = [m for m in stream.calls[1][1].messages if isinstance(m, ToolResultMessage)]
    assert results and results[-1].is_error is False
    assert "海边的信号塔" in json.loads(results[-1].content[0].text)["content"]
    assert [event.payload["tool_name"] for event in sink.of("tool_finished")] == ["read_file"]
    assert journal.list_operations(turn_id=context.turn_id) == [], "只读工具不进账本"
    assert outcome.status == "completed" and outcome.output == "读完了"
    assert outcome.pending is None


def test_an_unapproved_write_suspends_with_a_neutral_pending_batch(tmp_path):
    registry = build_story_tool_registry()
    store, journal, _chapter, context = _setup(tmp_path)
    args = {"action": "create", "kind": "character", "name": "示例人物", "summary": "夜访者"}
    stream = stepping(_said(_call(CALL_ID, "stage_entity_change", args), stop=StopReason.TOOL_USE))
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="建个人物", context=context, on_event=sink))

    assert outcome.status == "suspended", "挂起不是失败，也不是完成"
    assert len(stream.calls) == 1, "等作者的时候不许再问模型"
    assert outcome.pending == {
        "kind": "approval",
        "items": [{"kind": "approval", "tool_name": "stage_entity_change", "tool_call_id": CALL_ID, "args": args}],
    }, "服务层落 durable interaction 吃的就是这份形状"
    approvals = sink.of("approval_required")
    assert len(approvals) == 1 and approvals[0].payload["approvals"][0]["tool_call_id"] == CALL_ID
    assert journal.list_operations(turn_id=context.turn_id) == [], "没批准就不该有 operation 行"
    assert store.list_proposals() == [], "没批准就不该有 proposal"


def test_the_suspended_transcript_survives_a_json_round_trip(tmp_path):
    """挂起时交回的 transcript 必须能存能取：重启后靠它续跑，而不是靠内存。"""
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_call(CALL_ID, "write_file", {"path": "a.md", "content": "x"}), stop=StopReason.TOOL_USE))
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="写文件", context=context, on_event=sink))

    restored = [message_from_json(message_to_json(item)) for item in outcome.messages]
    assert [type(m) for m in restored] == [type(m) for m in outcome.messages]
    call = [block for m in restored if isinstance(m, AssistantMessage) for block in m.content if getattr(block, "name", None)]
    assert call and call[-1].name == "write_file" and call[-1].id == CALL_ID
    assert not any(type(m).__module__.startswith("pydantic_ai") for m in outcome.messages), "框架类型漏进了宿主面"


def test_history_that_arrives_as_neutral_dicts_is_read_back_as_core_messages(tmp_path):
    """续跑时喂进来的是 envelope/checkpoint 里的中立 dict，不是 PydanticAI 的 wire 对象。"""
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    prior = [message_to_json(UserMessage(content="上一问")), message_to_json(_said(_text("上一答")))]
    stream = stepping(_said(_text("这一答")))
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream).run(
            prompt="再问一次", context=context, on_event=sink, message_history=prior
        )
    )

    sent = stream.calls[0][1].messages
    assert [type(m) for m in sent if not isinstance(m, SystemMessage)] == [UserMessage, AssistantMessage, UserMessage]
    assert [m for m in sent if isinstance(m, AssistantMessage)][0].content[0].text == "上一答"
    # 本回合的工具集与指令是靠系统声明送出去的；缺了它，模型看不见工具却仍然「跑完了」。
    declared = get_current_tools(sent)
    assert [tool.name for tool in declared] and "read_file" in {tool.name for tool in declared}
    assert "Never claim a story change was applied" in content_text(next(m for m in sent if isinstance(m, SystemMessage)).content)
    assert outcome.status == "completed" and outcome.output == "这一答"


def test_routed_mode_limits_the_initial_provider_declaration_to_the_author_task(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("第三章主要写了人物的犹豫。")))
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=sink
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert outcome.status == "completed"
    assert "read_chapter" in declared
    assert "write_chapter" not in declared
    assert "manage_skill" not in declared
    assert "run_bash" not in declared
    assert outcome.exposure_manifest["selected_tool_names"] == sorted(declared)
    assert outcome.exposure_manifest["routing_mode"] == "routed"
    assert outcome.exposure_manifest["request_sequence"] == 1


def test_routed_task_fails_before_provider_when_a_required_group_is_unavailable(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("不应调用模型。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="运行 pytest 检查。", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "failed"
    assert outcome.detail["code"] == "task_capability_authorization_hidden"
    assert outcome.exposure_manifest["unavailable_capability_ids"] == []
    assert ["workspace.command", False, "authorization_hidden"] in outcome.exposure_manifest["capability_availability"]
    assert stream.calls == []


def test_empty_tool_registry_still_allows_a_plain_model_turn(tmp_path):
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("不依赖工具的回答。")))

    outcome = run(
        CoreHarness(AgentToolRegistry(), stream_fn=stream, routing_mode="shadow").run(
            prompt="你好", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "completed"
    assert outcome.exposure_manifest["selected_tool_names"] == []
    assert len(stream.calls) == 1


def test_hybrid_semantic_route_is_recorded_and_can_only_add_phase_safe_tools(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _SemanticRouter:
        async def route(self, _prompt, *, author_phase, cancellation_token=None):
            assert author_phase == "read"
            return SemanticRouteOutcome(
                "ready", ("chapter_read",), backend_revision="local-r1"
            )

    stream = stepping(_said(_text("找到第三章。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="routed",
            routing_strategy="hybrid",
            semantic_router=_SemanticRouter(),
        ).run(prompt="第三章内容", context=context, on_event=_Sink())
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "read_chapter" in declared
    assert "write_chapter" not in declared
    assert outcome.exposure_manifest["semantic_status"] == "ready"
    assert outcome.exposure_manifest["semantic_profile_ids"] == ["chapter_read"]
    assert outcome.exposure_manifest["semantic_backend_revision"] == "local-r1"


def test_hybrid_semantic_apply_candidate_cannot_open_story_write_tools(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)

    class _SemanticRouter:
        async def route(self, _prompt, *, author_phase, cancellation_token=None):
            return SemanticRouteOutcome(
                "ready", ("chapter_apply",), backend_revision="local-r1"
            )

    stream = stepping(_said(_text("我先说明方案。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="routed",
            routing_strategy="hybrid",
            semantic_router=_SemanticRouter(),
        ).run(prompt="你好", context=context, on_event=_Sink())
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "write_chapter" not in declared
    assert outcome.exposure_manifest["semantic_profile_ids"] == []


def test_hybrid_without_semantic_backend_records_the_rules_fallback(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会先回答。")))

    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="shadow",
            routing_strategy="hybrid",
        ).run(prompt="你好", context=context, on_event=_Sink())
    )

    assert outcome.exposure_manifest["semantic_status"] == "not_configured"
    assert outcome.exposure_manifest["semantic_fallback_reason"] == "semantic_backend_not_configured"


def test_hybrid_semantic_backend_receives_bounded_scrubbed_author_text(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    observed = []

    class _SemanticRouter:
        async def route(self, prompt, *, author_phase, cancellation_token=None):
            observed.append(prompt)
            return SemanticRouteOutcome("below_threshold", fallback_reason="semantic_below_threshold")

    prompt = "“运行 pytest 检查”" + "A" * 5_000 + "中" * 10_000 + "B" * 4_096
    stream = stepping(_said(_text("我会先回答。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            routing_mode="shadow",
            routing_strategy="hybrid",
            semantic_router=_SemanticRouter(),
        ).run(prompt=prompt, context=context, on_event=_Sink())
    )

    assert len(observed) == 1
    assert len(observed[0]) <= 8_193
    assert observed[0].lstrip().startswith("A" * 32)
    assert observed[0].endswith("B" * 32)
    assert "运行 pytest 检查" not in observed[0]
    assert "run_bash" not in outcome.exposure_manifest["proposed_tool_names"]


def test_routed_writing_uses_only_confirmed_author_preference_memory(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    context = replace(
        context,
        context_snapshot={
            **dict(context.context_snapshot),
            "agent_memory_status": "available",
            "agent_memory_prompt": "[agent_long_term_memory] 不应自动带入的一般记忆。",
            "agent_preference_memory_prompt": "[author_preference] 偏好用短句写正文。",
        },
    )
    stream = stepping(_said(_text("候选已写好。")))
    outcome = run(
        CoreHarness(
            registry,
            stream_fn=stream,
            instructions_for=instructions_for,
            routing_mode="routed",
        ).run(prompt="续写第三章。", context=context, on_event=_Sink())
    )

    system = next(message for message in stream.calls[0][1].messages if isinstance(message, SystemMessage))
    prompt = content_text(system.content)
    assert "偏好用短句写正文" in prompt
    assert "不应自动带入的一般记忆" not in prompt
    assert "author_preference" in outcome.exposure_manifest["memory_subjects"]


def test_preview_context_routes_only_the_alternate_context_reader(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("我会基于预览上下文续写候选。")))

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="续写第三章，先预览另一个 POV 的上下文。",
            context=context,
            on_event=_Sink(),
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert outcome.exposure_manifest["context_reader_slot"] == "preview"
    assert "preview_story_context" in declared
    assert "get_current_context" not in declared


def test_discovery_expands_only_after_the_batch_and_persists_the_new_manifest(tmp_path):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    stream = stepping(
        _said(
            _call("discover-context", "request_tool_capabilities", {"groups": ["story.context"]}),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text("我已读取当前上下文。")),
    )
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。",
            context=leased_context,
            on_event=sink,
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    saved_manifest = journal.get_turn(context.turn_id)["context"]["_agent_tool_exposure_manifest"]
    assert outcome.status == "completed"
    assert "get_current_context" not in first_names
    assert {"get_current_context", "search_story_context"} <= second_names
    assert "preview_story_context" not in second_names
    assert outcome.exposure_manifest["exposure_version"] == 1
    assert outcome.exposure_manifest["expansion_count"] == 1
    assert outcome.exposure_manifest["discovery_calls"] == 1
    assert outcome.exposure_manifest["request_sequence"] == 2
    assert saved_manifest == outcome.exposure_manifest


def test_discovery_cannot_expand_a_write_capability_for_a_read_only_author_request(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(
            _call("discover-edit", "request_tool_capabilities", {"groups": ["chapter.edit"]}),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text("我只能提供章节阅读能力。")),
    )

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=_Sink()
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    results = [
        message for message in stream.calls[1][1].messages
        if isinstance(message, ToolResultMessage) and message.tool_call_id == "discover-edit"
    ]
    assert "write_chapter" not in first_names | second_names
    assert results and "unavailable" in content_text(results[0].content)
    assert outcome.exposure_manifest["exposure_version"] == 0
    assert outcome.exposure_manifest["expansion_count"] == 0


def test_unknown_intent_can_discover_a_safe_read_group_after_the_initial_request(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(
            _call("discover-workspace", "request_tool_capabilities", {"groups": ["workspace.read"]}),
            stop=StopReason.TOOL_USE,
        ),
        _said(_call("read-config", "read_file", {"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("项目配置内容已读取。")),
    )

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="帮我看一下项目里的配置。", context=context, on_event=_Sink()
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    read_result = next(
        message
        for message in stream.calls[2][1].messages
        if isinstance(message, ToolResultMessage) and message.tool_call_id == "read-config"
    )
    assert "workspace.read" in outcome.exposure_manifest["capability_ids"]
    assert "read_file" not in first_names
    assert {"read_file", "list_directory", "search_files"} <= second_names
    assert "海边的信号塔" in content_text(read_result.content)
    assert "write_file" not in second_names


def test_same_batch_cannot_execute_a_tool_that_discovery_will_add_later(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, chapter, context = _setup(tmp_path)
    original = (tmp_path / "chapter.md").read_text(encoding="utf-8")
    stream = stepping(
        _said(
            _call("discover-context", "request_tool_capabilities", {"groups": ["story.context"]}),
            _call(
                "hidden-write",
                "write_chapter",
                {
                    "chapter_id": chapter["id"],
                    "content": "不应写入。",
                    "expected_revision_id": chapter["current_revision_id"],
                },
            ),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text("正文保持不变。")),
    )

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=_Sink()
        )
    )

    first_names = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    second_names = {tool.name for tool in get_current_tools(stream.calls[1][1].messages)}
    tool_results = [
        message for message in stream.calls[1][1].messages
        if isinstance(message, ToolResultMessage) and message.tool_call_id == "hidden-write"
    ]
    assert "write_chapter" not in first_names | second_names
    assert tool_results and tool_results[0].is_error
    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == original
    assert outcome.status == "completed"


def test_suspended_discovery_is_restored_only_after_the_original_batch_is_settled(tmp_path):
    from backend.agent_runtime.checkpoint import as_record, checkpoint_from_pause, fingerprint_value
    from backend.agent_tool_provenance import policy_fingerprint, policy_for_context

    registry = build_story_tool_registry()
    _store, journal, chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    write_args = {"path": "a.md", "content": "审批后才写入。"}
    paused_stream = stepping(
        _said(
            _call("discover-git", "request_tool_capabilities", {"groups": ["workspace.git"]}),
            _call(
                "hidden-chapter-write",
                "write_chapter",
                {
                    "chapter_id": chapter["id"],
                    "content": "同批次隐藏调用不能写入。",
                    "expected_revision_id": chapter["current_revision_id"],
                },
            ),
            _call("pending-write", "write_file", write_args),
            stop=StopReason.TOOL_USE,
        )
    )
    harness = CoreHarness(registry, stream_fn=paused_stream, routing_mode="routed")
    paused = run(
        harness.run(prompt="修改文件 a.md", context=leased_context, on_event=_Sink())
    )

    assert paused.status == "suspended"
    assert paused.exposure_manifest["pending_capability_requests"] == ["workspace.git"]
    hidden_result = next(
        message
        for message in paused.messages
        if isinstance(message, ToolResultMessage) and message.tool_call_id == "hidden-chapter-write"
    )
    assert hidden_result.is_error
    calls = [
        call
        for message in paused.messages
        if isinstance(message, AssistantMessage)
        for call in message.content or ()
        if isinstance(call, ToolCall)
    ]
    executed = [
        message.tool_call_id
        for message in paused.messages
        if isinstance(message, ToolResultMessage)
        and not (message.details or {}).get("storyide_suspend")
    ]
    pending = dict(paused.pending)
    pending_items = [dict(item) for item in pending.get("items") or []]
    for item in pending_items:
        item["preview"] = registry.preview_call(
            item["tool_name"],
            leased_context,
            item.get("args") or {},
            operation_id=f"op-{item['tool_call_id']}",
        )
    pending["items"] = pending_items
    resume_contract_context = run(harness._begin(leased_context, None, _Sink()))[0]
    checkpoint = checkpoint_from_pause(
        run_id=leased_context.run_id,
        tool_calls=calls,
        executed_tool_call_ids=executed,
        pending_tool_call_ids=[str(item["tool_call_id"]) for item in pending_items],
        transcript=paused.messages,
        context=leased_context,
        registry=registry,
        exposure_manifest=paused.exposure_manifest,
        instructions_fingerprint=fingerprint_value(harness._instructions(resume_contract_context, None)),
        policy_fingerprint=policy_fingerprint(policy_for_context(resume_contract_context)),
    )
    journal.persist_deferred_interaction(
        turn_id=leased_context.turn_id,
        attempt_id=leased_context.attempt_id,
        pending=pending,
        result_history=[],
        checkpoint=as_record(checkpoint),
        worker_id=leased_context.worker_id,
        lease_token=leased_context.lease_token,
    )
    interaction = journal.list_interactions(leased_context.turn_id)[0]
    resolved_interaction = journal.resolve_interaction(
        turn_id=leased_context.turn_id,
        tool_call_id=interaction["tool_call_id"],
        version=interaction["version"],
        decision={"approved": True, "reason": ""},
    )
    resumed_row = resolved_interaction["resume_attempt"]
    resumed_attempt = journal.claim_attempt(resumed_row["id"], worker_id="worker-2")
    resume_context = replace(
        leased_context,
        run_id=resumed_attempt["run_id"],
        attempt_id=resumed_attempt["id"],
        worker_id="worker-2",
        lease_token=resumed_attempt["lease_token"],
        approved_interactions={interaction["tool_call_id"]: resolved_interaction},
    )
    continuation = stepping(_said(_text("已按审批写入，并保留 Git 检查能力。")))
    resume_harness = CoreHarness(registry, stream_fn=continuation, routing_mode="routed")

    original_write_definition = registry._definitions["write_file"]
    registry._definitions["write_file"] = replace(
        original_write_definition,
        description=original_write_definition.description + " changed while paused",
    )
    with pytest.raises(AgentConflict, match="declaration or execution contract changed"):
        run(
            resume_harness.resume(
                context=resume_context,
                on_event=_Sink(),
                turn_id=resume_context.turn_id,
            )
        )
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "海边的信号塔"
    registry._definitions["write_file"] = original_write_definition
    # A changed definition outside the saved subset does not invalidate this checkpoint.
    registry._definitions["read_chapter"] = replace(
        registry._definitions["read_chapter"],
        description="An unrelated tool changed while paused.",
    )

    outcome = run(
        resume_harness.resume(
            context=resume_context,
            on_event=_Sink(),
            turn_id=resume_context.turn_id,
        )
    )

    declared = {tool.name for tool in get_current_tools(continuation.calls[0][1].messages)}
    assert outcome.status == "completed"
    assert (tmp_path / "a.md").read_text(encoding="utf-8") == "审批后才写入。"
    assert {"git_status", "git_diff"} <= declared
    assert outcome.exposure_manifest["exposure_version"] == 1
    assert outcome.exposure_manifest["expansion_count"] == 1
    assert outcome.exposure_manifest["pending_capability_requests"] == []


def test_shadow_mode_records_its_proposal_without_changing_the_wire_tool_set(tmp_path):
    registry = build_story_tool_registry()
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("第三章主要写了人物的犹豫。")))
    sink = _Sink()

    outcome = run(
        CoreHarness(registry, stream_fn=stream, routing_mode="shadow").run(
            prompt="读一下当前第三章并概括人物动机。", context=context, on_event=sink
        )
    )

    declared = {tool.name for tool in get_current_tools(stream.calls[0][1].messages)}
    assert "write_chapter" in declared
    assert outcome.exposure_manifest["routing_mode"] == "shadow"
    assert outcome.exposure_manifest["selected_tool_names"] == sorted(declared)
    assert "write_chapter" not in outcome.exposure_manifest["proposed_tool_names"]


def test_dispatch_saves_the_manifest_before_the_provider_is_called(tmp_path):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    stream = stepping(_said(_text("第三章主要写了人物的犹豫。")))
    observed: list[dict[str, Any]] = []

    async def inspect_before_provider(model: Any, transcript: Any, options: Any = None) -> Any:
        saved_turn = journal.get_turn(context.turn_id)
        saved_manifest = saved_turn["context"].get("_agent_tool_exposure_manifest")
        assert isinstance(saved_manifest, dict)
        assert saved_manifest["request_sequence"] == 1
        observed.append(saved_manifest)
        return await stream(model, transcript, options)

    outcome = run(
        CoreHarness(registry, stream_fn=inspect_before_provider, routing_mode="routed").run(
            prompt="读一下当前第三章并概括人物动机。",
            context=leased_context,
            on_event=_Sink(),
        )
    )

    assert outcome.status == "completed"
    assert len(observed) == 1
    assert observed[0]["selected_tool_names"] == outcome.exposure_manifest["selected_tool_names"]


def test_manifest_persistence_failure_prevents_provider_dispatch(tmp_path, monkeypatch):
    registry = build_story_tool_registry()
    _store, journal, _chapter, context = _setup(tmp_path)
    attempt = journal.get_attempt(context.attempt_id)
    leased_context = replace(
        context,
        worker_id=attempt["worker_id"],
        lease_token=attempt["lease_token"],
    )
    stream = stepping(_said(_text("不应发送")))

    def fail_update(*_args, **_kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr(journal, "update_turn", fail_update)
    with pytest.raises(RuntimeError, match="tool_exposure_persist_failed"):
        run(
            CoreHarness(registry, stream_fn=stream, routing_mode="routed").run(
                prompt="读一下当前第三章并概括人物动机。",
                context=leased_context,
                on_event=_Sink(),
            )
        )

    assert stream.calls == []


# --- 计划阶段与批准后写入 ------------------------------------------------------


def test_a_plan_that_wrote_without_re_reading_cannot_claim_done(tmp_path):
    """§5.1 的「写后必验收」在两条引擎上同义：旧 harness 的这条守卫不许因为换引擎而放宽。

    形状照抄 `tests/test_agent_planning.py::test_plan_execute_requires_a_read_after_mutation_before_completion`
    —— 没有 operation journal 的一笔写拿不到「服务端已核对」这张凭据，所以只能靠模型自己重读。
    """
    from pydantic import BaseModel

    from backend.agent_tools import ToolDefinition

    class _NoArgs(BaseModel):
        pass

    marks: list[str] = []
    registry = AgentToolRegistry(
        [
            ToolDefinition(
                name="inspect_story", description="Inspect story state.", args_model=_NoArgs,
                category="story.read", access="read", handler=lambda _c, _a: {"inspected": True},
            ),
            ToolDefinition(
                name="mutate_story", description="Make a story mutation.", args_model=_NoArgs,
                category="story.propose", access="mutate", requires_approval=True,
                handler=lambda _c, _a: (marks.append("written"), {"applied": True})[1],
            ),
        ]
    )
    context = AgentToolContext(
        project_id="alpha", session_id="session-1", turn_id="turn-1", run_id="run-1", attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"), notes_root=tmp_path, workspace_root=tmp_path,
        authorization_mode="full", loop_guard=ToolLoopGuard(),
    )
    stream = stepping(
        _said(_call("call-inspect", "inspect_story", {}), stop=StopReason.TOOL_USE),
        _said(_call("call-mutate", "mutate_story", {}), stop=StopReason.TOOL_USE),
        _said(_text("已经改好了。")),
    )
    sink = _Sink()

    with pytest.raises(AgentPlanPhaseViolation, match="读取结果"):
        run(CoreHarness(registry, stream_fn=stream).run(prompt="请读取设定并修改人物设定。", context=context, on_event=sink))

    assert marks == ["written"], "守卫拦的是「完成声明」，不是那笔已经成功的写"
    assert sink.types().count("assistant_message_completed") == 0, "被拦下的完成态不许已经发给作者"
    assert not sink.of("run_usage"), "没验收的一回合不报 usage"


def test_an_approved_write_then_reread_completes_with_journal_evidence(tmp_path):
    """批准→落地→重读→收尾：账本 applied、文件真变了、两次 tool_finished 都是 success。"""
    registry = build_story_tool_registry()
    _store, journal, chapter, context = _setup(tmp_path)
    body = "# 第一章\n\n批准的那一版。\n"
    args = {"chapter_id": chapter["id"], "content": body, "expected_revision_id": chapter["current_revision_id"]}
    bound = _approve(registry, context, "write_chapter", args, CALL_ID)
    stream = stepping(
        _said(_call(CALL_ID, "write_chapter", args), stop=StopReason.TOOL_USE),
        _said(_call("call-2", "read_chapter", {"chapter_id": chapter["id"]}), stop=StopReason.TOOL_USE),
        _said(_text("已核对，正文是新版本。")),
    )
    sink = _Sink()

    outcome = run(CoreHarness(registry, stream_fn=stream).run(prompt="写入第一章正文", context=bound, on_event=sink))

    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == body
    assert [row["status"] for row in journal.list_operations(turn_id=bound.turn_id)] == ["applied"]
    assert [event.payload["outcome"] for event in sink.of("tool_finished")] == ["success", "success"]
    assert outcome.status == "completed"
    assert outcome.output == "已核对，正文是新版本。"


def test_duration_ms_uses_the_same_anchor_as_the_old_harness(tmp_path, monkeypatch):
    """耗时从「进 run」算起，不是从模型第一次被问算起 —— 与旧 harness 同一个锚点。

    P01 的性能基线拿 `duration_ms` 做两引擎对照；如果 core 的起点落在工具投影之后，
    换引擎就等于把工具构建那几十毫秒从耗时里抹掉，两把尺子量的不再是同一个东西。
    """
    import time as _time

    real = runner_module.core_tools_for

    def slow_tools(*args, **kwargs):
        # 慢在模型被问之前：这一段的耗时必须被算进去。
        _time.sleep(0.03)
        return real(*args, **kwargs)

    monkeypatch.setattr(runner_module, "core_tools_for", slow_tools)
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("这一答")))

    outcome = run(
        CoreHarness(build_story_tool_registry(), stream_fn=stream).run(
            prompt="写", context=context, on_event=_Sink()
        )
    )

    assert float(outcome.usage.get("duration_ms") or 0) >= 20, outcome.usage


def test_the_author_output_reserve_reaches_the_model_request(tmp_path):
    """设置里那格「最多输出」与窗口必须随请求走，不能只活在宿主的预算表里。

    旧引擎把它们放进 model provider 的参数；core 这一侧由适配器 `_max_tokens_for` 从
    `config.model` 读。服务层不递那个 `Model`，窗口小的模型就会稳定吃 400，而本地回归
    一条都不会红 —— 因为 scripted stream 从来不检查参数。
    """
    from backend.agent_core.types import Model
    from backend.agent_runtime.provider import OpenAICompatStreamFn

    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(_said(_text("这一答")))
    model = Model(id="gpt-5-mini", provider="openai", context_window=16_384, max_output_tokens=2_048)

    outcome = run(
        CoreHarness(build_story_tool_registry(), stream_fn=stream, model=model).run(
            prompt="写", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "completed", outcome.detail
    asked_model = stream.calls[-1][0]
    assert asked_model.max_output_tokens == 2_048 and asked_model.context_window == 16_384

    fn = OpenAICompatStreamFn(base_url="https://api.openai.com/v1", model_name="gpt-5-mini")
    from backend.agent_core.messages import create_initial_system_message
    from backend.agent_core.types import UserMessage

    payload = fn.build_payload(asked_model, [create_initial_system_message("x", []), UserMessage(content="问")], {})
    assert payload["max_tokens"] == 2_048, payload


def _stop_registry(exc: BaseException):
    """一个只会在网关里抛出「停下整跑」信号的注册表（真信号由 ToolLoopGuard 抛，形状一样）。"""
    from pydantic import BaseModel

    from backend.agent_tools import AgentToolRegistry, ToolDefinition

    class _Args(BaseModel):
        path: str = "a.md"

    async def boom(_ctx, _args):
        raise exc

    return AgentToolRegistry([
        ToolDefinition(
            name="read_file", description="read", args_model=_Args, category="core.read",
            access="read", handler=boom,
        )
    ])


def test_a_host_stop_signal_ends_the_run_instead_of_becoming_a_retry(tmp_path):
    """闸路/预算/未验证这三类信号是「停下整跑」，不是模型可以再试一次的一次失败。

    core 的执行器按上游形状把任何异常折成 `is_error` 结果 —— 那对普通工具失败是对的，
    对宿主的停止信号是错的：一次本该立刻结束的跑会一路烧到轮数上限，作者看到的代码也从
    `agent_loop_circuit_open` 变成「达到上限」。旧引擎里它是一路撞到服务层的。
    """
    from backend.agent_tools import AgentLoopCircuitOpen

    exception = AgentLoopCircuitOpen("loop_safety", "同一个工具被同样地调了太多次，已停止。")
    expected_code = "agent_loop_circuit_open"
    _store, _journal, _chapter, context = _setup(tmp_path)
    stream = stepping(
        _said(ToolCall(id="c1", name="read_file", arguments={"path": "a.md"}), stop=StopReason.TOOL_USE),
        _said(_text("模型想继续说。")),
    )

    outcome = run(
        CoreHarness(_stop_registry(exception), stream_fn=stream).run(
            prompt="读", context=context, on_event=_Sink()
        )
    )

    assert outcome.status == "failed", outcome
    assert outcome.detail["code"] == expected_code, outcome.detail
    assert len(stream.calls) == 1, "停止信号之后不许再发第二次模型请求"
    assert outcome.output is None and outcome.pending is None
