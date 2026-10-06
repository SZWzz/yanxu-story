"""AM11：扩展字段的**定义**（上限、配置、CAS、私有/共享、删除）。"""

from __future__ import annotations

import pytest

from backend.story_material_field_rules import (
    MATERIAL_FIELD_LABEL_MAX_CHARS,
    MATERIAL_FIELD_MAX_PER_PROJECT,
)
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_rules import MaterialError
from backend.story_state_base import StoryRevisionError, _now
from backend.story_material_type_service import MaterialTypeService
from material_fixtures import material_notes, material_store, open_material_store


def _service(tmp_path, project_id: str = "alpha"):
    store = material_store(tmp_path, project_id=project_id)
    return store, MaterialFieldService(store, material_notes(tmp_path))


def test_field_definition_bounds_and_value_types(tmp_path):
    _store, fields = _service(tmp_path)

    field = fields.create_field("builtin:object", "充能", "number", config={"unit": "格"})
    assert field["value_type"] == "number"
    assert field["config"] == {"unit": "格"}
    assert field["is_private"] is False

    with pytest.raises(MaterialError, match="must not be empty"):
        fields.create_field("builtin:object", "   ", "text")
    with pytest.raises(MaterialError, match="at most"):
        fields.create_field("builtin:object", "长" * (MATERIAL_FIELD_LABEL_MAX_CHARS + 1), "text")
    with pytest.raises(MaterialError, match="unsupported field value type"):
        fields.create_field("builtin:object", "层级", "rich_text")
    with pytest.raises(MaterialError, match="unknown material type"):
        fields.create_field("builtin:not-a-kind", "层级", "text")


def test_field_config_is_strictly_bounded(tmp_path):
    _store, fields = _service(tmp_path)

    with pytest.raises(MaterialError, match="unsupported field config key"):
        fields.create_field("builtin:object", "重量", "number", config={"default": 1})
    with pytest.raises(MaterialError, match="unit must be at most"):
        fields.create_field("builtin:object", "重量", "number", config={"unit": "单" * 21})
    with pytest.raises(MaterialError, match="only applies to reference"):
        fields.create_field("builtin:object", "重量", "number", config={"allowed_target_type_keys": ["builtin:place"]})

    reference = fields.create_field(
        "builtin:object", "出处", "reference",
        config={"allowed_target_type_keys": ["builtin:place", "builtin:organization"]},
    )
    assert reference["config"]["allowed_target_type_keys"] == ["builtin:place", "builtin:organization"]

    with pytest.raises(MaterialError, match="at most 50"):
        fields.create_field(
            "builtin:object", "太多", "reference",
            config={"allowed_target_type_keys": [f"builtin:{index}" for index in range(51)]},
        )
    with pytest.raises(MaterialError, match="duplicate allowed target type"):
        fields.create_field(
            "builtin:object", "重复", "reference",
            config={"allowed_target_type_keys": ["builtin:place", "builtin:place"]},
        )


def test_a_project_can_hold_at_most_two_thousand_definitions(tmp_path):
    store, fields = _service(tmp_path)
    with store.transaction(immediate=True) as connection:
        for index in range(MATERIAL_FIELD_MAX_PER_PROJECT):
            connection.execute(
                """
                INSERT INTO story_material_fields
                (project_id, id, type_key, owner_entity_id, label, value_type, config_json,
                 active, sort_order, revision_id, created_at, updated_at)
                VALUES (?, ?, 'builtin:object', NULL, ?, 'text', '{}', 1, ?, 'r', ?, ?)
                """,
                (store.project_id, f"mfield_{index}", f"字段{index}", index, _now(), _now()),
            )

    with pytest.raises(MaterialError, match="at most"):
        fields.create_field("builtin:object", "第一千零一个", "text")


def test_field_patch_is_cas_and_keeps_identity(tmp_path):
    _store, fields = _service(tmp_path)
    field = fields.create_field("builtin:place", "交通", "text")

    with pytest.raises(StoryRevisionError) as raised:
        fields.patch_field(field["id"], {"label": "通行"}, "stale")
    assert raised.value.status == 409
    with pytest.raises(MaterialError, match="unsupported field"):
        fields.patch_field(field["id"], {"width": 3}, field["revision_id"])
    with pytest.raises(MaterialError, match="promote"):
        fields.patch_field(field["id"], {"type_key": "builtin:object"}, field["revision_id"])

    renamed = fields.patch_field(field["id"], {"label": "通行"}, field["revision_id"])
    assert renamed["id"] == field["id"]
    assert renamed["label"] == "通行"
    assert renamed["revision_id"] != field["revision_id"]
    assert fields.list_fields("builtin:place")[0]["label"] == "通行"


