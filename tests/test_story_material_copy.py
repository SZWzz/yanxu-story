"""AM20：资料复制的选择范围、幂等回执与失败语义。"""

from __future__ import annotations

import pytest

from backend.story_backup import BACKUP_EXCLUSIONS, counted_table_names
from backend.story_material_copy import MaterialCopyService
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_operations import (
    begin_operation,
    finish_operation,
    get_operation,
    reconcile_operation,
)
from backend.story_material_preferences import MaterialPreferencesService
from backend.story_state import StoryStateStore
from backend.story_state_base import StoryRevisionError, StoryStateError
from material_fixtures import material_notes, material_store, open_material_store


def _setup(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    return store, MaterialCopyService(store, notes), MaterialFieldService(store, notes)


def _rich_source(store, fields, preferences):
    hero = store.create_entity(kind="character", name="顾宁", summary="灯塔守望者")
    profile_fields = fields
    field = profile_fields.create_field("builtin:character", "灵根", "text")
    fields.write_values(hero["id"], {field["id"]: "天风雷"}, hero["revision_id"])
    # 关系端点有类型规则：`friend` 只在两条人物之间成立（浏览器用例里也踩过同一处）。
    other = store.create_entity(kind="character", name="林澈")
    reference = fields.create_field("builtin:character", "参考物件", "reference")
    saved = fields.read_values(hero["id"])
    fields.write_values(hero["id"], {reference["id"]: other["id"]}, saved["revision_id"])
    relationship = store.create_relationship(
        source_entity_id=hero["id"], target_entity_id=other["id"],
        relation_type="friend", status="active",
    )
    before = preferences.read(hero["id"])
    preferences.patch(
        hero["id"], {"highlight_order": 0, "tags": ["主线"]},
        before["revision_id"], expected_collection_revision=before["collection_revision_id"],
    )
    cognition = store.record_cognition(
        hero["id"], record_type="entity", record_id=other["id"], stance="knows", content="他认得这把钥匙"
    )
    # 上面写值/加重点都会推进实体 revision：交回**当前**那一版，别让用例拿着旧基线。
    return store.get_entity(hero["id"]), field, reference, relationship, cognition


def test_copy_preserves_custom_author_only_type_instead_of_reclassifying_as_canon(tmp_path):
    from backend.story_material_type_service import MaterialTypeService

    store, copies, fields = _setup(tmp_path)
    types = MaterialTypeService(store)
    custom = types.create_type("作者备忘", "character")
    source = types.create_material(custom["id"], "未公布的角色", "作者备忘里的别名")
    field = fields.create_field(custom["id"], "出场顺序", "text")
    fields.write_values(source["id"], {field["id"]: "第三场"}, source["revision_id"])
    source = store.get_entity(source["id"])
    args = (source["id"], "第二版备忘", ["summary", "fields"], source["revision_id"])
    preview = copies.preview(*args)
    result = copies.execute(*args, preview["preview_hash"], "custom-author-copy")
    target = types.type_for_entity(result["entity_id"])
    assert target["model_policy"] == "author_only"
    assert target["id"] == custom["id"]
    snapshot = fields.read_values(result["entity_id"])
    assert snapshot["values"] == {field["id"]: "第三场"}
    fields.write_values(result["entity_id"], {field["id"]: "第二场"}, snapshot["revision_id"])
    assert fields.read_values(source["id"])["values"] == {field["id"]: "第三场"}


def test_copy_keeps_private_fields_private_and_editable_on_each_entry(tmp_path):
    store, copies, fields = _setup(tmp_path)
    source = store.create_entity(kind="character", name="引路人")
    secret = fields.create_field("builtin:character", "个别备注", "text", owner_entity_id=source["id"])
    fields.write_values(source["id"], {secret["id"]: "原稿"}, source["revision_id"])
    source = store.get_entity(source["id"])
    args = (source["id"], "新引路人", ["fields"], source["revision_id"])
    preview = copies.preview(*args)
    result = copies.execute(*args, preview["preview_hash"], "copy-private")
    snapshot = fields.read_values(result["entity_id"])
    field, = snapshot["definitions"]
    assert field["id"] != secret["id"]
    assert field["owner_entity_id"] == result["entity_id"]
    assert field["label"] == secret["label"]
    assert snapshot["values"] == {field["id"]: "原稿"}
    fields.write_values(result["entity_id"], {field["id"]: "改稿"}, snapshot["revision_id"])
    assert fields.read_values(source["id"])["values"] == {secret["id"]: "原稿"}
    assert copies.execute(*args, preview["preview_hash"], "copy-private")["entity_id"] == result["entity_id"]


def test_copy_does_not_include_an_empty_reference_binding_without_permission(tmp_path):
    store, copies, fields = _setup(tmp_path)
    source = store.create_entity(kind="character", name="司钟人")
    reference = fields.create_field("builtin:character", "联系人", "reference")
    fields.attach_fields(source["id"], [reference["id"]], source["revision_id"])
    source = store.get_entity(source["id"])
    args = (source["id"], "新司钟人", ["fields"], source["revision_id"])
    preview = copies.preview(*args)
    assert preview["copy_payload"]["fields"] == []
    result = copies.execute(*args, preview["preview_hash"], "empty-reference")
    assert fields.read_values(result["entity_id"])["definitions"] == []
    selected = copies.preview(source["id"], "带引用", ["reference_fields"], source["revision_id"])
    assert [row["field_id"] for row in selected["copy_payload"]["reference_fields"]] == [reference["id"]]


def test_copy_remaps_private_choices_along_with_the_selected_option(tmp_path):
    store, copies, fields = _setup(tmp_path)
    source = store.create_entity(kind="character", name="守门人")
    field = fields.create_field("builtin:character", "班次", "choice", owner_entity_id=source["id"])
    dawn = fields.create_option(field["id"], "清晨", field["revision_id"])
    dusk = fields.create_option(field["id"], "黄昏", dawn["field_revision_id"])
    fields.write_values(source["id"], {field["id"]: dusk["option"]["id"]}, source["revision_id"])
    source = store.get_entity(source["id"])
    args = (source["id"], "副手", ["fields"], source["revision_id"])
    result = copies.execute(*args, copies.preview(*args)["preview_hash"], "copy-choice")
    snapshot = fields.read_values(result["entity_id"])
    copied, = snapshot["definitions"]
    choices = snapshot["options"][copied["id"]]
    assert [item["label"] for item in choices] == ["清晨", "黄昏"]
    assert snapshot["values"][copied["id"]] == choices[1]["id"] != dusk["option"]["id"]
    fields.write_values(result["entity_id"], {copied["id"]: choices[0]["id"]}, snapshot["revision_id"])
    assert fields.read_values(source["id"])["values"] == {field["id"]: dusk["option"]["id"]}


def test_a_copy_of_an_author_only_entry_is_unavailable_to_the_agent(tmp_path):
    from backend.story_material_candidates import stage
    from backend.story_material_type_service import MaterialTypeService

    store, copies, _ = _setup(tmp_path)
    types = MaterialTypeService(store)
    custom = types.create_type("秘密线索", "organization")
    source = types.create_material(custom["id"], "线索甲", "仅作者可见的原文")
    args = (source["id"], "甲的副本", ["summary"], source["revision_id"])
    result = copies.execute(*args, copies.preview(*args)["preview_hash"], "copy-author-only")
    with pytest.raises(StoryStateError, match="author-only") as exc:
        stage(store, result["entity_id"], None, {"summary": "候选简介"})
    assert "甲的副本" not in str(exc.value)
    assert "仅作者可见的原文" not in str(exc.value)


def test_only_the_selected_paths_are_copied(tmp_path):
    store, copies, fields = _setup(tmp_path)
    preferences = MaterialPreferencesService(store)
    hero, field, reference, relationship, cognition = _rich_source(store, fields, preferences)

    preview = copies.preview(hero["id"], "顾宁（副本）", ["summary", "fields"], hero["revision_id"])
    assert preview["copy_payload"]["summary"] == "灯塔守望者"
    assert preview["copy_payload"]["profile"] is None
    assert preview["selected_paths"] == ["summary", "fields"]

    result = copies.execute(
        hero["id"], "顾宁（副本）", ["summary", "fields"], hero["revision_id"],
        preview["preview_hash"], "op-copy-basic",
    )

    assert result["status"] == "completed"
    new_id = result["entity_id"]
    assert new_id != hero["id"]
    copied = store.get_entity(new_id)
    assert copied["name"] == "顾宁（副本）"
    assert copied["summary"] == "灯塔守望者"

    after = fields.read_values(new_id)
    assert after["values"][field["id"]] == "天风雷"
    # reference 默认不复制。
    assert reference["id"] not in after["values"]
    # 关系/认知/重点/标签一个都不跟着走。
    assert [row["id"] for row in store.list_relationships()] == [relationship["id"]]
    assert [row["id"] for row in store.list_cognitions(knower_entity_id=new_id)] == []
    assert MaterialPreferencesService(store).read(new_id)["tags"] == []
    assert MaterialPreferencesService(store).read(new_id)["highlight_order"] is None


def test_reference_values_need_an_explicit_selection(tmp_path):
    store, copies, fields = _setup(tmp_path)
    preferences = MaterialPreferencesService(store)
    hero, _field, reference, _relationship, _cognition = _rich_source(store, fields, preferences)

    preview = copies.preview(
        hero["id"], "带关联的副本", ["fields", "reference_fields"], hero["revision_id"]
    )
    result = copies.execute(
        hero["id"], "带关联的副本", ["fields", "reference_fields"], hero["revision_id"],
        preview["preview_hash"], "op-copy-refs",
    )

    copied = fields.read_values(result["entity_id"])
    assert copied["values"][reference["id"]] == _field_previous_target(store, hero["id"], reference["id"])
    assert copied["references"][reference["id"]]["status"] == "active"


def _field_previous_target(store, entity_id: str, field_id: str) -> str:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT target_entity_id FROM story_material_values WHERE project_id = ? AND entity_id = ? AND field_id = ?",
            (store.project_id, entity_id, field_id),
        ).fetchone()
    return str(row["target_entity_id"])


