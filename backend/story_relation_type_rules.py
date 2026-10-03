"""Pure validation and resolution rules for built-in and project relation types."""

from __future__ import annotations

import re
from collections.abc import Iterable as IterableABC, Mapping as MappingABC
from typing import Any, Iterable, Mapping, Sequence

from .story_state_base import (
    ENTITY_KINDS,
    RELATION_TYPES,
    RELATION_TYPE_ALIASES_BY_ID,
    StoryStateError,
    canonical_relation_type as canonical_builtin_relation_type,
)


RELATION_TYPE_DIRECTIONS = frozenset({"directed", "symmetric"})
RELATION_TYPE_LABEL_MAX_CHARS = 80
RELATION_TYPE_ALIAS_MAX_CHARS = 80
RELATION_TYPE_ALIAS_MAX_COUNT = 20


def _iterable_values(values: Iterable[Any] | None, field: str) -> list[Any]:
    if values is None:
        return []
    if isinstance(values, (str, bytes, bytearray, MappingABC)) or not isinstance(values, IterableABC):
        raise StoryStateError(f"{field} must be a list")
    try:
        return list(values)
    except TypeError as exc:
        raise StoryStateError(f"{field} must be a list") from exc


def relation_type_key(value: Any) -> str:
    return re.sub(r"[\s_\-/]+", "", str(value or "").strip().casefold())


def normalize_relation_type_definition(
    *,
    label: Any,
    aliases: Iterable[Any] | None,
    direction: Any,
    source_kinds: Iterable[Any] | None,
    target_kinds: Iterable[Any] | None,
    existing_custom_types: Sequence[Mapping[str, Any]],
    exclude_id: str | None = None,
) -> dict[str, Any]:
    """Validate one custom type and return its canonical public fields."""

    normalized_label = str(label or "").strip()
    if not normalized_label:
        raise StoryStateError("relation type label is required")
    if len(normalized_label) > RELATION_TYPE_LABEL_MAX_CHARS:
        raise StoryStateError(
            f"relation type label must be at most {RELATION_TYPE_LABEL_MAX_CHARS} characters"
        )

    normalized_direction = str(direction or "").strip().lower()
    if normalized_direction not in RELATION_TYPE_DIRECTIONS:
        raise StoryStateError("relation type direction must be directed or symmetric")

    raw_aliases = _iterable_values(aliases, "relation type aliases")
    if len(raw_aliases) > RELATION_TYPE_ALIAS_MAX_COUNT:
        raise StoryStateError(
            f"relation type aliases must contain at most {RELATION_TYPE_ALIAS_MAX_COUNT} values"
        )

    normalized_aliases: list[str] = []
    seen_keys: set[str] = {relation_type_key(normalized_label)}
    for value in raw_aliases:
        alias = str(value or "").strip()
        if not alias:
            continue
        if len(alias) > RELATION_TYPE_ALIAS_MAX_CHARS:
            raise StoryStateError(
                f"relation type alias must be at most {RELATION_TYPE_ALIAS_MAX_CHARS} characters"
            )
        key = relation_type_key(alias)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        normalized_aliases.append(alias)

    def normalize_kinds(values: Iterable[Any] | None, field: str) -> list[str]:
        result: list[str] = []
        for value in _iterable_values(values, field):
            kind = str(value or "").strip().lower()
            if not kind:
                continue
            if kind not in ENTITY_KINDS:
                raise StoryStateError(f"unsupported {field} entity kind: {kind}")
            if kind not in result:
                result.append(kind)
        return result

    normalized_source_kinds = normalize_kinds(source_kinds, "source_kinds")
    normalized_target_kinds = normalize_kinds(target_kinds, "target_kinds")

    reserved: set[str] = set()
    for relation_id, definition in RELATION_TYPES.items():
        reserved.add(relation_type_key(relation_id))
        reserved.add(relation_type_key(definition.get("label")))
        reserved.update(
            relation_type_key(alias)
            for alias in RELATION_TYPE_ALIASES_BY_ID.get(relation_id, ())
        )
    for custom_type in existing_custom_types:
        if str(custom_type.get("id") or "") == exclude_id:
            continue
        reserved.add(relation_type_key(custom_type.get("id")))
        reserved.add(relation_type_key(custom_type.get("label")))
        reserved.update(
            relation_type_key(alias)
            for alias in custom_type.get("aliases", ())
        )
    if seen_keys.intersection(reserved):
        raise StoryStateError("relation type label or alias already exists or is reserved")

    return {
        "label": normalized_label,
        "aliases": normalized_aliases,
        "direction": normalized_direction,
        "source_kinds": normalized_source_kinds,
        "target_kinds": normalized_target_kinds,
    }


def public_relation_types(
    custom_types: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    built_in = [
        {
            "id": relation_id,
            **definition,
            "aliases": list(RELATION_TYPE_ALIASES_BY_ID.get(relation_id, ())),
            "active": True,
            "custom": False,
        }
        for relation_id, definition in RELATION_TYPES.items()
    ]
    return [*built_in, *(dict(item) for item in custom_types)]


def resolve_relation_type(
    value: Any,
    custom_types: Sequence[Mapping[str, Any]],
) -> tuple[str, dict[str, Any]]:
    """Resolve an ID, label, or alias against built-ins and this project's catalog."""

    raw = str(value or "").strip()
    try:
        relation_id = canonical_builtin_relation_type(raw)
        return relation_id, dict(RELATION_TYPES[relation_id])
    except StoryStateError:
        key = relation_type_key(raw)
        for item in custom_types:
            if key in {
                relation_type_key(item.get("id")),
                relation_type_key(item.get("label")),
                *(relation_type_key(alias) for alias in item.get("aliases", ())),
            }:
                return str(item["id"]), {
                    "label": str(item["label"]),
                    "aliases": list(item.get("aliases", ())),
                    "direction": str(item["direction"]),
                    "source_kinds": tuple(item.get("source_kinds", ())),
                    "target_kinds": tuple(item.get("target_kinds", ())),
                    "active": bool(item.get("active", True)),
                    "custom": True,
                }
    raise StoryStateError(f"unregistered relation type: {raw}")


def endpoints_are_compatible(
    relation_spec: Mapping[str, Any],
    source_kind: str,
    target_kind: str,
) -> bool:
    source_kinds = tuple(relation_spec.get("source_kinds") or ())
    target_kinds = tuple(relation_spec.get("target_kinds") or ())
    if not source_kinds and not target_kinds:
        return True
    direct = (not source_kinds or source_kind in source_kinds) and (
        not target_kinds or target_kind in target_kinds
    )
    if direct or relation_spec.get("direction") != "symmetric":
        return direct
    reverse = (not source_kinds or target_kind in source_kinds) and (
        not target_kinds or source_kind in target_kinds
    )
    return reverse
