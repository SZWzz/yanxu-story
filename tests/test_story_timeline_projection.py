import pytest

from backend.story_state import StoryStateError, StoryStateStore
from backend.story_timeline_projection import project_entity_timeline


def test_entity_timeline_projects_relationship_events_and_original_evidence(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    counterpart = store.create_entity(kind="character", name="苏荷")
    third_party = store.create_entity(kind="character", name="顾临")
    chapter = store.create_chapter(note_path="章节/第3章.md", title="第3章·灯灭", status="completed")
    position = store.create_position(label="灯灭", chapter_id=chapter["id"], ordinal=30)
    later = store.create_position(label="开舱", ordinal=90)

    relationship = store.create_relationship(
        source_entity_id=person["id"], target_entity_id=counterpart["id"], relation_type="friend"
    )
    proof = {"source": "chapter:3", "locator": "第2段", "quote": "灯光熄灭"}
    store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=position["id"],
        end_position_id=later["id"], evidence=[proof],
    )
    planned_relation = store.create_relationship(
        source_entity_id=person["id"], target_entity_id=counterpart["id"], relation_type="rival"
    )
    store.add_relationship_episode(
        planned_relation["id"], status="ended", start_position_id=position["id"],
        occurrence="planned", evidence=[{"source": "outline:1"}],
    )
    unplaced_relation = store.create_relationship(
        source_entity_id=person["id"], target_entity_id=third_party["id"], relation_type="friend"
    )
    store.add_relationship_episode(unplaced_relation["id"], status="active")

    thread = store.create_thread(title="灯塔的钥匙", entity_ids=[person["id"]])
    occurred = store.create_event(title="发现账簿", position_id=position["id"], evidence=[proof])
    planned = store.create_event(
        title="钥匙交还", position_id=position["id"], occurrence="planned", evidence=[]
    )
    untimed = store.create_event(title="尚未定时的传闻", evidence=[])
    store.add_thread_node(thread["id"], stage="progress", event_id=occurred["id"], position_id=position["id"])
    store.add_thread_node(thread["id"], stage="payoff", event_id=planned["id"], position_id=position["id"])
    store.add_thread_node(thread["id"], stage="plant", event_id=untimed["id"])
    other_thread = store.create_thread(title="无关故事线", entity_ids=[counterpart["id"]])
    unrelated = store.create_event(title="不属于示例人物的事件", position_id=position["id"])
    store.add_thread_node(other_thread["id"], stage="progress", event_id=unrelated["id"], position_id=position["id"])

    fact = store.create_fact(
        subject_entity_id=person["id"], predicate="knows", object_entity_id=counterpart["id"],
        evidence=[proof],
    )

    projection = project_entity_timeline(store, person["id"], position["id"])

    assert projection["position"]["chapter"] == {"id": chapter["id"], "title": "第3章·灯灭", "note_path": "章节/第3章.md"}
    relationship_rows = {row["relationship"]["id"]: row for row in projection["relationships"]}
    assert relationship_rows[relationship["id"]]["at_position"]["status"] == "active"
    assert relationship_rows[relationship["id"]]["at_position"]["episode"]["evidence"] == [proof]
    assert relationship_rows[planned_relation["id"]]["at_position"]["occurrence"] == "planned"
    assert projection["unplaced_relationships"][0]["relationship"]["id"] == unplaced_relation["id"]
    events = {row["event"]["id"]: row["event"] for row in projection["events"]}
    assert set(events) == {occurred["id"], planned["id"]}
    assert events[occurred["id"]]["evidence"] == [proof]
    assert events[planned["id"]]["occurrence"] == "planned"
    assert projection["untimed_events"][0]["event"]["id"] == untimed["id"]
    assert projection["untimed_facts"][0]["id"] == fact["id"]
    assert projection["coverage"]["fact_count"] == 1


def test_entity_timeline_keeps_unknown_order_unknown_and_enforces_project_scope(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    person = alpha.create_entity(kind="character", name="示例人物")
    other = alpha.create_entity(kind="character", name="苏荷")
    foreign_person = beta.create_entity(kind="character", name="异项目人物")
    early = alpha.create_position(label="排练前", ordinal=10)
    unknown_order = alpha.create_position(label="顺序待定")
    foreign_position = beta.create_position(label="甲项目位置", ordinal=10)
    relationship = alpha.create_relationship(
        source_entity_id=person["id"], target_entity_id=other["id"], relation_type="friend"
    )
    alpha.add_relationship_episode(relationship["id"], status="active", start_position_id=early["id"])

    projection = project_entity_timeline(alpha, person["id"], unknown_order["id"])
    assert projection["relationships"][0]["at_position"]["status"] == "unknown"
    assert projection["relationships"][0]["at_position"]["reason"] == "position has no story order"

    with pytest.raises(StoryStateError, match="entity not found"):
        project_entity_timeline(alpha, foreign_person["id"], unknown_order["id"])
    with pytest.raises(StoryStateError, match="position not found"):
        project_entity_timeline(alpha, person["id"], foreign_position["id"])
