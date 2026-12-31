"""AM21：Agent 资料变更候选只暂存 pending，绝不写资料。

这里断言的是三层边界：
① 候选落库后 `entities` 一个字都不变；② 形状有界（白名单 + 上限），未知键**拒绝**而不是忽略；
③ 作者 custom（`author_only` 绑定）的资料对模型不可用，且拒绝理由不回显名字/正文。

夹具都只开 `tmp_path` 下的临时 vault（`material_store`/`material_notes`）。
"""

from __future__ import annotations

import pytest

from backend.story_material_candidates import (
    MAX_SUGGESTIONS,
    MAX_TEXT,
    apply_candidate,
    bounded_changes,
    bounded_suggestions,
    load_target,
    preview_candidate,
    stage,
)
from backend.story_material_type_service import MaterialTypeService
from backend.story_state_base import StoryStateError
from material_fixtures import material_notes, material_store


def _entity(store, name: str = "林默", summary: str = "旧简介"):
    return store.create_entity(kind="character", name=name, summary=summary)


def _count(store, table: str, where: str = "", params: tuple = ()) -> int:
    with store._connect() as connection:
        sql = f"SELECT COUNT(*) FROM {table} WHERE project_id = ?{where}"  # noqa: S608 - 常量表名
        return int(connection.execute(sql, (store.project_id, *params)).fetchone()[0])


