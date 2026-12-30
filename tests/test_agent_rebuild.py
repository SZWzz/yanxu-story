"""Agent v2 的服务面契约：0.6.0 P10 之后本构建只剩 Python core 一个模型循环。

文件名里的 rebuild 指的是 0.4.0 那次服务层重建。这一片验的是**服务与宿主面**：引擎交回的
终态怎么落成 durable 回合、指令与计划怎么写成模型和作者各自读得到的那一格、审批/提问/取消/
provider 失败各自落成什么代码。引擎内部（core 循环、适配器、投影器）在 `tests/agent_core/`
与 `tests/agent_runtime/` 各有用例；这里凡是要把引擎换掉才钉得住的服务性质，用
`core_script.stub_core_harness`，凡是要走真模型的，用 `core_script.core_script` 那条脚本流。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

import pytest
from pydantic import BaseModel, Field
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
# `wire_fixture` 是 tests/agent_runtime 的共享工装（逐帧 write+flush、可注入故障），pytest 只把
# 测试文件自己所在的目录放进 sys.path，所以这里显式加上 —— 复制一份工装会产生
# 「两份差一点的相同工装」那个老问题。
sys.path.insert(0, str(ROOT / "tests" / "agent_runtime"))

from conftest import submitted_turn, wait_for_submitted_turn
from backend import main  # noqa: E402
from backend.http.routers import agent as agent_routes  # noqa: E402
from backend.agent_core.cancellation import CancellationToken  # noqa: E402
from backend.agent_core.messages import content_text  # noqa: E402
from backend.agent_core.types import (  # noqa: E402
    AssistantMessage,
    StopReason,
    TextContent,
    ToolResultMessage,
    UserMessage,
)
from backend.agent_harness import ExecutionPlan, HarnessEvent, instructions_for  # noqa: E402
from backend.agent_runtime.checkpoint import load_checkpoint  # noqa: E402
from backend.agent_runtime.provider import classify_http_failure  # noqa: E402
from backend.agent_runtime.runner import CoreHarness, CoreRunOutcome  # noqa: E402
from backend.agent_service import AgentService, CoreRunFailed  # noqa: E402
from backend.agent_store import AgentStore  # noqa: E402
from backend.agent_tool_outcomes import ToolCancelled, ToolRejected  # noqa: E402
from backend.agent_tools import (  # noqa: E402
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    _safe_process_environment,
    build_story_tool_registry,
)
from backend.ai import update_model_settings  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from core_script import (
    CoreScript,
    core_script,
    stub_core_harness,
)  # noqa: E402
from wire_fixture import WireFixture  # noqa: E402


class SearchArgs(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=10, ge=1, le=50)


class WriteArgs(BaseModel):
    title: str = Field(min_length=1)


class _Events:
    """宿主面的 `on_event` 是被 await 的：收集顺序就是作者时间线的顺序。"""

    def __init__(self) -> None:
        self.events: list[HarnessEvent] = []

    async def __call__(self, event: HarnessEvent) -> None:
        self.events.append(event)

    @property
    def types(self) -> list[str]:
        return [event.type for event in self.events]

    def deltas(self) -> list[str]:
        return [
            str(event.payload.get("text_delta") or "")
            for event in self.events
            if event.type == "assistant_message_delta"
        ]


def _run(coro):
    return asyncio.run(coro)


def _context(tmp_path: Path, *, store: StoryStateStore | None = None, snapshot=None, **kwargs) -> AgentToolContext:
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store or StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot=dict(snapshot or {}),
        **kwargs,
    )


def test_a_provider_that_goes_silent_becomes_provider_timeout_not_a_hanging_turn(tmp_path):
    """一句都不说的 provider 必须落成 `provider_timeout`，而不是把回合永远停在 running。

    0.4.0 这一格由 harness 的事件边界看门狗给（`_next_stream_event` 读不到帧就抛
    `ProviderTimeout`）；P10 换 core 之后，「静默」由适配器自己的 socket 超时兜住，代码写在
    终态消息的前半截（`provider.provider_failure`），服务层照抄进 durable 回合。这里跑的是
    真适配器 + 真 HTTP fixture，所以钉住的既是「保存下来的超时真的在等」，也是「等不到时的
    那一格代码」。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    root = tmp_path / "alpha"
    root.mkdir(parents=True, exist_ok=True)
    with WireFixture([{"kind": "hang", "seconds": 5.0}]) as fixture:
        update_model_settings(
            store,
            provider="openai",
            base_url=fixture.base_url,
            model="stub-writer",
            api_key="sk-silent-provider",
            timeout_seconds=1.0,
        )
        service = AgentService(lambda _project_id: store, lambda _project_id: root)

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message(
                "alpha", session["id"], request_id="silent-provider", content="你好"
            )
            for _ in range(600):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return turn
                await asyncio.sleep(0.01)
            raise AssertionError("静默的 provider 没有把回合带进终态")

        turn = _run(exercise())

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "provider_timeout", turn
    assert "模型服务超时" in turn["error_message"], turn["error_message"]


def test_engine_hands_back_the_whole_transcript_when_a_run_suspends(tmp_path):
    """一条「没说到终点」的回合也必须把整段对话交回宿主：本回合的指令、作者的原文、这一跑的调用。

    旧 harness 的坑是 `run_stream_events` 退出上下文之后 `all_messages()` 就空了，所以历史必须
    在活流里快照；core 没有那个对象生命周期，但同一格性质还在 —— 服务层拿 `outcome.messages`
    写 checkpoint 与 `result_history`，开头那段一丢，作者批准之后就是开新的一局。
    """
    asking = core_script(
        call_tools=["ask_user_question"],
        args_for={"ask_user_question": {"question": "本章接下来走哪条线？", "options": ["追查灯塔"]}},
    )
    previous = [
        UserMessage(content="上一回合作者说过的话"),
        AssistantMessage(
            content=[TextContent(text="上一回合模型的回答")],
            stop_reason=StopReason.STOP,
        ),
    ]
    events = _Events()
    # 本用例量的是「交回的历史带着本回合那份指令」；授权模式显式钉在 ask 上，
    # 不依赖 AgentToolContext 的默认值（新会话默认已改为 auto）。
    context = _context(tmp_path, authorization_mode="ask")

    outcome = _run(
        CoreHarness(
            build_story_tool_registry(),
            stream_fn=asking,
            instructions_for=instructions_for,
        ).run(
            prompt="继续本章",
            context=context,
            on_event=events,
            message_history=previous,
        )
    )

    assert outcome.status == "suspended", outcome
    assert outcome.pending is not None
    roles = [message.role for message in outcome.messages]
    assert roles == ["system", "user", "assistant", "user", "assistant", "toolResult"], roles
    texts = [content_text(message.content) for message in outcome.messages]
    assert "Authorization mode: ask" in texts[0], "交回的历史必须带着本回合那份指令"
    assert "上一回合作者说过的话" in texts[1], texts
    assert "继续本章" in texts[3], texts
    assert events.types[-1] == "user_question_required", events.types


def test_new_session_is_empty_and_project_scoped(tmp_path):
    alpha = AgentStore(StoryStateStore(tmp_path, project_id="alpha"))
    beta = AgentStore(StoryStateStore(tmp_path, project_id="beta"))

    session = alpha.create_session(chapter_id="chapter-alpha")

    assert alpha.get_timeline(session["id"])["turns"] == []
    assert beta.get_session(session["id"]) is None
    assert session["project_id"] == "alpha"
    assert session["chapter_id"] == "chapter-alpha"


def test_agent_input_and_context_limits_are_explicit(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: tmp_path)

    with pytest.raises(ValueError, match="context exceeds"):
        service.create_session("alpha", context={"selection": "x" * 40_000})

    session = service.create_session("alpha")

    async def submit_oversized():
        await service.submit_message(
            "alpha",
            session["id"],
            request_id="oversized",
            content="x" * 20_001,
        )

    with pytest.raises(ValueError, match="content exceeds"):
        _run(submit_oversized())


