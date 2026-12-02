from fastapi.testclient import TestClient

from backend import main
from backend.story_knowledge import sync_story_record
from note_client import post_note


def _project(client: TestClient, project_id: str = "alpha") -> None:
    response = client.post(
        "/api/story/projects",
        json={"project_id": project_id, "name": f"故事 {project_id}"},
    )
    assert response.status_code == 200


def _note(client: TestClient, project_id: str, path: str, content: str) -> None:
    response = post_note(
        client,
        f"/api/notes/{path}?project_id={project_id}",
        json={"content": content},
    )
    assert response.status_code == 200


def _remove_story_marker_block(content: str, marker: str) -> str:
    """Remove one generated block while leaving the surrounding rule document."""
    start = content.index(marker)
    next_marker = content.find("<!-- storyide:", start + len(marker))
    if next_marker == -1:
        return content[:start].rstrip() + "\n"
    return content[:start] + content[next_marker:]


def test_story_entities_api_returns_stable_filtered_pages(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)
    rows = [
        client.post("/api/story/entities?project_id=alpha", json={"kind": "character", "name": name}).json()
        for name in ("白鹭", "青禾", "赤砂", "灰塔")
    ]

    response = client.get("/api/story/entities?project_id=alpha&status=active&limit=2&offset=1")

    assert response.status_code == 200
    payload = response.json()
    assert [row["name"] for row in payload["entities"]] == ["白鹭", "赤砂"]
    assert {row["id"] for row in payload["entities"]} <= {row["id"] for row in rows}
    assert payload["has_more"] is True

    final_page = client.get("/api/story/entities?project_id=alpha&status=active&limit=2&offset=3").json()
    assert [row["name"] for row in final_page["entities"]] == ["青禾"]
    assert final_page["has_more"] is False


def test_unified_graph_connects_tags_documents_story_objects_and_backlinks(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)

    _note(
        client,
        "alpha",
        "chapters/第一章.md",
        "---\ntags:\n  - 章节\n  - 伏笔\n---\n# 第一章\n[[资料/顾宁]]",
    )
    _note(
        client,
        "alpha",
        "资料/顾宁.md",
        "---\ntags: [人物资料]\n---\n顾宁守着灯塔。",
    )
    entity = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁", "summary": "灯塔守望者"},
    ).json()
    place = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "place", "name": "灯塔"},
    ).json()
    fact = client.post(
        "/api/story/facts?project_id=alpha",
        json={
            "subject_entity_id": entity["id"],
            "predicate": "守护",
            "object_entity_id": place["id"],
        },
    )
    assert fact.status_code == 200
    chapter = client.post(
        "/api/story/chapters?project_id=alpha",
        json={
            "note_path": "chapters/第一章.md",
            "title": "第一章",
            "content": "---\ntags:\n  - 章节\n  - 伏笔\n---\n# 第一章\n[[资料/顾宁]]",
        },
    )
    assert chapter.status_code == 200

    graph = client.get("/api/graph?project_id=alpha&view=unified")
    assert graph.status_code == 200
    payload = graph.json()
    assert payload["project_id"] == "alpha"
    assert {node["type"] for node in payload["nodes"]} >= {
        "note",
        "tag",
        "entity",
        "chapter",
        "fact",
    }
    assert any(
        edge["type"] == "wikilink"
        and edge["source"] == "note:chapters/第一章.md"
        and edge["target"] == "note:资料/顾宁.md"
        for edge in payload["edges"]
    )
    assert any(edge["type"] == "chapter_document" for edge in payload["edges"])
    assert any(edge["type"] == "tag_document" for edge in payload["edges"])
    backlink_edges = payload["dimensions"]["backlinks"]["edges"]
    assert any(
        edge["type"] == "backlink"
        and edge["source"] == "note:chapters/第一章.md"
        and edge["target"] == "note:资料/顾宁.md"
        and edge["metadata"]["direction"] == "incoming"
        and edge["metadata"]["reference_type"] == "wikilink"
        for edge in backlink_edges
    )

    backlinks = client.get(
        "/api/notes/资料%2F顾宁.md/backlinks?project_id=alpha"
    )
    assert backlinks.status_code == 200
    assert backlinks.json()["backlinks"][0]["path"] == "chapters/第一章.md"


