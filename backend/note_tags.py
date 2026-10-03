"""Note tag normalisation, frontmatter rewriting, and batch tag operations."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable, Sequence
from uuid import uuid4

from .document_service import DocumentService
from .story_state import StoryStateError
from .utils import get_note_content, get_notes_by_tag, parse_tags, validate_path_security


TAG_FIELD_RE = re.compile(r"^(?P<indent>\s*)tags\s*:\s*(?P<value>.*?)(?:\r?\n)?$")


TAG_LIST_ITEM_RE = re.compile(r"^\s*-\s+.+$")


TAG_BATCH_OPERATIONS = {"rename", "merge"}


def normalize_tag(value: Any) -> str:
    """Return the stable, user-facing tag value used by the current index."""

    text = str(value or "").strip()
    if text.startswith("#"):
        text = text[1:].strip()
    return text.casefold()


def normalize_tags(values: Iterable[Any]) -> list[str]:
    """Normalize tags deterministically while keeping one value per tag."""

    normalized = {normalize_tag(value) for value in values}
    normalized.discard("")
    return sorted(normalized)


def _content_fingerprint(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _frontmatter_bounds(lines: Sequence[str]) -> tuple[int, int] | None:
    if not lines or lines[0].strip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return 0, index
    return None


def _line_ending(content: str) -> str:
    return "\r\n" if "\r\n" in content else "\n"


def update_frontmatter_tags(content: str, tags: Iterable[Any]) -> str:
    """Update only the frontmatter ``tags`` field and preserve the body.

    A compact JSON array is valid YAML and is intentionally used for the
    rewritten field. Existing frontmatter keys and body text remain byte-for-
    byte unchanged apart from the replaced tags field.
    """

    normalized = normalize_tags(tags)
    newline = _line_ending(content)
    lines = content.splitlines(keepends=True)
    bounds = _frontmatter_bounds(lines)
    serialized = json.dumps(normalized, ensure_ascii=False)

    if bounds is None:
        prefix = f"---{newline}tags: {serialized}{newline}---{newline}{newline}"
        return prefix + content

    _start, end = bounds
    tag_line_index: int | None = None
    tag_indent = ""
    old_value = ""
    for index in range(1, end):
        match = TAG_FIELD_RE.match(lines[index])
        if match:
            tag_line_index = index
            tag_indent = match.group("indent")
            old_value = match.group("value").strip()
            break

    replacement = f"{tag_indent}tags: {serialized}{newline}"
    if tag_line_index is None:
        lines.insert(end, replacement)
        return "".join(lines)

    lines[tag_line_index] = replacement
    # If the old value was a YAML list, remove only its list-item lines. Do
    # not consume the next frontmatter key or the body delimiter.
    if not old_value:
        index = tag_line_index + 1
        while index < end and TAG_LIST_ITEM_RE.match(lines[index].rstrip("\r\n")):
            del lines[index]
            end -= 1
    return "".join(lines)


def update_note_tags(
    notes_root: str | Path,
    note_path: str,
    *,
    add: Iterable[Any] = (),
    remove: Iterable[Any] = (),
    expected_fingerprint: str | None = None,
    document_service: DocumentService | None = None,
    operation_id: str | None = None,
    operation_args_hash: str | None = None,
) -> dict[str, Any]:
    """Apply an author-confirmed single-note tag update safely."""

    root = Path(notes_root).expanduser().resolve()
    normalized_path = note_path.replace("\\", "/")
    if document_service is not None:
        if document_service.notes_root != root:
            raise StoryStateError("DocumentService belongs to a different project document root")
        normalized_path = document_service.normalize_path(note_path)
    normalized_add = sorted(set(normalize_tags(add)))
    normalized_remove = sorted(set(normalize_tags(remove)))
    stable_operation_id = operation_id or f"tag-update:{uuid4().hex}"
    args_hash = operation_args_hash
    if document_service is not None and args_hash is None:
        args_hash = document_service._operation_args_fingerprint(
            {
                "kind": "update_note_tags",
                "path": normalized_path,
                "add": normalized_add,
                "remove": normalized_remove,
                "expected_fingerprint": expected_fingerprint,
            }
        )
    if document_service is not None and args_hash is not None:
        replay = document_service.replay_operation(
            stable_operation_id,
            kind="save",
            path=normalized_path,
            args_hash=args_hash,
        )
        if replay is not None:
            recorded = replay.get("tag_result")
            if isinstance(recorded, dict):
                return recorded
            raise StoryStateError("tag operation replay result is unavailable")

    target = (root / note_path).resolve()
    if not validate_path_security(str(root), target) or target.suffix.lower() != ".md":
        raise StoryStateError("invalid note path")
    content = get_note_content(str(root), note_path)
    if content is None:
        raise StoryStateError("note not found")
    current_fingerprint = _content_fingerprint(content)
    if expected_fingerprint and expected_fingerprint != current_fingerprint:
        raise StoryStateError("content fingerprint conflict")

    current = set(normalize_tags(parse_tags(content)))
    current.update(normalized_add)
    current.difference_update(normalized_remove)
    next_tags = sorted(current)
    updated_content = update_frontmatter_tags(content, next_tags)
    changed = updated_content != content
    if changed:
        if document_service is None:
            raise StoryStateError("DocumentService is required to write note tags")
        tag_result = {
            "path": normalized_path,
            "tags": next_tags,
            "changed": True,
            "content_fingerprint": _content_fingerprint(updated_content),
            "previous_content_fingerprint": current_fingerprint,
        }
        document_service.save_path(
            normalized_path,
            updated_content,
            expected_fingerprint=current_fingerprint,
            operation_id=stable_operation_id,
            operation_args_hash=args_hash,
            author="author",
            operation_result_extra={"tag_result": tag_result},
        )
        return tag_result
    return {
        "path": normalized_path,
        "tags": next_tags,
        "changed": changed,
        "content_fingerprint": _content_fingerprint(updated_content),
        "previous_content_fingerprint": current_fingerprint,
    }


def _tag_batch_paths(notes_root: str | Path, source_tag: str, paths: Iterable[str] | None) -> list[str]:
    if paths is not None:
        return sorted({str(path).replace("\\", "/") for path in paths if str(path).strip()})
    return sorted(
        str(note.get("path", "")).replace("\\", "/")
        for note in get_notes_by_tag(str(notes_root), source_tag)
        if note.get("path")
    )


def _validate_tag_batch(operation: str, source_tag: Any, target_tag: Any) -> tuple[str, str]:
    if operation not in TAG_BATCH_OPERATIONS:
        raise StoryStateError("unsupported tag operation")
    source = normalize_tag(source_tag)
    target = normalize_tag(target_tag)
    if not source or not target:
        raise StoryStateError("from_tag and to_tag are required")
    if source == target:
        raise StoryStateError("from_tag and to_tag must differ")
    return source, target


def preview_tag_batch(
    notes_root: str | Path,
    *,
    operation: str,
    source_tag: Any,
    target_tag: Any,
    paths: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Build a deterministic, fingerprinted preview for rename/merge."""

    source, target = _validate_tag_batch(operation, source_tag, target_tag)
    root = Path(notes_root).expanduser().resolve()
    changes: list[dict[str, Any]] = []
    for path in _tag_batch_paths(root, source, paths):
        content = get_note_content(str(root), path)
        if content is None:
            raise StoryStateError(f"note not found: {path}")
        current_tags = normalize_tags(parse_tags(content))
        if source not in current_tags:
            continue
        next_tags = normalize_tags([target if tag == source else tag for tag in current_tags])
        updated_content = update_frontmatter_tags(content, next_tags)
        changes.append(
            {
                "path": path,
                "before_tags": current_tags,
                "after_tags": next_tags,
                "before_fingerprint": _content_fingerprint(content),
                "after_fingerprint": _content_fingerprint(updated_content),
            }
        )

    preview_payload = {
        "operation": operation,
        "from_tag": source,
        "to_tag": target,
        "changes": changes,
    }
    preview_id = hashlib.sha256(
        json.dumps(preview_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "preview_id": preview_id,
        "operation": operation,
        "from_tag": source,
        "to_tag": target,
        "changed_count": len(changes),
        "changes": changes,
        "paths": [change["path"] for change in changes],
    }


def apply_tag_batch(
    notes_root: str | Path,
    *,
    operation: str,
    source_tag: Any,
    target_tag: Any,
    preview_id: str,
    paths: Iterable[str] | None = None,
    document_service: DocumentService | None = None,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """Apply a batch only when the current files still match its preview."""
    batch_operation_id = operation_id or f"tag-batch:{preview_id}"
    batch_args_hash = None
    if document_service is not None:
        batch_args_hash = document_service._operation_args_fingerprint(
            {
                "kind": "tag_batch",
                "operation": operation,
                "source_tag": normalize_tag(source_tag),
                "target_tag": normalize_tag(target_tag),
                "preview_id": preview_id,
            }
        )
        replay = document_service.replay_operation(
            batch_operation_id,
            kind="tag_batch",
            path="@tag-batch",
            args_hash=batch_args_hash,
        )
        if replay is not None:
            recorded = replay.get("tag_batch_result")
            if isinstance(recorded, dict):
                return {**recorded, "replayed": True}
            raise StoryStateError("tag batch replay result is unavailable")

    preview = preview_tag_batch(
        notes_root,
        operation=operation,
        source_tag=source_tag,
        target_tag=target_tag,
        paths=paths,
    )
    if not preview_id or preview_id != preview["preview_id"]:
        raise StoryStateError("tag preview is stale")
    if preview["changes"] and document_service is None:
        raise StoryStateError("DocumentService is required to apply a tag batch")

    root = Path(notes_root).expanduser().resolve()
    if document_service is not None:
        begun = document_service.begin_journaled_operation(
            batch_operation_id,
            document_id=None,
            path="@tag-batch",
            kind="tag_batch",
            args_hash=batch_args_hash or "",
            intent={"preview": preview},
        )
        if begun["replayed"]:
            recorded = document_service.documents.operation_result(batch_operation_id) or {}
            result = recorded.get("tag_batch_result")
            if isinstance(result, dict):
                return {**result, "replayed": True}
            raise StoryStateError("tag batch replay result is unavailable")

    try:
        for change in preview["changes"]:
            before_tags = set(change["before_tags"])
            after_tags = set(change["after_tags"])
            result = update_note_tags(
                root,
                change["path"],
                add=sorted(after_tags - before_tags),
                remove=sorted(before_tags - after_tags),
                expected_fingerprint=change["before_fingerprint"],
                document_service=document_service,
                operation_id=(
                    f"{batch_operation_id}:{hashlib.sha256(change['path'].encode('utf-8')).hexdigest()}"
                ),
                operation_args_hash=(
                    document_service._operation_args_fingerprint(
                        {
                            "kind": "tag_batch_child",
                            "batch_args_hash": batch_args_hash,
                            "path": change["path"],
                        }
                    )
                    if document_service is not None
                    else None
                ),
            )
            if result["content_fingerprint"] != change["after_fingerprint"]:
                raise StoryStateError("tag update fingerprint mismatch")
    except Exception:
        if document_service is not None:
            document_service.finish_journaled_operation(
                batch_operation_id,
                "outcome_unknown",
                result={"intent": {"preview": preview}},
                error_code="tag_batch_interrupted",
            )
        raise

    result = {
        "preview_id": preview["preview_id"],
        "operation": preview["operation"],
        "from_tag": preview["from_tag"],
        "to_tag": preview["to_tag"],
        "changed_count": preview["changed_count"],
        "paths": preview["paths"],
        "replayed": False,
    }
    if document_service is not None:
        document_service.finish_journaled_operation(
            batch_operation_id,
            "applied",
            result={"intent": {"preview": preview}, "tag_batch_result": result},
        )
    return result