def test_agent_provider_snapshot_uses_saved_reasoning_effort(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        story_store,
        provider="opencode-go",
        model="deepseek-v4-flash",
        reasoning_effort="high",
        api_key="test-key",
    )
    service = AgentService(lambda _project_id: story_store, lambda _project_id: tmp_path)

    snapshot = service._provider_snapshot("alpha")

    assert snapshot["requested_reasoning_effort"] == "high"
    assert snapshot["reasoning_effort"] == "high"
    assert snapshot["reasoning_effort_fallback"] is None


def test_agent_prompt_identifies_configured_provider_and_model_without_credentials(tmp_path):
    story_store = StoryStateStore(tmp_path, project_id="alpha")
    update_model_settings(
        story_store,
        provider="command-code",
        model="deepseek/deepseek-v4-flash",
        api_key="secret-test-key-must-not-reach-prompt",
    )
    scripts: list[CoreScript] = []

    def stream_fn_factory(**_kwargs):
        script = core_script(output_text="回答")
        scripts.append(script)
        return script

    service = AgentService(
        lambda _project_id: story_store,
        lambda _project_id: tmp_path,
        stream_fn_factory=stream_fn_factory,
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha", session["id"], request_id="model-identity", content="你当前配置的模型是什么？"
        )
        for _ in range(200):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if turn["status"] == "succeeded":
                return scripts[0].calls[0].messages
            await asyncio.sleep(0.01)
        raise AssertionError("Agent turn did not finish")

    messages = _run(exercise())
    instructions = content_text(messages[0].content)

    assert messages[0].role == "system"
    assert "command-code" in instructions
    assert "deepseek/deepseek-v4-flash" in instructions
    assert "secret-test-key-must-not-reach-prompt" not in instructions


def test_harness_treats_story_direction_questions_as_optional_agent_questions(tmp_path):
    """`instructions_for` 是宿主侧唯一那份指令（0.6.0 起它是模块函数，没有 harness 实例）。"""
    context = _context(
        tmp_path,
        snapshot={"chapter_id": "chapter-1"},
        available_tool_names=frozenset({"ask_story_direction", "read_chapter"}),
    )

    instructions = instructions_for(
        context,
        ExecutionPlan(
            "plan_execute",
            steps=("ask: read the chapter, then call ask_story_direction",),
        ),
    )

    assert "ask_story_direction" in instructions
    assert "chapter-specific options" in instructions
    assert "optional" in instructions
    assert "require a selected narrative card" not in instructions


def test_harness_migrates_legacy_pending_chapter_proposals_to_the_canon_write_path(tmp_path):
    context = _context(
        tmp_path,
        snapshot={"chapter_id": "chapter-1"},
        available_tool_names=frozenset({"read_chapter", "write_chapter", "list_pending_proposals"}),
    )

    instructions = instructions_for(
        context,
        ExecutionPlan("plan_execute", steps=("execute: write the requested chapter",)),
    )

    assert "list_pending_proposals" in instructions
    assert "legacy pending chapter" in instructions
    assert "write_chapter" in instructions
    assert "do not route the author to a review" in instructions


def test_direct_question_omits_unrelated_story_workflows_but_keeps_core_rules(tmp_path):
    context = _context(tmp_path, available_tool_names=frozenset({"get_current_context"}))

    instructions = instructions_for(context, ExecutionPlan("direct"))

    assert "Never claim a story change was applied unless a tool returned success." in instructions
    assert "Authorization mode: auto." in instructions
    assert "ask_story_direction" not in instructions
    assert "list_story_relation_types" not in instructions
    assert "affected.entity_id" not in instructions
    assert "Story-material approval protocol" not in instructions
    assert "write_chapter with the complete Markdown content" not in instructions


def test_selected_story_tools_get_only_their_specific_guidance(tmp_path):
    context = _context(
        tmp_path,
        available_tool_names=frozenset({
            "stage_relationship_change",
            "write_entity_change",
            "refactor_story_semantics",
            "run_story_narrative",
        }),
    )

    instructions = instructions_for(
        context,
        ExecutionPlan("plan_execute", steps=("execute: apply the requested story changes",)),
    )

    assert "list_story_relation_types" in instructions
    assert "affected.entity_id" in instructions
    assert "refactor_story_semantics" in instructions
    assert "run_story_narrative" in instructions
    assert "Story-material approval protocol" in instructions
    assert "Use manage_chapter" not in instructions
    assert "Story direction protocol" not in instructions


def test_staged_entity_creation_keeps_the_returned_id_rule(tmp_path):
    context = _context(tmp_path, available_tool_names=frozenset({"stage_entity_change"}))

    instructions = instructions_for(context, ExecutionPlan("plan_execute"))

    assert "affected.entity_id" in instructions
    assert "never invent or derive an entity ID" in instructions


