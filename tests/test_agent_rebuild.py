"""Contracts for the clean PydanticAI-backed StoryIDE agent rebuild."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import pytest
from pydantic import BaseModel, Field
from pydantic_ai import CancellationToken
from pydantic_ai.exceptions import ModelHTTPError, RunCancelled, ToolFailed, UnexpectedModelBehavior, UserError
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.models.test import TestModel
from pydantic_ai.run import AgentRunResultEvent
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from fastapi.testclient import TestClient

from backend.agent_harness import HarnessEvent, HarnessResult
from backend.agent_harness import AgentHarness, _next_stream_event
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import (
    AgentToolContext,
    AgentToolRegistry,
    ToolDefinition,
    _safe_process_environment,
    build_story_tool_registry,
)
from backend import main
from backend.ai import ProviderTimeout, update_model_settings
from backend.story_state import StoryStateStore


class SearchArgs(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=10, ge=1, le=50)


class WriteArgs(BaseModel):
    title: str = Field(min_length=1)


def _run(coro):
    return asyncio.run(coro)


def test_harness_stream_watchdog_turns_a_silent_provider_into_provider_timeout():
    async def silent_stream():
        await asyncio.sleep(0.02)
        yield "never reached"

    async def exercise():
        with pytest.raises(ProviderTimeout, match="没有返回可处理的进度"):
            await _next_stream_event(silent_stream().__aiter__(), 0.001)

    _run(exercise())


def test_harness_snapshots_history_from_live_stream_before_result_cleanup(monkeypatch, tmp_path):
    """A deferred/stream result must not lose the live PydanticAI history at context exit."""
    import backend.agent_harness as agent_harness

    history = [
        ModelRequest(parts=[UserPromptPart(content="继续本章")]),
        ModelResponse(parts=[TextPart(content="已暂停，等待作者方向")]),
    ]

    class ResultWithoutHistory:
        output = "回答"
        usage = None

        @staticmethod
        def all_messages():
            return []

    class LiveStream:
        def __init__(self):
            self.emitted = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self.emitted:
                raise StopAsyncIteration
            self.emitted = True
            return AgentRunResultEvent(ResultWithoutHistory())

        def all_messages(self):
            return history

    class FakeAgent:
        def __init__(self, *_args, **_kwargs):
            pass

        def run_stream_events(self, *_args, **_kwargs):
            return LiveStream()

    monkeypatch.setattr(agent_harness, "Agent", FakeAgent)
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
    )

    async def exercise():
        return await AgentHarness(
            AgentToolRegistry(),
            model_factory=lambda _request: None,
        ).run(prompt="回答", context=context, on_event=lambda _event: None)

    result = _run(exercise())

    assert list(result.message_history) == history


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


def test_harness_treats_story_direction_questions_as_optional_agent_questions(tmp_path):
    harness = AgentHarness(AgentToolRegistry())
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot={"chapter_id": "chapter-1"},
    )

    instructions = harness._instructions_for(context)

    assert "ask_story_direction" in instructions
    assert "chapter-specific options" in instructions
    assert "optional" in instructions
    assert "require a selected narrative card" not in instructions


def test_harness_migrates_legacy_pending_chapter_proposals_to_the_canon_write_path(tmp_path):
    harness = AgentHarness(build_story_tool_registry())
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot={"chapter_id": "chapter-1"},
    )

    instructions = harness._instructions_for(context)

    assert "list_pending_proposals" in instructions
    assert "legacy pending chapter" in instructions
    assert "write_chapter" in instructions
    assert "do not route the author to a review" in instructions


def test_harness_pauses_for_agent_generated_direction_and_resumes_with_author_answer(tmp_path):
    class StoryDirectionTestModel(TestModel):
        def __init__(self, chapter_id: str, **kwargs):
            self.chapter_id = chapter_id
            super().__init__(**kwargs)

        def gen_tool_args(self, tool_def):
            if tool_def.name == "ask_story_direction":
                return {
                    "chapter_id": self.chapter_id,
                    "question": "本章接下来要让谁先做出不可逆的选择？",
                    "options": ["让林默追查灯塔", "让顾遥先说出真相"],
                }
            return super().gen_tool_args(tool_def)

    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        content_hash="chapter-hash",
        content_length=1,
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"]},
    )
    harness = AgentHarness(
        build_story_tool_registry(),
        model_factory=lambda _request: StoryDirectionTestModel(
            chapter["id"],
            call_tools=["get_current_context", "ask_story_direction"],
            custom_output_text="已按作者选择继续。",
        ),
    )

    async def exercise():
        first_events = []
        first = await harness.run(
            prompt="继续本章",
            context=context,
            on_event=first_events.append,
        )
        assert first.deferred is not None
        call = first.deferred.calls[0]
        second_events = []
        second = await harness.run(
            prompt=None,
            context=context,
            message_history=first.message_history,
            deferred_tool_results=DeferredToolResults(
                approvals={},
                calls={call.tool_call_id: "让林默追查灯塔"},
            ),
            on_event=second_events.append,
        )
        return first, second, first_events, second_events

    first, second, first_events, second_events = _run(exercise())

    direction_call_id = first.deferred.calls[0].tool_call_id
    assert first.deferred.metadata[direction_call_id]["kind"] == "story_direction"
    assert first.deferred.metadata[direction_call_id]["options"] == [
        "让林默追查灯塔",
        "让顾遥先说出真相",
    ]
    assert any(event.type == "user_question_required" for event in first_events)
    assert second.output == "已按作者选择继续。"
    assert any(
        event.type == "tool_finished"
        and event.payload["result"] == "让林默追查灯塔"
        for event in second_events
    )


def test_pydantic_ai_harness_streams_an_assistant_answer_without_template(tmp_path):
    registry = AgentToolRegistry()
    harness = AgentHarness(
        registry,
        model_factory=lambda _request: TestModel(custom_output_text="这是模型回答。"),
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": "chapter-alpha"},
    )

    async def collect():
        events = []
        result = await harness.run(
            prompt="请回答",
            context=context,
            on_event=events.append,
        )
        return result, events

    result, events = _run(collect())

    assert result.output == "这是模型回答。"
    assert [event.type for event in events].count("assistant_message_delta") >= 1
    assert events[-1].type == "assistant_message_completed"
    assert not any(event.type == "runtime_card" for event in events)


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
    harness = AgentHarness(
        registry,
        model_factory=lambda _request: TestModel(
            call_tools=["search_story"],
            custom_output_text="找到一个结果。",
        ),
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={},
    )

    async def collect():
        events = []
        result = await harness.run(prompt="搜索时间错乱", context=context, on_event=events.append)
        return result, events

    result, events = _run(collect())

    assert result.output == "找到一个结果。"
    assert len(calls) == 1
    assert calls[0][0]
    assert calls[0][1] == 10
    assert [event.type for event in events].count("tool_requested") == 1
    assert [event.type for event in events].count("tool_finished") == 1


def test_write_tool_is_deferred_until_author_approval(tmp_path):
    calls: list[str] = []
    registry = AgentToolRegistry()

    async def write(_context: AgentToolContext, args: WriteArgs):
        calls.append(args.title)
        return {"staged": True, "title": args.title}

    registry.register(
        ToolDefinition(
            name="stage_story_change",
            description="Stage a story change for author review.",
            args_model=WriteArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            handler=write,
        )
    )
    harness = AgentHarness(
        registry,
        model_factory=lambda _request: TestModel(
            call_tools=["stage_story_change"],
            custom_output_text="已提交。",
        ),
    )
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={},
    )

    async def collect():
        first_events = []
        first = await harness.run(prompt="改写标题", context=context, on_event=first_events.append)
        request = first.deferred
        assert request is not None
        call = request.approvals[0]
        second_events = []
        second = await harness.run(
            prompt=None,
            context=context,
            message_history=first.message_history,
            deferred_tool_results=DeferredToolResults(
                approvals={call.tool_call_id: ToolApproved()}
            ),
            on_event=second_events.append,
        )
        return first, second, first_events, second_events

    first, second, first_events, second_events = _run(collect())

    assert first.deferred is not None
    assert len(calls) == 1
    assert calls[0]
    assert first_events[-1].type == "approval_required"
    assert second.output == "已提交。"
    assert any(event.type == "tool_finished" for event in second_events)


def test_service_persists_stream_projection_and_deduplicates_request(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="可恢复回答"),
    )

    async def exercise():
        session = service.create_session("alpha", chapter_id="chapter-alpha")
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


def test_service_persists_completed_stream_text_when_result_output_is_empty(tmp_path, monkeypatch):
    """The durable turn must keep the completed stream text as the source of truth."""
    import backend.agent_service as agent_service

    class CompletionOnlyHarness:
        def __init__(self, _registry, model_factory=None):
            self.model_factory = model_factory

        async def run(self, *, on_event, **_kwargs):
            await on_event(
                HarnessEvent(
                    "assistant_message_completed",
                    "succeeded",
                    {"text": "工具完成后的最终回答。"},
                )
            )
            return HarnessResult(output=None, deferred=None, message_history=[])

    monkeypatch.setattr(agent_service, "AgentHarness", CompletionOnlyHarness)
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        registry_factory=lambda: AgentToolRegistry(),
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
        for _ in range(100):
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
    """A run with tools but no final assistant text must remain explicitly failed."""
    import backend.agent_service as agent_service

    class SilentHarness:
        def __init__(self, _registry, model_factory=None):
            self.model_factory = model_factory

        async def run(self, **_kwargs):
            return HarnessResult(output=None, deferred=None, message_history=[])

    monkeypatch.setattr(agent_service, "AgentHarness", SilentHarness)
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        registry_factory=lambda: AgentToolRegistry(),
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
        for _ in range(100):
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


def test_service_keeps_later_turns_queued_until_the_first_turn_finishes(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="回答"),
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


def test_service_carries_successful_session_history_into_the_next_turn(monkeypatch, tmp_path):
    seen_histories: list[list[object]] = []

    class RecordingHarness:
        def __init__(self, _registry, *, model_factory=None):
            del model_factory

        async def run(self, *, prompt, message_history=None, on_event, **_kwargs):
            del on_event
            history = list(message_history or [])
            seen_histories.append(history)
            current_prompt = str(prompt or "")
            return HarnessResult(
                output=f"回答：{current_prompt}",
                deferred=None,
                message_history=[
                    *history,
                    ModelRequest(parts=[UserPromptPart(content=current_prompt)]),
                    ModelResponse(parts=[TextPart(content=f"回答：{current_prompt}")]),
                ],
            )

    monkeypatch.setattr("backend.agent_service.AgentHarness", RecordingHarness)
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(lambda project_id: stores[project_id], lambda _project_id: tmp_path)

    async def exercise():
        session = service.create_session("alpha")
        first = await service.submit_message("alpha", session["id"], request_id="history-1", content="记住蓝色钥匙")
        second = await service.submit_message("alpha", session["id"], request_id="history-2", content="刚才要记住什么？")
        for _ in range(200):
            timeline = service.timeline("alpha", session["id"])
            if all(turn["status"] == "succeeded" for turn in timeline["turns"]):
                return session, first, second, timeline
            await asyncio.sleep(0.005)
        raise AssertionError("conversation history turns did not finish")

    session, first, second, timeline = _run(exercise())

    assert first.turn["id"] != second.turn["id"]
    assert len(seen_histories) == 2
    assert len(seen_histories[0]) == 0
    assert any(
        getattr(part, "content", "") == "记住蓝色钥匙"
        for message in seen_histories[1]
        for part in getattr(message, "parts", [])
    )
    assert service._store("alpha").get_session(session["id"])["message_history"]


def test_service_recovers_question_resume_when_provider_checkpoint_is_empty(monkeypatch, tmp_path):
    """A question-only resume can continue from the author's answer if the provider lost its checkpoint."""
    calls: list[dict[str, object]] = []
    question_call = ToolCallPart(
        "ask_user_question",
        {"question": "本章接下来走哪条线？"},
        tool_call_id="question-1",
    )

    class QuestionResumeHarness:
        def __init__(self, _registry, *, model_factory=None):
            del model_factory

        async def run(
            self,
            *,
            prompt,
            message_history=None,
            deferred_tool_results=None,
            on_event,
            **_kwargs,
        ):
            calls.append(
                {
                    "prompt": prompt,
                    "history": list(message_history or []),
                    "deferred": deferred_tool_results,
                }
            )
            del on_event
            if prompt == "继续本章":
                return HarnessResult(
                    output=None,
                    deferred=DeferredToolRequests(calls=[question_call]),
                    message_history=[],
                )
            assert deferred_tool_results is None
            assert prompt and "作者回答" in prompt
            return HarnessResult(output="已根据作者回答继续。", deferred=None, message_history=[])

    monkeypatch.setattr("backend.agent_service.AgentHarness", QuestionResumeHarness)
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        registry_factory=lambda: AgentToolRegistry(),
    )

    async def exercise():
        session = service.create_session("alpha")
        submission = await service.submit_message(
            "alpha",
            session["id"],
            request_id="question-checkpoint-recovery",
            content="继续本章",
            provider="fake",
        )
        for _ in range(200):
            waiting = service.timeline("alpha", session["id"])["turns"][0]
            if waiting["status"] == "waiting_user":
                item = waiting["pending_interaction"]["items"][0]
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("question was not persisted")
        await service.resolve_interaction(
            "alpha",
            session["id"],
            submission.turn["id"],
            answer="让主角追查灯塔",
            interaction_id=item["interaction_id"],
            version=item["version"],
        )
        for _ in range(200):
            current = service.timeline("alpha", session["id"])["turns"][0]
            if current["status"] == "succeeded":
                return current
            await asyncio.sleep(0.01)
        raise AssertionError("question resume did not recover")

    current = _run(exercise())

    assert current["assistant_text"] == "已根据作者回答继续。"
    assert len(calls) == 2
    assert calls[1]["deferred"] is None
    assert "让主角追查灯塔" in str(calls[1]["prompt"])


