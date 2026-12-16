"""0.6.0 P08 第 3 片：core event → 产品事件投影。

退出标准不是「能发出事件」，而是**产品那一面看不出引擎换了**：事件类型、载荷键名、状态词
都得跟 `agent_harness.py:776-901` 那条 PydanticAI 路径一致，因为 `_record_harness_event` →
`agent_store.append_event` → SSE 这一整条现网管线要原样吃它。所以这里最贵的几条是：

* 载荷键集合按 harness 抄，不自创一套（键名变了浏览器与时间线就读不到）；
* `ToolExecutionStart.args` / `ToolExecutionEnd.result` 在 core 里是**同一个对象**（P04 §5
  点名的引用问题），投影必须拷 —— 否则事件入队之后被改，公开时间线会说谎；
* provider 原生帧（`MessageUpdate.assistant_message_event`）和续传签名不外发；有界 `thinking` 文本
  通过独立产品事件提供给作者查看；
* usage 缺失记 `None`，不许伪造 0（计划 line 102）；
* 终态不粉饰：core 把失败编码成 `stop_reason=error|aborted` 的消息，投影必须把它变成
  `run_failed`/`run_canceled`，不能跟着 `agent_end` 一起变成成功。
"""

from __future__ import annotations

import json

import pytest

from backend.agent_core.events import (
    AgentEnd,
    MessageEnd,
    MessageUpdate,
    ToolExecutionEnd,
    ToolExecutionStart,
    ToolExecutionUpdate,
    TurnStart,
)
from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ThinkingContent,
    ToolResultMessage,
    Usage,
)
from backend.agent_runtime.event_projection import EventProjector
from backend.agent_runtime.tools import SUSPEND_KEY

# 抄自 `agent_harness.py:776-901`：投影必须落在同一套词汇上，不是另起一套。
HARNESS_KEYS = {
    "tool_requested": {"tool_name", "tool_call_id", "args"},
    "tool_finished": {"tool_name", "tool_call_id", "outcome", "result", "error"},
    "assistant_message_delta": {"text_delta"},
    "assistant_thinking_delta": {"activity", "thinking_delta"},
    "approval_required": {"approvals"},
    "user_question_required": {"calls"},
    "run_usage": {
        "requests",
        "tool_calls",
        "input_tokens",
        "cache_read_tokens",
        "output_tokens",
        "total_tokens",
        "cost",
        "duration_ms",
    },
}


def test_the_projector_emits_the_harness_vocabulary_not_a_new_one():
    projector = EventProjector()
    events = []
    events += projector.project(
        ToolExecutionStart(tool_call_id="c1", tool_name="read_chapter", args={"chapter_id": "ch1"})
    )
    events += projector.project(
        ToolExecutionEnd(tool_call_id="c1", tool_name="read_chapter", result={"ok": True}, is_error=False)
    )
    events += projector.project(
        MessageUpdate(
            message=AssistantMessage(content=[TextContent(text="第一段")]),
            assistant_message_event={"type": "text_delta", "text_delta": "第一段", "partial": None},
        )
    )

    assert [event.type for event in events] == ["tool_requested", "tool_finished", "assistant_message_delta"]
    for event in events:
        assert set(event.payload) == HARNESS_KEYS[event.type], f"{event.type} 的键名漂了"


def test_tool_argument_and_result_objects_are_copied_not_aliased():
    """P04 §5 点名的引用问题：core 发的是活对象，事件却要在队列里活到落库之后。"""
    projector = EventProjector()
    args = {"path": "a.md", "content": "作者批准的那一版"}
    result = {"after_hash": "before-any-change"}

    started = projector.project(ToolExecutionStart(tool_call_id="c1", tool_name="write_file", args=args))[0]
    ended = projector.project(ToolExecutionEnd(tool_call_id="c1", tool_name="write_file", result=result, is_error=False))[0]

    args["content"] = "被改过了"
    result["after_hash"] = "tampered"

    assert started.payload["args"] == {"path": "a.md", "content": "作者批准的那一版"}
    assert ended.payload["result"] == {"after_hash": "before-any-change"}
    assert json.dumps(ended.payload, ensure_ascii=False, default=str)  # 事件必须是可序列化的 plain data


