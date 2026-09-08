from fastapi.testclient import TestClient

from backend import main


def test_facts_threads_and_story_graph_use_project_scoped_stable_ids(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "顾宁"},
    ).json()
    archive = client.post(
        "/api/story/entities",
        json={"kind": "place", "name": "灯塔"},
    ).json()

    fact = client.post(
        "/api/story/facts",
        json={
            "subject_entity_id": luna["id"],
            "predicate": "guards",
            "object_entity_id": archive["id"],
            "evidence": [{"source": "chapters/opening.md", "quote": "她守着灯塔。"}],
            "revision_id": "chapter:1",
        },
    )
    assert fact.status_code == 200
    assert fact.json()["subject_entity_id"] == luna["id"]
    assert fact.json()["object_entity_id"] == archive["id"]
    assert fact.json()["evidence"][0]["source"] == "chapters/opening.md"

    thread = client.post(
        "/api/story/threads",
        json={
            "title": "灯塔秘密",
            "summary": "顾宁隐藏了真正的钥匙。",
            "entity_ids": [luna["id"], archive["id"]],
            "status": "open",
        },
    )
    assert thread.status_code == 200
    assert thread.json()["entity_ids"] == [luna["id"], archive["id"]]

    graph = client.get("/api/story/graph")
    assert graph.status_code == 200
    assert {node["id"] for node in graph.json()["nodes"]} >= {luna["id"], archive["id"]}
    assert any(edge["type"] == "fact" and edge["source"] == luna["id"] for edge in graph.json()["edges"])
    assert any(edge["type"] == "thread" and edge["source"] == thread.json()["id"] for edge in graph.json()["edges"])

    search = client.get("/api/story/search", params={"q": "灯塔"})
    assert search.status_code == 200
    assert any(hit["id"] == archive["id"] for hit in search.json()["results"])
    assert any(hit["id"] == thread.json()["id"] for hit in search.json()["results"])


def test_fact_rejects_cross_project_entities(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    alpha = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha"},
    )
    assert alpha.status_code == 200
    source = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁"},
    ).json()
    target = client.post(
        "/api/story/entities",
        json={"kind": "place", "name": "默认地点"},
    ).json()

    response = client.post(
        "/api/story/facts?project_id=alpha",
        json={
            "subject_entity_id": source["id"],
            "predicate": "knows",
            "object_entity_id": target["id"],
        },
    )
    assert response.status_code == 400
    assert "belong to this project" in response.json()["detail"]
