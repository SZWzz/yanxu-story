"""Staged-collaboration subagents (Option B): policy, routing, licensing, E2E execution, and zero readonly regression."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_authorization import decide_tool_authorization
from backend.agent_child_policy import (
    DEFAULT_CHILD_POLICY,
    READONLY_DELEGATION_TOOL,
    ChildRequest,
    authorization_payload,
    plan_child_delegation,
    readonly_tool_subset,
)
from backend.agent_contracts import public_child_run
from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
)
from backend.agent_harness import canonical_instructions_for_fingerprint, instructions_for
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_routing import ROUTING_CAPABILITIES, route_agent_tools
from backend.agent_tools import build_story_tool_registry
from backend.licensing_gate import TOOL_FEATURES, capability_for_tool
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import CoreScript  # noqa: E402


EXPECTED_AUTO_PROPOSE_TOOLS = {
    "stage_story_changeset",
    "stage_chapter_draft_segment",
    "finalize_chapter_draft",
    "stage_material_change",
    "stage_entity_change",
    "stage_relationship_change",
    "stage_fact_change",
    "stage_thread_change",
    "stage_chapter_change",
    "stage_semantic_refactor",
    "stage_story_change",
    "stage_blueprint_proposal",
    "stage_style_profile",
}

EXPECTED_ASK_PROPOSE_TOOLS = {
    "stage_story_changeset",
    "stage_chapter_draft_segment",
    "finalize_chapter_draft",
    "stage_material_change",
}

ALWAYS_FORBIDDEN_TOOLS = {
    "write_file",
    "apply_patch",
    "run_bash",
    "write_chapter",
    "manage_chapter",
    "write_entity_change",
    "write_fact_change",
    "write_relationship_change",
    "write_thread_change",
    "write_material_change",
    "manage_skill",
    "apply_story_proposals",
    "reject_story_proposals",
    "stage_story_draft_candidate",
    "stage_story_setting_candidates",
    "refactor_story_semantics",
    "read_file",
    "search_files",
    "list_directory",
    "git_status",
    "git_diff",
    "ask_user_question",
    "ask_story_direction",
    "request_tool_capabilities",
    "delegate_readonly_analysis",
    "delegate_staged_task",
}


def test_staged_tool_subset_respects_allowlist_blacklist_and_authorization_mode() -> None:
    from backend.agent_child_policy import (
        CHILD_PROFILE_READONLY,
        CHILD_PROFILE_STAGED,
        CONTINUE_CHILD_TOOL,
        DEFINE_SUBAGENT_TOOL,
        DELEGATION_TOOLS,
        MANAGE_SUBAGENTS_TOOL,
        SEND_SUBAGENT_MESSAGE_TOOL,
        STAGED_CHILD_PROPOSE_CATEGORIES,
        STAGED_DELEGATION_TOOL,
        staged_tool_subset,
    )

    assert STAGED_DELEGATION_TOOL == "delegate_staged_task"
    assert CONTINUE_CHILD_TOOL == "continue_child_run"
    assert DEFINE_SUBAGENT_TOOL == "define_subagent"
    assert SEND_SUBAGENT_MESSAGE_TOOL == "send_subagent_message"
    assert MANAGE_SUBAGENTS_TOOL == "manage_subagents"
    assert DELEGATION_TOOLS == (
        READONLY_DELEGATION_TOOL,
        STAGED_DELEGATION_TOOL,
        CONTINUE_CHILD_TOOL,
        DEFINE_SUBAGENT_TOOL,
        SEND_SUBAGENT_MESSAGE_TOOL,
        MANAGE_SUBAGENTS_TOOL,
    )
    assert CHILD_PROFILE_READONLY == "readonly-analysis"
    assert CHILD_PROFILE_STAGED == "staged-collaboration"
    assert tuple(STAGED_CHILD_PROPOSE_CATEGORIES) == (
        "story.propose",
        "story.chapter.drafts",
        "blueprint.propose",
        "story.style.propose",
    )

    registry = build_story_tool_registry()
    all_names = [definition.name for definition in registry.definitions()]

    auto_tools = set(staged_tool_subset(registry, all_names, authorization_mode="auto"))
    full_tools = set(staged_tool_subset(registry, all_names, authorization_mode="full"))
    ask_tools = set(staged_tool_subset(registry, all_names, authorization_mode="ask"))
    ro_tools = set(readonly_tool_subset(registry, all_names))

    # Auto & full include all safe propose tools in the allowed categories.
    assert EXPECTED_AUTO_PROPOSE_TOOLS <= auto_tools
    assert EXPECTED_AUTO_PROPOSE_TOOLS <= full_tools

    # Ask mode narrows strictly to requires_user_approval == False tools.
    assert EXPECTED_ASK_PROPOSE_TOOLS <= ask_tools
    assert (EXPECTED_AUTO_PROPOSE_TOOLS - EXPECTED_ASK_PROPOSE_TOOLS).isdisjoint(ask_tools)

    # Every propose tool admitted in any mode must pass the authorization policy check without user approval.
    defs_by_name = {d.name: d for d in registry.definitions()}
    for mode, tool_set in (("ask", ask_tools), ("auto", auto_tools), ("full", full_tools)):
        assert ALWAYS_FORBIDDEN_TOOLS.isdisjoint(tool_set), f"mode={mode} leaked {ALWAYS_FORBIDDEN_TOOLS & tool_set}"
        for name in tool_set:
            defn = defs_by_name[name]
            assert defn.access in {"read", "propose"}, (mode, name, defn.access)
            if defn.access == "propose":
                assert defn.category in STAGED_CHILD_PROPOSE_CATEGORIES, (mode, name, defn.category)
                assert decide_tool_authorization(defn, mode).requires_user_approval is False, (mode, name)

    # Readonly subset remains 100% read-only and also excludes delegate_staged_task.
    assert "delegate_staged_task" not in ro_tools
    assert "delegate_readonly_analysis" not in ro_tools
    assert EXPECTED_ASK_PROPOSE_TOOLS.isdisjoint(ro_tools)
    assert EXPECTED_AUTO_PROPOSE_TOOLS.isdisjoint(ro_tools)


def test_plan_child_delegation_supports_staged_profile_and_blocks_nesting() -> None:
    from backend.agent_child_policy import CHILD_PROFILE_STAGED, STAGED_DELEGATION_TOOL

    registry = build_story_tool_registry()
    all_names = [d.name for d in registry.definitions()]

    outcome = plan_child_delegation(
        registry=registry,
        request=ChildRequest(
            instruction="起草章节片段并暂存人物变更提案",
            requested_tools=(
                "read_chapter",
                "stage_chapter_draft_segment",
                "stage_entity_change",
                "write_chapter",
                "reject_story_proposals",
                STAGED_DELEGATION_TOOL,
            ),
            budget_amount=4.0,
        ),
        parent_visible_tools=all_names,
        parent_scope=(),
        parent_remaining=16.0,
        parent_task_id="t1",
        model_action_id="a1",
        call_id="c1",
        profile=CHILD_PROFILE_STAGED,
        authorization_mode="auto",
    )
    assert outcome.allowed and outcome.plan is not None
    assert outcome.plan.profile == CHILD_PROFILE_STAGED
    assert "stage_chapter_draft_segment" in outcome.plan.tools
    assert "stage_entity_change" in outcome.plan.tools
    assert "write_chapter" not in outcome.plan.tools
    assert "reject_story_proposals" not in outcome.plan.tools
    assert STAGED_DELEGATION_TOOL not in outcome.plan.tools
    assert set(outcome.plan.dropped_tools) == {"write_chapter", "reject_story_proposals"}

    payload = authorization_payload(outcome.plan)
    assert payload["profile"] == CHILD_PROFILE_STAGED

    # In ask mode, stage_entity_change is dropped while stage_chapter_draft_segment remains.
    ask_outcome = plan_child_delegation(
        registry=registry,
        request=ChildRequest(
            instruction="起草章节片段",
            requested_tools=("stage_chapter_draft_segment", "stage_entity_change"),
            budget_amount=4.0,
        ),
        parent_visible_tools=all_names,
        parent_scope=(),
        parent_remaining=16.0,
        parent_task_id="t1",
        model_action_id="a1",
        call_id="c2",
        profile=CHILD_PROFILE_STAGED,
        authorization_mode="ask",
    )
    assert ask_outcome.allowed and ask_outcome.plan is not None
    assert "stage_chapter_draft_segment" in ask_outcome.plan.tools
    assert "stage_entity_change" not in ask_outcome.plan.tools
    assert "stage_entity_change" in ask_outcome.plan.dropped_tools

    # Child-of-child delegation is strictly forbidden for staged profile too.
    nested = plan_child_delegation(
        registry=registry,
        request=ChildRequest(instruction="再委派", requested_tools=("read_chapter",)),
        parent_visible_tools=all_names,
        parent_scope=(),
        parent_remaining=16.0,
        parent_task_id="t1",
        model_action_id="a1",
        call_id="c3",
        parent_is_child=True,
        profile=CHILD_PROFILE_STAGED,
        policy=DEFAULT_CHILD_POLICY,
    )
    assert not nested.allowed


def test_tool_definition_license_gate_and_routing_for_delegate_staged_task() -> None:
    registry = build_story_tool_registry()
    defs = {d.name: d for d in registry.definitions()}
    assert "delegate_staged_task" in defs
    defn = defs["delegate_staged_task"]
    assert defn.category == "agent.delegation"
    assert defn.access == "propose"
    assert defn.requires_approval is False
    assert defn.risk_level == "low"
    assert defn.sequential is True

    assert TOOL_FEATURES["delegate_staged_task"] == "agent.child_runs"
    assert capability_for_tool("delegate_staged_task") == "agent.child_runs"

    cap = next((c for c in ROUTING_CAPABILITIES if c.id == "agent.delegation.staged"), None)
    assert cap is not None
    assert cap.tool_names == ("delegate_staged_task",)
    assert set(cap.phases) == {"propose", "generate"}

    # Generate/propose routes expose delegate_staged_task; read routes do not.
    gen_route = route_agent_tools(
        "起草下一章剧情并整理角色设定提案",
        registry.definitions(),
        authorization_mode="auto",
    )
    assert "delegate_staged_task" in gen_route.tool_names

    read_route = route_agent_tools(
        "读一下第一章",
        registry.definitions(),
        authorization_mode="auto",
    )
    assert "delegate_staged_task" not in read_route.tool_names


class _DelegateStagedDraftAndProposal(CoreScript):
    """Parent delegates via delegate_staged_task; child stages a draft segment and an entity proposal."""

    DELEGATION_TOOL = "delegate_staged_task"

    def __init__(self, chapter_id: str) -> None:
        super().__init__(output_text="")
        self.chapter_id = chapter_id
        self.child_declared_tools: list[str] = []
        self.child_tool_results: list[tuple[str, bool, str]] = []

    def _next_message(self, context):
        declared = sorted(
            {str(getattr(item, "name", "")) for item in get_current_tools(list(getattr(context, "messages", []) or []))}
        )
        results = [item for item in context.messages if isinstance(item, ToolResultMessage)]
        if self.DELEGATION_TOOL not in declared:
            self.child_declared_tools = declared
            self.child_tool_results = [
                (
                    item.tool_name,
                    bool(item.is_error),
                    "".join(str(getattr(b, "text", "")) for b in item.content),
                )
                for item in results
            ]
            done_tools = {item.tool_name for item in results}
            if "stage_chapter_draft_segment" not in done_tools:
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="child-draft-1",
                            name="stage_chapter_draft_segment",
                            arguments={
                                "draft_id": "draft_sub_1",
                                "chapter_id": self.chapter_id,
                                "segment_index": 1,
                                "content": "海风拍打着灯塔的石阶，守塔人重新点亮了油灯。",
                            },
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
            if "stage_entity_change" not in done_tools:
                return AssistantMessage(
                    content=[
                        ToolCall(
                            id="child-prop-1",
                            name="stage_entity_change",
                            arguments={
                                "action": "create",
                                "kind": "character",
                                "name": "陈灯",
                                "summary": "年轻的见习守塔人",
                                "commit_message": "暂存新角色陈灯提案",
                            },
                        )
                    ],
                    stop_reason=StopReason.TOOL_USE,
                )
            return AssistantMessage(
                content=[
                    TextContent(
                        text=(
                            "已暂存草稿 draft_sub_1 与新角色提案（陈灯），"
                            "均保持待审状态未写入正典。"
                            "来源：stage_chapter_draft_segment、stage_entity_change。"
                        )
                    )
                ],
                stop_reason=StopReason.STOP,
            )

        delegation = next((item for item in results if item.tool_name == self.DELEGATION_TOOL), None)
        if delegation is None:
            return AssistantMessage(
                content=[
                    ToolCall(
                        id="parent-delegate-1",
                        name=self.DELEGATION_TOOL,
                        arguments={
                            "instruction": "起草第一章开篇草稿片段并暂存见习守塔人陈灯的角色提案",
                            "tools": ["stage_chapter_draft_segment", "stage_entity_change", "read_chapter"],
                            "budget": 5.0,
                        },
                    )
                ],
                stop_reason=StopReason.TOOL_USE,
            )
        text = "".join(str(getattr(block, "text", "")) for block in delegation.content)
        return AssistantMessage(
            content=[TextContent(text=f"协作子代理已完成暂存：{text[:200]}")],
            stop_reason=StopReason.STOP,
        )


def test_staged_child_executes_draft_and_proposal_and_auto_activates_team_mode(tmp_path: Path) -> None:
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    chapter_path = notes / "chapter-1.md"
    chapter_path.write_text("初始正文。", encoding="utf-8")
    chapter = story.create_chapter(note_path="chapter-1.md", title="第一章", content="初始正文。")
    stream = _DelegateStagedDraftAndProposal(chapter["id"])
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    store = AgentStore(story)
    session = service.create_session("alpha", authorization_mode="auto")
    assert session["team_collaboration_enabled"] is False

    async def settle(turn_id: str, wanted: set[str], *, rounds: int = 800) -> dict:
        for _ in range(rounds):
            turn = next(
                row
                for row in service.timeline("alpha", session["id"])["turns"]
                if row["id"] == turn_id
            )
            if turn["status"] in wanted:
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError(f"turn {turn_id} did not settle in {sorted(wanted)}")

    async def drive() -> dict:
        submitted = await service.submit_message(
            "alpha",
            session["id"],
            request_id="req-staged-1",
            content="起草第一章开篇草稿并整理陈灯的角色设定提案",
        )
        turn_id = submitted.turn["id"]
        final_turn = await settle(turn_id, {"succeeded", "failed", "cancelled"})
        return final_turn

    final_turn = asyncio.run(drive())
    assert final_turn["status"] == "succeeded", final_turn
    # Verify team collaboration auto-activated with source="agent".
    refreshed_session = store.get_session(session["id"])
    assert refreshed_session is not None
    assert refreshed_session["team_collaboration_enabled"] is True
    assert refreshed_session["team_collaboration_source"] == "agent"
    assert "delegate_staged_task" not in stream.child_declared_tools
    assert "delegate_readonly_analysis" not in stream.child_declared_tools
    assert "stage_chapter_draft_segment" in stream.child_declared_tools
    assert "stage_entity_change" in stream.child_declared_tools

    # Both child tool calls succeeded (no FK error, no missing agent_store).
    assert stream.child_tool_results, "child should have executed staged tools"
    for name, is_error, text in stream.child_tool_results:
        assert not is_error, f"{name} failed: {text}"

    # Draft segment persisted in staged state; canon chapter untouched.
    from backend.agent_chapter_drafts import chapter_draft_progress

    progress = chapter_draft_progress(
        store,
        project_id="alpha",
        session_id=session["id"],
        draft_id="draft_sub_1",
    )
    assert progress is not None
    assert progress["staged_segments"] == 1
    assert progress["status"] == "building"
    assert chapter_path.read_text(encoding="utf-8") == "初始正文。"

    # Entity proposal persisted as pending; NOT directly written to canon entities.
    pending = story.list_proposals(status="pending")
    assert any(p["kind"] == "entity_create" for p in pending), pending
    assert all(e["name"] != "陈灯" for e in story.list_entities())

    # Public projection exposes staged-collaboration profile.
    children = store.list_child_runs(final_turn["id"])
    assert len(children) == 1
    assert children[0]["profile"] == "staged-collaboration"
    assert public_child_run(children[0])["profile"] == "staged-collaboration"


def test_team_collaboration_instructions_mention_staged_and_keep_fingerprint_stable(tmp_path: Path) -> None:
    story_store = StoryStateStore(tmp_path, project_id="alpha")

    def _ctx(enabled: bool, licensed: bool) -> AgentToolContext:
        return AgentToolContext(
            project_id="alpha",
            session_id="s1",
            turn_id="t1",
            run_id="r1",
            attempt_id="a1",
            store=story_store,
            notes_root=tmp_path,
            workspace_root=tmp_path,
            authorization_mode="auto",
            context_snapshot={
                "_team_collaboration_enabled": enabled,
                "_team_collaboration_licensed": licensed,
            },
        )

    enabled_text = instructions_for(_ctx(True, True))
    standby_text = instructions_for(_ctx(False, True))
    unlicensed_text = instructions_for(_ctx(False, False))

    assert "delegate_staged_task" in enabled_text
    assert "delegate_readonly_analysis" in enabled_text
    assert "delegate_staged_task" in standby_text
    assert "delegate_readonly_analysis" in standby_text
    assert "delegate_staged_task" not in unlicensed_text

    assert canonical_instructions_for_fingerprint(enabled_text) == canonical_instructions_for_fingerprint(standby_text)
    assert canonical_instructions_for_fingerprint(enabled_text) == canonical_instructions_for_fingerprint(unlicensed_text)
