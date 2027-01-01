"""Rebind a project copy without rewriting the author's prose or granting its source's identity."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .path_safety import is_link_or_junction
from .story_backup import BackupError
from .story_commit_delta import (
    DELTA_ENCODING,
    KEYFRAME_ENCODING,
    apply_snapshot_delta,
    compute_snapshot_delta,
    encode_delta_payload,
    encode_full_snapshot,
)
from .story_commit_repository import _resolve_commit_snapshot
from .story_material_sync import MATERIAL_DOCUMENTS
from .story_plot_backup import remap_blueprint_content
from .story_project_repository import _normalize_drafting_cadence_mode, _normalize_publication
from .story_rule_documents import STORY_MARKER_RE, _top_level_story_marker_indices, story_rule_document_paths
from .story_state_base import StoryStateError

_DOCUMENT_RECORDS = {"entity", "relationship", "fact", "thread"}


def rebind_document_markers(notes: Path, ids: dict[str, str]) -> None:
    """Change only structural lines of known documents in the extracted, disposable tree."""
    if not ids:
        return
    documents = {path: _DOCUMENT_RECORDS for path in story_rule_document_paths(notes)}
    for kind in ("material_extension", "material_field"):
        documents[notes / MATERIAL_DOCUMENTS[kind]] = {kind}
    for path, kinds in documents.items():
        if is_link_or_junction(path):
            raise BackupError("invalid linked document in project copy")
        if not path.is_file():
            continue
        original = path.read_bytes()
        if b"storyide:" not in original.lower():
            continue
        text = original.decode("utf-8", errors="surrogateescape")
        lines = text.splitlines(keepends=True)
        markers = _top_level_story_marker_indices(text)
        positions = {index for indices in markers.values() for index in indices}
        block = ""
        owner = ""
        for index, line in enumerate(lines):
            if index in positions:
                marker = STORY_MARKER_RE.match(line)
                if not marker:
                    continue
                block, owner = marker["kind"].lower(), marker["id"]
                if block in kinds and owner in ids:
                    start, end = marker.span("id")
                    lines[index] = line[:start] + ids[owner] + line[end:]
                continue
            if block not in kinds:
                continue
            if block == "material_extension" and owner in ids and line.rstrip("\r\n") == "- 条目ID：" + owner:
                lines[index] = line.replace(owner, ids[owner], 1)
            elif (block == "material_extension" and line.startswith("- 属性值：")
                  and index and lines[index - 1].rstrip("\r\n") == "- 属性类型：reference"):
                old = line.removeprefix("- 属性值：").rstrip("\r\n")
                if old in ids:
                    lines[index] = line.replace(old, ids[old], 1)
            elif block == "material_field" and line.startswith("- 私有归属："):
                old = line.removeprefix("- 私有归属：").rstrip("\r\n")
                if old in ids:
                    lines[index] = line.replace(old, ids[old], 1)
        result = "".join(lines).encode("utf-8", errors="surrogateescape")
        if result != original:
            path.write_bytes(result)


def rebind_entry_key(key: str, ids: dict[str, str]) -> str:
    kind, _, record = key.partition(":")
    if kind in _DOCUMENT_RECORDS and record in ids:
        return kind + ":" + ids[record]
    return key


def copy_project_preferences(src: sqlite3.Connection, dst: sqlite3.Connection, source: str, target: str) -> None:
    # Only author-owned settings transfer. The project registry owns onboarding and workspace identity.
    row = src.execute("SELECT * FROM projects WHERE id = ?", (source,)).fetchone()
    if row is None:
        return
    settings = dict(row)
    dst.execute(
        "UPDATE projects SET publication_json = ?, drafting_cadence_mode = ? WHERE id = ?",
        (
            json.dumps(_normalize_publication(settings.get("publication_json")), ensure_ascii=False),
            _normalize_drafting_cadence_mode(settings.get("drafting_cadence_mode")),
            target,
        ),
    )


class ProjectCopyBindings:
    """Apply the same reference rules to live records and resolved historical snapshots."""

    def __init__(self, src: sqlite3.Connection, dst: sqlite3.Connection, source: str, target: str, ids: dict[str, str]):
        self.src = src
        self.source = source
        self.target = target
        self.ids = ids
        self.previous_id = ""
        self.previous: dict[str, Any] | None = None
        source_project = src.execute("SELECT name FROM projects WHERE id = ?", (source,)).fetchone()
        self.original_name = source_project[0] if source_project else None
        cursor = dst.execute("SELECT * FROM projects WHERE id = ?", (target,))
        self.project = dict(zip([col[0] for col in cursor.description], cursor.fetchone() or ()))

    def rebind_record(self, record: dict[str, Any]) -> dict[str, Any]:
        result = {key: self._rebind(item, key) for key, item in record.items()}
        # Text and choice values can literally equal a record ID. Only a reference
        # field stores its link twice, once in the index and once in the editor value.
        target = record.get("target_entity_id")
        if isinstance(target, str) and target in self.ids and "value_json" in record:
            try:
                original = json.loads(record["value_json"])
            except (TypeError, ValueError) as exc:
                raise BackupError("invalid reference field in project copy") from exc
            if original == target:
                result["value_json"] = json.dumps(self.ids[target], ensure_ascii=False)
        return result

    def _rebind(self, value: Any, field: str = "") -> Any:
        if isinstance(value, list):
            return [self._rebind(item, field) for item in value]
        if isinstance(value, dict):
            return self.rebind_record(value)
        if not isinstance(value, str):
            return value
        if field == "project_id":
            return self.target if value == self.source else value
        if field in ("entry_key", "source_entry_key"):
            return rebind_entry_key(value, self.ids)
        if field == "scope_key" and value.startswith("chapter:"):
            chapter = value.removeprefix("chapter:")
            return "chapter:" + self.ids.get(chapter, chapter)
        if field == "id" or field.endswith(("_id", "_ids")):
            return self.ids.get(value, value)
        if field != "value_json" and field.endswith("_json") and value.lstrip().startswith(("{", "[")):
            try:
                data = json.loads(value)
            except ValueError:
                return value
            updated = self._rebind(data, field.removesuffix("_json"))
            if updated != data:
                return json.dumps(updated, ensure_ascii=False)
        return value

    def _snapshot(self, row: sqlite3.Row) -> dict[str, Any]:
        before = _resolve_commit_snapshot(self.src, self.source, row)
        if not isinstance(before.get("project"), dict) or before["project"].get("id") != self.source:
            raise BackupError("version does not belong to the archived project")
        after = self._rebind(before)
        project = after["project"]
        project["id"] = self.target
        if project.get("name") == self.original_name and self.project.get("name"):
            project["name"] = self.project["name"]
        for key in ("created_at", "updated_at", "onboarding_instance", "onboarding_fresh", "is_implicit"):
            if key in project and key in self.project:
                project[key] = self.project[key]
        for old, new in zip(before.get("blueprint_revisions", []), after.get("blueprint_revisions", [])):
            columns = list(old)
            values = list(new.values())
            remap_blueprint_content(columns, list(old.values()), values, self.ids)
            new.update(zip(columns, values))
        return after

    def encode_version(self, row: sqlite3.Row) -> tuple[bytes, str]:
        try:
            current = self._snapshot(row)
            raw = encode_full_snapshot(current)
            encoding = KEYFRAME_ENCODING
            if (row["snapshot_encoding"] == DELTA_ENCODING and self.previous is not None
                    and self.previous_id == row["parent_id"]):
                delta = compute_snapshot_delta(self.previous, current, base_id=self.ids.get(self.previous_id, self.previous_id))
                compressed = encode_delta_payload(delta)
                if len(compressed) < len(raw) and apply_snapshot_delta(self.previous, delta) == current:
                    raw, encoding = compressed, DELTA_ENCODING
        except (KeyError, TypeError, ValueError, StoryStateError) as exc:
            raise BackupError("cannot rebind an invalid project version") from exc
        self.previous_id = row["id"]
        self.previous = current
        return raw, encoding
