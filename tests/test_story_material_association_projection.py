"""AM07：关联/时点/信息三轴的投影面。

这一层钉四件事，全部只读、按稳定 ID 说话：
* 关联按实体 ID 投影，名字相同也不会互相认领；
* 地点没有“唯一上级”这回事，投影也不替作者编一条面包屑；
* 世界规则只从世界归属那一面出现，不混进关系行；
* 计划与已发生、读者揭示与人物知情各自成轴，未登记就如实说“没有”。
"""

from __future__ import annotations

import pytest

from backend.story_state import StoryRevisionError, StoryStateError
from backend.story_timeline_projection import project_entity_timeline
from material_fixtures import material_store

TIMELINE_KEYS = {
    "entity",
    # 2026-12-02：时间线投影新增"该时点的人物状态"一格（`story_engine_queries` 在
    # viewer 有状态行时给出）。它是合法输出，不是面包屑泄漏 —— 下面那条
    # "不许出现 parent/breadcrumb/ancestor" 的断言仍然管着真正的泄漏形状。
    "entity_state",
    "position",
    "relationships",
    "unplaced_relationships",
    "events",
    "untimed_events",
    "untimed_facts",
    "coverage",
}


def _setup(tmp_path):
    return material_store(tmp_path)


def _positioned_chapter(store, name: str = "第一章"):
    (tmp_path_path := store.vault_root / "章节").mkdir(exist_ok=True)
    note = f"章节/{name}.md"
    (store.vault_root / note).write_text("正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path=note, title=name)
    position = store.create_position(label=f"{name} 开头", chapter_id=chapter["id"])
    return chapter, position


def test_relationships_project_by_stable_id_even_when_names_collide(tmp_path):
    store = _setup(tmp_path)
    organization = store.create_entity(kind="organization", name="青云宗")
    place = store.create_entity(kind="place", name="青云宗")
    relationship = store.create_relationship(
        source_entity_id=organization["id"],
        target_entity_id=place["id"],
        relation_type="located_in",
        status="active",
    )

    rows = store.list_relationships(entity_id=place["id"])

    assert [row["id"] for row in rows] == [relationship["id"]]
    assert rows[0]["source_entity_id"] == organization["id"]
    assert rows[0]["target_entity_id"] == place["id"]
    # 关联行只说 ID：同名不会让两条资料互相认领。
    assert "source_name" not in rows[0] and "target_name" not in rows[0]
    assert store.get_entity(place["id"])["kind"] == "place"
    assert store.get_entity(organization["id"])["kind"] == "organization"


def test_two_parents_do_not_fabricate_a_breadcrumb(tmp_path):
    store = _setup(tmp_path)
    child = store.create_entity(kind="place", name="密室")
    first_parent = store.create_entity(kind="place", name="主楼")
    second_parent = store.create_entity(kind="place", name="地窖")
    first_edge = store.create_relationship(
        source_entity_id=second_parent["id"], target_entity_id=child["id"],
        relation_type="contains", status="active",
    )
    second_edge = store.create_relationship(
        source_entity_id=first_parent["id"], target_entity_id=child["id"],
        relation_type="contains", status="active",
    )
    _chapter, position = _positioned_chapter(store)

    projection = project_entity_timeline(store, child["id"], position["id"])

    # 两条上级都在（没有阶段的关系落在 unplaced 那一格）：投影没有挑一条当“唯一上级”。
    both = {row["relationship"]["id"] for row in projection["relationships"]} | {
        row["relationship"]["id"] for row in projection["unplaced_relationships"]
    }
    assert both == {first_edge["id"], second_edge["id"]}
    assert set(projection) == TIMELINE_KEYS
    assert not [key for key in projection if "parent" in key or "breadcrumb" in key or "ancestor" in key]
    assert all(
        row["relationship"]["source_entity_id"] in {first_parent["id"], second_parent["id"]}
        for row in projection["relationships"] + projection["unplaced_relationships"]
    )


def test_world_rules_appear_only_through_the_world_owner(tmp_path):
    store = _setup(tmp_path)
    world = store.create_entity(kind="world", name="潮汐世界")
    rule = store.create_entity(kind="world_rule", name="灵气逐年衰减")
    owner = store.get_world_rule_owner(rule["id"])
    store.set_world_rule_owner(rule["id"], world["id"], expected_revision_id=owner["revision_id"])

    owned = store.list_world_rules_for_world(world["id"])
    assert [row["id"] for row in owned["rules"]] == [rule["id"]]
    assert store.get_world_rule_owner(rule["id"])["owner_world_id"] == world["id"]
    # 归属不是关系行：世界与规则之间不因为“归属”长出一条 relationship。
    assert store.list_relationships() == []

    # 写入口必须带 revision（不能拿“最后一次看到的版本”覆盖别人的修改）……
    with pytest.raises(StoryRevisionError):
        store.set_world_rule_owner(rule["id"], None)
    # ……也不能指到一个不存在的世界。
    current = store.get_world_rule_owner(rule["id"])
    with pytest.raises(StoryStateError):
        store.set_world_rule_owner(rule["id"], "ent_missing", expected_revision_id=current["revision_id"])

    store.set_world_rule_owner(rule["id"], None, expected_revision_id=current["revision_id"])
    assert store.get_world_rule_owner(rule["id"])["owner_world_id"] is None
    assert store.list_world_rules_for_world(world["id"])["rules"] == []


def test_planned_and_occurred_events_are_reported_separately(tmp_path):
    store = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    _chapter, position = _positioned_chapter(store)
    occurred = store.create_event(title="灯塔熄灭", occurrence="occurred")
    planned = store.create_event(title="重建灯塔", occurrence="planned")
    # 事件通过“这条资料所属的故事线 + 节点”才属于它；节点有没有时点决定它进哪一格。
    thread = store.create_thread(title="灯塔线", entity_ids=[hero["id"]])
    store.add_thread_node(
        thread["id"], stage="plant", event_id=occurred["id"], position_id=position["id"],
    )
    store.add_thread_node(thread["id"], stage="progress", event_id=planned["id"])

    projection = project_entity_timeline(store, hero["id"], position["id"])

    assert [row["event"]["id"] for row in projection["events"]] == [occurred["id"]]
    assert [row["event"]["id"] for row in projection["untimed_events"]] == [planned["id"]]
    # 两种 occurrence 原样带出来：计划中的不会被算成已经发生。
    assert projection["events"][0]["event"]["occurrence"] == "occurred"
    assert projection["untimed_events"][0]["event"]["occurrence"] == "planned"
    assert projection["events"][0]["storyline_refs"][0]["thread_id"] == thread["id"]
    assert projection["coverage"]["event_count"] == 1
    assert projection["coverage"]["untimed_event_count"] == 1


def test_facts_never_pretend_to_have_a_story_position(tmp_path):
    store = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    _chapter, position = _positioned_chapter(store)
    fact = store.create_fact(
        subject_entity_id=hero["id"], predicate="守护", object_value="灯塔", status="active",
    )

    projection = project_entity_timeline(store, hero["id"], position["id"])

    assert [row["id"] for row in projection["untimed_facts"]] == [fact["id"]]
    assert projection["events"] == []
    assert projection["coverage"]["fact_count"] == 1


def test_reader_disclosure_and_character_cognition_stay_on_their_own_axes(tmp_path):
    store = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    other = store.create_entity(kind="character", name="林澈")
    _chapter, position = _positioned_chapter(store)
    fact = store.create_fact(
        subject_entity_id=other["id"], predicate="持有", object_value="旧地图", status="active",
    )

    cognition = store.record_cognition(
        hero["id"], record_type="fact", record_id=fact["id"], stance="believes",
        content="顾宁相信林澈拿着地图",
    )
    disclosure = store.record_disclosure(
        record_type="fact", record_id=fact["id"], audience="reader", position_id=position["id"],
    )

    cognitions = store.list_cognitions(knower_entity_id=hero["id"])
    disclosures = store.list_disclosures(record_id=fact["id"])
    assert [row["id"] for row in cognitions] == [cognition["id"]]
    assert [row["id"] for row in disclosures] == [disclosure["id"]]
    # 两条轴各自带自己的字段，不能拿一条当另一条用。
    assert cognitions[0]["knower_entity_id"] == hero["id"]
    assert cognitions[0]["stance"] == "believes"
    assert "audience" not in cognitions[0]
    assert disclosures[0]["audience"] == "reader"
    assert "stance" not in disclosures[0]
    assert "knower_entity_id" not in disclosures[0]


def test_the_association_projection_writes_nothing(tmp_path):
    store = _setup(tmp_path)
    hero = store.create_entity(kind="character", name="顾宁")
    other = store.create_entity(kind="character", name="林澈")
    store.create_relationship(
        source_entity_id=hero["id"], target_entity_id=other["id"],
        relation_type="friend", status="active",
    )
    _chapter, position = _positioned_chapter(store)

    before = store.schema_info()
    with store._connect() as connection:
        counts_before = {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in ("entities", "relationships", "story_events", "story_cognitions", "story_disclosures")
        }
    project_entity_timeline(store, hero["id"], position["id"])
    project_entity_timeline(store, hero["id"], position["id"])
    after = store.schema_info()

    with store._connect() as connection:
        counts_after = {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in ("entities", "relationships", "story_events", "story_cognitions", "story_disclosures")
        }
    assert counts_after == counts_before
    assert after["schema_version"] == before["schema_version"]
