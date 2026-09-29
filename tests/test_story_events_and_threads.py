"""K03 片 2 的判据：事件详情与故事线节点（埋设→推进→兑现）。

口径来自 K 计划 §6 K03（同一批约束也写在 §4.2）：

* **同一事件推进多条线** —— 事件是一条记录，不是每条线各抄一份；
* **故事线可追踪埋设、推进和兑现**，且**计划事件不作为既成事实**回给续写；
* **同一地点多条关系**互不干扰（地点走 `located_in`，不新造一张地点表）；
* 没有时点的节点不能顶替"到那个位置已经推进到哪"；
* 节点与事件一样要进提交历史与备份对账。
"""

from __future__ import annotations

import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


@pytest.fixture
def store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def _thread(store: StoryStateStore, title: str) -> str:
    return store.create_thread(title=title, summary="")["id"]


def test_one_event_advances_several_storylines_without_being_copied(store):
    """一条事件同时推进两条线：事件表里只有一条记录，两条线各自指回它。"""
    plant = _thread(store, "盐帮的债")
    payoff = _thread(store, "潮线帮的船")
    position = store.create_position(label="第12章", ordinal=120)
    event = store.create_event(title="账簿被翻出", position_id=position["id"])

    first = store.add_thread_node(plant, stage="progress", event_id=event["id"])
    second = store.add_thread_node(payoff, stage="progress", event_id=event["id"])

    assert first["id"] != second["id"], "两条线共用了同一个节点行"
    assert {first["event_id"], second["event_id"]} == {event["id"]}
    assert [item["id"] for item in store.list_events()] == [event["id"]], "事件被按线复制了"
    assert store.thread_roadmap(plant)["stages"]["progress"] == [first["id"]]
    assert store.thread_roadmap(payoff)["stages"]["progress"] == [second["id"]]


def test_a_storyline_reports_which_stages_are_still_missing(store):
    """退出条件要的是"追踪埋设、推进和兑现"，所以缺哪一段必须说得出来。"""
    thread = _thread(store, "灯塔的钥匙")
    plant = store.create_position(label="第1章", ordinal=10)
    node = store.add_thread_node(thread, stage="埋设", position_id=plant["id"])

    roadmap = store.thread_roadmap(thread)
    assert roadmap["stages"]["plant"] == [node["id"]]
    assert roadmap["missing_stages"] == ["payoff", "progress"], roadmap
    assert roadmap["labels"]["plant"] == "埋设", "词表要能回给作者视图，不能只剩英文键"


def test_a_planned_event_never_reads_as_a_payoff_that_already_happened(store):
    """计划与正典分开：标成计划的事件不能当"已兑现"回给续写。"""
    thread = _thread(store, "私掠的许可")
    later = store.create_position(label="第61章（还没写）", ordinal=610)
    planned = store.create_event(title="总督改主意", position_id=later["id"], occurrence="planned")
    node = store.add_thread_node(thread, stage="payoff", event_id=planned["id"], position_id=later["id"])

    assert node["occurrence"] == "planned", "节点没跟着它所连事件的存否状态"

    as_of = store.thread_progress_at(thread, at_position_id=later["id"])
    assert as_of["stages_present"] == ["payoff"] and as_of["reached"][0]["id"] == node["id"]

    occurred_only = store.thread_progress_at(thread, at_position_id=later["id"], only_occurred=True)
    assert occurred_only["stages_present"] == [], occurred_only
    assert occurred_only["reached"] == [] and occurred_only["deferred"] == [node["id"]]

    # 显式矛盾要拒，而不是悄悄改成作者没要的那一档
    with pytest.raises(StoryStateError, match="planned"):
        store.add_thread_node(
            thread, stage="progress", event_id=planned["id"], position_id=later["id"], occurrence="occurred"
        )


def test_event_occurrence_change_aborts_if_a_linked_node_cas_misses(store):
    """An event can't commit a new status while one linked node keeps the old projection."""
    thread = _thread(store, "盐帮的债")
    event = store.create_event(title="账簿尚未翻出", occurrence="planned")
    node = store.add_thread_node(thread, stage="payoff", event_id=event["id"])

    with store._connect() as connection:
        connection.execute(
            """
            CREATE TRIGGER ignore_linked_occurrence_sync
            BEFORE UPDATE OF occurrence ON story_thread_nodes
            WHEN OLD.event_id IS NOT NULL
            BEGIN
                SELECT RAISE(IGNORE);
            END
            """
        )

    with pytest.raises(StoryRevisionError, match="linked storyline node"):
        store.update_event(
            event["id"], expected_revision_id=event["revision_id"], occurrence="occurred"
        )

    assert store.get_event(event["id"])["occurrence"] == "planned"
    assert store.get_thread_node(node["id"])["occurrence"] == "planned"


def test_event_occurrence_change_rotates_every_linked_node_revision(store):
    first_thread = _thread(store, "盐帮的债")
    second_thread = _thread(store, "潮线帮的船")
    event = store.create_event(title="账簿尚未翻出", occurrence="planned")
    nodes = [
        store.add_thread_node(first_thread, stage="payoff", event_id=event["id"]),
        store.add_thread_node(second_thread, stage="progress", event_id=event["id"]),
    ]

    store.update_event(event["id"], expected_revision_id=event["revision_id"], occurrence="occurred")

    for before in nodes:
        current = store.get_thread_node(before["id"])
        assert current["occurrence"] == "occurred"
        assert current["revision_id"] != before["revision_id"]
        assert current["updated_at"] != before["updated_at"]
        with pytest.raises(StoryRevisionError, match="stale"):
            store.update_thread_node(
                before["id"],
                expected_revision_id=before["revision_id"],
                expected_updated_at=before["updated_at"],
                note="用过期版本覆盖",
            )