def test_a_shell_result_carrying_no_text_at_all_still_sends_nothing_internal():
    """外壳里一个字都没有时，外发的必须是空对象 —— 不是外壳，也不是它的 repr。

    这条分支在 StoryIDE 现有工具上造不出来（handler 回 dict 就一定有 JSON 文字），但投影器的
    职责是「无论 core 递来什么，公开载荷都不许带内部表示」，所以由事件形状本身钉住；
    摘掉它的变异是电池 E13。
    """
    projector = EventProjector()
    shell = {"content": [], "details": {"chapter_id": "ch1"}, "usage": {"input": 12}, "terminate": False}

    ended = projector.project(
        ToolExecutionEnd(tool_call_id="c1", tool_name="read_chapter", result=shell, is_error=False)
    )[0]

    assert ended.payload["result"] == {}
    wire = json.dumps(ended.payload, ensure_ascii=False, default=str)
    for marker in ("terminate", "usage", "details", "content"):
        assert marker not in wire, f"内部表示外发了：{wire}"


def test_the_sanitizer_is_reused_not_reimplemented():
    """投影不许自带一份截断/上限 —— 那是第二份真相，会跟 `_record_harness_event` 不一致。"""
    import inspect

    from backend.agent_limits import bounded_value
    from backend.agent_runtime import event_projection as module

    source = inspect.getsource(module)
    assert "bounded_value(" in source, "另开一个上限就是第二份真相"

    projector = EventProjector()
    huge = "x" * 40_000
    event = projector.project(
        ToolExecutionStart(tool_call_id="c1", tool_name="read_file", args={"blob": huge})
    )[0]
    assert event.payload is not None
    assert len(json.dumps(event.payload["args"], ensure_ascii=False, default=str)) <= 4_500
    # 同一把尺子、同一个入口：投影的结果必须等于直接调用 `bounded_value` 的结果。
    assert event.payload["args"] == bounded_value({"blob": huge}, 4_000)


def test_thinking_is_projected_as_bounded_author_text_without_provider_frames_or_signatures():
    projector = EventProjector()

    streamed = projector.project(
        MessageUpdate(
            message=AssistantMessage(content=[ThinkingContent(thinking="内部推理", thinking_signature="sig-1")]),
            assistant_message_event={
                "type": "thinking_delta",
                "thinking_delta": "内部推理",
                "signature": "sig-1",
            },
        )
    )
    after_end = projector.project(
        MessageEnd(message=AssistantMessage(content=[ThinkingContent(thinking="内部推理"), TextContent(text="可见的话")]))
    )

    # 另一种形状：厂商帧同时带 thinking 与 text_delta 字段。判据必须是**帧类型**，
    # 不是「这个键恰好没值」—— 否则换一家厂商就漏。
    echoed_projector = EventProjector()
    echoed = echoed_projector.project(
        MessageUpdate(
            message=AssistantMessage(content=[]),
            assistant_message_event={"type": "thinking_delta", "thinking_delta": "内部推理", "text_delta": "内部推理"},
        )
    )
    echoed_after_end = echoed_projector.project(MessageEnd(message=AssistantMessage(content=[])))
    assert [event.type for event in streamed] == ["assistant_thinking_delta"]
    assert streamed[0].payload == {"activity": "thinking", "thinking_delta": "内部推理"}
    assert after_end == [], "已经流出的 reasoning 不应在消息结束时重播"
    assert [event.type for event in echoed] == ["assistant_thinking_delta"]
    assert echoed[0].payload == {"activity": "thinking", "thinking_delta": "内部推理"}, "只外发专用思考增量，不把帧字段转发"
    assert echoed_after_end == []
    blob = json.dumps([event.payload for event in streamed + echoed], ensure_ascii=False)
    assert "内部推理" in blob and "sig-1" not in blob and '"text_delta"' not in blob and '"signature"' not in blob


