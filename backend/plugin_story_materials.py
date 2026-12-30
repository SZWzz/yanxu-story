"""Project-Vault registration for declarative plugin material type templates.

Plugin packages only declare *type templates*; every concrete type, field, option
and material instance is written into the project Story SQLite Vault, never into
the plugin's private storage. Registration is deterministic per
``(project_id, plugin_id, type_key)``, so re-installing or reloading a plugin
updates the same project rows instead of duplicating them.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Iterable, Mapping

import json

from .story_material_type_rules import normalize_type_label
from .story_state_base import StoryRevisionError, _now


def _deterministic_type_id(plugin_id: str, type_key: str) -> str:
    digest = hashlib.sha256(f"{plugin_id}:{type_key}".encode("utf-8")).hexdigest()[:24]
    return f"mtype_plugin_{digest}"


def _deterministic_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_plugin_{digest}"


def _dedup_options(options: Iterable[str]) -> list[tuple[str, str]]:
    """Return ``(label, normalized_label)`` pairs deduplicated by normalized label."""
    seen: set[str] = set()
    result: list[tuple[str, str]] = []
    for raw in options:
        label = str(raw or "").strip()
        if not label:
            continue
        normalized = label.casefold()
        if normalized in seen:
            continue
        seen.add(normalized)
        result.append((label, normalized))
    return result


def _ensure_type_row_in_tx(
    connection: Any,
    store: Any,
    *,
    type_id: str,
    label: str,
    base_kind: str,
) -> dict[str, Any]:
    """Insert a deterministic type row if missing; preserve author-renamed labels."""
    from .story_material_type_repository import (
        get_type,
        insert_type,
        label_taken,
    )

    row = get_type(connection, store, type_id)
    if row is not None:
        return row
    normalized = normalize_type_label(label)
    if label_taken(connection, store, normalized):
        raise StoryRevisionError(
            "type_name_taken",
            f"type label is taken by an author-defined type: {label}",
            status=409,
        )
    count = int(connection.execute(
        "SELECT COUNT(*) FROM story_material_types WHERE project_id = ?",
        (store.project_id,),
    ).fetchone()[0])
    if count >= 50:
        raise StoryRevisionError("invalid", "material type catalog is full", status=400)
    revision_id = store._new_id("mtreev")
    insert_type(
        connection,
        store,
        type_id=type_id,
        normalized_label=normalized,
        label=label,
        base_kind=base_kind,
        revision_id=revision_id,
        sort_order=count + 1,
        icon=None,
        color_token=None,
        now=_now(),
    )
    created = get_type(connection, store, type_id)
    if created is None:  # pragma: no cover
        raise RuntimeError("material type was not written")
    return created


def _ensure_field_in_tx(
    connection: Any,
    store: Any,
    *,
    type_id: str,
    field_key: str,
    label: str,
    value_type: str,
    config: dict[str, Any],
    options: Iterable[str],
) -> dict[str, Any]:
    """Insert a deterministic field or missing options; preserve author-renamed labels."""
    from .story_material_field_repository import get_field, list_options

    field_id = _deterministic_id("mfield", type_id, field_key)
    row = get_field(connection, store, field_id)
    if row is None:
        sort_row = connection.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM story_material_fields "
            "WHERE project_id = ? AND type_key = ?",
            (store.project_id, type_id),
        ).fetchone()
        connection.execute(
            """
            INSERT INTO story_material_fields
            (project_id, id, type_key, owner_entity_id, label, value_type, config_json,
             active, sort_order, revision_id, created_at, updated_at)
            VALUES (?, ?, ?, NULL, ?, ?, ?, 1, ?, ?, ?, ?)
            """,
            (
                store.project_id,
                field_id,
                type_id,
                label,
                value_type,
                json.dumps(config, ensure_ascii=False),
                int(sort_row[0] or 0) + 1 if sort_row is not None else 1,
                store._new_id("mfrev"),
                _now(),
                _now(),
            ),
        )
    if value_type == "choice":
        existing_options = list_options(connection, store, field_id)
        existing_norms = {
            str(option.get("normalized_label") or str(option["label"]).strip().casefold())
            for option in existing_options
        }
        next_sort = max((int(option.get("sort_order") or 0) for option in existing_options), default=0) + 1
        added_any = False
        for option_label, normalized_label in _dedup_options(options):
            if normalized_label in existing_norms:
                continue
            connection.execute(
                """
                INSERT INTO story_material_options
                (project_id, field_id, id, label, normalized_label, active, sort_order, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    store.project_id,
                    field_id,
                    _deterministic_id("mopt", field_id, normalized_label),
                    option_label,
                    normalized_label,
                    next_sort,
                    _now(),
                ),
            )
            existing_norms.add(normalized_label)
            next_sort += 1
            added_any = True
        if added_any:
            connection.execute(
                "UPDATE story_material_fields SET revision_id = ? WHERE project_id = ? AND id = ?",
                (store._new_id("mfrev"), store.project_id, field_id),
            )
    fresh = get_field(connection, store, field_id)
    if fresh is None:  # pragma: no cover
        raise RuntimeError("material field was not written")
    try:
        stored_config = json.loads(str(fresh["config_json"] or "{}"))
    except (TypeError, ValueError):
        stored_config = config
    return {
        "id": str(fresh["id"]),
        "type_key": str(fresh["type_key"]),
        "label": str(fresh["label"]),
        "value_type": str(fresh["value_type"]),
        "config": stored_config,
        "revision_id": str(fresh["revision_id"]),
    }


