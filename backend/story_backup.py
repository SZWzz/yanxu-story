"""Checksum-verified StoryIDE ZIP backup and controlled new-directory restore."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import zipfile
from typing import Any

from .story_state import SCHEMA_NAME, SCHEMA_VERSION, StoryStateError, StoryStateStore


class BackupError(ValueError):
    pass


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    return not (
        path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or "\\" in name
    )


def _counts(store: StoryStateStore) -> dict[str, int]:
    names = ("chapters", "chapter_revisions", "entities", "facts", "relationships", "threads", "proposals")
    optional_names = (
        "story_audits",
        "story_findings",
        "story_waivers",
        "story_proposal_meta",
        "story_jobs",
        "story_job_events",
        "card_sets",
        "story_cards",
        "narrative_runs",
        "draft_candidates",
        "setting_candidates",
        "delivery_artifacts",
        # Agent Runtime is part of the project-owned durable state. Keep the
        # product session/message tables and the model execution journal in
        # the same checksum-verified archive as canon and Narrative jobs.
        "agent_sessions",
        "agent_messages",
        "agent_tool_calls",
        "agent_runs",
        "agent_run_attempts",
        "agent_events",
        "agent_event_sequences",
        "agent_approvals",
        "agent_operations",
        "agent_runtime_requests",
    )
    with store._connect() as connection:
        def count_project_rows(table: str) -> int:
            quoted_table = '"' + table.replace('"', '""') + '"'
            columns = {
                row[1]
                for row in connection.execute(
                    f"PRAGMA table_info({quoted_table})"
                ).fetchall()
            }
            if "project_id" in columns:
                query = f"SELECT COUNT(*) FROM {quoted_table} WHERE project_id = ?"
                return int(connection.execute(query, (store.project_id,)).fetchone()[0])
            # Older Agent Runtime databases keyed this counter only by run_id.
            # Resolve its project through the durable run table when available;
            # never let a legacy optional table break an otherwise valid backup.
            if table == "agent_event_sequences" and StoryStateStore._table_exists(connection, "agent_runs"):
                return int(
                    connection.execute(
                        """
                        SELECT COUNT(*)
                        FROM agent_event_sequences AS sequence
                        JOIN agent_runs AS run ON run.id = sequence.run_id
                        WHERE run.project_id = ?
                        """,
                        (store.project_id,),
                    ).fetchone()[0]
                )
            return 0

        counts = {
            name: count_project_rows(name)
            for name in names
        }
        for name in optional_names:
            if StoryStateStore._table_exists(connection, name):
                counts[name] = count_project_rows(name)
        return counts


def create_story_backup(
    store: StoryStateStore,
    notes_root: str | Path,
    destination: str | Path,
) -> Path:
    destination = Path(destination).expanduser().resolve()
    notes_root = Path(notes_root).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination == store.db_path.resolve():
        raise BackupError("backup destination must differ from the source database")
    with tempfile.TemporaryDirectory(prefix="storyide-backup-") as temporary:
        temporary_path = Path(temporary)
        database = temporary_path / "story.sqlite3"
        try:
            store.backup_to(database)
        except StoryStateError as exc:
            raise BackupError(str(exc)) from exc
        files: dict[str, dict[str, Any]] = {
            "story.sqlite3": {"sha256": _digest(database), "size": database.stat().st_size}
        }
        document_paths: list[tuple[Path, str]] = []
        if notes_root.exists():
            for path in sorted(notes_root.rglob("*")):
                if not path.is_file() or any(part.startswith(".") for part in path.relative_to(notes_root).parts):
                    continue
                if path.resolve() == destination:
                    continue
                relative = path.relative_to(notes_root).as_posix()
                member = f"documents/{relative}"
                document_paths.append((path, member))
                files[member] = {"sha256": _digest(path), "size": path.stat().st_size}
        manifest = {
            "format": "storyide-backup",
            "schema_name": SCHEMA_NAME,
            "schema_version": SCHEMA_VERSION,
            "project_id": store.project_id,
            "files": files,
            "counts": _counts(store),
        }
        temporary_zip = temporary_path / "backup.zip"
        with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True))
            archive.write(database, "story.sqlite3")
            for path, member in document_paths:
                archive.write(path, member)
        shutil.copyfile(temporary_zip, destination)
    return destination


def restore_story_backup(
    artifact: str | Path,
    new_directory: str | Path,
    *,
    project_id: str,
) -> dict[str, Any]:
    source = Path(artifact).expanduser().resolve()
    target = Path(new_directory).expanduser().resolve()
    if not source.is_file():
        raise BackupError("backup file not found")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError("restore target must be new or empty")
    staging_parent = target.parent
    staging_parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.restore-", dir=staging_parent))
    published = False
    try:
        try:
            with zipfile.ZipFile(source, "r") as archive:
                names = set(archive.namelist())
                if "manifest.json" not in names or "story.sqlite3" not in names:
                    raise BackupError("backup is missing required members")
                if any(not _safe_member(name) for name in names):
                    raise BackupError("backup contains unsafe member")
                manifest = json.loads(archive.read("manifest.json"))
                if (
                    manifest.get("format") != "storyide-backup"
                    or manifest.get("schema_name") != SCHEMA_NAME
                    or int(manifest.get("schema_version", -1)) != SCHEMA_VERSION
                    or str(manifest.get("project_id")) != str(project_id)
                ):
                    raise BackupError("unsupported backup identity or schema")
                expected_files = manifest.get("files")
                if not isinstance(expected_files, dict) or set(expected_files) != names - {"manifest.json"}:
                    raise BackupError("backup manifest does not match members")
                for member in sorted(names - {"manifest.json"}):
                    info = expected_files.get(member) or {}
                    output = staging / member
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(member) as input_stream, output.open("wb") as output_stream:
                        shutil.copyfileobj(input_stream, output_stream)
                    if int(info.get("size", -1)) != output.stat().st_size or info.get("sha256") != _digest(output):
                        raise BackupError(f"backup checksum mismatch: {member}")
        except BackupError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
            raise BackupError(f"restore failed: {exc}") from exc

        restored_root = staging / "published"
        restored_root.mkdir()
        (restored_root / ".storyide").mkdir()
        shutil.copy2(staging / "story.sqlite3", restored_root / ".storyide" / "story.sqlite3")
        for document in sorted((staging / "documents").rglob("*")) if (staging / "documents").exists() else []:
            if document.is_file():
                relative = document.relative_to(staging / "documents")
                output = restored_root / relative
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(document, output)
        restored_store = StoryStateStore(restored_root, project_id=project_id)
        if restored_store.get_project()["id"] != project_id:
            raise BackupError("restored project identity mismatch")
        actual_counts = _counts(restored_store)
        if actual_counts != manifest.get("counts"):
            raise BackupError("restored state counts do not match manifest")
        # A copied worker lease cannot be trusted after restore. Keep the job
        # record but require explicit recovery rather than resending a model
        # request automatically.
        with restored_store._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'story_jobs'"
            ).fetchone():
                connection.execute(
                    """
                    UPDATE story_jobs SET status = 'outcome_unknown', lease_token = NULL,
                        lease_expires_at = NULL, worker_id = NULL,
                        error_json = ?, updated_at = datetime('now')
                    WHERE status IN ('queued', 'running') AND project_id = ?
                    """,
                    (json.dumps({"code": "recovery_required"}, ensure_ascii=False), project_id),
                )
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_run_attempts'"
            ).fetchone():
                connection.execute(
                    """
                    UPDATE agent_run_attempts
                    SET status = 'outcome_unknown', worker_id = NULL,
                        lease_token = NULL, lease_expires_at = NULL,
                        error_json = ?, completed_at = datetime('now')
                    WHERE status IN ('queued', 'running') AND project_id = ?
                    """,
                    (json.dumps({"code": "recovery_required"}, ensure_ascii=False), project_id),
                )
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_runs'"
            ).fetchone():
                connection.execute(
                    """
                    UPDATE agent_runs
                    SET status = 'outcome_unknown',
                        error_json = ?, completed_at = datetime('now'), updated_at = datetime('now')
                    WHERE status IN ('queued', 'running', 'cancel_requested') AND project_id = ?
                    """,
                    (json.dumps({"code": "recovery_required"}, ensure_ascii=False), project_id),
                )
        if target.exists():
            target.rmdir()
        restored_root.replace(target)
        published = True
        return {
            "project_id": project_id,
            "schema_version": SCHEMA_VERSION,
            "target_path": str(target),
            "counts": actual_counts,
        }
    finally:
        if not published:
            shutil.rmtree(staging, ignore_errors=True)
