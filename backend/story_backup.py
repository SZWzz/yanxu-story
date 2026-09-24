"""Checksum-verified StoryIDE ZIP backup and controlled new-directory restore."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import zipfile
from typing import Any

from .agent_memory import AgentMemoryStore
from .document_store import DocumentStore
from .provider_credentials import secret_file_paths
from .story_state import SCHEMA_NAME, SCHEMA_VERSION, StoryStateError, StoryStateStore


class BackupError(ValueError):
    pass


# Installation-wide rows are stored under this scope id instead of a project id by
# ``ai._GLOBAL_SCOPE_ID`` (model settings) and ``story_rag.RAG_GLOBAL_SCOPE_ID``. They
# carry provider names and retrieval tuning, never a key or manuscript text, and a
# restored project that forgot them comes back configured differently than it was.
_GLOBAL_SCOPE_ID = "__global__"


def _scoped_query(table: str, column: str = "project_id") -> tuple[str, str]:
    quoted = '"' + table.replace('"', '""') + '"'
    return quoted, f"DELETE FROM {quoted} WHERE {column} IS NOT NULL AND {column} NOT IN (?, ?)"


def _scope_snapshot(database: Path, project_id: str) -> None:
    """Cut every other project out of the SQLite snapshot.

    One vault directory holds one database shared by all of its projects, so a byte
    copy of it is a copy of every manuscript in the installation. A project backup is
    handed around as *that project's* data, so anything else it carries is a leak, and
    restoring it into a new directory would republish those rows.

    Measured here and deliberately not claimed: deleting rows leaves the file size and
    the freed pages unchanged at this scale, so no assertion in this repo proves that
    other projects' bytes are gone. What is proven is that no other project's *rows*
    survive (``tests/test_backup_restore_gates.py``).
    """

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        ]
        for table in tables:
            if table.startswith("sqlite_"):
                continue
            columns = {str(row[1]) for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()}
            if "project_id" in columns:
                quoted, statement = _scoped_query(table)
                connection.execute(statement, (project_id, _GLOBAL_SCOPE_ID))
            elif table == "projects":
                connection.execute("DELETE FROM \"projects\" WHERE id NOT IN (?, ?)", (project_id, _GLOBAL_SCOPE_ID))
        connection.commit()
    finally:
        connection.close()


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
        "agent_v2_sessions",
        "agent_v2_turns",
        "agent_v2_events",
        "agent_v2_attempts",
        "agent_v2_interactions",
        "agent_v2_operations",
        "agent_v2_checkpoints",
        "agent_v2_history_envelopes",
        "agent_profiles",
        "agent_memory_items",
        "agent_memory_chunks",
        "agent_memory_events",
        "agent_v2_artifacts",
        "story_model_settings",
        # Document identity and its operation journal: without these two a restore
        # would verify every table except the ones that decide which file is which
        # document, so a lost identity row would pass as a healthy backup.
        "documents",
        "document_operations",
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
                # The same predicate ``_scope_snapshot`` cuts with, so the numbers in
                # the manifest describe the archive rather than the live vault.
                query = f"SELECT COUNT(*) FROM {quoted_table} WHERE project_id IN (?, ?)"
                return int(connection.execute(query, (store.project_id, _GLOBAL_SCOPE_ID)).fetchone()[0])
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
    # Everything the notes tree holds is archived as writing, which is the right guess
    # for a chapter and the wrong one for a key file. Refusing is the only answer that
    # cannot quietly lose author data.
    leaked = [path for path in secret_file_paths() if path.is_file() and notes_root in path.resolve().parents]
    if leaked:
        raise BackupError(
            "provider credentials must live outside the vault: "
            + ", ".join(str(path) for path in leaked)
            + " would be archived as writing; move it out or point"
            " STORYIDE_PROVIDER_CONFIG_FILE / OPENCODE_AUTH_FILE outside it"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination == store.db_path.resolve():
        raise BackupError("backup destination must differ from the source database")
    with tempfile.TemporaryDirectory(prefix="storyide-backup-") as temporary:
        temporary_path = Path(temporary)
        database = temporary_path / "story.sqlite3"
        try:
            # Initialize the project Agent memory schema before taking the
            # SQLite snapshot so counts, rows, and the working Markdown file
            # describe the same point in time.
            memory = AgentMemoryStore(store)
            # Same for document identity: a backup should always say how many
            # documents it covers, including when that answer is zero.
            DocumentStore(store)
            store.backup_to(database)
            _scope_snapshot(database, store.project_id)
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
        memory_path = memory.working_path
        memory_member = "agent-memory/working.md"
        if memory_path.exists() and memory_path.is_file():
            files[memory_member] = {
                "sha256": _digest(memory_path),
                "size": memory_path.stat().st_size,
            }
        counts = _counts(store)
        manifest = {
            "format": "storyide-backup",
            "schema_name": SCHEMA_NAME,
            "schema_version": SCHEMA_VERSION,
            "project_id": store.project_id,
            "files": files,
            "counts": counts,
            # Which tables this backup claims to have counted. Without it, "the manifest
            # says nothing about that table" means either "an older program could not
            # have known it" or "someone deleted the line", and the restore gate has to
            # refuse both to be safe — which refuses every good T15-era backup too.
            "counted_tables": sorted(counts),
        }
        temporary_zip = temporary_path / "backup.zip"
        with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True))
            archive.write(database, "story.sqlite3")
            for path, member in document_paths:
                archive.write(path, member)
            if memory_member in files:
                archive.write(memory_path, memory_member)
        shutil.copyfile(temporary_zip, destination)
    return destination


def _counts_match(expected: Any, actual: dict[str, int], counted: Any = None) -> bool:
    """Compare a restore against the manifest it came from.

    Every table the manifest reports has to match exactly; that is the loss check.
    A table it does not report was filled in by newer code than the backup ran, and a
    manifest cannot be blamed for not knowing about it — refusing instead would make
    every backup taken between two schema additions unrestorable, which is worse than
    the blind spot. What the blind spot is *not* allowed to become is a torn manifest:
    ``counted_tables`` records which tables a backup claims to have counted, so deleting
    a line out of ``counts`` without also deleting the claim is refused. That claim is
    absent from pre-T19 manifests, which is exactly what identifies them as older.
    """
    if not isinstance(expected, dict):
        return False
    if isinstance(counted, list) and (set(counted) != set(expected) or any(name not in actual for name in counted)):
        return False
    return all(actual.get(name) == value for name, value in expected.items())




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
        # The restored project is opened by the current code, which owns the
        # document tables; creating them here is what makes an older backup (whose
        # manifest predates them) restore into a usable project instead of a
        # half-migrated one.
        DocumentStore(restored_store)
        if restored_store.get_project()["id"] != project_id:
            raise BackupError("restored project identity mismatch")
        if (staging / "agent-memory" / "working.md").exists():
            restored_memory = AgentMemoryStore(restored_store)
            restored_memory.working_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / "agent-memory" / "working.md", restored_memory.working_path)
        actual_counts = _counts(restored_store)
        if not _counts_match(manifest.get("counts"), actual_counts, manifest.get("counted_tables")):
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
            # Same reasoning for an Agent run, and the same hole if it is skipped:
            # ``recover_incomplete_turns`` only converges runs whose lease already
            # expired, so a backup taken mid-run would restore as a turn that reads as
            # live forever, and a session with a live turn cannot be archived.
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_v2_attempts'"
            ).fetchone():
                running = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT id FROM agent_v2_attempts WHERE project_id = ? AND status = 'running'",
                        (project_id,),
                    ).fetchall()
                ]
                for attempt_id in running:
                    connection.execute(
                        """
                        UPDATE agent_v2_operations SET status = 'outcome_unknown', error_json = ?, updated_at = datetime('now')
                        WHERE attempt_id = ? AND status IN ('planned', 'running')
                        """,
                        (
                            json.dumps(
                                {"code": "recovery_required", "message": "副作用结果未知，请先核对工作区。"},
                                ensure_ascii=False,
                            ),
                            attempt_id,
                        ),
                    )
                    connection.execute(
                        """
                        UPDATE agent_v2_attempts SET status = 'outcome_unknown', error_code = 'recovery_required',
                            error_message = ?, completed_at = datetime('now'), lease_token = NULL,
                            lease_expires_at = NULL, version = version + 1
                        WHERE id = ? AND status = 'running'
                        """,
                        ("备份恢复不信任复制来的运行租约，请重新发起。", attempt_id),
                    )
                # Every attempt that looked live is now ``outcome_unknown``, so a turn
                # still reading ``running`` has no owner left by definition.
                connection.execute(
                    """
                    UPDATE agent_v2_turns SET status = 'outcome_unknown', error_code = 'recovery_required',
                        error_message = ?, pending_json = '', version = version + 1, updated_at = datetime('now')
                    WHERE project_id = ? AND status = 'running'
                    """,
                    ("备份恢复不信任复制来的运行租约，请重新发起。", project_id),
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
