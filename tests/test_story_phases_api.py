"""K03 片 3 的判据：故事位置 / 关系阶段 / 事件与故事线节点要有**对外读法**。

只补面不改语义：数据层的规则（左闭右开、未知就明说、矛盾要显式承认）在
`tests/test_story_relationship_phases.py` 与 `tests/test_story_events_and_threads.py` 里判，
这里判的是"作者视图与客户端问得到、且拒绝时是 4xx 而不是 500"。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.story_state import StoryStateError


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


def test_author_event_create_commits_the_event_snapshot_atomically(client, monkeypatch):
    position = _position(client, "第八章门廊", 80)
    response = client.post(
        "/api/story/events",
        json={
            "confirm": True,
            "message": "登记门外人现身",
            "title": "门外人现身",
            "summary": "她把账簿放在门槛上",
            "position_id": position,
            "occurrence": "planned",
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["occurrence"] == "planned"
    assert payload["story_commit"]["message"] == "登记门外人现身"
    saved = client.get(f"/api/story/commits/{payload['story_commit']['id']}")
    assert saved.status_code == 200
    assert [event["id"] for event in saved.json()["snapshot"]["events"]] == [payload["id"]]

    missing_note = client.post(
        "/api/story/events",
        json={"confirm": True, "title": "没有提交说明"},
    )
    assert missing_note.status_code == 400
    assert "message" in missing_note.json()["detail"]
    assert len(client.get("/api/story/events").json()["events"]) == 1

    store = main.get_story_store()
    def fail_commit(**_kwargs):
        raise StoryStateError("commit write failed")
    monkeypatch.setattr(store, "create_commit", fail_commit)
    failed_commit = client.post(
        "/api/story/events",
        json={"confirm": True, "message": "应该回滚", "title": "不能留下半次写入"},
    )
    assert failed_commit.status_code == 400
    assert len(client.get("/api/story/events").json()["events"]) == 1


def test_author_event_patch_uses_revision_cas_and_updates_linked_node_occurrence(client):
    thread = client.post("/api/story/threads", json={"title": "盐帮的债"}).json()
    event = client.post(
        "/api/story/events", json={"title": "门外人现身", "occurrence": "planned"}
    ).json()
    node = client.post(
        f"/api/story/threads/{thread['id']}/nodes",
        json={"stage": "payoff", "event_id": event["id"]},
    ).json()
    assert node["occurrence"] == "planned"

    updated = client.patch(
        f"/api/story/events/{event['id']}",
        json={
            "confirm": True,
            "message": "门外人已经现身",
            "expected_revision_id": event["revision_id"],
            "expected_updated_at": event["updated_at"],
            "title": "门外人已经现身",
            "occurrence": "occurred",
        },
    )

    assert updated.status_code == 200, updated.text
    payload = updated.json()
    assert payload["title"] == "门外人已经现身"
    assert payload["occurrence"] == "occurred"
    assert payload["revision_id"] != event["revision_id"]
    assert payload["story_commit"]["message"] == "门外人已经现身"
    listed_node = client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"][0]
    assert listed_node["id"] == node["id"]
    assert listed_node["occurrence"] == "occurred"
    assert listed_node["revision_id"] != node["revision_id"]

    before_conflict = len(client.get("/api/story/commits").json()["commits"])
    stale = client.patch(
        f"/api/story/events/{event['id']}",
        json={
            "confirm": True, "message": "过期编辑", "expected_revision_id": event["revision_id"],
            "title": "不应覆盖",
        },
    )
    assert stale.status_code == 409
    assert len(client.get("/api/story/commits").json()["commits"]) == before_conflict
    current = client.get("/api/story/events").json()["events"][0]
    assert current["title"] == "门外人已经现身"


def test_author_event_delete_commits_and_restores_event_node_links(client):
    thread = client.post("/api/story/threads", json={"title": "盐帮的债"}).json()
    event = client.post(
        "/api/story/events", json={"title": "账簿被翻出", "occurrence": "occurred"}
    ).json()
    node = client.post(
        f"/api/story/threads/{thread['id']}/nodes",
        json={"stage": "payoff", "event_id": event["id"]},
    ).json()
    node_before_delete = client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"][0]
    checkpoint = client.post("/api/story/commits", json={"message": "删除前的故事状态"}).json()

    removed = client.request(
        "DELETE",
        f"/api/story/events/{event['id']}",
        json={
            "confirm": True,
            "message": "误记事件已移除",
            "expected_revision_id": event["revision_id"],
            "expected_updated_at": event["updated_at"],
        },
    )

    assert removed.status_code == 200, removed.text
    assert removed.json()["id"] == event["id"]
    assert removed.json()["story_commit"]["message"] == "误记事件已移除"
    assert client.get("/api/story/events").json()["events"] == []
    after_delete_node = client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"][0]
    assert after_delete_node["id"] == node["id"]
    assert after_delete_node["event_id"] is None
    assert after_delete_node["revision_id"] != node_before_delete["revision_id"]

    restored = client.post(f"/api/story/commits/{checkpoint['id']}/restore", json={})
    assert restored.status_code == 200, restored.text
    assert client.get("/api/story/events").json()["events"] == [event]
    restored_node = client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"][0]
    assert restored_node["event_id"] == event["id"]


def test_author_thread_node_create_commits_atomically(client, monkeypatch):
    thread = client.post("/api/story/threads", json={"title": "盐帮的债"}).json()
    created = client.post(
        f"/api/story/threads/{thread['id']}/nodes",
        json={"confirm": True, "message": "埋下账簿线索", "stage": "plant", "note": "空柜子"},
    )

    assert created.status_code == 200, created.text
    payload = created.json()
    assert payload["note"] == "空柜子"
    assert payload["story_commit"]["message"] == "埋下账簿线索"
    snapshot = client.get(f"/api/story/commits/{payload['story_commit']['id']}").json()["snapshot"]
    assert [node["id"] for node in snapshot["thread_nodes"]] == [payload["id"]]

    missing_note = client.post(
        f"/api/story/threads/{thread['id']}/nodes",
        json={"confirm": True, "stage": "progress", "note": "没有提交说明"},
    )
    assert missing_note.status_code == 400
    assert len(client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"]) == 1

    store = main.get_story_store()
    def fail_commit(**_kwargs):
        raise StoryStateError("commit write failed")
    monkeypatch.setattr(store, "create_commit", fail_commit)
    failed_commit = client.post(
        f"/api/story/threads/{thread['id']}/nodes",
        json={"confirm": True, "message": "应该回滚", "stage": "progress", "note": "不能留下半次写入"},
    )
    assert failed_commit.status_code == 400
    assert len(client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"]) == 1


def test_author_thread_node_edit_and_delete_are_cas_committed_and_restorable(client):
    thread = client.post("/api/story/threads", json={"title": "失踪的账簿"}).json()
    event = client.post(
        "/api/story/events", json={"title": "账簿仍未找到", "occurrence": "planned"}
    ).json()
    node = client.post(
        f"/api/story/threads/{thread['id']}/nodes",
        json={"stage": "plant", "event_id": event["id"], "note": "留下空柜子"},
    ).json()

    edited = client.patch(
        f"/api/story/thread-nodes/{node['id']}",
        json={
            "confirm": True,
            "message": "线索推进到盘问",
            "expected_revision_id": node["revision_id"],
            "expected_updated_at": node["updated_at"],
            "stage": "progress",
            "note": "账簿在渡口出现过",
        },
    )

    assert edited.status_code == 200, edited.text
    edited_row = edited.json()
    assert edited_row["stage"] == "progress"
    assert edited_row["note"] == "账簿在渡口出现过"
    assert edited_row["occurrence"] == "planned"
    assert edited_row["revision_id"] != node["revision_id"]
    edit_commit = edited_row["story_commit"]
    snapshot = client.get(f"/api/story/commits/{edit_commit['id']}").json()["snapshot"]
    committed_node = next(item for item in snapshot["thread_nodes"] if item["id"] == node["id"])
    assert committed_node["note"] == "账簿在渡口出现过"

    before_conflict = len(client.get("/api/story/commits").json()["commits"])
    stale = client.patch(
        f"/api/story/thread-nodes/{node['id']}",
        json={
            "confirm": True,
            "message": "过期节点编辑",
            "expected_revision_id": node["revision_id"],
            "expected_updated_at": node["updated_at"],
            "stage": "payoff",
        },
    )
    assert stale.status_code == 409
    contradiction = client.patch(
        f"/api/story/thread-nodes/{node['id']}",
        json={
            "confirm": True,
            "message": "计划事件不可标已发生",
            "expected_revision_id": edited_row["revision_id"],
            "expected_updated_at": edited_row["updated_at"],
            "occurrence": "occurred",
        },
    )
    assert contradiction.status_code == 400
    assert len(client.get("/api/story/commits").json()["commits"]) == before_conflict

    removed = client.request(
        "DELETE",
        f"/api/story/thread-nodes/{node['id']}",
        json={
            "confirm": True,
            "message": "这条线索重复，移除",
            "expected_revision_id": edited_row["revision_id"],
            "expected_updated_at": edited_row["updated_at"],
        },
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["id"] == node["id"]
    assert removed.json()["story_commit"]["message"] == "这条线索重复，移除"
    assert client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"] == []

    restored = client.post(
        f"/api/story/commits/{edit_commit['id']}/restore", json={"message": "恢复误删线索"}
    )
    assert restored.status_code == 200, restored.text
    restored_nodes = client.get(f"/api/story/threads/{thread['id']}/nodes").json()["nodes"]
    assert len(restored_nodes) == 1
    assert restored_nodes[0]["note"] == "账簿在渡口出现过"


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
