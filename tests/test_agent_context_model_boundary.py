"""Author and POV context must share model eligibility without sharing projection."""

from __future__ import annotations

import asyncio
import hashlib

import pytest

from backend.agent_tool_context import get_current_context
from backend.agent_runtime.tools import run_gateway_tool
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tools import build_story_tool_registry
from backend.context_builder import build_context
from backend.context_prep import prepare_task_context
from backend.scope_projection import belief_projection_text
from backend.story_state import StoryStateError, StoryStateStore


PRIVATE_SENTINEL = "PRIVATE_RELATIONSHIP_SENTINEL_89d7"
PRIVATE_LABEL = "示例人物 siblings 示例人物丙"
NOTE_ONLY_SENTINEL = "AUTHOR_NOTE_ONLY_SENTINEL_240b"


def _private_story(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    shen = store.create_entity(kind="character", name="示例人物")
    deng = store.create_entity(kind="character", name="示例人物丙")
    relationship = store.create_relationship(
        source_entity_id=shen["id"],
        target_entity_id=deng["id"],
        relation_type="siblings",
        visibility="private",
        notes=PRIVATE_SENTINEL,
    )
    return store, notes, relationship


def _context_tool_payload(store, notes, snapshot):
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=notes,
        context_snapshot=snapshot,
    )
    return asyncio.run(
        run_gateway_tool(
            build_story_tool_registry(),
            context,
            name="get_current_context",
            tool_call_id="context-boundary",
            args={},
        )
    )


def _payload_text(payload):
    return "".join(str(getattr(block, "text", "") or "") for block in payload["content"])


def test_author_private_record_is_blocked_in_prepare_builder_and_both_tool_paths(tmp_path):
    store, notes, relationship = _private_story(tmp_path)
    source_id = f"relationship:{relationship['id']}"

    prepared = prepare_task_context(
        store,
        task_type="check",
        notes_root=str(notes),
        purpose="author_view",
        fixed_source_ids=[source_id],
        budget={"max_chars": 6000, "max_tokens": 2400},
        apply_viewer_filter=False,
    )
    built = build_context(
        notes,
        store,
        scene="continuity_review",
        scope="author",
        source_ids=[source_id],
        max_chars=6000,
        max_tokens=2400,
    )

    assert PRIVATE_SENTINEL not in prepared["model_input"]
    assert PRIVATE_SENTINEL not in built["model_input"]
    assert source_id not in {row["source_id"] for row in prepared["included"]}

    common_snapshot = {"scope": "author", "source_ids": [source_id], "query": "秘密关系"}
    fallback_payload = _context_tool_payload(store, notes, common_snapshot)
    prepared_payload = _context_tool_payload(
        store,
        notes,
        {**common_snapshot, "prepared_context_bundle": built},
    )

    for payload in (fallback_payload, prepared_payload):
        model_result = _payload_text(payload)
        assert PRIVATE_SENTINEL not in model_result
        assert PRIVATE_LABEL not in model_result
        assert relationship["id"] not in model_result


