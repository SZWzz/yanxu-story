"""Character-profile voice fields follow the same visibility rules as the writing prompt."""
import asyncio
import json

import pytest

from backend.agent_tool_provenance import PROVENANCE_KEY, classify_tool_sources
from backend.agent_tool_schemas import MaterialEntityArgs
from backend.agent_tool_scope import scope_history_for_turn
from backend.agent_tool_story_reads import _get_material_detail
from tests.test_agent_blueprint_tools import _env, _scoped_context


@pytest.fixture
def scene(tmp_path):
    store, _, chapter, _ = _env(tmp_path)
    actor = store.create_entity(kind="character", name="小满")
    other = store.create_entity(kind="character", name="立夏")
    store.update_character_profile(
        actor["id"], {
            "speech_traits": "SECRET_TRAIT", "catchphrases": ["SECRET_PHRASE"],
            "taboo_phrases": ["SECRET_TABOO"], "dialogue_example": "SECRET_EXAMPLE", "goals": "开门",
        }, expected_revision_id=actor["revision_id"],
    )
    return store, chapter["id"], actor["id"], other["id"]


def _detail(ctx, actor):
    return asyncio.run(_get_material_detail(ctx, MaterialEntityArgs(entity_id=actor)))


@pytest.mark.parametrize("bound", ["_book_settings", "book_selection", "other", "archived", "offstage"])
def test_material_reads_omit_unavailable_voices_and_keep_ordinary_fields(scene, bound):
    store, chapter, actor, other = scene
    ctx = _scoped_context(store)
    assert "SECRET_EXAMPLE" in str(_detail(ctx, actor))
    if bound == "archived":
        store.update_entity(actor, status="archived", expected_revision_id=store.get_entity(actor)["revision_id"])
    elif bound == "other":
        ctx.context_snapshot["voice_target"] = actor
        assert "SECRET_EXAMPLE" in str(_detail(ctx, actor))
        ctx.context_snapshot["voice_target"] = other
    elif bound == "offstage":
        ctx.context_snapshot.update({"chapter_id": chapter, "workflow": "continue_chapter"})
        store.update_chapter(chapter, pov_entity_id=actor)
        assert "SECRET_EXAMPLE" in str(_detail(ctx, actor))
        store.update_chapter(chapter, pov_entity_id=other)
    else:
        ctx.context_snapshot[bound] = {"sections": ["themes"]}
    result = _detail(ctx, actor)
    assert "SECRET_" not in str(result)
    assert result["profile"] == {"builtin:goals": "开门"}


def test_reader_cannot_use_material_detail_to_recover_an_undisclosed_voice(scene):
    store, _, actor, _ = scene
    early = store.create_position(label="第一章", ordinal=10)["id"]
    late = store.create_position(label="第二章", ordinal=20)["id"]
    store.record_disclosure(record_type="entity", record_id=actor, position_id=late)
    ctx = _scoped_context(store, scope="reader")
    for position, allowed in ((None, False), (early, False), (late, True)):
        ctx.context_snapshot["reader_position_id"] = position
        assert ("SECRET_EXAMPLE" in str(_detail(ctx, actor))) == allowed


def test_targeted_voice_request_does_not_pull_in_chapter_voices_or_earlier_reads(scene):
    from tests.test_agent_blueprint_tools import _invoke
    from tests.test_style_compiler import _instructions

    store, chapter, actor, other = scene
    store.update_chapter(chapter, pov_entity_id=actor)
    assert "SECRET_EXAMPLE" in str(_instructions(store, chapter))
    assert "SECRET_" not in str(_instructions(store, chapter, voice_target=other))
    ctx = _scoped_context(store, chapter_id=chapter)
    result = _invoke("read_blueprint", ctx, {})
    msg = {
        "role": "toolResult", "tool_call_id": "read", "tool_name": "read_blueprint",
        "content": [{"type": "text", "text": json.dumps(result)}],
        PROVENANCE_KEY: classify_tool_sources(
            ctx, tool_name="read_blueprint", tool_call_id="read", arguments={}, result=result,
        ),
    }
    projected, _ = scope_history_for_turn(
        store, [msg], scope="author", purpose_applied="author_view", chapter_id=chapter,
        viewer_entity_id=None, story_position_id=None, context={"voice_target": other},
    )
    assert "SECRET_" not in str(projected)


