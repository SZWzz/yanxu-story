"""Creation guidance is an author-controlled, project/session scoped projection."""
from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.story_state import StoryStateStore


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with TestClient(main.app) as client:
        client.post("/api/story/projects", json={"project_id": "alpha", "name": "新作品"}).raise_for_status()
        session = client.post("/api/agent/sessions?project_id=alpha", json={"title": "构思"}).json()["id"]
        yield client, tmp_path, session


def guide(client, session=None, project="alpha"):
    return client.get(f"/api/story/projects/{project}/creation-guide", params={"session_id": session} if session else {})


def action(client, session, version, name, operation, **extra):
    return client.post("/api/story/projects/alpha/creation-guide/actions", json={
        "session_id": session, "action": name, "expected_version": version, "operation_id": operation, **extra,
    })


def test_read_is_bounded_and_never_creates_guide_or_story_content(env):
    client, root, session = env
    store = StoryStateStore(root, project_id="alpha")
    before = store.list_entities()
    response = guide(client, session)
    assert response.status_code == 200
    value = response.json()
    assert value["project_id"] == "alpha"
    assert value["eligible"] is True
    assert value["phase"] == "exploring"
    assert value["control"]["status"] == "idle"
    assert value["control"]["version"] == 0
    assert len(response.content) < 8192
    assert guide(client, session).json() == value
    with store._connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM story_creation_guides").fetchone()[0] == 0
    assert store.list_entities() == before
    assert client.get("/api/agent/sessions?project_id=alpha").json()["sessions"][0]["id"] == session


def test_unregistered_nested_manuscript_is_unknown_not_new(env):
    client, root, session = env
    notes = root / ".storyide/projects/alpha/notes"
    (notes / "旧稿/第一卷").mkdir(parents=True)
    (notes / "旧稿/第一卷/1.md").write_text("旧稿不能被当成空作品", encoding="utf-8")
    result = guide(client, session).json()
    assert result["eligible"] is False
    assert result["facts"]["manuscript"] == "unknown"
    assert result["phase"] == "existing_work"


def test_planned_chapter_and_material_are_not_empty(env):
    client, root, session = env
    store = StoryStateStore(root, project_id="alpha")
    store.create_chapter(note_path="1.md", title="只有计划的章节")
    assert guide(client, session).json()["facts"]["manuscript"] == "present"
    client.post("/api/story/entities?project_id=alpha", json={"kind": "character", "name": "已有人物"}).raise_for_status()
    assert guide(client, session).json()["facts"]["materials"] is True
    assert guide(client, session).json()["eligible"] is False


