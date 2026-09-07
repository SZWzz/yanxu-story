"""SQLite-consistent StoryOS backup and safe restore."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

from ..storage.db import SCHEMA_VERSION, ProjectSession, StorageError, open_project


class BackupError(ValueError):
    pass


@dataclass(frozen=True)
class BackupArtifact:
    path: Path
    project_id: str
    schema_version: int
    sha256: str


@dataclass(frozen=True)
class VerificationReport:
    project_id: str
    schema_version: int
    chapters: int
    facts: int
    entities: int
    relations: int
    analyses: int
    jobs: int


def restore_project_backup(session: ProjectSession, *, artifact_id: str, target_name: str) -> dict:
    """Restore a registered backup into a controlled child directory.

    Callers provide an artifact id and a single directory name; they cannot
    make the server read an arbitrary path.
    """

    target_name = str(target_name or "").strip()
    if not target_name or target_name in {".", ".."} or "/" in target_name or "\\" in target_name or Path(target_name).name != target_name:
        raise BackupError("invalid restore target name")
    connection = session.connect()
    try:
        row = connection.execute("SELECT path, kind FROM artifacts WHERE id = ? AND project_id = ?", (artifact_id, session.project_id)).fetchone()
    finally:
        connection.close()
    if row is None or row[1] != "backup":
        raise BackupError("backup artifact not found")
    artifact_path = Path(row[0]).expanduser().resolve()
    artifact_root = (session.root / "artifacts").resolve()
    if artifact_root not in artifact_path.parents or not artifact_path.is_file():
        raise BackupError("backup artifact is outside the project artifact store")
    target = (session.root / "restored-projects" / target_name).resolve()
    restore_root = (session.root / "restored-projects").resolve()
    if restore_root not in target.parents:
        raise BackupError("restore target escapes project data root")
    report = restore_backup(artifact_path, target)
    restored = open_project(target)
    with restored.transaction() as tx:
        recovery_jobs = int(tx.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running', 'leased', 'retryable')").fetchone()[0])
        tx.execute(
            """UPDATE jobs SET status = 'recovery_required', lease_token = NULL,
                      lease_expires_at = NULL, worker_id = NULL, error_json = ?
               WHERE status IN ('queued', 'running', 'leased', 'retryable')""",
            (json.dumps({"code": "recovery_required", "message": "备份恢复后需作者确认，不会自动重试模型请求"}, ensure_ascii=False),),
        )
    return {"target_name": target_name, "target_path": str(target), "project_id": report.project_id, "schema_version": report.schema_version, "chapters": report.chapters, "facts": report.facts, "entities": report.entities, "relations": report.relations, "analyses": report.analyses, "jobs": report.jobs, "recovery_jobs": recovery_jobs}


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def create_backup(session: ProjectSession, destination: Path | str | None = None) -> BackupArtifact:
    target = Path(destination) if destination else session.root / f"{session.project_id}.storyos-backup.zip"
    target = target.expanduser().resolve(); target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="storyos-backup-") as temp:
        snapshot = Path(temp) / "storyos.db"
        source = session.connect(); destination_db = sqlite3.connect(snapshot)
        try:
            source.backup(destination_db)
            destination_db.commit()
        finally:
            destination_db.close(); source.close()
        manifest = {"format": "storyos-backup", "schema_version": SCHEMA_VERSION, "project_id": session.project_id, "created_at": datetime.now(timezone.utc).isoformat(), "files": {"storyos.db": {"sha256": _digest(snapshot), "size": snapshot.stat().st_size}}}
        temp_zip = Path(temp) / "backup.zip"
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            archive.write(snapshot, "storyos.db")
        shutil.copyfile(temp_zip, target)
    return BackupArtifact(target, session.project_id, SCHEMA_VERSION, _digest(target))


def restore_backup(artifact: Path | str, new_directory: Path | str) -> VerificationReport:
    source = Path(artifact).expanduser().resolve(); target = Path(new_directory).expanduser().resolve()
    if not source.is_file():
        raise BackupError("backup file not found")
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise BackupError("restore target must be new or empty")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.restore-", dir=target.parent))
    published = False
    try:
        try:
            with zipfile.ZipFile(source) as archive:
                names = set(archive.namelist())
                if names != {"manifest.json", "storyos.db"}:
                    raise BackupError("backup contains unexpected files")
                manifest = json.loads(archive.read("manifest.json"))
                if manifest.get("format") != "storyos-backup" or int(manifest.get("schema_version", -1)) != SCHEMA_VERSION:
                    raise BackupError("unsupported backup schema")
                if archive.getinfo("storyos.db").file_size > 512 * 1024 * 1024:
                    raise BackupError("backup database exceeds size limit")
                database = staging / "storyos.db"
                with archive.open("storyos.db") as input_stream, database.open("wb") as output_stream:
                    shutil.copyfileobj(input_stream, output_stream)
                expected = manifest.get("files", {}).get("storyos.db", {}).get("sha256")
                if expected != _digest(database):
                    raise BackupError("backup checksum mismatch")
        except BackupError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
            raise BackupError(f"restore failed: {exc}") from exc

        try:
            session = open_project(staging)
            connection = session.connect()
            try:
                row = connection.execute("SELECT project_id, schema_version FROM project_meta LIMIT 1").fetchone()
                counts = {name: int(connection.execute(f"SELECT COUNT(*) FROM {name} WHERE project_id = ?", (session.project_id,)).fetchone()[0]) for name in ("chapters", "facts", "entities", "relations", "story_analysis_runs", "jobs")}
            finally:
                connection.close()
        except (sqlite3.DatabaseError, StorageError, OSError) as exc:
            raise BackupError(f"restored database failed verification: {exc}") from exc
        if row is None or str(row[0]) != str(manifest.get("project_id")):
            raise BackupError("restored project identity mismatch")

        # Publish only after validation. An existing empty directory is
        # replaced at the final step; a failed extraction never touches it.
        if target.exists():
            if not target.is_dir() or any(target.iterdir()):
                raise BackupError("restore target must be new or empty")
            target.rmdir()
        staging.replace(target)
        published = True
        return VerificationReport(str(row[0]), int(row[1]), counts["chapters"], counts["facts"], counts["entities"], counts["relations"], counts["story_analysis_runs"], counts["jobs"])
    finally:
        if not published:
            shutil.rmtree(staging, ignore_errors=True)