def test_value_type_change_needs_an_empty_field(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="充能器")
    field = fields.create_field("builtin:object", "充能", "number")
    saved = fields.write_values(entity["id"], {field["id"]: "0"}, entity["revision_id"])

    with pytest.raises(MaterialError) as raised:
        fields.patch_field(field["id"], {"value_type": "text"}, field["revision_id"])
    assert raised.value.code == "field_type_in_use"
    assert raised.value.status == 409

    cleared = fields.write_values(entity["id"], {field["id"]: None}, saved["revision_id"])
    assert field["id"] not in cleared["values"]
    converted = fields.patch_field(field["id"], {"value_type": "text"}, field["revision_id"])
    assert converted["value_type"] == "text"


def test_private_fields_bind_atomically_and_promote_in_place(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="铜钥匙")
    other = store.create_entity(kind="object", name="旧钥匙")

    private = fields.create_field("builtin:object", "锈迹", "text", entity["id"])
    assert private["is_private"] is True
    assert [row["id"] for row in fields.read_values(entity["id"])["definitions"]] == [private["id"]]
    assert fields.read_values(other["id"])["definitions"] == []

    # 私有字段不能挂到别的资料上。
    with pytest.raises(MaterialError, match="private field only binds"):
        fields.attach_fields(other["id"], [private["id"]], other["revision_id"])
    # 私有字段必须属于这条资料自己的类型。
    place = store.create_entity(kind="place", name="雾港")
    with pytest.raises(MaterialError, match="own material type"):
        fields.create_field("builtin:object", "越界", "text", place["id"])

    saved = fields.write_values(entity["id"], {private["id"]: "轻锈"}, entity["revision_id"])
    promoted = fields.promote_field(private["id"], private["revision_id"])

    assert promoted["id"] == private["id"]
    assert promoted["is_private"] is False
    # 推广**不复制原值**到别的条目。
    assert fields.read_values(other["id"])["values"] == {}
    assert fields.read_values(entity["id"])["values"] == saved["values"]


def test_deleting_a_field_needs_it_to_be_empty(tmp_path):
    store, fields = _service(tmp_path)
    entity = store.create_entity(kind="object", name="充能器")
    empty = fields.create_field("builtin:object", "空字段", "text")
    used = fields.create_field("builtin:object", "充能", "number")
    fields.write_values(entity["id"], {used["id"]: "1"}, entity["revision_id"])

    fields.delete_field(empty["id"], empty["revision_id"])
    assert empty["id"] not in {row["id"] for row in fields.list_fields("builtin:object")}
    with pytest.raises(MaterialError) as raised:
        fields.delete_field(used["id"], used["revision_id"])
    assert raised.value.code == "field_in_use"


def test_shared_definitions_do_not_auto_bind_or_fill(tmp_path):
    store, fields = _service(tmp_path)
    object_entity = store.create_entity(kind="object", name="铜钥匙")
    other_object = store.create_entity(kind="object", name="旧钥匙")
    fields.create_field("builtin:object", "外观", "text")

    assert fields.read_values(object_entity["id"])["definitions"] == []
    assert fields.read_values(other_object["id"])["definitions"] == []
    # 目录里查得到（供界面挑），但条目上一个绑定都没有。
    assert len(fields.list_fields("builtin:object")) == 1


def test_fields_are_project_scoped(tmp_path):
    store, alpha_fields = _service(tmp_path, "alpha")
    field = alpha_fields.create_field("builtin:object", "充能", "number")
    alpha_entity = store.create_entity(kind="object", name="铜钥匙")
    alpha_fields.write_values(alpha_entity["id"], {field["id"]: "1"}, alpha_entity["revision_id"])

    beta_store = open_material_store(tmp_path, project_id="beta")
    beta_fields = MaterialFieldService(beta_store, material_notes(tmp_path))

    assert beta_fields.list_fields("builtin:object") == []
    with pytest.raises(MaterialError, match="unknown material field"):
        beta_fields.patch_field(field["id"], {"label": "越界"}, "")


def test_values_snapshot_carries_the_author_type(tmp_path):
    """价值观照带回**作者类型**：详情面板不必依赖列表投影那一页有没有这一条。"""

    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    fields = MaterialFieldService(store, notes)
    row = types.create_type("种族", base_kind="generic")
    entry = types.create_material(row["id"], "雾海族")
    preset = store.create_entity(kind="character", name="顾宁")

    assert fields.read_values(entry["id"])["type_key"] == row["id"]
    assert fields.read_values(preset["id"])["type_key"] == "builtin:character"
