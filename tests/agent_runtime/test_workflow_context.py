"""The request view may omit old tool traffic. The archive still owns the full dialogue."""

from dataclasses import replace
import json

import pytest

from backend.agent_core.types import (
    AssistantMessage, StopReason, SystemMessage, TextContent, ThinkingContent, ToolCall,
    ToolResultMessage, UserMessage,
)
from backend.agent_runtime.runner import _INTERNAL_OUTPUT_CONTINUATION_PROMPT
from tests.test_agent_intent_workflow import _send, workflow_call, workspace  # noqa: F401


@pytest.mark.asyncio
async def test_guided_chat_uses_dialogue_only_but_archives_old_batches(workspace):  # noqa: F811
    _, _, service, sid, _ = workspace
    try:
        first, _ = await _send(workspace, "open", "我想写一本小说，渡口的灯要留着。", workflow_call())
        second, script = await _send(workspace, "next", "继续，按刚才的想法。", workflow_call())
        before, after = (list(call[1].messages) for call in script.calls)
        assert [m.role for m in before] == ["system", "user", "assistant", "user"]
        assert "灯要留着" in before[1].content
        assert "固定回复" in before[2].content[0].text
        assert [m.role for m in after] == [m.role for m in before] + ["assistant", "toolResult"]
        assert after[-1].tool_name == "creative_workflow"
        assert first["context"]["_workflow_context_version"] == 1
        assert "_workflow_context_version" not in service._store("alpha").public_turn(second)["context"]
        history = service._store("alpha").get_session(sid)["message_history"]
        assert sum(row["role"] == "toolResult" for row in history) == 2
        assert sum(row["role"] == "user" for row in history) == 2
    finally:
        await service.shutdown()


@pytest.mark.asyncio
async def test_old_discussion_is_withheld_after_evidence_changes(workspace):  # noqa: F811
    story, _, service, _, _ = workspace
    try:
        await _send(workspace, "open", "我想写一本小说，先谈开头。", workflow_call())
        story.create_entity(kind="character", name="值夜人")
        _, script = await _send(workspace, "more", "下一步呢？")
        before = list(script.calls[0][1].messages)
        assert [m.role for m in before] == ["system", "user", "assistant", "user"]
        assert "正文已省略" in before[2].content[0].text
    finally:
        await service.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True])
async def test_a_followup_can_refer_to_a_reply_based_on_a_verified_chapter(workspace, changed):  # noqa: F811
    from tests.agent_runtime.test_core_service_flow import _said, tool_call

    story, notes, service, _, _ = workspace
    await _send(workspace, "open", "我想写一本小说。")
    path = notes / "1.md"
    path.write_text("她在柜台前停住了。", encoding="utf-8")
    chapter = story.create_chapter(note_path="1.md", title="柜台")["id"]
    try:
        first, _ = await _send(workspace, "one", "先核实开头。",
                               _said(tool_call("check", "read_chapter", {"chapter_id": chapter}),
                                     stop=StopReason.TOOL_USE))
        result, = [m for m in first["message_history"] if m["role"] == "toolResult"]
        assert "柜台前" in str(result["content"]) and not result["is_error"]
        if changed:
            path.write_text("改了开头。", encoding="utf-8")
        _, script = await _send(workspace, "two", "沿用刚才的第二个选项。")
        previous = list(script.calls[0][1].messages)[-2]
        assert ("正文已省略" if changed else "固定回复") in previous.content[0].text
    finally:
        await service.shutdown()


def _plan():
    return dict(_creative_workflow_version=1, _workflow_context_version=1,
                _intent_source="author", _intent_policy_version=1, _intent_task="plan",
                _plot_phase="plan", scope="author", chapter_id="chapter")


def test_formal_request_keeps_resumed_batch_and_author_answers_only():
    from backend.agent_runtime.runner import _workflow_request_view

    base = [SystemMessage(content="rules"), UserMessage(content="保留海边的邮局")]
    old = AssistantMessage(content=[
        ThinkingContent(thinking="old thoughts"),
        ToolCall(id="read", name="read_blueprint", arguments={"draft": "stale"}),
        ToolCall(id="ask", name="ask_user_question", arguments={"question": "选哪个？"}),
    ], stop_reason=StopReason.TOOL_USE)
    read = ToolResultMessage(tool_call_id="read", tool_name="read_blueprint", content=[TextContent(text="stale")])
    answer = ToolResultMessage(tool_call_id="ask", tool_name="ask_user_question", content=[TextContent(text="选二")])
    reply = AssistantMessage(content=[ThinkingContent(thinking="private"), TextContent(text="我建议第二条。")],
                             stop_reason=StopReason.STOP)
    current = [
        UserMessage(content="按第二条编排"),
        AssistantMessage(content=[ToolCall(id="new", name="stage_plot_graph", arguments={})],
                         stop_reason=StopReason.TOOL_USE),
        ToolResultMessage(tool_call_id="new", tool_name="stage_plot_graph"),
        SystemMessage(content="declaration"), UserMessage(content=_INTERNAL_OUTPUT_CONTINUATION_PROMPT),
    ]
    raw = [*base, old, read, answer, reply, *current]
    view = _workflow_request_view(raw, _plan())
    assert view[:2] == base and view[-len(current):] == current
    assert view[2].content == [old.content[2]] and view[3] == answer
    assert view[4].content == [reply.content[1]]
    assert "stale" not in str(view) and len(old.content) == 3 and len(reply.content) == 2
    for override in ({"_workflow_context_version": None}, {"_workflow_context_version": True},
                     {"scope": "pov"}, {"child_run_id": "child"}, {"goal_id": "g"}):
        assert _workflow_request_view(raw, {**_plan(), **override}) == raw


