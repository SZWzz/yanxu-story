"""Apply one assigned Markdown entry to the project store and return its actual write receipt."""

from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

from . import story_world_rule_sync
from .story_rule_documents import (
    _canonical_rule_entity_kind,
    _canonical_rule_status,
    _story_rule_source_metadata,
    _world_rule_entity,
)
from .story_state import (
    ENTITY_STATUSES, FACT_STATUSES, RELATION_STATUSES, THREAD_STATUSES,
    StoryStateError, StoryStateStore,
)
from .story_character_profile_rules import normalize_character_profile
from .story_character_profile_sync import apply_markdown_character_profile
from .story_faction_profile_rules import normalize_faction_profile
from .story_faction_profile_sync import apply_markdown_faction_profile
from .story_object_profile_rules import normalize_object_profile
from .story_object_profile_sync import apply_markdown_object_profile
from .story_organization_profile_rules import normalize_organization_profile
from .story_organization_profile_sync import apply_markdown_organization_profile
from .story_place_profile_rules import normalize_place_profile
from .story_place_profile_sync import apply_markdown_place_profile
from .story_term_profile_rules import normalize_term_profile
from .story_term_profile_sync import apply_markdown_term_profile
from .story_world_profile_rules import normalize_world_profile
from .story_world_profile_sync import apply_markdown_world_profile
from .story_world_rule_profile_rules import normalize_world_rule_profile
from .story_world_rule_profile_sync import apply_markdown_world_rule_profile


# Character and world-rule fields use the original "profile" key in parsed Markdown.
_PROFILE_HANDLERS = {
    "character": ("profile", normalize_character_profile, apply_markdown_character_profile),
    "faction": ("faction_profile", normalize_faction_profile, apply_markdown_faction_profile),
    "object": ("object_profile", normalize_object_profile, apply_markdown_object_profile),
    "organization": ("organization_profile", normalize_organization_profile, apply_markdown_organization_profile),
    "place": ("place_profile", normalize_place_profile, apply_markdown_place_profile),
    "term": ("term_profile", normalize_term_profile, apply_markdown_term_profile),
    "world": ("world_profile", normalize_world_profile, apply_markdown_world_profile),
    "world_rule": ("profile", normalize_world_rule_profile, apply_markdown_world_rule_profile),
}
_PROFILE_HANDLERS["item"] = _PROFILE_HANDLERS["object"]
_PROFILE_HANDLERS["location"] = _PROFILE_HANDLERS["place"]


def prepare_profile(kind: str, entry: Mapping[str, Any]) -> Callable[[Any, str], bool] | None:
    """Validate before writing the parent. An omitted profile differs from a deliberate clear."""
    handler = _PROFILE_HANDLERS.get(kind)
    if handler is None:
        return None
    key, normalize, apply = handler
    if not entry.get(f"{key}_fields_present"):
        return None
    normalized = normalize(entry.get(key) or {})
    return lambda store, entity_id: apply(store, entity_id, normalized)


def _record_source_key(record: Mapping[str, Any]) -> str:
    return str(
        ((record.get("metadata") or {}).get("story_rule_source") or {}).get("entry_key")
        or ""
    ).strip()


def _find_entity_by_key(
    entities: Sequence[Mapping[str, Any]],
    *,
    kind: str,
    name: str,
) -> Mapping[str, Any] | None:
    matches = [
        entity for entity in entities
        if entity.get("kind") == kind and entity.get("name") == name
    ]
    if len(matches) > 1:
        raise StoryStateError(f"ambiguous entity reference: {kind}/{name}")
    return matches[0] if matches else None