def test_story_graph_api_returns_bounded_focused_neighborhood_and_continuation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)
    focus, left, right, other = [
        client.post(
            "/api/story/entities?project_id=alpha",
            json={"kind": "character", "name": name},
        ).json()
        for name in ("焦点", "左邻", "右邻", "其他")
    ]
    allies = [
        client.post(
            "/api/story/relationships?project_id=alpha",
            json={"source_entity_id": focus["id"], "target_entity_id": target["id"], "relation_type": "friend"},
        ).json()
        for target in (left, right)
    ]
    rival = client.post(
        "/api/story/relationships?project_id=alpha",
        json={"source_entity_id": focus["id"], "target_entity_id": other["id"], "relation_type": "rival"},
    ).json()
    store = main.get_story_store("alpha")
    monkeypatch.setattr(
        type(store),
        "story_graph",
        lambda _self: (_ for _ in ()).throw(AssertionError("bounded graph must not read the full graph")),
    )

    response = client.get(
        "/api/story/graph",
        params={
            "project_id": "alpha",
            "focus_type": "entity",
            "focus_id": focus["id"],
            "relationship_type": "friend",
            "depth": 1,
            "node_limit": 100,
            "edge_limit": 1,
        },
    )

    assert response.status_code == 200, response.text
    graph = response.json()
    assert graph["project_id"] == "alpha"
    assert len(graph["edges"]) == 1
    assert graph["edges"][0]["id"] in {row["id"] for row in allies}
    assert graph["edges"][0]["type"] == "friend"
    assert rival["id"] not in {row["id"] for row in graph["edges"]}
    assert len(graph["nodes"]) == 2
    assert focus["id"] in {row["id"] for row in graph["nodes"]}
    assert graph["page"] == {
        "depth": 1,
        "node_limit": 100,
        "edge_limit": 1,
        "truncated": True,
        "can_continue": True,
        "continuation": "focus-visible-node",
    }

    node_capped = client.get(
        "/api/story/graph",
        params={
            "project_id": "alpha",
            "focus_type": "entity",
            "focus_id": focus["id"],
            "node_limit": 1,
            "edge_limit": 20,
        },
    ).json()
    assert len(node_capped["nodes"]) == 1
    assert node_capped["nodes"][0]["id"] == focus["id"]
    assert node_capped["edges"] == []
    assert node_capped["page"]["truncated"] is True
    assert node_capped["page"]["continuation"] == "focus-visible-node"


def test_story_graph_api_expands_two_hops_and_uses_relationship_phases_at_story_time(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)
    people = [
        client.post(
            "/api/story/entities?project_id=alpha",
            json={"kind": "character", "name": name},
        ).json()
        for name in ("一跳", "二跳", "三跳")
    ]
    first_edge = client.post(
        "/api/story/relationships?project_id=alpha",
        json={"source_entity_id": people[0]["id"], "target_entity_id": people[1]["id"], "relation_type": "friend"},
    ).json()
    second_edge = client.post(
        "/api/story/relationships?project_id=alpha",
        json={"source_entity_id": people[1]["id"], "target_entity_id": people[2]["id"], "relation_type": "friend"},
    ).json()
    before = client.post("/api/story/positions?project_id=alpha", json={"label": "初识", "ordinal": 1}).json()
    after = client.post("/api/story/positions?project_id=alpha", json={"label": "决裂", "ordinal": 2}).json()
    store = main.get_story_store("alpha")
    store.add_relationship_episode(
        first_edge["id"], status="active", start_position_id=before["id"], end_position_id=after["id"]
    )
    store.add_relationship_episode(first_edge["id"], status="ended", start_position_id=after["id"])
    store.add_relationship_episode(second_edge["id"], status="active", start_position_id=before["id"])

    one_hop = client.get(
        "/api/story/graph",
        params={"project_id": "alpha", "focus_type": "entity", "focus_id": people[0]["id"], "depth": 1},
    ).json()
    two_hops = client.get(
        "/api/story/graph",
        params={
            "project_id": "alpha", "focus_type": "entity", "focus_id": people[0]["id"],
            "depth": 2, "at_position_id": before["id"],
        },
    ).json()
    later = client.get(
        "/api/story/graph",
        params={
            "project_id": "alpha", "focus_type": "entity", "focus_id": people[0]["id"],
            "depth": 1, "at_position_id": after["id"],
        },
    ).json()

    assert {row["id"] for row in one_hop["nodes"]} == {people[0]["id"], people[1]["id"]}
    assert {row["id"] for row in two_hops["nodes"]} == {row["id"] for row in people}
    assert {row["id"] for row in two_hops["edges"]} == {first_edge["id"], second_edge["id"]}
    assert next(row for row in two_hops["edges"] if row["id"] == first_edge["id"])["phase"]["status"] == "active"
    assert next(row for row in later["edges"] if row["id"] == first_edge["id"])["phase"]["status"] == "ended"


