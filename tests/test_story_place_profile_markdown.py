from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_place_profile_markdown import format_place_profile_lines, parse_place_profile
from backend.story_place_profile_sync import update_story_place_profile_record
from backend.story_state import StoryStateStore


def test_place_markdown_mapper_uses_place_specific_labels():
    profile = parse_place_profile({
        "地点类别": " 港城 ", "环境": "常年海雾", "显著特征": "退潮时显露的石阶", "进入限制": "需持通行令",
    })
    assert profile == {
        "place_type": "港城", "environment": "常年海雾", "notable_features": "退潮时显露的石阶", "access_limits": "需持通行令",
    }
    assert format_place_profile_lines(profile) == [
        "- 地点类别：港城", "- 环境：常年海雾", "- 显著特征：退潮时显露的石阶", "- 进入限制：需持通行令",
    ]


def test_place_and_location_markdown_round_trip_keeps_legacy_source_and_unknown_text(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    place = store.create_entity(kind="place", name="雾港", summary="海雾笼罩的港城")
    location = store.create_entity(kind="location", name="旧灯塔", summary="港口北侧的灯塔")
    store.update_place_profile(place["id"], {"place_type": "港城", "environment": "常年海雾"}, expected_revision_id=place["revision_id"])
    store.update_place_profile(location["id"], {"place_type": "灯塔", "access_limits": "仅守塔人可进入"}, expected_revision_id=location["revision_id"])
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", store.get_entity(place["id"]))
    sync_story_record(notes, store, "entity", store.get_entity(location["id"]))
    path = notes / "世界.md"
    content = path.read_text(encoding="utf-8")
    assert "- 地点类别：港城" in content
    assert "- 进入限制：仅守塔人可进入" in content
    assert (store.get_entity(place["id"]) or {})["kind"] == "place"
    assert (store.get_entity(location["id"]) or {})["kind"] == "location"

    path.write_text(content.replace(
        "- 环境：常年海雾", "- 环境：常年海雾\n  - 作者备注：海雾强弱尚未定稿",
    ), encoding="utf-8")
    sync_story_rule_documents(notes, store)
    assert store.get_place_profile(place["id"])["profile"]["environment"] == "常年海雾"

    latest = store.get_entity(place["id"])
    update_story_place_profile_record(
        notes, store, place["id"], {"place_type": "港城", "environment": "季节性海雾"},
        expected_revision_id=latest["revision_id"],
    )
    updated = path.read_text(encoding="utf-8")
    assert "- 作者备注：海雾强弱尚未定稿" in updated
    assert "- 环境：季节性海雾" in updated
    assert store.get_entity(location["id"])["kind"] == "location"