def _find_entity_for_rule(
    entities: Sequence[Mapping[str, Any]],
    entry: Mapping[str, Any],
    *,
    kind: str,
    name: str,
) -> tuple[Mapping[str, Any] | None, bool]:
    """Resolve imported rows by stable source identity, never by display name.

    A copied or renamed heading cannot identify a record. Duplicate natural keys
    are reported as ambiguous so an author can attach an explicit marker.
    """

    marker = entry.get("marker") or {}
    source_key = str(entry.get("source_entry_key") or "").strip()
    marker_key = f"{marker.get('kind')}:{marker.get('id')}" if marker.get("kind") and marker.get("id") else ""
    # A copied block keeps the original marker but receives a ``:copy:N``
    # source key.  It must not resolve back to the source entity, otherwise
    # editing the copy would rename the original as well.
    if marker.get("kind") == "entity" and marker.get("id") and source_key == marker_key:
        marked = next(
            (entity for entity in entities if entity.get("id") == marker.get("id")),
            None,
        )
        if marked is not None:
            return marked, True

    if source_key:
        sourced = next(
            (
                entity
                for entity in entities
                if (entity.get("metadata") or {}).get("story_rule_source", {}).get("entry_key")
                == source_key
            ),
            None,
        )
        if sourced is not None:
            return sourced, True

    _find_entity_by_key(entities, kind=kind, name=name)  # raise on ambiguous fallback only
    return None, False


