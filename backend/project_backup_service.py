"""Project-scoped backup and restore application services."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from typing import Any
import uuid
import zipfile

from .bootstrap.runtime import AppRuntime
from .delivery_paths import relative_delivery_path
from .project_context import context_for_runtime, existing_context_for_runtime, notes_dir_for_runtime
from .project_service import create_project, delete_project
from .story_backup import BackupError, create_story_backup, restore_story_backup
from .story_plot_backup import remap_blueprint_content, remap_branch_row, remap_plot_row
from .story_plot_schema import PLOT_TABLES
from .story_state import StoryStateError, StoryStateStore

_MAX_IMPORT_BYTES = 200 * 1024 * 1024
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")


def _backups_dir(context: Any) -> Path:
    vault_root = Path(context.vault_root).resolve()
    current = vault_root
    for part in (".storyide", "backups"):
        current = current / part
        if current.is_symlink():
            raise BackupError("backup directory path is invalid")
        if current.exists() and not current.is_dir():
            raise BackupError("backup directory path is not a directory")
        resolved = current.resolve()
        if resolved != current or vault_root not in resolved.parents:
            raise BackupError("backup directory escapes project data root")
    return current


def _resolve_backup_artifact(context: Any, requested: str | Path | None) -> Path:
    backups_dir = _backups_dir(context)
    if requested:
        raw_requested = Path(requested).expanduser()
        candidate = raw_requested if raw_requested.is_absolute() else backups_dir / raw_requested
    else:
        candidate = backups_dir / "storyide.zip"
    if candidate.suffix.lower() != ".zip":
        raise BackupError("backup path must use the .zip extension")
    raw_path = candidate.expanduser()
    if raw_path.is_symlink():
        raise BackupError("backup path must not be a symlink")
    # Walk existing parent segments inside backups_dir to reject symlinked parents.
    target = raw_path.resolve()
    if backups_dir not in target.parents:
        raise BackupError("backup path must stay inside .storyide/backups")
    rel = target.relative_to(backups_dir)
    cursor = backups_dir
    for part in rel.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise BackupError("backup path must not traverse symlinks")
    return target


def _archive_project_id(archive_path: Path) -> str | None:
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            if "manifest.json" not in archive.namelist():
                return None
            raw = archive.read("manifest.json").decode("utf-8")
            payload = json.loads(raw)
            value = payload.get("project_id")
            return str(value) if isinstance(value, str) and value else None
    except Exception:  # noqa: BLE001 - unreadable/corrupt archives are flagged cleanly
        return None


def list_project_backups(
    runtime: AppRuntime,
    project_id: str | None,
) -> dict[str, Any]:
    """Safely scan .storyide/backups/*.zip newest-first, skipping symlinks."""

    context = existing_context_for_runtime(runtime, project_id)
    backups_dir = _backups_dir(context)
    if not backups_dir.exists():
        return {"project_id": context.project_id, "backups": []}

    rows: list[tuple[float, dict[str, Any]]] = []
    for entry in backups_dir.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        if entry.suffix.lower() != ".zip":
            continue
        resolved = entry.resolve()
        if backups_dir not in resolved.parents:
            continue
        stat = entry.stat()
        manifest_project_id = _archive_project_id(entry)
        project_match = manifest_project_id == context.project_id if manifest_project_id else False
        rows.append(
            (
                stat.st_mtime,
                {
                    "filename": entry.name,
                    "path": str(resolved),
                    "size_bytes": int(stat.st_size),
                    "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    "project_match": project_match,
                },
            )
        )
    rows.sort(key=lambda item: item[0], reverse=True)
    return {"project_id": context.project_id, "backups": [row for _, row in rows]}


def create_project_backup(
    runtime: AppRuntime,
    project_id: str | None,
    destination: str | Path | None,
) -> dict[str, str]:
    """Create one project's archive at a path contained by .storyide/backups."""

    context = context_for_runtime(runtime, project_id)
    target = _resolve_backup_artifact(context, destination)
    artifact = create_story_backup(
        context.story_store,
        notes_dir_for_runtime(runtime, context.project_id, create=True),
        target,
    )
    return {"path": str(artifact), "project_id": context.project_id}


def _restore_parent(context: Any) -> Path:
    vault_root = Path(context.vault_root).resolve()
    target_parent = vault_root
    for part in (".storyide", "restored-projects"):
        target_parent = target_parent / part
        if target_parent.is_symlink():
            raise BackupError("restore target path is invalid")
        if target_parent.exists() and not target_parent.is_dir():
            raise BackupError("restore target path is not a directory")
        resolved_parent = target_parent.resolve()
        if resolved_parent != target_parent or vault_root not in resolved_parent.parents:
            raise BackupError("restore target escapes project data root")
    return target_parent


def _restore_target(context: Any, target_name: str) -> Path:
    if not target_name or target_name in {".", ".."} or "/" in target_name or "\\" in target_name:
        raise BackupError("invalid restore target name")

    vault_root = Path(context.vault_root).resolve()
    target_parent = _restore_parent(context)
    target = target_parent / target_name
    if target.is_symlink():
        raise BackupError("restore target path is invalid")
    resolved_target = target.resolve()
    if vault_root not in resolved_target.parents:
        raise BackupError("restore target escapes project data root")
    return resolved_target


def _slug_project_id(raw: str, fallback_prefix: str = "restored") -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", str(raw or "").strip().lower()).strip("-_")
    if slug and re.match(r"^[a-z0-9][a-z0-9_-]{0,63}$", slug):
        return slug
    return f"{fallback_prefix}-{uuid.uuid4().hex[:8]}"


def _allocate_restored_project_id(runtime: Any, context: Any, preferred: str) -> str:
    catalog = context_for_runtime(runtime).story_store
    known = {row["id"] for row in catalog.list_projects()}
    base = _slug_project_id(preferred)[:52]
    vault_root = Path(context.vault_root).resolve()
    for index in range(1, 100):
        candidate = base if index == 1 else f"{base}-{index}"
        if candidate == context.default_project_id or candidate in known:
            continue
        if (vault_root / ".storyide" / "projects" / candidate).exists():
            continue
        if (vault_root / ".storyide" / "project-deletions" / candidate / "intent.json").exists():
            continue
        return candidate
    return f"restored-{uuid.uuid4().hex[:10]}"


def _read_archived_project_meta(db_path: Path, source_project_id: str, fallback_name: str) -> tuple[str, str]:
    if not db_path.is_file():
        return fallback_name, ""
    conn = sqlite3.connect(db_path)
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT name, description FROM projects WHERE id = ?",
            (source_project_id,),
        ).fetchone()
        if row is None:
            return fallback_name, ""
        name = str(row["name"] or "").strip() or fallback_name
        description = str(row["description"] or "").strip()
        return name, description
    except sqlite3.Error:
        return fallback_name, ""
    finally:
        conn.close()


def _copy_notes_tree(source_notes: Path, target_notes: Path, *, skip_storyide: bool = False) -> None:
    if not source_notes.is_dir():
        return
    target_notes.mkdir(parents=True, exist_ok=True)
    for entry in source_notes.iterdir():
        if skip_storyide and entry.name == ".storyide":
            continue
        if entry.is_symlink():
            continue
        dest = target_notes / entry.name
        if entry.is_dir():
            shutil.copytree(entry, dest, symlinks=False, dirs_exist_ok=True)
        elif entry.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(entry, dest)


def _rewrite_value(value: Any, id_map: dict[str, str]) -> Any:
    if not id_map or not isinstance(value, str):
        return value
    if value in id_map:
        return id_map[value]
    if value.startswith(("[", "{")):
        try:
            parsed = json.loads(value)
        except Exception:
            return value
        changed = False

        def walk(node: Any) -> Any:
            nonlocal changed
            if isinstance(node, str) and node in id_map:
                changed = True
                return id_map[node]
            if isinstance(node, list):
                return [walk(item) for item in node]
            if isinstance(node, dict):
                return {k: walk(v) for k, v in node.items()}
            return node

        updated = walk(parsed)
        if changed:
            return json.dumps(updated, ensure_ascii=False)
    return value


def _import_story_rows(
    source_db: Path,
    live_db: Path,
    *,
    source_project_id: str,
    target_project_id: str,
) -> None:
    if not source_db.is_file() or not live_db.is_file():
        return
    src = sqlite3.connect(source_db)
    dst = sqlite3.connect(live_db, timeout=30, isolation_level=None)
    try:
        src_tables = {
            str(row[0])
            for row in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        dst_tables = {
            str(row[0])
            for row in dst.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        common_tables = sorted(
            t for t in (src_tables & dst_tables)
            if not t.startswith("sqlite_") and t != "projects"
        )

        # First pass: read scoped rows and detect any single-column PK collisions
        # (e.g. when restoring a backup of a project that still exists in this vault).
        staged: list[tuple[str, list[str], list[tuple[Any, ...]], list[str]]] = []
        id_map: dict[str, str] = {}
        suffix = uuid.uuid4().hex[:6]
        for table in common_tables:
            # A project copy has no corresponding Agent session or authority.
            if table in ("story_plot_confirmations", "story_plot_operations", "story_plot_audits",
                         "story_plot_batches", "story_plot_batch_operations"):
                continue
            src_cols_info = src.execute(f'PRAGMA table_info("{table}")').fetchall()
            dst_cols_info = dst.execute(f'PRAGMA table_info("{table}")').fetchall()
            src_cols = [str(r[1]) for r in src_cols_info]
            dst_cols_set = {str(r[1]) for r in dst_cols_info}
            if "project_id" not in src_cols or "project_id" not in dst_cols_set:
                continue
            cols = [c for c in src_cols if c in dst_cols_set]
            quoted_cols = ", ".join(f'"{c}"' for c in cols)
            rows = src.execute(
                f'SELECT {quoted_cols} FROM "{table}" WHERE project_id = ?',
                (source_project_id,),
            ).fetchall()
            if not rows:
                continue
            pk_cols = [str(r[1]) for r in dst_cols_info if int(r[5] or 0) > 0]
            if len(pk_cols) == 1 and pk_cols[0] in cols and pk_cols[0] != "project_id":
                pk_col = pk_cols[0]
                pk_idx = cols.index(pk_col)
                existing = {
                    row[0]
                    for row in dst.execute(f'SELECT "{pk_col}" FROM "{table}"').fetchall()
                }
                for row in rows:
                    val = row[pk_idx]
                    if isinstance(val, str) and val in existing and val not in id_map:
                        id_map[val] = f"{val}-r{suffix}"
            staged.append((table, cols, rows, pk_cols))

        if not staged:
            return

        dst.execute("PRAGMA foreign_keys = OFF")
        dst.execute("BEGIN IMMEDIATE")
        try:
            for table, cols, rows, _pk_cols in staged:
                proj_idx = cols.index("project_id")
                placeholders = ", ".join("?" for _ in cols)
                quoted_cols = ", ".join(f'"{c}"' for c in cols)
                rewrite_idxs = [
                    i for i, c in enumerate(cols)
                    if c == "id" or c.endswith("_id") or c.endswith("_ids") or c.endswith("_json")
                ]
                payloads: list[tuple[Any, ...]] = []
                for row in rows:
                    values = list(row)
                    values[proj_idx] = target_project_id
                    if table in PLOT_TABLES:
                        values = remap_plot_row(table, cols, values, id_map)
                    elif table == "story_branch_sandboxes":
                        values = remap_branch_row(cols, values, id_map)
                    elif id_map:
                        for i in rewrite_idxs:
                            values[i] = _rewrite_value(values[i], id_map)
                        if table in ("story_blueprint_revisions", "story_blueprint_drafts"):
                            remap_blueprint_content(cols, row, values, id_map)
                        if table.startswith("story_blueprint_") and "scope_key" in cols:
                            idx = cols.index("scope_key")
                            key = str(values[idx])
                            if key.startswith("chapter:"):
                                chapter_id = key.removeprefix("chapter:")
                                values[idx] = "chapter:" + id_map.get(chapter_id, chapter_id)
                    payloads.append(tuple(values))
                dst.executemany(
                    f'INSERT OR REPLACE INTO "{table}" ({quoted_cols}) VALUES ({placeholders})',
                    payloads,
                )
            dst.execute("COMMIT")
        except Exception:
            dst.execute("ROLLBACK")
            raise
    finally:
        src.close()
        dst.close()


def _copy_delivery_artifacts(
    staging_root: Path,
    vault_root: Path,
    *,
    source_project_id: str,
    target_project_id: str,
    live_db: Path,
) -> None:
    src_dir = staging_root / ".storyide" / "deliveries" / source_project_id
    if not src_dir.is_dir():
        return
    dst_dir = vault_root / ".storyide" / "deliveries" / target_project_id
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in src_dir.iterdir():
        if item.is_file() and not item.is_symlink():
            shutil.copy2(item, dst_dir / item.name)
    if not live_db.is_file():
        return
    conn = sqlite3.connect(live_db, timeout=30)
    try:
        if not StoryStateStore._table_exists(conn, "delivery_artifacts"):
            return
        rows = conn.execute(
            "SELECT id, artifact_path FROM delivery_artifacts WHERE project_id = ?",
            (target_project_id,),
        ).fetchall()
        for art_id, art_path in rows:
            filename = Path(str(art_path or "")).name
            if filename:
                conn.execute(
                    "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ? AND project_id = ?",
                    (relative_delivery_path(target_project_id, filename), art_id, target_project_id),
                )
        conn.commit()
    finally:
        conn.close()


def restore_project_backup(
    runtime: AppRuntime,
    project_id: str | None,
    artifact: str | Path | None,
    target_name: str | None,
) -> dict[str, Any]:
    """Restore an archive using its own manifest project_id as a newly registered project."""

    context = existing_context_for_runtime(runtime, project_id)
    if not artifact or not str(artifact).strip():
        raise BackupError("backup path is required")
    source = _resolve_backup_artifact(context, artifact)
    clean_target_name = str(target_name or "").strip()
    _restore_target(context, clean_target_name)
    if not source.is_file():
        raise BackupError("backup file not found")

    source_project_id = _archive_project_id(source)
    if not source_project_id:
        raise BackupError("backup manifest is missing project_id")

    restore_parent = _restore_parent(context)
    restore_parent.mkdir(parents=True, exist_ok=True)
    temp_holder = Path(tempfile.mkdtemp(prefix=".extract-", dir=restore_parent))
    staging_target = temp_holder / "archive"
    created_project_id: str | None = None
    try:
        result = restore_story_backup(source, staging_target, project_id=source_project_id)
        restored_name, restored_desc = _read_archived_project_meta(
            staging_target / ".storyide" / "story.sqlite3",
            source_project_id,
            clean_target_name,
        )
        restored_project_id = _allocate_restored_project_id(runtime, context, clean_target_name)
        create_project(
            runtime,
            {
                "project_id": restored_project_id,
                "name": restored_name,
                "description": restored_desc,
            },
        )
        created_project_id = restored_project_id
        target_notes = Path(notes_dir_for_runtime(runtime, restored_project_id, create=True))
        # restore_story_backup extracts the archived project's notes directly at the root
        # of staging_target (skipping .storyide metadata).
        _copy_notes_tree(staging_target, target_notes, skip_storyide=True)
        _import_story_rows(
            staging_target / ".storyide" / "story.sqlite3",
            context.story_db_path,
            source_project_id=source_project_id,
            target_project_id=restored_project_id,
        )
        _copy_delivery_artifacts(
            staging_target,
            Path(context.vault_root).resolve(),
            source_project_id=source_project_id,
            target_project_id=restored_project_id,
            live_db=context.story_db_path,
        )
        created_project_id = None
        return {
            "project_id": restored_project_id,
            "restored_project_id": restored_project_id,
            "source_project_id": source_project_id,
            "name": restored_name,
            "path": str(target_notes),
            "target_path": str(target_notes),
            "schema_version": result["schema_version"],
            "counts": result["counts"],
        }
    except Exception:
        if created_project_id:
            try:
                delete_project(runtime, created_project_id, {"confirm": True})
            except Exception:
                pass
        raise
    finally:
        shutil.rmtree(temp_holder, ignore_errors=True)


def resolve_backup_download_path(
    runtime: AppRuntime,
    project_id: str | None,
    filename: str | None,
) -> Path:
    """Resolve one downloadable backup archive strictly inside .storyide/backups."""
    context = existing_context_for_runtime(runtime, project_id)
    raw = str(filename or "").strip()
    if not raw or raw in {".", ".."} or "/" in raw or "\\" in raw:
        raise BackupError("invalid backup filename")
    return _resolve_backup_artifact(context, raw)


def import_project_backup(
    runtime: AppRuntime,
    project_id: str | None,
    filename: str | None,
    data: bytes,
    target_name: str | None = None,
) -> dict[str, Any]:
    """Save an uploaded external .zip backup inside .storyide/backups and restore it."""
    context = existing_context_for_runtime(runtime, project_id)
    if not data or len(data) > _MAX_IMPORT_BYTES:
        raise BackupError("backup archive size is invalid")
    if not any(data.startswith(magic) for magic in _ZIP_MAGICS):
        raise BackupError("uploaded file is not a valid zip archive")
    raw_name = Path(str(filename or "imported.zip")).name
    if not raw_name.lower().endswith(".zip"):
        raise BackupError("backup file must use the .zip extension")
    safe_stem = _slug_project_id(Path(raw_name).stem, fallback_prefix="imported")
    backups_dir = _backups_dir(context)
    backups_dir.mkdir(parents=True, exist_ok=True)
    candidate = backups_dir / f"{safe_stem}.zip"
    if candidate.exists():
        candidate = backups_dir / f"{safe_stem}-{uuid.uuid4().hex[:6]}.zip"
    target = _resolve_backup_artifact(context, candidate)
    target.write_bytes(data)
    try:
        desired_name = str(target_name or "").strip() or safe_stem
        return restore_project_backup(runtime, context.project_id, target, desired_name)
    except Exception:
        target.unlink(missing_ok=True)
        raise
