"""Core finish-state contract for complete and length-truncated answers."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_core.types import AssistantMessage, StopReason, TextContent
from backend.agent_tools import AgentToolContext, build_story_tool_registry
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parent / "agent_core"))
from loop_helpers import stepping  # noqa: E402


async def _ignore_event(_event):
    return None


def _context(tmp_path):
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="finish-contract", prompt="继续写")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="test-worker")
    assert attempt is not None
    return AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=story,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="ask",
        operation_journal=journal,
    )


def test_length_answer_is_failed_while_normal_stop_remains_complete(tmp_path):
    context = _context(tmp_path)
    registry = build_story_tool_registry()

    async def run(stop_reason):
        harness = CoreHarness(
            registry,
            stream_fn=stepping(
                AssistantMessage(content=[TextContent(text="可见正文")], stop_reason=stop_reason)
            ),
        )
        return await harness.run(prompt="继续写", context=context, on_event=_ignore_event)

    truncated, complete = asyncio.run(run(StopReason.LENGTH)), asyncio.run(run(StopReason.STOP))

    assert truncated.status == "failed", truncated
    assert truncated.detail["code"] == "output_incomplete", truncated.detail
    assert truncated.output is None
    assert any(
        isinstance(message, AssistantMessage)
        and any(getattr(block, "text", "") == "可见正文" for block in message.content)
        for message in truncated.messages
    )
    assert complete.status == "completed", complete
    assert complete.output == "可见正文"
