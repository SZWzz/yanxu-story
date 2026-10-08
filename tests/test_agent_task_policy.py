"""Service-level regressions for the author/character/inherit policy contract."""

from __future__ import annotations

import asyncio

import pytest

from backend.agent_service import AgentContextPreviewConflict, AgentService
from backend.agent_task_policy import AgentTaskPolicyError, resolve_task_policy
from backend.story_state import StoryStateStore
from core_script import core_script


def _world(tmp_path, *, chapter_pov=True):
    notes = tmp_path / "notes"
    notes.mkdir()
    story = StoryStateStore(tmp_path / "vault", project_id="alpha")
    character = story.create_entity(kind="character", name="示例人物", summary="视角人物")
    place = story.create_entity(kind="place", name="灯塔", summary="作者允许引用的地点资料")
    chapter = story.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="drafting",
        pov_entity_id=character["id"] if chapter_pov else None,
    )
    (notes / "chapter.md").write_text("# 第一章\n\n灯塔起雾。\n", encoding="utf-8")
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: core_script(output_text="已完成。"),
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", chapter_id=chapter["id"])
    return story, service, session, character, place, chapter


def test_unselected_new_task_is_author_and_explicit_author_overrides_chapter_pov(tmp_path):
    story, service, session, character, place, chapter = _world(tmp_path)
    context = {
        "context_version": 2,
        "work_scope": "project",
        "knowledge_mode": "author",
        "chapter_id": chapter["id"],
        "source_ids": [f"entity:{place['id']}"],
    }

    preview = service.preview_context("alpha", session["id"], context=context)

    assert preview["knowledge_mode"] == "author", preview
    assert preview["purpose_applied"] == "author_view", preview
    assert preview["viewer_entity_id"] == "", preview
    assert preview["policy_fingerprint"], preview
    assert any(row["source_id"] == f"entity:{place['id']}" and row["selected"] for row in preview["manifest"])
    assert story.get_chapter(chapter["id"])["pov_entity_id"] == character["id"]


def test_explicit_character_without_viewer_is_rejected_before_turn_or_provider_dispatch(tmp_path):
    story, service, session, _character, _place, chapter = _world(tmp_path)

    async def submit():
        await service.submit_message(
            "alpha",
            session["id"],
            request_id="missing-character-viewer",
            content="按人物视角检查这一章",
            context={
                "context_version": 2,
                "knowledge_mode": "character",
                "chapter_id": chapter["id"],
            },
        )

    with pytest.raises(AgentContextPreviewConflict) as caught:
        asyncio.run(submit())

    assert caught.value.code == "viewer_required"
    assert service.timeline("alpha", session["id"])["turns"] == []
    assert story.list_entities()


def test_inherit_uses_target_pov_and_empty_target_resolves_to_author(tmp_path):
    story, service, session, character, _place, chapter = _world(tmp_path)

    inherited = service.preview_context(
        "alpha",
        session["id"],
        context={
            "context_version": 2,
            "knowledge_mode": "inherit",
            "chapter_id": chapter["id"],
        },
    )

    assert inherited["knowledge_mode"] == "character", inherited
    assert inherited["viewer_entity_id"] == character["id"], inherited
    assert inherited["viewer_entity_source"] == "chapter_pov", inherited

    empty_dir = tmp_path / "empty-target"
    empty_dir.mkdir()
    empty_story = StoryStateStore(empty_dir / "vault", project_id="empty")
    empty_chapter = empty_story.create_chapter(note_path="empty.md", title="未设 POV")
    empty_service = AgentService(lambda _pid: empty_story, lambda _pid: empty_dir)
    empty_session = empty_service.create_session("empty", chapter_id=empty_chapter["id"])
    fallback = empty_service.preview_context(
        "empty",
        empty_session["id"],
        context={
            "context_version": 2,
            "knowledge_mode": "inherit",
            "chapter_id": empty_chapter["id"],
        },
    )

    assert fallback["knowledge_mode"] == "author", fallback
    assert fallback["purpose_applied"] == "author_view", fallback


def test_ordinary_request_does_not_inherit_a_session_character_policy(tmp_path):
    story, service, session, character, _place, chapter = _world(tmp_path)
    session_with_old_pov = {
        **session,
        "context": {
            "context_version": 2,
            "knowledge_mode": "character",
            "scope": "pov",
            "viewer_entity_id": character["id"],
        },
    }

    normalized, policy = service._context_with_task_policy(
        story,
        session_with_old_pov,
        {"context_version": 2},
        target={"chapter_id": chapter["id"]},
    )

    assert policy.knowledge_mode == "author"
    assert policy.viewer_entity_id is None
    assert normalized["scope"] == "author"