def test_author_embedded_canon_note_keeps_unique_prose_and_exact_manifest(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    person = store.create_entity(kind="character", name="顾宁")
    fact = store.create_fact(
        subject_entity_id=person["id"],
        predicate="keeps",
        object_value="她把旧钥匙留在桌上",
        status="active",
    )
    note_path = notes / "author-note.md"
    note_path.write_text(
        f"<!-- storyide:fact:{fact['id']} -->\n{NOTE_ONLY_SENTINEL}\n", encoding="utf-8"
    )

    prepared = prepare_task_context(
        store,
        task_type="check",
        notes_root=str(notes),
        purpose="author_view",
        fixed_source_ids=["note:author-note.md"],
        budget={"max_chars": 6000, "max_tokens": 2400},
    )
    built = build_context(
        notes,
        store,
        scene="continuity_review",
        scope="author",
        source_ids=["note:author-note.md"],
        max_chars=6000,
        max_tokens=2400,
    )

    note_rows = [row for row in prepared["included"] if row["source_id"] == "note:author-note.md"]
    assert note_rows, prepared["omitted"]
    assert NOTE_ONLY_SENTINEL in prepared["model_input"]
    assert int(note_rows[0].get("embedded_withheld") or 0) == 0
    manifest_row = next(row for row in built["manifest"] if row["source_id"] == "note:author-note.md")
    assert manifest_row["selected"] is True
    assert manifest_row["content_fingerprint"] == note_rows[0]["content_fingerprint"]
    assert note_rows[0]["content_fingerprint"] == hashlib.sha256(
        note_path.read_text(encoding="utf-8").strip().encode()
    ).hexdigest()
    assert NOTE_ONLY_SENTINEL in built["model_input"]
    assert built["model_input_fingerprint"] == hashlib.sha256(built["model_input"].encode()).hexdigest()


def test_character_pov_projects_an_allowed_fact_to_recorded_belief(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    viewer = store.create_entity(kind="character", name="顾宁")
    fact = store.create_fact(
        subject_entity_id=viewer["id"],
        predicate="keeps",
        object_value="POV_CANON_SENTINEL_7b3a",
        status="active",
    )
    store.record_cognition(
        viewer["id"],
        record_type="fact",
        record_id=fact["id"],
        stance="believes",
        content="POV_BELIEF_SENTINEL_918e",
    )

    prepared = prepare_task_context(
        store,
        task_type="check",
        notes_root=str(notes),
        purpose="pov_generation",
        viewer_entity_id=viewer["id"],
        fixed_source_ids=[f"fact:{fact['id']}"],
        budget={"max_chars": 6000, "max_tokens": 2400},
    )

    assert "POV_BELIEF_SENTINEL_918e" in prepared["model_input"]
    assert "POV_CANON_SENTINEL_7b3a" not in prepared["model_input"]


def test_prepared_author_bundle_cannot_be_reused_for_a_pov_turn(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    viewer = store.create_entity(kind="character", name="顾宁")
    author_bundle = build_context(
        notes,
        store,
        scene="continuity_review",
        scope="author",
        max_chars=6000,
        max_tokens=2400,
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=notes,
        context_snapshot={
            "scope": "pov",
            "viewer_entity_id": viewer["id"],
            "prepared_context_bundle": author_bundle,
        },
    )

    with pytest.raises(StoryStateError, match="prepared context scope does not match the active scope"):
        asyncio.run(get_current_context(context, object()))


def test_author_verdict_is_never_accepted_by_the_belief_projection():
    projection = belief_projection_text(
        "CANON_TEXT_SHOULD_NOT_BE_RECAST_AS_BELIEF",
        {"purpose": "author_view", "epistemic": "confirmed", "believed_content": "作者看到正典"},
        record_type="fact",
    )

    assert projection is None


def test_explicit_context_read_prepares_the_ordinary_unprepared_bundle(tmp_path):
    from backend.agent_service import AgentService

    store, notes, _relationship = _private_story(tmp_path)
    note = notes / 'review-context.md'
    note.write_text('REVIEW_CONTEXT_SENTINEL_4861', encoding='utf-8')
    snapshot = {'scope': 'author', 'source_ids': ['note:review-context.md'], 'context_token_budget': 2400}
    placeholder = AgentService._ordinary_context_bundle(
        snapshot, {}, context_char_budget=6000, context_token_budget=2400,
    )
    context = AgentToolContext(
        project_id='alpha', session_id='session-1', turn_id='turn-1', run_id='run-1',
        attempt_id='attempt-1', store=store, notes_root=notes,
        context_snapshot={**snapshot, 'prepared_context_bundle': placeholder},
    )
    result = asyncio.run(get_current_context(context, object()))
    assert 'REVIEW_CONTEXT_SENTINEL_4861' in result['model_input']
    assert result['fingerprint']
    assert result['budget']['used_tokens'] > 0
    assert PRIVATE_SENTINEL not in result['model_input']


def test_explicit_context_read_keeps_an_actual_prepared_snapshot_frozen(tmp_path):
    store, notes, _relationship = _private_story(tmp_path)
    note = notes / 'frozen-context.md'
    note.write_text('FROZEN_CONTEXT_SENTINEL_2741', encoding='utf-8')
    prepared = build_context(notes, store, scene='continuity_review', scope='author',
                             source_ids=['note:frozen-context.md'], max_chars=6000, max_tokens=2400)
    note.write_text('LATER_SOURCE_SENTINEL_8492', encoding='utf-8')
    context = AgentToolContext(
        project_id='alpha', session_id='session-1', turn_id='turn-1', run_id='run-1',
        attempt_id='attempt-1', store=store, notes_root=notes,
        context_snapshot={'scope': 'author', 'prepared_context_bundle': prepared},
    )
    result = asyncio.run(get_current_context(context, object()))
    assert result['model_input'] == prepared['model_input']
    assert 'FROZEN_CONTEXT_SENTINEL_2741' in result['model_input']
    assert 'LATER_SOURCE_SENTINEL_8492' not in result['model_input']
    assert result['fingerprint'] == prepared['fingerprint']
