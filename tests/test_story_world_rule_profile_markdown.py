from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_state import StoryRevisionError, StoryStateStore
from backend.story_world_rule_markdown import (
    format_world_rule_profile_lines,
    has_world_rule_profile_fields,
    parse_world_rule_profile,
)
from backend.story_world_rule_profile_sync import update_story_world_rule_profile_record


def test_world_rule_profile_markdown_mapping_uses_author_field_names():
    profile = parse_world_rule_profile({
        "适用范围": " 示例世界 ",
        "生效条件": "灵气潮汐低落时",
        "规则效果": "术法威力下降",
        "限制与例外": "古阵不受影响",
    })

    assert profile == {
        "scope": "示例世界",
        "conditions": "灵气潮汐低落时",
        "effect": "术法威力下降",
        "limits_exceptions": "古阵不受影响",
    }
    assert has_world_rule_profile_fields({"scope": "示例世界"})
    assert format_world_rule_profile_lines(profile) == [
        "  - 适用范围：示例世界",
        "  - 生效条件：灵气潮汐低落时",
        "  - 规则效果：术法威力下降",
        "  - 限制与例外：古阵不受影响",
    ]
    assert format_world_rule_profile_lines({}) == []


def test_world_rule_profile_markdown_import_and_gui_sync_round_trip(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    rule = store.create_entity(kind="world_rule", name="灵气规则", summary="世界的简介")
    notes = tmp_path / "notes"
    notes.mkdir()
    sync_story_record(notes, store, "entity", rule)

    path = notes / "世界.md"
    content = path.read_text(encoding="utf-8")
    assert "- 灵气规则：世界的简介（类型：世界规则）" in content
    path.write_text(
        content.replace(
            "- 灵气规则：世界的简介（类型：世界规则）",
            "- 灵气规则：世界的简介（类型：世界规则）\n"
            "  - 适用范围：示例世界\n"
            "  - 生效条件：灵气潮汐低落时",
        ),
        encoding="utf-8",
    )

    sync_story_rule_documents(notes, store)
    refreshed = store.get_world_rule_profile(rule["id"])
    assert refreshed["profile"] == {"scope": "示例世界", "conditions": "灵气潮汐低落时"}
    assert store.get_entity(rule["id"])["summary"] == "世界的简介"

    current = store.get_entity(rule["id"])
    saved = update_story_world_rule_profile_record(
        notes,
        store,
        rule["id"],
        {"scope": "镜界", "effect": "修行效率下降"},
        expected_revision_id=current["revision_id"],
    )
    assert saved["profile"] == {"scope": "镜界", "effect": "修行效率下降"}
    assert saved["document_sync"]["changed"] is True
    assert saved["document_sync"]["path"] == "世界.md"
    updated_content = path.read_text(encoding="utf-8")
    assert "  - 适用范围：镜界" in updated_content
    assert "  - 规则效果：修行效率下降" in updated_content
    assert "  - 生效条件：" not in updated_content
    assert "- 灵气规则：世界的简介（类型：世界规则）" in updated_content

    path.write_text(
        updated_content.replace("  - 适用范围：镜界", "  - 适用范围：")
        .replace("  - 规则效果：修行效率下降", "  - 规则效果："),
        encoding="utf-8",
    )
    sync_story_rule_documents(notes, store)
    assert store.get_world_rule_profile(rule["id"])["profile"] == {}

    stale = current["revision_id"]
    try:
        update_story_world_rule_profile_record(
            notes, store, rule["id"], {}, expected_revision_id=stale
        )
    except StoryRevisionError as exc:
        assert exc.code == "revision_conflict"
    else:
        raise AssertionError("stale profile edit should conflict")


def test_invalid_markdown_profile_does_not_create_a_partial_world_rule(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    overlong_scope = "界" * 2001
    (notes / "世界.md").write_text(
        "# 世界设定\n\n## 规则\n\n- 灵气规则：简介\n"
        f"  - 适用范围：{overlong_scope}\n",
        encoding="utf-8",
    )

    result = sync_story_rule_documents(notes, store)

    assert store.list_entities(status=None) == []
    assert result["documents"]["world"]["skipped"] == 1


def test_gui_profile_sync_removes_stale_fields_after_unknown_markdown_children(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    rule = store.create_entity(kind="world_rule", name="灵气规则", summary="简介")
    sync_story_record(notes, store, "entity", rule)
    entity = store.get_entity(rule["id"])
    update_story_world_rule_profile_record(
        notes,
        store,
        rule["id"],
        {"scope": "旧范围", "conditions": "旧条件"},
        expected_revision_id=entity["revision_id"],
    )

    path = notes / "世界.md"
    content = path.read_text(encoding="utf-8")
    path.write_text(
        content.replace(
            "  - 生效条件：旧条件",
            "  - 作者补充：保留\n作者手写段落\n\n  - 生效条件：旧条件",
        ),
        encoding="utf-8",
    )
    entity = store.get_entity(rule["id"])
    update_story_world_rule_profile_record(
        notes,
        store,
        rule["id"],
        {"effect": "新效果"},
        expected_revision_id=entity["revision_id"],
    )

    updated_content = path.read_text(encoding="utf-8")
    assert "  - 规则效果：新效果" in updated_content
    assert "旧范围" not in updated_content
    assert "旧条件" not in updated_content
    assert "  - 作者补充：保留" in updated_content
    assert "作者手写段落" in updated_content

    sync_story_rule_documents(notes, store)
    assert store.get_world_rule_profile(rule["id"])["profile"] == {"effect": "新效果"}