def test_legacy_explicit_scopes_keep_their_meaning_and_legacy_pov_stays_strict(tmp_path):
    story, service, session, character, _place, chapter = _world(tmp_path)

    author = service.preview_context(
        "alpha", session["id"], context={"scope": "author", "chapter_id": chapter["id"]}
    )
    pov = service.preview_context(
        "alpha", session["id"], context={"scope": "pov", "chapter_id": chapter["id"]}
    )
    unscoped_legacy = resolve_task_policy(
        story,
        {"chapter_id": chapter["id"]},
        {"chapter_id": chapter["id"]},
        "",
        legacy=True,
    )

    assert author["context_version"] == 1 and author["knowledge_mode"] == "author", author
    assert pov["context_version"] == 1 and pov["knowledge_mode"] == "character", pov
    assert pov["viewer_entity_id"] == character["id"]
    assert unscoped_legacy.knowledge_mode == "character"
    assert unscoped_legacy.viewer_entity_id == character["id"]


def test_legacy_project_turn_without_scope_keeps_author_access(tmp_path):
    story, _service, _session, _character, _place, _chapter = _world(tmp_path)

    policy = resolve_task_policy(story, {}, {}, "", legacy=True)

    assert policy.knowledge_mode == "author"
    assert policy.viewer_entity_id is None


def test_cross_project_or_deleted_viewer_never_falls_back_to_author(tmp_path):
    alpha_root = tmp_path / "alpha"
    alpha_root.mkdir()
    alpha, _service, _session, character, _place, _chapter = _world(alpha_root)
    beta = StoryStateStore(tmp_path / "beta" / "vault", project_id="beta")
    beta.create_entity(kind="place", name="同名但不是人物")

    invalid_context = {
        "context_version": 2,
        "knowledge_mode": "character",
        "viewer_entity_id": character["id"],
    }
    with pytest.raises(AgentTaskPolicyError) as caught:
        resolve_task_policy(beta, invalid_context, {}, "")

    assert caught.value.code == "viewer_unavailable"

    deleted = alpha.create_entity(kind="character", name="已删除人物")
    alpha.delete_entity(deleted["id"], expected_revision_id=deleted["revision_id"])
    with pytest.raises(AgentTaskPolicyError) as deleted_error:
        resolve_task_policy(alpha, {**invalid_context, "viewer_entity_id": deleted["id"]}, {}, "")
    assert deleted_error.value.code == "viewer_unavailable"


def test_omniscient_narration_changes_style_but_keeps_character_knowledge_scope(tmp_path):
    story, service, session, character, _place, chapter = _world(tmp_path)

    preview = service.preview_context(
        "alpha",
        session["id"],
        context={
            "context_version": 2,
            "work_scope": "chapter",
            "knowledge_mode": "character",
            "viewer_entity_id": character["id"],
            "chapter_id": chapter["id"],
            "narration": "omniscient",
        },
    )

    assert preview["narration"] == "omniscient"
    assert preview["knowledge_mode"] == "character"
    assert preview["scope"] == "pov"
    assert preview["viewer_entity_id"] == character["id"]


def test_required_context_is_in_the_actual_core_instructions_and_records_consumption(tmp_path):
    story, service, session, _character, place, _chapter = _world(tmp_path)
    stream = core_script(output_text="我会按作者范围讨论这座灯塔。")
    service.stream_fn_factory = lambda **_kwargs: stream
    context = {
        "context_version": 2,
        "work_scope": "project",
        "knowledge_mode": "author",
        "narration": "omniscient",
        "source_ids": [f"entity:{place['id']}"],
    }
    preview = service.preview_context(
        "alpha", session["id"], context={**context, "query": "讨论灯塔场景"}
    )
    context.update(
        context_preparation_id=preview["preparation_id"],
        context_fingerprint=preview["fingerprint"],
    )

    async def run_turn():
        await service.submit_message(
            "alpha",
            session["id"],
            request_id="required-context-core-input",
            content="讨论灯塔场景",
            context=context,
        )
        for _ in range(500):
            turns = service.timeline("alpha", session["id"])["turns"]
            if turns and turns[0]["status"] in {"succeeded", "failed", "canceled"}:
                return service.timeline("alpha", session["id"])
            await asyncio.sleep(0.01)
        raise AssertionError("author context turn did not reach a terminal status")

    timeline = asyncio.run(run_turn())

    assert timeline["turns"][0]["status"] == "succeeded", timeline["turns"][0]
    system_message = next(
        message for message in stream.calls[0].messages if getattr(message, "role", "") == "system"
    )
    instructions = system_message.content
    if not isinstance(instructions, str):
        instructions = "".join(str(getattr(block, "text", "")) for block in instructions)
    assert "<prepared-story-context>" in instructions
    assert "作者允许引用的地点资料" in instructions
    assert "Narration is a style choice only" in instructions

    consumed = [event for event in timeline["events"] if event.get("type") == "context_consumed"]
    assert len(consumed) == 1, timeline["events"]
    payload = consumed[0]["payload"]
    assert payload["knowledge_mode"] == "author"
    assert payload["work_scope"] == "project"
    assert payload["policy_fingerprint"]
    assert payload["preparation_id"]
    assert payload["model_input_fingerprint"]
    assert payload["source_count"] >= 1
