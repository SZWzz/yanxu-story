"""Application services for project catalog and lifecycle operations."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Mapping

from .agent_database import delete_agent_project_rows
from .knowledge_store import delete_project_rows as delete_knowledge_project_rows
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


def _project_tallies(
    connection: Any,
    project_id: str,
    agent_connection: Any | None = None,
) -> dict[str, int]:
    """目录里那两个数字：对话数（全部，不分归档）与文稿数（不含回收区）。

    项目切换器与左栏的「对话 N」「文稿 N」都要这两个数，而且必须是**服务端**算的：
    前端只知道当前分页里那几条，拿它当总数就是把“这一页有 3 条”说成“一共有 3 个对话”。
    """

    conversations = 0
    if agent_connection is not None and _table_exists(agent_connection, "agent_v2_sessions"):
        conversations = int(
            agent_connection.execute(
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


def _table_count(connection: Any, table: str, project_id: str) -> int:
    if not _table_exists(connection, table):
        return 0
    return int(
        connection.execute(
            f"SELECT COUNT(*) AS total FROM {table} WHERE project_id = ?", (project_id,)
        ).fetchone()["total"]
    )


def _blueprint_overview(connection: Any, project_id: str) -> dict[str, Any]:
    if not _table_exists(connection, "story_blueprint_heads"):
        return {"book_adopted": False, "chapters_adopted": 0}
    book = connection.execute(
        "SELECT current_revision_id FROM story_blueprint_heads "
        "WHERE project_id = ? AND scope_key = 'book'",
        (project_id,),
    ).fetchone()
    chapters = connection.execute(
        "SELECT COUNT(*) AS total FROM story_blueprint_heads "
        "WHERE project_id = ? AND scope_key LIKE 'chapter:%' AND current_revision_id IS NOT NULL",
        (project_id,),
    ).fetchone()
    return {
        "book_adopted": bool(book and book["current_revision_id"]),
        "chapters_adopted": int(chapters["total"]),
    }


def project_overview(runtime: Any, project_id: str | None = None) -> dict[str, Any]:
    """Project metadata plus read-only counts for the Settings → 项目 page."""

    store = story_store_for_runtime(runtime, project_id)
    project = store.get_project(create_if_missing=project_id is None)
    agent_connection_scope = (
        store._open_agent_connection()  # noqa: SLF001 - session counts have a separate owner
        if store.agent_db_path.is_file()
        else nullcontext(None)
    )
    with store._connect() as connection, agent_connection_scope as agent_connection:
        counts = _project_tallies(connection, store.project_id, agent_connection)
        for table in ("chapters", "entities", "relationships", "facts", "threads"):
            counts[table] = _table_count(connection, table, store.project_id)
        blueprint = _blueprint_overview(connection, store.project_id)
    return {
        "id": project["id"],
        "name": project["name"],
        "description": project["description"],
        "is_implicit": bool(project.get("is_implicit")),
        "publication": project.get("publication") or {
            "title": "",
            "author": "",
            "description": "",
            "language": "zh-CN",
            "cover_path": "",
        },
        "drafting_cadence_mode": project.get("drafting_cadence_mode", "single_polish"),
        "created_at": project.get("created_at"),
        "updated_at": project.get("updated_at"),
        "counts": counts,
        "blueprint": blueprint,
    }


def list_projects(runtime: Any) -> dict[str, Any]:
    catalog = story_store_for_runtime(runtime)
    projects = catalog.list_projects(ensure_default=False)
    visible = []
    unclaimed = []
    agent_connection_scope = (
        catalog._open_agent_connection()  # noqa: SLF001 - session counts have a separate owner
        if catalog.agent_db_path.is_file()
        else nullcontext(None)
    )
    with catalog._connect() as connection, agent_connection_scope as agent_connection:
        for project in projects:
            if bool(project.get("is_implicit")):
                if catalog.project_has_story_data(project["id"]):
                    unclaimed.append(
                        {
                            "id": project["id"],
                            "has_story_data": True,
                            **_project_tallies(connection, project["id"], agent_connection),
                        }
                    )
                continue
            visible.append(
                {**project, **_project_tallies(connection, project["id"], agent_connection)}
            )
    # 桌面版与浏览器版用同一个目录响应显示工作区位置：前端不必为了「项目会建在哪」
    # 再发一次请求，也不可能把一个与后端不同的路径说成当前工作区。
    return {
        "projects": visible,
        "unclaimed_projects": unclaimed,
        "workspace_root": str(runtime.vault_root),
    }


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
        or value.get("state") not in {
            "prepared",
            "story_deleted",
            "agent_deleted",
            "simulation_deleted",
            "knowledge_deleting",
            "knowledge_deleted",
            "database_deleted",
        }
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


def _delete_goal_project_rows(state_dir: Path, project_id: str) -> None:
    """Purge one project's rows from the vault-level goal and goal-evidence databases."""
    from .sqlite_support import open_writable
    from .vault_storage_registry import goal_cleanup_specs

    for filename, tables in goal_cleanup_specs():
        db_path = state_dir / filename
        if not db_path.is_file():
            continue
        conn = open_writable(db_path, timeout=30, isolation_level=None)
        try:
            existing = {
                str(row[0])
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            for table in tables:
                if table in existing:
                    conn.execute(f"DELETE FROM {table} WHERE namespace = ?", (project_id,))
            conn.commit()
        finally:
            conn.close()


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
    """Delete a project across its databases and files with a durable retry log."""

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
        if journal is None:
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
        elif journal["state"] != "prepared":
            raise StoryStateError("project deletion is pending; retry deletion before reusing this id")

        # The Story transaction is the first database step. If the process
        # stops before the next journal write, retry sees the missing catalog
        # row and records an unknown count honestly.
        if journal["state"] == "prepared":
            deleted = context.story_store.delete_project(project_id)
            journal = {**journal, "state": "story_deleted", "deleted_rows": deleted["deleted_rows"]}
            _write_project_deletion_journal(journal_dir, journal_path, journal)
    else:
        assert journal is not None
        paths, _current_counts = _project_deletion_storage(context, project_id)
        deleted = {
            "deleted": True,
            "id": project_id,
            "name": journal["project"].get("name", ""),
            "description": journal["project"].get("description", ""),
            "deleted_rows": journal.get("deleted_rows"),
        }
        if journal["state"] in {"prepared", "story_deleted"}:
            journal = {
                **journal,
                "state": "story_deleted",
                # Agent rows may also have been committed before a crash that
                # left the file journal one phase behind.
                "deleted_rows": None,
            }
            _write_project_deletion_journal(journal_dir, journal_path, journal)

    assert journal is not None
    if journal["state"] == "story_deleted":
        agent_rows = delete_agent_project_rows(context.agent_db_path, project_id)
        deleted_rows = journal.get("deleted_rows")
        if isinstance(deleted_rows, dict):
            # Migrated legacy tables can remain in story.sqlite3 as a read-only
            # source; counts here describe the active Agent database.
            deleted_rows = {**deleted_rows, **agent_rows}
        journal = {**journal, "state": "agent_deleted", "deleted_rows": deleted_rows}
        _write_project_deletion_journal(journal_dir, journal_path, journal)
    knowledge_delete_started_here = False
    if journal["state"] == "agent_deleted":
        from .agent_environment import AgentEnvironment, DEFAULT_AGENT_ENV_ID

        notes_root = context_for_runtime(runtime, project_id).notes_root
        sim_store = getattr(getattr(runtime, "simulation_store", None), "delete_project", None)
        if sim_store is None:
            from .agent_simulations import simulation_store_for_runtime
            sim_store = simulation_store_for_runtime(runtime).delete_project
        simulation_rows = sim_store(project_id)
        env_root = notes_root / ".storyide"
        default_env = AgentEnvironment(notes_root, DEFAULT_AGENT_ENV_ID)
        if project_id != "default" and default_env.root.is_dir() and not default_env.root.is_symlink():
            shutil.rmtree(default_env.root)
        custom_root = env_root / "agents"
        if custom_root.is_dir() and not custom_root.is_symlink():
            shutil.rmtree(custom_root)
        deleted_rows = journal.get("deleted_rows")
        if isinstance(deleted_rows, dict):
            deleted_rows = {**deleted_rows, **simulation_rows}
        journal = {
            **journal,
            "state": "simulation_deleted",
            "deleted_rows": deleted_rows,
        }
        _write_project_deletion_journal(journal_dir, journal_path, journal)
    if journal["state"] == "simulation_deleted":
        journal = {**journal, "state": "knowledge_deleting"}
        _write_project_deletion_journal(journal_dir, journal_path, journal)
        knowledge_delete_started_here = True
    if journal["state"] == "knowledge_deleting":
        knowledge_rows = delete_knowledge_project_rows(context.knowledge_db_path, project_id)
        _delete_goal_project_rows(context.state_dir, project_id)
        deleted_rows = journal.get("deleted_rows")
        if not knowledge_delete_started_here:
            # A crash may have committed the Knowledge cleanup before its journal
            # update. The replay remains safe, but its exact earlier row count is unknown.
            deleted_rows = None
        elif isinstance(deleted_rows, dict):
            deleted_rows = {**deleted_rows, **knowledge_rows}
        journal = {
            **journal,
            "state": "knowledge_deleted",
            "deleted_rows": deleted_rows,
        }
        _write_project_deletion_journal(journal_dir, journal_path, journal)
    if journal["state"] == "knowledge_deleted":
        journal = {**journal, "state": "database_deleted"}
        _write_project_deletion_journal(journal_dir, journal_path, journal)
    if "deleted" not in locals():
        deleted = {
            "deleted": True,
            "id": project_id,
            "name": journal["project"].get("name", ""),
            "description": journal["project"].get("description", ""),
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
        "deleted_rows": journal.get("deleted_rows"),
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
