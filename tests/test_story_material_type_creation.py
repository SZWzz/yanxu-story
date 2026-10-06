"""AM10：原子创建与绑定（实体 + 绑定一个事务；失败不留孤实体），以及绑定后的模型范围。"""

from __future__ import annotations

import pytest

from backend import story_material_type_service as type_service_module
from backend.story_material_type_rules import MaterialError
from backend.story_material_type_service import MaterialTypeService
from material_fixtures import material_notes, material_store, open_material_store

SENTINEL = "MATERIAL_SENTINEL_952"


def _service(tmp_path, project_id: str = "alpha"):
    store = material_store(tmp_path, project_id=project_id)
    return store, MaterialTypeService(store, material_notes(tmp_path))


def _binding_count(store, entity_id: str | None = None) -> int:
    sql = "SELECT COUNT(*) FROM story_material_bindings WHERE project_id = ?"
    params: list[object] = [store.project_id]
    if entity_id is not None:
        sql += " AND entity_id = ?"
        params.append(entity_id)
    with store._connect() as connection:
        return int(connection.execute(sql, params).fetchone()[0])


def test_a_custom_entry_is_created_with_its_binding(tmp_path):
    store, types = _service(tmp_path)
    race = types.create_type("种族")

    created = types.create_material(race["id"], "龙族", "住在山脊上")

    assert created["type_id"] == race["id"]
    assert created["base_kind"] == "generic"
    assert created["model_policy"] == "author_only"
    assert store.get_entity(created["id"])["kind"] == "generic"
    assert _binding_count(store, created["id"]) == 1
    assert types.type_for_entity(created["id"])["id"] == race["id"]
    assert types.type_for_entity(created["id"])["model_policy"] == "author_only"


def test_a_custom_entry_based_on_a_preset_keeps_the_preset_capability(tmp_path):
    store, types = _service(tmp_path)
    villain = types.create_type("反派头目", base_kind="character")
    place_kind = types.create_type("秘境", base_kind="place")
    rule_kind = types.create_type("家规", base_kind="world_rule")

    boss = types.create_material(villain["id"], "示例人物")
    secret = types.create_material(place_kind["id"], "密室")
    rule = types.create_material(rule_kind["id"], "不夜行")

    # 基于预设的派生类型走原来的档案能力（kind 就是那个预设），但绑定仍然只给作者。
    assert store.get_entity(boss["id"])["kind"] == "character"
    assert store.get_entity(secret["id"])["kind"] == "place"
    assert store.get_entity(rule["id"])["kind"] == "world_rule"
    assert types.type_for_entity(boss["id"])["id"] == villain["id"]
    assert _binding_count(store, boss["id"]) == 1


def test_a_custom_entry_is_author_only_for_the_model(tmp_path):
    store, types = _service(tmp_path)
    race = types.create_type("种族")
    created = types.create_material(race["id"], "龙族", SENTINEL)

    verdict = store.record_scope(record_type="entity", record_id=created["id"])

    # AM09 预置的绑定分支现在真的生效了。
    assert verdict["allowed"] is False
    assert SENTINEL not in str(verdict)
    # 作者自己当然还读得到。
    assert store.get_entity(created["id"])["summary"] == SENTINEL


def test_creation_is_atomic_and_leaves_no_orphan_entity(tmp_path, monkeypatch):
    store, types = _service(tmp_path)
    race = types.create_type("种族")
    with store._connect() as connection:
        before = int(connection.execute(
            "SELECT COUNT(*) FROM entities WHERE project_id = ?", (store.project_id,)
        ).fetchone()[0])

    def boom(*_args, **_kwargs):
        raise RuntimeError("binding insert failed")

    monkeypatch.setattr(type_service_module, "insert_binding", boom)

    with pytest.raises(RuntimeError):
        types.create_material(race["id"], "龙族", "不该留下半条")

    with store._connect() as connection:
        after = int(connection.execute(
            "SELECT COUNT(*) FROM entities WHERE project_id = ?", (store.project_id,)
        ).fetchone()[0])
    assert after == before
    assert _binding_count(store) == 0
    assert [row["name"] for row in store.list_entities(status=None)] == []


