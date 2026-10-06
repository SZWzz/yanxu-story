"""AM13：D 阶段资料的生命周期矩阵与真实恢复证据。

矩阵那一半是“登记对不对”，下面每一段是**真的重开/恢复/删除一遍**：
不拿“表存在”当能力，也不拿静态表名清单替代真实恢复。
"""

from __future__ import annotations

import sqlite3

import pytest

from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_lifecycle import (
    MATERIAL_TABLES,
    assert_material_lifecycle_registered,
    delete_strategy,
    lifecycle_gaps,
    lifecycle_matrix,
)
from backend.story_material_preferences import MaterialPreferencesService
from backend.story_material_type_service import MaterialTypeService
from backend.story_state import StoryStateStore
from backend.story_state_base import StoryStateError
from material_fixtures import material_notes, material_store


def test_every_material_table_has_a_complete_lifecycle_registration():
    assert_material_lifecycle_registered()
    assert lifecycle_gaps() == []

    matrix = lifecycle_matrix()
    assert set(matrix) == set(MATERIAL_TABLES)
    for table, row in matrix.items():
        assert row["backup_counted"] is True, table
        assert row["commit_snapshot"] is True, table
        assert row["scope"] in {"entity", "project"}, table
        assert delete_strategy(table)["project_delete"] == "project-scoped table sweep"


