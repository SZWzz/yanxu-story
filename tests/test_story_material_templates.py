"""AM18：作者模板的定义、预览与应用（只补绑定、不写值、重复应用幂等）。"""

from __future__ import annotations

import pytest

from backend.story_material_field_service import MaterialFieldService
from backend.story_material_template_service import (
    MATERIAL_TEMPLATE_FIELD_MAX,
    MATERIAL_TEMPLATE_MAX_PER_PROJECT,
    MaterialTemplateService,
)
from backend.story_material_type_rules import MaterialError
from backend.story_state_base import StoryRevisionError
from material_fixtures import material_notes, material_store, open_material_store


def _services(tmp_path, project_id: str = "alpha"):
    store = material_store(tmp_path, project_id=project_id)
    notes = material_notes(tmp_path)
    return store, MaterialFieldService(store, notes), MaterialTemplateService(store, notes)


def test_a_template_is_bounded_and_only_references_its_own_type(tmp_path):
    _store, fields, templates = _services(tmp_path)
    place_fields = [fields.create_field("builtin:place", f"地点字段{index}", "text") for index in range(3)]
    character_field = fields.create_field("builtin:character", "人物字段", "text")

    template = templates.create_template("builtin:place", "港口起点", [row["id"] for row in place_fields])
    assert template["field_ids"] == [row["id"] for row in place_fields]
    assert template["active"] is True

    with pytest.raises(MaterialError, match="does not belong to this type"):
        templates.create_template("builtin:place", "越界", [character_field["id"]])
    with pytest.raises(MaterialError, match="at most 32"):
        templates.create_template(
            "builtin:place", "太多",
            [fields.create_field("builtin:place", f"额外{index}", "text")["id"]
             for index in range(MATERIAL_TEMPLATE_FIELD_MAX + 1)],
        )
    with pytest.raises(MaterialError, match="unknown material type"):
        templates.create_template("builtin:not-a-kind", "无类型", [])

    for index in range(MATERIAL_TEMPLATE_MAX_PER_PROJECT - 1):
        templates.create_template("builtin:place", f"模板{index}", [place_fields[0]["id"]])
    with pytest.raises(MaterialError, match="at most"):
        templates.create_template("builtin:place", "又一个", [place_fields[0]["id"]])