def test_nodes_without_a_position_are_reported_as_unranked_not_guessed(store):
    """挂在节点上但没有时点的推进：不能顶替"到那个位置已经推进到哪"，也不能被丢掉。"""
    thread = _thread(store, "潮线帮的内应")
    here = store.create_position(label="第20章", ordinal=200)
    ranked = store.add_thread_node(thread, stage="progress", position_id=here["id"])
    floating = store.add_thread_node(thread, stage="plant", event_id=store.create_event(title="未定时的一瞥")["id"])

    at = store.thread_progress_at(thread, at_position_id=here["id"])
    assert [item["id"] for item in at["reached"]] == [ranked["id"]]
    assert at["stages_present"] == ["progress"], f"未定时点的节点被当成已推进：{at}"
    assert at["unranked"] == [floating["id"]], "未定时点的节点被静默丢了"

    # 问一个本身没排序的位置：整体就是"答不上来"，不是回一个最早那档
    nowhere = store.thread_progress_at(thread, at_position_id=store.create_position(label="没排序")["id"])
    assert nowhere["status"] == "unknown" and nowhere["reached"] == []


def test_two_relationships_at_the_same_location_stay_independent(store):
    """同一地点多条关系：地点走 `located_in`，一条的当前值不能牵动另一条。"""
    harbor = store.create_entity(kind="place", name="旧港")
    left, right = store.create_entity(kind="faction", name="潮线帮"), store.create_entity(
        kind="faction", name="盐帮"
    )
    taxmen = store.create_entity(kind="faction", name="码头税吏")

    alliance = store.create_relationship(
        source_entity_id=left["id"],
        target_entity_id=right["id"],
        relation_type="allied_with",
        status="active",
    )
    occupation = store.create_relationship(
        source_entity_id=taxmen["id"],
        target_entity_id=harbor["id"],
        relation_type="located_in",
        status="active",
    )
    for entity_id in (left["id"], right["id"]):
        store.create_relationship(
            source_entity_id=entity_id,
            target_entity_id=harbor["id"],
            relation_type="located_in",
            status="active",
        )
    scene = store.create_position(label="第7章·旧港", ordinal=70)
    store.add_relationship_episode(alliance["id"], status="active", start_position_id=scene["id"])

    store.update_relationship(
        occupation["id"], status="ended", expected_revision_id=occupation["revision_id"]
    )

    assert store.get_relationship(occupation["id"])["status"] == "ended"
    assert store.get_relationship(alliance["id"])["status"] == "active", "同地点的另一条关系被牵动"
    assert store.relationship_episode_at(alliance["id"], at_position_id=scene["id"])["status"] == "active"
    # 地点上的引用仍然问得出全部：同一地点多条关系是常态，不是冲突
    at_harbor = [
        item["id"]
        for item in store.list_relationships(relation_type="located_in", target_entity_id=harbor["id"])
    ]
    assert len(at_harbor) == 3, at_harbor


def test_thread_node_stage_vocabulary_is_closed(store):
    """节点阶段是封闭词表：写错一档要么拒，要么按别名归一，不能长出一个没人认的状态。"""
    thread = _thread(store, "灯塔的钥匙")
    with pytest.raises(StoryStateError, match="stage"):
        store.add_thread_node(thread, stage="climax")
    assert store.add_thread_node(thread, stage="兑现")["stage"] == "payoff"
    assert store.add_thread_node(thread, stage="progress")["stage"] == "progress"
    assert store.add_thread_node(thread, stage="progress")["occurrence"] == "occurred"


def test_events_and_nodes_survive_a_commit_restore_and_are_counted(tmp_path):
    """阶段、事件、节点与目录一样要进提交历史与备份对账。"""
    from backend.story_backup import counted_table_names
    from backend.story_state import StoryStateStore as Store

    store = Store(tmp_path, project_id="alpha")
    thread = store.create_thread(title="盐帮的债", summary="")["id"]
    position = store.create_position(label="第12章", ordinal=120)["id"]
    event = store.create_event(title="账簿被翻出", position_id=position)["id"]
    node = store.add_thread_node(thread, stage="progress", event_id=event, position_id=position)["id"]

    assert {"story_events", "story_thread_nodes"} <= set(counted_table_names()), (
        "新表没进对账清单，恢复时就等于丢了也没人看"
    )

    commit = store.create_commit(message="记下这一次推进")
    store.remove_thread_node(node)
    assert [item["id"] for item in store.list_thread_nodes(thread)] == []

    store.restore_commit(commit["id"])
    assert [item["id"] for item in store.list_thread_nodes(thread)] == [node]
    assert store.get_event(event)["title"] == "账簿被翻出"
    # 恢复出来的节点必须还能认出它指的事件与位置
    assert store.thread_progress_at(thread, at_position_id=position)["stages_present"] == ["progress"]
