"""K04 片 2 的判据：认知、披露与范围判定要有对外读法，且**过滤只在服务端一处**。

§6 K04 第三条的口径是"API、工具和图谱 DTO 返回完整但按用途受限的信息，不在客户端做唯一过滤"。
所以这一片判的是：

* 作者能把"谁知道什么 / 读者在哪一幕被告知"写进去、读回来；
* `GET /api/story/scope` 与 store 里的 `record_scope()` 给的是同一个答案（服务端算，客户端不重算）；
* 排除项**不带正文** —— 秘密不该因为"被排除"而顺带回显；
* 悬空引用、跨项目、错词表都是 4xx，不是 500。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    return TestClient(main.app)


def _person(client, name: str) -> str:
    return client.post("/api/story/entities", json={"kind": "character", "name": name}).json()["id"]


def _fact(client, subject_id: str, value: str = "灯标被挪过") -> str:
    return client.post(
        "/api/story/facts",
        json={"subject_entity_id": subject_id, "predicate": "witnessed", "object_value": value, "status": "active"},
    ).json()["id"]


def test_a_misbelief_written_over_http_still_does_not_touch_the_canon(client):
    """经 HTTP 写进来的误解：人物信念表里有一条，正典那条 fact 一字未动。"""
    wen = _person(client, "示例人物")
    fact = _fact(client, wen)
    cognition = client.post(
        "/api/story/cognitions",
        json={
            "knower_entity_id": wen,
            "record_type": "fact",
            "record_id": fact,
            "stance": "误解",
            "content": "没人动过，是我记错了",
        },
    )
    assert cognition.status_code == 200, cognition.text
    body = cognition.json()
    assert body["stance"] == "misbelieves", "中文别名没归一到词表"

    assert client.get("/api/story/cognitions").json()["cognitions"][0]["id"] == body["id"]
    assert client.get(f"/api/story/facts/{fact}").json()["object_value"] == "灯标被挪过"


def test_the_http_scope_answer_is_the_same_single_judgement_as_the_store(client):
    """服务端算判定：HTTP 与 store 必须给同一个结论，客户端不再算一套。"""
    from backend.main import get_story_store

    wen = _person(client, "示例人物")
    lu = _person(client, "陆大有")
    fact = _fact(client, wen)
    client.post(
        "/api/story/cognitions",
        json={"knower_entity_id": wen, "record_type": "fact", "record_id": fact, "stance": "knows"},
    )

    as_wen = client.get(
        "/api/story/scope", params={"record_type": "fact", "record_id": fact, "viewer_entity_id": wen}
    ).json()
    as_lu = client.get(
        "/api/story/scope", params={"record_type": "fact", "record_id": fact, "viewer_entity_id": lu}
    ).json()
    as_author = client.get("/api/story/scope", params={"record_type": "fact", "record_id": fact}).json()

    assert (as_wen["allowed"], as_lu["allowed"], as_author["allowed"]) == (True, False, True)
    assert as_lu["epistemic"] == "unknown" and as_lu["coverage_gap"] is True
    assert as_author["purpose"] == "author_view" and as_author["viewer_beliefs"] == ["confirmed"]

    # 同一条路径、同一个函数：路由若自己算一套，这里就会分叉
    direct = get_story_store(None).record_scope(
        record_type="fact", record_id=fact, viewer_entity_id=lu
    )
    assert direct["allowed"] == as_lu["allowed"] and direct["reason"] == as_lu["reason"]
    assert direct["coverage_gap"] == as_lu["coverage_gap"]


def test_excluded_records_never_carry_the_record_body(client):
    """排除项只给类型、id 与理由：不能因为"被排除"就把秘密正文回显出去。"""
    wen = _person(client, "示例人物")
    secret = _fact(client, wen, value="盐帮欠的是血债")
    outsider = _person(client, "陆大有")

    batch = client.post(
        "/api/story/scope/check",
        json={
            "records": [{"record_type": "fact", "record_id": secret}],
            "viewer_entity_id": outsider,
        },
    ).json()
    assert batch["allowed"] == [] and batch["coverage_gaps"] == 1
    excluded = batch["excluded"][0]
    assert excluded["record_id"] == secret
    assert set(excluded) <= {
        "record_type",
        "record_id",
        "epistemic",
        "reason",
        "evidence_state",
        "coverage_gap",
    }, excluded
    assert "盐帮" not in str(batch)


def test_disclosures_round_trip_and_are_independent_of_occurrence(client):
    """披露位置与发生位置各走各的路由与字段。"""
    event = client.post("/api/story/events", json={"title": "账簿被翻出"}).json()["id"]
    happened = client.post("/api/story/positions", json={"label": "第20章", "ordinal": 200}).json()["id"]
    revealed = client.post("/api/story/positions", json={"label": "第3章", "ordinal": 30}).json()["id"]
    wen = _person(client, "示例人物")
    client.post(
        "/api/story/cognitions",
        json={
            "knower_entity_id": wen,
            "record_type": "event",
            "record_id": event,
            "stance": "knows",
            "from_position_id": happened,
        },
    )
    disclosure = client.post(
        "/api/story/disclosures",
        json={"record_type": "event", "record_id": event, "position_id": revealed},
    ).json()
    assert disclosure["audience"] == "reader"

    rows = client.get("/api/story/disclosures").json()["disclosures"]
    assert [item["id"] for item in rows] == [disclosure["id"]]

    gated = client.get(
        "/api/story/scope",
        params={
            "record_type": "event",
            "record_id": event,
            "viewer_entity_id": wen,
            "at_position_id": happened,
            "reader_position_id": client.post("/api/story/positions", json={"label": "第1章", "ordinal": 10}).json()["id"],
        },
    ).json()
    assert gated["allowed"] is False and "not disclosed" in gated["reason"]

    after = client.get(
        "/api/story/scope",
        params={
            "record_type": "event",
            "record_id": event,
            "viewer_entity_id": wen,
            "at_position_id": happened,
            "reader_position_id": revealed,
        },
    ).json()
    assert after["allowed"] is True
    assert after["occurred_at_position_id"] == happened and after["disclosed_at_position_id"] == revealed

    assert client.delete(f"/api/story/disclosures/{disclosure['id']}").status_code == 200
    assert client.get("/api/story/disclosures").json()["disclosures"] == []


def test_graph_projection_filters_pov_edges_and_carries_the_scope_verdict(client):
    """K04 graph DTO must apply the server judgment before returning nodes and edges.

    A visible edge carries the same temporal/evidence/epistemic answer as `/scope`;
    withheld edges keep only the judgment stub, never their display payload.
    """
    wen = _person(client, "示例人物")
    lu = _person(client, "陆大有")
    visible = client.post(
        "/api/story/facts",
        json={"subject_entity_id": wen, "object_entity_id": lu, "predicate": "knows", "status": "active"},
    ).json()
    hidden = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": wen,
            "target_entity_id": lu,
            "relation_type": "rival",
            "status": "active",
        },
    ).json()
    happened = client.post("/api/story/positions", json={"label": "第20章", "ordinal": 200}).json()
    revealed = client.post("/api/story/positions", json={"label": "第3章", "ordinal": 30}).json()
    client.post(
        "/api/story/cognitions",
        json={
            "knower_entity_id": wen,
            "record_type": "fact",
            "record_id": visible["id"],
            "stance": "knows",
            "from_position_id": happened["id"],
        },
    )
    client.post(
        "/api/story/disclosures",
        json={"record_type": "fact", "record_id": visible["id"], "position_id": revealed["id"]},
    )

    author_graph = client.get("/api/story/graph").json()
    assert {visible["id"], hidden["id"]} <= {edge.get("id") for edge in author_graph["edges"]}

    graph = client.get(
        "/api/story/graph",
        params={
            "viewer_entity_id": wen,
            "at_position_id": happened["id"],
            "reader_position_id": revealed["id"],
        },
    ).json()

    fact_edges = [edge for edge in graph["edges"] if edge.get("id") == visible["id"]]
    assert len(fact_edges) == 1, graph
    verdict = fact_edges[0]["scope"]
    assert verdict["allowed"] is True and verdict["epistemic"] == "confirmed", verdict
    assert verdict["occurred_at_position_id"] == happened["id"], verdict
    assert verdict["disclosed_at_position_id"] == revealed["id"], verdict
    assert {"evidence_state", "degraded", "coverage_gap"} <= set(verdict), verdict

    assert all(edge.get("id") != hidden["id"] for edge in graph["edges"]), graph
    withheld = [item for item in graph["withheld"] if item.get("record_id") == hidden["id"]]
    assert len(withheld) == 1 and withheld[0]["coverage_gap"] is True, graph["withheld"]
    assert "secretly_owes" not in str(withheld[0])
    assert graph["scope"]["viewer_entity_id"] == wen
    assert graph["scope"]["purpose"] == "pov_generation"

    bounded = client.get(
        "/api/story/graph",
        params={
            "focus_type": "entity",
            "focus_id": wen,
            "viewer_entity_id": wen,
            "at_position_id": happened["id"],
            "reader_position_id": revealed["id"],
            "depth": 1,
            "node_limit": 20,
            "edge_limit": 20,
        },
    ).json()
    assert visible["id"] in {edge["id"] for edge in bounded["edges"]}
    assert hidden["id"] not in {edge["id"] for edge in bounded["edges"]}
    assert hidden["id"] not in str(bounded), "范围外关系身份不能从 bounded POV 图投影中恢复"
    assert all(node["id"] in {wen, lu} for node in bounded["nodes"])
    assert bounded["scope"]["viewer_entity_id"] == wen


def test_graph_edge_limit_is_applied_after_pov_filtering(client):
    """An earlier withheld edge must not consume a later visible edge's output slot."""
    from backend.main import get_story_store

    viewer = _person(client, "示例人物")
    hidden_target = _person(client, "陆大有")
    visible_target = _person(client, "顾潮生")
    hidden = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": viewer,
            "target_entity_id": hidden_target,
            "relation_type": "rival",
        },
    ).json()
    visible = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": viewer,
            "target_entity_id": visible_target,
            "relation_type": "friend",
        },
    ).json()
    client.post(
        "/api/story/cognitions",
        json={
            "knower_entity_id": viewer,
            "record_type": "relationship",
            "record_id": visible["id"],
            "stance": "knows",
        },
    )

    graph = get_story_store(None).story_graph_for_scope(
        viewer_entity_id=viewer,
        node_limit=20,
        edge_limit=1,
    )

    assert [edge["id"] for edge in graph["edges"]] == [visible["id"]], graph
    assert [row["record_id"] for row in graph["withheld"] if row.get("graph_kind") == "edge"] == [
        hidden["id"]
    ]


