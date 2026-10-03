from backend.story_world_rule_markdown import (
    format_owner_world_field,
    is_owner_world_field,
    parse_owner_world_field,
)
from backend.story_world_rule_sync import update_story_world_rule_owner_record
from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_state import StoryStateStore


def test_world_owner_markdown_mapping_is_explicit_and_preserves_unbound_state():
    assert is_owner_world_field("所属世界")
    assert is_owner_world_field(" owner_world ")
    assert parse_owner_world_field(" 示例世界 ") == "示例世界"
    assert parse_owner_world_field("") is None
    assert format_owner_world_field(" 示例世界\n") == "  - 所属世界：示例世界"
    assert format_owner_world_field(None) is None


def test_world_rule_owner_markdown_import_and_edit_remain_linked(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    first_world = store.create_entity(kind="world", name="示例世界")
    second_world = store.create_entity(kind="world", name="镜界")
    rule = store.create_entity(kind="world_rule", name="灵气规则", summary="示例世界的灵气自成循环")
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", first_world)
    sync_story_record(notes, store, "entity", second_world)
    sync_story_record(notes, store, "entity", rule)

    path = notes / "世界.md"
    content = path.read_text(encoding="utf-8")
    rule_line = "- 灵气规则：示例世界的灵气自成循环（类型：世界规则）"
    assert rule_line in content
    path.write_text(content.replace(rule_line, f"{rule_line}\n  - 所属世界：示例世界"), encoding="utf-8")

    sync_story_rule_documents(notes, store)
    owner = store.get_world_rule_owner(rule["id"])
    assert owner["owner_world_id"] == first_world["id"]

    updated = update_story_world_rule_owner_record(
        notes,
        store,
        rule["id"],
        second_world["id"],
        expected_revision_id=owner["revision_id"],
    )
    assert updated["owner_world_id"] == second_world["id"]
    assert updated["document_sync"]["changed"] is True
    assert "  - 所属世界：镜界" in path.read_text(encoding="utf-8")