def test_the_same_operation_id_does_not_create_a_second_copy(tmp_path):
    store, copies, fields = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")
    before = [row["id"] for row in store.list_entities(status=None)]
    preview = copies.preview(hero["id"], "顾宁副本", ["summary"], hero["revision_id"])

    one = copies.execute(
        hero["id"], "顾宁副本", ["summary"], hero["revision_id"], preview["preview_hash"], "op-copy-1"
    )
    two = copies.execute(
        hero["id"], "顾宁副本", ["summary"], hero["revision_id"], preview["preview_hash"], "op-copy-1"
    )

    assert one["entity_id"] == two["entity_id"]
    after = [row["id"] for row in store.list_entities(status=None)]
    assert len(after) == len(before) + 1
    assert get_operation(store, "op-copy-1")["status"] == "completed"


def test_the_same_operation_with_different_parameters_is_refused(tmp_path):
    store, copies, _fields = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    preview = copies.preview(hero["id"], "副本一", ["summary"], hero["revision_id"])
    copies.execute(
        hero["id"], "副本一", ["summary"], hero["revision_id"], preview["preview_hash"], "op-copy-2"
    )

    other = copies.preview(hero["id"], "副本二", ["summary"], hero["revision_id"])
    with pytest.raises(StoryStateError, match="operation_conflict"):
        copies.execute(
            hero["id"], "副本二", ["summary"], hero["revision_id"], other["preview_hash"], "op-copy-2"
        )


