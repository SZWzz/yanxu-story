"""Author-facing comparison rows, independent of how version snapshots are stored."""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping

from .story_commit_protocol import ENTITY_PROFILE_AND_RESOURCE_TABLES

_Row = dict[str, Any]
_Snapshot = Mapping[str, Any]

_REISSUED_ON_RESTORE = frozenset(("entities", "relationships", "facts", "threads", "chapters"))

_KEYS = {
    "blueprint_heads": ("scope_key",),
    "material_preferences": ("entity_id",),
    "material_tags": ("entity_id", "normalized_label"),
    "material_bindings": ("entity_id",),
    "material_options": ("field_id", "id"),
    "material_field_bindings": ("entity_id", "field_id"),
    "material_values": ("entity_id", "field_id"),
}


def _identity(*parts: str) -> str:
    # User-defined labels may themselves contain separators.
    return parts[0] if len(parts) == 1 else json.dumps(parts, ensure_ascii=False, separators=(",", ":"))


def _rows(snapshot: _Snapshot, name: str) -> Iterable[_Row]:
    if name == "entity_profiles":
        for table in ENTITY_PROFILE_AND_RESOURCE_TABLES:
            if table.endswith("_profiles"):
                for row in snapshot.get(table, []):
                    yield {**row, "id": _identity(table, row["entity_id"]), "profile_kind": table}
        return
    if name == "time_settings":
        if snapshot.get(name):
            yield {**snapshot[name], "id": "time_settings"}
        return
    keys = _KEYS.get(name, ("id",))
    for row in snapshot.get(name, []):
        projected = {**row, "id": _identity(*(row[key] for key in keys))}
        if name == "material_values":
            try:
                projected["value"] = json.loads(row["value_json"])
            except (TypeError, ValueError):
                projected["value"] = row["value_json"]
            del projected["value_json"]
        yield projected


def _label_rows(rows: Iterable[_Row], snapshot: _Snapshot) -> None:
    fields = {row["id"]: row["label"] for row in snapshot.get("material_fields", [])}
    for row in rows:
        if label := fields.get(row.get("field_id")):
            row["field_label"] = label


def compare_version_rows(store: Any, name: str, base: _Snapshot, target: _Snapshot) -> _Row:
    """Use project-local keys and attach field labels after comparing, so a rename counts only once."""
    diff = store._diff_collection(_rows(base, name), _rows(target, name))
    if name in _REISSUED_ON_RESTORE:
        # Restoring reissues write guards. Keep the raw tokens on real changes,
        # but a fresh token alone is not an edit to the author's work.
        diff["changed"] = [
            item for item in diff["changed"]
            if any(
                item["before"].get(key) != item["after"].get(key)
                for key in (item["before"].keys() | item["after"].keys()) - {"revision_id", "updated_at"}
            )
        ]
    if name in ("material_field_bindings", "material_options", "material_values", "state_changes"):
        _label_rows(diff["added"] + [row["after"] for row in diff["changed"]], target)
        _label_rows(diff["removed"] + [row["before"] for row in diff["changed"]], base)
    return diff
