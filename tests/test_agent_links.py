"""受控内联短链的唯一构造入口（纯标准库）。"""

from __future__ import annotations

from backend.agent_links import (
    APP_LINK_ID_RE,
    blueprint_link,
    blueprint_proposal_link,
    canon_proposal_session_id,
    conversation_link,
    delivery_link,
    proposal_link,
    proposals_inbox_link,
)
from backend.agent_harness import canonical_instructions_for_fingerprint, instructions_for
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_proposals import (
    _stage_entity_change,
    _stage_fact_change,
    _stage_material_change,
    _stage_relationship_change,
    _stage_story_change,
    _stage_thread_change,
)
from backend.agent_tool_schemas import (
    StageEntityChangeArgs,
    StageFactChangeArgs,
    StageMaterialChangeArgs,
    StageRelationshipChangeArgs,
    StageStoryChangeArgs,
    StageStoryChangesetArgs,
    StageThreadChangeArgs,
)
from backend.agent_tool_story_engine import stage_story_changeset
from backend.story_creation_guidance import creation_guidance_instructions
from backend.story_state import StoryStateStore
import pytest


def test_blueprint_proposal_link_only_accepts_a_safe_id():
    assert proposal_link("prop_abc") == "yanxu://version/proposals?proposal=prop_abc"
    assert proposal_link("a:b") == "yanxu://version/proposals?proposal=a:b"
    assert blueprint_proposal_link("blueprint_draft_abc") == proposal_link("blueprint_draft_abc")
    assert blueprint_proposal_link("blueprint_draft_abc") == (
        "yanxu://version/proposals?proposal=blueprint_draft_abc"
    )
    assert blueprint_proposal_link("a:b") == "yanxu://version/proposals?proposal=a:b"
    for bad in (None, "", "has space", "a/b", "a?b", "a#b", "a%2fb", "a\\b", "x" * 129):
        assert proposal_link(bad) is None
        assert blueprint_proposal_link(bad) is None


def test_blueprint_link_covers_book_and_chapter_scopes():
    assert blueprint_link("book") == "yanxu://blueprint/book"
    assert blueprint_link("book", tab="workflow") == "yanxu://blueprint/book"
    assert blueprint_link("chapter:ch_1") == "yanxu://blueprint/chapter/ch_1"
    assert blueprint_link("chapter:ch_1", tab="workflow") == (
        "yanxu://blueprint/chapter/ch_1?tab=workflow"
    )
    assert blueprint_link("chapter:ch_1", tab="plan") == "yanxu://blueprint/chapter/ch_1"
    assert blueprint_link("chapter:") is None
    assert blueprint_link("chapter:bad/id") is None
    assert blueprint_link("chapter:ch_1", tab="sandbox") is None
    assert blueprint_link("outline") is None


def test_delivery_link_uses_only_whitelisted_issue_codes_and_fixed_key_order():
    assert delivery_link() == "yanxu://delivery"
    assert delivery_link(chapter_id="ch_1") == "yanxu://delivery?chapter=ch_1"
    assert delivery_link(issue="chapter_not_completed") == (
        "yanxu://delivery?issue=chapter_not_completed"
    )
    assert delivery_link(chapter_id="ch_1", issue="blocking_finding") == (
        "yanxu://delivery?chapter=ch_1&issue=blocking_finding"
    )
    assert delivery_link(chapter_id="bad/id", issue="not_a_code") == "yanxu://delivery"
    assert delivery_link(chapter_id="ch_1", issue="not_a_code") == "yanxu://delivery?chapter=ch_1"


def test_conversation_link_and_inbox_link_are_safe():
    assert proposals_inbox_link() == "yanxu://version/proposals"
    assert conversation_link("agent_session_abc") == "yanxu://conversation/agent_session_abc"
    assert conversation_link("agent_session:abc") == "yanxu://conversation/agent_session:abc"
    for bad in (None, "", "has space", "a/b", "a?b", "a#b", "a%2fb", "x" * 129):
        assert conversation_link(bad) is None


def test_canon_proposal_session_id_reads_all_known_shapes():
    assert canon_proposal_session_id({"payload": {"session_id": "s1"}}) == "s1"
    assert canon_proposal_session_id({"payload": {"source_session_id": "s2"}}) == "s2"
    assert canon_proposal_session_id({"payload": {"source": {"session_id": "s3"}}}) == "s3"
    assert canon_proposal_session_id({"payload": {"scope": {"session_id": "s4"}}}) == "s4"
    assert canon_proposal_session_id({"operation_id": "s5:turn:call"}) == "s5"
    assert canon_proposal_session_id({"operation_id": "s6"}) == "s6"
    assert canon_proposal_session_id({"payload": {"session_id": "bad/id"}}) is None
    assert canon_proposal_session_id({"payload": {}}) is None
    assert canon_proposal_session_id({}) is None


