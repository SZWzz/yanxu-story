import sqlite3

import re

from fastapi.testclient import TestClient

from backend import main
from note_client import post_note


def test_story_project_catalog_is_read_only_before_explicit_creation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    response = client.get("/api/story/projects")

    assert response.status_code == 200
    assert response.json()["projects"] == []
    with sqlite3.connect(tmp_path / ".storyide" / "story.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0


def test_story_project_catalog_still_lists_explicit_default_and_named_projects(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    created_default = client.post(
        "/api/story/projects",
        json={"project_id": "default", "name": "我的故事"},
    )
    created_named = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "另一个故事"},
    )

    assert created_default.status_code == 200
    assert created_named.status_code == 200
    assert {item["id"] for item in client.get("/api/story/projects").json()["projects"]} == {
        "default",
        "alpha",
    }


def test_new_story_project_provisions_a_visible_project_root(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    )

    assert created.status_code == 200
    documents = client.get("/api/notes?project_id=alpha")
    assert documents.status_code == 200
    assert documents.json()["project_root"] == {"id": "alpha", "path": ""}
    assert "章节" not in documents.json()["folders"]


def test_story_project_delete_requires_confirmation_and_removes_project_documents(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200
    assert post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": "# 人物设定\n"},
    ).status_code == 200
    assert client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "Luna"},
    ).status_code == 200

    without_confirmation = client.request(
        "DELETE",
        "/api/story/projects/alpha",
        json={},
    )
    assert without_confirmation.status_code == 400
    assert any(item["id"] == "alpha" for item in client.get("/api/story/projects").json()["projects"])

    deleted = client.request(
        "DELETE",
        "/api/story/projects/alpha",
        json={"confirm": True},
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert deleted.json()["project_id"] == "alpha"
    assert client.get("/api/story/projects").json()["projects"] == []
    assert client.get("/api/story/project?project_id=alpha").status_code == 404
    # 项目删掉之后写实体也是 404（项目不存在），不是 400 —— 与读接口同一个契约。
    assert client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "Should not return"},
    ).status_code == 404
    assert client.get("/api/story/projects").json()["projects"] == []
    assert not (tmp_path / ".storyide" / "projects" / "alpha").exists()


def test_story_rule_markdown_is_readable_after_gui_scaffold_or_manual_edit(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200
    scaffold = client.post(
        "/api/story/scaffold?project_id=alpha",
        json={"module": "entities"},
    )
    assert scaffold.status_code == 200
    assert scaffold.json()["path"] == "人物.md"

    scaffold_rules = client.get("/api/story/rules?project_id=alpha")
    assert scaffold_rules.status_code == 200
    assert scaffold_rules.json()["documents"]["entities"]["entries"] == []
    assert scaffold_rules.json()["documents"]["entities"]["status"] == "empty"

    manual = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={
            "content": (
                "---\n"
                "story_role: entities\n"
                "format_version: 1\n"
                "---\n\n"
                "# 人物设定\n\n"
                "## 人物\n\n"
                "### 顾宁\n"
                "- 类型：character\n"
                "- 别名：阿宁\n"
                "- 简介：灯塔守望者\n"
            )
        },
    )
    assert manual.status_code == 200
    assert manual.json()["story_sync"]["status"] == "synced"
    assert manual.json()["story_sync"]["created"]["entities"] == 1

    entities = client.get("/api/story/entities?project_id=alpha")
    assert entities.status_code == 200
    assert len(entities.json()["entities"]) == 1
    entity = entities.json()["entities"][0]
    assert entity["name"] == "顾宁"
    assert entity["kind"] == "character"
    assert entity["aliases"] == ["阿宁"]
    assert entity["summary"] == "灯塔守望者"

    rules = client.get("/api/story/rules?project_id=alpha")
    assert rules.status_code == 200
    payload = rules.json()
    assert payload["project_id"] == "alpha"
    assert payload["documents"]["entities"]["path"] == "人物.md"
    assert payload["documents"]["entities"]["entries"][0]["name"] == "顾宁"
    assert payload["documents"]["entities"]["entries"][0]["aliases"] == ["阿宁"]
    assert payload["documents"]["entities"]["status"] == "ready"


