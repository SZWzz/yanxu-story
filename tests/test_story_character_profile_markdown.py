import pytest

from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_profile_markdown import (
    format_character_profile_lines,
    parse_character_profile,
)
from backend.story_character_profile_sync import update_story_character_profile_record
from backend.story_state import StoryRevisionError
from backend.story_state import StoryStateStore


def test_character_profile_markdown_mapping_uses_author_field_names():
    profile = parse_character_profile({
        "性别": " 女 ",
        "外貌": "银发",
        "性格": "冷静",
        "偏好": "修炼",
        "目标": "登顶",
        "经历": "自幼离乡",
    })

    assert profile == {
        "gender": "女",
        "appearance": "银发",
        "personality": "冷静",
        "preferences": "修炼",
        "goals": "登顶",
        "background": "自幼离乡",
    }
    assert format_character_profile_lines(profile) == [
        "- 性别：女", "- 外貌：银发", "- 性格：冷静", "- 偏好：修炼", "- 目标：登顶", "- 经历：自幼离乡",
    ]
    assert format_character_profile_lines({}) == []


def test_invalid_profile_must_not_create_or_change_the_parent_character(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    person = store.create_entity(kind="character", name="原名", summary="原简介")
    sync_story_record(notes, store, "entity", person)
    path = notes / "人物.md"
    invalid = "- 性别：" + "字" * 81
    content = path.read_text(encoding="utf-8").replace("- 简介：原简介", f"- 简介：改写\n{invalid}")
    path.write_text(content + f"\n### 新人物\n- 类型：人物\n{invalid}\n", encoding="utf-8")
    before = store.list_entities(status=None)
    result = sync_story_rule_documents(notes, store)
    assert any("gender" in message for message in result["errors"])
    assert result["applied_entries"]["entities"] == []
    assert store.list_entities(status=None) == before


def test_character_profile_markdown_import_and_gui_sync_round_trip(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物", summary="总体简介")
    store.update_character_profile(
        person["id"],
        {"gender": "男", "appearance": "银发", "personality": "沉着", "preferences": "清静", "goals": "登顶", "background": "离乡修行"},
        expected_revision_id=person["revision_id"],
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", store.get_entity(person["id"]))

    path = notes / "人物.md"
    content = path.read_text(encoding="utf-8")
    assert "- 简介：总体简介" in content
    assert "- 性别：男" in content
    assert "- 外貌：银发" in content
    assert "- 经历：离乡修行" in content

    # A hand edit is read back into the structured profile without changing summary.
    path.write_text(content.replace("- 性格：沉着", "- 性格：谨慎"), encoding="utf-8")
    sync_story_rule_documents(notes, store)
    refreshed = store.get_character_profile(person["id"])
    assert refreshed["profile"]["personality"] == "谨慎"
    assert store.get_entity(person["id"])["summary"] == "总体简介"


def test_profile_editor_syncs_its_generated_markdown_block_with_cas(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物", summary="总体简介")
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", person)
    current = store.get_entity(person["id"])

    saved = update_story_character_profile_record(
        notes,
        store,
        person["id"],
        {"appearance": "银发", "goals": "登顶"},
        expected_revision_id=current["revision_id"],
    )
    assert saved["document_sync"]["changed"] is True
    assert saved["document_sync"]["path"] == "人物.md"
    content = (notes / "人物.md").read_text(encoding="utf-8")
    assert "- 外貌：银发" in content
    assert "- 目标：登顶" in content

    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        update_story_character_profile_record(
            notes, store, person["id"], {}, expected_revision_id=current["revision_id"]
        )