def test_session_event_stream_emits_heartbeats_and_stays_open_for_later_turns(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="回答"),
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
    service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="HTTP 回答"),
    )
    monkeypatch.setattr(main, "get_story_agent_service", lambda: service)
    # `with TestClient(...)` runs the app lifespan, which resolves the vault from
    # `main.config`; unpatched, this test opens the real `data/` vault.
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(main, "_project_contexts", {})

    with TestClient(main.app) as client:
        session_response = client.post(
            "/api/agent/sessions?project_id=alpha",
            json={"chapter_id": "chapter-alpha"},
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
        assert accepted.json()["turn"]["status"] == "queued"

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
        tool.name for tool in registry.model_tools()
    }
    assert "stage_story_change" not in {tool.name for tool in registry.model_tools()}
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
    assert (expected - {"run_bash"}) <= {tool.name for tool in registry.model_tools()}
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
        context_snapshot={},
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
    class BadArgs(BaseModel):
        value: str = "x"

    async def bad_tool(_context, _args):
        raise ToolFailed("工具执行失败")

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

    async def exercise():
        events = []
        result = await AgentHarness(
            registry,
            model_factory=lambda _request: TestModel(
                call_tools=["bad_tool"], custom_output_text="我知道工具失败了。"
            ),
        ).run(prompt="调用工具", context=context, on_event=events.append)
        return result, events

    result, events = _run(exercise())

    tool_results = [event for event in events if event.type == "tool_finished"]
    assert tool_results
    assert tool_results[-1].status == "failed"
    assert tool_results[-1].payload["outcome"] == "failed"
    usage_events = [event for event in events if event.type == "run_usage"]
    assert usage_events
    assert usage_events[-1].payload["requests"] >= 1
    assert result.output == "我知道工具失败了。"


