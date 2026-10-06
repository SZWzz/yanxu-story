"""AM17（前半）：单选字段的选项与 choice 值。"""

from __future__ import annotations

import pytest

from backend.story_material_field_service import MaterialFieldService
from backend.story_material_option_service import MATERIAL_OPTION_MAX_PER_FIELD
from backend.story_material_type_rules import MaterialError
from material_fixtures import material_notes, material_store


def _service(tmp_path):
    store = material_store(tmp_path)
    return store, MaterialFieldService(store, material_notes(tmp_path))


def test_options_are_bounded_and_named_uniquely(tmp_path):
    store, fields = _service(tmp_path)
    fields.create_field("builtin:character", "阵营", "choice")
    field = fields.list_fields("builtin:character")[0]

    created = fields.create_option(field["id"], "苍梧", field["revision_id"])
    assert created["option"]["label"] == "苍梧"
    assert created["option"]["active"] is True
    assert created["field_revision_id"] != field["revision_id"]

    with pytest.raises(MaterialError) as duplicate:
        fields.create_option(field["id"], " 苍梧 ", created["field_revision_id"])
    assert duplicate.value.code == "option_name_taken"

    with pytest.raises(MaterialError, match="choice fields"):
        other = fields.create_field("builtin:character", "别名", "text")
        fields.create_option(other["id"], "x", other["revision_id"])

    revision = created["field_revision_id"]
    for index in range(MATERIAL_OPTION_MAX_PER_FIELD - 1):
        revision = fields.create_option(field["id"], f"选项{index}", revision)["field_revision_id"]
    with pytest.raises(MaterialError, match="at most"):
        fields.create_option(field["id"], "又一个", revision)


def test_renaming_an_option_keeps_its_id_and_the_values(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="character", name="顾宁")
    field = fields.create_field("builtin:character", "阵营", "choice")
    option = fields.create_option(field["id"], "苍梧", field["revision_id"])
    option_id = option["option"]["id"]
    field_id = field["id"]

    saved = fields.write_values(
        entity["id"], {field_id: option_id}, entity["revision_id"],
    )
    assert saved["values"][field_id] == option_id

    renamed = fields.patch_option(
        field_id, option_id, {"label": "苍梧城"}, option["field_revision_id"]
    )

    assert renamed["option"]["id"] == option_id
    after = fields.read_values(entity["id"])
    assert after["values"][field_id] == option_id
    assert next(row for row in after["options"][field_id] if row["id"] == option_id)["label"] == "苍梧城"


def test_a_used_option_is_deactivated_not_deleted(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="character", name="顾宁")
    field = fields.create_field("builtin:character", "阵营", "choice")
    option = fields.create_option(field["id"], "苍梧", field["revision_id"])
    option_id = option["option"]["id"]
    saved = fields.write_values(entity["id"], {field["id"]: option_id}, entity["revision_id"])

    stopped = fields.patch_option(
        field["id"], option_id, {"active": False}, option["field_revision_id"]
    )
    assert stopped["option"]["active"] is False

    # 旧值照旧读得出来（停用不等于删数据）……
    assert fields.read_values(entity["id"])["values"][field["id"]] == option_id
    # ……但不能再被选。
    with pytest.raises(MaterialError) as raised:
        fields.write_values(entity["id"], {field["id"]: option_id}, saved["revision_id"])
    assert raised.value.code == "option_inactive"


def test_choice_values_must_be_live_options_of_that_field(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="character", name="顾宁")
    field = fields.create_field("builtin:character", "阵营", "choice")
    fields.create_option(field["id"], "苍梧", field["revision_id"])
    other = fields.create_field("builtin:character", "口气", "choice")
    other_option = fields.create_option(other["id"], "冷淡", other["revision_id"])

    for bad in ("", "   ", "mopt_missing"):
        with pytest.raises(MaterialError):
            fields.write_values(entity["id"], {field["id"]: bad}, entity["revision_id"])
    # 别的字段的选项也不能拿来用。
    with pytest.raises(MaterialError, match="unknown option"):
        fields.write_values(
            entity["id"], {field["id"]: other_option["option"]["id"]}, entity["revision_id"]
        )


def test_an_option_patch_is_cas_and_rejects_unknown_keys(tmp_path):
    store, fields = _service(tmp_path)
    field = fields.create_field("builtin:character", "阵营", "choice")
    option = fields.create_option(field["id"], "苍梧", field["revision_id"])

    with pytest.raises(Exception) as stale:
        fields.patch_option(field["id"], option["option"]["id"], {"label": "苍梧城"}, "stale")
    assert "revision_conflict" in str(stale.value)
    with pytest.raises(MaterialError, match="unsupported field"):
        fields.patch_option(
            field["id"], option["option"]["id"], {"colour": "red"}, option["field_revision_id"]
        )
    with pytest.raises(MaterialError, match="unknown material option"):
        fields.patch_option(
            field["id"], "mopt_missing", {"label": "x"}, option["field_revision_id"]
        )


def test_two_connections_cannot_both_add_the_same_option(tmp_path):
    from material_fixtures import open_material_store

    store, fields = _service(tmp_path)
    field = fields.create_field("builtin:character", "阵营", "choice")
    other_store = open_material_store(tmp_path)
    other = MaterialFieldService(other_store, material_notes(tmp_path))

    created = fields.create_option(field["id"], "苍梧", field["revision_id"])

    # 第二条连接手里还是旧 revision：它拒绝，而不是覆盖。
    with pytest.raises(Exception) as stale:
        other.create_option(field["id"], "苍梧", field["revision_id"])
    assert "revision_conflict" in str(stale.value)
    # 用新 revision 再试，则撞在“选项重名”上。
    with pytest.raises(MaterialError) as duplicate:
        other.create_option(field["id"], "苍梧", created["field_revision_id"])
    assert duplicate.value.code == "option_name_taken"
