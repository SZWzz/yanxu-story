"""AM10：作者类型目录的规则（预设投影、重名、上限、停用、CAS、在用不可删）。"""

from __future__ import annotations

import pytest

from backend.story_material_type_rules import (
    MATERIAL_TYPE_LABEL_MAX_CHARS,
    MATERIAL_TYPE_MAX_PER_PROJECT,
    MaterialError,
)
from backend.story_material_type_service import MaterialTypeService
from backend.story_state_base import StoryRevisionError
from material_fixtures import material_notes, material_store


def _service(tmp_path, project_id: str = "alpha"):
    store = material_store(tmp_path, project_id=project_id)
    return store, MaterialTypeService(store, material_notes(tmp_path))


def test_builtin_types_are_projected_from_the_kind_catalog(tmp_path):
    _store, types = _service(tmp_path)

    rows = types.list_types()
    by_id = {row["id"]: row for row in rows}

    assert set(by_id) >= {
        "builtin:world", "builtin:character", "builtin:organization", "builtin:faction",
        "builtin:place", "builtin:object", "builtin:term", "builtin:world_rule",
    }
    assert by_id["builtin:place"]["label"] == "地点"
    assert by_id["builtin:place"]["base_kind"] == "place"
    assert by_id["builtin:place"]["is_builtin"] is True
    # 没有把 generic 当预设类型发出去（它只承载自定义类型）。
    assert "builtin:generic" not in by_id
    assert all(not row["id"].startswith("mtype_") for row in rows)


def test_type_rename_keeps_entity_identity(tmp_path):
    store, types = _service(tmp_path)
    race = types.create_type("种族")
    entity = types.create_material(race["id"], "龙族")

    renamed = types.patch_type(race["id"], {"label": "族群"}, race["revision_id"])

    assert store.get_entity(entity["id"])["kind"] == "generic"
    assert renamed["id"] == race["id"]
    assert renamed["label"] == "族群"
    assert renamed["revision_id"] != race["revision_id"]
    listed = next(row for row in types.list_types() if row["id"] == race["id"])
    assert listed["label"] == "族群"


def test_type_labels_are_normalized_and_reserved_names_are_taken(tmp_path):
    _store, types = _service(tmp_path)
    first = types.create_type("种族")

    for taken in ("种族", " 种族 ", "种族\u3000"):
        with pytest.raises(MaterialError) as raised:
            types.create_type(taken)
        assert raised.value.code == "type_name_taken"

    for reserved in ("人物", "地点", "事件", "故事线", "事实", "普通资料", "character"):
        with pytest.raises(MaterialError, match="reserved"):
            types.create_type(reserved)

    # 同名且不同 base_kind 也不合并：名字在项目内唯一。
    with pytest.raises(MaterialError) as raised:
        types.create_type("种族", base_kind="place")
    assert raised.value.code == "type_name_taken"
    assert first["base_kind"] == "generic"


def test_type_label_and_count_are_bounded(tmp_path):
    _store, types = _service(tmp_path)

    with pytest.raises(MaterialError, match="at most"):
        types.create_type("长" * (MATERIAL_TYPE_LABEL_MAX_CHARS + 1))
    with pytest.raises(MaterialError, match="must not be empty"):
        types.create_type("   ")
    with pytest.raises(MaterialError, match="unsupported material base kind"):
        types.create_type("异界", base_kind="planet")

    for index in range(MATERIAL_TYPE_MAX_PER_PROJECT):
        types.create_type(f"类型{index:02d}")
    with pytest.raises(MaterialError, match="at most"):
        types.create_type("再一个")


def test_base_kind_is_immutable_and_revisions_are_cas(tmp_path):
    _store, types = _service(tmp_path)
    created = types.create_type("种族", base_kind="place")

    with pytest.raises(MaterialError, match="base_kind cannot be changed"):
        types.patch_type(created["id"], {"base_kind": "character"}, created["revision_id"])
    with pytest.raises(MaterialError, match="unsupported field"):
        types.patch_type(created["id"], {"colour": "red"}, created["revision_id"])
    with pytest.raises(StoryRevisionError) as raised:
        types.patch_type(created["id"], {"label": "族群"}, "stale")
    assert raised.value.status == 409

    updated = types.patch_type(created["id"], {"label": "族群"}, created["revision_id"])
    assert updated["base_kind"] == "place"


def test_inactive_type_refuses_new_entries_but_keeps_old_ones(tmp_path):
    store, types = _service(tmp_path)
    created = types.create_type("种族")
    entity = types.create_material(created["id"], "龙族")

    stopped = types.patch_type(created["id"], {"active": False}, created["revision_id"])

    assert stopped["active"] is False
    assert created["id"] not in {row["id"] for row in types.list_types()}
    assert created["id"] in {row["id"] for row in types.list_types(include_inactive=True)}
    with pytest.raises(MaterialError) as raised:
        types.create_material(created["id"], "凤族")
    assert raised.value.code == "type_inactive"

    # 旧资料仍可编辑（正典这边的写入没有被类型停用挡住）。
    updated = store.update_entity(
        entity["id"], summary="换过一遍简介", expected_revision_id=entity["revision_id"]
    )
    assert updated["summary"] == "换过一遍简介"
    assert types.type_for_entity(entity["id"])["active"] is False


def test_deleting_a_type_needs_it_to_be_empty(tmp_path):
    _store, types = _service(tmp_path)
    empty = types.create_type("种族")
    used = types.create_type("门派")
    types.create_material(used["id"], "青云宗")

    types.delete_type(empty["id"], empty["revision_id"])
    assert empty["id"] not in {row["id"] for row in types.list_types(include_inactive=True)}

    with pytest.raises(MaterialError) as raised:
        types.delete_type(used["id"], used["revision_id"])
    assert raised.value.code == "type_in_use"
    assert raised.value.status == 409
    with pytest.raises(MaterialError, match="builtin"):
        types.delete_type("builtin:place", "")


def test_types_are_project_scoped(tmp_path):
    _store, alpha_types = _service(tmp_path, "alpha")
    alpha = alpha_types.create_type("种族")

    _beta_store, beta_types = _service(tmp_path, "beta")

    assert alpha["id"] not in {row["id"] for row in beta_types.list_types(include_inactive=True)}
    with pytest.raises(MaterialError, match="unknown material type"):
        beta_types.patch_type(alpha["id"], {"label": "越界"}, alpha["revision_id"])
    # 同名类型在两个项目里各建一份是可以的（项目隔离）。
    beta = beta_types.create_type("种族")
    assert beta["id"] != alpha["id"]


def test_type_for_entity_falls_back_to_the_preset_projection(tmp_path):
    store, types = _service(tmp_path)
    legacy = store.create_entity(kind="location", name="旧灯塔")

    projection = types.type_for_entity(legacy["id"])

    assert projection["id"] == "builtin:place"
    assert projection["base_kind"] == "place"
    assert projection["is_builtin"] is True
    assert projection["model_policy"] == "canon"