def test_service_maps_pydantic_ai_provider_failures_to_explicit_states():
    code, message = AgentService._safe_failure(ModelHTTPError(401, "deepseek-v4-flash", "CreditsError"))
    assert code == "provider_credits_exhausted"
    assert message == "模型服务已识别当前 Key，但账户额度不足，请补充额度或更换 provider。"

    code, message = AgentService._safe_failure(
        ModelHTTPError(
            401,
            "deepseek-v4-flash",
            {"type": "error", "error": {"type": "CreditsError", "message": "Insufficient balance"}},
        )
    )
    assert code == "provider_credits_exhausted"
    assert message == "模型服务已识别当前 Key，但账户额度不足，请补充额度或更换 provider。"

    code, message = AgentService._safe_failure(ModelHTTPError(429, "deepseek-v4-flash", "rate limited"))
    assert code == "provider_rate_limited"
    assert message == "模型服务请求过于频繁，请稍后重试。"

    code, message = AgentService._safe_failure(UnexpectedModelBehavior("invalid response"))
    assert code == "invalid_model_output"
    assert message == "模型返回格式无效，未生成可确认的回答。"

    code, message = AgentService._safe_failure(
        UserError("Tool call results were provided, but the message history does not contain any unprocessed tool calls.")
    )
    assert code == "agent_resume_invalid"
    assert message == "Agent 恢复上下文无效，当前任务未执行，请重新开始。"