def test_every_constructor_output_is_free_of_project_id():
    outputs = [
        proposals_inbox_link(),
        blueprint_proposal_link("blueprint_draft_abc"),
        blueprint_link("book"),
        blueprint_link("chapter:ch_1", tab="workflow"),
        delivery_link(chapter_id="ch_1", issue="stale_result"),
        conversation_link("agent_session_abc"),
    ]
    for value in outputs:
        assert value is not None
        assert "project_id" not in value
        assert value.startswith("yanxu://")
        assert len(value) <= 256
    assert APP_LINK_ID_RE.fullmatch("blueprint_draft_abc")
    assert not APP_LINK_ID_RE.fullmatch("bad/id")


def _instruction_context(tmp_path, mode: str) -> AgentToolContext:
    store = StoryStateStore(tmp_path, project_id="alpha")
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
        authorization_mode=mode,
    )


def test_instructions_teach_verbatim_controlled_links_without_changing_fingerprint(tmp_path):
    texts = {
        mode: instructions_for(_instruction_context(tmp_path, mode))
        for mode in ("ask", "auto", "full")
    }
    for text in texts.values():
        assert "Inline workspace links:" in text
        assert "yanxu://" in text
        assert "Never invent, guess, modify, or construct yanxu:// links or IDs" in text
        assert "stage_blueprint_proposal" in text
        assert "stage_entity_change" in text
        assert "stage_story_changeset" in text
        assert "version/proposals" in text
        assert "not sent to Version Management" not in text
    fingerprints = {
        canonical_instructions_for_fingerprint(text) for text in texts.values()
    }
    assert len(fingerprints) == 1


@pytest.mark.asyncio
async def test_all_canon_proposal_tools_return_controlled_version_link(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    ent_a = store.create_entity(kind="character", name="顾宁", summary="主角")
    ent_b = store.create_entity(kind="character", name="陆沉", summary="对手")
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        tool_call_id="call-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"scope": "author"},
        authorization_mode="ask",
    )

    entity_res = await _stage_entity_change(
        ctx,
        StageEntityChangeArgs(action="create", kind="character", name="沈照", summary="配角"),
    )
    assert entity_res["link"] == f"yanxu://version/proposals?proposal={entity_res['proposal_id']}"

    rel_res = await _stage_relationship_change(
        AgentToolContext(**{**ctx.__dict__, "tool_call_id": "call-2"}),
        StageRelationshipChangeArgs(
            action="create",
            source_entity_id=ent_a["id"],
            target_entity_id=ent_b["id"],
            relation_type="rival",
        ),
    )
    assert rel_res["link"] == f"yanxu://version/proposals?proposal={rel_res['proposal_id']}"

    fact_res = await _stage_fact_change(
        AgentToolContext(**{**ctx.__dict__, "tool_call_id": "call-3"}),
        StageFactChangeArgs(
            action="create",
            subject_entity_id=ent_a["id"],
            predicate="holds",
            object_value="玉佩",
        ),
    )
    assert fact_res["link"] == f"yanxu://version/proposals?proposal={fact_res['proposal_id']}"

    thread_res = await _stage_thread_change(
        AgentToolContext(**{**ctx.__dict__, "tool_call_id": "call-4"}),
        StageThreadChangeArgs(action="create", title="玉佩之谜"),
    )
    assert thread_res["link"] == f"yanxu://version/proposals?proposal={thread_res['proposal_id']}"

    story_res = await _stage_story_change(
        AgentToolContext(**{**ctx.__dict__, "tool_call_id": "call-5"}),
        StageStoryChangeArgs(kind="entity_update", payload={"note": "draft"}),
    )
    assert story_res["link"] == f"yanxu://version/proposals?proposal={story_res['proposal_id']}"

    mat_res = await _stage_material_change(
        AgentToolContext(**{**ctx.__dict__, "tool_call_id": "call-6"}),
        StageMaterialChangeArgs(
            entity_id=ent_a["id"],
            source_revision=ent_a["revision_id"],
            changes={"summary": "修订简介"},
        ),
    )
    assert mat_res["link"] == f"yanxu://version/proposals?proposal={mat_res['proposal_id']}"

    changeset_res = await stage_story_changeset(
        AgentToolContext(**{**ctx.__dict__, "tool_call_id": "call-7"}),
        StageStoryChangesetArgs(
            actions=[
                {
                    "action_id": "update-summary",
                    "type": "set_material_fields",
                    "entity_id": ent_a["id"],
                    "core": {"summary": "渡口受伤"},
                }
            ]
        ),
    )
    assert changeset_res["link"] == f"yanxu://version/proposals?proposal={changeset_res['proposal_id']}"


def test_creation_guidance_points_to_the_returned_blueprint_link():
    text = creation_guidance_instructions(
        {"_creation_guidance": {"control": {"status": "active"}}}
    )
    assert "stage_blueprint_proposal" in text
    assert "link" in text
    assert "Markdown" in text