def test_template_cannot_bind_place_fields_to_a_character(tmp_path):
    store, fields, templates = _services(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    field = fields.create_field("builtin:place", "气候", "text")
    template = templates.create_template("builtin:place", "港口", [field["id"]])
    with pytest.raises(MaterialError, match="type"):
        templates.preview(hero["id"], template["id"], hero["revision_id"], template["revision_id"])
    with pytest.raises(MaterialError, match="type"):
        templates.patch_template(template["id"], {"type_key": "builtin:character"}, template["revision_id"])
    assert fields.read_values(hero["id"])["definitions"] == []


def test_shared_template_cannot_include_an_entry_private_field(tmp_path):
    store, fields, templates = _services(tmp_path)
    port = store.create_entity(kind="place", name="雾港")
    private = fields.create_field("builtin:place", "本港备注", "text", owner_entity_id=port["id"])
    with pytest.raises(MaterialError, match="private"):
        templates.create_template("builtin:place", "港口", [private["id"]])
    assert templates.list_templates("builtin:place") == []


@pytest.mark.parametrize("patch", [{"active": False}, {"label": "天气变更"}])
def test_template_must_revalidate_the_reviewed_field_definitions(tmp_path, patch):
    store, fields, templates = _services(tmp_path)
    port = store.create_entity(kind="place", name="雾港")
    field = fields.create_field("builtin:place", "气候", "text")
    template = templates.create_template("builtin:place", "港口", [field["id"]])
    args = (port["id"], template["id"], port["revision_id"], template["revision_id"])
    preview = templates.preview(*args)
    fields.patch_field(field["id"], patch, field["revision_id"])
    with pytest.raises(StoryRevisionError):
        templates.apply(*args, preview["preview_hash"])
    assert fields.read_values(port["id"])["definitions"] == []
    assert store.get_entity(port["id"])["revision_id"] == port["revision_id"]


def test_preview_and_apply_add_bindings_without_writing_values(tmp_path):
    store, fields, templates = _services(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    first = fields.create_field("builtin:place", "交通", "text")
    second = fields.create_field("builtin:place", "层级", "number")
    template = templates.create_template("builtin:place", "港口起点", [first["id"], second["id"]])

    preview = templates.preview(entity["id"], template["id"], entity["revision_id"], template["revision_id"])
    assert preview["add_fields"] == [first["id"], second["id"]]
    assert preview["existing_fields"] == []
    assert preview["values_written"] == 0

    applied = templates.apply(
        entity["id"], template["id"], entity["revision_id"], template["revision_id"],
        preview["preview_hash"],
    )
    assert applied["added_field_ids"] == [first["id"], second["id"]]
    assert applied["values_written"] == 0

    after = fields.read_values(entity["id"])
    # 绑定的读取顺序是 `ORDER BY field_id`（稳定），不假设插入顺序。
    assert sorted(row["id"] for row in after["definitions"]) == sorted([first["id"], second["id"]])
    assert after["values"] == {}  # 模板不生成空值


def test_reapplying_a_template_is_idempotent_and_keeps_values(tmp_path):
    store, fields, templates = _services(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    field = fields.create_field("builtin:place", "交通", "text")
    template = templates.create_template("builtin:place", "港口起点", [field["id"]])

    first_preview = templates.preview(
        entity["id"], template["id"], entity["revision_id"], template["revision_id"]
    )
    applied = templates.apply(
        entity["id"], template["id"], entity["revision_id"], template["revision_id"],
        first_preview["preview_hash"],
    )
    saved = fields.write_values(
        entity["id"], {field["id"]: "渡船"}, applied["revision_id"]
    )

    again = templates.preview(
        entity["id"], template["id"], saved["revision_id"], template["revision_id"]
    )
    assert again["add_fields"] == []
    assert again["existing_fields"] == [field["id"]]
    second = templates.apply(
        entity["id"], template["id"], saved["revision_id"], template["revision_id"],
        again["preview_hash"],
    )
    assert second["added_field_ids"] == []
    # 旧值没有被模板覆盖。
    assert fields.read_values(entity["id"])["values"] == {field["id"]: "渡船"}


def test_a_stale_preview_or_revision_is_refused(tmp_path):
    store, fields, templates = _services(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    field = fields.create_field("builtin:place", "交通", "text")
    template = templates.create_template("builtin:place", "港口起点", [field["id"]])
    preview = templates.preview(
        entity["id"], template["id"], entity["revision_id"], template["revision_id"]
    )

    with pytest.raises(StoryRevisionError) as stale_hash:
        templates.apply(
            entity["id"], template["id"], entity["revision_id"], template["revision_id"],
            "sha256:wrong",
        )
    assert stale_hash.value.code == "preview_stale"

    moved = fields.write_values(entity["id"], {field["id"]: "渡船"}, applied_revision := entity["revision_id"])
    with pytest.raises(StoryRevisionError) as stale_entity:
        templates.apply(
            entity["id"], template["id"], entity["revision_id"], template["revision_id"],
            preview["preview_hash"],
        )
    assert stale_entity.value.status == 409

    renamed = templates.patch_template(
        template["id"], {"label": "港口起点（改）"}, template["revision_id"]
    )
    with pytest.raises(StoryRevisionError) as stale_template:
        templates.apply(
            entity["id"], template["id"], moved["revision_id"], template["revision_id"],
            preview["preview_hash"],
        )
    assert stale_template.value.status == 409
    # 用新的模板 revision 重新预览即可。
    fresh = templates.preview(
        entity["id"], template["id"], moved["revision_id"], renamed["revision_id"]
    )
    assert fresh["preview_hash"] != preview["preview_hash"]


def test_selection_is_explicit_and_bounded_to_the_template(tmp_path):
    store, fields, templates = _services(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    first = fields.create_field("builtin:place", "交通", "text")
    second = fields.create_field("builtin:place", "层级", "number")
    outside = fields.create_field("builtin:place", "别的", "text")
    template = templates.create_template("builtin:place", "港口起点", [first["id"], second["id"]])

    only_first = templates.preview(
        entity["id"], template["id"], entity["revision_id"], template["revision_id"], [first["id"]]
    )
    assert only_first["add_fields"] == [first["id"]]
    # 空列表 = 一个都不采用（不是“全部”）。
    none_selected = templates.preview(
        entity["id"], template["id"], entity["revision_id"], template["revision_id"], []
    )
    assert none_selected["add_fields"] == []
    with pytest.raises(MaterialError, match="not part of this template"):
        templates.preview(
            entity["id"], template["id"], entity["revision_id"], template["revision_id"],
            [outside["id"]],
        )


def test_templates_are_project_scoped_and_inactive_templates_refuse(tmp_path):
    store, fields, templates = _services(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    field = fields.create_field("builtin:place", "交通", "text")
    template = templates.create_template("builtin:place", "港口起点", [field["id"]])

    beta_store = open_material_store(tmp_path, project_id="beta")
    beta = MaterialTemplateService(beta_store, material_notes(tmp_path))
    assert beta.list_templates() == []
    # 用 beta 自己的实体去问 alpha 的模板：模板查不到（项目隔离），而不是“实体找不到”。
    beta_entity = beta_store.create_entity(kind="place", name="beta 的港")
    with pytest.raises(MaterialError, match="unknown material template"):
        beta.preview(beta_entity["id"], template["id"], beta_entity["revision_id"], template["revision_id"])

    stopped = templates.patch_template(template["id"], {"active": False}, template["revision_id"])
    assert stopped["active"] is False
    assert templates.list_templates() == []
    with pytest.raises(MaterialError) as inactive:
        templates.preview(entity["id"], template["id"], entity["revision_id"], stopped["revision_id"])
    assert inactive.value.code == "template_inactive"


def test_a_commit_round_trips_templates(tmp_path):
    store, fields, templates = _services(tmp_path)
    entity = store.create_entity(kind="place", name="雾港")
    field = fields.create_field("builtin:place", "交通", "text")
    template = templates.create_template("builtin:place", "港口起点", [field["id"]])

    commit = store.create_commit(message="模板基线")
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert snapshot["material_templates"][0]["label"] == "港口起点"

    templates.patch_template(template["id"], {"label": "改过的模板"}, template["revision_id"])
    store.restore_commit(commit["id"])

    restored = templates.list_templates()
    assert [row["label"] for row in restored] == ["港口起点"]
    # 恢复之后仍然可用（预览对得上）。
    preview = templates.preview(
        entity["id"], restored[0]["id"], store.get_entity(entity["id"])["revision_id"],
        restored[0]["revision_id"],
    )
    assert preview["add_fields"] == [field["id"]]


def test_a_snapshot_template_without_its_field_definition_is_refused(tmp_path):
    from backend.story_commit_protocol import _restore_material_template_rows

    store, _fields, _templates = _services(tmp_path)

    with pytest.raises(Exception, match="missing field definition"):
        with store.transaction(immediate=True) as connection:
            _restore_material_template_rows(store, connection, {
                "material_templates": [{
                    "project_id": store.project_id,
                    "id": "mtpl_x",
                    "label": "半截模板",
                    "type_key": "builtin:place",
                    "field_ids_json": '["mfield_missing"]',
                    "active": 1,
                    "revision_id": "mtplrev_x",
                }],
            })