def test_story_graph_api_rejects_invalid_focus_depth_and_caps(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)
    entity = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "焦点"},
    ).json()
    _project(client, "beta")

    missing = client.get(
        "/api/story/graph",
        params={"project_id": "alpha", "focus_type": "entity", "focus_id": "ent_missing"},
    )
    over_depth = client.get(
        "/api/story/graph",
        params={"project_id": "alpha", "focus_type": "entity", "focus_id": entity["id"], "depth": 3},
    )
    over_nodes = client.get(
        "/api/story/graph",
        params={"project_id": "alpha", "focus_type": "entity", "focus_id": entity["id"], "node_limit": 101},
    )
    over_edges = client.get(
        "/api/story/graph",
        params={"project_id": "alpha", "focus_type": "entity", "focus_id": entity["id"], "edge_limit": 201},
    )
    cross_project_focus = client.get(
        "/api/story/graph",
        params={"project_id": "beta", "focus_type": "entity", "focus_id": entity["id"]},
    )

    assert missing.status_code == 404
    assert over_depth.status_code == 400
    assert over_nodes.status_code == 400
    assert over_edges.status_code == 400
    assert cross_project_focus.status_code == 404


def test_story_entry_scaffold_is_idempotent_and_rejects_chapter_module(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)

    expected_paths = {
        "world": "世界.md",
        "entities": "人物.md",
        "relations": "关系.md",
        "threads": "故事线.md",
    }
    for module, path in expected_paths.items():
        first = client.post(
            "/api/story/scaffold?project_id=alpha",
            json={"module": module},
        )
        assert first.status_code == 200
        assert first.json()["path"] == path
        assert first.json()["created"] is True

        second = client.post(
            "/api/story/scaffold?project_id=alpha",
            json={"module": module},
        )
        assert second.status_code == 200
        assert second.json()["created"] is False

        note = client.get(f"/api/notes/{path}?project_id=alpha")
        assert note.status_code == 200
        assert note.json()["content"].startswith("---\ntags:")

    invalid = client.post(
        "/api/story/scaffold?project_id=alpha",
        json={"module": "chapters"},
    )
    assert invalid.status_code == 400