def test_service_pauses_for_agent_generated_direction_and_resumes_with_author_answer(tmp_path):
    """走向提问 → 作者选一个 → 第二跑带着那句选择继续，并且不把这个提问再执行一遍。

    0.4.0 这一条是拿同一个 harness 跑两遍（第二遍递 `DeferredToolResults`）；P10 之后
    「等作者」只剩一条路：网关抛 `ToolDeferred` → core 收成中立批次 → 服务在同一事务里落
    durable interaction 与 checkpoint。恢复时保留原工具调用配对，并把作者答案编码为该调用的一条
    terminal ToolResult；不重新执行提问工具，也不重放等待占位。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        content_hash="chapter-hash",
        content_length=1,
    )
    (tmp_path / chapter["note_path"]).write_text("章", encoding="utf-8")
    options = ["让林默追查灯塔", "让顾遥先说出真相"]
    asking = core_script(
        call_tools=["get_current_context", "ask_story_direction"],
        args_for={
            "ask_story_direction": {
                "chapter_id": chapter["id"],
                "question": "本章接下来要让谁先做出不可逆的选择？",
                "options": options,
            }
        },
    )
    answering = core_script(output_text="已按作者选择继续。")
    scripts = [asking, answering]
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: scripts.pop(0),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def exercise():
        session = service.create_session("alpha", chapter_id=chapter["id"])
        context = {"scope": "author", "chapter_id": chapter["id"], "query": "继续本章"}
        preview = service.preview_context("alpha", session["id"], context=context)
        context.update({
            "context_preparation_id": preview["preparation_id"],
            "context_fingerprint": preview["fingerprint"],
        })
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id="direction-1",
            content="继续本章",
            context=context,
            provider="fake",
        )
        for _ in range(400):
            # 走 `timeline()` 而不是直接读库：它顺带把「作者答得太快、上一个 worker 还没退出」
            # 时排队的 attempt 重新派下去。
            timeline = service.timeline("alpha", session["id"])
            waiting = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if waiting["status"] in {"waiting_user", "failed"}:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("走向提问没有停在作者面前")
        assert waiting["status"] == "waiting_user", waiting
        await service.resolve_interaction(
            "alpha",
            session["id"],
            submission.turn["id"],
            answer="让林默追查灯塔",
        )
        for _ in range(400):
            timeline = service.timeline("alpha", session["id"])
            done = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if done["status"] in {"succeeded", "failed"}:
                return waiting, done, timeline
            await asyncio.sleep(0.01)
        raise AssertionError("作者答完之后这一跑没有收尾")

    waiting, done, timeline = _run(exercise())
    events = timeline["events"]

    assert waiting["status"] == "waiting_user", waiting
    items = waiting["pending_interaction"]["items"]
    direction = next(item for item in items if item["tool_name"] == "ask_story_direction")
    assert direction["metadata"]["kind"] == "story_direction", direction
    assert direction["metadata"]["options"] == options, direction
    assert any(event["type"] == "user_question_required" for event in events), events
    # 作者面前的那张卡只有一个提问：`get_current_context` 是真的跑完了的读，不该也挂起来。
    assert [item["tool_name"] for item in items] == ["ask_story_direction"], items
    assert asking.requested_names == ["get_current_context", "ask_story_direction"], asking.requested_names

    assert done["status"] == "succeeded", done
    assert done["assistant_text"] == "已按作者选择继续。"
    assert not scripts, "第二次运行没发生在 core 引擎上"
    second_messages = answering.calls[0].messages
    assert [message.role for message in second_messages] == [
        "system", "user", "assistant", "toolResult", "toolResult",
    ]
    prompt = content_text(second_messages[1].content)
    assert prompt == "继续本章", prompt
    resumed_questions = [
        message for message in second_messages if isinstance(message, ToolResultMessage)
    ]
    assert len(resumed_questions) == 2
    question_result = next(message for message in resumed_questions if message.tool_name == "ask_story_direction")
    question_payload = json.loads(content_text(question_result.content))
    assert question_payload == {"status": "answered", "answer": "让林默追查灯塔"}


def test_core_engine_streams_an_assistant_answer_without_template(tmp_path):
    """宿主事件面：正文是模型说的那段字，逐帧投影过，没有被任何运行卡片模板替掉。"""
    registry = AgentToolRegistry()
    script = core_script(output_text="这是模型回答。")
    harness = CoreHarness(registry, stream_fn=script)
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = _context(tmp_path, store=store, snapshot={"chapter_id": "chapter-alpha"})

    async def collect():
        events = _Events()
        result = await harness.run(prompt="请回答", context=context, on_event=events)
        return result, events

    result, events = _run(collect())

    assert result.output == "这是模型回答。"
    assert events.types.count("assistant_message_delta") >= 1
    assert events.types[-1] == "assistant_message_completed"
    assert "runtime_card" not in events.types
    # 逐字增量拼起来就是收尾那条正文：浏览器读的是增量，durable 读的是完成事件，两处不许各说一套。
    assert "".join(events.deltas()) == "这是模型回答。"
    assert events.events[-1].payload["text"] == "这是模型回答。"
    assert script.calls, "模型面没被进入，这条用例什么都没测到"


def test_model_uses_registered_tool_and_not_a_direct_intent_route(tmp_path):
    calls: list[tuple[str, int]] = []
    registry = AgentToolRegistry()

    async def search(_context: AgentToolContext, args: SearchArgs):
        calls.append((args.query, args.limit))
        return {"results": [{"label": "时间错乱"}]}

    registry.register(
        ToolDefinition(
            name="search_story",
            description="Search the current story project.",
            args_model=SearchArgs,
            category="story.read",
            access="read",
            handler=search,
        )
    )
    harness = CoreHarness(
        registry,
        stream_fn=core_script(
            call_tools=["search_story"],
            # 脚本流按 `ToolSpec` 的必填项造参数：这里的 `query` 必须显式给，缺它就会被
            # `args_model` 拒成一次失败调用，测不到「模型自己点了这个工具」。
            args_for={"search_story": {"query": "时间错乱"}},
            output_text="找到一个结果。",
        ),
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = _context(tmp_path, store=store, snapshot={})

    async def collect():
        events = _Events()
        result = await harness.run(prompt="搜索时间错乱", context=context, on_event=events)
        return result, events.events

    result, events = _run(collect())

    assert result.output == "找到一个结果。"
    assert len(calls) == 1
    assert calls[0][0]
    assert calls[0][1] == 10
    assert [event.type for event in events].count("tool_requested") == 1
    assert [event.type for event in events].count("tool_finished") == 1
    # 「直连意图路由」在新引擎上的形状：这一跑只问了模型一次，工具是模型自己点的，
    # 而处理器的返回值原样回到了宿主事件面上。
    finished = next(event for event in events if event.type == "tool_finished")
    assert finished.payload["tool_name"] == "search_story"
    assert finished.payload["outcome"] == "success"
    assert "时间错乱" in json.dumps(finished.payload["result"], ensure_ascii=False)


def test_write_tool_is_deferred_until_author_approval(tmp_path):
    """没批之前一个字节都不许落；批了之后由同一引擎续跑、落地、报完成。

    0.4.0 这条是拿同一个 harness 跑两遍（第二遍递 `ToolApproved`）。P10 之后审批只剩一条路：
    网关把没批的写折成 `ToolDeferred(kind=approval)` → core 收成 `suspended` → 服务在同一事务
    里落 durable interaction **和** checkpoint → 作者批准之后 `resume` 先配平批次再发第二次模型
    请求。所以这一条同时钉住「批之前没执行」「批之后恰好执行一次」「第二跑仍是模型说的那句」。
    """
    calls: list[str] = []
    registry = AgentToolRegistry()

    async def write(_context: AgentToolContext, args: WriteArgs):
        calls.append(args.title)
        return {"staged": True, "title": args.title}

    def preview(_context: AgentToolContext, args: WriteArgs) -> dict:
        # 真实注册表里每个写工具都带 preview（P07 有用例钉住），夹具必须一样：作者批准时看到的
        # 是服务端算的那份预览，少了它这条用例就先在预览那一格失去对象。
        return {"operation": "stage_story_change", "target": args.title, "summary": f"暂存《{args.title}》", "risk": "medium"}

    registry.register(
        ToolDefinition(
            name="stage_story_change",
            description="Stage a story change for author review.",
            args_model=WriteArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            preview=preview,
            handler=write,
        )
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(
            call_tools=["stage_story_change"],
            args_for={"stage_story_change": {"title": "第一章（改写）"}},
            output_text="已提交。",
        ),
        registry_factory=lambda: registry,
        heartbeat_interval=0.02,
    )

    async def exercise():
        session = service.create_session("alpha", authorization_mode="ask")
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id="approval-1",
            content="改写标题",
            provider="fake",
        )
        journal = service._store("alpha")  # noqa: SLF001 - 用例要读 durable 那一格
        for _ in range(400):
            # 必须走 `timeline()`：它顺带把「作者答得太快、worker 还没退出」的排队 attempt
            # 重新派下去。直接读库会把这一回合永远停在 queued。
            timeline = service.timeline("alpha", session["id"])
            waiting = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if waiting["status"] in {"waiting_user", "failed"}:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("写工具没有停在作者面前")
        assert waiting["status"] == "waiting_user", waiting
        assert calls == [], "没批准之前不许执行一次"
        checkpoint = load_checkpoint(journal, submission.turn["id"])
        assert checkpoint is not None, "暂停没留 checkpoint，批准之后就没有可恢复的事实"
        assert len(checkpoint.unexecuted_tool_call_ids) == 1, checkpoint.unexecuted_tool_call_ids
        items = waiting["pending_interaction"]["items"]
        assert [item["kind"] for item in items] == ["approval"], items
        assert items[0]["preview"]["target"] == "第一章（改写）", items[0]
        assert items[0]["args"] == {"title": "第一章（改写）"}, items[0]
        await service.resolve_interaction(
            "alpha", session["id"], submission.turn["id"], approved=True
        )
        for _ in range(400):
            timeline = service.timeline("alpha", session["id"])
            done = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if done["status"] in {"succeeded", "failed"}:
                return waiting, done, timeline
            await asyncio.sleep(0.01)
        raise AssertionError("批准之后这一跑没有收尾")

    waiting, done, timeline = _run(exercise())
    journal = service._store("alpha")  # noqa: SLF001 - 账本那一格只对测试可见

    assert calls == ["第一章（改写）"], "批准之后恰好执行一次"
    assert [row["status"] for row in journal.list_operations(done["id"])] == ["applied"]
    types = [event["type"] for event in timeline["events"]]
    assert types.count("approval_required") == 1, types
    assert types[: types.index("approval_resolved") + 1] == [
        "run_queued",
        "run_started",
        "model_started",
        "execution_plan",
        "request_budget",
        "context_dispatched",
        "tool_requested",
        "approval_required",
        "run_waiting",
        "approval_resolved",
    ], types
    assert types[-1] == "run_finished", types
    finished = [event for event in timeline["events"] if event["type"] == "tool_finished"]
    assert len(finished) == 1, finished
    assert finished[0]["status"] == "succeeded", finished[0]
    assert "第一章（改写）" in json.dumps(finished[0]["payload"], ensure_ascii=False)
    assert done["assistant_text"] == "已提交。"


def test_service_persists_stream_projection_and_deduplicates_request(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="可恢复回答"),
    )

    async def exercise():
        session = service.create_session("alpha")
        first = await service.submit_message(
            "alpha",
            session["id"],
            request_id="request-1",
            content="你好",
            provider="fake",
        )
        duplicate = await service.submit_message(
            "alpha",
            session["id"],
            request_id="request-1",
            content="你好",
            provider="fake",
        )
        for _ in range(100):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == first.turn["id"])
            if turn["status"] == "succeeded":
                return first, duplicate, timeline, turn
            await asyncio.sleep(0.01)
        raise AssertionError("agent turn did not finish")

    first, duplicate, timeline, turn = _run(exercise())

    assert duplicate.created is False
    assert duplicate.turn["id"] == first.turn["id"]
    assert first.session["title"] == "你好"
    assert turn["assistant_text"] == "可恢复回答"
    assert [event["type"] for event in timeline["events"]][-1] == "run_finished"
    assert any(event["type"] == "assistant_message_delta" for event in timeline["events"])


def test_service_keeps_the_completed_stream_text_as_the_durable_answer(tmp_path, monkeypatch):
    """引擎说「这回合结束了」但只在完成事件里给正文：durable 回合必须接住那份字。

    性质属于服务层（`result.output or 完成事件 or 增量缓冲` 那一条真相反），所以这里换掉
    引擎本身：真引擎今天恰好两条都给，用它测会把「恰好都给」一起钉住，下次引擎改口就红。
    """
    import backend.agent_service as agent_service

    from backend.agent_runtime.runner import CoreRunOutcome

    monkeypatch.setattr(
        agent_service,
        "CoreHarness",
        stub_core_harness(
            outcome=CoreRunOutcome(status="completed", output=None, messages=()),
            events=[HarnessEvent("assistant_message_completed", "succeeded", {"text": "工具完成后的最终回答。"})],
        ),
    )
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        registry_factory=lambda: AgentToolRegistry(),
        # 引擎被替身换掉了，但派单前那道「provider 配置不全就别花一次运行」的守卫是真的，
        # 所以这里给一个永远不会被调用的模型面：把它省掉就会测到另一个错误码。
        stream_fn_factory=lambda **_kw: None,
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id="completion-only",
            content="执行工具并总结",
            provider="fake",
        )
        for _ in range(200):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if turn["status"] == "succeeded":
                return turn, timeline
            await asyncio.sleep(0.01)
        raise AssertionError("completion-only Agent turn did not finish")

    turn, timeline = _run(exercise())

    assert turn["assistant_text"] == "工具完成后的最终回答。"
    assert timeline["events"][-1]["type"] == "run_finished"
    assert timeline["events"][-1]["payload"]["has_answer"] is True


def test_service_does_not_mark_a_silent_model_run_as_succeeded(tmp_path, monkeypatch):
    """有工具、没有最终正文的一跑必须留在显式 failed：不许渲染一条空白完成回合。"""
    import backend.agent_service as agent_service

    from backend.agent_runtime.runner import CoreRunOutcome

    monkeypatch.setattr(
        agent_service,
        "CoreHarness",
        stub_core_harness(outcome=CoreRunOutcome(status="completed", output=None, messages=())),
    )
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        registry_factory=lambda: AgentToolRegistry(),
        stream_fn_factory=lambda **_kw: None,
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id="silent-model",
            content="执行后请总结",
            provider="fake",
        )
        for _ in range(200):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if turn["status"] in {"failed", "succeeded"}:
                return turn, timeline
            await asyncio.sleep(0.01)
        raise AssertionError("silent Agent turn did not finish")

    turn, timeline = _run(exercise())

    assert turn["status"] == "failed"
    assert turn["error_code"] == "invalid_model_output"
    assert "未生成可确认的回答" in turn["error_message"]
    assert timeline["events"][-1]["type"] == "run_failed"
    assert timeline["events"][-1]["payload"]["code"] == "invalid_model_output"


def test_a_core_run_with_no_final_text_is_not_marked_succeeded(tmp_path):
    """同一条不变量在新引擎上也要成立：模型「跑完了却没说话」不是成功。

    上面那条用假 harness 造出这个形状，这一条用真引擎造：core 的终态消息是 STOP 但正文为空，
    `CoreRunOutcome.output` 就是 None。落在同一段 finalize 之前，服务必须把它记成
    `invalid_model_output`，而不是渲染一条空白完成回合。
    """
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        registry_factory=lambda: AgentToolRegistry(),
        stream_fn_factory=lambda **_kw: core_script(output_text=""),
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha", session["id"], request_id="core-silent", content="执行后请总结", provider="fake"
        )
        for _ in range(200):
            timeline = service.timeline("alpha", session["id"])
            turn = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if turn["status"] in {"failed", "succeeded"}:
                return turn, timeline
            await asyncio.sleep(0.01)
        raise AssertionError(f"silent core turn did not finish: {submission.turn['id']}")

    turn, timeline = _run(exercise())

    assert turn["status"] == "failed", turn
    assert turn["error_code"] == "invalid_model_output"
    assert timeline["events"][-1]["payload"]["code"] == "invalid_model_output"


def test_service_keeps_later_turns_queued_until_the_first_turn_finishes(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="回答"),
    )

    async def exercise():
        session = service.create_session("alpha")
        first = await service.submit_message(
            "alpha", session["id"], request_id="first", content="第一条", provider="fake"
        )
        second = await service.submit_message(
            "alpha", session["id"], request_id="second", content="第二条", provider="fake"
        )
        await asyncio.sleep(0)
        before = service.timeline("alpha", session["id"])
        for _ in range(100):
            timeline = service.timeline("alpha", session["id"])
            statuses = {item["id"]: item["status"] for item in timeline["turns"]}
            if statuses[first.turn["id"]] == "succeeded" and statuses[second.turn["id"]] == "succeeded":
                return before, timeline
            await asyncio.sleep(0.01)
        raise AssertionError("queued agent turns did not finish")

    before, timeline = _run(exercise())

    second_before = next(item for item in before["turns"] if item["request_id"] == "second")
    assert second_before["status"] in {"queued", "running", "succeeded"}
    assert [item["status"] for item in timeline["turns"]] == ["succeeded", "succeeded"]


def test_service_carries_successful_session_history_into_the_next_turn(tmp_path):
    """第二回合递给模型的上下文里必须看得见第一回合的问答。

    原来这份证明靠一个假 harness 记录 `message_history`；P09 把默认引擎翻到 core 之后，
    同一个断言改在**真引擎**上做 —— `CoreScript.calls` 记下的就是当时递给模型的上下文。
    中立历史只有在这里被真的喂回模型，才算「迁移完成」而不只是「写进库里了」。
    """
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    scripts: list[CoreScript] = []

    def stream_fn_factory(**_kwargs):
        script = core_script(output_text="回答")
        scripts.append(script)
        return script

    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=stream_fn_factory,
    )

    async def exercise():
        session = service.create_session("alpha")
        first = await service.submit_message(
            "alpha", session["id"], request_id="history-1", content="记住蓝色钥匙",
            context={"scope": "author"},
        )
        # 作者在两回合之间改了授权模式：第二回合的指令必须按**新**模式重写一份，
        # 而不是把上一回合落库时那条 system 原文带回来继续用。
        service.update_authorization_mode("alpha", session["id"], "full")
        second = await service.submit_message(
            "alpha", session["id"], request_id="history-2", content="刚才要记住什么？",
            context={"scope": "author"},
        )
        for _ in range(200):
            timeline = service.timeline("alpha", session["id"])
            if all(turn["status"] == "succeeded" for turn in timeline["turns"]):
                return session, first, second, timeline
            await asyncio.sleep(0.005)
        raise AssertionError("conversation history turns did not finish")

    session, first, second, timeline = _run(exercise())

    assert first.turn["id"] != second.turn["id"]
    assert [len(script.calls) for script in scripts] == [1, 1], "两个回合各自只问了一次模型"
    contexts = [script.calls[0] for script in scripts]
    roles = [[message.role for message in context.messages] for context in contexts]
    assert roles[0] == ["system", "user"], f"第一回合不该带上任何旧轮次：{roles[0]}"
    assert roles[1] == ["system", "user", "assistant", "user"], f"第二回合的上下文形状不对：{roles[1]}"
    texts = [[content_text(message.content) for message in context.messages] for context in contexts]
    assert any("记住蓝色钥匙" in text for text in texts[1]), "上一轮的提问没进上下文"
    assert any(text == "回答" for text in texts[1]), (
        "上一轮的答案也要带上：作者说「刚才」时指代的是问答两边，不只是问题"
    )
    instructions = texts[1][0]
    assert "Authorization mode: full" in instructions, (
        "第二回合还在用上一回合的指令：落库历史里那条 system 必须剥掉，由本回合重新生成"
    )
    assert service._store("alpha").get_session(session["id"])["message_history"]


def test_service_recovers_question_resume_when_provider_checkpoint_is_empty(tmp_path):
    """A question-only resume can continue from the author's answer if the provider lost its checkpoint.

    0.4.0 这条靠一个假 harness 交出「DeferredToolRequests + 空 message_history」；P10 之后
    「等作者」只剩一条路，所以同一格事实改成在真引擎上造：作者回答之后把 checkpoint 那一行删掉
    （provider 没保住它的恢复现场），服务仍然把答案写进第二次请求重开一跑 —— 提问没有副作用，
    重放它就是把同一个问题再问作者一遍。

    原来这份证明还要先 `seed_legacy_history` 把会话钉在旧引擎上；本构建只剩一个模型循环，
    那个前提已经不成立了（旧原文现在由派单时的迁移器接手，见
    `tests/agent_runtime/test_core_service_flow.py` 那一组对照用例）。
    """
    store = StoryStateStore(tmp_path, project_id="alpha")
    asking = core_script(
        call_tools=["ask_user_question"],
        args_for={"ask_user_question": {"question": "本章接下来走哪条线？", "options": []}},
    )
    answering = core_script(output_text="已根据作者回答继续。")
    scripts = [asking, answering]
    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: scripts.pop(0),
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def exercise():
        session = service.create_session("alpha", authorization_mode="ask")
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id="question-checkpoint-recovery",
            content="继续本章",
            provider="fake",
        )
        journal = service._store("alpha")  # noqa: SLF001 - 夹具就是要在 durable 那一格做手脚
        for _ in range(400):
            timeline = service.timeline("alpha", session["id"])
            waiting = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if waiting["status"] in {"waiting_user", "failed"}:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("question was not persisted")
        assert waiting["status"] == "waiting_user", waiting
        item = waiting["pending_interaction"]["items"][0]
        assert item["kind"] == "question", item
        # 「provider 把恢复现场弄丢了」这一格现在是字面意义上的：checkpoint 一行都没有。
        with journal._connect() as connection:  # noqa: SLF001 - 造的就是本构建没有恢复凭据
            connection.execute(
                "DELETE FROM agent_v2_checkpoints WHERE turn_id = ?", (submission.turn["id"],)
            )
        assert load_checkpoint(journal, submission.turn["id"]) is None
        await service.resolve_interaction(
            "alpha",
            session["id"],
            submission.turn["id"],
            answer="让主角追查灯塔",
            interaction_id=item["interaction_id"],
            version=item["version"],
        )
        for _ in range(400):
            timeline = service.timeline("alpha", session["id"])
            done = next(item for item in timeline["turns"] if item["id"] == submission.turn["id"])
            if done["status"] in {"succeeded", "failed"}:
                return done, journal
            await asyncio.sleep(0.01)
        raise AssertionError("question resume did not recover")

    current, journal = _run(exercise())

    assert current["status"] == "succeeded", current
    assert current["assistant_text"] == "已根据作者回答继续。"
    assert not scripts, "第二次运行没发生"
    assert [len(script.calls) for script in (asking, answering)] == [1, 1], "两跑各自只问了一次模型"
    assert [row["status"] for row in journal.list_interactions(current["id"])] == ["resolved"]
    second = answering.calls[0].messages
    assert [message.role for message in second] == ["system", "user"], (
        "没有 checkpoint 可恢复时不许把提问重放进上下文"
    )
    assert not [message for message in second if isinstance(message, ToolResultMessage)], second
    prompt = content_text(second[-1].content)
    assert "作者回答：让主角追查灯塔" in prompt, prompt
    assert "本章接下来走哪条线？" in prompt, prompt
    assert "继续本章" in prompt, prompt


def test_session_event_stream_emits_heartbeats_and_stays_open_for_later_turns(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="回答"),
        heartbeat_interval=0.01,
    )

    async def exercise():
        session = service.create_session("alpha")
        stream = service.events_stream("alpha", session["id"])
        heartbeat = await asyncio.wait_for(stream.__anext__(), timeout=0.2)
        first = await service.submit_message(
            "alpha", session["id"], request_id="stream-1", content="第一条", provider="fake"
        )
        seen_terminal_turns: set[str] = set()
        while len(seen_terminal_turns) < 1:
            event = await asyncio.wait_for(stream.__anext__(), timeout=1)
            if event["type"] == "run_finished":
                seen_terminal_turns.add(event["turn_id"])
        second = await service.submit_message(
            "alpha", session["id"], request_id="stream-2", content="第二条", provider="fake"
        )
        while second.turn["id"] not in seen_terminal_turns:
            event = await asyncio.wait_for(stream.__anext__(), timeout=1)
            if event["type"] == "run_finished":
                seen_terminal_turns.add(event["turn_id"])
        await stream.aclose()
        return heartbeat, first, second, seen_terminal_turns

    heartbeat, first, second, seen_terminal_turns = _run(exercise())

    assert heartbeat["type"] == "heartbeat"
    assert {first.turn["id"], second.turn["id"]} <= seen_terminal_turns


def test_agent_http_contract_accepts_messages_and_rejects_direct_tool_routing(monkeypatch, tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    chapter = stores["alpha"].create_chapter(
        note_path="chapter-alpha.md", title="第一章", status="drafting"
    )
    (tmp_path / chapter["note_path"]).write_text("第一章正文。", encoding="utf-8")
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="HTTP 回答"),
    )
    monkeypatch.setattr(agent_routes, "get_story_agent_service", lambda: service)
    # `with TestClient(...)` runs the app lifespan, which resolves the vault from
    # `main.config`; unpatched, this test opens the real `data/` vault.
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(main, "_project_contexts", {})

    with TestClient(main.app) as client:
        session_response = client.post(
            "/api/agent/sessions?project_id=alpha",
            json={"chapter_id": chapter["id"]},
        )
        assert session_response.status_code == 200
        session = session_response.json()
        session_id = session["id"]

        blocked = client.post(
            f"/api/agent/sessions/{session_id}/messages?project_id=alpha",
            json={
                "request_id": "blocked",
                "content": "你好",
                "intent": "search_story",
                "arguments": {"query": "你好"},
            },
        )
        assert blocked.status_code == 400

        accepted = client.post(
            f"/api/agent/sessions/{session_id}/messages?project_id=alpha",
            json={"request_id": "http-1", "content": "你好"},
        )
        assert accepted.status_code == 202
        landed = wait_for_submitted_turn(client, session_id, "http-1", project_id="alpha")
        # 轮询到它落地时可能已经开跑（`running`）—— 断言的是「它真的建出来了」，
        # 不是「它停在某个具体状态」。
        assert landed["status"] in {"queued", "running"}

        for _ in range(100):
            timeline_response = client.get(
                f"/api/agent/sessions/{session_id}?project_id=alpha"
            )
            assert timeline_response.status_code == 200
            timeline = timeline_response.json()
            if timeline["turns"][0]["status"] == "succeeded":
                break
        else:
            raise AssertionError("HTTP agent turn did not finish")

        assert timeline["turns"][0]["assistant_text"] == "HTTP 回答"
        assert any(event["type"] == "assistant_message_completed" for event in timeline["events"])


def test_story_capabilities_are_exposed_through_the_server_tool_registry():
    registry = build_story_tool_registry()
    expected = {
        "get_current_context",
        "get_agent_runtime",
        "get_story_project",
        "get_story_rules",
        "search_story",
        "list_story_chapters",
        "read_chapter",
        "list_story_entities",
        "list_story_relationships",
        "list_story_facts",
        "list_story_threads",
        "get_story_graph",
        "list_story_diagnostics",
        "list_pending_proposals",
        "stage_story_change",
        "ask_user_question",
    }

    assert expected <= {definition.name for definition in registry.definitions()}
    assert (expected - {"run_bash", "stage_story_change"}) <= {
        tool.name for tool in registry.visible_definitions()
    }
    assert "stage_story_change" not in {tool.name for tool in registry.visible_definitions()}
    assert registry.get("stage_story_change").requires_approval is True
    assert registry.get("stage_story_change").access == "propose"
    assert all(
        definition.access == "read"
        for definition in registry.definitions()
        if definition.name in expected - {"stage_story_change"}
    )


def test_basic_workspace_capabilities_are_explicit_tools_with_write_approval():
    registry = build_story_tool_registry()
    expected = {
        "list_directory",
        "read_file",
        "search_files",
        "write_file",
        "run_bash",
        "git_status",
        "git_diff",
    }

    assert expected <= {definition.name for definition in registry.definitions()}
    assert (expected - {"run_bash"}) <= {tool.name for tool in registry.visible_definitions()}
    assert registry.get("write_file").requires_approval is True
    assert registry.get("run_bash").requires_approval is True
    assert registry.get("write_file").access == "mutate"
    assert registry.get("run_bash").access == "mutate"
    assert registry.get("git_diff").requires_approval is False


def test_mutating_tools_expose_server_owned_approval_previews(tmp_path):
    registry = build_story_tool_registry()
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={"scope": "author"},
    )

    write_preview = registry.preview_call(
        "write_file",
        context,
        {"path": "draft.md", "content": "# 草稿\n"},
        operation_id="session-1:turn-1:call-1",
    )
    bash_preview = registry.preview_call(
        "run_bash",
        context,
        '{"command":"git status --short","cwd":"."}',
        operation_id="session-1:turn-1:call-2",
    )

    assert write_preview["operation_id"] == "session-1:turn-1:call-1"
    assert write_preview["target"] == "draft.md"
    assert "+# 草稿" in write_preview["diff"]
    assert write_preview["risk"] == "medium"
    assert bash_preview["risk"] == "high"
    assert bash_preview["cwd"] == "."


def test_agent_command_environment_is_clean_and_keeps_the_active_virtualenv(tmp_path):
    environment = _safe_process_environment(tmp_path)

    assert environment["HOME"] == str(tmp_path)
    assert environment["PYTHONNOUSERSITE"] == "1"
    assert "OPENAI_API_KEY" not in environment
    assert "DEEPSEEK_API_KEY" not in environment


def test_basic_workspace_tools_are_scoped_and_operational(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "chapter.md").write_text("林默走进雨夜。\n时间谜团仍未解决。", encoding="utf-8")
    (root / "notes").mkdir()
    (root / "notes" / "outline.md").write_text("第一幕：雨夜。", encoding="utf-8")

    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        context_snapshot={"scope": "author"},
    )
    registry = build_story_tool_registry()

    async def call(name: str, arguments: dict):
        definition = registry.get(name)
        args = definition.args_model.model_validate(arguments)
        return await definition.handler(context, args)

    async def exercise():
        return {
            "listing": await call("list_directory", {"path": "."}),
            "read": await call("read_file", {"path": "chapter.md"}),
            "search": await call(
                "search_files", {"query": "时间谜团", "path": ".", "pattern": "*.md"}
            ),
            "write": await call(
                "write_file", {"path": "notes/agent.md", "content": "提案草稿。"}
            ),
            "bash": await call("run_bash", {"command": "printf agent-ok"}),
            "status": await call("git_status", {}),
            "diff": await call("git_diff", {}),
        }

    result = _run(exercise())

    assert result["listing"]["workspace_root"] == "."
    assert any(item["path"] == "chapter.md" for item in result["listing"]["entries"])
    assert result["read"]["content"].startswith("林默走进雨夜")
    assert result["search"]["matches"][0]["path"] == "chapter.md"
    assert result["write"]["path"] == "notes/agent.md"
    assert (root / "notes" / "agent.md").read_text(encoding="utf-8") == "提案草稿。"
    assert result["bash"]["exit_code"] == 0
    assert result["bash"]["stdout"] == "agent-ok"
    assert result["status"]["available"] is False
    assert result["diff"]["available"] is False

    with pytest.raises(Exception, match="workspace"):
        _run(
            registry.get("read_file").handler(
                context,
                registry.get("read_file").args_model.model_validate({"path": "../outside.md"}),
            )
        )


def test_harness_projects_failed_tool_result_and_usage_without_claiming_success(tmp_path):
    """工具失败要作为「失败的那一笔」回到模型与时间线，而整跑仍然可以正常收尾。

    P10 之后处理器只抛中立的 `ToolRejected`（框架的 `ToolFailed` 已经不在本构建里），
    投影器把 `is_error` 折成 `outcome: failed` —— 模型看见失败、宿主按事实记账，这两格
    一条都不许少。
    """

    class BadArgs(BaseModel):
        value: str = "x"

    async def bad_tool(_context, _args):
        raise ToolRejected("工具执行失败")

    registry = AgentToolRegistry()
    registry.register(
        ToolDefinition(
            name="bad_tool",
            description="A tool that returns a terminal failure.",
            args_model=BadArgs,
            category="test",
            access="read",
            handler=bad_tool,
        )
    )
    root = tmp_path / "workspace"
    root.mkdir()
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
    )
    script = core_script(call_tools=["bad_tool"], output_text="我知道工具失败了。")

    async def exercise():
        events = _Events()
        result = await CoreHarness(
            registry,
            stream_fn=script,
        ).run(prompt="调用工具", context=context, on_event=events)
        return result, events.events

    result, events = _run(exercise())

    tool_results = [event for event in events if event.type == "tool_finished"]
    assert tool_results
    assert tool_results[-1].status == "failed"
    assert tool_results[-1].payload["outcome"] == "failed"
    # 失败的那一笔必须带着原话回到模型，否则它的下一句会是「已经做好了」。
    seen_by_model = [
        message for call in script.calls for message in call.messages
        if isinstance(message, ToolResultMessage)
    ]
    assert seen_by_model and seen_by_model[-1].is_error is True, seen_by_model
    assert "工具执行失败" in content_text(seen_by_model[-1].content), seen_by_model[-1]
    usage_events = [event for event in events if event.type == "run_usage"]
    assert usage_events
    assert usage_events[-1].payload["requests"] >= 1
    assert result.output == "我知道工具失败了。"


def test_service_maps_provider_and_model_failures_to_explicit_states():
    """引擎报出的每一个失败代码都要原样落到 durable 回合，不许压成「模型说胡话」。

    P10 之前这一格挂在旧 harness 的异常类型上（`ModelHTTPError` / `UnexpectedModelBehavior`
    / `UserError`）；那些类型已经不在这个构建里了。现在分类住在适配器那一层
    （`provider.classify_http_failure`，它自己的逐条用例见 `tests/test_agent_stub_provider.py`），
    服务层看到的是引擎交回的 `CoreRunFailed(code, message)`。所以这里钉的是**接线**：
    分类器给的那对代码与文案，一个字都不许在落到 durable 回合之前被换掉。

    最后一条 `agent_resume_invalid` 换成了它现在的载体：本构建只有一个引擎，恢复上下文谈不上的
    时候抛的是 `AgentConflict`（`CoreHarness.resume` 那句「没有 checkpoint，谈不上恢复」），
    代码落成 `agent_failed` —— 旧代码 `agent_resume_invalid` 已经没有生产者了，全仓只剩这里
    写过它，所以留着那条断言等于钉一个不再存在的公开面。
    """
    code, message = AgentService._safe_failure(
        CoreRunFailed(*classify_http_failure(401, "CreditsError"))
    )
    assert code == "provider_credits_exhausted"
    assert message == "模型服务已识别当前 Key，但账户额度不足，请补充额度或更换 provider。"

    code, message = AgentService._safe_failure(
        CoreRunFailed(
            *classify_http_failure(
                401, '{"type": "error", "error": {"type": "CreditsError", "message": "Insufficient balance"}}'
            )
        )
    )
    assert code == "provider_credits_exhausted"
    assert message == "模型服务已识别当前 Key，但账户额度不足，请补充额度或更换 provider。"

    code, message = AgentService._safe_failure(
        CoreRunFailed(*classify_http_failure(429, "rate limited"))
    )
    assert code == "provider_rate_limited"
    assert message == "模型服务请求过于频繁，请稍后重试。"

    # 没有正文的这一格由服务自己抛（`ValueError("assistant output is empty")`），
    # 落到的代码与旧引擎那句 `invalid_model_output` 文案一字未改。
    code, message = AgentService._safe_failure(ValueError("assistant output is empty"))
    assert code == "invalid_model_output"
    assert message == "模型返回格式无效，未生成可确认的回答。"

    from backend.agent_store import AgentConflict

    code, message = AgentService._safe_failure(
        AgentConflict("这一回合没有 checkpoint，谈不上恢复")
    )
    assert code == "agent_state_conflict"
    assert message == "任务恢复或执行时发现记录冲突：这一回合没有 checkpoint，谈不上恢复"

    diag_code, diag_message = AgentService._safe_failure_with_context(
        AgentConflict("checkpoint 的指令指纹为空或已变化，不能按旧快照恢复"),
        provider="command-code",
        model="deepseek/deepseek-v4.1-flash",
    )
    assert diag_code == "agent_state_conflict"
    assert "checkpoint 的指令指纹为空或已变化" in diag_message
    assert "HTTP 409" not in diag_message
    assert "provider=" not in diag_message
    assert "诊断：" not in diag_message


def test_service_surfaces_the_last_failed_tool_reason_without_provider_payloads():
    code, message = AgentService._safe_failure_with_tool_event(
        ValueError("assistant output is empty"),
        {
            "turn_id": "turn-1",
            "event_type": "tool_finished",
            "status": "failed",
            "payload": {
                "tool_name": "stage_relationship_change",
                "error": "unregistered relation type: 夫妻",
            },
        },
    )

    assert code == "agent_tool_failed"
    assert "stage_relationship_change" in message
    assert "unregistered relation type: 夫妻" in message
    assert "api_key" not in message


def test_service_distinguishes_provider_auth_and_model_endpoint_failures():
    """`provider_auth_failed` 与 `provider_model_or_endpoint_not_found` 仍是两格。

    分类器本身见 `tests/test_agent_stub_provider.py`；这里钉的是这两格的**措辞边界**：
    认证失败要带状态码、要提示去查 key，而且不许把 provider 那句原文（可能含凭据）抬给作者。
    """
    code, message = classify_http_failure(401, '{"error": {"message": "invalid api key"}}')
    assert code == "provider_auth_failed"
    assert "HTTP 401" in message
    assert "key" in message
    assert "invalid api key" not in message

    code, message = classify_http_failure(404, '{"error": {"message": "model not found"}}')
    assert code == "provider_model_or_endpoint_not_found"
    assert "HTTP 404" in message


def test_service_failure_diagnostics_are_actionable_without_leaking_provider_payload():
    """诊断只挑白名单那几格拼进文案：provider 原文里躺着凭据，一个字都不许带出去。

    P10 之前这一格是 `ModelHTTPError`；现在能带着 `status_code` / `request_id` / `headers`
    抛到服务层的，是 provider 那一层的失败对象（代码与那句中文由 `classify_http_failure` 给，
    见 `agent_runtime/provider.py`）。`_safe_failure_with_context` 的白名单是防御性的：
    响应体与请求头永远只按白名单取，所以哨兵值必须一次都不出现。
    """

    class _ProviderAuthFailure(CoreRunFailed):
        def __init__(self) -> None:
            code, message = classify_http_failure(
                401, '{"error": {"message": "invalid api key", "secret": "do-not-show"}}'
            )
            super().__init__(code, message)
            self.status_code = 401
            self.model_name = "deepseek-v4.1-flash"
            self.headers = {
                "x-request-id": "req_storyide_123",
                "authorization": "Bearer do-not-show",
            }

    error = _ProviderAuthFailure()

    code, message = AgentService._safe_failure_with_context(
        error,
        provider="opencode-go",
        model="deepseek-v4.1-flash",
    )

    assert code == "provider_auth_failed"
    assert "provider=opencode-go" in message
    assert "model=deepseek-v4.1-flash" in message
    assert "HTTP 401" in message
    assert "request_id=req_storyide_123" in message
    assert "do-not-show" not in message
    # 秘密哨兵：分类器写的那句人话也不许回声 provider 的响应体。
    assert "invalid api key" not in message
    assert "Bearer" not in message


def test_story_card_catalog_is_compact_and_actionable_for_agent(tmp_path):
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = ChapterDocumentAdapter(tmp_path, store).create(
        note_path="第一章.md",
        title="第一章",
        content="雾从河面升起。",
        status="drafting",
    )
    narrative = build_story_tool_registry()
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        context_snapshot={
            "context_version": 2,
            "scope": "author",
            "work_scope": "chapter",
            "chapter_id": chapter["id"],
        },
    )
    card_set = _run(
        narrative.get("create_story_card_set").handler(
            context,
            narrative.get("create_story_card_set").args_model(chapter_id=chapter["id"], count=2, seed=7),
        )
    )
    result = _run(
        narrative.get("list_story_card_sets").handler(
            context,
            narrative.get("list_story_card_sets").args_model(chapter_id=chapter["id"]),
        )
    )

    assert result["selection_contract"]["required_for"] == []
    assert result["selection_contract"]["optional_for"] == ["direction", "outline", "draft"]
    view = result["card_sets"][0]
    assert view["card_set"]["id"] == card_set["card_set"]["id"]
    assert view["card_set"]["selected_card_id"] is None
    assert view["cards"][0]["id"]
    assert view["cards"][0]["title"]
    assert "context_manifest" not in view["card_set"]
    assert "card_schema" not in view


def test_workspace_write_is_atomic_and_patch_checks_expected_hash(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "draft.md"
    target.write_text("第一版。\n", encoding="utf-8")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        workspace_root=root,
        context_snapshot={"scope": "author"},
    )
    registry = build_story_tool_registry()

    async def call(name: str, arguments: dict):
        definition = registry.get(name)
        args = definition.args_model.model_validate(arguments)
        return await definition.handler(context, args)

    async def exercise():
        first = await call(
            "write_file",
            {
                "path": "draft.md",
                "content": "第一版。\n第二版。\n",
                "expected_hash": "bad-hash",
            },
        )
        return first

    with pytest.raises(Exception, match="hash"):
        _run(exercise())
    assert target.read_text(encoding="utf-8") == "第一版。\n"

    async def read_current():
        return await call("read_file", {"path": "draft.md"})

    current = _run(read_current())
    assert current["content"] == "第一版。\n"
    before_hash = hashlib.sha256(current["content"].encode("utf-8")).hexdigest()

    async def approved_write():
        return await call(
            "write_file",
            {
                "path": "draft.md",
                "content": "第一版。\n第二版。\n",
                "expected_hash": before_hash,
            },
        )

    write_result = _run(approved_write())
    assert write_result["before_hash"] == before_hash
    assert target.read_bytes() == "第一版。\n第二版。\n".encode("utf-8")
    current = _run(read_current())
    before_hash = hashlib.sha256(current["content"].encode("utf-8")).hexdigest()

    async def apply_patch():
        definition = registry.get("apply_patch")
        args = definition.args_model.model_validate(
            {
                "path": "draft.md",
                "expected_hash": before_hash,
                "find": "第二版。",
                "replace": "第二版（修订）。",
            }
        )
        return await definition.handler(context, args)

    result = _run(apply_patch())
    assert result["before_hash"] == before_hash
    assert result["after_hash"] != before_hash
    assert target.read_bytes() == "第一版。\n第二版（修订）。\n".encode("utf-8")


def test_bash_cancellation_terminates_the_child_process(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    checks = {"count": 0}

    def is_cancelled():
        checks["count"] += 1
        return checks["count"] > 2

    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
        is_cancelled=is_cancelled,
        context_snapshot={"scope": "author"},
    )
    definition = build_story_tool_registry().get("run_bash")
    args = definition.args_model.model_validate(
        {"command": "sleep 10", "timeout_seconds": 20}
    )
    started = time.monotonic()
    # P10 之后「取消」在中立结果那一层只有一个类型（`ToolCancelled`），框架那个
    # `RunCancelled` 已经不在本构建里；断言的是同一格事实：子进程真的被终止了。
    with pytest.raises(ToolCancelled):
        _run(definition.handler(context, args))
    assert time.monotonic() - started < 3


def test_service_marks_orphaned_runs_unknown_and_can_retry(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    first_service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="恢复后的回答"),
    )

    session = first_service.create_session("alpha")
    turn = first_service._store("alpha").create_turn(
        session["id"], request_id="orphaned", prompt="继续任务", provider="fake",
        context={"context_version": 2, "knowledge_mode": "author", "work_scope": "project"},
    )
    attempt = first_service._store("alpha").claim_attempt(
        turn["current_attempt_id"], worker_id="crashed-worker"
    )
    assert attempt is not None
    with first_service._store("alpha")._connect() as connection:
        connection.execute(
            "UPDATE agent_v2_attempts SET lease_expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (attempt["id"],),
        )

    second_service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="恢复后的回答"),
    )

    recovered = second_service.timeline("alpha", session["id"])
    assert recovered["turns"][0]["status"] == "outcome_unknown"
    assert any(event["type"] == "run_unknown" for event in recovered["events"])

    async def exercise():
        retried = await second_service.retry("alpha", session["id"], turn["id"])
        for _ in range(100):
            timeline = second_service.timeline("alpha", session["id"])
            current = timeline["turns"][0]
            if current["status"] == "succeeded":
                return retried, current
            await asyncio.sleep(0.01)
        raise AssertionError("retried orphaned turn did not finish")

    retried, current = _run(exercise())
    assert retried["status"] == "queued"
    assert current["assistant_text"] == "恢复后的回答"
    assert any(event["type"] == "run_retry" for event in second_service.timeline("alpha", session["id"])["events"])


def test_retry_waits_for_a_previous_canceled_attempt_to_exit(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        stream_fn_factory=lambda **_kw: core_script(output_text="重试完成"),
        registry_factory=lambda: AgentToolRegistry(),
    )
    session = service.create_session("alpha")
    turn = service._store("alpha").create_turn(
        session["id"], request_id="retry-race", prompt="重试", provider="fake",
        context={"context_version": 2, "knowledge_mode": "author", "work_scope": "project"},
    )
    service._store("alpha").update_turn(
        turn["id"], status="canceled", error_code="canceled", error_message="已取消"
    )

    async def exercise():
        release = asyncio.Event()

        async def stale_attempt():
            await release.wait()

        stale_task = asyncio.create_task(stale_attempt())
        service._tasks[turn["id"]] = stale_task
        service._tokens[turn["id"]] = CancellationToken("run-retry-race")
        retry_task = asyncio.create_task(service.retry("alpha", session["id"], turn["id"]))
        await asyncio.sleep(0)
        assert not retry_task.done()
        release.set()
        retried = await retry_task
        for _ in range(100):
            current = service.timeline("alpha", session["id"])["turns"][0]
            if current["status"] == "succeeded":
                return stale_task, retried, current
            await asyncio.sleep(0.01)
        raise AssertionError("retry did not finish")

    stale_task, retried, current = _run(exercise())
    assert stale_task.done()
    assert retried["status"] == "queued"
    assert current["assistant_text"] == "重试完成"


def test_registered_story_tools_read_project_scoped_state(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    entity = store.create_entity(kind="character", name="林默", summary="调查员")
    rival = store.create_entity(kind="character", name="顾遥", summary="竞争者")
    chapter = store.create_chapter(note_path="第一卷/第一章.md", title="第一章")
    fact = store.create_fact(
        subject_entity_id=entity["id"],
        predicate="职业",
        object_value="调查员",
    )
    relationship = store.create_relationship(
        source_entity_id=entity["id"],
        target_entity_id=rival["id"],
        relation_type="rival",
    )
    thread = store.create_thread(title="时间谜团", summary="尚未解决", chapter_ids=[chapter["id"]])
    (tmp_path / chapter["note_path"]).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / chapter["note_path"]).write_text("林默走进雨夜。", encoding="utf-8")

    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"], "scope": "author"},
    )
    registry = build_story_tool_registry()

    async def call(name: str, arguments: dict):
        definition = registry.get(name)
        args = definition.args_model.model_validate(arguments)
        return await definition.handler(context, args)

    async def exercise():
        return {
            "project": await call("get_story_project", {}),
            "rules": await call("get_story_rules", {}),
            "chapters": await call("list_story_chapters", {"limit": 10}),
            "chapter": await call("read_chapter", {"chapter_id": chapter["id"]}),
            "entities": await call("list_story_entities", {"query": "林默", "limit": 10}),
            "relationships": await call(
                "list_story_relationships", {"entity_id": entity["id"], "limit": 10}
            ),
            "facts": await call("list_story_facts", {"entity_id": entity["id"], "limit": 10}),
            "threads": await call("list_story_threads", {"query": "时间", "limit": 10}),
            "search": await call("search_story", {"query": "林默", "limit": 10}),
            "graph": await call("get_story_graph", {}),
            "diagnostics": await call("list_story_diagnostics", {}),
            "proposals": await call("list_pending_proposals", {"limit": 10}),
            "card_sets": await call("list_story_card_sets", {"chapter_id": chapter["id"]}),
            "runs": await call("list_story_narrative_runs", {"chapter_id": chapter["id"]}),
            "candidates": await call(
                "list_story_draft_candidates", {"chapter_id": chapter["id"]}
            ),
            "setting_candidates": await call("list_story_setting_candidates", {"limit": 10}),
            "deliveries": await call("list_story_deliveries", {}),
        }

    result = _run(exercise())

    assert result["project"]["project_id"] == "alpha"
    assert result["rules"]["project_id"] == "alpha"
    assert result["chapters"]["chapters"][0]["id"] == chapter["id"]
    assert result["chapter"]["content"] == "林默走进雨夜。"
    assert result["entities"]["entities"][0]["id"] == entity["id"]
    assert result["relationships"]["relationships"][0]["id"] == relationship["id"]
    assert result["facts"]["facts"][0]["id"] == fact["id"]
    assert result["threads"]["threads"][0]["id"] == thread["id"]
    assert result["search"]["results"][0]["id"] == entity["id"]
    assert any(node["id"] == chapter["id"] for node in result["graph"]["nodes"])
    assert result["diagnostics"]["project_id"] == "alpha"
    assert result["diagnostics"]["withheld"] == [] and result["diagnostics"]["scope"]["filtered"] is False, (
        "诊断行也换成同一种形状：作者档那一份要写着「这一趟没挡任何东西」，"
        "否则读的人分不出「没有诊断」与「诊断行被范围判定挡下」"
    )
    assert result["proposals"]["project_id"] == "alpha"
    assert result["proposals"]["proposals"] == [] and result["proposals"]["withheld"] == [], (
        "提案清单也换成同一种形状：空的 `withheld` 必须在场，"
        "否则读的人分不出「这一趟没有挂起提案」与「有，但被范围判定挡下」"
    )
    assert result["card_sets"]["project_id"] == "alpha"
    assert result["card_sets"]["card_sets"] == []
    assert result["card_sets"]["selection_contract"]["required_for"] == []
    assert result["card_sets"]["selection_contract"]["optional_for"] == [
        "direction",
        "outline",
        "draft",
    ]
    assert result["runs"]["project_id"] == "alpha"
    assert result["runs"]["runs"] == [] and result["runs"]["withheld"] == [], (
        "叙事运行清单换成同一种形状：空的 `withheld` 必须在场，"
        "否则读的人分不出「这一趟没有运行」与「有，但它属于读者没翻到的那一章」"
    )
    assert result["runs"]["scope"]["filtered"] is False
    assert result["candidates"] == {"project_id": "alpha", "candidates": []}
    assert result["setting_candidates"]["candidates"] == [] and result["setting_candidates"]["withheld"] == [], (
        "设定候选清单也换成同一种形状：空的 `withheld` 必须在场，"
        "否则读的人分不出「没有候选」与「有候选，但它属于读者没翻到的那一章」"
    )
    deliveries = result["deliveries"]
    assert deliveries["project_id"] == "alpha"
    assert deliveries["deliveries"] == [] and deliveries["withheld"] == [], (
        "交付物清单与其余清单面同一种形状：空的 `withheld` 也得在场，"
        "读的人才分得清\"这一趟没有交付物\"与\"有，但被范围判定挡下\""
    )
