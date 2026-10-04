from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_world_profile_sync import update_story_world_profile_record
from backend.story_state import StoryStateStore
from backend.story_world_profile_markdown import format_world_profile_lines, parse_world_profile


def test_world_profile_markdown_mapper_uses_dedicated_author_field_names():
    profile = parse_world_profile({
        "时代背景": " 灵气衰退期 ",
        "地理格局": "九州",
        "文明与社会": "宗门并立",
    })

    assert profile == {
        "era_context": "灵气衰退期",
        "geography": "九州",
        "society": "宗门并立",
    }
    assert format_world_profile_lines(profile) == [
        "- 时代背景：灵气衰退期",
        "- 地理格局：九州",
        "- 文明与社会：宗门并立",
    ]
    assert format_world_profile_lines({}) == []


def test_world_profile_markdown_round_trip_uses_its_own_document_and_preserves_world_rules(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    world = store.create_entity(kind="world", name="示例世界", summary="整部故事发生的世界")
    rule = store.create_entity(kind="world_rule", name="灵气规律", summary="灵气会逐年衰减")
    store.update_world_profile(
        world["id"], {"era_context": "灵气衰退时期", "geography": "九州"},
        expected_revision_id=world["revision_id"],
    )
    store.update_world_rule_profile(
        rule["id"], {"scope": "全境", "effect": "修炼速度下降"},
        expected_revision_id=rule["revision_id"],
    )
    notes = tmp_path / "notes"
    notes.mkdir()

    sync_story_record(notes, store, "entity", store.get_entity(world["id"]))
    sync_story_record(notes, store, "entity", store.get_entity(rule["id"]))

    profile_path = notes / "世界资料.md"
    rule_path = notes / "世界.md"
    assert profile_path.is_file()
    assert rule_path.is_file()
    profile_content = profile_path.read_text(encoding="utf-8")
    rule_content = rule_path.read_text(encoding="utf-8")
    assert "整部故事发生的世界" in profile_content
    assert "- 时代背景：灵气衰退时期" in profile_content
    assert "灵气规律" in rule_content
    assert "- 适用范围：全境" in rule_content
    assert "灵气规律" not in profile_content
    assert "示例世界" not in rule_content

    profile_path.write_text(
        profile_content.replace(
            "- 地理格局：九州",
            "- 地理格局：九州与海外群岛\n- 作者备注：边境地图仍是草稿",
        ),
        encoding="utf-8",
    )
    sync_story_rule_documents(notes, store)
    assert store.get_world_profile(world["id"])["profile"]["geography"] == "九州与海外群岛"
    assert store.get_entity(world["id"])["summary"] == "整部故事发生的世界"
    assert store.get_world_rule_profile(rule["id"])["profile"] == {
        "scope": "全境", "effect": "修炼速度下降",
    }

    current_world = store.get_entity(world["id"])
    update_story_world_profile_record(
        notes,
        store,
        world["id"],
        {"era_context": "灵气衰退时期", "geography": "九州与海外群岛"},
        expected_revision_id=current_world["revision_id"],
    )
    assert "- 作者备注：边境地图仍是草稿" in profile_path.read_text(encoding="utf-8")
