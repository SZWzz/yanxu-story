"""Plan A · Task 2：实体/世界的执行门 —— 安全阀必须在任何写入之前。

修订计划 §1.3、§3 Task 2。用真 parser + 真临时 store，不走 HTTP。
"""

from backend.story_knowledge import sync_story_rule_documents

from story_identity_fixtures import (
    asset_holder,
    ids_by_name,
    identity_vault,  # noqa: F401  （fixture 靠模块命名空间暴露给 pytest）
    names_by_id,
    write_doc,
    write_world_doc,
)


def test_insert_at_top_keeps_entity_ids_and_their_attachments(identity_vault):
    """在最上面插一条：其余人物必须还是原来那些记录，挂件不许跟着位置跑。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙", "丙"])
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    portrait = store.add_asset(
        record_type="entity",
        record_id=before["甲"],
        role="portrait",
        media_path="media/甲.png",
        label="甲",
    )
    relation = store.create_relationship(
        source_entity_id=before["甲"],
        target_entity_id=before["乙"],
        relation_type="friend",
    )
    cognition = store.record_cognition(
        before["甲"],
        record_type="relationship",
        record_id=relation["id"],
        stance="believes",
        content="甲 以为乙在撒谎",
    )
    grant = store.add_visibility_grant(
        record_type="relationship",
        record_id=relation["id"],
        entity_id=before["乙"],
    )

    write_people(["丁", "甲", "乙", "丙"])
    result = sync_story_rule_documents(notes, store)

    after = ids_by_name(store)
    assert after["甲"] == before["甲"]
    assert after["乙"] == before["乙"]
    assert after["丙"] == before["丙"]
    assert after["丁"] not in before.values()

    assert asset_holder(store, portrait["id"]) == "甲"
    assert names_by_id(store)[
        store.list_cognitions(knower_entity_id=before["甲"])[0]["knower_entity_id"]
    ] == "甲"
    assert cognition["knower_entity_id"] == before["甲"]
    grants = store.list_visibility_grants(record_type="relationship", record_id=relation["id"])
    assert [item["entity_id"] for item in grants] == [before["乙"]]
    assert grant["entity_id"] == before["乙"]

    applied = {
        item.record_id: item.action for item in result["applied_entries"]["entities"]
    }
    assert applied[before["甲"]] in {"updated", "unchanged"}
    assert applied[after["丁"]] == "created"
    assert result["created"]["entities"] == 1
    assert result["deleted"]["entities"] == 0


def test_move_within_one_save_keeps_entity_ids(identity_vault):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙", "丙"])
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_people(["乙", "丙", "甲"])
    result = sync_story_rule_documents(notes, store)

    assert ids_by_name(store) == before
    assert result["created"]["entities"] == 0
    assert result["deleted"]["entities"] == 0


def test_rename_in_place_keeps_the_same_id_and_does_not_fork(identity_vault):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_people(["丁", "乙"])
    sync_story_rule_documents(notes, store)

    after = ids_by_name(store)
    assert set(after) == {"丁", "乙"}
    assert after["丁"] == before["甲"]
    assert after["乙"] == before["乙"]


def test_second_sync_creates_updates_and_deletes_nothing(identity_vault):
    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    result = sync_story_rule_documents(notes, store)

    assert result["created"]["entities"] == 0
    assert result["updated"]["entities"] == 0
    assert result["deleted"]["entities"] == 0
    assert result["documents"]["entities"]["applied"] == 2
    assert ids_by_name(store) == before
    assert [item.action for item in result["applied_entries"]["entities"]] == [
        "unchanged",
        "unchanged",
    ]


def test_ambiguous_module_performs_no_persistent_write(identity_vault, monkeypatch):
    """修订计划原样给出的判据：歧义模块一个 writer 都不许碰到。"""

    store, notes, write_people = identity_vault
    write_people(["甲", "乙"])
    sync_story_rule_documents(notes, store)
    before = store.list_entities(status=None)
    write_people(["戊", "丁", "乙"])

    def reject_write(*args, **kwargs):
        raise AssertionError("ambiguous module reached a writer")

    monkeypatch.setattr(store, "create_entity", reject_write)
    monkeypatch.setattr(store, "update_entity", reject_write)
    monkeypatch.setattr(store, "delete_entity", reject_write)
    result = sync_story_rule_documents(notes, store)

    assert result["needs_decision"]
    assert store.list_entities(status=None) == before
    assert result["applied_entries"]["entities"] == []


def test_world_rule_reorder_keeps_ids(identity_vault):
    store, notes, _write_people = identity_vault
    write_world_doc(notes, [("时代", "蒸汽与潮汐"), ("灯塔", "月蚀前点亮")])
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_world_doc(notes, [("灯塔", "月蚀前点亮"), ("时代", "蒸汽与潮汐")])
    result = sync_story_rule_documents(notes, store)

    assert ids_by_name(store) == before
    assert result["created"]["entities"] == 0
    assert result["deleted"]["entities"] == 0


def test_marked_block_survives_replaced_metadata(identity_vault):
    """作者把 metadata 换掉了：marker 仍要认领那条记录，不许新建第二条同名记录。"""

    store, notes, _write_people = identity_vault
    created = store.create_entity(kind="world_rule", name="时代", summary="蒸汽与潮汐")
    write_doc(
        notes,
        "世界.md",
        "# 世界设定\n\n## 规则\n\n"
        f"<!-- storyide:entity:{created['id']} -->\n"
        "- 时代：蒸汽与潮汐\n",
    )
    store.update_entity(
        created["id"],
        metadata={"author_edit": "我改过 metadata"},
        expected_revision_id=created["revision_id"],
    )

    result = sync_story_rule_documents(notes, store)

    rows = [row for row in store.list_entities(status=None) if row.get("name") == "时代"]
    assert len(rows) == 1
    assert rows[0]["id"] == created["id"]
    assert result["created"]["entities"] == 0
    assert result["needs_decision"] == []
