from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_term_profile_markdown import format_term_profile_lines, parse_term_profile
from backend.story_term_profile_sync import update_story_term_profile_record
from backend.story_state import StoryStateStore


def test_term_markdown_uses_a_distinct_alias_label_and_round_trips_aliases():
    profile = parse_term_profile({
        "术语别名": "元气、灵息，先天之气",
        "所属领域": "修炼体系",
        "用法说明": "不要与灵力混用",
    })
    assert profile == {
        "aliases": ["元气", "灵息", "先天之气"],
        "domain": "修炼体系",
        "usage_note": "不要与灵力混用",
    }
    assert format_term_profile_lines(profile) == [
        "- 术语别名：元气、灵息、先天之气",
        "- 所属领域：修炼体系",
        "- 用法说明：不要与灵力混用",
    ]
    assert parse_term_profile(profile) == profile
    assert parse_term_profile({"别名": "实体通用别名"}) == {}


def test_term_profile_sync_keeps_the_existing_world_document_and_author_notes(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    term = store.create_entity(kind="term", name="灵气", summary="天地间可被修炼者吸收的能量")
    store.update_term_profile(
        term["id"], {"aliases": ["元气"], "domain": "修炼体系"}, expected_revision_id=term["revision_id"]
    )
    term = store.get_entity(term["id"])
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", term)
    path = notes / "世界.md"
    content = path.read_text(encoding="utf-8")
    assert "术语别名：元气" in content
    assert "类型：术语" in content

    path.write_text(content.replace(
        "- 所属领域：修炼体系", "- 所属领域：修炼体系\n  - 作者备注：此词在前两章尚未出现",
    ), encoding="utf-8")
    sync_story_rule_documents(notes, store)
    assert store.get_term_profile(term["id"])["profile"]["aliases"] == ["元气"]

    latest = store.get_entity(term["id"])
    update_story_term_profile_record(
        notes, store, term["id"], {"aliases": ["灵息"], "domain": "修炼体系", "usage_note": "与灵力不同"},
        expected_revision_id=latest["revision_id"],
    )
    updated = path.read_text(encoding="utf-8")
    assert "术语别名：灵息" in updated
    assert "作者备注：此词在前两章尚未出现" in updated
    assert store.get_entity(term["id"])["summary"] == "天地间可被修炼者吸收的能量"
