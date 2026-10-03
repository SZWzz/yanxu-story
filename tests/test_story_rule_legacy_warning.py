"""A·Task 4：存量**位置键**身份的可见告警 —— 只告警，不改数据。"""

from backend.story_knowledge import sync_story_rule_documents

from story_identity_fixtures import identity_vault, people_doc, write_doc  # noqa: F401


def test_a_moved_positional_identity_is_reported_without_changing_data(identity_vault):
    store, notes, _ = identity_vault
    write_doc(notes, "人物.md", people_doc("甲", "乙", "丙"))
    sync_story_rule_documents(notes, store)
    before = {row["name"]: row["id"] for row in store.list_entities(status=None)}
    assert len(before) == 3

    # 删掉中间一条：后面条目的位置键整体前移 ⇒ 存量位置键身份已经漂移，应当只告警
    write_doc(notes, "人物.md", people_doc("甲", "丙"))
    result = sync_story_rule_documents(notes, store)

    assert any("位置键" in warning for warning in result["warnings"]), result["warnings"]
    after = {row["name"]: row["id"] for row in store.list_entities(status=None)}
    assert after["甲"] == before["甲"]
    assert after["丙"] == before["丙"]


def test_a_document_whose_positions_never_moved_does_not_warn(identity_vault):
    store, notes, _ = identity_vault
    write_doc(notes, "人物.md", people_doc("甲", "乙"))
    sync_story_rule_documents(notes, store)

    result = sync_story_rule_documents(notes, store)

    assert result["warnings"] == [], result["warnings"]
