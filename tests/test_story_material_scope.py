"""AM09：新普通资料与自定义资料的默认仅作者范围。

这一层只钉一件事：**默认安全**。`generic` 条目（以及 AM10 之后的自定义绑定）不进模型输入，
不管有没有视角、有没有认知/披露；而且判定本身不许把名字、正文或“藏了多少条”带出来。
"""

from __future__ import annotations

import json

import pytest

from backend.story_entity_kind_catalog import (
    can_create_story_entity,
    get_story_entity_kind_definition,
    list_story_entity_type_definitions,
)
from backend.story_material_scope import (
    AUTHOR_MATERIAL_DOCUMENTS,
    MATERIAL_DOCUMENT_MODEL_EXCLUSION_REASON,
    MATERIAL_MODEL_EXCLUSION_REASON,
    model_input_exclusion,
)
from backend.story_state_base import ENTITY_KINDS
from material_fixtures import create_material_project, material_api_client, material_store  # noqa: F401

SENTINEL = "SCOPE_SENTINEL_731"


def _generic(tmp_path, **over):
    store = material_store(tmp_path)
    entity = store.create_entity(kind="generic", name="谜底", summary=SENTINEL, **over)
    return store, entity


def test_generic_summary_does_not_enter_model(tmp_path):
    store, entity = _generic(tmp_path)

    verdict = store.record_scope(record_type="entity", record_id=entity["id"])

    assert verdict["allowed"] is False
    assert SENTINEL not in str(verdict)
    assert verdict["reason"] == MATERIAL_MODEL_EXCLUSION_REASON
    assert verdict["reasons"] == [MATERIAL_MODEL_EXCLUSION_REASON]
    # 结论里没有“藏了多少条”这类计数（数字本身就是信号）。
    assert verdict["asset_count"] == 0
    assert verdict["pov_grant_count"] == 0
    assert "coverage_gap" in verdict and verdict["coverage_gap"] is False


def test_the_verdict_never_carries_the_body_even_as_a_diff():
    import pathlib

    module = pathlib.Path(__file__).resolve().parents[1] / "backend" / "story_material_scope.py"
    text = module.read_text(encoding="utf-8")
    # 判定模块自己不许读 summary/label/正文（只读 kind 与绑定策略）。
    assert "summary" not in text
    assert "label" not in text


def test_the_author_can_still_read_what_the_model_cannot(tmp_path):
    store, entity = _generic(tmp_path)

    assert store.get_entity(entity["id"])["summary"] == SENTINEL


def test_a_pov_viewer_does_not_unlock_it(tmp_path):
    store, entity = _generic(tmp_path)
    viewer = store.create_entity(kind="character", name="顾宁")

    verdict = store.record_scope(
        record_type="entity", record_id=entity["id"], viewer_entity_id=viewer["id"],
    )

    assert verdict["allowed"] is False
    assert verdict["purpose"] == "pov_generation"
    assert verdict["reasons"] == [MATERIAL_MODEL_EXCLUSION_REASON]
    assert SENTINEL not in str(verdict)


def test_a_hidden_change_does_not_move_the_model_facing_answer(tmp_path):
    store, entity = _generic(tmp_path)
    before = store.record_scope(record_type="entity", record_id=entity["id"])

    viewer = store.create_entity(kind="character", name="顾宁")
    store.record_cognition(
        viewer["id"], record_type="entity", record_id=entity["id"], stance="knows",
        content=f"他知道{SENTINEL}",
    )
    store.record_disclosure(record_type="entity", record_id=entity["id"], audience="reader")
    after = store.record_scope(record_type="entity", record_id=entity["id"])

    # 改“隐藏值”（认知/披露）不该让模型侧看到任何变化：指纹一模一样。
    assert json.dumps(after, ensure_ascii=False, sort_keys=True) == json.dumps(
        before, ensure_ascii=False, sort_keys=True
    )


