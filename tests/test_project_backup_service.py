from __future__ import annotations

import ast
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main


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
    restore_parent.symlink_to(outside, target_is_directory=True)

    restored = client.post(
        "/api/story/backups/restore?project_id=alpha",
        json={"path": str(artifact), "target_name": "copy"},
    )

    assert restored.status_code >= 400
    assert not (outside / "copy").exists()
    assert restore_parent.is_symlink()
    assert Path(backup.json()["path"]).is_file()