def test_service_surfaces_the_last_failed_tool_reason_without_provider_payloads():
    code, message = AgentService._safe_failure_with_tool_event(
        UnexpectedModelBehavior("Exceeded maximum retries (1)"),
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
    code, message = AgentService._safe_failure(
        ModelHTTPError(401, "deepseek-v4-flash", {"error": {"message": "invalid api key"}})
    )
    assert code == "provider_auth_failed"
    assert "HTTP 401" in message
    assert "key" in message
    assert "invalid api key" not in message

    code, message = AgentService._safe_failure(
        ModelHTTPError(404, "missing-model", {"error": {"message": "model not found"}})
    )
    assert code == "provider_model_or_endpoint_not_found"
    assert "HTTP 404" in message


def test_service_failure_diagnostics_are_actionable_without_leaking_provider_payload():
    error = ModelHTTPError(
        401,
        "deepseek-v4.1-flash",
        {"error": {"message": "invalid api key", "secret": "do-not-show"}},
    )
    error.headers = {
        "x-request-id": "req_storyide_123",
        "authorization": "Bearer do-not-show",
    }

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

    import hashlib

    before_hash = hashlib.sha256(target.read_bytes()).hexdigest()

    async def apply_patch():
        definition = registry.get("apply_patch")
        args = definition.args_model.model_validate(
            {
                "path": "draft.md",
                "expected_hash": before_hash,
                "find": "第一版。",
                "replace": "第一版（修订）。",
            }
        )
        return await definition.handler(context, args)

    result = _run(apply_patch())
    assert result["before_hash"] == before_hash
    assert result["after_hash"] != before_hash
    assert target.read_text(encoding="utf-8") == "第一版（修订）。\n"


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
    )
    definition = build_story_tool_registry().get("run_bash")
    args = definition.args_model.model_validate(
        {"command": "sleep 10", "timeout_seconds": 20}
    )
    started = time.monotonic()
    with pytest.raises(RunCancelled):
        _run(definition.handler(context, args))
    assert time.monotonic() - started < 3


