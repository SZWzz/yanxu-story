"""Project-scoped backup and restore application services."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
    candidate = Path(requested) if requested else backups_dir / "storyide.zip"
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