def _story_rule_entity_metadata(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Return the small source identity persisted on imported entities."""
    return _story_rule_source_metadata(entry)


def _story_rule_source_stamp(entry: Mapping[str, Any], fallback: str) -> str:
    marker = entry.get("marker") or {}
    source_id = entry.get("id") or entry.get("source_entry_key") or marker.get("id")
    return f"document:{source_id or fallback}"


def _resolve_story_entity(
    entities: Sequence[Mapping[str, Any]],
    name: Any,
) -> Mapping[str, Any] | None:
    """Resolve an author-written name without guessing through ambiguity."""

    candidate = str(name or "").strip()
    if not candidate:
        return None
    exact = [entity for entity in entities if entity.get("name") == candidate]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise StoryStateError(f"ambiguous entity reference: {candidate}")
    folded = candidate.casefold()
    names = [entity for entity in entities if str(entity.get("name") or "").casefold() == folded]
    if len(names) == 1:
        return names[0]
    if len(names) > 1:
        raise StoryStateError(f"ambiguous entity reference: {candidate}")
    aliases = [
        entity
        for entity in entities
        if any(str(alias).casefold() == folded for alias in entity.get("aliases", []))
    ]
    if len(aliases) == 1:
        return aliases[0]
    if len(aliases) > 1:
        raise StoryStateError(f"ambiguous entity alias: {candidate}")
    return None


def _find_relationship_for_rule(
    relationships: Sequence[Mapping[str, Any]],
    entry: Mapping[str, Any] | None = None,
    *,
    source_id: str,
    target_id: str,
    relation_type: str,
    direction: str,
) -> Mapping[str, Any] | None:
    if entry is not None:
        source_key = str(entry.get("source_entry_key") or "").strip()
        marker = entry.get("marker") or {}
        if marker.get("kind") == "relationship" and marker.get("id"):
            marked = next(
                (relationship for relationship in relationships if relationship.get("id") == marker["id"]),
                None,
            )
            if marked is not None:
                return marked
        marker_key = (
            f"{marker.get('kind')}:{marker.get('id')}"
            if marker.get("kind") and marker.get("id")
            else ""
        )
        for relationship in relationships:
            source = (relationship.get("metadata") or {}).get("story_rule_source") or {}
            stored_key = str(source.get("entry_key") or "").strip()
            if source_key and stored_key == source_key:
                return relationship
            if marker_key and stored_key == marker_key:
                return relationship
    symmetric = direction == "symmetric"
    for relationship in relationships:
        if relationship.get("relation_type") != relation_type:
            continue
        endpoints = (relationship.get("source_entity_id"), relationship.get("target_entity_id"))
        if endpoints == (source_id, target_id) or (
            symmetric and endpoints == (target_id, source_id)
        ):
            return relationship
    return None


def _resolve_rule_relation_type(store: StoryStateStore, value: Any) -> tuple[str, dict[str, Any]]:
    raw = str(value or "").strip()
    try:
        return store.resolve_relation_type(raw)
    except StoryStateError as exc:
        # Keep the long-standing Markdown sync diagnostic stable for unknown labels.
        raise StoryStateError(f"unsupported relation type: {raw}") from exc


def _find_fact_for_rule(
    facts: Sequence[Mapping[str, Any]],
    entry: Mapping[str, Any] | None = None,
    *,
    subject_id: str,
    predicate: str,
    object_entity_id: str | None,
    object_value: str | None,
) -> Mapping[str, Any] | None:
    if entry is not None:
        source_key = str(entry.get("source_entry_key") or "").strip()
        marker = entry.get("marker") or {}
        if marker.get("kind") == "fact" and marker.get("id"):
            marked = next((fact for fact in facts if fact.get("id") == marker["id"]), None)
            if marked is not None:
                return marked
        marker_key = (
            f"{marker.get('kind')}:{marker.get('id')}"
            if marker.get("kind") and marker.get("id")
            else ""
        )
        for fact in facts:
            source = (fact.get("metadata") or {}).get("story_rule_source") or {}
            stored_key = str(source.get("entry_key") or "").strip()
            if source_key and stored_key == source_key:
                return fact
            if marker_key and stored_key == marker_key:
                return fact
    for fact in facts:
        if (
            fact.get("subject_entity_id") == subject_id
            and fact.get("predicate") == predicate
            and fact.get("object_entity_id") == object_entity_id
            and fact.get("object_value") == object_value
        ):
            return fact
    return None


def _find_chapter_for_rule(
    chapters: Sequence[Mapping[str, Any]],
    name: Any,
) -> Mapping[str, Any] | None:
    candidate = str(name or "").strip()
    if not candidate:
        return None
    exact = [
        chapter
        for chapter in chapters
        if chapter.get("title") == candidate or chapter.get("note_path") == candidate
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise StoryStateError(f"ambiguous chapter reference: {candidate}")
    folded = candidate.casefold()
    folded_matches = [
        chapter
        for chapter in chapters
        if folded in {
            str(chapter.get("title") or "").casefold(),
            str(chapter.get("note_path") or "").casefold(),
        }
    ]
    if len(folded_matches) > 1:
        raise StoryStateError(f"ambiguous chapter reference: {candidate}")
    return folded_matches[0] if folded_matches else None


_SYNC_OWNED_METADATA_KEY = "story_rule_source"


def _sync_write(
    store: StoryStateStore, kind: str, row: Mapping[str, Any], changes: Mapping[str, Any]
) -> tuple[dict[str, Any], bool]:
    """反向同步的写入：守卫钉在**调用方读过的那一行**上，撞车才重算。

    为什么要有这一处（K01 §8 第 2 条"其它更新入口逐条核实、不许类推"量出来的，DEV-20260927-020）：
    四个 upsert 都把 `metadata` 当**整列**写回，而那份值是调用方这一次读出来的 —— 读到过期快照
    就等于把别人刚写进去的键一起写回去，且静默。

    两半都得在，缺一不可：
    - 守卫用 `row["revision_id"]`，可选地再校验 `row["updated_at"]`。令牌必须来自**调用方读过的那一行**，
      才能发现它在期间被人改过；在写入前重新读现值会抹掉"我手上这份是旧的"这一事实。
    - 撞车后按**新读到的那一行**重算：同步要落的只是它自己那一格（`story_rule_source`），
      重算因此是幂等的；两次都撞才把冲突报出去，不静默覆盖作者手写
      （与 `#_persist_story_record_source` 同一口径）。
    """

    updaters = {
        "entity": (store.update_entity, store.get_entity),
        "relationship": (store.update_relationship, store.get_relationship),
        "fact": (store.update_fact, store.get_fact),
        "thread": (store.update_thread, store.get_thread),
    }
    update, get = updaters[kind]
    record_id = str(row["id"])
    current = dict(row)
    for attempt in (1, 2):
        payload = dict(changes)
        if "metadata" in payload:
            # `changes["metadata"]` 里除了自己那一格，别的全是调用方那一次读带出来的旧值 —— 不许跟着写回去
            owned = (payload["metadata"] or {}).get(_SYNC_OWNED_METADATA_KEY)
            merged = dict(current.get("metadata") or {})
            if owned is None or merged.get(_SYNC_OWNED_METADATA_KEY) == owned:
                payload.pop("metadata")
            else:
                merged[_SYNC_OWNED_METADATA_KEY] = owned
                payload["metadata"] = merged
        if not payload:
            return current, False
        try:
            return update(
                record_id,
                expected_revision_id=current["revision_id"],
                expected_updated_at=current["updated_at"],
                **payload,
            ), True
        except StoryStateError as exc:
            if "revision conflict" not in str(exc):
                raise
            if attempt == 2:
                raise
            fresh = get(record_id)  # 只有真撞车才多读这一次现值
            if fresh is None:
                raise StoryStateError(f"{kind} not found") from exc
            current = fresh
    raise AssertionError("unreachable")  # pragma: no cover


def mark_created(module: str, record_type: str, *, result: Any) -> None:
    module_result = result["documents"][module]
    module_result["applied"] += 1
    module_result["created"] += 1
    result["created"][record_type] += 1
    result["changed"] = True


def mark_updated(module: str, record_type: str, *, result: Any) -> None:
    module_result = result["documents"][module]
    module_result["applied"] += 1
    module_result["updated"] += 1
    result["updated"][record_type] += 1
    result["changed"] = True


def mark_skipped(module: str, record_type: str, message: str, *, warning: bool=False, result: Any) -> None:
    result["documents"][module]["skipped"] += 1
    result["skipped"][record_type] += 1
    target = result["warnings"] if warning else result["errors"]
    target.append(f"{module}: {message}")


_UNASSIGNED = object()
"""哨兵：调用方**没有**给分配结果 ⇒ 处理器沿用既有查表。

明确传 `None` 表示分配算法批准新建，处理器不得再做一次独立查表（§1.3）。
"""


def process_entity(
    module: str,
    entry: Mapping[str, Any],
    *,
    result: Any,
    store: Any,
    assigned: Any = _UNASSIGNED,
) -> tuple[str, str] | None:
    try:
        if module == "world":
            candidate = _world_rule_entity(entry)
        else:
            candidate = {
                "name": str(entry.get("name") or "").strip(),
                "kind": _canonical_rule_entity_kind(entry.get("kind")),
                "summary": str(entry.get("summary") or "").strip(),
                "aliases": [
                    str(alias).strip()
                    for alias in entry.get("aliases", [])
                    if str(alias).strip()
                ],
                "status": _canonical_rule_status(
                    entry.get("status"), ENTITY_STATUSES, "active", "entity status"
                ),
            }
        name = candidate["name"]
        if not name:
            raise StoryStateError("entity name is required")

        apply_profile = prepare_profile(candidate["kind"], entry)
        owner_world_id = None
        if candidate["kind"] == "world_rule":
            owner_world_id = story_world_rule_sync.resolve_markdown_owner_world_id(
                store, entry.get("owner_world_name")
            )
        if assigned is _UNASSIGNED:
            existing, _matched_by_source = _find_entity_for_rule(
                store.list_entities(status=None),
                entry,
                kind=candidate["kind"],
                name=name,
            )
        else:
            # 分配已经定好了身份：不许再按名字/位置查一次（那正是错位的来源）。
            existing = assigned
        source_metadata = _story_rule_entity_metadata(entry)
        source_stamp = _story_rule_source_stamp(entry, f"{module}:{candidate['kind']}:{name}")
        if existing is None:
            created = store.create_entity(**candidate, metadata=source_metadata, source_stamp=source_stamp)
            if candidate["kind"] == "world_rule":
                story_world_rule_sync.apply_markdown_world_rule_owner(
                    store, created["id"], owner_world_id
                )
            if apply_profile is not None:
                apply_profile(store, created["id"])
            mark_created(module, "entities", result=result)
            return str(created["id"]), "created"
        if candidate["kind"] == "world_rule":
            if story_world_rule_sync.apply_markdown_world_rule_owner(
                store, existing["id"], owner_world_id
            ):
                existing = store.get_entity(existing["id"])
                if existing is None:
                    raise StoryStateError("entity not found")
        metadata = dict(existing.get("metadata") or {})
        metadata["story_rule_source"] = source_metadata["story_rule_source"]
        changes = {
            field: candidate[field]
            for field in ("kind", "name", "summary", "aliases", "status")
            if existing.get(field) != candidate[field]
        }
        # The Markdown marker remains an identity source even if an
        # author replaces the metadata column. Always offer the owned
        # source key to _sync_write so its retry can restore that key
        # on a fresh row without losing the author's other keys.
        changes["metadata"] = metadata
        if existing.get("source_stamp") != source_stamp:
            changes["source_stamp"] = source_stamp
        entity_changed = bool(changes and _sync_write(store, "entity", existing, changes)[1])
        profile_changed = apply_profile is not None and apply_profile(store, existing["id"])
        if entity_changed or profile_changed:
            mark_updated(module, "entities", result=result)
            return str(existing["id"]), "updated"
        result["documents"][module]["applied"] += 1
        return str(existing["id"]), "unchanged"
    except StoryStateError as exc:
        mark_skipped(module, "entities", f"{entry.get('name') or entry.get('title')}: {exc}", result=result)
        return None


def _apply_linked_record(
    store: StoryStateStore, result: dict[str, Any], *, kind: str,
    entry: Mapping[str, Any], existing: Mapping[str, Any] | None,
    values: dict[str, Any], create: Callable[..., dict[str, Any]], stamp_fallback: str,
) -> tuple[str, str]:
    """Return the id from the write itself, even if an unlinked row has the same natural key."""
    module = "threads" if kind == "thread" else "relations"
    bucket = f"{kind}s"
    source = _story_rule_source_metadata(entry)
    stamp = _story_rule_source_stamp(entry, stamp_fallback)
    if existing is None:
        created = create(**values, source_stamp=stamp, metadata=source)
        mark_created(module, bucket, result=result)
        return str(created["id"]), "created"

    metadata = dict(existing.get("metadata") or {})
    if source["story_rule_source"].get("entry_key"):
        metadata.update(source)
    changes = {field: value for field, value in values.items() if existing.get(field) != value}
    changes["metadata"] = metadata
    if existing.get("source_stamp") != stamp:
        changes["source_stamp"] = stamp
    record, changed = _sync_write(store, kind, existing, changes)
    if changed:
        mark_updated(module, bucket, result=result)
        return str(record["id"]), "updated"
    result["documents"][module]["applied"] += 1
    return str(record["id"]), "unchanged"


def process_relationship(
    entry: Mapping[str, Any],
    *,
    entities: Any,
    result: Any,
    store: Any,
    assigned: Any = _UNASSIGNED,
) -> tuple[str, str] | None:
    module = "relations"
    try:
        relation_type, relation_spec = _resolve_rule_relation_type(store, entry.get("relation_type"))
        source = _resolve_story_entity(entities, entry.get("source_name"))
        target = _resolve_story_entity(entities, entry.get("target_name"))
        if source is None:
            raise StoryStateError(f"relationship source not found: {entry.get('source_name')}")
        if target is None:
            raise StoryStateError(f"relationship target not found: {entry.get('target_name')}")
        status = _canonical_rule_status(
            entry.get("status"), RELATION_STATUSES, "active", "relationship status"
        )
        if assigned is _UNASSIGNED:
            existing = _find_relationship_for_rule(
                store.list_relationships(),
                entry,
                source_id=source["id"],
                target_id=target["id"],
                relation_type=relation_type,
                direction=relation_spec["direction"],
            )
        else:
            # 分配已经定好了身份：不许再按端点/来源键查一次（那正是错位的来源）。
            existing = assigned
        return _apply_linked_record(
            store, result, kind="relationship", entry=entry, existing=existing,
            create=store.create_relationship, stamp_fallback=relation_type,
            values={
                "source_entity_id": source["id"], "target_entity_id": target["id"],
                "relation_type": relation_type, "direction": relation_spec["direction"], "status": status,
            },
        )
    except StoryStateError as exc:
        mark_skipped(module, "relationships", f"{entry.get('title') or entry.get('source_name')}: {exc}", result=result)
        return None


def process_fact(
    entry: Mapping[str, Any],
    *,
    entities: Any,
    result: Any,
    store: Any,
    assigned: Any = _UNASSIGNED,
) -> tuple[str, str] | None:
    module = "relations"
    try:
        subject = _resolve_story_entity(entities, entry.get("subject_name"))
        if subject is None:
            raise StoryStateError(f"fact subject not found: {entry.get('subject_name')}")
        object_entity = _resolve_story_entity(entities, entry.get("object_name"))
        object_entity_id = object_entity["id"] if object_entity is not None else None
        object_value = None if object_entity is not None else str(entry.get("object_name") or "").strip()
        predicate = str(entry.get("predicate") or "").strip().lower()
        if not predicate:
            raise StoryStateError("fact predicate is required")
        status = _canonical_rule_status(entry.get("status"), FACT_STATUSES, "active", "fact status")
        if assigned is _UNASSIGNED:
            existing = _find_fact_for_rule(
                store.list_facts(),
                entry,
                subject_id=subject["id"],
                predicate=predicate,
                object_entity_id=object_entity_id,
                object_value=object_value,
            )
        else:
            existing = assigned
        return _apply_linked_record(
            store, result, kind="fact", entry=entry, existing=existing,
            create=store.create_fact, stamp_fallback=predicate,
            values={
                "subject_entity_id": subject["id"], "predicate": predicate, "object_entity_id": object_entity_id,
                "object_value": object_value, "status": status,
            },
        )
    except StoryStateError as exc:
        mark_skipped(module, "facts", f"{entry.get('title') or entry.get('subject_name')}: {exc}", result=result)
        return None


def process_thread(
    entry: Mapping[str, Any],
    *,
    store: StoryStateStore,
    result: dict[str, Any],
    entities: Sequence[Mapping[str, Any]],
    chapters: Sequence[Mapping[str, Any]],
    assigned: Mapping[str, Any] | None,
) -> tuple[str, str] | None:
    title = str(entry.get("title") or "").strip()
    try:
        status = _canonical_rule_status(entry.get("status"), THREAD_STATUSES, "open", "thread status")
        entity_ids: list[str] = []
        for name in entry.get("entity_names", []):
            entity = _resolve_story_entity(entities, name)
            if entity is None:
                mark_skipped("threads", "threads", f"thread {title}: entity not found: {name}", warning=True, result=result)
                continue
            entity_ids.append(entity["id"])
        chapter_ids: list[str] = []
        for name in entry.get("chapter_names", []):
            chapter = _find_chapter_for_rule(chapters, name)
            if chapter is None:
                mark_skipped("threads", "threads", f"thread {title}: chapter not found: {name}", warning=True, result=result)
                continue
            chapter_ids.append(chapter["id"])
        values = {
            "title": title,
            "summary": str(entry.get("summary") or "").strip(),
            "status": status,
            "entity_ids": entity_ids,
            "chapter_ids": chapter_ids,
        }
        return _apply_linked_record(
            store, result, kind="thread", entry=entry, existing=assigned,
            create=store.create_thread, values=values, stamp_fallback=title,
        )
    except StoryStateError as exc:
        mark_skipped("threads", "threads", f"{title}: {exc}", result=result)
        return None