def test_service_marks_orphaned_runs_unknown_and_can_retry(tmp_path):
    stores = {"alpha": StoryStateStore(tmp_path, project_id="alpha")}
    first_service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="恢复后的回答"),
    )

    session = first_service.create_session("alpha")
    turn = first_service._store("alpha").create_turn(
        session["id"], request_id="orphaned", prompt="继续任务", provider="fake"
    )
    first_service._store("alpha").update_turn(turn["id"], status="running")

    second_service = AgentService(
        lambda project_id: stores[project_id],
        lambda _project_id: tmp_path,
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="恢复后的回答"),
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
        model_factory=lambda _request: TestModel(call_tools=[], custom_output_text="重试完成"),
        registry_factory=lambda: AgentToolRegistry(),
    )
    session = service.create_session("alpha")
    turn = service._store("alpha").create_turn(
        session["id"], request_id="retry-race", prompt="重试", provider="fake"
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
        service._tokens[turn["id"]] = CancellationToken()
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
        context_snapshot={"chapter_id": chapter["id"]},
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
    assert result["proposals"] == {"project_id": "alpha", "proposals": []}
    assert result["card_sets"]["project_id"] == "alpha"
    assert result["card_sets"]["card_sets"] == []
    assert result["card_sets"]["selection_contract"]["required_for"] == []
    assert result["card_sets"]["selection_contract"]["optional_for"] == [
        "direction",
        "outline",
        "draft",
    ]
    assert result["runs"] == {"project_id": "alpha", "runs": []}
    assert result["candidates"] == {"project_id": "alpha", "candidates": []}
    assert result["deliveries"] == {"project_id": "alpha", "deliveries": []}