def test_control_is_cas_idempotent_and_survives_reload_without_writing_story(env):
    client, root, session = env
    first = action(client, session, 0, "start", "start-one")
    assert first.status_code == 200
    assert first.json()["control"]["version"] == 1
    assert first.json()["control"]["status"] == "active"
    assert action(client, session, 0, "start", "start-one").json() == first.json()
    assert action(client, session, 0, "dismiss", "start-one").status_code == 409
    assert action(client, session, 0, "pause", "old-version").status_code == 409
    paused = action(client, session, 1, "pause", "pause-one")
    assert paused.json()["control"]["status"] == "paused"
    assert guide(client, session).json()["control"]["status"] == "paused"
    assert action(client, session, 2, "resume", "resume-one").json()["control"]["status"] == "active"
    with StoryStateStore(root, project_id="alpha")._connect() as connection:
        for table in ("entities", "chapters", "story_commits", "story_blueprint_drafts", "story_blueprint_revisions"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id = 'alpha'").fetchone()[0] == 0


def test_foreign_session_unknown_project_and_forged_state_are_refused(env):
    client, root, session = env
    client.post("/api/story/projects", json={"project_id": "beta", "name": "其他作品"}).raise_for_status()
    other = client.post("/api/agent/sessions?project_id=beta", json={"title": "私有构思"}).json()["id"]
    # 这是「会话属于别的项目」，不是「项目不存在」—— 语义不同，仍是 400。
    assert guide(client, other).status_code == 400
    assert action(client, other, 0, "start", "foreign").status_code == 400
    # 这一条才是「项目不存在」—— 404。
    assert guide(client, session, project="missing").status_code == 404
    assert action(client, session, 0, "adopt", "forged").status_code == 400
    assert action(client, session, 0, "start", "forged-phase", phase="ready_to_write").status_code == 400
    assert action(client, session, True, "start", "boolean-version").status_code == 400
    assert guide(client).json()["control"] is None


def test_deletion_recreation_and_backup_counted_tables(env):
    client, root, session = env
    first = action(client, session, 0, "start", "one").json()
    from backend.story_backup import counted_table_names
    assert {"story_creation_guides", "story_creation_guide_operations"} <= set(counted_table_names())
    deleted = client.request("DELETE", "/api/story/projects/alpha", json={"confirm": True})
    assert deleted.status_code == 200
    client.post("/api/story/projects", json={"project_id": "alpha", "name": "另一本"}).raise_for_status()
    new_session = client.post("/api/agent/sessions?project_id=alpha", json={"title": "新构思"}).json()["id"]
    new = guide(client, new_session).json()
    assert new["instance"] != first["instance"]
    assert new["control"]["version"] == 0
    assert new["control"]["status"] == "idle"
    with sqlite3.connect(root / ".storyide/story.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM story_creation_guides WHERE project_id='alpha'").fetchone()[0] == 0


def test_blueprint_proposal_is_session_scoped_and_adoption_is_real(env):
    client, root, session = env
    store = StoryStateStore(root, project_id="alpha")
    service = store.blueprint_service()
    content = service.current("book")["content"]
    content.update(premise="旧物里的最后一句话", synopsis="修补师卷入失忆的秘密")
    proposal = service.stage_proposal(
        target_snapshot=service.current("book")["target_ref"], content=content,
        source={"kind": "agent_tool_call", "id": "call-one", "hash": "h", "session_id": session}, operation_id="proposal-one",
    )["proposal"]
    shown = guide(client, session).json()
    assert shown["phase"] == "blueprint_review"
    assert shown["blueprint"]["draft_id"] == proposal["id"]
    second = client.post("/api/agent/sessions?project_id=alpha", json={"title": "别的对话"}).json()["id"]
    assert guide(client, second).json()["blueprint"]["draft_id"] is None
    adopted = service.adopt(draft_id=proposal["id"], expected_draft_revision=proposal["revision"],
                            expected_current_hash=service.current("book")["content_hash"],
                            expected_adopted_revision_id=None, operation_id="adopt-one")
    assert guide(client, session).json()["phase"] == "materials_discussion"
    assert guide(client, session).json()["blueprint"]["adopted_revision_id"] == adopted["revision_id"]
    assert store.list_entities() == []


def test_future_control_schema_does_not_resume_or_succeed(env):
    client, root, session = env
    action(client, session, 0, "start", "one").raise_for_status()
    with StoryStateStore(root, project_id="alpha")._connect() as connection:
        connection.execute("UPDATE story_creation_guides SET schema_version = 999 WHERE project_id = 'alpha'")
    result = guide(client, session)
    assert result.status_code == 409
    assert action(client, session, 1, "resume", "future").status_code == 409


def test_creation_freshness_is_not_reset_by_clearing_content_or_legacy_upgrade(env):
    client, root, session = env
    store = StoryStateStore(root, project_id="alpha")
    client.post("/api/story/entities?project_id=alpha", json={"kind": "character", "name": "曾经的人物"}).raise_for_status()
    with store._connect() as connection:
        connection.execute("DELETE FROM entities WHERE project_id='alpha'")
        connection.execute("DELETE FROM story_commits WHERE project_id='alpha'")
    assert guide(client, session).json()["eligible"] is False
    with store._connect() as connection:
        connection.execute("INSERT INTO projects (id,name,created_at,updated_at) VALUES ('old','旧作品','','')")
    assert guide(client, project="old").json()["eligible"] is False


def test_source_change_and_skip_are_controls_not_automatic_material_writes(env):
    client, root, session = env
    store = StoryStateStore(root, project_id="alpha")
    service = store.blueprint_service()
    content = service.current("book")["content"] | {"premise": "初始方向"}
    first = service.stage_proposal(target_snapshot=service.current("book")["target_ref"], content=content,
                                   source={"session_id": session}, operation_id="proposal1")["proposal"]
    rev1 = service.adopt(draft_id=first["id"], expected_draft_revision=first["revision"],
                         expected_current_hash=service.current("book")["content_hash"],
                         expected_adopted_revision_id=None, operation_id="adopt1")["revision_id"]
    action(client, session, 0, "start", "start").raise_for_status()
    action(client, session, 1, "use_current_blueprint", "source1", book_revision_id=rev1).raise_for_status()
    second = service.stage_proposal(target_snapshot=service.current("book")["target_ref"], content=content | {"premise": "改变方向"},
                                    source={"session_id": session}, operation_id="proposal2")["proposal"]
    rev2 = service.adopt(draft_id=second["id"], expected_draft_revision=second["revision"],
                         expected_current_hash=service.current("book")["content_hash"],
                         expected_adopted_revision_id=rev1, operation_id="adopt2")["revision_id"]
    assert guide(client, session).json()["blueprint"]["source_changed"] is True
    assert action(client, session, 2, "use_current_blueprint", "stale", book_revision_id=rev1).status_code == 409
    action(client, session, 2, "skip_materials", "skip", book_revision_id=rev2).raise_for_status()
    assert guide(client, session).json()["phase"] == "chapter_planning"
    assert store.list_entities() == []


def test_backup_restore_preserves_controls_and_replayed_receipts(env, tmp_path):
    from backend.story_backup import create_story_backup, restore_story_backup
    from backend.story_creation_guidance import read_creation_guide, creation_guide_action
    client, root, session = env
    start = {"session_id": session, "action": "start", "expected_version": 0, "operation_id": "start"}
    action(client, session, 0, "start", "start").raise_for_status()
    action(client, session, 1, "pause", "pause").raise_for_status()
    store = StoryStateStore(root, project_id="alpha")
    notes = root / ".storyide/projects/alpha/notes"
    archive = create_story_backup(store, notes, root.parent / f"{root.name}-guide.zip")
    restored = root.parent / f"{root.name}-restored"
    restore_story_backup(archive, restored, project_id="alpha")
    new_store = StoryStateStore(restored, project_id="alpha")
    read = read_creation_guide(new_store, restored, session)
    assert read["control"]["status"] == "paused"
    assert read["control"]["version"] == 2
    receipt = creation_guide_action(new_store, restored, start)
    assert receipt["project_id"] == "alpha"
    assert read_creation_guide(new_store, restored, session)["control"]["version"] == 2


def test_unknown_control_result_can_be_verified_without_reposting(env):
    client, root, session = env
    action(client, session, 0, "start", "stable-one").raise_for_status()
    path = "/api/story/projects/alpha/creation-guide/operations/stable-one"
    result = client.get(path, params={"session_id": session})
    assert result.status_code == 200
    assert result.json()["status"] == "applied"
    assert result.json()["receipt"]["control"]["version"] == 1
    assert client.get(path.replace("stable-one", "missing"), params={"session_id": session}).json()["status"] == "absent"
    second = client.post("/api/agent/sessions?project_id=alpha", json={"title": "其他对话"}).json()["id"]
    assert client.get(path, params={"session_id": second}).json()["status"] == "absent"


def test_selected_chapter_proposal_and_adoption_do_not_complete_prose(env):
    client, root, session = env
    store = StoryStateStore(root, project_id="alpha")
    service = store.blueprint_service()
    action(client, session, 0, "start", "start").raise_for_status()
    book = service.stage_proposal(target_snapshot=service.current("book")["target_ref"],
        content=service.current("book")["content"] | {"premise": "故事前提"}, source={"session_id": session}, operation_id="book")["proposal"]
    service.adopt(draft_id=book["id"], expected_draft_revision=book["revision"],
        expected_current_hash=service.current("book")["content_hash"], expected_adopted_revision_id=None, operation_id="adopt-book")
    action(client, session, 1, "skip_materials", "skip", book_revision_id=service.current("book")["adopted_revision_id"]).raise_for_status()
    chapter = store.create_chapter(note_path="first.md", title="第一章")
    action(client, session, 2, "select_chapter", "target", chapter_id=chapter["id"]).raise_for_status()
    scope = "chapter:" + chapter["id"]
    proposal = service.stage_proposal(target_snapshot=service.current(scope)["target_ref"],
        content=service.current(scope)["content"] | {"purpose": "收到第一件委托"},
        source={"session_id": session}, operation_id="chapter-draft")["proposal"]
    assert guide(client, session).json()["chapter"]["draft_id"] == proposal["id"]
    assert guide(client, session).json()["phase"] == "chapter_planning"
    service.adopt(draft_id=proposal["id"], expected_draft_revision=proposal["revision"],
        expected_current_hash=service.current(scope)["content_hash"], expected_adopted_revision_id=None, operation_id="adopt-chapter")
    assert guide(client, session).json()["phase"] == "ready_to_write"
    assert store.get_chapter(chapter["id"])["status"] != "completed"


def test_target_chapter_cannot_cross_project_or_be_replaced_after_archive(env):
    client, root, session = env
    action(client, session, 0, "start", "start").raise_for_status()
    other = StoryStateStore(root, project_id="beta")
    other.create_project(project_id="beta", name="其他作品")
    foreign = other.create_chapter(note_path="foreign.md", title="其他章节")
    assert action(client, session, 1, "select_chapter", "foreign-target", chapter_id=foreign["id"]).status_code == 400
    own = StoryStateStore(root, project_id="alpha").create_chapter(note_path="own.md", title="本章")
    action(client, session, 1, "select_chapter", "own-target", chapter_id=own["id"]).raise_for_status()
    with StoryStateStore(root, project_id="alpha")._connect() as connection:
        connection.execute("UPDATE chapters SET status='archived' WHERE id=?", (own["id"],))
    assert guide(client, session).json()["chapter"] is None
    assert guide(client, session).json()["control"]["target_chapter_id"] == own["id"]


def test_first_commit_does_not_report_guidance_freshness_as_a_story_change(env):
    _, root, _ = env
    store = StoryStateStore(root, project_id='alpha')
    commit = store.create_commit(message='保存空作品状态')
    assert store.diff_commit(commit['id'])['project_changed'] is False
    assert 'creation_guide_fresh' not in store.get_commit(commit['id'])['snapshot']['project']


def test_commit_comparison_ignores_a_guidance_flag_in_an_earlier_snapshot(env):
    _, root, _ = env
    store = StoryStateStore(root, project_id='alpha')
    commit = store.create_commit(message='早期快照')
    with store._connect() as connection:
        snapshot = json.loads(connection.execute('SELECT snapshot_json FROM story_commits WHERE id=?', (commit['id'],)).fetchone()[0])
        snapshot['project']['creation_guide_fresh'] = 1
        connection.execute('UPDATE story_commits SET snapshot_json=? WHERE id=?', (json.dumps(snapshot), commit['id']))
    assert store.diff_commit(commit['id'])['project_changed'] is False
