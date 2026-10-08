from __future__ import annotations

import json
from types import SimpleNamespace

from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall, ToolResultMessage, UserMessage
from backend.agent_runtime.resume_messages import assemble_resume_messages


ANSWER = "由作者决定：让她追查灯塔"


def _text(message: ToolResultMessage) -> str:
    return "".join(str(getattr(item, "text", "")) for item in message.content)


def _mixed_checkpoint():
    read = ToolCall(id="read-1", name="read_file", arguments={"path": "chapter.md"})
    write = ToolCall(id="write-1", name="write_file", arguments={"path": "chapter.md"})
    question = ToolCall(id="question-1", name="ask_user_question", arguments={"question": "追查哪条线？"})
    return SimpleNamespace(
        messages=(
            UserMessage(content="继续这一章"),
            AssistantMessage(content=[read, write, question], stop_reason=StopReason.TOOL_USE),
            ToolResultMessage(
                tool_call_id="read-1",
                tool_name="read_file",
                content=[TextContent(text='{"path":"chapter.md","content":"旧章节正文"}')],
                details={"kind": "ok"},
            ),
            ToolResultMessage(
                tool_call_id="write-1",
                tool_name="write_file",
                content=[TextContent(text="等待作者批准")],
                details={"storyide_suspend": {"kind": "approval"}},
            ),
            ToolResultMessage(
                tool_call_id="question-1",
                tool_name="ask_user_question",
                content=[TextContent(text="等待作者回答")],
                details={"storyide_suspend": {"kind": "question"}},
            ),
        ),
        tool_calls=(read, write, question),
        executed_tool_call_ids=("read-1",),
    )


def test_assembles_one_terminal_result_per_call_and_never_replays_or_reasks():
    checkpoint = _mixed_checkpoint()
    interactions = [
        {
            "tool_call_id": "write-1",
            "tool_name": "write_file",
            "kind": "approval",
            "status": "resolved",
            "decision": {"approved": True},
        },
        {
            "tool_call_id": "question-1",
            "tool_name": "ask_user_question",
            "kind": "question",
            "status": "resolved",
            "args": {"question": "追查哪条线？"},
            "decision": {"answer": ANSWER},
        },
    ]

    assembled = assemble_resume_messages(
        checkpoint=checkpoint,
        operations=[],
        interactions=interactions,
    )

    assert assembled.blocked_reasons == ()
    assert [call.id for call in assembled.execute_calls] == ["write-1"]
    assert [message.tool_call_id for message in assembled.terminal_results] == ["read-1", "question-1"]
    assert _text(assembled.terminal_results[0]) == '{"path":"chapter.md","content":"旧章节正文"}'
    question_result = assembled.terminal_results[1]
    assert question_result.is_error is False
    assert _text(question_result).count(ANSWER) == 1
    assert ANSWER in json.loads(_text(question_result))["answer"]
    assert not any(
        isinstance(message, ToolResultMessage)
        and message.tool_call_id in {"read-1", "write-1", "question-1"}
        for message in assembled.transcript
    )


def test_unresolved_or_unknown_operation_blocks_the_whole_batch():
    checkpoint = _mixed_checkpoint()
    unresolved = assemble_resume_messages(
        checkpoint=checkpoint,
        operations=[],
        interactions=[
            {
                "tool_call_id": "write-1",
                "tool_name": "write_file",
                "kind": "approval",
                "status": "pending",
            },
            {
                "tool_call_id": "question-1",
                "tool_name": "ask_user_question",
                "kind": "question",
                "status": "resolved",
                "decision": {"answer": ANSWER},
            },
        ],
    )
    unknown = assemble_resume_messages(
        checkpoint=checkpoint,
        operations=[{"tool_call_id": "write-1", "status": "outcome_unknown"}],
        interactions=[
            {
                "tool_call_id": "write-1",
                "tool_name": "write_file",
                "kind": "approval",
                "status": "resolved",
                "decision": {"approved": True},
            },
            {
                "tool_call_id": "question-1",
                "tool_name": "ask_user_question",
                "kind": "question",
                "status": "resolved",
                "decision": {"answer": ANSWER},
            },
        ],
    )

    assert unresolved.execute_calls == ()
    assert unresolved.blocked_reasons
    assert unknown.execute_calls == ()
    assert any("unknown" in reason for reason in unknown.blocked_reasons)


