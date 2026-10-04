from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_faction_profile_markdown import format_faction_profile_lines, parse_faction_profile
from backend.story_state import StoryStateStore


def test_faction_markdown_mapper_uses_domain_specific_labels():
    profile = parse_faction_profile({"立场与主张": "反对灵脉垄断", "目标": "开放九州灵脉", "影响范围": "西境", "行动方式": "结盟"})
    assert profile == {"stance": "反对灵脉垄断", "goals": "开放九州灵脉", "influence": "西境", "methods": "结盟"}
    assert format_faction_profile_lines(profile) == [
        "- 立场与主张：反对灵脉垄断", "- 目标：开放九州灵脉", "- 影响范围：西境", "- 行动方式：结盟",
    ]


def test_faction_profile_markdown_import_is_separate_from_organization_and_preserves_author_fields(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    faction = store.create_entity(kind="faction", name="逐日盟", summary="反对王朝垄断灵脉")
    store.update_faction_profile(
        faction["id"], {"stance": "反对灵脉垄断", "goals": "开放九州灵脉", "influence": "西境诸城"},
        expected_revision_id=faction["revision_id"],
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", store.get_entity(faction["id"]))
    path = notes / "人物.md"
    content = path.read_text(encoding="utf-8")
    assert "- 立场与主张：反对灵脉垄断" in content
    assert "- 宗旨：" not in content

    path.write_text(content.replace(
        "- 影响范围：西境诸城", "- 影响范围：西境诸城\n- 作者备注：盟内对此尚未达成共识",
    ), encoding="utf-8")
    sync_story_rule_documents(notes, store)
    assert store.get_faction_profile(faction["id"])["profile"]["influence"] == "西境诸城"

    from backend.story_faction_profile_sync import update_story_faction_profile_record
    latest = store.get_entity(faction["id"])
    update_story_faction_profile_record(
        notes, store, faction["id"], {"stance": "反对世家垄断", "goals": "开放九州灵脉", "influence": "西境诸城"},
        expected_revision_id=latest["revision_id"],
    )
    saved_markdown = path.read_text(encoding="utf-8")
    assert "- 作者备注：盟内对此尚未达成共识" in saved_markdown
    assert "- 立场与主张：反对世家垄断" in saved_markdown
