"""Application services for project catalog and lifecycle operations."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Mapping

from .project_context import context_for_runtime, notes_dir_for_runtime, story_store_for_runtime
from .story_state import StoryStateError
from .utils import _scan_cache_invalidate


def list_projects(runtime: Any) -> dict[str, Any]:
    catalog = story_store_for_runtime(runtime)
    projects = catalog.list_projects(ensure_default=False)
    visible = []
    unclaimed = []
    for project in projects:
        if bool(project.get("is_implicit")):
            if catalog.project_has_story_data(project["id"]):
                unclaimed.append({"id": project["id"], "has_story_data": True})
            continue
        visible.append(project)
    return {"projects": visible, "unclaimed_projects": unclaimed}


def create_project(runtime: Any, data: Mapping[str, Any]) -> dict[str, Any]:
    project = story_store_for_runtime(runtime).create_project(
        project_id=data.get("project_id", data.get("id", "")),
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


def delete_project(runtime: Any, project_id: str, data: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Delete one confirmed project and its project-owned files and caches."""

    if not isinstance(data, Mapping) or data.get("confirm") is not True:
        raise StoryStateError("project deletion requires confirm=true")
    context = context_for_runtime(runtime, project_id)
    project = context.story_store.get_project(create_if_missing=False)

    project_root = _project_storage_path(context, "projects", project_id)
    document_count = _project_file_count(project_root, area="projects")

    # Recycle-bin and delivery data live outside the notes tree but remain
    # part of this project's storage and must be removed with the project.
    removable: dict[str, tuple[Path, int]] = {}
    for area in ("trash", "deliveries"):
        target = _project_storage_path(context, area, project_id)
        removable[area] = (target, _project_file_count(target, area=area))

    # Preserve the established cleanup order: validate every storage path first,
    # remove database-owned rows atomically, then remove files and cache entries.
    deleted = context.story_store.delete_project(project_id)
    if project_root.exists():
        shutil.rmtree(project_root)
    for target, _count in removable.values():
        if target.exists():
            shutil.rmtree(target)
    _scan_cache_invalidate()
    runtime.project_contexts.discard(context.vault_root, project_id)
    return {
        **deleted,
        "project_id": project_id,
        "documents_removed": document_count,
        "storage_removed": True,
        "trash_documents_removed": removable["trash"][1],
        "trash_removed": not removable["trash"][0].exists(),
        "deliveries_removed": removable["deliveries"][1],
        "project": project,
    }


def claim_project(runtime: Any, project_id: str, data: Mapping[str, Any]) -> dict[str, Any]:
    project = story_store_for_runtime(runtime, project_id).claim_project(
        name=data.get("name", ""),
        description=data.get("description", ""),
    )
    notes_dir_for_runtime(runtime, project["id"], create=True)
    return project