def test_story_rule_documents_parse_all_modules_without_cross_project_leaks(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    for project_id in ("alpha", "beta"):
        assert client.post(
            "/api/story/projects",
            json={"project_id": project_id, "name": f"故事 {project_id}"},
        ).status_code == 200

    documents = {
        "世界.md": (
            "# 世界设定\n\n"
            "## 规则\n\n"
            "- 时代：蒸汽与潮汐共存。\n"
            "- 禁忌：灯塔不能在月蚀时点亮。\n"
        ),
        "人物.md": (
            "# 人物设定\n\n"
            "## 人物\n\n"
            "### 顾宁\n"
            "- 类型：character\n"
            "- 别名：阿宁、顾队\n"
            "- 简介：灯塔守望者\n"
        ),
        "关系.md": (
            "# 关系与事实\n\n"
            "## 关系\n\n"
            "- 顾宁 --守护--> 灯塔\n\n"
            "## 事实\n\n"
            "### 灯塔位置\n"
            "- 主体：灯塔\n"
            "- 谓词：位于\n"
            "- 对象：雾港\n"
        ),
        "故事线.md": (
            "# 故事线\n\n"
            "## 故事线\n\n"
            "### 灯塔的秘密\n"
            "- 摘要：顾宁必须查明灯塔熄灭的原因。\n"
            "- 状态：open\n"
            "- 人物：顾宁\n"
        ),
    }
    for path, content in documents.items():
        response = post_note(
            client,
            f"/api/notes/{path}?project_id=alpha",
            json={"content": content},
        )
        assert response.status_code == 200

    payload = client.get("/api/story/rules?project_id=alpha").json()
    assert payload["summary"]["world"]["entry_count"] == 2
    assert payload["documents"]["entities"]["entries"][0]["aliases"] == ["阿宁", "顾队"]
    assert payload["documents"]["relations"]["relationships"][0]["relation_type"] == "守护"
    assert payload["documents"]["relations"]["facts"][0]["object_name"] == "雾港"
    assert payload["documents"]["threads"]["entries"][0]["title"] == "灯塔的秘密"

    other_project = client.get("/api/story/rules?project_id=beta")
    assert other_project.status_code == 200
    assert all(document["entry_count"] == 0 for document in other_project.json()["documents"].values())


def test_person_rule_parser_keeps_following_entries_after_a_level_two_person_heading(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200

    content = (
        "---\n"
        "story_role: entities\n"
        "format_version: 1\n"
        "---\n\n"
        "# 人物设定\n\n"
        "## 人物\n\n"
        "### 紫月\n"
        "- 类型：character\n"
        "- 状态：active\n\n"
        "## 顾宁\n"
        "- 类型：character\n"
        "- 别名：阿宁\n"
        "- 简介：灯塔守望者\n"
        "- 状态：active\n\n"
        "### 灵汐\n"
        "- 类型：character\n"
        "- 状态：active\n"
    )
    response = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": content},
    )

    assert response.status_code == 200
    sync = response.json()["story_sync"]
    assert sync["documents"]["entities"]["entry_count"] == 3
    assert [entry["name"] for entry in client.get("/api/story/rules?project_id=alpha").json()["documents"]["entities"]["entries"]] == [
        "紫月",
        "顾宁",
        "灵汐",
    ]
    assert sync["created"]["entities"] == 3


def test_story_rule_autosave_can_defer_structured_sync_until_explicit_commit(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200

    content = (
        "# 人物设定\n\n"
        "## 人物\n\n"
        "### 顾源\n"
        "- 类型：character\n"
        "- 状态：active\n"
    )
    deferred = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": content, "sync_story_rules": False},
    )

    assert deferred.status_code == 200
    assert deferred.json()["story_sync"]["status"] == "deferred"
    assert client.get("/api/story/entities?project_id=alpha&status=").json()["entities"] == []

    committed = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": content, "sync_story_rules": True},
    )
    assert committed.status_code == 200
    assert committed.json()["story_sync"]["created"]["entities"] == 1
    assert [
        entity["name"]
        for entity in client.get("/api/story/entities?project_id=alpha&status=").json()["entities"]
    ] == ["顾源"]


