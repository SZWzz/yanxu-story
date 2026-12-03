"""P1-6：自动备份的保留策略（只清 `auto-*`、永不删最新、坏 zip 不碰）。

2026-12-02 盘点：自动备份只补不删，`data/.storyide/backups` 已 1.1GB；
每天启动约 +157MB。这里把"长到多大、留几份"变成可判定的行为，而不是运维口头约定。
"""

from __future__ import annotations

import os
import time
import zipfile
from pathlib import Path

import pytest

from backend.story_backup import backup_directory, prune_story_backups
from backend.story_state import StoryStateStore


@pytest.fixture()
def vault(tmp_path):
    notes = tmp_path / "vault"
    notes.mkdir()
    store = StoryStateStore(notes, project_id="alpha")
    directory = backup_directory(store, notes)
    directory.mkdir(parents=True)
    return store, notes, directory


def _zip(path: Path, payload: bytes = b"x" * 64) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", "{}")
        archive.writestr("data.txt", payload)
    return path


def _age(paths, start: float = 1_700_000_000.0) -> None:
    for offset, path in enumerate(paths):
        os.utime(path, (start + offset, start + offset))


def test_keeps_only_the_newest_auto_backups(vault) -> None:
    store, notes, directory = vault
    files = [_zip(directory / f"auto-{index}.zip") for index in range(5)]
    _age(files)  # auto-0 最旧 … auto-4 最新

    result = prune_story_backups(store, notes, keep=2, max_total_bytes=10**9)

    assert sorted(path.name for path in directory.glob("auto-*.zip")) == ["auto-3.zip", "auto-4.zip"]
    assert sorted(result["removed"]) == ["auto-0.zip", "auto-1.zip", "auto-2.zip"]
    assert result["kept"] == 2


def test_total_size_cap_removes_oldest_but_never_the_newest(vault) -> None:
    store, notes, directory = vault
    files = [_zip(directory / f"auto-{index}.zip") for index in range(4)]
    _age(files)
    one = (directory / "auto-0.zip").stat().st_size

    result = prune_story_backups(store, notes, keep=10, max_total_bytes=one * 2)

    remaining = sorted(path.name for path in directory.glob("auto-*.zip"))
    assert "auto-3.zip" in remaining, "最新一份永远不许删"
    assert len(remaining) <= 2
    assert result["total_bytes"] <= one * 2


def test_manual_backups_and_other_files_are_never_touched(vault) -> None:
    store, notes, directory = vault
    auto = _zip(directory / "auto-1.zip")
    manual = _zip(directory / "pre-audit-fixes-20261128.zip")
    notes_file = directory / "README.txt"
    notes_file.write_text("作者留的说明", encoding="utf-8")
    _age([auto, manual, notes_file])

    prune_story_backups(store, notes, keep=1, max_total_bytes=0)

    assert auto.is_file(), "唯一一份 auto 是最新，不许删"
    assert manual.is_file()
    assert notes_file.is_file()


def test_a_corrupt_zip_is_reported_and_left_alone(vault) -> None:
    store, notes, directory = vault
    good = _zip(directory / "auto-good.zip")
    bad = directory / "auto-bad.zip"
    bad.write_bytes(b"not a zip at all")
    older = _zip(directory / "auto-older.zip")
    _age([bad, older, good])

    result = prune_story_backups(store, notes, keep=1, max_total_bytes=10**9)

    assert bad.is_file(), "坏 zip 删掉就再也查不出它为什么坏了"
    assert "auto-bad.zip" in result["skipped"]
    assert "auto-older.zip" in result["removed"]
    assert good.is_file()


def test_an_empty_backup_directory_is_a_noop(vault) -> None:
    store, notes, _directory = vault
    result = prune_story_backups(store, notes)
    assert result["removed"] == [] and result["kept"] == 0


def test_a_fresh_backup_prunes_after_it_succeeds(vault, monkeypatch) -> None:
    """顺序不能反：先备份成功，再清旧份；清旧份不该把"备份成功"降级成失败。"""

    from backend import story_backup

    store, notes, _directory = vault
    calls: list[str] = []
    monkeypatch.setattr(
        story_backup, "prune_story_backups", lambda *args, **kwargs: calls.append("prune")
    )

    created = story_backup.ensure_fresh_backup(store, notes)

    assert created is True
    assert calls == ["prune"]
