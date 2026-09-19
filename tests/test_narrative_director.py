import json

import pytest

from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeError, NarrativeStore
from backend.story_state import StoryStateStore


def make_chapter(tmp_path, *, project_id="alpha", title="第一章"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path=f"{title}.md",
        title=title,
        content="雾从河面升起。",
        status="drafting",
    )
    return store, adapter, chapter


def test_card_set_is_deterministic_and_project_scoped(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)

    first = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=17)
    second = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=17)

    assert [card["type"] for card in first["cards"]] == [card["type"] for card in second["cards"]]
    assert [card["premise"] for card in first["cards"]] == [card["premise"] for card in second["cards"]]
    assert first["card_set"]["status"] == "ready"
    assert all(card["status"] == "active" and card["locked"] is False for card in first["cards"])

    other_store = StoryStateStore(tmp_path, project_id="beta")
    other_narrative = NarrativeStore(other_store)
    with pytest.raises(NarrativeError, match="project"):
        other_narrative.get_card_set(first["card_set"]["id"])


def test_card_set_exposes_client_rendering_schema(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)

    result = narrative.create_card_set(chapter_id=chapter["id"], count=2, seed=17)
    schema = result["card_schema"]

    assert schema["version"] == 1
    assert schema["kind"] == "narrative_card"
    assert schema["layout"]["mode"] == "responsive-actions"
    assert [field["source"] for field in schema["fields"]] == ["title", "type", "premise"]
    assert [action["id"] for action in schema["actions"]] == [
        "select_card",
        "lock_card",
        "replace_card",
    ]
    assert len(result["cards"]) == 2


def test_card_lock_replace_select_and_stale_rejection(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=9)
    card = created["cards"][0]

    locked = narrative.update_card(created["card_set"]["id"], card["id"], locked=True)
    assert locked["locked"] is True
    with pytest.raises(NarrativeError, match="locked"):
        narrative.replace_card(created["card_set"]["id"], card["id"])

    narrative.update_card(created["card_set"]["id"], card["id"], locked=False)
    replacement = narrative.replace_card(created["card_set"]["id"], card["id"], seed=21)
    assert replacement["id"] != card["id"]
    assert replacement["position"] == card["position"]
    assert narrative.get_card(card["id"])["status"] == "replaced"

    selected = narrative.select_card(created["card_set"]["id"], replacement["id"])
    assert selected["card_set"]["status"] == "selected"
    assert selected["card_set"]["selected_card_id"] == replacement["id"]

    adapter.update(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        content="作者已经改过这一章。",
        content_supplied=True,
    )
    with pytest.raises(NarrativeError, match="stale"):
        narrative.select_card(created["card_set"]["id"], replacement["id"])


def test_narrative_run_keeps_structured_input_and_draft_is_staged(tmp_path):
    store, adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=3)
    selected = narrative.select_card(created["card_set"]["id"], created["cards"][0]["id"])

    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
        author_instruction="保持克制的第三人称。",
    )
    assert run["status"] == "queued"
    assert run["input"]["card_id"] == selected["card_set"]["selected_card_id"]
    assert run["input"]["chapter_revision_id"] == chapter["current_revision_id"]

    candidate = narrative.stage_draft_candidate(
        run["id"],
        title="第一章·候选",
        content="雾散开，灯塔露出黑色的轮廓。",
        risks=[{"code": "unresolved_thread", "severity": "info"}],
    )
    assert candidate["status"] == "staged"
    applied = narrative.apply_draft(candidate["id"], adapter=adapter, author="author")
    assert applied["draft"]["status"] == "applied"
    assert applied["chapter"]["current_revision_id"] != chapter["current_revision_id"]
    assert "灯塔" in adapter.get(chapter["id"])["content"]

    with pytest.raises(NarrativeError, match="already"):
        narrative.apply_draft(candidate["id"], adapter=adapter)


def test_narrative_run_can_continue_with_author_direction_without_a_card(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)

    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        author_instruction="让林默先追查顾遥隐瞒的那段记忆。",
    )

    assert run["status"] == "queued"
    assert run["input"]["card_set_id"] is None
    assert run["input"]["card_id"] is None
    assert run["input"]["author_instruction"] == "让林默先追查顾遥隐瞒的那段记忆。"


def test_narrative_run_rejects_an_invalid_explicit_card_reference(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=13)

    with pytest.raises(NarrativeError, match="selected card is invalid") as error:
        narrative.create_run(
            chapter_id=chapter["id"],
            kind="draft",
            card_set_id=created["card_set"]["id"],
            selected_card_id="card_missing",
        )

    assert error.value.code == "narrative_card_invalid"


def test_narrative_steps_carry_forward_the_previous_successful_step(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=31)
    selected = narrative.select_card(created["card_set"]["id"], created["cards"][0]["id"])

    direction = narrative.create_run(
        chapter_id=chapter["id"],
        kind="direction",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
    )
    with store._connect() as connection:
        connection.execute(
            "UPDATE narrative_runs SET status = 'succeeded', result_json = ? WHERE id = ?",
            (json.dumps({"direction": "先守住灯塔，再揭开代价"}, ensure_ascii=False), direction["id"]),
        )
    outline = narrative.create_run(
        chapter_id=chapter["id"],
        kind="outline",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
    )

    assert outline["input"]["previous_run_id"] == direction["id"]
    assert outline["input"]["previous_kind"] == "direction"


def test_delivery_preflight_orders_chapters_and_blocks_incomplete(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    second = adapter.create(note_path="02.md", title="第二章", content="二", status="completed")
    first = adapter.create(note_path="01.md", title="第一章", content="一", status="completed")
    narrative = NarrativeStore(store)

    preview = narrative.preview_delivery(format="markdown")
    assert preview["status"] == "ready"
    assert [item["id"] for item in preview["chapters"]] == [first["id"], second["id"]]
    assert preview["format"] == "markdown"

    draft = adapter.create(note_path="03.md", title="第三章", content="三", status="drafting")
    blocked = narrative.preview_delivery(format="html")
    assert blocked["status"] == "blocked"
    assert any(item["code"] == "chapter_not_completed" and item["chapter_id"] == draft["id"] for item in blocked["issues"])


def test_narrative_rows_are_included_in_story_commit_restore(tmp_path):
    store, _adapter, chapter = make_chapter(tmp_path)
    narrative = NarrativeStore(store)
    created = narrative.create_card_set(chapter_id=chapter["id"], count=2, seed=5)
    narrative.select_card(created["card_set"]["id"], created["cards"][0]["id"])
    checkpoint = store.create_commit(message="卡片选择")

    narrative.discard_card_set(created["card_set"]["id"])
    store.restore_commit(checkpoint["id"])
    restored = NarrativeStore(store).get_card_set(created["card_set"]["id"])
    assert restored["card_set"]["status"] == "selected"
    assert restored["card_set"]["selected_card_id"] == created["cards"][0]["id"]
