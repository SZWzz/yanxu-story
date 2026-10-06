"""AM17（后半）：关联属性（reference）与目标删除语义。"""

from __future__ import annotations

import sqlite3

import pytest

from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_rules import MaterialError
from backend.story_state_base import StoryStateError
from material_fixtures import material_notes, material_store


def _service(tmp_path):
    store = material_store(tmp_path)
    return store, MaterialFieldService(store, material_notes(tmp_path))


def test_a_reference_property_does_not_create_a_relationship(tmp_path):
    store, fields = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    item = store.create_entity(kind="object", name="旧地图")
    field = fields.create_field("builtin:character", "参考物件", "reference")

    saved = fields.write_values(hero["id"], {field["id"]: item["id"]}, hero["revision_id"])

    assert saved["values"][field["id"]] == item["id"]
    assert saved["references"][field["id"]] == {"target_entity_id": item["id"], "status": "active"}
    # 参考属性是属性，不是第二份持有/成员关系。
    assert store.list_relationships() == []


def test_the_target_must_be_a_live_entity_of_this_project(tmp_path):
    from material_fixtures import open_material_store

    store, fields = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    field = fields.create_field("builtin:character", "参考物件", "reference")
    beta = open_material_store(tmp_path, project_id="beta")
    foreign = beta.create_entity(kind="object", name="只在 beta")

    for bad in ("", "   ", "ent_missing", foreign["id"]):
        with pytest.raises(MaterialError) as raised:
            fields.write_values(hero["id"], {field["id"]: bad}, hero["revision_id"])
        assert raised.value.code in {"invalid", "reference_inactive"}
    # 一个字节都没写进去。
    assert fields.read_values(hero["id"])["values"] == {}


def test_allowed_target_type_keys_are_enforced(tmp_path):
    store, fields = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    place = store.create_entity(kind="place", name="雾港")
    faction = store.create_entity(kind="faction", name="逐日盟")
    field = fields.create_field(
        "builtin:character", "故乡", "reference",
        config={"allowed_target_type_keys": ["builtin:place"]},
    )

    saved = fields.write_values(hero["id"], {field["id"]: place["id"]}, hero["revision_id"])
    assert saved["values"][field["id"]] == place["id"]

    with pytest.raises(MaterialError, match="not allowed"):
        fields.write_values(hero["id"], {field["id"]: faction["id"]}, saved["revision_id"])


def test_explicit_delete_refuses_while_something_points_at_it(tmp_path):
    store, fields = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    item = store.create_entity(kind="object", name="旧地图")
    field = fields.create_field("builtin:character", "参考物件", "reference")
    saved = fields.write_values(hero["id"], {field["id"]: item["id"]}, hero["revision_id"])

    current = store.get_entity(item["id"])
    with pytest.raises(StoryStateError) as refused:
        store.delete_entity(current["id"], expected_revision_id=current["revision_id"])
    message = str(refused.value)
    assert "reference_in_use" in message
    assert "参考物件" in message  # 受影响属性被列出来，作者知道要清哪个
    assert store.get_entity(item["id"]) is not None

    # 作者显式解除之后就能删了。
    fields.write_values(hero["id"], {field["id"]: None}, saved["revision_id"])
    latest = store.get_entity(item["id"])
    store.delete_entity(latest["id"], expected_revision_id=latest["revision_id"])
    assert store.get_entity(item["id"]) is None


def test_a_target_that_is_temporarily_gone_reads_as_suspended(tmp_path):
    store, fields = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    item = store.create_entity(kind="object", name="旧地图")
    field = fields.create_field("builtin:character", "参考物件", "reference")
    fields.write_values(hero["id"], {field["id"]: item["id"]}, hero["revision_id"])

    # 模拟“可恢复删除”：目标行暂时不在（外键关掉直接移走，路径与 tombstone 一致）。
    raw = sqlite3.connect(store.db_path)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        with raw:
            raw.execute(
                "DELETE FROM story_material_field_bindings WHERE project_id = ? AND entity_id = ?",
                (store.project_id, item["id"]),
            )
            raw.execute(
                "DELETE FROM entities WHERE id = ? AND project_id = ?",
                (item["id"], store.project_id),
            )
    finally:
        raw.close()

    suspended = fields.read_values(hero["id"])
    # 引用 ID 保住了，作者投影说的是“暂不可用”。
    assert suspended["values"][field["id"]] == item["id"]
    assert suspended["references"][field["id"]]["status"] == "suspended"

    # 目标以同一个 ID 回来 → 又变成有效引用，而不是悬空链接。
    raw = sqlite3.connect(store.db_path)
    try:
        with raw:
            raw.execute(
                "INSERT INTO entities (id, project_id, kind, name, summary, aliases_json, status,"
                " metadata_json, revision_id, source_stamp, created_at, updated_at)"
                " VALUES (?, ?, 'object', '旧地图', '', '[]', 'active', '{}', 'rev_back', NULL, '', '')",
                (item["id"], store.project_id),
            )
    finally:
        raw.close()

    recovered = fields.read_values(hero["id"])
    assert recovered["references"][field["id"]]["status"] == "active"
    # 写新值时目标必须是**还在**的实体：把它再移走一次，写入就该被拒。
    raw = sqlite3.connect(store.db_path)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        with raw:
            raw.execute(
                "DELETE FROM entities WHERE id = ? AND project_id = ?",
                (item["id"], store.project_id),
            )
    finally:
        raw.close()
    with pytest.raises(MaterialError) as raised:
        fields.write_values(hero["id"], {field["id"]: item["id"]}, recovered["revision_id"])
    assert raised.value.code == "reference_inactive"
