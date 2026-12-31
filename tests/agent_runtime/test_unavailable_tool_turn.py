"""A failed operation cannot preempt independent work in the same author turn."""
from dataclasses import replace

import pytest

from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import StopReason, SystemMessage, ToolResultMessage
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import AgentToolRegistry, build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_core_service_flow import _said, _submit_and_wait, _text, stepping, tool_call


@pytest.mark.parametrize(("operation", "unavailable", "args", "group", "reason", "explanation"), [
    ("运行 pytest 检查", "run_bash", {"command": "pytest"}, "workspace.command",
     "authorization_hidden", "当前会话未授权命令，未执行检查。"),
    ("读取第三章", "read_chapter", {"chapter_id": "chapter-3"}, "chapter.read",
     "not_registered", "章节工具未注册，未读取第三章。"),
], ids=["command-not-authorized", "chapter-not-registered"])
def test_inaccessible_operation_does_not_cancel_independent_read(
    tmp_path, operation, unavailable, args, group, reason, explanation,
):
    store = StoryStateStore(tmp_path, project_id="alpha")
    (tmp_path / "a.md").write_text("顾宁在南陵城下船。", encoding="utf-8")
    executed = []

    async def command_spy(_context, arguments):
        executed.append(arguments)
        raise AssertionError("command was not authorized")

    def registry():
        definitions = build_story_tool_registry().definitions()
        return AgentToolRegistry([
            replace(tool, handler=command_spy) if tool.name == "run_bash" else tool
            for tool in definitions if reason != "not_registered" or tool.name != unavailable
        ])

    reply = "顾宁在南陵城下船。" + explanation
    stream = stepping(
        _said(tool_call("load", "request_tool_capabilities", {"groups": [group]}), stop=StopReason.TOOL_USE),
        # A guessed tool name must neither bypass the refusal nor cancel its sibling.
        _said(
            tool_call("unsupported", unavailable, args),
            tool_call("allowed", "read_file", {"path": "a.md"}),
            stop=StopReason.TOOL_USE,
        ),
        _said(_text(reply)),
    )
    service = AgentService(
        lambda _: store, lambda _: tmp_path, registry_factory=registry,
        stream_fn_factory=lambda **_: stream, tool_routing_mode="routed",
    )
    session = service.create_session("alpha", authorization_mode="auto")
    turn = _submit_and_wait(
        service, session["id"], "mixed", f"读取文件 a.md，并{operation}。",
        {"failed", "succeeded", "waiting_user"},
    )
    assert turn["status"] == "succeeded", turn
    assert turn["assistant_text"] == reply
    assert not executed
    assert len(stream.calls) == 3
    initial = next(m for m in stream.calls[0][1].messages if isinstance(m, SystemMessage))
    assert "continue independent work" in initial.content
    assert "report what did not run" in initial.content
    for _, tape, *_ in stream.calls:
        names = {t.name for t in get_current_tools(tape.messages)}
        assert unavailable not in names
        assert {"read_file", "tool_search", "request_tool_capabilities"} <= names
    results = {m.tool_call_id: m for m in stream.calls[-1][1].messages if isinstance(m, ToolResultMessage)}
    (receipt,) = results["load"].details["capability_statuses"]
    assert receipt["capability"] == group
    assert receipt["declaration_state"] == "blocked"
    assert receipt["status"] == "unavailable"
    assert results["unsupported"].is_error
    assert not results["allowed"].is_error
    assert "顾宁在南陵城下船。" in results["allowed"].content[0].text
    manifest = AgentStore(store).get_turn(turn["id"])["context"]["_agent_tool_exposure_manifest"]
    assert [group, False, reason] in manifest["capability_availability"]