def test_the_surface_refuses_bad_refs_and_unknown_words_without_a_500(client):
    wen = _person(client, "示例人物")
    fact = _fact(client, wen)

    missing_target = client.post(
        "/api/story/cognitions",
        json={"knower_entity_id": wen, "record_type": "fact", "record_id": "fact_no", "stance": "knows"},
    )
    assert missing_target.status_code == 400 and "missing" in missing_target.json()["detail"]

    bad_stance = client.post(
        "/api/story/cognitions",
        json={"knower_entity_id": wen, "record_type": "fact", "record_id": fact, "stance": "sort-of"},
    )
    assert bad_stance.status_code == 400 and "stance" in bad_stance.json()["detail"]

    bad_type = client.get("/api/story/scope", params={"record_type": "vibes", "record_id": fact})
    assert bad_type.status_code == 400 and "record type" in bad_type.json()["detail"]

    bad_viewer = client.get(
        "/api/story/scope", params={"record_type": "fact", "record_id": fact, "viewer_entity_id": "ent_no"}
    )
    assert bad_viewer.status_code == 400

    assert client.delete("/api/story/cognitions/cog_no").status_code == 400

def test_the_preview_endpoint_honours_the_view_it_is_asked_for(client):
    """HTTP 那一格也要真的把视角参数透传进去（DEV-20260926-015）。

    作者点名的来源**不提升权限**（§5.2 第 1 步）：pin 住一条视角外的事实，
    POV 档要挡下、作者档要读到 —— 两档各验一次，只验一档会被"永远挡"或"永远放"糊过去。
    """
    wen = _person(client, "示例人物")
    lu = _person(client, "陆大有")
    secret = _fact(client, lu, value="盐帮欠的是血债")
    author = client.post(
        "/api/story/context/preview",
        json={
            "scene": "continuity_review",
            "query": "盐帮",
            "scope": "author",
            "source_ids": [f"fact:{secret}"],
        },
    ).json()
    assert author["viewer_filter_applied"] is False
    assert "血债" in author["model_input"], "作者档读不到：夹具或固定来源没成立，下面那半句就是空断言"

    pov = client.post(
        "/api/story/context/preview",
        json={
            "scene": "continuity_review",
            "query": "盐帮",
            "scope": "pov",
            "viewer_entity_id": wen,
            "source_ids": [f"fact:{secret}"],
        },
    ).json()
    assert pov["viewer_filter_applied"] is True, "给了视角参数却没透传：这一格等于没接"
    assert pov["viewer_entity_id"] == wen and pov["viewer_entity_source"] == "caller"
    assert "血债" not in pov["model_input"]
    rows = {row["source_id"]: row for row in pov["manifest"]}
    assert rows[f"fact:{secret}"]["selected"] is False
    assert rows[f"fact:{secret}"]["omitted_code"] == "scope"
    # 片 33（DEC-005 落到打包层）：结构化笔记同步写出来的那两份规则文档整行不进 POV 的包，
    # 而且这一族单独报一个缺口（不与"缺标注"混成一个数）。
    # 原来钉在这里的"允许那一行里嵌着的块被裁"搬去 `tests/test_context_prep_service.py#
    # test_a_fact_block_embedded_in_a_kept_row_is_cut_before_the_model_sees_it` —— 规则文档现在整行被挡，
    # 这一面就再也量不到"裁块"那一档；检索切块那条通道还会把标记打断，另记未裁项。
    for document in ("note:关系.md", "note:人物.md"):
        row = rows[document]
        assert row["selected"] is False and row["omitted_code"] == "scope", row
        assert not str(row.get("excerpt") or ""), row
    gap_kinds = {gap["kind"] for gap in pov["coverage_gaps"]}
    assert "scope_project_free_text" in gap_kinds, pov["coverage_gaps"]
    assert any("判不动的项目自由文本" in str(gap.get("detail") or "") for gap in pov["coverage_gaps"]), pov["coverage_gaps"]
    # 作者档照旧读得到那两份文档（裁的是模型面，不是把作者的上下文 viewer 掏空）
    author_rows = {row["source_id"]: row for row in author["manifest"]}
    assert author_rows["note:关系.md"]["selected"] is True, author_rows["note:关系.md"]
    assert str(author_rows["note:关系.md"].get("excerpt") or "").strip(), author_rows["note:关系.md"]
