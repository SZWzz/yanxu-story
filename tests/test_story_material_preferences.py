"""AM04：重点、标签与列表显示字段的作者偏好后端。

这一层要钉住四件事：偏好**不改正典**、集合（重点集合与顺序）有**独立版本**、
标签/显示字段是**有界且规范化**的、以及新行真的进了生命周期（备份/级联/快照/粘回）。
"""

from __future__ import annotations

import sqlite3

import pytest

from backend.story_commit_protocol import restore_material_preferences_rows
from backend.story_material_preferences import (
    MATERIAL_DISPLAY_FIELD_MAX,
    MATERIAL_HIGHLIGHT_READ_MAX,
    MATERIAL_TAG_MAX_CHARS,
    MATERIAL_TAG_MAX_PER_ENTITY,
    MaterialPreferencesService,
)
from backend.story_state import StoryStateError
from backend.story_state_base import StoryRevisionError
from material_fixtures import material_store

PREFERENCES_TABLES = (
    "story_material_preferences",
    "story_material_preference_order",
    "story_material_tags",
)


def _table_count(store, table: str, entity_id: str | None = None) -> int:
    sql = f"SELECT COUNT(*) FROM {table} WHERE project_id = ?"  # noqa: S608 - 白名单表名
    params: tuple[object, ...] = (store.project_id,)
    if entity_id is not None:
        sql += " AND entity_id = ?"
        params = (store.project_id, entity_id)
    with store._connect() as connection:
        return int(connection.execute(sql, params).fetchone()[0])


def _service(tmp_path, project_id: str = "alpha"):
    store = material_store(tmp_path, project_id=project_id)
    return store, MaterialPreferencesService(store)


# --------------------------------------------------------------------------- 不改正典


def test_highlight_and_tags_do_not_change_canon_revision(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")

    before = service.read(hero["id"])
    after = service.patch(
        hero["id"],
        {"highlight_order": 0, "tags": ["主线"]},
        before["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )

    assert store.get_entity(hero["id"])["revision_id"] == hero["revision_id"]
    assert after["highlight_order"] == 0
    assert after["tags"] == ["主线"]
    assert after["revision_id"] != before["revision_id"]
    assert after["collection_revision_id"] != before["collection_revision_id"]


def test_a_fresh_entity_has_no_preferences_and_no_highlight(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")

    fresh = service.read(hero["id"])

    assert fresh == {
        "entity_id": hero["id"],
        "highlight_order": None,
        "display_fields": [],
        "tags": [],
        "revision_id": "",
        "collection_revision_id": "",
    }
    assert service.read_order() == {"entity_ids": [], "collection_revision_id": ""}
    assert _table_count(store, "story_material_preferences", hero["id"]) == 0


def test_preferences_are_project_scoped(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])
    service.patch(hero["id"], {"tags": ["主线"]}, before["revision_id"])

    other_store = material_store(tmp_path, project_id="beta")
    other = MaterialPreferencesService(other_store)

    with pytest.raises(StoryStateError, match="not found"):
        other.read(hero["id"])
    with pytest.raises(StoryStateError, match="not found"):
        other.patch(hero["id"], {"tags": ["越界"]}, "")


# --------------------------------------------------------------------------- 规则


def test_unknown_patch_keys_are_refused(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])

    with pytest.raises(StoryStateError, match="unsupported material preference field"):
        service.patch(hero["id"], {"colour": "red"}, before["revision_id"])
    assert service.read(hero["id"])["revision_id"] == ""


def test_tags_are_trimmed_deduped_and_bounded(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])

    saved = service.patch(
        hero["id"],
        {"tags": ["  主线  ", "主线", "MAIN", "主线", "   "]},
        before["revision_id"],
    )
    assert saved["tags"] == ["主线", "MAIN"]

    too_many = [f"标签{index}" for index in range(MATERIAL_TAG_MAX_PER_ENTITY + 1)]
    with pytest.raises(StoryStateError, match="at most"):
        service.patch(hero["id"], {"tags": too_many}, saved["revision_id"])
    with pytest.raises(StoryStateError, match="characters"):
        service.patch(hero["id"], {"tags": ["长" * (MATERIAL_TAG_MAX_CHARS + 1)]}, saved["revision_id"])
    with pytest.raises(StoryStateError, match="list of labels"):
        service.patch(hero["id"], {"tags": "主线"}, saved["revision_id"])
    with pytest.raises(StoryStateError, match="list of labels"):
        service.patch(hero["id"], {"tags": [7]}, saved["revision_id"])

    # 被拒的那几次一个字节都没写进去。
    assert service.read(hero["id"])["tags"] == ["主线", "MAIN"]


def test_display_fields_are_bounded_and_reject_arbitrary_keys(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])

    saved = service.patch(
        hero["id"],
        {"display_fields": ["goals", "builtin:character"]},
        before["revision_id"],
    )
    assert saved["display_fields"] == ["goals", "builtin:character"]

    for bad in (
        ["a", "b", "c"],
        ["goals", "goals"],
        ["not a field id!"],
        [""],
        "goals",
    ):
        with pytest.raises(StoryStateError):
            service.patch(hero["id"], {"display_fields": bad}, saved["revision_id"])
    assert len(saved["display_fields"]) == MATERIAL_DISPLAY_FIELD_MAX


