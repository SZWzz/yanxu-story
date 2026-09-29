from __future__ import annotations

import os
from pathlib import Path


def test_archive_temp_lifecycle_has_one_service_owner():
    import ast

    from backend.archive_service import sweep_stale_archives
    from backend.http.routers import exports

    source_path = Path(exports.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imports = [node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]

    assert any(module.endswith("archive_service") for module in imports)
    assert callable(sweep_stale_archives)


def test_archive_temp_sweep_removes_expired_files_and_keeps_recent_downloads(tmp_path):
    from backend.archive_service import (
        ARCHIVE_TEMP_PREFIX,
        LEGACY_ARCHIVE_TEMP_PREFIX,
        sweep_stale_archives,
    )

    now = 1_800_000_000.0
    stale = tmp_path / f"{ARCHIVE_TEMP_PREFIX}stale.zip"
    legacy_stale = tmp_path / f"{LEGACY_ARCHIVE_TEMP_PREFIX}stale.zip"
    recent = tmp_path / f"{ARCHIVE_TEMP_PREFIX}recent.zip"
    for path in (stale, legacy_stale, recent):
        path.write_bytes(b"archive")
    os.utime(stale, (now - 3601, now - 3601))
    os.utime(legacy_stale, (now - 3601, now - 3601))
    os.utime(recent, (now - 3599, now - 3599))

    sweep_stale_archives(temp_directory=tmp_path, current_time=now)

    assert not stale.exists()
    assert not legacy_stale.exists()
    assert recent.exists()


def test_archive_temp_sweep_keeps_an_old_file_owned_by_a_live_process(tmp_path):
    import os

    from backend.archive_service import ARCHIVE_TEMP_PREFIX, sweep_stale_archives

    now = 1_800_000_000.0
    active_but_old = tmp_path / f"{ARCHIVE_TEMP_PREFIX}{os.getpid()}-slow.zip"
    active_but_old.write_bytes(b"active download")
    os.utime(active_but_old, (now - 7200, now - 7200))

    sweep_stale_archives(temp_directory=tmp_path, current_time=now)

    assert active_but_old.exists()


def test_archive_temp_sweep_removes_an_old_file_after_its_owner_exits(monkeypatch, tmp_path):
    from backend import archive_service

    now = 1_800_000_000.0
    abandoned = tmp_path / f"{archive_service.ARCHIVE_TEMP_PREFIX}12345-abandoned.zip"
    abandoned.write_bytes(b"abandoned download")
    os.utime(abandoned, (now - 7200, now - 7200))
    monkeypatch.setattr(archive_service, "_process_is_running", lambda _pid: False)

    archive_service.sweep_stale_archives(temp_directory=tmp_path, current_time=now)

    assert not abandoned.exists()


def test_archive_download_removes_its_temp_file_after_the_response(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import main
    from backend import archive_service

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "chapter.md").write_text("正文", encoding="utf-8")
    temp_root = tmp_path / "temporary"
    temp_root.mkdir()
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setattr(archive_service.tempfile, "gettempdir", lambda: str(temp_root))

    with TestClient(main.app) as client:
        response = client.get("/api/archive")

    assert response.status_code == 200
    assert response.content.startswith(b"PK")
    assert list(temp_root.glob("storyide-archive-*.zip")) == []
