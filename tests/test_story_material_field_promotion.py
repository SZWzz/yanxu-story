"""AM16 收尾：私有字段提升为共享的影响预览与执行。

只开 `tmp_path` 临时 vault。语义要点：提升**保 field_id**、**保原值**、**不复制值**，
影响面只算「同类型、还活着、不是自己」的那些条目。
"""

from __future__ import annotations

import pytest

from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_service import MaterialTypeService
from backend.story_state import StoryStateError
from material_fixtures import material_notes, material_store


def _setup(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    fields = MaterialFieldService(store, notes)
    row = types.create_type("势力设定", base_kind="organization")
    owner = types.create_material(row["id"], "青云宗", "发起提升的那一条")
    sibling = types.create_material(row["id"], "灯塔教")
    third = types.create_material(row["id"], "雾海族")
    other = store.create_entity(kind="organization", name="无类型商会")
    archived = types.create_material(row["id"], "旧宗门")
    store.update_entity(
        archived["id"], expected_revision_id=archived["revision_id"], status="archived"
    )
    field = fields.create_field(row["id"], "灵根", "text", owner["id"])
    return store, fields, owner, sibling, third, other, archived, field


def test_promotion_preview_counts_the_other_live_entries_of_the_same_type(tmp_path):
    _store, fields, owner, _sibling, _third, _other, _archived, field = _setup(tmp_path)

    preview = fields.preview_promotion(field["id"])

    assert preview["status"] == "private"
    assert preview["field_id"] == field["id"]
    assert preview["label"] == "灵根"
    assert preview["owner_entity_id"] == owner["id"]
    # 只有同类型、还活着、不是自己的那两条。
    assert preview["affected_entry_count"] == 2
    assert sorted(preview["sample_entry_names"]) == ["灯塔教", "雾海族"]
    assert preview["keeps_values"] is True
    assert preview["copies_values"] is False
    assert preview["field_revision_id"] == field["revision_id"]
    assert preview["preview_hash"]


def test_promotion_preview_for_a_shared_field_is_idempotent(tmp_path):
    store = material_store(tmp_path)
    fields = MaterialFieldService(store, material_notes(tmp_path))
    shared = fields.create_field("builtin:character", "出身", "text")

    preview = fields.preview_promotion(shared["id"])

    assert preview["status"] == "already_shared"
    assert preview["affected_entry_count"] == 0
    assert preview["sample_entry_names"] == []
    assert preview["preview_hash"] == ""


def test_promotion_preview_refuses_an_unknown_field(tmp_path):
    store = material_store(tmp_path)
    fields = MaterialFieldService(store, material_notes(tmp_path))

    with pytest.raises(StoryStateError):
        fields.preview_promotion("mfield_missing")


def test_promotion_keeps_identity_and_the_owners_value(tmp_path):
    _store, fields, owner, sibling, _third, _other, _archived, field = _setup(tmp_path)
    before = fields.read_values(owner["id"])
    fields.write_values(owner["id"], {field["id"]: "天风雷"}, before["revision_id"])
    preview = fields.preview_promotion(field["id"])

    promoted = fields.promote_field(
        field["id"], preview["field_revision_id"], preview_hash=preview["preview_hash"]
    )

    assert promoted["id"] == field["id"]
    assert promoted["is_private"] is False
    # 原值还在（提升不是复制）。
    assert fields.read_values(owner["id"])["values"][field["id"]] == "天风雷"
    # 同类型的目录里现在有这个字段（别的条目“看得到”），但没有被偷偷绑定、也没有值。
    catalog = {row["id"]: row for row in fields.list_fields(field["type_key"])}
    assert field["id"] in catalog
    assert catalog[field["id"]]["is_private"] is False
    sibling_values = fields.read_values(sibling["id"])
    assert sibling_values["values"].get(field["id"]) in (None, "")


def test_promotion_refuses_a_stale_revision_or_preview_hash(tmp_path):
    _store, fields, _owner, _sibling, _third, _other, _archived, field = _setup(tmp_path)
    preview = fields.preview_promotion(field["id"])

    with pytest.raises(StoryStateError):
        fields.promote_field(field["id"], preview["field_revision_id"], preview_hash="deadbeef")

    fields.patch_field(field["id"], {"label": "灵根（改）"}, preview["field_revision_id"])
    with pytest.raises(StoryStateError):
        fields.promote_field(
            field["id"], preview["field_revision_id"], preview_hash=preview["preview_hash"]
        )
    # 拒绝之后没有半份改动：字段仍是私有的。
    rows = fields.list_fields(owner_entity_id=_owner["id"], include_inactive=True)
    assert [row["id"] for row in rows] == [field["id"]]
    assert rows[0]["is_private"] is True