def test_structured_story_records_are_appended_to_author_rule_documents(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)

    person = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁", "summary": "灯塔守望者"},
    )
    assert person.status_code == 200
    other_person = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "林澈", "summary": "雾港调查员"},
    )
    assert other_person.status_code == 200
    world = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "world", "name": "潮汐世界", "summary": "潮汐决定航路"},
    )
    assert world.status_code == 200

    relationship = client.post(
        "/api/story/relationships?project_id=alpha",
        json={
            "source_entity_id": person.json()["id"],
            "target_entity_id": other_person.json()["id"],
            "relation_type": "friend",
        },
    )
    assert relationship.status_code == 200
    fact = client.post(
        "/api/story/facts?project_id=alpha",
        json={
            "subject_entity_id": person.json()["id"],
            "predicate": "守护",
            "object_value": "灯塔",
        },
    )
    assert fact.status_code == 200
    thread = client.post(
        "/api/story/threads?project_id=alpha",
        json={"title": "灯塔的秘密", "summary": "顾宁追查灯塔熄灭的原因"},
    )
    assert thread.status_code == 200

    root = tmp_path / ".storyide" / "projects" / "alpha" / "notes"
    people = (root / "人物.md").read_text(encoding="utf-8")
    world_content = (root / world.json()["document_sync"]["path"]).read_text(encoding="utf-8")
    relations = (root / "关系.md").read_text(encoding="utf-8")
    threads = (root / "故事线.md").read_text(encoding="utf-8")

    assert "### 顾宁" in people
    assert "灯塔守望者" in people
    assert "- 类型：世界" in world_content
    assert "- 简介：潮汐决定航路" in world_content
    assert "- 主体：顾宁" in relations
    assert "- 关系：朋友" in relations
    assert "- 谓词：守护" in relations
    assert "### 灯塔的秘密" in threads

    repeated = sync_story_record(
        str(root),
        main.get_story_store("alpha"),
        "entity",
        person.json(),
    )
    assert repeated["changed"] is False
    assert people.count(f"<!-- storyide:entity:{person.json()['id']} -->") == 1

    rules = client.get("/api/story/rules?project_id=alpha")
    assert rules.status_code == 200
    assert rules.json()["summary"]["entities"]["entry_count"] == 2
    assert rules.json()["summary"]["world_profiles"]["entry_count"] == 1
    assert rules.json()["summary"]["relations"]["entry_count"] == 2
    assert rules.json()["summary"]["threads"]["entry_count"] == 1


def test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)

    for module in ("world", "entities", "relations", "threads"):
        scaffold = client.post(
            "/api/story/scaffold?project_id=alpha",
            json={"module": module},
        )
        assert scaffold.status_code == 200
        template = client.get(
            f"/api/notes/{scaffold.json()['path']}?project_id=alpha"
        ).json()["content"]
        assert "character" not in template
        assert "friend" not in template
        assert "active" not in template
        assert "open" not in template

    person = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁"},
    )
    assert person.status_code == 200
    other_person = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "林澈"},
    )
    assert other_person.status_code == 200
    world_entity = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "world", "name": "潮汐世界", "summary": "潮汐决定航路"},
    )
    assert world_entity.status_code == 200
    relationship = client.post(
        "/api/story/relationships?project_id=alpha",
        json={
            "source_entity_id": person.json()["id"],
            "target_entity_id": other_person.json()["id"],
            "relation_type": "friend",
        },
    )
    assert relationship.status_code == 200
    thread = client.post(
        "/api/story/threads?project_id=alpha",
        json={"title": "灯塔的秘密"},
    )
    assert thread.status_code == 200

    people = client.get("/api/notes/人物.md?project_id=alpha").json()["content"]
    world_path = world_entity.json()["document_sync"]["path"]
    world = client.get(f"/api/notes/{world_path}?project_id=alpha").json()["content"]
    relations = client.get("/api/notes/关系.md?project_id=alpha").json()["content"]
    threads = client.get("/api/notes/故事线.md?project_id=alpha").json()["content"]
    assert "- 类型：人物" in people
    assert "- 状态：有效" in people
    assert "- 类型：世界" in world
    assert "- 关系：朋友" in relations
    assert "- 状态：进行中" in relations
    assert "- 状态：进行中" in threads

    manual = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={
            "content": (
                "# 人物设定\n\n"
                "## 人物\n\n"
                "### 示例人物\n"
                "- 类型：人物\n"
                "- 状态：有效\n"
            )
        },
    )
    assert manual.status_code == 200
    assert manual.json()["story_sync"]["created"]["entities"] == 1
    imported = client.get("/api/story/entities?project_id=alpha&status=").json()["entities"]
    assert {entity["name"]: entity["kind"] for entity in imported}["示例人物"] == "character"