def test_a_preset_type_creates_a_plain_entity_and_no_binding(tmp_path):
    store, types = _service(tmp_path)

    created = types.create_material("builtin:organization", "青云宗")

    assert store.get_entity(created["id"])["kind"] == "organization"
    assert created["model_policy"] == "canon"
    assert _binding_count(store, created["id"]) == 0
    with pytest.raises(MaterialError, match="unknown material type"):
        types.create_material("builtin:generic", "不该有这种类型")
    with pytest.raises(MaterialError, match="unknown material type"):
        types.create_material("mtype_missing", "也不该有")


def test_deleting_the_entity_takes_the_binding_with_it(tmp_path):
    store, types = _service(tmp_path)
    race = types.create_type("种族")
    created = types.create_material(race["id"], "龙族")
    assert _binding_count(store, created["id"]) == 1

    current = store.get_entity(created["id"])
    store.delete_entity(current["id"], expected_revision_id=current["revision_id"])

    assert _binding_count(store, created["id"]) == 0
    # 类型还在（删的是条目，不是目录）。
    assert race["id"] in {row["id"] for row in types.list_types(include_inactive=True)}


def test_the_tombstone_snapshot_and_commit_carry_the_binding():
    from backend.story_commit_protocol import SNAPSHOT_DOMAINS
    from backend.story_entry_tombstones import SNAPSHOT_TABLES

    assert "story_material_bindings" in SNAPSHOT_TABLES
    domain = next(d for d in SNAPSHOT_DOMAINS if d.name == "material_preferences")
    assert "material_types" in domain.keys
    assert "material_bindings" in domain.keys


def test_a_commit_round_trips_types_and_bindings(tmp_path):
    store, types = _service(tmp_path)
    race = types.create_type("种族")
    created = types.create_material(race["id"], "龙族", "山脊上的族")

    commit = store.create_commit(message="类型基线")
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert snapshot["material_types"][0]["label"] == "种族"
    assert snapshot["material_bindings"][0]["entity_id"] == created["id"]

    # 把类型改名 + 条目改简介，然后回到那一版。
    types.patch_type(race["id"], {"label": "族群"}, race["revision_id"])
    entity = store.get_entity(created["id"])
    store.update_entity(
        entity["id"], summary="改过的简介", expected_revision_id=entity["revision_id"]
    )

    store.restore_commit(commit["id"])

    restored = types.list_types(include_inactive=True)
    assert next(row for row in restored if row["id"] == race["id"])["label"] == "种族"
    assert store.get_entity(created["id"])["summary"] == "山脊上的族"
    assert types.type_for_entity(created["id"])["id"] == race["id"]


def test_the_entry_kind_cannot_be_patched_around_the_type(tmp_path):
    store, types = _service(tmp_path)
    race = types.create_type("种族")
    created = types.create_material(race["id"], "龙族")
    current = store.get_entity(created["id"])

    # 改 kind 等于换能力（也就是绕过“base_kind 建好不可改”）：拒绝。
    with pytest.raises(Exception) as raised:
        store.update_entity(
            current["id"], kind="character", expected_revision_id=current["revision_id"]
        )
    assert "owned by its material type" in str(raised.value)
    assert store.get_entity(current["id"])["kind"] == "generic"

    # 同一张资料改别的字段照旧。
    renamed = store.update_entity(
        current["id"], name="龙族（改）", expected_revision_id=current["revision_id"]
    )
    assert renamed["name"] == "龙族（改）"

    # 没有绑定的普通资料不受这条限制（既有语义不变）。
    plain = store.create_entity(kind="character", name="顾宁")
    promoted = store.update_entity(
        plain["id"], kind="organization", expected_revision_id=plain["revision_id"]
    )
    assert promoted["kind"] == "organization"


def test_two_connections_cannot_both_move_the_type_revision(tmp_path):
    store, types = _service(tmp_path)
    created = types.create_type("种族")

    # 另一条连接（同库不同 store）先改一次：第一条手里的 revision 就过期了。
    other_store = open_material_store(tmp_path)  # 同一个临时 vault 的第二条连接
    other = MaterialTypeService(other_store, material_notes(tmp_path))
    moved = other.patch_type(created["id"], {"label": "族群"}, created["revision_id"])
    assert moved["revision_id"] != created["revision_id"]

    with pytest.raises(Exception) as raised:
        types.patch_type(created["id"], {"label": "种族"}, created["revision_id"])
    assert "revision_conflict" in str(raised.value)
    assert next(
        row for row in types.list_types() if row["id"] == created["id"]
    )["label"] == "族群"
