from __future__ import annotations

from backend.agent_chapter_drafts import (
    finalize_chapter_draft,
    get_ready_chapter_draft,
    stage_chapter_draft_segment,
)
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore


def test_chapter_draft_stage_and_finalize_retries_are_idempotent(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story)
    session = store.create_session()
    args = {
        "project_id": "alpha",
        "session_id": session["id"],
        "draft_id": "draft-chapter-1",
        "chapter_id": "chapter-1",
        "current_revision_id": "revision-1",
        "base_content_fingerprint": "fingerprint-1",
    }

    first = stage_chapter_draft_segment(
        store,
        **args,
        segment_index=1,
        content="第一段。",
        expected_revision_id="revision-1",
    )
    replayed = stage_chapter_draft_segment(
        store,
        **args,
        segment_index=1,
        content="第一段。",
        expected_revision_id="revision-1",
    )
    assert first["segment_count"] == 1
    assert replayed["idempotent_retry"] is True
    assert replayed["segment_count"] == 1

    stage_chapter_draft_segment(
        store,
        **args,
        segment_index=2,
        content="第二段。",
        expected_revision_id="revision-1",
    )
    finalized = finalize_chapter_draft(
        store,
        project_id="alpha",
        session_id=session["id"],
        draft_id="draft-chapter-1",
        expected_segment_count=2,
    )
    finalized_again = finalize_chapter_draft(
        store,
        project_id="alpha",
        session_id=session["id"],
        draft_id="draft-chapter-1",
        expected_segment_count=2,
    )
    ready = get_ready_chapter_draft(
        store,
        project_id="alpha",
        session_id=session["id"],
        draft_id="draft-chapter-1",
    )

    assert finalized["content"] == "第一段。第二段。"
    assert finalized_again["content_sha256"] == finalized["content_sha256"]
    assert ready["content"] == finalized["content"]
    assert ready["content_sha256"] == finalized["content_sha256"]
    assert story.get_chapter("chapter-1") is None