def test_the_author_names_the_pov_list_over_http_and_the_refusal_stays_visible(client):
    """DEC-007 第 2 片：裁定那两句（"名单为空要提示作者补标"与"作者本地界面仍可读"）得有对外入口才成立。

    判的是三件事，缺一件都不算闭合：
    ① 判定把"为什么挡"说到位（`pov_grant_count` 为 0 就是"作者还没点名"，不是"这一档没人能看"）；
    ② 作者能把名字**写进去、读回来、撤掉** —— 写只在作者这一侧，模型没有这条工具（author-controlled）；
    ③ 点了名不等于可给：两轴仍然要紧（与 `#record_scope` 那一处同一个答案，客户端不再算一套）。
    """
    wen = _person(client, "示例人物")
    lu = _person(client, "陆大有")
    relation = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": wen,
            "target_entity_id": lu,
            "relation_type": "hostile_to",
            "visibility": "pov-limited",
        },
    ).json()

    def scope():
        return client.get(
            "/api/story/scope",
            params={"record_type": "relationship", "record_id": relation["id"], "viewer_entity_id": wen},
        ).json()

    empty = scope()
    assert empty["allowed"] is False and empty["pov_grant_count"] == 0, empty
    assert "grant list" in empty["reason"] and "author" in empty["reason"], empty["reason"]
    assert client.get("/api/story/visibility-grants", params={"record_id": relation["id"]}).json() == {
        "grants": [], "has_more": False, "page": {"limit": 50, "offset": 0},
    }

    grant = client.post(
        "/api/story/visibility-grants",
        json={"record_type": "relationship", "record_id": relation["id"], "entity_id": wen},
    )
    assert grant.status_code == 200, grant.text
    row = grant.json()
    assert row["entity_id"] == wen and row["record_id"] == relation["id"]
    listed = client.get("/api/story/visibility-grants", params={"record_id": relation["id"]}).json()["grants"]
    assert [item["id"] for item in listed] == [row["id"]]

    # 重复点名不产生第二行（许可的身份是 (记录, 人物)）
    again = client.post(
        "/api/story/visibility-grants",
        json={"record_type": "relationship", "record_id": relation["id"], "entity_id": wen},
    ).json()
    assert again["id"] == row["id"]
    assert len(client.get("/api/story/visibility-grants", params={"record_id": relation["id"]}).json()["grants"]) == 1

    named = scope()
    assert named["pov_grant_count"] == 1 and named["allowed"] is False, named
    assert "cognition" in named["reason"], named["reason"]
    assert named["visibility"] == "pov-limited"

    assert client.delete(f"/api/story/visibility-grants/{row['id']}").status_code == 200
    assert client.get("/api/story/visibility-grants", params={"record_id": relation["id"]}).json() == {
        "grants": [], "has_more": False, "page": {"limit": 50, "offset": 0},
    }
    assert scope()["pov_grant_count"] == 0

    # 4xx，不是 500：人物不在本项目、记录不存在、点名给载体（章节）都不该把服务问炸
    bad_entity = client.post(
        "/api/story/visibility-grants",
        json={"record_type": "relationship", "record_id": relation["id"], "entity_id": "ent_no"},
    )
    assert bad_entity.status_code == 400, bad_entity.text
    missing = client.post(
        "/api/story/visibility-grants",
        json={"record_type": "relationship", "record_id": "rel_no", "entity_id": wen},
    )
    assert missing.status_code == 400, missing.text
    assert client.delete("/api/story/visibility-grants/grant_no").status_code == 400
