from fastapi.testclient import TestClient

from backend import main


def test_chapter_reuses_current_note_document_and_tracks_revisions(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    pov = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "顾宁"},
    ).json()
    created = client.post(
        "/api/story/chapters",
        json={
            "note_path": "chapters/opening",
            "title": "第一章：灯塔",
            "content": "顾宁走进灯塔。",
            "status": "drafting",
            "pov_entity_id": pov["id"],
            "participant_entity_ids": [pov["id"]],
            "contract": {"required": ["灯塔"]},
        },
    )

    assert created.status_code == 200
    chapter = created.json()
    assert chapter["note_path"] == "chapters/opening.md"
    assert chapter["title"] == "第一章：灯塔"
    assert chapter["status"] == "drafting"
    assert chapter["content"] == "顾宁走进灯塔。"
    assert chapter["pov_entity_id"] == pov["id"]
    first_revision = chapter["current_revision_id"]

    note = client.get("/api/notes/chapters%2Fopening.md")
    assert note.status_code == 200
    assert "顾宁走进灯塔" in note.json()["content"]

    updated = client.patch(
        f"/api/story/chapters/{chapter['id']}",
        json={
            "content": "顾宁走进灯塔，听见海风。",
            "expected_revision_id": first_revision,
            "status": "review",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["content"] == "顾宁走进灯塔，听见海风。"
    assert updated.json()["status"] == "review"
    assert updated.json()["current_revision_id"] != first_revision

    stale = client.patch(
        f"/api/story/chapters/{chapter['id']}",
        json={
            "content": "旧表单不应覆盖新正文。",
            "expected_revision_id": first_revision,
        },
    )
    assert stale.status_code == 400
    assert "revision conflict" in stale.json()["detail"]
    assert client.get("/api/notes/chapters%2Fopening.md").json()["content"] == "顾宁走进灯塔，听见海风。"

    revisions = client.get(f"/api/story/chapters/{chapter['id']}/revisions")
    assert revisions.status_code == 200
    assert len(revisions.json()["revisions"]) == 2


def test_chapters_are_project_scoped_while_using_existing_note_roots(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha"},
    ).status_code == 200
    created = client.post(
        "/api/story/chapters?project_id=alpha",
        json={"note_path": "chapters/opening.md", "content": "Alpha 正文"},
    )
    assert created.status_code == 200
    chapter_id = created.json()["id"]

    assert client.get("/api/story/chapters?project_id=default").json()["chapters"] == []
    alpha_chapters = client.get("/api/story/chapters?project_id=alpha").json()["chapters"]
    assert [item["id"] for item in alpha_chapters] == [chapter_id]
    assert client.get(f"/api/story/chapters/{chapter_id}?project_id=default").status_code == 404
    assert client.get(
        "/api/notes/chapters%2Fopening.md?project_id=alpha"
    ).json()["content"] == "Alpha 正文"