def test_a_stale_source_revision_refuses_the_copy(tmp_path):
    store, copies, _fields = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="旧简介")
    preview = copies.preview(hero["id"], "顾宁副本", ["summary"], hero["revision_id"])

    store.update_entity(hero["id"], summary="改过的简介", expected_revision_id=hero["revision_id"])

    with pytest.raises(StoryRevisionError) as stale:
        copies.execute(
            hero["id"], "顾宁副本", ["summary"], hero["revision_id"], preview["preview_hash"],
            "op-copy-stale",
        )
    assert stale.value.status == 409
    assert get_operation(store, "op-copy-stale") is None


def test_two_connections_do_not_both_create_a_copy(tmp_path):
    store, copies, _fields = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")
    preview = copies.preview(hero["id"], "顾宁副本", ["summary"], hero["revision_id"])

    first = copies.execute(
        hero["id"], "顾宁副本", ["summary"], hero["revision_id"], preview["preview_hash"], "op-race"
    )

    other_store = open_material_store(tmp_path)
    second = MaterialCopyService(other_store, material_notes(tmp_path)).execute(
        hero["id"], "顾宁副本", ["summary"], hero["revision_id"], preview["preview_hash"], "op-race"
    )

    assert second["status"] == "completed"
    assert second["replayed"] is True
    assert second["operation"]["entity_id"] == first["entity_id"]
    assert len([row for row in store.list_entities(status=None) if row["name"] == "顾宁副本"]) == 1


