from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.story_backup import BackupError, create_story_backup
from backend.story_state import StoryStateStore
from path_links import directory_link, linked_file, try_file_link


@pytest.mark.parametrize("entry", ["chapter", "folder", "agent", "session"])
def test_backup_refuses_links_and_local_secrets_before_replacing_archive(tmp_path, monkeypatch, entry):
    root = tmp_path / "book"
    root.mkdir()
    store = StoryStateStore(root, project_id="alpha")
    outside = tmp_path / "unrelated"
    outside.mkdir()
    private = outside / "private.md"
    private.write_text("different project", encoding="utf-8")
    if entry == "chapter":
        linked_file(root / "chapter.md", private)
    elif entry == "folder":
        directory_link(root / "volumes", outside)
    elif entry == "agent":
        agent = root / ".storyide" / "agent"
        agent.mkdir(parents=True, exist_ok=True)
        directory_link(agent / "workspace", outside)
    else:
        secret = root / "session-secret"
        secret.write_text("temporary-test-value", encoding="utf-8")
        monkeypatch.setenv("STORYIDE_SESSION_SECRET_FILE", str(secret))
    artifact = tmp_path / "previous.zip"
    artifact.write_bytes(b"previous")
    with pytest.raises(BackupError, match="link|secret|escapes"):
        create_story_backup(store, root, artifact)
    assert artifact.read_bytes() == b"previous"


def test_backup_routes_depend_on_the_project_backup_service():
    from backend.http.routers import story_workflows
    from backend.project_backup_service import create_project_backup, restore_project_backup

    source_path = Path(story_workflows.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]

    assert any(module.endswith("project_backup_service") for module in imports)
    assert not any(module.endswith("story_backup") for module in imports)
    assert callable(create_project_backup)
    assert callable(restore_project_backup)


def test_restore_route_refuses_a_symlinked_restore_parent(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "恢复边界"},
    )
    assert created.status_code == 200

    artifact = tmp_path / ".storyide" / "backups" / "alpha.zip"
    backup = client.post(
        "/api/story/backups?project_id=alpha",
        json={"path": str(artifact)},
    )
    assert backup.status_code == 200

    engine_root = tmp_path / ".storyide"
    restore_parent = engine_root / "restored-projects"
    outside = tmp_path.parent / f"{tmp_path.name}-outside-restore"
    outside.mkdir()
    directory_link(restore_parent, outside)

    restored = client.post(
        "/api/story/backups/restore?project_id=alpha",
        json={"path": str(artifact), "target_name": "copy"},
    )

    assert restored.status_code >= 400
    assert not (outside / "copy").exists()
    assert restore_parent.resolve() == outside.resolve()
    assert Path(backup.json()["path"]).is_file()


def test_list_backups_empty_sorted_skips_symlinks_and_flags_cross_project(monkeypatch, tmp_path):
    import os
    import time

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post("/api/story/projects", json={"project_id": "alpha", "name": "Alpha"}).status_code == 200
    assert client.post("/api/story/projects", json={"project_id": "beta", "name": "Beta"}).status_code == 200

    empty = client.get("/api/story/backups?project_id=alpha")
    assert empty.status_code == 200
    assert empty.json() == {"project_id": "alpha", "backups": []}

    backups_dir = tmp_path / ".storyide" / "backups"
    first = client.post("/api/story/backups?project_id=alpha", json={"path": str(backups_dir / "alpha-old.zip")})
    assert first.status_code == 200
    old_mtime = time.time() - 60
    os.utime(backups_dir / "alpha-old.zip", (old_mtime, old_mtime))

    other = client.post("/api/story/backups?project_id=beta", json={"path": str(backups_dir / "beta-one.zip")})
    assert other.status_code == 200
    mid_mtime = time.time() - 30
    os.utime(backups_dir / "beta-one.zip", (mid_mtime, mid_mtime))

    latest = client.post("/api/story/backups?project_id=alpha", json={"path": str(backups_dir / "alpha-new.zip")})
    assert latest.status_code == 200

    outside = tmp_path.parent / f"{tmp_path.name}-outside.zip"
    outside.write_bytes(b"fake")
    evil = backups_dir / "evil.zip"
    if not try_file_link(evil, outside):
        external = outside.with_suffix(".backups")
        external.mkdir()
        outside.rename(external / "outside.zip")
        directory_link(evil, external)

    listed = client.get("/api/story/backups?project_id=alpha")
    assert listed.status_code == 200
    rows = listed.json()["backups"]
    assert [row["filename"] for row in rows] == ["alpha-new.zip", "beta-one.zip", "alpha-old.zip"]
    assert rows[0]["project_match"] is True
    assert rows[1]["project_match"] is False
    assert rows[2]["project_match"] is True
    assert all(row["size_bytes"] > 0 and row["created_at"] for row in rows)