def test_stage_only_persists_a_pending_candidate(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    before = store.get_entity(entity["id"])

    proposal = stage(
        store,
        entity["id"],
        before["revision_id"],
        {"summary": "候选简介"},
        reason="整理",
        operation_id="session-1:turn-1:call-1",
    )

    assert proposal["status"] == "pending"
    assert proposal["kind"] == "material_update"
    assert proposal["source_revision"] == before["revision_id"]
    payload = proposal["payload"]
    assert payload["entity_id"] == entity["id"]
    assert payload["changes"] == {"summary": "候选简介"}
    assert payload["reason"] == "整理"
    assert payload["expected_revision_id"] == before["revision_id"]

    after = store.get_entity(entity["id"])
    assert after["summary"] == "旧简介"
    assert after["revision_id"] == before["revision_id"]
    assert after["name"] == before["name"]


def test_stage_binds_the_stored_revision_and_refuses_a_stale_one(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    before = store.get_entity(entity["id"])

    # 不传来源版本：由服务端按库内当前 revision 绑定。
    proposal = stage(store, entity["id"], None, {"summary": "候选"})
    assert proposal["source_revision"] == before["revision_id"]

    # 模型报了一个陈旧/对不上的版本：显式拒绝，不默认接受。
    store.update_entity(
        entity["id"], expected_revision_id=before["revision_id"], summary="作者刚改过"
    )
    with pytest.raises(StoryStateError) as exc:
        stage(store, entity["id"], before["revision_id"], {"summary": "候选"})
    assert "source_revision" in str(exc.value)
    assert store.get_entity(entity["id"])["summary"] == "作者刚改过"


def test_changes_are_bounded_and_unknown_fields_are_refused():
    assert bounded_changes({"name": " 顾宁 ", "summary": " 候选简介 "}) == {
        "name": "顾宁",
        "summary": "候选简介",
    }
    assert bounded_changes({}) == {}

    with pytest.raises(StoryStateError) as exc:
        bounded_changes({"kind": "character"})
    # 未知键**拒绝**而不是静默忽略；理由里只说键名，不带任何值。
    assert "kind" in str(exc.value)

    with pytest.raises(StoryStateError):
        bounded_changes({"summary": "x" * (MAX_TEXT + 1)})
    with pytest.raises(StoryStateError):
        bounded_changes({"summary": "   "})
    with pytest.raises(StoryStateError):
        bounded_changes("不是对象")  # type: ignore[arg-type]


def test_new_attribute_suggestions_are_bounded_definitions():
    assert bounded_suggestions([{"name": "出身", "kind": "text", "note": "候选"}]) == [
        {"name": "出身", "kind": "text", "note": "候选"}
    ]
    assert bounded_suggestions(None) == []

    with pytest.raises(StoryStateError):
        bounded_suggestions([{"name": f"字段{index}"} for index in range(MAX_SUGGESTIONS + 1)])
    with pytest.raises(StoryStateError) as exc:
        bounded_suggestions([{"name": "出身", "secret": "偷读"}])
    assert "secret" in str(exc.value)
    with pytest.raises(StoryStateError):
        bounded_suggestions([{"kind": "text"}])
    with pytest.raises(StoryStateError):
        bounded_suggestions("不是列表")  # type: ignore[arg-type]


def test_new_attribute_preview_names_the_proposed_attribute(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    proposal = stage(
        store, entity["id"], entity["revision_id"],
        {"new_attribute_suggestions": [{"name": "出身", "kind": "text", "value": "渡口"}]},
    )
    field = preview_candidate(store, proposal["id"])["fields"][0]
    assert field["label"] == "建议新增扩展属性「出身」"
    assert field["after"] == "渡口"


def test_new_attribute_suggestions_do_not_write_the_field_table(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    before = store.get_entity(entity["id"])
    fields_before = _count(store, "story_material_fields")
    values_before = _count(store, "story_material_values")

    proposal = stage(
        store,
        entity["id"],
        before["revision_id"],
        {"summary": "候选", "new_attribute_suggestions": [{"name": "出身", "kind": "text"}]},
    )

    assert proposal["payload"]["changes"]["new_attribute_suggestions"] == [
        {"name": "出身", "kind": "text", "note": ""}
    ]
    assert _count(store, "story_material_fields") == fields_before
    assert _count(store, "story_material_values") == values_before


def test_author_only_custom_material_is_not_available_to_the_model(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    types = MaterialTypeService(store, notes)
    type_row = types.create_type("势力设定", base_kind="organization")
    created = types.create_material(type_row["id"], "青云宗", "绝密简介")
    assert created["model_policy"] == "author_only"

    with pytest.raises(StoryStateError) as exc:
        stage(store, created["id"], None, {"summary": "候选简介"})

    message = str(exc.value)
    assert "author-only" in message
    # 拒绝理由刻意不回显名字、正文与候选内容。
    assert "青云宗" not in message
    assert "绝密简介" not in message
    assert "候选简介" not in message
    assert _count(store, "proposals") == 0

    # 读取目标也一样被挡住。
    with pytest.raises(StoryStateError):
        load_target(store, created["id"])


def test_apply_writes_canon_with_revision_cas_and_keeps_suggestions_pending(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    before = store.get_entity(entity["id"])
    proposal = stage(
        store,
        entity["id"],
        before["revision_id"],
        {"summary": "候选简介", "new_attribute_suggestions": [{"name": "出身", "kind": "text"}]},
    )
    assert _count(store, "story_material_fields") == 0

    applied = apply_candidate(store, proposal)

    assert applied["replayed"] is False
    after = store.get_entity(entity["id"])
    assert after["summary"] == "候选简介"
    assert after["revision_id"] != before["revision_id"]
    assert applied["entity"]["revision_id"] == after["revision_id"]
    # 建议仍是建议：采用候选不会顺手写字段表。
    assert applied["pending_suggestions"] == [{"name": "出身", "kind": "text", "note": ""}]
    assert applied["applied_suggestions"] == []
    assert _count(store, "story_material_fields") == 0


def test_apply_replays_the_recorded_receipt_instead_of_writing_twice(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    before = store.get_entity(entity["id"])
    proposal = stage(store, entity["id"], before["revision_id"], {"summary": "候选简介"})

    first = apply_candidate(store, proposal)
    second = apply_candidate(store, proposal)

    assert first["replayed"] is False
    assert second["replayed"] is True
    assert second["entity"]["revision_id"] == first["entity"]["revision_id"]
    # 只写了一遍：回执让重放直接回原结果，revision 没有第二次推进。
    assert store.get_entity(entity["id"])["revision_id"] == first["entity"]["revision_id"]


def test_apply_refuses_when_the_target_moved_on(tmp_path):
    store = material_store(tmp_path)
    entity = _entity(store)
    before = store.get_entity(entity["id"])
    proposal = stage(store, entity["id"], before["revision_id"], {"summary": "候选简介"})

    moved = store.update_entity(
        entity["id"], expected_revision_id=before["revision_id"], summary="作者后改的"
    )

    with pytest.raises(StoryStateError):
        apply_candidate(store, proposal)
    assert store.get_entity(entity["id"])["summary"] == "作者后改的"
    assert store.get_entity(entity["id"])["revision_id"] == moved["revision_id"]


def test_author_side_preview_and_apply_work_for_an_author_only_material(tmp_path):
    """模型看不到的资料，作者自己仍要看得到、采用得了（闸门只在**暂存**那一侧）。"""

    store = material_store(tmp_path)
    types = MaterialTypeService(store, material_notes(tmp_path))
    row = types.create_type("势力设定", base_kind="organization")
    entry = types.create_material(row["id"], "青云宗", "旧简介")
    proposal = store.create_proposal(
        kind="material_update",
        payload={
            "entity_id": entry["id"],
            "changes": {"summary": "候选简介"},
            "reason": "作者自己经审批入口造的一张候选",
            "expected_revision_id": entry["revision_id"],
        },
        source_revision=entry["revision_id"],
    )

    # 模型侧：暂存仍然拒绝（闸门没被拆掉）。
    with pytest.raises(StoryStateError):
        stage(store, entry["id"], None, {"summary": "模型想改"})

    # 作者侧：预览与采用照常。
    preview = preview_candidate(store, proposal["id"])
    assert preview["applyable"] is True
    applied = apply_candidate(store, proposal)
    assert applied["entity"]["summary"] == "候选简介"
