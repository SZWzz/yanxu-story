"""Resolve a turn's work target and knowledge policy on the server.

The resolver is intentionally small: it does not prepare sources or grant
write authority. It converts the author's request into the existing author/POV
scope consumed by the visibility and tool layers, while freezing a stable
policy identity for previews, checkpoints, and history branches.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Mapping

from .story_state import StoryStateStore

__all__ = ["AgentTaskPolicyError", "ResolvedTaskPolicy", "resolve_task_policy"]


class AgentTaskPolicyError(ValueError):
    """A caller-selected target or knowledge mode cannot be safely resolved."""

    def __init__(self, code: str, message: str) -> None:
        self.code = str(code or "task_policy_invalid")
        super().__init__(message)


@dataclass(frozen=True)
class ResolvedTaskPolicy:
    context_version: int
    work_scope: str
    requested_knowledge_mode: str
    knowledge_mode: str
    viewer_entity_id: str | None
    viewer_entity_source: str
    chapter_id: str | None
    story_position_id: str | None
    reader_position_id: str | None
    narration: str
    requires_context: bool
    policy_fingerprint: str

    @property
    def scope(self) -> str:
        """Compatibility scope used by the current context/tool policy layer."""

        return "pov" if self.knowledge_mode == "character" else "author"

    def as_context(self) -> dict[str, Any]:
        return {
            "context_version": self.context_version,
            "work_scope": self.work_scope,
            "knowledge_mode": self.requested_knowledge_mode,
            "resolved_knowledge_mode": self.knowledge_mode,
            "scope": self.scope,
            "viewer_entity_id": self.viewer_entity_id or "",
            "viewer_entity_source": self.viewer_entity_source,
            "chapter_id": self.chapter_id or "",
            "story_position_id": self.story_position_id or "",
            "reader_position_id": self.reader_position_id or "",
            "narration": self.narration,
            "requires_context": self.requires_context,
            "policy_fingerprint": self.policy_fingerprint,
        }


_KNOWLEDGE_MODES = frozenset({"author", "character", "inherit"})
_NARRATIONS = frozenset({"unspecified", "first_person", "third_person_limited", "omniscient"})
_WRITING_WORKFLOWS = frozenset({"continue_chapter", "rewrite_selection"})


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _chapter_pov(store: StoryStateStore, chapter_id: str | None) -> tuple[str | None, str]:
    if not chapter_id:
        return None, ""
    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        raise AgentTaskPolicyError("context_stale", "the selected chapter is unavailable; refresh the target")
    viewer_id = _clean(chapter.get("pov_entity_id")) or None
    if viewer_id is None:
        return None, ""
    viewer = store.get_entity(viewer_id)
    if viewer is None or _clean(viewer.get("kind")) != "character":
        raise AgentTaskPolicyError("viewer_unavailable", "the chapter's selected character is unavailable")
    return viewer_id, "chapter_pov"


def resolve_task_policy(
    store: StoryStateStore,
    request_context: Mapping[str, Any] | None,
    target: Mapping[str, Any] | None,
    workflow: str,
    *,
    legacy: bool = False,
) -> ResolvedTaskPolicy:
    """Resolve one turn's policy without trusting a client-provided identity.

    New turns with no explicit knowledge mode default to author access, except
    chapter continuation and selection rewrite, which inherit the server-owned
    target POV when one exists. Historical turns can set ``legacy=True`` to
    preserve their stored scope semantics rather than being silently widened.
    """

    context = dict(request_context or {})
    target_value = dict(target or {})
    version = context.get("context_version", 2 if not legacy else 1)
    try:
        context_version = int(version)
    except (TypeError, ValueError) as exc:
        raise AgentTaskPolicyError("context_invalid", "context_version must be an integer") from exc
    if context_version not in {1, 2}:
        raise AgentTaskPolicyError("context_invalid", "unsupported task context version")

    chapter_id = (
        _clean(target_value.get("chapter_id"))
        or _clean(context.get("chapter_id"))
        or _clean(target_value.get("target_chapter_id"))
        or None
    )
    target_selection = context.get("target_selection")
    if not chapter_id and isinstance(target_selection, Mapping) and _clean(target_selection.get("kind")) == "chapter":
        chapter_id = _clean(target_selection.get("id")) or None
    if chapter_id and store.get_chapter(chapter_id) is None:
        raise AgentTaskPolicyError("context_stale", "the selected chapter is unavailable; refresh the target")

    selection = context.get("selection")
    has_selection = isinstance(selection, Mapping) and bool(
        _clean(selection.get("document_id"))
        and _clean(selection.get("fingerprint"))
        and isinstance(selection.get("start"), int)
        and isinstance(selection.get("end"), int)
    )
    requested_work_scope = _clean(context.get("work_scope")).lower()
    derived_work_scope = "selection" if has_selection else "chapter" if chapter_id else "project"
    work_scope = requested_work_scope or derived_work_scope
    if work_scope not in {"project", "chapter", "selection"}:
        raise AgentTaskPolicyError("context_invalid", "unsupported work scope")
    if work_scope == "chapter" and not chapter_id:
        raise AgentTaskPolicyError("target_required", "chapter work requires a chapter target")
    if work_scope == "selection" and not has_selection:
        raise AgentTaskPolicyError("target_required", "selection work requires a version-bound document selection")

    raw_mode = _clean(context.get("knowledge_mode")).lower()
    explicit_knowledge_mode = bool(raw_mode)
    legacy_scope = _clean(context.get("scope")).lower()
    if raw_mode:
        requested_mode = raw_mode
    elif legacy_scope:
        requested_mode = {"author": "author", "project": "author", "pov": "character"}.get(legacy_scope, "")
        if not requested_mode:
            raise AgentTaskPolicyError("context_invalid", "unsupported legacy context scope")
    elif legacy:
        # Historical chapter turns with no stored scope remain strict POV
        # requests. A project-level turn has no POV target and keeps the old
        # author-facing default instead of becoming impossible to resume.
        requested_mode = "character" if chapter_id else "author"
    elif str(workflow or "").strip() in _WRITING_WORKFLOWS and chapter_id:
        requested_mode = "inherit"
    else:
        requested_mode = "author"
    if requested_mode not in _KNOWLEDGE_MODES:
        raise AgentTaskPolicyError("context_invalid", "unsupported knowledge mode")

    viewer_id: str | None = None
    viewer_source = ""
    if requested_mode == "character":
        viewer_id = _clean(context.get("viewer_entity_id")) or None
        if not viewer_id:
            # The v2 command is deliberately explicit: choosing character mode
            # without a character must stop before dispatch. Older `scope=pov`
            # turns instead inherited their chapter's POV, matching the legacy
            # preview behavior while retaining the strict character boundary.
            if explicit_knowledge_mode:
                raise AgentTaskPolicyError("viewer_required", "choose a character for this POV task")
            viewer_id, viewer_source = _chapter_pov(store, chapter_id)
            if not viewer_id:
                raise AgentTaskPolicyError("viewer_required", "choose a character for this POV task")
        else:
            expected_source = _clean(context.get("viewer_entity_source"))
            if expected_source == "chapter_pov":
                target_viewer, _target_source = _chapter_pov(store, chapter_id)
                if target_viewer != viewer_id:
                    raise AgentTaskPolicyError(
                        "context_stale",
                        "the target chapter's POV changed while this turn was queued",
                    )
                viewer_source = "chapter_pov"
            else:
                viewer_source = "caller"
        viewer = store.get_entity(viewer_id)
        if viewer is None or _clean(viewer.get("kind")) != "character":
            raise AgentTaskPolicyError("viewer_unavailable", "the selected character is unavailable in this project")
    elif requested_mode == "inherit":
        viewer_id, viewer_source = _chapter_pov(store, chapter_id)
        resolved_mode = "character" if viewer_id else "author"
    else:
        resolved_mode = "author"
    if requested_mode == "character":
        resolved_mode = "character"

    story_position_id = _clean(context.get("story_position_id")) or None
    reader_position_id = _clean(context.get("reader_position_id")) or story_position_id
    narration = _clean(context.get("narration")).lower() or "unspecified"
    if narration not in _NARRATIONS:
        raise AgentTaskPolicyError("context_invalid", "unsupported narration mode")
    requires_context = bool(
        workflow
        or has_selection
        or context.get("source_ids")
        or context.get("excluded_source_ids")
    )
    descriptor = {
        "context_version": context_version,
        "project_id": store.project_id,
        "work_scope": work_scope,
        "requested_knowledge_mode": requested_mode,
        "knowledge_mode": resolved_mode,
        "viewer_entity_id": viewer_id or "",
        "viewer_entity_source": viewer_source,
        "chapter_id": chapter_id or "",
        "story_position_id": story_position_id or "",
        "reader_position_id": reader_position_id or "",
        "narration": narration,
        "workflow": str(workflow or ""),
        "target_selection": dict(target_selection) if isinstance(target_selection, Mapping) else {},
        "selection_fingerprint": _clean(selection.get("fingerprint")) if has_selection else "",
    }
    encoded = json.dumps(descriptor, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return ResolvedTaskPolicy(
        context_version=context_version,
        work_scope=work_scope,
        requested_knowledge_mode=requested_mode,
        knowledge_mode=resolved_mode,
        viewer_entity_id=viewer_id,
        viewer_entity_source=viewer_source,
        chapter_id=chapter_id,
        story_position_id=story_position_id,
        reader_position_id=reader_position_id,
        narration=narration,
        requires_context=requires_context,
        policy_fingerprint=hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
    )
