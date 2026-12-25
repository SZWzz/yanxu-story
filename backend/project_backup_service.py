"""Project-scoped backup and restore application services."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
import zipfile

from .bootstrap.runtime import AppRuntime
from .project_context import context_for_runtime, existing_context_for_runtime, notes_dir_for_runtime
from .story_backup import BackupError, create_story_backup, restore_story_backup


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


def _restore_target(context: Any, target_name: str) -> Path:
    if not target_name or target_name in {".", ".."} or "/" in target_name or "\\" in target_name:
        raise BackupError("invalid restore target name")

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

    target = target_parent / target_name
    if target.is_symlink():
        raise BackupError("restore target path is invalid")
    resolved_target = target.resolve()
    if vault_root not in resolved_target.parents:
        raise BackupError("restore target escapes project data root")
    return resolved_target


def restore_project_backup(
    runtime: AppRuntime,
    project_id: str | None,
    artifact: str | Path | None,
    target_name: str | None,
) -> dict[str, Any]:
    """Restore one project's archive into a new vault-local directory."""

    context = existing_context_for_runtime(runtime, project_id)
    if not artifact or not str(artifact).strip():
        raise BackupError("backup path is required")
    source = _resolve_backup_artifact(context, artifact)
    target = _restore_target(context, str(target_name or "").strip())
    return restore_story_backup(source, target, project_id=context.project_id)
