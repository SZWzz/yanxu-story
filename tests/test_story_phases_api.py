"""K03 片 3 的判据：故事位置 / 关系阶段 / 事件与故事线节点要有**对外读法**。

只补面不改语义：数据层的规则（左闭右开、未知就明说、矛盾要显式承认）在
`tests/test_story_relationship_phases.py` 与 `tests/test_story_events_and_threads.py` 里判，
这里判的是"作者视图与客户端问得到、且拒绝时是 4xx 而不是 500"。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    return TestClient(main.app)


def _relationship(client) -> str:
    left = client.post("/api/story/entities", json={"kind": "faction", "name": "潮线帮"}).json()
    right = client.post("/api/story/entities", json={"kind": "faction", "name": "盐帮"}).json()
    return client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": left["id"],
            "target_entity_id": right["id"],
            "relation_type": "allied_with",
            "status": "active",
        },
    ).json()["id"]


def _position(client, label: str, ordinal) -> str:
    return client.post("/api/story/positions", json={"label": label, "ordinal": ordinal}).json()["id"]


def test_positions_edges_and_order_read_back_over_http(client):
    """先后边与因果边在 HTTP 上是两条独立的写入，读回来也分得清。"""
    first = _position(client, "第3章", 30)
    second = _position(client, "第20章", 200)
    unranked = client.post("/api/story/positions", json={"label": "序章之前"}).json()

    assert unranked["ordinal"] is None, "没给序号却被填了一个数"
    assert unranked["calendar_label"] == "", "虚构日历标签被编出来了"

    assert client.post(
        "/api/story/positions/precedence",
        json={"before_position_id": first, "after_position_id": second},
    ).status_code == 200
    client.post(
        "/api/story/positions/cause",
        json={"source_position_id": first, "target_position_id": second, "note": "结盟逼出决裂"},
    )

    order = client.get(f"/api/story/positions/{first}/order").json()
    assert [item["id"] for item in order["after"]] == [second]
    assert [item["id"] for item in order["causes"]] == [second]
    assert order["before"] == []
    assert {item["id"] for item in client.get("/api/story/positions").json()["positions"]} == {
        first,
        second,
        unranked["id"],
    }


def test_episode_at_answers_per_position_and_a_contradiction_is_a_400(client):
    """按位置问阶段；未排序的位置答 unknown，而不是挑一段顶上去。"""
    relationship = _relationship(client)
    early = _position(client, "第3章", 30)
    late = _position(client, "第20章", 200)
    client.post(
        f"/api/story/relationships/{relationship}/episodes",
        json={"status": "active", "start_position_id": early, "end_position_id": late},
    )

    answered = client.get(
        f"/api/story/relationships/{relationship}/episode-at", params={"position_id": early}
    ).json()
    assert answered["status"] == "active" and answered["episode"]["start_position_id"] == early

    nowhere = _position(client, "没排序", None)
    unknown = client.get(
        f"/api/story/relationships/{relationship}/episode-at", params={"position_id": nowhere}
    ).json()
    assert unknown["status"] == "unknown" and unknown["episode"] is None

    conflict = client.post(
        f"/api/story/relationships/{relationship}/episodes",
        json={"status": "ended", "start_position_id": early, "end_position_id": late},
    )
    assert conflict.status_code == 400, conflict.text
    assert "overlap" in conflict.json()["detail"]

    accepted = client.post(
        f"/api/story/relationships/{relationship}/episodes",
        json={
            "status": "disputed",
            "start_position_id": early,
            "end_position_id": late,
            "allow_overlap": True,
            "notes": "两处原文互相矛盾",
        },
    )
    assert accepted.status_code == 200, accepted.text
    disputed = client.get(
        f"/api/story/relationships/{relationship}/episode-at", params={"position_id": early}
    ).json()
    assert disputed["status"] == "disputed" and len(disputed["candidates"]) >= 2
    assert len(client.get(f"/api/story/relationships/{relationship}/episodes").json()["episodes"]) == 3


def test_events_and_thread_nodes_round_trip_with_the_roadmap(client):
    """事件一条、两条线各挂节点指回它；"这条线缺哪几档"要问得出来。"""
    thread_a = client.post("/api/story/threads", json={"title": "盐帮的债"}).json()["id"]
    thread_b = client.post("/api/story/threads", json={"title": "潮线帮的船"}).json()["id"]
    scene = _position(client, "第12章", 120)
    event = client.post(
        "/api/story/events", json={"title": "账簿被翻出", "position_id": scene}
    ).json()

    node_a = client.post(
        f"/api/story/threads/{thread_a}/nodes",
        json={"stage": "progress", "event_id": event["id"], "position_id": scene},
    ).json()
    client.post(f"/api/story/threads/{thread_b}/nodes", json={"stage": "埋设", "position_id": scene})

    assert node_a["event_id"] == event["id"]
    assert [item["id"] for item in client.get("/api/story/events").json()["events"]] == [event["id"]]
    roadmap = client.get(f"/api/story/threads/{thread_a}/roadmap").json()
    assert roadmap["stages"]["progress"] == [node_a["id"]]
    assert roadmap["missing_stages"] == ["payoff", "plant"]
    assert roadmap["labels"]["payoff"] == "兑现"

    progress = client.get(
        f"/api/story/threads/{thread_a}/progress-at", params={"position_id": scene}
    ).json()
    assert progress["stages_present"] == ["progress"]

    bad_stage = client.post(f"/api/story/threads/{thread_a}/nodes", json={"stage": "climax"})
    assert bad_stage.status_code == 400, bad_stage.text


def test_a_planned_node_is_deferred_when_the_caller_asks_for_occurred_only(client):
    """计划中的推进不进"已发生"那一答，但要在 `deferred` 里看得见。"""
    thread = client.post("/api/story/threads", json={"title": "私掠的许可"}).json()["id"]
    later = _position(client, "第61章（还没写）", 610)
    event = client.post(
        "/api/story/events", json={"title": "总督改主意", "position_id": later, "occurrence": "planned"}
    ).json()
    node = client.post(
        f"/api/story/threads/{thread}/nodes",
        json={"stage": "payoff", "event_id": event["id"], "position_id": later},
    ).json()
    assert node["occurrence"] == "planned", "节点没跟随所连事件的存否状态"

    contradiction = client.post(
        f"/api/story/threads/{thread}/nodes",
        json={"stage": "progress", "event_id": event["id"], "position_id": later, "occurrence": "occurred"},
    )
    assert contradiction.status_code == 400, contradiction.text
    assert "planned" in contradiction.json()["detail"]

    both = client.get(f"/api/story/threads/{thread}/progress-at", params={"position_id": later}).json()
    assert both["stages_present"] == ["payoff"]
    occurred = client.get(
        f"/api/story/threads/{thread}/progress-at",
        params={"position_id": later, "only_occurred": "true"},
    ).json()
    assert occurred["stages_present"] == [] and occurred["deferred"] == [node["id"]]


def test_unknown_references_are_refused_rather_than_answered_with_a_500(client):
    """悬空引用与不存在的记录：必须是 4xx，且不能把别的项目的东西读出来。"""
    relationship = _relationship(client)
    scene = _position(client, "第7章", 70)

    assert client.get("/api/story/relationships/rel_missing/episodes").json()["episodes"] == []
    refused = client.post(
        f"/api/story/relationships/{relationship}/episodes",
        json={"status": "active", "start_position_id": "pos_not_here"},
    )
    assert refused.status_code == 400, refused.text
    missing_event = client.post("/api/story/events", json={"title": "无中生有", "position_id": "pos_not_here"})
    assert missing_event.status_code == 400, missing_event.text
    missing_thread = client.post("/api/story/threads/node_missing/nodes", json={"stage": "plant"})
    assert missing_thread.status_code == 400, missing_thread.text
    assert client.get(f"/api/story/positions/{scene}/order").status_code == 200
    assert client.get("/api/story/positions/pos_not_here/order").status_code == 400
