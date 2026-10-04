from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_organization_profile_markdown import format_organization_profile_lines, parse_organization_profile
from backend.story_organization_profile_sync import update_story_organization_profile_record
from backend.story_record_markdown import update_story_entity_record
from backend.story_rule_documents import parse_story_rule_document
from backend.story_state import StoryStateStore


def test_organization_profile_markdown_mapper_has_domain_owned_labels():
    profile = parse_organization_profile({"宗旨": " 守护王城 ", "组织结构": "司主统领三处", "运作方式": "夜巡"})
    assert profile == {"purpose": "守护王城", "structure": "司主统领三处", "operations": "夜巡"}
    assert format_organization_profile_lines(profile) == [
        "- 宗旨：守护王城",
        "- 组织结构：司主统领三处",
        "- 运作方式：夜巡",
    ]


def test_organization_profile_round_trip_preserves_summary_and_author_fields(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    organization = store.create_entity(kind="organization", name="巡夜司", summary="王城的夜间治安机构")
    store.update_organization_profile(
        organization["id"], {"purpose": "守护王城", "structure": "司主统领三处"},
        expected_revision_id=organization["revision_id"],
    )
    notes = tmp_path / "notes"
    notes.mkdir()

    sync_story_record(notes, store, "entity", store.get_entity(organization["id"]))
    path = notes / "人物.md"
    content = path.read_text(encoding="utf-8")
    assert "王城的夜间治安机构" in content
    assert "- 宗旨：守护王城" in content
    parsed = parse_story_rule_document(notes, "alpha", "entities")
    assert parsed["entries"][0]["organization_profile"] == {
        "purpose": "守护王城", "structure": "司主统领三处",
    }

    path.write_text(content.replace(
        "- 组织结构：司主统领三处",
        "- 组织结构：司主统领四处\n- 作者备注：北城另设巡夜小队",
    ), encoding="utf-8")
    sync_story_rule_documents(notes, store)
    assert store.get_organization_profile(organization["id"])["profile"]["structure"] == "司主统领四处"
    assert store.get_entity(organization["id"])["summary"] == "王城的夜间治安机构"

    current = store.get_entity(organization["id"])
    update_story_organization_profile_record(
        notes,
        store,
        organization["id"],
        {"purpose": "维护王城治安", "structure": "司主统领四处"},
        expected_revision_id=current["revision_id"],
    )
    updated_content = path.read_text(encoding="utf-8")
    assert "- 作者备注：北城另设巡夜小队" in updated_content
    assert "- 宗旨：维护王城治安" in updated_content

    latest = store.get_entity(organization["id"])
    update_story_entity_record(
        notes,
        store,
        organization["id"],
        expected_revision_id=latest["revision_id"],
        name="巡夜司总署",
    )
    renamed_content = path.read_text(encoding="utf-8")
    assert "### 巡夜司总署" in renamed_content
    assert "- 宗旨：维护王城治安" in renamed_content
    assert "- 作者备注：北城另设巡夜小队" in renamed_content