def test_default_backups_keep_previous_archives_even_across_projects(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with TestClient(main.app) as client:
        for project in ("alpha", "beta"):
            assert client.post("/api/story/projects", json={"project_id": project, "name": project}).is_success
        paths = []
        for project in ("alpha", "alpha", "beta"):
            result = client.post(f"/api/story/backups?project_id={project}", json={"path": None})
            assert result.status_code == 200, result.text
            paths.append(Path(result.json()["path"]))
        assert len(set(paths)) == 3
        assert all(path.is_file() for path in paths)
        assert paths[0].name.startswith("project-alpha-") and paths[2].name.startswith("project-beta-")
        rows = client.get("/api/story/backups?project_id=alpha").json()["backups"]
        assert {Path(row["path"]) for row in rows if row["project_match"]} == set(paths[:2])


def test_backup_of_missing_project_does_not_create_a_ghost(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with TestClient(main.app) as client:
        assert client.post("/api/story/projects", json={"project_id": "alpha", "name": "雾钟"}).is_success
        before = client.get("/api/story/projects").json()
        result = client.post("/api/story/backups?project_id=missing", json={"path": None})
        assert result.status_code in (400, 404), result.text
        assert client.get("/api/story/projects").json() == before
        assert not [path for path in (tmp_path / ".storyide" / "backups").glob("*.zip")
                    if not path.name.startswith("auto-")]


def test_an_explicit_backup_path_cannot_replace_another_projects_copy(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with TestClient(main.app) as client:
        for project in ("alpha", "beta"):
            assert client.post("/api/story/projects", json={"project_id": project, "name": project}).is_success
        target = {"path": "shared.zip"}
        result = client.post("/api/story/backups?project_id=alpha", json=target)
        assert result.is_success
        archive = Path(result.json()["path"])
        before = archive.read_bytes()
        other = client.post("/api/story/backups?project_id=beta", json=target)
        assert other.status_code in (400, 409), other.text
        assert archive.read_bytes() == before


def test_restored_copy_respects_the_author_name_and_preserves_original(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with TestClient(main.app) as client:
        original = {"project_id": "alpha", "name": "雾钟", "description": "江上的钟楼"}
        assert client.post("/api/story/projects", json=original).is_success
        archive = client.post("/api/story/backups?project_id=alpha", json={"path": "first.zip"})
        assert archive.is_success
        copy = client.post(
            "/api/story/backups/restore?project_id=alpha",
            json={"path": archive.json()["path"], "target_name": " 雾钟核对稿 "},
        )
        assert copy.status_code == 200, copy.text
        copy_id = copy.json()["restored_project_id"]
        assert copy_id != "alpha"
        assert copy.json()["name"] == "雾钟核对稿"
        projects = {row["id"]: row for row in client.get("/api/story/projects").json()["projects"]}
        assert projects[copy_id]["name"] == "雾钟核对稿"
        assert projects[copy_id]["description"] == projects["alpha"]["description"] == "江上的钟楼"
        assert projects["alpha"]["name"] == "雾钟"


def test_restore_deleted_project_backup_from_another_project_registers_readable_project(monkeypatch, tmp_path):
    from backend.story_state import StoryStateStore

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post("/api/story/projects", json={"project_id": "alpha", "name": "原书甲"}).status_code == 200
    assert client.post("/api/story/projects", json={"project_id": "beta", "name": "书乙"}).status_code == 200

    note_res = client.post(
        "/api/notes/ch1.md?project_id=alpha",
        json={"content": "# 第一章\n原书甲正文", "if_absent": True, "operation_id": "op-a1"},
    )
    assert note_res.status_code == 200
    alpha_store = StoryStateStore(tmp_path, project_id="alpha")
    alpha_store.create_entity(kind="character", name="主角甲", summary="原书甲主角")

    backups_dir = tmp_path / ".storyide" / "backups"
    backup_path = backups_dir / "alpha-save.zip"
    backup = client.post("/api/story/backups?project_id=alpha", json={"path": str(backup_path)})
    assert backup.status_code == 200

    deleted = client.request(
        "DELETE",
        "/api/story/projects/alpha",
        json={"confirm": True},
    )
    assert deleted.status_code == 200

    restored = client.post(
        "/api/story/backups/restore?project_id=beta",
        json={"path": str(backup_path), "target_name": "alpha-recovered"},
    )
    assert restored.status_code == 200, restored.text
    payload = restored.json()
    new_id = payload["restored_project_id"]
    assert new_id
    assert payload["name"]
    assert payload["path"]

    catalog = client.get("/api/story/projects")
    assert catalog.status_code == 200
    ids = {row["id"] for row in catalog.json()["projects"]}
    assert new_id in ids

    notes = client.get(f"/api/notes?project_id={new_id}")
    assert notes.status_code == 200
    assert any(row["path"] == "ch1.md" for row in notes.json()["notes"])

    entities = client.get(f"/api/story/entities?project_id={new_id}")
    assert entities.status_code == 200
    assert any(row["name"] == "主角甲" for row in entities.json()["entities"])


def test_backup_download_and_import_routes(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    assert client.post("/api/story/projects", json={"project_id": "alpha", "name": "导出书"}).status_code == 200
    assert client.post(
        "/api/notes/c1.md?project_id=alpha",
        json={"content": "导入测试正文", "if_absent": True, "operation_id": "op-imp-1"},
    ).status_code == 200

    backups_dir = tmp_path / ".storyide" / "backups"
    backup_path = backups_dir / "alpha-export.zip"
    assert client.post("/api/story/backups?project_id=alpha", json={"path": str(backup_path)}).status_code == 200

    bad = client.get("/api/projects/backups/download?filename=../secret.zip&project_id=alpha")
    assert bad.status_code >= 400

    dl = client.get("/api/projects/backups/download?filename=alpha-export.zip&project_id=alpha")
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"

    imported = client.post(
        "/api/projects/backups/import?project_id=alpha",
        files={"file": ("external-alpha.zip", dl.content, "application/zip")},
        data={"target_name": "imported-book"},
    )
    assert imported.status_code == 200, imported.text
    new_id = imported.json()["restored_project_id"]
    notes = client.get(f"/api/notes?project_id={new_id}")
    assert notes.status_code == 200
    assert any(row["path"] == "c1.md" for row in notes.json()["notes"])

    unnamed = client.post(
        "/api/projects/backups/import?project_id=alpha",
        files={"file": ("auto-external.zip", dl.content, "application/zip")},
    )
    assert unnamed.is_success
    assert unnamed.json()["name"] == StoryStateStore(tmp_path, project_id="alpha").get_project()["name"]
    # Automatic retention must never claim a ZIP the author uploaded.
    assert not (backups_dir / "auto-external.zip").exists()
    assert imported.json()["name"] == "imported-book"