def test_a_stale_preference_revision_is_refused(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])
    saved = service.patch(hero["id"], {"tags": ["主线"]}, before["revision_id"])

    with pytest.raises(StoryRevisionError) as raised:
        service.patch(hero["id"], {"tags": ["支线"]}, before["revision_id"])
    assert raised.value.status == 409

    again = service.patch(hero["id"], {"tags": ["支线"]}, saved["revision_id"])
    assert again["tags"] == ["支线"]


# --------------------------------------------------------------------------- 集合版本


def test_only_highlight_changes_advance_the_collection_revision(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    start = service.read(hero["id"])

    tagged = service.patch(hero["id"], {"tags": ["主线"], "display_fields": ["goals"]}, start["revision_id"])
    assert tagged["collection_revision_id"] == start["collection_revision_id"]

    highlighted = service.patch(
        hero["id"],
        {"highlight_order": 3},
        tagged["revision_id"],
        expected_collection_revision=tagged["collection_revision_id"],
    )
    assert highlighted["collection_revision_id"] != start["collection_revision_id"]

    tagged_again = service.patch(hero["id"], {"tags": ["主线", "支线"]}, highlighted["revision_id"])
    assert tagged_again["collection_revision_id"] == highlighted["collection_revision_id"]


def test_changing_the_highlight_set_needs_the_collection_revision(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])

    with pytest.raises(StoryStateError, match="expected_collection_revision"):
        service.patch(hero["id"], {"highlight_order": 0}, before["revision_id"])

    saved = service.patch(
        hero["id"],
        {"highlight_order": 0},
        before["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )

    with pytest.raises(StoryRevisionError):
        service.patch(
            hero["id"],
            {"highlight_order": None},
            saved["revision_id"],
            expected_collection_revision=before["collection_revision_id"],
        )

    cleared = service.patch(
        hero["id"],
        {"highlight_order": None},
        saved["revision_id"],
        expected_collection_revision=saved["collection_revision_id"],
    )
    assert cleared["highlight_order"] is None
    assert service.read_order()["entity_ids"] == []


def test_reorder_takes_the_complete_permutation_of_the_current_highlights(tmp_path):
    store, service = _service(tmp_path)
    first = store.create_entity(kind="character", name="顾宁")
    second = store.create_entity(kind="place", name="雾港")
    third = store.create_entity(kind="object", name="铜钥匙")
    for index, entity in enumerate((first, second, third)):
        before = service.read(entity["id"])
        service.patch(
            entity["id"],
            {"highlight_order": index},
            before["revision_id"],
            expected_collection_revision=before["collection_revision_id"],
        )

    order = service.read_order()
    assert order["entity_ids"] == [first["id"], second["id"], third["id"]]

    with pytest.raises(StoryStateError, match="complete permutation"):
        service.reorder([third["id"], second["id"]], order["collection_revision_id"])
    with pytest.raises(StoryStateError, match="must not repeat"):
        service.reorder([first["id"], first["id"], second["id"]], order["collection_revision_id"])
    with pytest.raises(StoryRevisionError):
        service.reorder([third["id"], second["id"], first["id"]], "stale-revision")

    reordered = service.reorder(
        [third["id"], first["id"], second["id"]], order["collection_revision_id"]
    )
    assert reordered["entity_ids"] == [third["id"], first["id"], second["id"]]
    assert reordered["collection_revision_id"] != order["collection_revision_id"]
    assert service.read_order()["entity_ids"] == [third["id"], first["id"], second["id"]]
    assert service.read(first["id"])["highlight_order"] == 1


def test_a_second_connection_cannot_reorder_with_a_stale_collection_revision(tmp_path):
    store, service = _service(tmp_path)
    first = store.create_entity(kind="character", name="顾宁")
    second = store.create_entity(kind="place", name="雾港")
    for index, entity in enumerate((first, second)):
        before = service.read(entity["id"])
        service.patch(
            entity["id"],
            {"highlight_order": index},
            before["revision_id"],
            expected_collection_revision=before["collection_revision_id"],
        )

    order = service.read_order()
    # 另一条连接先把顺序改了：第一条连接手里的集合版本就过期了。
    service.reorder([second["id"], first["id"]], order["collection_revision_id"])

    with pytest.raises(StoryRevisionError):
        service.reorder([first["id"], second["id"]], order["collection_revision_id"])


def test_read_order_is_bounded_and_drops_deleted_entities(tmp_path):
    store, service = _service(tmp_path)
    entity_ids = [
        store.create_entity(kind="character", name=f"人物{index:03d}")["id"]
        for index in range(MATERIAL_HIGHLIGHT_READ_MAX + 5)
    ]
    for index, entity_id in enumerate(entity_ids):
        before = service.read(entity_id)
        service.patch(
            entity_id,
            {"highlight_order": index},
            before["revision_id"],
            expected_collection_revision=before["collection_revision_id"],
        )

    bounded = service.read_order()
    assert len(bounded["entity_ids"]) == MATERIAL_HIGHLIGHT_READ_MAX

    # 删掉其中一条：重点列表里不该再出现一个点开就报错的 id。
    doomed = store.get_entity(entity_ids[2])
    store.delete_entity(doomed["id"], expected_revision_id=doomed["revision_id"])
    assert entity_ids[2] not in service.read_order()["entity_ids"]


# --------------------------------------------------------------------------- 生命周期


def test_deleting_an_entity_takes_its_preferences_and_tags_with_it(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])
    service.patch(
        hero["id"],
        {"highlight_order": 0, "tags": ["主线"]},
        before["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )
    assert _table_count(store, "story_material_preferences", hero["id"]) == 1
    assert _table_count(store, "story_material_tags", hero["id"]) == 1

    current = store.get_entity(hero["id"])
    store.delete_entity(current["id"], expected_revision_id=current["revision_id"])

    assert _table_count(store, "story_material_preferences", hero["id"]) == 0
    assert _table_count(store, "story_material_tags", hero["id"]) == 0


def test_a_story_commit_carries_and_restores_preferences(tmp_path):
    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])
    service.patch(hero["id"], {"tags": ["主线"]}, before["revision_id"])
    highlighted = service.patch(
        hero["id"],
        {"highlight_order": 0},
        service.read(hero["id"])["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )

    commit = store.create_commit(message="重点基线")
    snapshot = store.get_commit(commit["id"])["snapshot"]
    assert snapshot["material_preferences"][0]["entity_id"] == hero["id"]
    assert snapshot["material_tags"][0]["label"] == "主线"
    assert snapshot["material_preference_order"][0]["revision_id"] == highlighted["collection_revision_id"]

    changed = service.patch(hero["id"], {"tags": ["支线"]}, highlighted["revision_id"])
    service.patch(
        hero["id"],
        {"highlight_order": None},
        changed["revision_id"],
        expected_collection_revision=changed["collection_revision_id"],
    )
    assert service.read_order()["entity_ids"] == []

    store.restore_commit(commit["id"])

    restored = service.read(hero["id"])
    assert restored["tags"] == ["主线"]
    assert restored["highlight_order"] == 0
    assert service.read_order()["entity_ids"] == [hero["id"]]


def test_an_old_snapshot_without_the_preference_domain_keeps_live_preferences(tmp_path):
    """旧提交没有偏好域：保留**仍存在**实体的偏好，只清掉已不存在实体的行。"""

    store, service = _service(tmp_path)
    alive = store.create_entity(kind="character", name="顾宁")
    before_alive = service.read(alive["id"])
    service.patch(alive["id"], {"tags": ["主线"]}, before_alive["revision_id"])

    doomed = store.create_entity(kind="place", name="雾港")
    before_doomed = service.read(doomed["id"])
    service.patch(doomed["id"], {"tags": ["旧地点"]}, before_doomed["revision_id"])
    # 直接删行模拟“偏好行的实体已经不在了”（外键级联开着，这里先把外键关掉再插回孤儿行不现实，
    # 所以换一条更直接的路：把这条实体从 entities 里删掉，再手工把偏好行写回去）。
    current = store.get_entity(doomed["id"])
    store.delete_entity(current["id"], expected_revision_id=current["revision_id"])
    # 外键级联挡着孤儿行，这本身就是一条证据；旧库可能在外键关掉时留下过这样的行，
    # 所以关掉外键手工写回一条，专门验「旧快照恢复」会不会把它清掉。
    raw = sqlite3.connect(store.db_path)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        with raw:
            raw.execute(
                "INSERT INTO story_material_preferences "
                "(project_id, entity_id, highlight_order, display_fields_json, revision_id, updated_at) "
                "VALUES (?, ?, NULL, '[]', 'mpref_orphan', '2026-10-05T00:00:00Z')",
                (store.project_id, doomed["id"]),
            )
    finally:
        raw.close()
    assert _table_count(store, "story_material_preferences", doomed["id"]) == 1

    with store.transaction(immediate=True) as connection:
        restore_material_preferences_rows(store, connection, {})

    assert service.read(alive["id"])["tags"] == ["主线"]
    assert _table_count(store, "story_material_preferences", doomed["id"]) == 0


def test_the_project_backup_inventory_counts_the_preference_tables():
    from backend import story_backup

    counted = set(story_backup.counted_table_names())
    assert set(PREFERENCES_TABLES) <= counted
    assert not (counted & set(story_backup.BACKUP_EXCLUSIONS))


def test_the_tombstone_snapshot_carries_the_preference_tables():
    from backend.story_entry_tombstones import _RESTORE_ORDER, SNAPSHOT_TABLES

    entity_restore = _RESTORE_ORDER["entity"]
    assert "story_material_preferences" in SNAPSHOT_TABLES
    assert "story_material_tags" in SNAPSHOT_TABLES
    # 实体行必须先回来，偏好才有归属可指。
    assert entity_restore.index("entities") < entity_restore.index("story_material_preferences")


def test_the_entity_tombstone_snapshot_carries_preferences(tmp_path):
    """粘回一条资料时，作者标过的重点与标签跟着回来（不是只回正文）。"""

    from backend.story_entry_tombstones import _snapshot

    store, service = _service(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    before = service.read(hero["id"])
    service.patch(
        hero["id"],
        {"highlight_order": 0, "tags": ["主线"]},
        before["revision_id"],
        expected_collection_revision=before["collection_revision_id"],
    )

    with store._connect() as connection:
        snapshot = _snapshot(connection, store.project_id, "entity", store.get_entity(hero["id"]))

    assert snapshot["story_material_preferences"][0]["entity_id"] == hero["id"]
    assert snapshot["story_material_tags"][0]["label"] == "主线"
