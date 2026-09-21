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
    world_content = (root / "世界.md").read_text(encoding="utf-8")
    relations = (root / "关系.md").read_text(encoding="utf-8")
    threads = (root / "故事线.md").read_text(encoding="utf-8")

    assert "### 顾宁" in people
    assert "灯塔守望者" in people
    assert "- 潮汐世界：潮汐决定航路（类型：世界）" in world_content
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
    assert rules.json()["summary"]["world"]["entry_count"] == 1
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
    world = client.get("/api/notes/世界.md?project_id=alpha").json()["content"]
    relations = client.get("/api/notes/关系.md?project_id=alpha").json()["content"]
    threads = client.get("/api/notes/故事线.md?project_id=alpha").json()["content"]
    assert "- 类型：人物" in people
    assert "- 状态：有效" in people
    assert "（类型：世界）" in world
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
        json={"confirm": True},
    )
    assert deleted_relation.status_code == 200
    assert client.get("/api/story/relationships?project_id=alpha").json()["relationships"] == []
    assert f"<!-- storyide:relationship:{relationship['id']} -->" not in client.get(
        "/api/notes/关系.md?project_id=alpha"
    ).json()["content"]

    deleted_world = client.request(
        "DELETE",
        f"/api/story/entities/{world['id']}?project_id=alpha",
        json={"confirm": True, "expected_updated_at": world["updated_at"]},
    )
    assert deleted_world.status_code == 200
    assert client.get(f"/api/story/entities/{world['id']}?project_id=alpha").status_code == 404
    assert f"<!-- storyide:entity:{world['id']} -->" not in client.get(
        "/api/notes/世界.md?project_id=alpha"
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
    assert saved.json()["story_sync"]["deleted"]["entities"] == 1
    assert client.get(f"/api/story/entities/{md_person['id']}?project_id=alpha").status_code == 404

    md_world = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "world", "name": "雾港世界"},
    ).json()
    world_path = "/api/notes/世界.md?project_id=alpha"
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
    assert saved_world.json()["story_sync"]["deleted"]["entities"] == 1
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
    assert saved_relation.json()["story_sync"]["deleted"]["relationships"] == 1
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
        json={"confirm": True},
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
            "scope": "pov",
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


def test_context_preview_rejects_unknown_project_and_unsupported_scene(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    response = client.post(
        "/api/story/context/preview?project_id=missing",
        json={"scene": "chapter_generation", "max_chars": 300},
    )
    assert response.status_code == 400
    assert "project not found" in response.json()["detail"]

    _project(client)
    response = client.post(
        "/api/story/context/preview?project_id=alpha",
        json={"scene": "unknown_scene", "max_chars": 300},
    )
    assert response.status_code == 400
    assert "unsupported scene" in response.json()["detail"]
