from backend.story_knowledge import _story_relationship_document_block, sync_story_rule_documents
from backend.story_state import StoryStateStore


def test_custom_relation_type_alias_import_and_markdown_display_round_trip(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    first = store.create_entity(kind="character", name="甲")
    second = store.create_entity(kind="organization", name="乙盟")
    relation_type = store.create_relation_type(
        label="守约同盟",
        aliases=["盟约"],
        direction="symmetric",
        source_kinds=["character", "organization"],
        target_kinds=["character", "organization"],
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "人物.md").write_text("# 人物\n", encoding="utf-8")
    (notes / "关系.md").write_text(
        "# 关系\n\n## 关系\n\n"
        "### 甲与乙盟：盟约\n"
        "- 主体：甲\n- 关系：盟约\n- 对象：乙盟\n- 状态：有效\n",
        encoding="utf-8",
    )
    (notes / "故事线.md").write_text("# 故事线\n", encoding="utf-8")

    result = sync_story_rule_documents(notes, store)
    relationships = store.list_relationships(
        source_entity_id=first["id"], target_entity_id=second["id"]
    )
    assert result["created"]["relationships"] == 1
    assert relationships[0]["relation_type"] == relation_type["id"]

    _marker, block = _story_relationship_document_block(relationships[0], store)
    assert "### 甲与乙盟：守约同盟" in block
    assert f"- 关系：{relation_type['id']}" in block