def test_story_delete_is_bidirectional_for_entities_world_and_relationships(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)

    person = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁", "summary": "灯塔守望者"},
    ).json()
    world = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "world", "name": "潮汐世界", "summary": "潮汐决定航路"},
    ).json()
    other = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "林澈"},
    ).json()
    relationship = client.post(
        "/api/story/relationships?project_id=alpha",
        json={
            "source_entity_id": person["id"],
            "target_entity_id": other["id"],
            "relation_type": "friend",
        },
    ).json()

    deleted_relation = client.request(
        "DELETE",
        f"/api/story/relationships/{relationship['id']}?project_id=alpha",
        json={
            "confirm": True,
            "expected_revision_id": relationship["revision_id"],
            "expected_updated_at": relationship["updated_at"],
        },
    )
    assert deleted_relation.status_code == 200
    assert client.get("/api/story/relationships?project_id=alpha").json()["relationships"] == []
    assert f"<!-- storyide:relationship:{relationship['id']} -->" not in client.get(
        "/api/notes/关系.md?project_id=alpha"
    ).json()["content"]

    deleted_world = client.request(
        "DELETE",
        f"/api/story/entities/{world['id']}?project_id=alpha",
        json={
            "confirm": True,
            "expected_revision_id": world["revision_id"],
            "expected_updated_at": world["updated_at"],
        },
    )
    assert deleted_world.status_code == 200
    assert client.get(f"/api/story/entities/{world['id']}?project_id=alpha").status_code == 404
    world_path = world["document_sync"]["path"]
    assert f"<!-- storyide:entity:{world['id']} -->" not in client.get(
        f"/api/notes/{world_path}?project_id=alpha"
    ).json()["content"]

    md_person = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "示例人物"},
    ).json()
    people_path = "/api/notes/人物.md?project_id=alpha"
    people = client.get(people_path).json()["content"]
    people_without_entry = _remove_story_marker_block(
        people, f"<!-- storyide:entity:{md_person['id']} -->"
    )
    saved = post_note(
        client,
        people_path,
        json={"content": people_without_entry, "sync_story_rules": True},
    )
    assert saved.status_code == 200
    # 作者 2026-10-03 裁定"保留跨保存剪下再粘回的恢复能力"（`docs/DEVELOPMENT.md#DEV-20261003-022`）：
    # 反向同步的清场改成**可恢复删除**，所以这里数的是 `tombstoned` 而不是 `deleted`
    # —— 记录离开活表（下面那句 404 仍成立），但整行快照留在 `story_entry_tombstones` 里等着被粘回。
    assert saved.json()["story_sync"]["deleted"]["entities"] == 0
    assert saved.json()["story_sync"]["tombstoned"]["entities"] == 1
    assert client.get(f"/api/story/entities/{md_person['id']}?project_id=alpha").status_code == 404

    md_world = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "world", "name": "雾港世界"},
    ).json()
    world_path = f"/api/notes/{md_world['document_sync']['path']}?project_id=alpha"
    world_content = client.get(world_path).json()["content"]
    saved_world = post_note(client,
        world_path,
        json={
            "content": _remove_story_marker_block(
                world_content, f"<!-- storyide:entity:{md_world['id']} -->"
            ),
            "sync_story_rules": True,
        },
    )
    assert saved_world.status_code == 200
    assert saved_world.json()["story_sync"]["deleted"]["entities"] == 0
    assert saved_world.json()["story_sync"]["tombstoned"]["entities"] == 1
    assert client.get(f"/api/story/entities/{md_world['id']}?project_id=alpha").status_code == 404

    md_relation_source = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "陆遥"},
    ).json()
    md_relation = client.post(
        "/api/story/relationships?project_id=alpha",
        json={
            "source_entity_id": person["id"],
            "target_entity_id": md_relation_source["id"],
            "relation_type": "friend",
        },
    ).json()
    relations_path = "/api/notes/关系.md?project_id=alpha"
    relations_content = client.get(relations_path).json()["content"]
    saved_relation = post_note(client,
        relations_path,
        json={
            "content": _remove_story_marker_block(
                relations_content, f"<!-- storyide:relationship:{md_relation['id']} -->"
            ),
            "sync_story_rules": True,
        },
    )
    assert saved_relation.status_code == 200
    assert saved_relation.json()["story_sync"]["deleted"]["relationships"] == 0
    assert saved_relation.json()["story_sync"]["tombstoned"]["relationships"] == 1
    assert client.get("/api/story/relationships?project_id=alpha").json()["relationships"] == []


