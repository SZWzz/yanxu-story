"""Internal provenance for tool results and policy-bound transcript branches.

Only hashes, stable source identities, relative paths, and the policy key are
stored here. Tool result bodies and provider credentials never enter this
metadata. Provider adapters serialize only message content, so this envelope
stays local to StoryIDE history.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from .agent_tool_workspace import workspace_path
from .project_text import inside_hidden_path, project_free_text_paths
from .story_state import StoryStateError

PROVENANCE_VERSION = 1
PROVENANCE_KEY = "storyide_source_provenance"

_PROJECT_TEXT_TOOLS = frozenset({"get_story_rules", "view_skill", "creative_workflow"})


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def policy_descriptor(
    *,
    purpose_applied: str,
    viewer_entity_id: str | None,
    story_position_id: str | None,
    reader_position_id: str | None = None,
    scope: str | None = None,
    chapter_id: str | None = None,
    context_version: int | None = None,
    work_scope: str | None = None,
    knowledge_mode: str | None = None,
    narration: str | None = None,
    task_policy_fingerprint: str | None = None,
) -> dict[str, str]:
    """Return the stable, non-secret identity of one knowledge-policy branch."""

    descriptor = {
        "purpose": str(purpose_applied or "unknown"),
        "scope": str(scope or "").strip().lower(),
        "viewer_entity_id": str(viewer_entity_id or ""),
        "story_position_id": str(story_position_id or ""),
        "reader_position_id": str(reader_position_id or story_position_id or ""),
        "chapter_id": str(chapter_id or ""),
    }
    # Preserve byte-for-byte legacy policy fingerprints. New v2 turns bind the
    # branch to the full server-resolved policy identity as well as the older
    # reader/position tuple.
    if context_version is not None and int(context_version) >= 2:
        descriptor.update(
            {
                "context_version": str(context_version),
                "work_scope": str(work_scope or ""),
                "knowledge_mode": str(knowledge_mode or ""),
                "narration": str(narration or "unspecified"),
                "task_policy_fingerprint": str(task_policy_fingerprint or ""),
            }
        )
    return descriptor


def policy_fingerprint(policy: Mapping[str, Any]) -> str:
    fields = (
        "purpose", "scope", "viewer_entity_id", "story_position_id", "reader_position_id", "chapter_id"
    )
    if "context_version" in policy:
        fields += (
            "context_version",
            "work_scope",
            "knowledge_mode",
            "narration",
            "task_policy_fingerprint",
        )
    return _fingerprint({key: str(policy.get(key) or "") for key in fields})


def policy_for_context(context: Any) -> dict[str, str]:
    """Resolve a policy descriptor from the server-owned tool context snapshot."""

    from .agent_tool_scope import resolve_turn_scope

    snapshot = dict(getattr(context, "context_snapshot", {}) or {})
    active = resolve_turn_scope(context.store, snapshot)
    return policy_descriptor(
        purpose_applied=active["purpose_applied"],
        viewer_entity_id=active.get("viewer_entity_id"),
        story_position_id=active.get("story_position_id"),
        reader_position_id=active.get("reader_position_id"),
        scope=active.get("scope"),
        chapter_id=snapshot.get("chapter_id"),
        context_version=snapshot.get("context_version"),
        work_scope=snapshot.get("work_scope"),
        knowledge_mode=snapshot.get("resolved_knowledge_mode") or snapshot.get("knowledge_mode"),
        narration=snapshot.get("narration"),
        task_policy_fingerprint=snapshot.get("policy_fingerprint"),
    )


def _walk_ids(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key in {"id", "record_id"} and isinstance(item, (str, int)):
                found.append(str(item))
            elif isinstance(item, (Mapping, list, tuple)):
                found.extend(_walk_ids(item))
            elif isinstance(item, str) and item.lstrip()[:1] in {"{", "["}:
                try:
                    embedded = json.loads(item)
                except (TypeError, json.JSONDecodeError):
                    continue
                found.extend(_walk_ids(embedded))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.extend(_walk_ids(item))
    return found


def _relative_path(context: Any, raw_path: Any) -> str:
    text = str(raw_path or "").strip()
    if not text:
        return ""
    try:
        _resolved, display = workspace_path(context, text)
        return display
    except (StoryStateError, OSError, ValueError):
        # Keep a normalized relative hint only; never preserve an absolute path
        # from model arguments in the history envelope.
        candidate = Path(text.replace("\\", "/"))
        return candidate.as_posix().lstrip("./") if not candidate.is_absolute() else ""


def _chapter_id_for_path(context: Any, relative_path: str) -> str:
    if not relative_path:
        return ""
    notes_root = Path(context.notes_root).expanduser().resolve(strict=False)
    workspace_root = Path(context.workspace_root or context.notes_root).expanduser().resolve(strict=False)
    candidate = (workspace_root / relative_path).resolve(strict=False)
    try:
        note_path = candidate.relative_to(notes_root).as_posix()
    except ValueError:
        return ""
    return str(context.store.chapter_id_by_note_path().get(note_path) or "")


def _source_hash(result: Any) -> str:
    """Hash the returned source payload without storing its contents."""

    return _fingerprint(result)


def _record_revision(store: Any, record_type: str, record_id: str) -> str:
    getter = getattr(store, f"get_{record_type}", None)
    if not callable(getter):
        return ""
    try:
        record = getter(record_id)
    except (StoryStateError, KeyError, ValueError):
        return ""
    return str(record.get("revision_id") or "") if isinstance(record, Mapping) else ""


def provenance_sources_current(
    store: Any,
    provenance: Mapping[str, Any],
    *,
    notes_root: str | Path | None = None,
    workspace_root: str | Path | None = None,
) -> bool:
    """Check whether the captured source revision still matches current data."""

    source_class = str(provenance.get("classification") or "")
    relative_path = str(provenance.get("relative_path") or "").strip()
    source_kind = str(provenance.get("source_revision_kind") or "")
    if source_class in {"workspace_file", "chapter_note", "project_free_text"}:
        if not relative_path or source_kind != "file_sha256" or not workspace_root:
            return False
        root = Path(workspace_root).expanduser().resolve(strict=False)
        candidate = (root / relative_path).resolve(strict=False)
        try:
            candidate.relative_to(root)
            if not candidate.is_file():
                return False
            current = hashlib.sha256(candidate.read_bytes()).hexdigest()
        except (OSError, ValueError):
            return False
        if current != str(provenance.get("source_revision") or ""):
            return False
        if source_class == "chapter_note":
            if not notes_root:
                return False
            try:
                note_path = candidate.relative_to(Path(notes_root).expanduser().resolve(strict=False)).as_posix()
            except ValueError:
                return False
            identity = provenance.get("source_identity")
            chapter_id = str(identity.get("chapter_id") or "") if isinstance(identity, Mapping) else ""
            return bool(chapter_id) and str(store.chapter_id_by_note_path().get(note_path) or "") == chapter_id
        return True

    identity = provenance.get("source_identity")
    voice = identity.get("voice_source") if isinstance(identity, Mapping) else None
    if voice is not None:
        from .story_style_compiler import visible_voice_names

        if not isinstance(voice, Mapping) or not isinstance(voice.get("ids"), list):
            return False
        try:
            with store.transaction():
                live = store.blueprint_service().current(voice["scope_key"])
                target = live["target_ref"]
                if (live["alignment"] == "external-change" or target["book_revision_id"] != voice["book_revision_id"]
                        or target["current_content_hash"] != voice["current_content_hash"]):
                    return False
                names = visible_voice_names(store, provenance["knowledge_policy"], voice["ids"])
                if len(names) != len(voice["ids"]):
                    return False
        except Exception:
            return False
    refs = identity.get("records") if isinstance(identity, Mapping) else None
    if isinstance(refs, list) and refs:
        for row in refs:
            if not isinstance(row, Mapping):
                return False
            expected = str(row.get("revision_id") or "")
            if not expected:
                return False
            current = _record_revision(
                store,
                str(row.get("record_type") or ""),
                str(row.get("record_id") or ""),
            )
            if current != expected:
                return False
    return True


def classify_tool_sources(
    context: Any,
    *,
    tool_name: str,
    tool_call_id: str,
    arguments: Mapping[str, Any] | None,
    result: Any,
) -> dict[str, Any]:
    """Classify the sources a tool returned using its actual call and result.

    Unrecognized results are explicitly ``unclassified``. They can only stay
    on their exact policy branch; a policy change causes the caller to replace
    the result with a neutral withheld message.
    """

    from .agent_tool_scope import _records_inside

    args = dict(arguments or {})
    payload = dict(result) if isinstance(result, Mapping) else result
    policy = policy_for_context(context)
    name = str(tool_name or "").strip()
    raw_path = payload.get("path") if isinstance(payload, Mapping) else None
    if not raw_path:
        raw_path = args.get("path")
    relative_path = _relative_path(context, raw_path)
    note_index = {
        str(path).replace("\\", "/"): str(chapter_id)
        for path, chapter_id in context.store.chapter_id_by_note_path().items()
    }
    raw_ids = _walk_ids(payload)
    bare_types = context.store.record_types_for_ids(raw_ids) if raw_ids else {}
    records = _records_inside(payload, note_index=note_index, bare_types=bare_types)
    record_refs = [
        {
            "record_type": kind,
            "record_id": ident,
            "revision_id": _record_revision(context.store, kind, ident),
        }
        for kind, ident in sorted(set(records))
    ]

    source_class = "unclassified"
    source_identity: dict[str, Any] = {}
    if name in {"read_file", "search_files", "list_directory", "view_skill"} or relative_path:
        source_class = "workspace_file"
        source_identity["relative_path"] = relative_path
        if relative_path:
            chapter_id = _chapter_id_for_path(context, relative_path)
            if chapter_id:
                source_class = "chapter_note"
                source_identity["chapter_id"] = chapter_id
            else:
                candidate = Path(context.workspace_root or context.notes_root).expanduser().resolve(strict=False) / relative_path
                hidden = project_free_text_paths(context.notes_root, context.workspace_root)
                if inside_hidden_path(candidate, hidden) or name in _PROJECT_TEXT_TOOLS:
                    source_class = "project_free_text"
    if record_refs:
        if source_class != "chapter_note":
            source_class = "story_records"
        source_identity["records"] = record_refs
    if name == "read_blueprint" and isinstance(payload, Mapping):
        # A material binding can hide a character without changing the entity revision.
        # Keep only IDs and the edition used by this read, never a name or card body.
        content = payload.get("content")
        cards = payload.get("onstage_voice_cards") or (
            content.get("character_voice_cards") if isinstance(content, Mapping) else None
        )
        ids = [row["entity_id"] for row in cards or () if isinstance(row, Mapping) and row.get("entity_id")]
        if isinstance(payload.get("characters"), Mapping):
            ids.extend(payload["characters"])
        if ids:
            target = payload.get("target") if isinstance(payload.get("target"), Mapping) else {}
            source_class = "story_records"
            source_identity["voice_source"] = {
                "scope_key": payload.get("scope_key"), "ids": list(dict.fromkeys(ids)),
                "current_content_hash": target.get("current_content_hash"),
                "book_revision_id": target.get("book_revision_id"),
            }
    if name in _PROJECT_TEXT_TOOLS:
        source_class = "project_free_text"
        source_identity.setdefault("relative_path", relative_path)
    if (name in {"creative_workflow", "read_chapter"} and isinstance(payload, Mapping)
            and context.context_snapshot.get("_workflow_context_version") == 1
            and not context.context_snapshot.get("_plot_phase") and policy["scope"] == "author"):
        # These reads combine live content and metadata. Retain just the
        # lookup key needed to compare the full result on the next author turn.
        chapter = payload.get("chapter")
        source_identity["workflow_read"] = {
            "session_id": context.session_id, "project_id": context.project_id,
            "workflow": payload.get("workflow"), "action": payload.get("action"),
            "chapter_id": chapter.get("id") if isinstance(chapter, Mapping) else None,
        }

    content_hash = _source_hash(payload)
    file_hash = ""
    if relative_path:
        candidate = Path(context.workspace_root or context.notes_root).expanduser().resolve(strict=False) / relative_path
        try:
            if candidate.is_file():
                file_hash = hashlib.sha256(candidate.read_bytes()).hexdigest()
        except OSError:
            file_hash = ""
    revision = file_hash or content_hash
    revision_kind = "file_sha256" if file_hash else "tool_result_sha256"
    if source_class == "unclassified":
        source_identity = {"kind": "unknown_tool_output"}

    return {
        "version": PROVENANCE_VERSION,
        "classification": source_class,
        "tool_name": name,
        "tool_call_id": str(tool_call_id or ""),
        "source_identity": source_identity,
        "relative_path": relative_path,
        "source_revision": revision,
        "source_revision_kind": revision_kind,
        "content_sha256": content_hash,
        "knowledge_policy": policy,
        "policy_fingerprint": policy_fingerprint(policy),
    }


def provenance_from_message(message: Mapping[str, Any]) -> Mapping[str, Any] | None:
    value = message.get(PROVENANCE_KEY)
    if isinstance(value, Mapping):
        return value
    details = message.get("details")
    if not isinstance(details, Mapping):
        return None
    value = details.get(PROVENANCE_KEY)
    return value if isinstance(value, Mapping) else None
