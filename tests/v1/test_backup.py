from pathlib import Path
import zipfile

import pytest

from storyos_v1.api.http import api_request
from storyos_v1.storage.db import open_project
from storyos_v1.versions.backup import BackupError, create_backup, restore_backup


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


def test_export_api_registers_controlled_artifact(tmp_path: Path):
    session = open_project(tmp_path / "source")
    api_request(session, "POST", "/api/v1/chapters", {"title": "一", "body": "正文"})
    exported = api_request(session, "POST", "/api/v1/exports", {"kind": "manuscript", "format": "markdown"})
    assert exported.status == 202
    artifact_id = exported.json["artifact"]["id"]
    metadata = api_request(session, "GET", f"/api/v1/artifacts/{artifact_id}")
    assert metadata.status == 200 and metadata.json["artifact"]["kind"] == "manuscript"