def test_story_entity_delete_cascades_relationships_and_facts_in_markdown(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)

    subject = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁"},
    ).json()
    target = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "林澈"},
    ).json()
    relationship = client.post(
        "/api/story/relationships?project_id=alpha",
        json={
            "source_entity_id": subject["id"],
            "target_entity_id": target["id"],
            "relation_type": "friend",
        },
    ).json()
    fact = client.post(
        "/api/story/facts?project_id=alpha",
        json={
            "subject_entity_id": subject["id"],
            "predicate": "守护",
            "object_value": "灯塔",
        },
    ).json()

    deleted = client.request(
        "DELETE",
        f"/api/story/entities/{subject['id']}?project_id=alpha",
        json={
            "confirm": True,
            "expected_revision_id": subject["revision_id"],
            "expected_updated_at": subject["updated_at"],
        },
    )
    assert deleted.status_code == 200
    assert deleted.json()["cascaded"] == {
        "relationships": 1,
        "facts": 1,
        "detached_threads": 0,
    }
    assert client.get("/api/story/relationships?project_id=alpha").json()["relationships"] == []
    assert client.get("/api/story/facts?project_id=alpha").json()["facts"] == []
    relations = client.get("/api/notes/关系.md?project_id=alpha").json()["content"]
    assert f"<!-- storyide:relationship:{relationship['id']} -->" not in relations
    assert f"<!-- storyide:fact:{fact['id']} -->" not in relations


def test_tag_updates_are_frontmatter_safe_and_preview_bound(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)
    original = "---\ntitle: 保留标题\ntags: [人物资料]\ncustom: keep\n---\n\n正文\n"
    _note(client, "alpha", "顾宁.md", original)

    updated = client.patch(
        "/api/notes/顾宁.md/tags?project_id=alpha",
        json={"add": ["伏笔"], "remove": ["人物资料"]},
    )
    assert updated.status_code == 200
    assert updated.json()["tags"] == ["伏笔"]
    content = client.get("/api/notes/顾宁.md?project_id=alpha").json()["content"]
    assert "title: 保留标题" in content
    assert "custom: keep" in content
    assert "tags: [\"伏笔\"]" in content
    assert content.endswith("正文\n")

    preview = client.post(
        "/api/tags/preview?project_id=alpha",
        json={"operation": "rename", "from_tag": "伏笔", "to_tag": "线索"},
    )
    assert preview.status_code == 200
    preview_payload = preview.json()
    assert preview_payload["changed_count"] == 1
    assert preview_payload["preview_id"]

    applied = client.post(
        "/api/tags/apply?project_id=alpha",
        json={
            "operation": "rename",
            "from_tag": "伏笔",
            "to_tag": "线索",
            "preview_id": preview_payload["preview_id"],
        },
    )
    assert applied.status_code == 200
    assert applied.json()["changed_count"] == 1
    assert client.get("/api/tags?project_id=alpha").json()["tags"] == {"线索": 1}


