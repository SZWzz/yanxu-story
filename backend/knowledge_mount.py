"""Bounded, project-local read access to the derived story knowledge index."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

from .story_rag import retrieve_story_context
from .story_rag_index_repository import INDEX_TABLES, RagIndexRepository
from .story_state import StoryStateError, StoryStateStore
from .vault_paths import validate_path_security


_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_SEARCH_RESULTS = 20
_MAX_OPEN_SOURCE_BYTES = 8 * 1024 * 1024
_MAX_OPEN_EXCERPT_BYTES = 8 * 1024


class KnowledgeMount:
    """Expose one project's knowledge search and exact-version source reads.

    The mount captures the current index generation and the turn's scope policy.
    It never carries a whole corpus into session history; each open is an explicit,
    fingerprint-checked read with a byte ceiling.
    """

    def __init__(
        self,
        *,
        store: StoryStateStore,
        notes_root: str | Path,
        project_id: str,
        scope_policy: Mapping[str, Any],
        read_capabilities: Iterable[str],
    ) -> None:
        requested_project = str(project_id or "").strip()
        if not requested_project or requested_project != store.project_id:
            raise StoryStateError("knowledge mount project does not match its Story store")
        capabilities = frozenset(str(item) for item in read_capabilities)
        if not capabilities <= {"search", "open"}:
            raise StoryStateError("knowledge mount contains an unsupported read capability")
        self.store = store
        self.notes_root = Path(notes_root).expanduser().resolve()
        self.project_id = requested_project
        self.scope_policy = dict(scope_policy)
        self.read_capabilities = capabilities
        self.repository = RagIndexRepository(store)
        self.source_generation = self._active_generation()

    def _active_generation(self) -> str | None:
        with self.repository.store._connect() as connection:
            names = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if "story_rag_index_heads" not in names:
                return None
            row = connection.execute(
                "SELECT active_generation FROM story_rag_index_heads WHERE project_id = ?",
                (self.project_id,),
            ).fetchone()
        value = str(row[0] or "").strip() if row is not None else ""
        return value or None

    def _require(self, capability: str) -> None:
        if capability not in self.read_capabilities:
            raise StoryStateError(f"knowledge mount does not grant {capability} access")

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        include_story_data: bool = False,
        exclude_paths: Iterable[Path] = (),
        provider_session_id: str = "",
    ) -> dict[str, Any]:
        self._require("search")
        text = str(query or "").strip()
        if not text or len(text) > 500:
            raise StoryStateError("knowledge search query must contain 1 to 500 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_SEARCH_RESULTS:
            raise StoryStateError(f"knowledge search limit must be between 1 and {_MAX_SEARCH_RESULTS}")
        result = retrieve_story_context(
            self.notes_root,
            self.store,
            text,
            limit=limit,
            include_story_data=bool(include_story_data),
            exclude_paths=exclude_paths,
            provider_session_id=provider_session_id,
        )
        if str(result.get("project_id") or "") != self.project_id:
            raise StoryStateError("knowledge search returned a different project")
        current_generation = self._active_generation()
        self.source_generation = current_generation
        for key in ("results", "story_results", "graph_results"):
            rows = result.get(key)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and str(row.get("type") or "") == "note":
                        row["source_generation"] = current_generation
                result[key] = rows[:limit]
        result["source_generation"] = current_generation
        result["mount"] = {
            "project_id": self.project_id,
            "source_generation": current_generation,
            "scope_policy": dict(self.scope_policy),
            "read_capabilities": sorted(self.read_capabilities),
        }
        return result

    def open(
        self,
        *,
        source_id: str,
        expected_fingerprint: str,
        expected_generation: str | None,
        max_bytes: int = 4_000,
        exclude_paths: Iterable[Path] = (),
    ) -> dict[str, Any]:
        self._require("open")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= _MAX_OPEN_EXCERPT_BYTES:
            raise StoryStateError(f"knowledge open limit must be between 1 and {_MAX_OPEN_EXCERPT_BYTES} bytes")
        expected_hash = str(expected_fingerprint or "").strip().lower()
        if not _FINGERPRINT_RE.fullmatch(expected_hash):
            raise StoryStateError("knowledge open requires a valid source fingerprint")
        requested_generation = str(expected_generation or "").strip() or None
        current_generation = self._active_generation()
        self.source_generation = current_generation
        normalized_source_id = str(source_id or "").strip()
        if not normalized_source_id.startswith("note:"):
            raise StoryStateError("knowledge open supports only mounted note sources")
        relative = normalized_source_id.removeprefix("note:").replace("\\", "/")
        relative_path = PurePosixPath(relative)
        if (
            relative_path.is_absolute()
            or not relative_path.parts
            or any(part in {"", ".", ".."} or part.startswith(".") for part in relative_path.parts)
            or relative_path.suffix.lower() != ".md"
        ):
            raise StoryStateError("knowledge source path is invalid")
        target = self.notes_root.joinpath(*relative_path.parts)
        try:
            resolved_target = target.resolve()
            hidden = any(
                resolved_target == Path(item).resolve()
                or Path(item).resolve() in resolved_target.parents
                for item in exclude_paths
            )
        except (OSError, RuntimeError):
            hidden = True
        if (
            target.is_symlink()
            or not target.is_file()
            or not validate_path_security(str(self.notes_root), target)
            or hidden
        ):
            return {
                "status": "unavailable",
                "code": "source_not_found",
                "project_id": self.project_id,
                "source_id": normalized_source_id,
                "source_generation": current_generation,
            }
        size = target.stat().st_size
        if size > _MAX_OPEN_SOURCE_BYTES:
            return {
                "status": "unavailable",
                "code": "source_too_large",
                "project_id": self.project_id,
                "source_id": normalized_source_id,
                "source_generation": current_generation,
                "total_bytes": size,
            }
        try:
            raw = target.read_bytes()
            content = raw.decode("utf-8")
        except (OSError, UnicodeError):
            return {
                "status": "unavailable",
                "code": "source_unreadable",
                "project_id": self.project_id,
                "source_id": normalized_source_id,
                "source_generation": current_generation,
            }
        current_hash = hashlib.sha256(raw).hexdigest()
        if requested_generation != current_generation or expected_hash != current_hash:
            return {
                "status": "stale",
                "code": "knowledge_source_stale",
                "project_id": self.project_id,
                "source_id": normalized_source_id,
                "expected_fingerprint": expected_hash,
                "current_fingerprint": current_hash,
                "expected_generation": requested_generation,
                "source_generation": current_generation,
            }
        excerpt = raw[:max_bytes].decode("utf-8", errors="ignore")
        excerpt_bytes = len(excerpt.encode("utf-8"))
        return {
            "status": "opened",
            "project_id": self.project_id,
            "source_id": normalized_source_id,
            "id": normalized_source_id,
            "path": relative_path.as_posix(),
            "source_generation": current_generation,
            "source_revision": current_hash,
            "content_fingerprint": current_hash,
            "total_bytes": len(raw),
            "excerpt_bytes": excerpt_bytes,
            "partial": excerpt_bytes < len(raw),
            "scope_policy": dict(self.scope_policy),
            "excerpt": excerpt,
        }


__all__ = ["KnowledgeMount"]