def test_an_in_flight_receipt_is_not_replayed(tmp_path):
    store, copies, _fields = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")
    preview = copies.preview(hero["id"], "顾宁副本", ["summary"], hero["revision_id"])
    # 造一条**真的**未终态回执：指纹按服务文档化的形状算，这样才走到“in_flight”那一支
    # （指纹不符会先被 operation_conflict 拦住，那是另一条用例）。
    from backend.story_material_operations import operation_hash

    payload_hash = operation_hash({
        "source_id": hero["id"],
        "source_revision": hero["revision_id"],
        "new_name": "顾宁副本",
        "selected_paths": ["summary"],
    })
    with store.transaction(immediate=True) as connection:
        connection.execute(
            """
            INSERT INTO story_material_operations
            (project_id, operation_id, kind, status, payload_hash, result_json, created_at, updated_at)
            VALUES (?, 'op-inflight', 'material_copy', 'running', ?, '{}', '', '')
            """,
            (store.project_id, payload_hash),
        )

    result = copies.execute(
        hero["id"], "顾宁副本", ["summary"], hero["revision_id"], preview["preview_hash"], "op-inflight"
    )

    assert result["status"] == "running"
    assert result["replayed"] is False
    assert not [row for row in store.list_entities(status=None) if row["name"] == "顾宁副本"]


def test_receipts_survive_reopen_and_follow_the_project(tmp_path):
    store, copies, _fields = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")
    preview = copies.preview(hero["id"], "顾宁副本", ["summary"], hero["revision_id"])
    copies.execute(
        hero["id"], "顾宁副本", ["summary"], hero["revision_id"], preview["preview_hash"], "op-persist"
    )

    assert "story_material_operations" in set(counted_table_names())
    assert "story_material_operations" not in BACKUP_EXCLUSIONS
    assert get_operation(store, "op-persist")["status"] == "completed"

    reopened = StoryStateStore(tmp_path / "vault", project_id="alpha")
    assert get_operation(reopened, "op-persist")["status"] == "completed"

    reopened.delete_project("alpha")
    with reopened._connect() as connection:
        left = connection.execute(
            "SELECT COUNT(*) FROM story_material_operations WHERE project_id = 'alpha'"
        ).fetchone()[0]
    assert int(left) == 0


def _receipt(store, *, operation_id: str, status: str, result: dict | None = None) -> None:
    # 开与结各自一个连接/事务：`finish_operation` 会另开连接读回执（生产路径也是分开的）。
    with store._connect() as connection:
        begin_operation(
            store, connection, operation_id=operation_id, kind="material_copy", payload_hash="h"
        )
    with store._connect() as connection:
        finish_operation(
            store, connection, operation_id=operation_id, status=status, result=result or {}
        )


def _verdict(store, operation_id: str) -> dict:
    return reconcile_operation(
        store,
        operation_id=operation_id,
        entity_exists=lambda entity_id: store.get_entity(entity_id) is not None,
    )


def test_reconcile_says_consistent_when_the_recorded_target_is_still_there(tmp_path):
    store, _copies, _fields = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    _receipt(store, operation_id="op-ok", status="completed", result={"entity_id": hero["id"]})

    verdict = _verdict(store, "op-ok")

    assert verdict == {
        "operation_id": "op-ok",
        "verdict": "consistent",
        "status": "completed",
        "entity_id": hero["id"],
    }


def test_reconcile_reports_inconsistency_instead_of_a_fake_success(tmp_path):
    """回执说完成、目标却不在（被删/恢复不一致）：如实报告，不返回虚假成功。"""

    store, _copies, _fields = _setup(tmp_path)
    _receipt(store, operation_id="op-gone", status="completed", result={"entity_id": "ent_gone"})

    verdict = _verdict(store, "op-gone")

    assert verdict["verdict"] == "inconsistent"
    assert verdict["entity_id"] == "ent_gone"


def test_reconcile_keeps_an_unfinished_receipt_pending(tmp_path):
    store, _copies, _fields = _setup(tmp_path)
    with store._connect() as connection:
        begin_operation(
            store, connection, operation_id="op-running", kind="material_copy", payload_hash="h"
        )

    assert _verdict(store, "op-running")["verdict"] == "pending"


def test_reconcile_without_a_receipt_says_nothing_was_written(tmp_path):
    store, _copies, _fields = _setup(tmp_path)

    verdict = _verdict(store, "op-missing")

    assert verdict["verdict"] == "unknown"
    assert verdict["status"] is None