def test_context_preview_is_bounded_traceable_and_project_scoped(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)
    _note(
        client,
        "alpha",
        "chapters/第一章.md",
        "---\ntags: [人物资料]\n---\n顾宁在灯塔等待潮汐。\n",
    )
    chapter = client.post(
        "/api/story/chapters?project_id=alpha",
        json={
            "note_path": "chapters/第一章.md",
            "title": "第一章",
            "content": "顾宁在灯塔等待潮汐。",
            "contract": {"goal": "确认灯塔的秘密"},
        },
    ).json()
    entity = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁", "summary": "守望者"},
    ).json()

    response = client.post(
        "/api/story/context/preview?project_id=alpha",
        json={
            "scene": "chapter_generation",
            "chapter_id": chapter["id"],
            "query": "顾宁 灯塔",
            "tag_filters": ["人物资料"],
            "source_ids": [f"entity:{entity['id']}"],
            "max_chars": 300,
            # This API test verifies bounded, traceable project context rather
            # than POV redaction; make its intended author scope explicit.
            "scope": "author",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["project_id"] == "alpha"
    assert payload["scene"] == "chapter_generation"
    assert payload["fingerprint"]
    assert payload["budget"]["max_chars"] == 300
    assert len(payload["model_input"]) <= 300
    assert payload["visible_sources"]
    assert any(source["source_id"] == f"entity:{entity['id']}" for source in payload["manifest"])
    assert "顾宁" in payload["model_input"]


def test_context_preview_validates_pins_and_applies_author_exclusions(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    _project(client)
    _note(client, "alpha", "chapters/第一章.md", "示例人物走进旧港。\n")
    chapter = client.post(
        "/api/story/chapters?project_id=alpha",
        json={
            "note_path": "chapters/第一章.md",
            "title": "第一章",
            "content": "示例人物走进旧港。",
            "status": "drafting",
            "pov_entity_id": None,
        },
    ).json()
    entity = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "示例人物"},
    ).json()
    fact = client.post(
        "/api/story/facts?project_id=alpha",
        json={
            "subject_entity_id": entity["id"],
            "predicate": "knows",
            "object_value": "灯塔钥匙藏在旧井",
            "status": "active",
        },
    ).json()
    _project(client, "beta")
    foreign = client.post(
        "/api/story/entities?project_id=beta",
        json={"kind": "character", "name": "异项目人物"},
    ).json()

    response = client.post(
        "/api/story/context/preview?project_id=alpha",
        json={
            "scene": "chapter_generation",
            "chapter_id": chapter["id"],
            "query": "灯塔钥匙",
            "scope": "author",
            "source_ids": [f"fact:{fact['id']}", f"entity:{foreign['id']}"],
            "excluded_source_ids": [f"fact:{fact['id']}"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    excluded = next(row for row in payload["manifest"] if row["source_id"] == f"fact:{fact['id']}")
    assert excluded["omitted_reason"] == "作者排除来源"
    assert payload["pins"]["resolved"] == [f"fact:{fact['id']}"]
    assert payload["pins"]["refused"] == [
        {"source_id": f"entity:{foreign['id']}", "reason": "missing_or_other_project"}
    ]

    pov_response = client.post(
        "/api/story/context/preview?project_id=alpha",
        json={
            "scene": "chapter_generation",
            "chapter_id": chapter["id"],
            "query": "灯塔钥匙",
            "scope": "pov",
            "viewer_entity_id": entity["id"],
            "source_ids": [f"fact:{fact['id']}"],
        },
    )
    pov_payload = pov_response.json()
    pov_fact = next(row for row in pov_payload["manifest"] if row["source_id"] == f"fact:{fact['id']}")
    assert pov_fact["selected"] is False
    assert "灯塔钥匙藏在旧井" not in pov_payload["model_input"]


def test_context_preview_rejects_unknown_project_and_unsupported_scene(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    response = client.post(
        "/api/story/context/preview?project_id=missing",
        json={"scene": "chapter_generation", "max_chars": 300},
    )
    assert response.status_code == 404
    assert "project not found" in response.json()["detail"]["message"]

    _project(client)
    response = client.post(
        "/api/story/context/preview?project_id=alpha",
        json={"scene": "unknown_scene", "max_chars": 300},
    )
    assert response.status_code == 400
    assert "unsupported scene" in response.json()["detail"]
