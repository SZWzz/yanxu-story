"""时间线视图（2026-11-24 创作者缺失功能 4）。

审计发现：`story_positions`（8 条，带 `ordinal` + `calendar_label`）与
`story_events`（6 条，带 `position_id` + `occurrence`）数据齐全，但**没有视图**。
多线叙事靠它查矛盾。

判据钉的是「按故事时点排序、事件挂在位置下、计划中与已发生分开」——
不是「接口返回了 200」。
"""

from __future__ import annotations

from backend.story_state import StoryStateStore
from backend.story_timeline import build_timeline


def make_store(tmp_path):
    return StoryStateStore(tmp_path, project_id="alpha")


def test_an_empty_project_has_an_empty_timeline(tmp_path):
    store = make_store(tmp_path)
    timeline = build_timeline(store)
    assert timeline["positions"] == []
    assert timeline["total_positions"] == 0
    assert timeline["total_events"] == 0


def test_positions_are_ordered_by_ordinal(tmp_path):
    store = make_store(tmp_path)
    store.create_position(label="第三幕", ordinal=30)
    store.create_position(label="第一幕", ordinal=10)
    store.create_position(label="第二幕", ordinal=20)

    timeline = build_timeline(store)
    assert [row["label"] for row in timeline["positions"]] == ["第一幕", "第二幕", "第三幕"]


def test_events_are_attached_to_their_position(tmp_path):
    store = make_store(tmp_path)
    first = store.create_position(label="第一幕", ordinal=10)
    second = store.create_position(label="第二幕", ordinal=20)
    store.create_event(title="开场", position_id=first["id"], occurrence="occurred")
    store.create_event(title="伏笔", position_id=second["id"], occurrence="planned")

    timeline = build_timeline(store)
    by_label = {row["label"]: row for row in timeline["positions"]}
    assert [event["title"] for event in by_label["第一幕"]["events"]] == ["开场"]
    assert [event["title"] for event in by_label["第二幕"]["events"]] == ["伏笔"]


def test_planned_and_occurred_events_are_separated(tmp_path):
    store = make_store(tmp_path)
    position = store.create_position(label="第一幕", ordinal=10)
    store.create_event(title="已发生的事", position_id=position["id"], occurrence="occurred")
    store.create_event(title="计划中的事", position_id=position["id"], occurrence="planned")

    timeline = build_timeline(store)
    row = timeline["positions"][0]
    assert [event["title"] for event in row["occurred"]] == ["已发生的事"]
    assert [event["title"] for event in row["planned"]] == ["计划中的事"]


def test_an_event_without_a_position_is_reported_not_dropped(tmp_path):
    """没有位置的「悬空事件」不能静默丢掉 —— 作者要能看见它还没归位。"""
    store = make_store(tmp_path)
    store.create_event(title="还没归位的事", occurrence="occurred")

    timeline = build_timeline(store)
    assert [event["title"] for event in timeline["unplaced_events"]] == ["还没归位的事"]


def test_calendar_label_is_passed_through(tmp_path):
    store = make_store(tmp_path)
    store.create_position(label="第一幕", ordinal=10, calendar_label="第三年·春")

    timeline = build_timeline(store)
    assert timeline["positions"][0]["calendar_label"] == "第三年·春"


def test_the_timeline_is_read_only(tmp_path):
    """只读视图：不能顺手做成可编辑（拖拽改 ordinal 会与既有 CAS 冲突）。"""
    store = make_store(tmp_path)
    store.create_position(label="第一幕", ordinal=10)
    before = store.list_positions()

    build_timeline(store)

    assert store.list_positions() == before