def test_thinking_projection_splits_each_event_at_512_chars_and_caps_run_at_80000():
    projector = EventProjector()
    events = projector.project(
        MessageUpdate(
            message=AssistantMessage(content=[]),
            assistant_message_event={"type": "thinking_delta", "thinking_delta": "x" * 80_500},
        )
    )

    deltas = [str(event.payload["thinking_delta"]) for event in events]
    assert len(events) == 157
    assert all(len(delta) <= 512 for delta in deltas)
    assert "".join(deltas) == "x" * 80_000


def test_tool_partials_have_no_public_event_type_today():
    """没有对应的产品事件类型就不硬造一个：宁可显式丢弃，也不要发明浏览器读不到的事件。"""
    projector = EventProjector()

    assert projector.project(
        ToolExecutionUpdate(tool_call_id="c1", tool_name="run_bash", args={}, partial_result={"chunk": "x"})
    ) == []


def test_usage_that_was_not_reported_stays_unknown_instead_of_becoming_zero():
    projector = EventProjector()
    projector.note_request(Usage())  # 厂商一个 token 都没报

    usage = projector.project(AgentEnd(messages=()))
    assert [event.type for event in usage] == ["run_usage"]
    payload = usage[0].payload
    assert payload["input_tokens"] is None and payload["output_tokens"] is None
    assert payload["total_tokens"] is None and payload["cost"] is None
    assert payload["requests"] == 1, "请求次数是宿主事实，不依赖厂商报不报 usage"


def test_usage_totals_sum_across_requests_and_a_partial_field_becomes_unknown():
    """请求数与工具调用数是宿主事实；token/费用是厂商事实 —— 有任何一次没报，总数就是未知。

    把「只报了一次」的下界当总数交给宿主，等于伪造一次计费与预算事实（计划 §4.2）。
    """
    projector = EventProjector()
    projector.note_request(Usage(input=100, output=20, total_tokens=120, cost="0.01"))
    projector.note_request(Usage(input=50, output=10, total_tokens=60))

    payload = projector.project(AgentEnd(messages=()))[0].payload

    assert (payload["input_tokens"], payload["output_tokens"], payload["total_tokens"]) == (150, 30, 180)
    assert payload["requests"] == 2
    assert payload["cost"] is None, "第二次请求没报 cost：0.01 只是下界，不能当总数"

    complete = EventProjector()
    complete.note_request(Usage(input=100, output=20, total_tokens=120, cost="0.01"))
    complete.note_request(Usage(input=50, output=10, total_tokens=60, cost="0.02"))
    assert complete.usage_payload()["cost"] == "0.03"


def test_cache_read_tokens_are_reported_and_unknown_when_any_request_omits_them():
    projector = EventProjector()
    projector.note_request(Usage(input=100, output=20, cache_read=80, total_tokens=120))

    assert projector.usage_payload()["cache_read_tokens"] == 80

    partial = EventProjector()
    partial.note_request(Usage(input=100, output=20, cache_read=80, total_tokens=120))
    partial.note_request(Usage(input=50, output=10, total_tokens=60))

    assert partial.usage_payload()["cache_read_tokens"] is None


def test_terminal_states_are_not_flattened_into_success():
    """core 把失败编码成终态消息；投影必须把它变成 run_failed/run_canceled。"""
    failed = EventProjector().project(
        AgentEnd(
            messages=(
                AssistantMessage(
                    content=[TextContent(text="半截回答")],
                    stop_reason=StopReason.ERROR,
                    error_message="ProviderTimeout: 上游没在期限内回",
                    usage=Usage(),
                ),
            )
        )
    )
    canceled = EventProjector().project(
        AgentEnd(messages=(AssistantMessage(stop_reason=StopReason.ABORTED, error_message="RunCancelled: cancelled"),))
    )

    assert [event.type for event in failed] == ["run_failed"]
    assert failed[0].status == "failed"
    assert failed[0].payload["code"] == "ProviderTimeout"
    assert failed[0].payload["partial_text"] == "半截回答"
    assert failed[0].payload["retryable"] is True
    assert [event.type for event in canceled] == ["run_canceled"]
    assert canceled[0].status == "canceled"