def test_multiple_questions_and_approvals_keep_call_order_and_answer_once():
    calls = (
        ToolCall(id="read", name="read_file", arguments={"path": "chapter.md"}),
        ToolCall(id="write-a", name="write_file", arguments={"path": "a.md"}),
        ToolCall(id="write-b", name="write_file", arguments={"path": "b.md"}),
        ToolCall(id="question-a", name="ask_user_question", arguments={"question": "追查哪条线？"}),
        ToolCall(id="question-b", name="ask_user_question", arguments={"question": "由谁先行动？"}),
    )
    checkpoint = SimpleNamespace(
        messages=(
            UserMessage(content="继续这一章"),
            AssistantMessage(content=list(calls), stop_reason=StopReason.TOOL_USE),
            ToolResultMessage(
                tool_call_id="read", tool_name="read_file", content=[TextContent(text="原稿")],
            ),
            *(
                ToolResultMessage(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    content=[TextContent(text="等待作者决定")],
                    details={"storyide_suspend": {"kind": "approval" if call.name == "write_file" else "question"}},
                )
                for call in calls[1:]
            ),
        ),
        tool_calls=calls,
        executed_tool_call_ids=("read",),
    )
    interactions = [
        {"tool_call_id": "question-b", "kind": "question", "status": "resolved", "decision": {"answer": "她先行动"}},
        {"tool_call_id": "write-b", "kind": "approval", "status": "resolved", "decision": {"approved": True}},
        {"tool_call_id": "question-a", "kind": "question", "status": "resolved", "decision": {"answer": "追查灯塔"}},
        {"tool_call_id": "write-a", "kind": "approval", "status": "resolved", "decision": {"approved": True}},
    ]

    assembled = assemble_resume_messages(checkpoint=checkpoint, operations=[], interactions=interactions)

    assert assembled.blocked_reasons == ()
    assert [call.id for call in assembled.execute_calls] == ["write-a", "write-b"]
    assert [message.tool_call_id for message in assembled.terminal_results] == ["read", "question-a", "question-b"]
    answers = {
        message.tool_call_id: json.loads(_text(message))["answer"]
        for message in assembled.terminal_results
        if message.tool_call_id.startswith("question-")
    }
    assert answers == {"question-a": "追查灯塔", "question-b": "她先行动"}


def test_reconciled_applied_operation_is_reused_even_if_approval_was_later_denied():
    checkpoint = _mixed_checkpoint()
    assembled = assemble_resume_messages(
        checkpoint=checkpoint,
        operations=[
            {
                "tool_call_id": "write-1",
                "operation_id": "op-write-1",
                "status": "reconciled",
                "result": {"written": "chapter.md", "reconciled_as": "applied"},
            }
        ],
        interactions=[
            {
                "tool_call_id": "write-1",
                "tool_name": "write_file",
                "kind": "approval",
                "status": "resolved",
                "decision": {"approved": False, "reason": "保留原稿"},
            },
            {
                "tool_call_id": "question-1",
                "tool_name": "ask_user_question",
                "kind": "question",
                "status": "resolved",
                "decision": {"answer": ANSWER},
            },
        ],
    )

    assert assembled.execute_calls == ()
    assert [message.tool_call_id for message in assembled.terminal_results] == [
        "read-1", "write-1", "question-1",
    ]
    result = next(message for message in assembled.terminal_results if message.tool_call_id == "write-1")
    assert json.loads(_text(result)) == {
        "written": "chapter.md",
        "reconciled_as": "applied",
    }


def test_failed_operation_becomes_one_error_result_without_retrying_the_write():
    checkpoint = _mixed_checkpoint()
    assembled = assemble_resume_messages(
        checkpoint=checkpoint,
        operations=[
            {
                "tool_call_id": "write-1",
                "operation_id": "op-write-1",
                "status": "failed",
                "error": {"code": "document_conflict"},
            }
        ],
        interactions=[
            {
                "tool_call_id": "write-1",
                "tool_name": "write_file",
                "kind": "approval",
                "status": "resolved",
                "decision": {"approved": True},
            },
            {
                "tool_call_id": "question-1",
                "tool_name": "ask_user_question",
                "kind": "question",
                "status": "resolved",
                "decision": {"answer": ANSWER},
            },
        ],
    )

    failed = next(message for message in assembled.terminal_results if message.tool_call_id == "write-1")
    assert failed.is_error is True
    assert json.loads(_text(failed))["error"]["code"] == "document_conflict"
    assert "write-1" not in {call.id for call in assembled.execute_calls}
