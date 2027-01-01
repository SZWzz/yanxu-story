from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from backend.schema_versions import STORY_SCHEMA_VERSION
from backend.story_state import StoryStateError, StoryStateStore


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _future_schema_vault(root: Path, *, agent: bool = False) -> Path:
    state_dir = root / ".storyide"
    state_dir.mkdir(parents=True)
    database = state_dir / "story.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.executemany(
            "INSERT INTO schema_meta(key, value) VALUES (?, ?)",
            (("schema_name", "storyide-story-state"), ("schema_version", "2" if agent else "999")),
        )
        if agent:
            connection.execute(
                "CREATE TABLE agent_v2_schema_meta (id INTEGER PRIMARY KEY, schema_version INTEGER NOT NULL)"
            )
            connection.execute("INSERT INTO agent_v2_schema_meta VALUES (1, 999)")
    return database


@pytest.mark.parametrize("agent", [False, True])
def test_future_schema_is_rejected_before_any_database_write(tmp_path: Path, agent: bool):
    database = _future_schema_vault(tmp_path / "未来库", agent=agent)
    before = _sha256(database)

    with pytest.raises(StoryStateError, match="unsupported"):
        StoryStateStore(database.parent.parent, project_id="default")

    assert _sha256(database) == before
    with sqlite3.connect(database) as connection:
        tables = {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert tables == {"schema_meta", *(["agent_v2_schema_meta"] if agent else [])}


def test_read_only_diagnosis_and_preflight_preserve_source_hash(tmp_path: Path, monkeypatch):
    from backend import upgrade

    root = tmp_path / "作者 vault"
    store = StoryStateStore(root, project_id="alpha")
    store.create_entity(kind="character", name="林舟")
    database = root / ".storyide" / "story.sqlite3"
    before = _sha256(database)

    store_class = upgrade.StoryStateStore

    class NoStore:
        _validate_project_id = staticmethod(store_class._validate_project_id)

        def __init__(self, *_args, **_kwargs):
            raise AssertionError("diagnose opened a Store")

    monkeypatch.setattr(upgrade, "StoryStateStore", NoStore)
    diagnosed = upgrade.diagnose_database(root, project_id="alpha")
    assert diagnosed["status"] == "supported"
    assert _sha256(database) == before

    monkeypatch.undo()
    report = upgrade.preflight_upgrade(root, project_id="alpha")
    assert report["status"] in {"up_to_date", "upgrade_required"}
    assert report["source_sha256_before"] == report["source_sha256_after"] == before
    assert _sha256(database) == before


def test_upgrade_writes_recoverable_backup_and_migrated_copy_without_touching_source(tmp_path: Path):
    from backend.upgrade import upgrade_vault

    source = tmp_path / "来源 vault"
    StoryStateStore(source, project_id="alpha").create_entity(kind="character", name="示例人物")
    database = source / ".storyide" / "story.sqlite3"
    before = _sha256(database)
    target = tmp_path / "升级后 vault"
    backup = tmp_path / "升级前.sqlite3"

    result = upgrade_vault(source, target, backup, project_id="alpha")

    assert result["status"] == "upgraded_copy"
    assert target.is_dir()
    assert (target / ".storyide" / "story.sqlite3").is_file()
    assert backup.is_file()
    assert _sha256(database) == before
    with sqlite3.connect(backup) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        row = connection.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()
        # 备份是**迁移前**那一份：它的版本不可能超过现役目标版本。
        assert row and int(row[0]) <= STORY_SCHEMA_VERSION
    restored = StoryStateStore(target, project_id="alpha")
    assert [item["name"] for item in restored.list_entities(kind="character")] == ["示例人物"]


def test_upgrade_refuses_a_redirected_storyide_directory(tmp_path: Path):
    from backend.upgrade import UpgradeError, upgrade_vault
    from path_links import directory_link

    outside = tmp_path / "另一个工作区"
    StoryStateStore(outside, project_id="alpha")
    database = outside / ".storyide" / "story.sqlite3"
    before = _sha256(database)
    source = tmp_path / "来源"
    source.mkdir()
    directory_link(source / ".storyide", database.parent)
    target = tmp_path / "升级"
    backup = tmp_path / "升级前.sqlite3"
    with pytest.raises(UpgradeError, match="link|junction"):
        upgrade_vault(source, target, backup, project_id="alpha")
    assert _sha256(database) == before
    assert not target.exists()
    assert not backup.exists()


def test_an_upgraded_copy_reads_its_own_delivery_files(tmp_path: Path):
    """升级副本必须读自己的交付文件，不是源 vault 的（P0-2 连带缺口）。

    `upgrade_vault` 一直会复制交付文件，但从不重写 `artifact_path` —— 于是"升级成功"
    的副本里，交付下载 100% 失败，和 P0-2 是同一个症状换了个触发方式。
    """

    from backend.story_documents import ChapterDocumentAdapter
    from backend.story_narrative import NarrativeStore
    from backend.upgrade import upgrade_vault

    source = tmp_path / "来源 vault"
    store = StoryStateStore(source, project_id="alpha")
    ChapterDocumentAdapter(source, store).create(
        note_path="01.md", title="第一章", content="# 第一章\n她推门进来。\n", status="completed"
    )
    delivery = NarrativeStore(store, notes_root=source).create_delivery(format="markdown", title="交付")
    body = Path(delivery["artifact_path"]).read_bytes()

    target = tmp_path / "升级后 vault"
    upgrade_vault(source, target, tmp_path / "升级前.sqlite3", project_id="alpha")

    upgraded = StoryStateStore(target, project_id="alpha")
    reopened = NarrativeStore(upgraded, notes_root=target).get_delivery(delivery["id"])
    resolved = Path(reopened["artifact_path"])

    assert resolved.is_file(), f"升级副本解析不到交付文件：{resolved}"
    assert resolved.is_relative_to(target), f"升级副本读的是源 vault：{resolved}"
    assert resolved.read_bytes() == body
    assert reopened["has_file"] is True


def test_failed_upgrade_keeps_source_and_leaves_no_target(tmp_path: Path, monkeypatch):
    from backend import upgrade

    source = tmp_path / "source"
    StoryStateStore(source, project_id="alpha")
    database = source / ".storyide" / "story.sqlite3"
    before = _sha256(database)
    target = tmp_path / "target"
    backup = tmp_path / "pre-upgrade.sqlite3"

    migrate = upgrade._migrate_database
    calls = 0

    def interrupt_actual_upgrade(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise RuntimeError("simulated interruption")
        return migrate(*args, **kwargs)

    monkeypatch.setattr(upgrade, "_migrate_database", interrupt_actual_upgrade)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        upgrade.upgrade_vault(source, target, backup, project_id="alpha")

    assert _sha256(database) == before
    assert backup.is_file()
    assert not target.exists()


def test_preflight_reports_future_schema_without_modifying_it(tmp_path: Path):
    from backend.upgrade import preflight_upgrade

    root = tmp_path / "future"
    database = _future_schema_vault(root)
    before = _sha256(database)

    report = preflight_upgrade(root)

    assert report["status"] == "unsupported_schema"
    assert "999" in json.dumps(report)
    assert _sha256(database) == before


def test_low_disk_space_refuses_upgrade_before_creating_backup_or_target(tmp_path: Path, monkeypatch):
    from backend import upgrade

    source = tmp_path / "source"
    StoryStateStore(source, project_id="alpha")
    target = tmp_path / "target"
    backup = tmp_path / "pre-upgrade.sqlite3"
    usage = __import__("shutil")._ntuple_diskusage(total=100, used=100, free=0)
    monkeypatch.setattr(upgrade.shutil, "disk_usage", lambda _path: usage)

    with pytest.raises(upgrade.UpgradeError, match="insufficient disk space"):
        upgrade.upgrade_vault(source, target, backup, project_id="alpha")

    assert not target.exists()
    assert not backup.exists()


def test_invalid_pre_upgrade_backup_stops_before_migration_or_publication(tmp_path: Path, monkeypatch):
    from backend import upgrade

    source = tmp_path / "source"
    StoryStateStore(source, project_id="alpha")
    database = source / ".storyide" / "story.sqlite3"
    before = _sha256(database)
    target = tmp_path / "target"
    backup = tmp_path / "pre-upgrade.sqlite3"

    def corrupt_snapshot(_source: Path, destination: Path) -> None:
        destination.write_bytes(b"not sqlite")

    snapshot = upgrade._snapshot_database
    calls = 0

    def corrupt_saved_backup(source: Path, destination: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            snapshot(source, destination)
        else:
            corrupt_snapshot(source, destination)

    monkeypatch.setattr(upgrade, "_snapshot_database", corrupt_saved_backup)
    with pytest.raises(upgrade.UpgradeError, match="backup validation failed"):
        upgrade.upgrade_vault(source, target, backup, project_id="alpha")

    assert _sha256(database) == before
    assert not target.exists()


def test_restore_command_refuses_nonempty_target(tmp_path: Path):
    from backend.cli import cli_main

    target = tmp_path / "既有目录"
    target.mkdir()
    sentinel = target / "keep.md"
    sentinel.write_text("保留", encoding="utf-8")

    code = cli_main(["restore", "missing.zip", "--target", str(target), "--project-id", "alpha"])

    assert code != 0
    assert sentinel.read_text(encoding="utf-8") == "保留"


def test_installed_style_cli_uses_explicit_vault_without_loading_config(tmp_path: Path, monkeypatch, capsys):
    from backend import cli
    from backend.bootstrap import config as config_module

    vault = tmp_path / "命令行 vault"
    StoryStateStore(vault, project_id="alpha")
    monkeypatch.setattr(
        config_module,
        "load_config_snapshot",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("explicit path must not load config")),
    )

    code = cli.cli_main(["diagnose", "--vault-root", str(vault), "--project-id", "alpha"])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "supported"


def test_installed_style_cli_runs_explicit_preflight_and_copy_upgrade(tmp_path: Path, capsys):
    from backend.cli import cli_main

    source = tmp_path / "源 vault"
    StoryStateStore(source, project_id="alpha").create_entity(kind="character", name="陆明")
    target = tmp_path / "目标 vault"
    backup = tmp_path / "before.sqlite3"

    preflight_code = cli_main(
        ["preflight", "--vault-root", str(source), "--project-id", "alpha"]
    )
    preflight = json.loads(capsys.readouterr().out)
    assert preflight_code == 0
    assert preflight["source_sha256_before"] == preflight["source_sha256_after"]

    upgrade_code = cli_main(
        [
            "upgrade",
            "--vault-root",
            str(source),
            "--project-id",
            "alpha",
            "--target",
            str(target),
            "--backup",
            str(backup),
        ]
    )
    upgraded = json.loads(capsys.readouterr().out)
    assert upgrade_code == 0
    assert upgraded["status"] == "upgraded_copy"
    assert target.is_dir() and backup.is_file()


def test_restore_command_restores_a_project_zip(tmp_path: Path, capsys):
    from backend.cli import cli_main
    from backend.story_backup import create_story_backup

    source = tmp_path / "备份来源"
    store = StoryStateStore(source, project_id="alpha")
    store.create_entity(kind="character", name="白露")
    archive = create_story_backup(store, source, tmp_path / "story.zip")
    target = tmp_path / "恢复副本"

    code = cli_main(
        ["restore", str(archive), "--target", str(target), "--project-id", "alpha"]
    )

    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["status"] == "restored"
    assert StoryStateStore(target, project_id="alpha").get_entity(
        store.list_entities(kind="character")[0]["id"]
    )["name"] == "白露"