@pytest.mark.parametrize("restriction", ["reader", "book", "target", "hidden", "moved", "legacy"])
def test_history_rechecks_profile_voices_and_removes_dependent_prose(scene, restriction):
    store, chapter, actor, other = scene
    store.update_chapter(chapter, pov_entity_id=actor)
    ctx = _scoped_context(store, chapter_id=chapter)
    result = _detail(ctx, actor)
    msg = {
        "role": "toolResult", "tool_call_id": "detail", "tool_name": "get_material_detail",
        "content": [{"type": "text", "text": json.dumps(result)}],
        PROVENANCE_KEY: classify_tool_sources(
            ctx, tool_name="get_material_detail", tool_call_id="detail",
            arguments={"entity_id": actor}, result=result,
        ),
    }
    history = [msg, {"role": "assistant", "content": "SECRET_PROSE", "storyide_source_dependency_call_ids": ["detail"]}]
    policy = dict(purpose_applied="author_view", scope="author", chapter_id=chapter,
                  viewer_entity_id=None, story_position_id=None, context=ctx.context_snapshot)
    assert "SECRET_EXAMPLE" in str(scope_history_for_turn(store, history, **policy)[0])
    if restriction == "reader":
        policy.update(scope="reader", purpose_applied="reader_blind")
    elif restriction == "book":
        policy.update(context={"book_selection": {"sections": ["themes"]}})
    elif restriction == "target":
        policy.update(context={"voice_target": other})
    elif restriction == "hidden":
        with store._connect() as db:
            db.execute(
                "INSERT INTO story_material_bindings(project_id,entity_id,type_id,created_at) VALUES(?,?,?,?)",
                (store.project_id, actor, "custom", "now"),
            )
    elif restriction == "moved":
        store.update_chapter(chapter, pov_entity_id=other)
    else:
        msg.pop(PROVENANCE_KEY)
        msg["tool_name"] = "yx_story_read"
    projected, actions = scope_history_for_turn(store, history, **policy)
    assert "SECRET_" not in str(projected)
    assert projected[0]["tool_call_id"] == "detail"
    assert any(action["kind"] == "history_prose_withheld" for action in actions)


@pytest.mark.parametrize("restriction", ["reader", "chapter", "book", "target"])
@pytest.mark.parametrize("name", ["stage_material_change", "yx_materials_stage"])
def test_candidate_arguments_cannot_restore_an_unrelated_voice(scene, restriction, name):
    store, chapter, actor, other = scene
    store.update_chapter(chapter, pov_entity_id=other)
    args = {
        "entity_id": actor, "reason": "SECRET_REASON",
        "changes": {"profile": {"builtin:catchphrases": ["SECRET_PHRASE"]}},
    }
    if name == "yx_materials_stage":
        args["op"] = "stage_material_change"
    history = [
        {"role": "assistant", "content": [{"type": "toolCall", "id": "edit", "name": name, "arguments": args}]},
        {"role": "toolResult", "tool_name": name, "tool_call_id": "edit", "content": [
            {"type": "text", "text": json.dumps({"status": "pending", "proposal_id": "draft"})},
        ]},
        {"role": "assistant", "content": "SECRET_PROSE", "storyide_source_dependency_call_ids": ["edit"]},
    ]
    policy = dict(purpose_applied="author_view", scope="author", viewer_entity_id=None, story_position_id=None)
    assert "SECRET_PHRASE" in str(scope_history_for_turn(store, history, **policy, context={"voice_target": actor})[0])
    if restriction == "reader":
        policy.update(scope="reader", purpose_applied="reader_blind")
    elif restriction == "chapter":
        policy.update(chapter_id=chapter)
    elif restriction == "book":
        policy.update(context={"_book_settings": {"sections": ["themes"]}})
    else:
        policy.update(context={"voice_target": other})
    projected, _ = scope_history_for_turn(store, history, **policy)
    assert "SECRET_" not in str(projected)
    assert projected[0]["content"][0]["id"] == projected[1]["tool_call_id"] == "edit"
    assert "SECRET_PHRASE" in str(history[0])
