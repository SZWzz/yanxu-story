"""Tests for project-scoped /api/archive ZIP downloads."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main
from path_links import directory_link


def _setup_client(monkeypatch, tmp_path: Path) -> tuple[TestClient, Path]:
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    for pid, name in (("arch-a", "归档甲"), ("arch-b", "归档乙")):
        res = client.post("/api/story/projects", json={"project_id": pid, "name": name})
        assert res.status_code in (200, 201), res.text
    return client, vault


def test_archive_is_strictly_scoped_by_project_id(monkeypatch, tmp_path: Path) -> None:
    client, vault = _setup_client(monkeypatch, tmp_path)
    (vault / "global-only.md").write_text("# Global", encoding="utf-8")

    notes_a = Path(main.get_project_notes_dir("arch-a", create=True))
    notes_b = Path(main.get_project_notes_dir("arch-b", create=True))
    (notes_a / "chapters").mkdir(parents=True, exist_ok=True)
    (notes_a / "chapters" / "a1.md").write_text("alpha prose", encoding="utf-8")
    (notes_b / "chapters").mkdir(parents=True, exist_ok=True)
    (notes_b / "chapters" / "b1.md").write_text("beta prose", encoding="utf-8")

    res_a = client.get("/api/archive", params={"project_id": "arch-a"})
    assert res_a.status_code == 200, res_a.text
    with zipfile.ZipFile(io.BytesIO(res_a.content)) as zf:
        names_a = sorted(zf.namelist())
    assert "chapters/a1.md" in names_a
    assert "chapters/b1.md" not in names_a
    assert "global-only.md" not in names_a

    res_b = client.get("/api/archive", params={"project_id": "arch-b"})
    assert res_b.status_code == 200, res_b.text
    with zipfile.ZipFile(io.BytesIO(res_b.content)) as zf:
        names_b = sorted(zf.namelist())
    assert "chapters/b1.md" in names_b
    assert "chapters/a1.md" not in names_b
    assert "global-only.md" not in names_b


def test_archive_walk_and_selected_folder_ignore_directory_redirects(tmp_path: Path):
    from backend.vault_paths import collect_folder_files, resolve_vault_folder

    root = tmp_path / "book"
    chapter = root / "稿件" / "卷一"
    chapter.mkdir(parents=True)
    (chapter / "正文.md").write_text("渡口", encoding="utf-8")
    directory_link(root / "快捷方式", root / "稿件")
    files, size = collect_folder_files(str(root), root)
    assert [entry for _, entry in files] == ["稿件/卷一/正文.md"]
    assert size == len("渡口".encode("utf-8"))
    assert resolve_vault_folder(str(root), "快捷方式") is None
    assert resolve_vault_folder(str(root), "快捷方式/卷一") is None
