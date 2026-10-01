"""Application services for project catalog and lifecycle operations."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Mapping

from .project_context import context_for_runtime, notes_dir_for_runtime, story_store_for_runtime
from .story_state import StoryStateError
from .utils import _scan_cache_invalidate


_PROJECT_DELETION_JOURNAL_VERSION = 1


def _table_exists(connection: Any, table: str) -> bool:
    """这两张表都是懒建的：没跑过 Agent/文稿那一块的新 vault 里它们还不存在。"""

    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        is not None
    )


def _project_tallies(connection: Any, project_id: str) -> dict[str, int]:
    """目录里那两个数字：对话数（全部，不分归档）与文稿数（不含回收区）。

    项目切换器与左栏的「对话 N」「文稿 N」都要这两个数，而且必须是**服务端**算的：
    前端只知道当前分页里那几条，拿它当总数就是把“这一页有 3 条”说成“一共有 3 个对话”。
    """

    conversations = 0
    if _table_exists(connection, "agent_v2_sessions"):
        conversations = int(
            connection.execute(
                "SELECT COUNT(*) AS total FROM agent_v2_sessions WHERE project_id = ?", (project_id,)
            ).fetchone()["total"]
        )
    documents = 0
    if _table_exists(connection, "documents"):
        documents = int(
            connection.execute(
                "SELECT COUNT(*) AS total FROM documents WHERE project_id = ? AND trashed_at IS NULL",
                (project_id,),
            ).fetchone()["total"]
        )
    return {"conversations": conversations, "documents": documents}


def list_projects(runtime: Any) -> dict[str, Any]:
    catalog = story_store_for_runtime(runtime)
    projects = catalog.list_projects(ensure_default=False)
    visible = []
    unclaimed = []
    with catalog._connect() as connection:  # noqa: SLF001 - 目录与两张计数表在同一个库，一次连接逐项数
        for project in projects:
            if bool(project.get("is_implicit")):
                if catalog.project_has_story_data(project["id"]):
                    unclaimed.append(
                        {"id": project["id"], "has_story_data": True, **_project_tallies(connection, project["id"])}
                    )
                continue
            visible.append({**project, **_project_tallies(connection, project["id"])})
    return {"projects": visible, "unclaimed_projects": unclaimed}


def create_project(runtime: Any, data: Mapping[str, Any]) -> dict[str, Any]:
    requested_id = data.get("project_id", data.get("id", ""))
    if requested_id:
        context = context_for_runtime(runtime, requested_id)
        _journal_dir, journal_path = _project_deletion_journal(context, context.project_id)
        if _read_project_deletion_journal(journal_path, context.project_id) is not None:
            raise StoryStateError(
                "project deletion cleanup is pending; retry deletion before reusing this id"
            )
    project = story_store_for_runtime(runtime).create_project(
        project_id=requested_id,
        name=data.get("name", ""),
        description=data.get("description", ""),
    )
    notes_dir_for_runtime(runtime, project["id"], create=True)
    return project


def _project_storage_path(context: Any, area: str, project_id: str) -> Path:
    """Resolve a project-owned directory while refusing symlinked ancestors."""

    root = context.vault_root
    try:
        if root.is_symlink() or root.resolve(strict=False) != root:
            raise StoryStateError("project storage path is invalid")
        path = root
        parts = (".storyide", area, project_id)
        for index, part in enumerate(parts):
            path = path / part
            if path.is_symlink():
                label = "project storage path" if area == "projects" else f"project {area} path"
                raise StoryStateError(f"{label} is invalid")
            resolved = path.resolve(strict=False)
            if resolved != path or (resolved != root and root not in resolved.parents):
                label = "project storage path" if area == "projects" else f"project {area} path"
                raise StoryStateError(f"{label} is invalid")
            if index < len(parts) - 1 and path.exists() and not path.is_dir():
                label = "project storage path" if area == "projects" else f"project {area} path"
                raise StoryStateError(f"{label} is not a directory")
    except OSError as exc:
        label = "project storage path" if area == "projects" else f"project {area} path"
        raise StoryStateError(f"{label} is invalid") from exc
    return path


def _project_file_count(path: Path, *, area: str) -> int:
    if not path.exists():
        return 0
    if not path.is_dir():
        label = "project storage path" if area == "projects" else f"project {area} path"
        raise StoryStateError(f"{label} is not a directory")
    return sum(1 for item in path.rglob("*") if item.is_file())


def _project_deletion_journal(context: Any, project_id: str) -> tuple[Path, Path]:
    directory = _project_storage_path(context, "project-deletions", project_id)
    journal = directory / "intent.json"
    if journal.is_symlink():
        raise StoryStateError("project deletion state is invalid")
    return directory, journal


def _read_project_deletion_journal(path: Path, project_id: str) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StoryStateError("project deletion state is invalid") from exc
    if (
        not isinstance(value, dict)
        or value.get("version") != _PROJECT_DELETION_JOURNAL_VERSION
        or value.get("project_id") != project_id
        or value.get("state") not in {"prepared", "database_deleted"}
        or not isinstance(value.get("project"), dict)
        or value["project"].get("id") != project_id
        or not isinstance(value.get("storage_counts"), dict)
    ):
        raise StoryStateError("project deletion state is invalid")
    for name in ("documents", "trash_documents", "deliveries"):
        count = value["storage_counts"].get(name)
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise StoryStateError("project deletion state is invalid")
    deleted_rows = value.get("deleted_rows")
    if deleted_rows is not None and (
        not isinstance(deleted_rows, dict)
        or any(not isinstance(count, int) or isinstance(count, bool) or count < 0
               for count in deleted_rows.values())
    ):
        raise StoryStateError("project deletion state is invalid")
    return value


def _write_project_deletion_journal(
    directory: Path,
    path: Path,
    value: Mapping[str, Any],
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / f".intent-{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(value), ensure_ascii=False, sort_keys=True))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        try:
            directory_fd = os.open(directory, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(directory_fd)
        except OSError:
            # Some filesystems do not support syncing directory descriptors;
            # the intent file itself has already been flushed and replaced.
            pass
        finally:
            os.close(directory_fd)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _project_deletion_storage(context: Any, project_id: str) -> tuple[dict[str, Path], dict[str, int]]:
    paths = {
        "projects": _project_storage_path(context, "projects", project_id),
        "trash": _project_storage_path(context, "trash", project_id),
        "deliveries": _project_storage_path(context, "deliveries", project_id),
    }
    counts = {
        "documents": _project_file_count(paths["projects"], area="projects"),
        "trash_documents": _project_file_count(paths["trash"], area="trash"),
        "deliveries": _project_file_count(paths["deliveries"], area="deliveries"),
    }
    return paths, counts


def delete_project(runtime: Any, project_id: str, data: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Delete one confirmed project with a durable, retryable file-cleanup intent."""

    if not isinstance(data, Mapping) or data.get("confirm") is not True:
        raise StoryStateError("project deletion requires confirm=true")
    context = context_for_runtime(runtime, project_id)
    journal_dir, journal_path = _project_deletion_journal(context, project_id)
    journal = _read_project_deletion_journal(journal_path, project_id)
    projects = {
        item["id"]: item
        for item in context.story_store.list_projects(ensure_default=False)
    }
    project = projects.get(project_id)

    if project is None and journal is None:
        # Preserve the existing not-found result unless a durable intent proves
        # this is a retry of a deletion whose database transaction already ran.
        context.story_store.get_project(create_if_missing=False)
        raise StoryStateError(f"project not found: {project_id}")
    if project is not None:
        if project_id == context.default_project_id:
            raise StoryStateError("default project cannot be deleted")
        if bool(project.get("is_implicit")):
            raise StoryStateError("implicit project cannot be deleted")
        paths, counts = _project_deletion_storage(context, project_id)
        journal = {
            "version": _PROJECT_DELETION_JOURNAL_VERSION,
            "project_id": project_id,
            "state": "prepared",
            "project": project,
            "storage_counts": counts,
            "deleted_rows": None,
        }
        _write_project_deletion_journal(journal_dir, journal_path, journal)
        # The database remains authoritative until its own transaction
        # succeeds. The durable intent lets retries distinguish that failure
        # from a missing or unrelated project.
        deleted = context.story_store.delete_project(project_id)
        journal = {
            **journal,
            "state": "database_deleted",
            "project": project,
            "deleted_rows": deleted["deleted_rows"],
        }
        _write_project_deletion_journal(journal_dir, journal_path, journal)
    else:
        assert journal is not None
        paths, _current_counts = _project_deletion_storage(context, project_id)
        deleted = {
            "deleted": True,
            "id": project_id,
            "name": journal["project"].get("name", ""),
            "description": journal["project"].get("description", ""),
            # A crash after SQLite commit but before journal advancement leaves
            # the exact per-table row counts unknowable; None states that fact.
            "deleted_rows": journal.get("deleted_rows"),
        }

    # Validate every owned path before the first destructive filesystem call,
    # including on retries where SQLite no longer has a project row.
    paths, _current_counts = _project_deletion_storage(context, project_id)
    for target in paths.values():
        if target.exists():
            shutil.rmtree(target)

    counts = journal["storage_counts"]
    _scan_cache_invalidate()
    runtime.project_contexts.discard(context.vault_root, project_id)
    journal_path.unlink(missing_ok=True)
    try:
        journal_dir.rmdir()
    except OSError:
        # An empty operational directory left by an interrupted journal write
        # does not affect project data; keep deletion success observable.
        pass
    return {
        **deleted,
        "project_id": project_id,
        "documents_removed": counts["documents"],
        "storage_removed": True,
        "trash_documents_removed": counts["trash_documents"],
        "trash_removed": not paths["trash"].exists(),
        "deliveries_removed": counts["deliveries"],
        "project": journal["project"],
    }


def claim_project(runtime: Any, project_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    project = story_store_for_runtime(runtime, project_id).claim_project(
        name=data.get("name", ""),
        description=data.get("description", ""),
    )
    notes_dir_for_runtime(runtime, project["id"], create=True)
    return project