def test_editing_a_marked_entity_block_updates_the_original_instead_of_creating_transient_names(
    monkeypatch, tmp_path
):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200
    created = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "林夕"},
    )
    assert created.status_code == 200
    entity_id = created.json()["id"]
    original_content = client.get("/api/notes/人物.md?project_id=alpha").json()["content"]
    assert f"storyide:entity:{entity_id}" in original_content

    for name in ("gu", "顾yuan", "顾yuan'n", "顾yuan'yuan", "顾源"):
        edited_content = re.sub(
            r"^### .+$",
            f"### {name}",
            original_content,
            count=1,
            flags=re.MULTILINE,
        )
        response = post_note(client,
            "/api/notes/人物.md?project_id=alpha",
            json={"content": edited_content},
        )
        assert response.status_code == 200
        original_content = edited_content

    entities = client.get("/api/story/entities?project_id=alpha&status=").json()["entities"]
    assert [(entity["id"], entity["name"]) for entity in entities] == [(entity_id, "顾源")]


def test_copying_a_marked_entity_block_gets_a_stable_copy_identity(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200
    created = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "林夕"},
    )
    assert created.status_code == 200
    original_content = client.get("/api/notes/人物.md?project_id=alpha").json()["content"]
    marker_start = original_content.index("<!-- storyide:entity:")
    copied_block = original_content[marker_start:]

    copied_draft = copied_block.replace("### 林夕", "### 顾yuan", 1)
    first_copy = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": original_content + "\n" + copied_draft},
    )
    assert first_copy.status_code == 200
    copied_final = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={
            "content": original_content + "\n" + copied_draft.replace("### 顾yuan", "### 顾源", 1)
        },
    )
    assert copied_final.status_code == 200

    entities = client.get("/api/story/entities?project_id=alpha&status=").json()["entities"]
    assert sorted(entity["name"] for entity in entities) == ["林夕", "顾源"]
    assert len({entity["id"] for entity in entities}) == 2