def test_existing_kinds_are_still_decided_by_the_existing_rules(tmp_path):
    store = material_store(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁", summary="守望者")

    verdict = store.record_scope(record_type="entity", record_id=hero["id"])

    # 人物不是“新资料”：作者档照旧看得见，判定也不返回固定排除。
    assert verdict["allowed"] is True
    assert verdict["reason"] != MATERIAL_MODEL_EXCLUSION_REASON


def test_author_record_scope_still_blocks_private_relationships_without_echoing_body(tmp_path):
    store = material_store(tmp_path)
    first = store.create_entity(kind="character", name="示例人物")
    second = store.create_entity(kind="character", name="示例人物丙")
    secret = "PRIVATE_SCOPE_SENTINEL_b760"
    relationship = store.create_relationship(
        source_entity_id=first["id"],
        target_entity_id=second["id"],
        relation_type="siblings",
        visibility="private",
        notes=secret,
    )

    author_verdict = store.record_scope(record_type="relationship", record_id=relationship["id"])
    pov_limited = store.create_relationship(
        source_entity_id=first["id"],
        target_entity_id=second["id"],
        relation_type="mentor",
        visibility="pov-limited",
    )
    author_pov_limited_verdict = store.record_scope(
        record_type="relationship", record_id=pov_limited["id"]
    )

    assert author_verdict["purpose"] == "author_view"
    assert author_verdict["allowed"] is False
    assert "visibility is private" in author_verdict["reason"]
    assert secret not in str(author_verdict)
    assert author_pov_limited_verdict["allowed"] is True


def test_batched_author_scope_matches_the_single_record_gate(tmp_path):
    from backend.story_scope_repository import author_visible_records

    store = material_store(tmp_path)
    first = store.create_entity(kind="character", name="示例人物")
    second = store.create_entity(kind="character", name="示例人物丙")
    generic = store.create_entity(kind="generic", name="谜底", summary=SENTINEL)
    public = store.create_relationship(
        source_entity_id=first["id"], target_entity_id=second["id"], relation_type="siblings"
    )
    private = store.create_relationship(
        source_entity_id=first["id"], target_entity_id=second["id"],
        relation_type="mentor", visibility="private",
    )
    pov_limited = store.create_relationship(
        source_entity_id=first["id"], target_entity_id=second["id"],
        relation_type="friend", visibility="pov-limited",
    )
    fact = store.create_fact(
        subject_entity_id=first["id"], predicate="公开事实", object_value="成立"
    )
    records = [
        ("entity", first["id"]),
        ("entity", generic["id"]),
        ("relationship", public["id"]),
        ("relationship", private["id"]),
        ("relationship", pov_limited["id"]),
        ("fact", fact["id"]),
    ]

    batched = author_visible_records(store, records)
    expected = {
        (record_type, record_id): store.record_scope(
            record_type=record_type, record_id=record_id
        )["allowed"]
        for record_type, record_id in records
    }

    assert batched == expected


def test_the_catalog_covers_every_persisted_kind_and_generic_is_service_owned():
    definitions = {row["id"]: row for row in list_story_entity_type_definitions()}

    assert set(definitions) == set(ENTITY_KINDS)
    assert "generic" in ENTITY_KINDS
    assert definitions["generic"]["label"] == "普通资料"
    # 旧 POST entities 的口子不放行 generic：它由新 service 创建（AM10）。
    assert can_create_story_entity("generic") is False
    assert can_create_story_entity("character") is True
    assert get_story_entity_kind_definition("generic").canonical_kind == "generic"


def test_the_old_entities_route_refuses_generic(material_api_client, tmp_path):  # noqa: F811
    create_material_project(material_api_client)

    response = material_api_client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "generic", "name": "谜底", "summary": SENTINEL},
    )

    # 路由把“这一类不能走旧入口”映射成 409（既有形状），关键是它被拒绝了。
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "entity_kind_not_creatable"
    # 拒绝的理由里不回显正文。
    assert SENTINEL not in response.text


@pytest.mark.parametrize("record_type", ["relationship", "fact", "thread", "chapter"])
def test_other_record_types_are_untouched_by_the_material_decision(tmp_path, record_type):
    from backend.story_material_scope import material_model_decision

    store = material_store(tmp_path)

    assert material_model_decision(store, record_type, "whatever") is None


def test_the_model_facing_copy_of_a_withheld_material_keeps_no_identity():
    """闸门出口那一层：模型那一份只留聚合理由，逐条身份与正文只给作者审计。"""

    from backend.agent_tool_scope_filters import withheld_for_model

    rows = [{
        "record_type": "entity",
        "record_id": "ent_generic",
        "name": "谜底",
        "summary": SENTINEL,
        "reason": MATERIAL_MODEL_EXCLUSION_REASON,
    }]
    model_copy, audit = withheld_for_model({"withheld": rows, "other": 1})

    assert audit is not None and audit["withheld"] == rows
    dumped = json.dumps(model_copy, ensure_ascii=False)
    assert SENTINEL not in dumped
    assert "谜底" not in dumped
    assert "ent_generic" not in dumped
    # 但“挡了 1 条、为什么挡”仍然读得到（未知不等于不存在）。
    assert model_copy["other"] == 1
    assert MATERIAL_MODEL_EXCLUSION_REASON in dumped


def test_author_material_documents_have_a_fixed_model_input_exclusion():
    """四份作者资料文档在**模型输入**这一层也要被排除，理由固定且不带名字。"""

    for name in AUTHOR_MATERIAL_DOCUMENTS:
        reason = model_input_exclusion(name)
        assert reason == MATERIAL_DOCUMENT_MODEL_EXCLUSION_REASON
        assert name not in reason
        # 带目录的路径按最后一段判定（notes 树里通常在子目录下）。
        assert model_input_exclusion(f"故事/{name}") == MATERIAL_DOCUMENT_MODEL_EXCLUSION_REASON

    assert model_input_exclusion("人物.md") is None
    assert model_input_exclusion("") is None
