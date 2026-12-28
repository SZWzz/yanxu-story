"""受控内联短链的唯一构造入口（纯标准库）。"""

from __future__ import annotations

from backend.agent_links import (
    APP_LINK_ID_RE,
    blueprint_link,
    blueprint_proposal_link,
    canon_proposal_session_id,
    conversation_link,
    delivery_link,
    proposals_inbox_link,
)
from backend.agent_harness import canonical_instructions_for_fingerprint, instructions_for
from backend.agent_tool_contracts import AgentToolContext
from backend.story_creation_guidance import creation_guidance_instructions
from backend.story_state import StoryStateStore


def test_blueprint_proposal_link_only_accepts_a_safe_id():
    assert blueprint_proposal_link("blueprint_draft_abc") == (
        "yanxu://version/proposals?proposal=blueprint_draft_abc"
    )
    assert blueprint_proposal_link("a:b") == "yanxu://version/proposals?proposal=a:b"
    for bad in (None, "", "has space", "a/b", "a?b", "a#b", "a%2fb", "a\\b", "x" * 129):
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
        assert "canonical story-material proposals staged in this conversation" in text
    fingerprints = {
        canonical_instructions_for_fingerprint(text) for text in texts.values()
    }
    assert len(fingerprints) == 1


def test_creation_guidance_points_to_the_returned_blueprint_link():
    text = creation_guidance_instructions(
        {"_creation_guidance": {"control": {"status": "active"}}}
    )
    assert "stage_blueprint_proposal" in text
    assert "link" in text
    assert "Markdown" in text