def test_a_clean_agent_end_emits_usage_and_leaves_success_to_the_service():
    projector = EventProjector()
    projector.note_request(Usage(input=1, output=1, total_tokens=2))

    events = projector.project(
        AgentEnd(messages=(AssistantMessage(content=[TextContent(text="完成")], stop_reason=StopReason.STOP),))
    )

    assert [event.type for event in events] == ["run_usage"], "成功由 finalize_success 落，投影不许自己宣布成功"


def test_a_suspension_becomes_the_right_waiting_event():
    projector = EventProjector()

    question = projector.project(
        ToolExecutionEnd(
            tool_call_id="c1",
            tool_name="ask_user_question",
            result={
                "content": [TextContent(text="等待作者回答后继续。")],
                "details": {"kind": "deferred", SUSPEND_KEY: {"question": "往哪走？", "options": ["A", "B"]}},
            },
            is_error=False,
        )
    )
    approval = projector.project(
        ToolExecutionEnd(
            tool_call_id="c2",
            tool_name="write_file",
            result={
                "content": [TextContent(text="等待作者批准。")],
                "details": {"kind": "deferred", SUSPEND_KEY: {"kind": "approval", "args": {"path": "a.md"}}},
            },
            is_error=False,
        )
    )

    assert [event.type for event in question] == ["user_question_required"]
    assert set(question[0].payload) == HARNESS_KEYS["user_question_required"]
    assert question[0].payload["calls"][0]["metadata"] == {"question": "往哪走？", "options": ["A", "B"]}
    assert [event.type for event in approval] == ["approval_required"]
    assert approval[0].payload["approvals"][0]["tool_call_id"] == "c2"


def test_a_rejected_call_that_drifted_becomes_approval_stale():
    """`approval_stale` 是产品事件词汇里的一个，别把它降级成普通 tool_finished。"""
    projector = EventProjector()

    events = projector.project(
        ToolExecutionEnd(
            tool_call_id="c1",
            tool_name="write_file",
            result={"content": [TextContent(text="approval_stale: approved preview is stale")], "details": {}},
            is_error=True,
        )
    )

    assert [event.type for event in events] == ["tool_finished", "approval_stale"]
    assert events[0].payload["outcome"] == "failed" and events[0].status == "failed"
    assert events[1].payload["code"] == "approval_stale"


def test_turn_bookkeeping_counts_model_requests_and_tool_calls():
    projector = EventProjector()
    projector.note_request(Usage())
    projector.project(ToolExecutionStart(tool_call_id="c1", tool_name="read_chapter", args={}))
    projector.note_request(Usage())

    payload = projector.project(AgentEnd(messages=()))[0].payload

    assert payload["requests"] == 2
    assert payload["tool_calls"] == 1


def test_an_unknown_core_event_is_refused_rather_than_silently_dropped():
    """以后 core 加一种事件而投影没跟上时，要在这里炸，而不是让浏览器少一段。"""
    class NewCoreEvent:
        type = "branch_merged"

    with pytest.raises(ValueError, match="branch_merged"):
        EventProjector().project(NewCoreEvent())


def test_the_delta_payload_carries_only_the_text_it_was_given():
    """`MessageUpdate.message` 是活的 partial（带 usage、thinking），事件里只许有那一句增量。"""
    projector = EventProjector()
    partial = AssistantMessage(content=[TextContent(text="一段")], usage=Usage(input=1))

    events = projector.project(
        MessageUpdate(message=partial, assistant_message_event={"type": "text_delta", "text_delta": "一段"})
    )

    assert events[0].payload == {"text_delta": "一段"}