def test_editing_all_story_rule_markdown_documents_reconciles_project_state(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    for project_id in ("alpha", "beta"):
        assert client.post(
            "/api/story/projects",
            json={"project_id": project_id, "name": f"故事 {project_id}"},
        ).status_code == 200

    people = (
        "---\n"
        "story_role: entities\n"
        "format_version: 1\n"
        "---\n\n"
        "# 人物设定\n\n"
        "## 人物\n\n"
        "### 顾宁\n"
        "- 类型：character\n"
        "- 别名：阿宁\n"
        "- 简介：灯塔守望者\n\n"
        "### 林澈\n"
        "- 类型：character\n"
        "- 简介：雾港测绘师\n"
    )
    first_people = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": people},
    )
    assert first_people.status_code == 200
    assert first_people.json()["story_sync"]["created"]["entities"] == 2

    world = (
        "# 世界设定\n\n"
        "## 规则\n\n"
        "- 时代：蒸汽与潮汐共存。\n"
        "- 灯塔：灯塔只能在月蚀前点亮（类型：place）。\n"
    )
    assert post_note(client,
        "/api/notes/世界.md?project_id=alpha",
        json={"content": world},
    ).status_code == 200

    relations = (
        "# 关系与事实\n\n"
        "## 关系\n\n"
        "### 顾宁与林澈\n"
        "- 主体：顾宁\n"
        "- 关系：friend\n"
        "- 对象：林澈\n"
        "- 状态：active\n\n"
        "## 事实\n\n"
        "### 顾宁的家乡\n"
        "- 主体：顾宁\n"
        "- 谓词：来自\n"
        "- 对象：雾港\n"
    )
    relation_save = post_note(client,
        "/api/notes/关系.md?project_id=alpha",
        json={"content": relations},
    )
    assert relation_save.status_code == 200
    assert relation_save.json()["story_sync"]["created"]["relationships"] == 1
    assert relation_save.json()["story_sync"]["created"]["facts"] == 1

    threads = (
        "# 故事线\n\n"
        "## 故事线\n\n"
        "### 灯塔的秘密\n"
        "- 摘要：顾宁和林澈必须查明灯塔熄灭的原因。\n"
        "- 状态：open\n"
        "- 人物：顾宁、林澈\n"
    )
    thread_save = post_note(client,
        "/api/notes/故事线.md?project_id=alpha",
        json={"content": threads},
    )
    assert thread_save.status_code == 200
    assert thread_save.json()["story_sync"]["created"]["threads"] == 1

    entities_response = client.get("/api/story/entities?project_id=alpha&status=")
    assert entities_response.status_code == 200
    entities = {entity["name"]: entity for entity in entities_response.json()["entities"]}
    assert entities["顾宁"]["aliases"] == ["阿宁"]
    assert entities["顾宁"]["summary"] == "灯塔守望者"
    assert entities["灯塔"]["kind"] == "place"
    assert entities["时代"]["kind"] == "world_rule"

    relationships = client.get("/api/story/relationships?project_id=alpha").json()["relationships"]
    assert len(relationships) == 1
    assert relationships[0]["relation_type"] == "friend"
    assert {relationships[0]["source_entity_id"], relationships[0]["target_entity_id"]} == {
        entities["顾宁"]["id"],
        entities["林澈"]["id"],
    }
    facts = client.get("/api/story/facts?project_id=alpha").json()["facts"]
    assert len(facts) == 1
    assert facts[0]["predicate"] == "来自"
    assert facts[0]["object_value"] == "雾港"
    threads_state = client.get("/api/story/threads?project_id=alpha").json()["threads"]
    assert len(threads_state) == 1
    assert threads_state[0]["summary"].startswith("顾宁和林澈")
    assert set(threads_state[0]["entity_ids"]) == {entities["顾宁"]["id"], entities["林澈"]["id"]}

    repeated = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": people},
    )
    assert repeated.status_code == 200
    assert repeated.json()["story_sync"]["created"]["entities"] == 0
    assert len(client.get("/api/story/entities?project_id=alpha&status=").json()["entities"]) == 4

    changed_people = people.replace("灯塔守望者", "灯塔守望者（已退休）").replace(
        "- 简介：雾港测绘师", "- 简介：雾港测绘师\n- 状态：archived"
    )
    changed = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": changed_people},
    )
    assert changed.status_code == 200
    assert changed.json()["story_sync"]["updated"]["entities"] == 2
    assert client.get("/api/story/entities?project_id=alpha&status=archived").json()["entities"][0]["name"] == "林澈"

    changed_thread = threads.replace("必须查明", "已经查明").replace("- 状态：open", "- 状态：resolved")
    changed_thread_response = post_note(client,
        "/api/notes/故事线.md?project_id=alpha",
        json={"content": changed_thread},
    )
    assert changed_thread_response.status_code == 200
    assert changed_thread_response.json()["story_sync"]["updated"]["threads"] == 1
    assert client.get("/api/story/threads?project_id=alpha").json()["threads"][0]["status"] == "resolved"

    blank = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={"content": ""},
    )
    assert blank.status_code == 200
    assert blank.json()["story_sync"]["changed"] is False
    assert len(client.get("/api/story/entities?project_id=alpha&status=").json()["entities"]) == 4

    invalid = post_note(client,
        "/api/notes/人物.md?project_id=alpha",
        json={
            "content": people.replace(
                "story_role: entities", "story_role: threads"
            ).replace("### 顾宁", "### 新角色")
        },
    )
    assert invalid.status_code == 200
    assert invalid.json()["story_sync"]["status"] == "invalid"
    assert all(
        entity["name"] != "新角色"
        for entity in client.get("/api/story/entities?project_id=alpha&status=").json()["entities"]
    )
    assert client.get("/api/story/entities?project_id=beta&status=").json()["entities"] == []
