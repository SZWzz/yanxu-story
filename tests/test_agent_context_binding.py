"""Agent sends and runtime use one author-reviewed, dependency-bound context bundle."""

from __future__ import annotations

import asyncio

import pytest

from backend.agent_service import AgentService
from backend.agent_store import AgentConflict
from backend.ai import update_model_settings
from backend.story_state import StoryStateStore


def _context(store: StoryStateStore, chapter: dict, fact: dict) -> dict:
    return {
        "scene": "chapter_generation",
        "query": "续写灯塔场景",
        "source_ids": [f"fact:{fact['id']}"],
        "excluded_source_ids": [],
        "scope": "pov",
        "story_position_id": None,
        "reader_position_id": None,
    }


def _fixture(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "scene.md").write_text("灯塔的灯熄灭了。", encoding="utf-8")
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = story.create_entity(kind="character", name="巡灯人")
    chapter = story.create_chapter(
        note_path="scene.md", title="灯塔", status="drafting", pov_entity_id=person["id"]
    )
    fact = story.create_fact(
        subject_entity_id=person["id"], predicate="守则", object_value="不能熄灯", status="active"
    )
    story.record_cognition(person["id"], record_type="fact", record_id=fact["id"], stance="knows")
    service = AgentService(lambda _project_id: story, lambda _project_id: notes)
    session = service.create_session("alpha", chapter_id=chapter["id"])
    return story, service, session, chapter, fact


def test_send_rejects_a_preview_when_a_knowledge_dependency_changed(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    original = story.get_fact(fact["id"])
    story.update_fact(
        fact["id"],
        expected_revision_id=original["revision_id"],
        object_value="已经改成新守则",
    )
    context.update(
        context_preparation_id=preview["preparation_id"],
        context_fingerprint=preview["fingerprint"],
    )

    with pytest.raises(AgentConflict, match="preview is stale"):
        asyncio.run(
            service.submit_message(
                "alpha",
                session["id"],
                request_id="stale-context",
                content=context["query"],
                context=context,
            )
        )

    assert service.timeline("alpha", session["id"])["turns"] == []


def test_runtime_preflight_rejects_drift_after_the_send_was_accepted(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    original = story.get_fact(fact["id"])
    story.update_fact(
        fact["id"],
        expected_revision_id=original["revision_id"],
        object_value="运行排队期间的新版本",
    )

    with pytest.raises(AgentConflict, match="preview is stale"):
        service.validate_context_preparation(
            "alpha",
            session_id=session["id"],
            context=context,
            preparation_id=preview["preparation_id"],
            fingerprint=preview["fingerprint"],
            context_window=None,
            max_output_tokens=None,
        )


def test_send_is_blocked_when_required_context_would_be_truncated(tmp_path):
    story, service, session, chapter, fact = _fixture(tmp_path)
    (tmp_path / "notes" / "scene.md").write_text("潮汐表仍在柜中。\n" * 2_000, encoding="utf-8")
    update_model_settings(story, context_window_override=2_048)
    context = _context(story, chapter, fact)
    preview = service.preview_context("alpha", session["id"], context=context)
    assert any(
        str(gap.get("kind") or "").startswith("required_")
        for gap in preview["coverage_gaps"]
    ), preview["coverage_gaps"]
    service._schedule_turn = lambda *_args, **_kwargs: None

    with pytest.raises(AgentConflict, match="required context") as refused:
        asyncio.run(
            service.submit_message(
                "alpha",
                session["id"],
                request_id="required-context-over-budget",
                content=context["query"],
                context=context,
            )
        )

    assert getattr(refused.value, "code", "") == "context_required_budget"
    assert service.timeline("alpha", session["id"])["turns"] == []
