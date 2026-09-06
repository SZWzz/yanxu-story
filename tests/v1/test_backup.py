from pathlib import Path
import json
import shutil
import zipfile

import pytest

from storyos.api.http import api_request
from storyos.storage.db import open_project
from storyos.versions.backup import BackupError, create_backup, restore_backup


def test_backup_round_trip_keeps_domain_rows(tmp_path: Path):
    source = open_project(tmp_path / "source", title="备份书")
    api_request(source, "POST", "/api/v1/chapters", {"title": "一", "body": "正文"})
    api_request(source, "POST", "/api/v1/jobs", {"task": "audit", "input": {}, "idempotency_key": "backup-job"})
    artifact = create_backup(source, tmp_path / "backup.zip")
    report = restore_backup(artifact.path, tmp_path / "restored")
    assert report.project_id == source.project_id and report.chapters == 1 and report.jobs == 1


def test_backup_rejects_extra_zip_members_and_nonempty_target(tmp_path: Path):
    source = open_project(tmp_path / "source")
    artifact = create_backup(source, tmp_path / "backup.zip")
    with zipfile.ZipFile(artifact.path, "a") as archive:
        archive.writestr("secret.txt", "do not restore")
    with pytest.raises(BackupError):
        restore_backup(artifact.path, tmp_path / "bad")


def test_backup_rejects_unknown_schema_without_creating_target(tmp_path: Path):
    source = open_project(tmp_path / "source")
    artifact = create_backup(source, tmp_path / "backup.zip")
    with zipfile.ZipFile(artifact.path, "r") as archive:
        manifest = json.loads(archive.read("manifest.json"))
        database = archive.read("storyos.db")
    manifest["schema_version"] = 999
    bad = tmp_path / "unknown.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("storyos.db", database)

    target = tmp_path / "unknown-target"
    with pytest.raises(BackupError, match="unsupported backup schema"):
        restore_backup(bad, target)
    assert not target.exists()


def test_interrupted_restore_leaves_no_partial_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = open_project(tmp_path / "source")
    artifact = create_backup(source, tmp_path / "backup.zip")
    target = tmp_path / "interrupted"

    def interrupt(*_args, **_kwargs):
        raise OSError("injected copy interruption")

    monkeypatch.setattr(shutil, "copyfileobj", interrupt)
    with pytest.raises(BackupError, match="restore failed"):
        restore_backup(artifact.path, target)
    assert not target.exists()


def test_export_api_registers_controlled_artifact(tmp_path: Path):
    session = open_project(tmp_path / "source")
    api_request(session, "POST", "/api/v1/chapters", {"title": "一", "body": "正文"})
    exported = api_request(session, "POST", "/api/v1/exports", {"kind": "manuscript", "format": "markdown"})
    assert exported.status == 202
    artifact_id = exported.json["artifact"]["id"]
    metadata = api_request(session, "GET", f"/api/v1/artifacts/{artifact_id}")
    assert metadata.status == 200 and metadata.json["artifact"]["kind"] == "manuscript"


def test_backup_restore_api_uses_controlled_child_and_requires_recovery_confirmation(tmp_path: Path):
    session = open_project(tmp_path / "source")
    api_request(session, "POST", "/api/v1/chapters", {"title": "一", "body": "正文"})
    api_request(session, "POST", "/api/v1/jobs", {"task": "audit", "input": {}, "idempotency_key": "queued"})
    backup = api_request(session, "POST", "/api/v1/exports", {"kind": "backup"})
    artifact_id = backup.json["artifact"]["id"]

    restored = api_request(session, "POST", "/api/v1/backups/restore", {"artifact_id": artifact_id, "target_name": "copy"})

    assert restored.status == 201
    target = tmp_path / "source" / "restored-projects" / "copy"
    assert target.joinpath("storyos.db").is_file()
    assert restored.json["restore"]["recovery_jobs"] == 1
    restored_session = open_project(target)
    with restored_session.connect() as connection:
        assert connection.execute("SELECT status FROM jobs").fetchone()[0] == "recovery_required"

    traversal = api_request(session, "POST", "/api/v1/backups/restore", {"artifact_id": artifact_id, "target_name": "../escape"})
    assert traversal.status == 422 and traversal.json["error"]["code"] == "invalid_restore_target"
    repeat = api_request(session, "POST", "/api/v1/backups/restore", {"artifact_id": artifact_id, "target_name": "copy"})
    assert repeat.status == 422 and repeat.json["error"]["code"] == "restore_failed"
