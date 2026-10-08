import asyncio

import pytest

from backend.agent_memory import AgentMemoryStore
from backend.agent_service import AgentContextPreviewConflict, AgentService
from backend.story_state import StoryStateStore


def _activate(memory: AgentMemoryStore, *, kind: str, content: str) -> dict:
    candidate = memory.propose_long_term(kind=kind, content=content)
    return memory.activate_long_term(candidate["id"], expected_revision=candidate["revision"])


def _service(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    service = AgentService(
        lambda project_id: StoryStateStore(tmp_path, project_id=project_id),
        lambda _project_id: tmp_path,
    )
    service._schedule_turn = lambda *_args, **_kwargs: None
    return story, service


def test_preview_binds_active_memory_and_rejects_a_changed_memory_snapshot(tmp_path):
    story, service = _service(tmp_path)
    session = service.create_session("alpha")
    memory = AgentMemoryStore(story)
    first = _activate(
        memory,
        kind="preference",
        content="继续写灯塔场景时保持克制，不用总结式结尾。",
    )
    context = {"query": "继续写灯塔场景"}

    preview = service.preview_context("alpha", session["id"], context=context)

    frozen = preview["agent_memory_snapshot"]
    assert [source["memory_id"] for source in frozen["sources"]] == [first["id"]]
    assert frozen["budget"]["included_tokens"] <= 1_500
    assert frozen["fingerprint"]

    _activate(
        memory,
        kind="lesson",
        content="灯塔场景以动作呈现，不用解释人物情绪。",
    )
    context.update(
        context_preparation_id=preview["preparation_id"],
        context_fingerprint=preview["fingerprint"],
    )

    with pytest.raises(AgentContextPreviewConflict, match="preview is stale"):
        asyncio.run(
            service.submit_message(
                "alpha",
                session["id"],
                request_id="memory-preview-stale",
                content="继续写灯塔场景",
                context=context,
            )
        )
    assert service.timeline("alpha", session["id"])["turns"] == []


def test_unpreviewed_submission_persists_one_memory_snapshot_for_idempotent_retry(tmp_path):
    story, service = _service(tmp_path)
    session = service.create_session("alpha")
    memory = AgentMemoryStore(story)
    first = _activate(memory, kind="preference", content="检查这一段的语气时，保留简短克制。")

    submitted = asyncio.run(
        service.submit_message(
            "alpha",
            session["id"],
            request_id="memory-snapshot-replay",
            content="检查这一段的语气",
        )
    )
    stored = service._store("alpha").get_turn(submitted.turn["id"])
    original_snapshot = stored["context"]["agent_memory_snapshot"]
    assert [source["memory_id"] for source in original_snapshot["sources"]] == [first["id"]]

    _activate(memory, kind="lesson", content="动作先于解释。")
    replayed = asyncio.run(
        service.submit_message(
            "alpha",
            session["id"],
            request_id="memory-snapshot-replay",
            content="检查这一段的语气",
        )
    )
    replayed_turn = service._store("alpha").get_turn(replayed.turn["id"])

    assert replayed.created is False
    assert replayed_turn["context"]["agent_memory_snapshot"] == original_snapshot