def test_overflow_uses_scoped_transcript_for_checkpoint_verification_and_filters_retry(tmp_path):
    from backend.agent_core.types import Model
    from backend.agent_runtime.runner import CoreHarness
    from backend.agent_tools import AgentToolRegistry
    from tests.agent_runtime.test_core_runner import (
        _ProviderFrameStream, _SequencedProvider, _Sink, _said, _setup, _text, run,
    )

    _, _, _, context = _setup(tmp_path)
    stream = _SequencedProvider(
        _ProviderFrameStream(_said(stop=StopReason.ERROR, error="provider_context_overflow: too big"),
                             [{"type": "error"}]),
        _ProviderFrameStream(_said(_text("核对完成。"))),
    )
    history = [
        UserMessage(content="看一下前文"),
        AssistantMessage(content=[ToolCall(id="read", name="read_blueprint", arguments={})],
                         stop_reason=StopReason.TOOL_USE),
        ToolResultMessage(tool_call_id="read", tool_name="read_blueprint", content=[_text("旧提案")]),
        AssistantMessage(content=[_text("已读。")], stop_reason=StopReason.STOP),
    ]
    verified = []

    async def project(messages, active, model, report, signal):
        verified.append(messages)
        return [messages[0], UserMessage(content="摘要"), *messages[1:]]

    harness = CoreHarness(AgentToolRegistry(), stream_fn=stream, context_projector=project,
                          model=Model(id="fixture", provider="fixture", context_window=1000000, max_output_tokens=256))
    outcome = run(harness.run(prompt="编排", context=replace(context, context_snapshot=_plan()),
                              message_history=history, on_event=_Sink()))
    assert outcome.status == "completed" and len(stream.calls) == 2
    assert verified[0][1:-1] == history
    assert all(not any(isinstance(m, ToolResultMessage) for m in call[1]) for call in stream.calls)
    assert "旧提案" in str(outcome.messages)


def test_repeat_reads_must_be_fresh_successful_and_identical_in_this_turn():
    from backend.agent_runtime.runner import _workflow_request_view

    def read(i, *, text="原文" * 300, args=None, error=False, name="read_chapter"):
        return [AssistantMessage(content=[ToolCall(id=i, name=name, arguments=args or {})],
                                 stop_reason=StopReason.TOOL_USE),
                ToolResultMessage(tool_call_id=i, tool_name=name, content=[TextContent(text=text)], is_error=error)]

    raw = [UserMessage(content="编排"), *read("a"), *read("b"), *read("c", text="修改后" * 300),
           *read("d", args={"chapter_id": "other"}), *read("e", error=True),
           *read("f", name="stage_plot_graph"), *read("g", name="stage_plot_graph")]
    view = _workflow_request_view(raw, _plan())
    assert len(view) == len(raw)
    assert view[4].tool_call_id == "b" and "相同" in view[4].content[0].text
    assert view[2] == raw[2] and view[5:] == raw[5:]
    assert raw[4].content == raw[2].content


@pytest.mark.parametrize("reverse", [True, False])
def test_parallel_body_and_blueprint_keep_one_verified_copy_of_the_adopted_outline(reverse):
    from backend.agent_runtime.runner import _workflow_request_view

    beats = [{"action": "送走陈婶，沿折痕折信。" * 60}]
    scope = {"scope_key": "chapter:c", "alignment": "adopted", "adopted_revision_id": "v",
             "content": {"scene_beats": beats, "goals": ["拆信"]}, "target": {"current_content_hash": "hash"}}
    chapter = {"id": "c", "contract": {"goals": ["拆信"], "custom": "保留",
               "blueprint": {"schema_version": 1, "adopted_revision_id": "v", "scene_beats": beats}}}
    calls = [ToolCall(id="b", name="read_blueprint", arguments={}), ToolCall(id="c", name="read_chapter", arguments={})]
    if reverse:
        calls.reverse()

    def check(blueprint, *, failed=False):
        batch = [UserMessage(content="编排"), AssistantMessage(content=calls, stop_reason=StopReason.TOOL_USE)]
        for call in calls:
            data = blueprint if call.id == "b" else {"chapter": chapter, "content": "正文", "withheld": []}
            batch.append(ToolResultMessage(
                tool_call_id=call.id, tool_name=call.name, is_error=failed and call.id == "b",
                content=[TextContent(text=json.dumps(data, ensure_ascii=False))],
            ))
        view = _workflow_request_view(batch, _plan())
        assert view[2 + reverse] == batch[2 + reverse]
        assert beats[0]["action"] in batch[3 - reverse].content[0].text
        return json.loads(view[3 - reverse].content[0].text)

    result = check(scope)
    assert result["content"] == "正文" and result["chapter"]["contract"]["custom"] == "保留"
    assert "scene_beats" not in str(result) and "read_blueprint" in str(result)
    for delta in ({"scope_key": "chapter:other"}, {"adopted_revision_id": "old"}, {"alignment": "changed"},
                  {"content": {**scope["content"], "goals": ["改了"]}}, {"content": {}}):
        assert check({**scope, **delta})["chapter"] == chapter
    assert check(scope, failed=True)["chapter"] == chapter
    chapter["contract"]["blueprint"]["goals"] = ["额外记录"]
    assert check(scope)["chapter"] == chapter