def test_the_whole_material_domain_survives_a_real_backup_and_restore(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    fields = MaterialFieldService(store, notes)
    preferences = MaterialPreferencesService(store)

    entries = {}
    for kind in ("character", "place", "organization"):
        row = store.create_entity(kind=kind, name=f"{kind}资料")
        entries[kind] = row

    race = types.create_type("种族")
    custom = types.create_material(race["id"], "龙族", "山脊上的族")
    number_field = fields.create_field("builtin:place", "层级", "number")
    private_field = fields.create_field("builtin:place", "暗号", "text", entries["place"]["id"])
    place_values = fields.write_values(
        entries["place"]["id"], {number_field["id"]: "0", private_field["id"]: "潮汐"},
        entries["place"]["revision_id"],
    )
    before = preferences.read(entries["character"]["id"])
    preferences.patch(
        entries["character"]["id"],
        {"highlight_order": 0, "tags": ["主线"]},
        before["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )

    backup_path = tmp_path / "backups" / "story.sqlite3"
    create_story_backup(store, notes, backup_path)
    # 破坏：改名 + 改值 + 删字段绑定，然后从备份恢复。
    types.patch_type(race["id"], {"label": "族群"}, race["revision_id"])
    fields.write_values(
        entries["place"]["id"], {number_field["id"]: "9"}, place_values["revision_id"]
    )

    result = restore_story_backup(backup_path, tmp_path / "restored", project_id=store.project_id)
    assert result  # 回执形状由既有的恢复服务决定；这里的证据是下面真打开它
    restored_root = tmp_path / "restored"
    assert (restored_root / ".storyide" / "story.sqlite3").is_file()
    # 恢复出来的是一棵**新的 vault**：按同样方式再打开一次，而不是把回执当 store 用。
    restored = StoryStateStore(restored_root, project_id=store.project_id)

    types_after = MaterialTypeService(restored, notes)
    fields_after = MaterialFieldService(restored, notes)
    preferences_after = MaterialPreferencesService(restored)
    assert next(row for row in types_after.list_types() if row["id"] == race["id"])["label"] == "种族"
    assert types_after.type_for_entity(custom["id"])["id"] == race["id"]
    assert fields_after.read_values(entries["place"]["id"])["values"][number_field["id"]] == "0"
    assert preferences_after.read(entries["character"]["id"])["tags"] == ["主线"]
    # 恢复出来的库要能继续用（新写入落得下去）。
    assert fields_after.create_field("builtin:place", "续写字段", "text")["id"]


def test_project_deletion_sweeps_every_material_table(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    fields = MaterialFieldService(store, notes)
    preferences = MaterialPreferencesService(store)

    entity = store.create_entity(kind="place", name="雾港")
    race = types.create_type("种族")
    types.create_material(race["id"], "龙族")
    field = fields.create_field("builtin:place", "交通", "text")
    fields.write_values(entity["id"], {field["id"]: "渡船"}, entity["revision_id"])
    before = preferences.read(entity["id"])
    preferences.patch(entity["id"], {"tags": ["主线"]}, before["revision_id"])

    with store._connect() as connection:
        scoped = set(store._project_scoped_tables(connection))
    assert set(MATERIAL_TABLES) <= scoped, sorted(set(MATERIAL_TABLES) - scoped)

    store.delete_project(store.project_id)

    with store._connect() as connection:
        remaining = {
            table: connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE project_id = ?', (store.project_id,)
            ).fetchone()[0]
            for table in MATERIAL_TABLES
        }
    assert all(count == 0 for count in remaining.values()), remaining


def test_an_explicit_delete_is_not_resurrected_by_a_tombstone(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    fields = MaterialFieldService(store, notes)
    entity = store.create_entity(kind="object", name="铜钥匙")
    field = fields.create_field("builtin:object", "外观", "text", entity["id"])
    fields.write_values(entity["id"], {field["id"]: "旧铜"}, entity["revision_id"])

    current = store.get_entity(entity["id"])
    store.delete_entity(current["id"], expected_revision_id=current["revision_id"])

    with store._connect() as connection:
        for table in ("story_material_fields", "story_material_field_bindings", "story_material_values"):
            column = "owner_entity_id" if table == "story_material_fields" else "entity_id"
            left = connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE project_id = ? AND {column} = ?',
                (store.project_id, entity["id"]),
            ).fetchone()[0]
            assert left == 0, table
    assert [row["name"] for row in store.list_entities(status=None)] == []


def test_a_snapshot_with_values_but_no_definitions_is_refused_before_writing(tmp_path):
    from backend.story_commit_protocol import restore_material_field_rows

    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    entity = store.create_entity(kind="object", name="充能器")
    fields = MaterialFieldService(store, notes)
    field = fields.create_field("builtin:object", "充能", "number")
    fields.write_values(entity["id"], {field["id"]: "0"}, entity["revision_id"])

    broken = {
        "material_fields": [],
        "material_options": [],
        "material_field_bindings": [
            {"project_id": store.project_id, "entity_id": entity["id"], "field_id": field["id"]},
        ],
        "material_values": [
            {
                "project_id": store.project_id, "entity_id": entity["id"],
                "field_id": field["id"], "value_json": '"0"',
            },
        ],
    }

    with pytest.raises(StoryStateError, match="without its definition"):
        with store.transaction(immediate=True) as connection:
            restore_material_field_rows(store, connection, broken)

    # 整份拒绝：原来的定义与值一个都没动。
    assert fields.read_values(entity["id"])["values"] == {field["id"]: "0"}


def test_reopening_the_vault_keeps_the_material_domain_readable(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    fields = MaterialFieldService(store, notes)
    entity = store.create_entity(kind="place", name="雾港")
    race = types.create_type("种族")
    types.create_material(race["id"], "龙族")
    field = fields.create_field("builtin:place", "交通", "text")
    fields.write_values(entity["id"], {field["id"]: "渡船"}, entity["revision_id"])

    reopened = StoryStateStore(tmp_path / "vault", project_id="alpha")

    assert next(row for row in MaterialTypeService(reopened, notes).list_types() if row["id"] == race["id"])
    assert MaterialFieldService(reopened, notes).read_values(entity["id"])["values"] == {field["id"]: "渡船"}
    with sqlite3.connect(reopened.db_path) as connection:
        version = connection.execute(
            "SELECT value FROM schema_meta WHERE key = 'schema_version'"
        ).fetchone()[0]
    assert int(version) >= 5