def _normalize_specs(plugin_id: str, material_types: Iterable[Any]) -> list[dict[str, Any]]:
    normalized_specs: list[dict[str, Any]] = []
    for spec in material_types:
        if isinstance(spec, Mapping):
            type_key = str(spec.get("key") or "")
            label = str(spec.get("label") or "")
            base_kind = str(spec.get("base_kind") or "generic")
            fields = list(spec.get("fields") or ())
        else:
            type_key = str(spec.key)
            label = str(spec.label)
            base_kind = str(spec.base_kind)
            fields = list(spec.fields)
        norm_fields: list[dict[str, Any]] = []
        for field in fields:
            if isinstance(field, Mapping):
                field_key = str(field.get("key") or "")
                field_label = str(field.get("label") or "")
                public_type = str(field.get("type") or "text")
                max_length = field.get("max_length")
                raw_options = list(field.get("options") or ())
            else:
                field_key = str(field.key)
                field_label = str(field.label)
                public_type = str(field.type)
                max_length = field.max_length
                raw_options = list(field.options)
            if public_type == "select":
                stored_type = "choice"
                config: dict[str, Any] = {}
            elif public_type == "boolean":
                stored_type = "boolean"
                config = {}
            elif public_type == "number":
                stored_type = "number"
                config = {}
            else:
                stored_type = "text"
                config = {"max_length": max_length} if isinstance(max_length, int) else {}
            norm_fields.append({
                "key": field_key,
                "label": field_label,
                "value_type": stored_type,
                "config": config,
                "options": _dedup_options(raw_options) if stored_type == "choice" else [],
            })
        normalized_specs.append({
            "type_key": type_key,
            "type_id": _deterministic_type_id(plugin_id, type_key),
            "label": label,
            "base_kind": base_kind,
            "fields": norm_fields,
        })
    return normalized_specs


def register_plugin_material_types(
    store: Any,
    plugin_id: str,
    material_types: Iterable[Any],
    *,
    notes_root: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Register a plugin's declared material type templates into one project's Vault.

    Performs a read-only check first (0 write transactions when already synced),
    and wraps any missing types/fields/options in a single write transaction
    without overwriting author-renamed labels.
    """
    from .story_material_field_repository import get_field, list_options
    from .story_material_type_repository import get_type

    specs = _normalize_specs(plugin_id, material_types)
    if not specs:
        return []

    # Fast read-only path: avoid opening any write transaction when synced.
    needs_write = False
    read_registered: list[dict[str, Any]] = []
    with store._connect() as connection:
        for spec in specs:
            type_row = get_type(connection, store, spec["type_id"])
            if type_row is None:
                needs_write = True
                break
            field_payloads: list[dict[str, Any]] = []
            for field in spec["fields"]:
                field_id = _deterministic_id("mfield", spec["type_id"], field["key"])
                field_row = get_field(connection, store, field_id)
                if field_row is None:
                    needs_write = True
                    break
                if field["value_type"] == "choice":
                    existing_norms = {
                        str(opt.get("normalized_label") or str(opt["label"]).strip().casefold())
                        for opt in list_options(connection, store, field_id)
                    }
                    if any(norm not in existing_norms for _lbl, norm in field["options"]):
                        needs_write = True
                        break
                try:
                    stored_config = json.loads(str(field_row["config_json"] or "{}"))
                except (TypeError, ValueError):
                    stored_config = field["config"]
                field_payloads.append({
                    "id": str(field_row["id"]),
                    "type_key": str(field_row["type_key"]),
                    "label": str(field_row["label"]),
                    "value_type": str(field_row["value_type"]),
                    "config": stored_config,
                    "revision_id": str(field_row["revision_id"]),
                })
            if needs_write:
                break
            read_registered.append({
                "plugin_id": plugin_id,
                "type_key": spec["type_key"],
                "type_id": spec["type_id"],
                "label": str(type_row["label"]),
                "base_kind": str(type_row["base_kind"]),
                "fields": field_payloads,
            })
    if not needs_write:
        return read_registered

    registered: list[dict[str, Any]] = []
    with store.transaction(immediate=True) as connection:
        for spec in specs:
            type_row = _ensure_type_row_in_tx(
                connection,
                store,
                type_id=spec["type_id"],
                label=spec["label"],
                base_kind=spec["base_kind"],
            )
            registered_fields: list[dict[str, Any]] = []
            for field in spec["fields"]:
                registered_fields.append(_ensure_field_in_tx(
                    connection,
                    store,
                    type_id=spec["type_id"],
                    field_key=field["key"],
                    label=field["label"],
                    value_type=field["value_type"],
                    config=field["config"],
                    options=[lbl for lbl, _norm in field["options"]],
                ))
            registered.append({
                "plugin_id": plugin_id,
                "type_key": spec["type_key"],
                "type_id": spec["type_id"],
                "label": str(type_row["label"]),
                "base_kind": str(type_row["base_kind"]),
                "fields": registered_fields,
            })
    return registered
