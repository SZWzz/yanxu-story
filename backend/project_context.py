"""Project-scoped services for the current StoryIDE backend runtime.

The rebuild keeps one FastAPI application and one SQLite state database per
vault.  A ProjectContext only binds the current project id to that existing
runtime; it does not create a second StoryOS server or a second document tree.
"""

from __future__ import annotations

from pathlib import Path
from threading import RLock
from typing import Any, Dict, Tuple

from .story_state import StoryStateError, StoryStateStore


class ProjectContext:
    """Bind one project to the current note vault and Story state store."""

    def __init__(
        self,
        vault_root: str | Path,
        project_id: str = "default",
        *,
        default_project_id: str = "default",
    ) -> None:
        self.vault_root = Path(vault_root).expanduser().resolve()
        self.project_id = StoryStateStore._validate_project_id(project_id)
        self.default_project_id = StoryStateStore._validate_project_id(default_project_id)
        self._story_store = StoryStateStore(
            self.vault_root,
            project_id=self.project_id,
            default_project_id=self.default_project_id,
        )

    @property
    def state_dir(self) -> Path:
        """Return the vault-owned state directory used by all storage domains."""
        return self.story_store.state_dir

    @property
    def story_db_path(self) -> Path:
        """Return the authoritative story database path."""
        return self.story_store.db_path

    @property
    def agent_db_path(self) -> Path:
        """Return the vault-wide Agent database path.

        Rows remain separated by ``project_id`` inside this one database; a
        ProjectContext never derives a second per-project Agent file.
        """
        return self.story_store.agent_db_path

    @property
    def knowledge_db_path(self) -> Path:
        """Return the rebuildable vault-wide knowledge index path."""
        return self.story_store.knowledge_db_path

    @property
    def notes_root(self) -> Path:
        """Return the document root while preserving current project layout."""
        if self.project_id == self.default_project_id:
            return self.vault_root
        return self.vault_root / ".storyide" / "projects" / self.project_id / "notes"

    @property
    def story_store(self) -> StoryStateStore:
        return self._story_store

    def ensure_notes_root(self) -> Path:
        self.notes_root.mkdir(parents=True, exist_ok=True)
        return self.notes_root

    def schema_info(self) -> dict:
        return self.story_store.schema_info()

    def dry_run_migration(self) -> dict:
        return self.story_store.dry_run_migration()

    def backup_state(self, destination: str | Path) -> dict:
        return self.story_store.backup_to(destination)


class ProjectContextRegistry:
    """Cache project contexts without sharing mutable state between projects."""

    def __init__(self, *, default_project_id: str = "default") -> None:
        self.default_project_id = StoryStateStore._validate_project_id(default_project_id)
        self._contexts: Dict[Tuple[Path, str], ProjectContext] = {}
        self._lock = RLock()

    def get(self, vault_root: str | Path, project_id: str = "default") -> ProjectContext:
        root = Path(vault_root).expanduser().resolve()
        normalized_project_id = StoryStateStore._validate_project_id(project_id)
        key = (root, normalized_project_id)
        with self._lock:
            context = self._contexts.get(key)
            if context is None:
                context = ProjectContext(
                    root,
                    normalized_project_id,
                    default_project_id=self.default_project_id,
                )
                self._contexts[key] = context
            return context

    def clear(self) -> None:
        with self._lock:
            self._contexts.clear()

    def discard(self, vault_root: str | Path, project_id: str) -> None:
        """Forget one deleted project context without disturbing other projects."""
        root = Path(vault_root).expanduser().resolve()
        normalized_project_id = StoryStateStore._validate_project_id(project_id)
        with self._lock:
            self._contexts.pop((root, normalized_project_id), None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._contexts)


def context_for_runtime(runtime: Any, project_id: str | None = None) -> ProjectContext:
    """Resolve one context from an app-owned runtime and its vault registry."""

    return runtime.project_contexts.get(
        runtime.config["storage"]["notes_dir"],
        runtime.project_id if project_id is None else project_id,
    )


def story_store_for_runtime(runtime: Any, project_id: str | None = None) -> StoryStateStore:
    """Return a project store without recreating an unknown requested project."""

    store = context_for_runtime(runtime, project_id).story_store
    if project_id is not None and project_id != runtime.project_id:
        store.get_project(create_if_missing=False)
    return store


def notes_dir_for_runtime(
    runtime: Any,
    project_id: str | None = None,
    *,
    create: bool = False,
) -> str:
    """Resolve a document root only for a project present in the shared catalog."""

    effective_project_id = runtime.project_id if project_id is None else project_id
    catalog = context_for_runtime(runtime).story_store
    known_projects = {project["id"] for project in catalog.list_projects()}
    if effective_project_id not in known_projects:
        raise StoryStateError(f"project not found: {effective_project_id}")

    notes_root = context_for_runtime(runtime, effective_project_id).notes_root
    if create:
        notes_root.mkdir(parents=True, exist_ok=True)
    return str(notes_root)