def test_the_projector_buffers_nothing_so_the_service_coalescer_stays_unique(tmp_path):
    """现网在 `_record_harness_event` 里按 1,024 字符合并增量；投影再合一次就是两个合并器。

    这条是 perf §3.8 那条预算（长回答合并帧数不得变少）能继续成立的前提：投影视角里
    每一帧文字增量都恰好出来一次，既不合也不丢。
    """
    projector = EventProjector()
    frames = []
    for index in range(3_120):
        frames += projector.project(
            MessageUpdate(
                message=AssistantMessage(content=[]),
                assistant_message_event={"type": "text_delta", "text_delta": "字"},
            )
        )

    assert len(frames) == 3_120
    assert "".join(event.payload["text_delta"] for event in frames) == "字" * 3_120
    assert sum(len(event.payload["text_delta"]) for event in frames) == 3_120


def test_run_started_and_model_started_stay_service_events():
    """这两个是宿主在 claim/起模型时发的，投影重复发就会让时间线出现两次 run_started。"""
    projector = EventProjector()

    assert projector.project(TurnStart()) == []


def test_apply_story_proposals_projects_partial_business_results_without_claiming_completion():
    event = EventProjector().project(
        ToolExecutionEnd(
            tool_call_id="apply-1",
            tool_name="apply_story_proposals",
            result={
                "project_id": "alpha",
                "applied": [
                    {"proposal_id": "proposal-a", "kind": "entity_update", "status": "committed", "commit_id": "commit-a"},
                    {"proposal_id": "proposal-b", "kind": "entity_update", "status": "already_committed"},
                ],
                "failed": {"proposal_id": "proposal-c", "code": "proposal_conflict"},
                "requested_count": 4,
                "committed_count": 1,
                "already_committed_count": 1,
                "failed_count": 1,
                "not_attempted_proposal_ids": ["proposal-d"],
                "complete": False,
            },
            is_error=False,
        )
    )[0]

    summary = event.payload["result"]["business_result"]
    assert summary == {
        "schema_version": 1,
        "kind": "story_proposal_apply",
        "state": "partial",
        "requested_count": 4,
        "committed_count": 1,
        "already_committed_count": 1,
        "failed_count": 1,
        "not_attempted_count": 1,
        "complete": False,
        "applied": [
            {"proposal_id": "proposal-a", "status": "committed", "commit_id": "commit-a"},
            {"proposal_id": "proposal-b", "status": "already_committed", "commit_id": None},
        ],
        "failed": [{"proposal_id": "proposal-c", "code": "proposal_conflict"}],
        "not_attempted_proposal_ids": ["proposal-d"],
    }


def test_apply_story_proposals_distinguishes_already_committed_from_new_writes():
    result = {
        "applied": [{"proposal_id": "proposal-a", "status": "already_committed"}],
        "failed": None,
        "requested_count": 1,
        "committed_count": 0,
        "already_committed_count": 1,
        "failed_count": 0,
        "not_attempted_proposal_ids": [],
        "complete": True,
    }

    summary = EventProjector().project(
        ToolExecutionEnd(tool_call_id="apply-2", tool_name="apply_story_proposals", result=result, is_error=False)
    )[0].payload["result"]["business_result"]

    assert summary["state"] == "complete"
    assert summary["committed_count"] == 0
    assert summary["already_committed_count"] == 1
    assert summary["complete"] is True


@pytest.mark.parametrize(
    "result",
    [
        {"applied": [{"proposal_id": "p1", "status": "committed", "commit_id": "c1"}], "complete": True},
        {
            "applied": [{"proposal_id": "p1", "status": "committed", "commit_id": ""}],
            "failed": None,
            "requested_count": 1,
            "committed_count": 1,
            "already_committed_count": 0,
            "failed_count": 0,
            "not_attempted_proposal_ids": [],
            "complete": True,
        },
    ],
)
def test_apply_story_proposals_inconsistent_or_unproven_result_is_unknown(result):
    summary = EventProjector().project(
        ToolExecutionEnd(tool_call_id="apply-3", tool_name="apply_story_proposals", result=result, is_error=False)
    )[0].payload["result"]["business_result"]

    assert summary["state"] == "unknown"
    assert summary["complete"] is False
