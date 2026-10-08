"""AW11 production-boundary integration for author-controlled profile adoption."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_core.types import AssistantMessage, StopReason, TextContent, ToolCall, ToolResultMessage
from backend.agent_service import AgentService
from backend.agent_core.messages import content_text
from backend.agent_memory import AgentMemoryStore
from backend.agent_tool_contracts import AgentToolContext
from backend.story_documents import ChapterDocumentAdapter
from backend.story_job_worker import StoryJobWorker
from backend.story_narrative import NarrativeStore
from backend.story_knowledge import sync_story_record
from backend.story_material_candidates import apply_selection, preview_candidate
from backend.story_material_operations import get_operation
from backend.story_state import StoryStateStore
from backend.agent_tools import build_story_tool_registry

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core_script import CoreScript  # noqa: E402


class _ReadThenStage(CoreScript):
    """Controlled stream that follows the real read-before-write plan gate."""

    def __init__(self, entity_id: str, entity_revision: str, proposed: str) -> None:
        super().__init__(output_text="人物档案建议已暂存，等待作者检查。")
        self.entity_id = entity_id
        self.entity_revision = entity_revision
        self.proposed = proposed
        self.requested = []

    def _next_message(self, context):
        answered = sum(isinstance(item, ToolResultMessage) for item in context.messages)
        if answered == 0:
            self.requested.append("get_material_detail")
            return AssistantMessage(
                content=[ToolCall(id="aw11-read", name="get_material_detail", arguments={"entity_id": self.entity_id})],
                stop_reason=StopReason.TOOL_USE,
            )
        if answered == 1:
            self.requested.append("stage_material_change")
            return AssistantMessage(
                content=[
                    ToolCall(
                        id="aw11-stage",
                        name="stage_material_change",
                        arguments={
                            "entity_id": self.entity_id,
                            "source_revision": self.entity_revision,
                            "changes": {"profile": {"builtin:appearance": self.proposed}},
                            "reason": "补充人物档案",
                        },
                    )
                ],
                stop_reason=StopReason.TOOL_USE,
            )
        if answered == 2:
            self.requested.append("list_pending_proposals")
            return AssistantMessage(
                content=[ToolCall(id="aw11-verify", name="list_pending_proposals", arguments={})],
                stop_reason=StopReason.TOOL_USE,
            )
        return AssistantMessage(
            content=[TextContent(text=self.output_text)], stop_reason=StopReason.STOP
        )


async def _wait_turn(service: AgentService, session_id: str, turn_id: str) -> dict:
    for _ in range(500):
        turn = next(
            row
            for row in service.timeline("alpha", session_id)["turns"]
            if row["id"] == turn_id
        )
        if turn["status"] in {"succeeded", "failed", "cancelled"}:
            return turn
        await asyncio.sleep(0.01)
    raise AssertionError(f"turn {turn_id} did not settle")


def test_agent_core_stages_profile_candidate_then_author_adopts_one_real_commit(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    entity = story.create_entity(kind="character", name="林默", summary="旧简介")
    entity_id = entity["id"]
    story.update_character_profile(
        entity_id, {"appearance": "旧外貌"}, expected_revision_id=entity["revision_id"]
    )
    sync_story_record(notes, story, "entity", story.get_entity(entity_id))
    entity = story.get_entity(entity_id)
    proposed = "候选外貌-只在提案中"
    stream = _ReadThenStage(entity["id"], entity["revision_id"], proposed)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def run_turn():
        submitted = await service.submit_message(
            "alpha", session["id"], request_id="aw11-profile-adoption", content="补充林默的外貌资料"
        )
        turn = await _wait_turn(service, session["id"], submitted.turn["id"])
        return submitted, turn

    submitted, turn = asyncio.run(run_turn())
    assert turn["status"] == "succeeded", turn
    assert stream.requested == [
        "get_material_detail",
        "stage_material_change",
        "list_pending_proposals",
    ]

    proposals = [row for row in story.list_proposals(status="pending") if row["kind"] == "material_update"]
    assert len(proposals) == 1
    proposal = proposals[0]
    assert proposal["payload"]["entity_id"] == entity["id"]
    assert story.get_entity(entity["id"])["summary"] == "旧简介"
    assert story.get_character_profile(entity["id"])["profile"]["appearance"] == "旧外貌"

    # Assert the actual CoreHarness transcript carried a result, and that the proposal tool result
    # identifies the pending candidate without returning its full proposed value.
    tool_results = [
        message
        for call in stream.calls
        for message in call.messages
        if isinstance(message, ToolResultMessage)
    ]
    staged_result = next(message for message in tool_results if message.tool_name == "stage_material_change")
    detail_result = next(message for message in tool_results if message.tool_name == "get_material_detail")
    verified_result = next(message for message in tool_results if message.tool_name == "list_pending_proposals")
    staged_text = content_text(staged_result.content)
    detail_text = content_text(detail_result.content)
    verified_text = content_text(verified_result.content)
    assert proposal["id"] in staged_text
    assert "pending" in staged_text
    assert proposed not in staged_text
    assert "旧外貌" in detail_text
    assert proposal["id"] in verified_text
    assert submitted.turn["id"] == turn["id"]

    preview = preview_candidate(story, proposal["id"], notes_root=notes)
    adopted = apply_selection(
        story,
        proposal["id"],
        ["builtin:appearance"],
        preview["entity_revision"],
        preview["preview_hash"],
        "aw11-profile-apply-once",
        notes_root=notes,
    )

    assert adopted["story_commit_id"]
    assert story.get_proposal(proposal["id"])["status"] == "committed"
    assert story.get_character_profile(entity["id"])["profile"]["appearance"] == proposed
    assert len(story.list_commits()) == 1
    source_path = story.get_entity(entity["id"])["metadata"]["story_rule_source"]["document_path"]
    assert proposed in (notes / source_path).read_text(encoding="utf-8")
    receipt = get_operation(story, "aw11-profile-apply-once")
    assert receipt["status"] == "completed"
    assert receipt["result"]["story_commit_id"] == adopted["story_commit_id"]


def test_queued_narrative_run_keeps_agent_memory_out_of_story_context(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    vault = tmp_path / "vault"
    story = StoryStateStore(vault, project_id="alpha")
    chapter = ChapterDocumentAdapter(notes, story).create(
        note_path="第一章.md",
        title="第一章",
        content="雾从河面升起。",
        status="drafting",
    )
    memory = AgentMemoryStore(story)
    memory.replace_short_term("# Agent 工作记忆\n\n排队前记忆。")
    preference = memory.propose_long_term(kind="preference", content="已确认的长期写作偏好。")
    memory.activate_long_term(preference["id"], expected_revision=1)
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-narrative",
        turn_id="turn-parent",
        run_id="run-parent",
        attempt_id="attempt-parent",
        store=story,
        notes_root=notes,
        context_snapshot={
            "chapter_id": chapter["id"],
            "scope": "author",
            "scene": "chapter_generation",
            "query": "长期写作偏好",
        },
    )
    create_run = build_story_tool_registry().get("create_story_narrative_run")
    created = asyncio.run(
        create_run.handler(
            context,
            create_run.args_model(chapter_id=chapter["id"], kind="draft"),
        )
    )
    stored = NarrativeStore(story, notes_root=notes).get_run(
        created["run"]["id"], sync_job=False
    )
    assert "排队前记忆" not in stored["context_manifest"]["model_input"]
    assert "已确认的长期写作偏好" not in stored["context_manifest"]["model_input"]
    frozen_story_context = stored["context_manifest"]

    memory.replace_short_term("# Agent 工作记忆\n\n父对话在子任务排队后更新了记忆。")
    stale = StoryJobWorker(story, notes_root=notes)._narrative_context_error(stored["job"])

    assert stale is None
    assert NarrativeStore(story, notes_root=notes).get_run(
        created["run"]["id"], sync_job=False
    )["context_manifest"] == frozen_story_context
