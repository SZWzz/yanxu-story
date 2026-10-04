from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_object_profile_markdown import format_object_profile_lines, parse_object_profile
from backend.story_object_profile_sync import update_story_object_profile_record
from backend.story_state import StoryStateStore


def test_object_markdown_mapper_uses_object_specific_labels():
    profile = parse_object_profile({
        "物件类别": " 法器 ",
        "外观与材质": "青铜铃身",
        "作用": "安定灵识",
        "限制与代价": "使用后会遗忘一段短期记忆",
    })
    assert profile == {
        "category": "法器",
        "appearance_material": "青铜铃身",
        "function": "安定灵识",
        "limits_cost": "使用后会遗忘一段短期记忆",
    }
    assert format_object_profile_lines(profile) == [
        "- 物件类别：法器",
        "- 外观与材质：青铜铃身",
        "- 作用：安定灵识",
        "- 限制与代价：使用后会遗忘一段短期记忆",
    ]


def test_object_and_item_markdown_round_trip_keeps_legacy_kind_and_author_notes(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    object_entity = store.create_entity(kind="object", name="镇魂铃", summary="能安定灵识的古铃")
    item_entity = store.create_entity(kind="item", name="旧钥匙", summary="打开北塔的铜钥匙")
    store.update_object_profile(
        object_entity["id"], {"category": "法器", "function": "安定灵识"},
        expected_revision_id=object_entity["revision_id"],
    )
    store.update_object_profile(
        item_entity["id"], {"category": "钥匙", "limits_cost": "只能开启北塔旧锁"},
        expected_revision_id=item_entity["revision_id"],
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", store.get_entity(object_entity["id"]))
    sync_story_record(notes, store, "entity", store.get_entity(item_entity["id"]))
    path = notes / "世界.md"
    content = path.read_text(encoding="utf-8")
    assert "类型：物件" in content
    assert "类型：物品" in content
    assert "- 物件类别：法器" in content
    assert "- 限制与代价：只能开启北塔旧锁" in content
    assert store.get_entity(object_entity["id"])["kind"] == "object"
    assert store.get_entity(item_entity["id"])["kind"] == "item"

    path.write_text(content.replace(
        "- 作用：安定灵识", "- 作用：安定灵识\n  - 作者备注：铃声在雨天会更清晰",
    ), encoding="utf-8")
    sync_story_rule_documents(notes, store)
    assert store.get_object_profile(object_entity["id"])["profile"]["function"] == "安定灵识"

    latest = store.get_entity(object_entity["id"])
    update_story_object_profile_record(
        notes, store, object_entity["id"],
        {"category": "法器", "appearance_material": "青铜与黑玉", "function": "安定灵识"},
        expected_revision_id=latest["revision_id"],
    )
    updated = path.read_text(encoding="utf-8")
    assert "- 作者备注：铃声在雨天会更清晰" in updated
    assert "- 外观与材质：青铜与黑玉" in updated
    assert store.get_entity(item_entity["id"])["kind"] == "item"
