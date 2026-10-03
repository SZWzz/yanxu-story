"""Generated Markdown blocks for story records plus the sync/update use cases writing them."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .story_documents import content_fingerprint
from .story_rule_documents import (
    HEADING_RE,
    RULE_FIELD_RE,
    STORY_ENTRY_DEFINITIONS,
    STORY_RULE_FORMAT_VERSION,
    _STORY_RULE_WRITE_LOCK,
    _append_story_rule_block,
    _canonical_rule_entity_kind,
    _canonical_rule_status,
    _normalized_rule_key,
    _remove_story_rule_block,
    _rule_display_entity_kind,
    _rule_display_relation_type,
    _single_line_rule_value,
    _story_entity_module,
    _story_marker,
    _story_rule_block,
    _story_rule_source_metadata,
    _top_level_story_marker_indices,
    _write_story_document,
    parse_story_rule_document,
    read_story_rule_documents,
    _rule_display_value,
    _story_entry_template,
    _world_rule_entity,
)
from .story_state import (
    ENTITY_STATUSES,
    FACT_STATUSES,
    RELATION_STATUSES,
    THREAD_STATUSES,
    StoryRevisionError,
    StoryStateError,
    StoryStateStore,
)
from .utils import validate_path_security
from . import story_world_rule_sync
from .story_world_rule_markdown import format_owner_world_field
from .story_profile_markdown import format_character_profile_lines
from .story_character_profile_sync import apply_markdown_character_profile


def _story_record_source_metadata(
    module: str,
    record_type: str,
    record_id: str,
) -> dict[str, Any]:
    definition = STORY_ENTRY_DEFINITIONS.get(module)
    if definition is None:
        raise StoryStateError("unsupported story entry")
    return _story_rule_source_metadata(
        {
            "document_module": module,
            "document_path": definition["path"],
            "source_entry_key": f"{record_type}:{record_id}",
        }
    )


def _get_story_record(
    store: StoryStateStore,
    record_type: str,
    record_id: str,
) -> dict[str, Any] | None:
    kind = str(record_type or "").strip().lower()
    if kind == "entity":
        return store.get_entity(record_id)
    if kind == "relationship":
        return store.get_relationship(record_id)
    if kind == "fact":
        return store.get_fact(record_id)
    if kind == "thread":
        return store.get_thread(record_id)
    raise StoryStateError(f"unsupported story record type: {record_type}")


def _record_source_key(record: Mapping[str, Any]) -> str:
    return str(
        ((record.get("metadata") or {}).get("story_rule_source") or {}).get("entry_key")
        or ""
    ).strip()


def _persist_story_record_source(
    store: StoryStateStore,
    record_type: str,
    record: Mapping[str, Any],
) -> dict[str, Any]:
    """Remember the generated Markdown identity on a structured record."""

    kind = str(record_type or "").strip().lower()
    record_id = _single_line_rule_value(record.get("id"))
    if not record_id:
        raise StoryStateError("story record id is required for document sync")
    current = _get_story_record(store, kind, record_id)
    if current is None:
        raise StoryStateError("story record not found")
    if kind == "entity":
        module = _story_entity_module(current.get("kind"))
    elif kind in {"relationship", "fact"}:
        module = "relations"
    elif kind == "thread":
        module = "threads"
    else:
        raise StoryStateError(f"unsupported story record type: {record_type}")
    source_metadata = _story_record_source_metadata(module, kind, record_id)
    metadata = dict(current.get("metadata") or {})
    if metadata.get("story_rule_source") == source_metadata["story_rule_source"]:
        return current
    metadata["story_rule_source"] = source_metadata["story_rule_source"]
    # 四支走同一份 owner：守卫钉在**这一次读到的那一行**的 `updated_at` 上，撞车才重读重算
    # （`_sync_write` 只 Own `story_rule_source` 那一格，别的是别人家的键）。
    # 原来 relationship / fact / thread 三支带的是 `expected_revision_id`，而这三张表的 `revision_id`
    # 由调用方自填、服务端写一次**不前进**（实测）—— 那是假牙，三支都实测丢过作者同时写的键；
    # entity 那一支上一轮补的 bespoke 重试循环也收进同一处，同一件事不留四套写法（DEV-20260927-021）。
    return _sync_write(store, kind, current, {"metadata": metadata})[0]


def _story_record_note_path(notes_root: str | Path, record_type: str, record: Mapping[str, Any]) -> Path:
    kind = str(record_type or "").strip().lower()
    if kind == "entity":
        module = _story_entity_module(record.get("kind"))
    elif kind in {"relationship", "fact"}:
        module = "relations"
    elif kind == "thread":
        module = "threads"
    else:
        raise StoryStateError(f"unsupported story record type: {record_type}")
    stored_source = (record.get("metadata") or {}).get("story_rule_source") or {}
    stored_module = str(stored_source.get("module") or "").strip()
    if (
        stored_module in STORY_ENTRY_DEFINITIONS
        and stored_source.get("document_path") == STORY_ENTRY_DEFINITIONS[stored_module]["path"]
    ):
        module = stored_module
    root = Path(notes_root).expanduser().resolve()
    target = (root / str(STORY_ENTRY_DEFINITIONS[module]["path"])).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    return target


def _detach_entity_from_threads(store: StoryStateStore, entity_id: str) -> int:
    """把某实体从所有线程成员里摘掉；返回动过几条线程。

    `entity_ids` 是整列覆写：不带守卫时，作者刚加进来的成员会跟着被删的那个一起消失。
    守卫用服务端签发的 `revision_id`，并附带 `updated_at` 作第二道检查。
    撞车时按**新读到的成员表**重算，幂等且不抹人。

    两处删除路径共用这一份（`#_delete_story_record_impl` 与
    `#sync_story_rule_documents` 里的 `remove_stale_record`）：以前各写一份，同步那一份
    压根没带守卫，实测会把并发加进来的成员抹掉（DEV-20260927-022）。
    """

    detached = 0
    for thread in store.list_threads():
        if entity_id not in (thread.get("entity_ids") or []):
            continue
        row = thread
        for attempt in (1, 2):
            remaining = [item for item in row.get("entity_ids") or [] if item != entity_id]
            try:
                store.update_thread(
                    thread["id"],
                    expected_revision_id=row.get("revision_id"),
                    expected_updated_at=row.get("updated_at"),
                    entity_ids=remaining,
                )
                break
            except StoryStateError as exc:
                if "revision conflict" not in str(exc) or attempt == 2:
                    raise
                row = store.get_thread(thread["id"]) or {}
                if entity_id not in (row.get("entity_ids") or []):
                    break  # 别人已经把它摘掉了，不必再写一次
        detached += 1
    return detached


def _delete_story_record_impl(
    notes_root: str | Path,
    store: StoryStateStore,
    record_type: str,
    record_id: str,
    *,
    expected_revision_id: str | None = None,
    expected_updated_at: str | None = None,
    remove_target_document: bool = True,
) -> dict[str, Any]:
    """Delete a record and its author-document block as one local operation."""

    kind = str(record_type or "").strip().lower()
    normalized_id = _single_line_rule_value(record_id)
    if not normalized_id:
        raise StoryStateError("story record id is required for deletion")
    current = _get_story_record(store, kind, normalized_id)
    if current is None:
        raise StoryStateError(f"{kind} not found")
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError(
            "expected_revision_required", "expected_revision_id is required"
        )
    if expected_revision_id != current.get("revision_id"):
        raise StoryRevisionError(
            "revision_conflict", f"revision conflict: the {kind} version is stale", status=409
        )
    if expected_updated_at is not None and expected_updated_at != current.get("updated_at"):
        raise StoryRevisionError(
            "revision_conflict", f"revision conflict: the {kind} row is stale", status=409
        )

    if kind == "entity":
        # Guard domain-level refusal before touching dependent rows or Markdown.
        store.assert_entity_delete_allowed(
            normalized_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
        )

    dependents: list[tuple[str, dict[str, Any]]] = []
    if kind == "entity":
        dependents.extend(("relationship", item) for item in store.list_relationships(entity_id=normalized_id))
        dependents.extend(("fact", item) for item in store.list_facts(entity_id=normalized_id))

    records = dependents + [(kind, current)]
    snapshots: dict[Path, str] = {}
    for child_type, child in records:
        if child_type == "entity" and not remove_target_document:
            continue
        target = _story_record_note_path(notes_root, child_type, child)
        if target in snapshots or not target.is_file():
            continue
        try:
            snapshots[target] = target.read_text(encoding="utf-8")
        except OSError as exc:
            raise StoryStateError("failed to read story rule document") from exc

    document_results: list[dict[str, Any]] = []
    detached_threads = 0
    # 「我们写出去的那一版」按文件记下来：回滚只准撤销自己的写（审计 F05 的口径）。
    # 只有真的改动了文档的那一次才算数 —— 没写过的文件不在回滚范围内，哪怕它被读过。
    ours: dict[Path, str] = {}
    lock_root = Path(notes_root).expanduser().resolve()

    def _mark_ours(result: Mapping[str, Any]) -> None:
        if not result.get("changed"):
            return
        relative = str(result.get("path") or "")
        target = lock_root / relative
        if target.is_file():
            ours[target] = target.read_text(encoding="utf-8")

    try:
        # Remove dependents first so deleting a character/world entry cannot
        # leave a dangling relation or fact in 关系.md.
        for child_type, child in dependents:
            document_results.append(_remove_story_rule_block(notes_root, child_type, child, store))
            _mark_ours(document_results[-1])
        if remove_target_document:
            document_results.append(_remove_story_rule_block(notes_root, kind, current, store))
            _mark_ours(document_results[-1])

        if kind == "entity":
            detached_threads += _detach_entity_from_threads(store, normalized_id)

        for child_type, child in dependents:
            if child_type == "relationship":
                store.delete_relationship(child["id"], expected_revision_id=child.get("revision_id"))
            else:
                store.delete_fact(child["id"], expected_revision_id=child.get("revision_id"))
        if kind == "entity":
            store.delete_entity(
                normalized_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
            )
        elif kind == "relationship":
            store.delete_relationship(
                normalized_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
            )
        elif kind == "fact":
            store.delete_fact(normalized_id, expected_revision_id=expected_revision_id)
        else:
            store.delete_thread(normalized_id, expected_revision_id=expected_revision_id)
    except Exception:
        restore_root = Path(notes_root).expanduser().resolve()
        for target, content in snapshots.items():
            if target not in ours or not target.is_file():
                # 我们没写过这个文件（或它已经不在了）：不动它。
                continue
            try:
                current = target.read_text(encoding="utf-8")
            except OSError:
                continue
            if current != ours[target]:
                # 有人在我们之后动过：留下他们的那一版，宁可让设定块多留一会儿。
                continue
            try:
                _write_story_document(
                    store,
                    restore_root,
                    str(target.relative_to(restore_root)),
                    content,
                    expected_fingerprint=content_fingerprint(current),
                )
            except StoryStateError:
                # 又有人抢先了：同样是"不覆盖别人"，原异常照常抛出。
                continue
        raise

    return {
        "record_type": kind,
        "record_id": normalized_id,
        "deleted": True,
        "document_sync": {
            "changed": any(item.get("changed") for item in document_results),
            "removed_blocks": sum(1 for item in document_results if item.get("changed")),
            "results": document_results,
        },
        "cascaded": {
            "relationships": sum(1 for child_type, _child in dependents if child_type == "relationship"),
            "facts": sum(1 for child_type, _child in dependents if child_type == "fact"),
            "detached_threads": detached_threads,
        },
    }


def delete_story_record(
    notes_root: str | Path,
    store: StoryStateStore,
    record_type: str,
    record_id: str,
    *,
    expected_revision_id: str | None = None,
    expected_updated_at: str | None = None,
) -> dict[str, Any]:
    """Delete a Story record and keep its author-facing Markdown in sync."""

    with _STORY_RULE_WRITE_LOCK:
        return _delete_story_record_impl(
            notes_root,
            store,
            record_type,
            record_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
        )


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


def _sync_result(project_id: str) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "format_version": STORY_RULE_FORMAT_VERSION,
        "status": "synced",
        "changed": False,
        "created": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "updated": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "deleted": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "skipped": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "errors": [],
        "warnings": [],
        "documents": {},
    }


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



# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def mark_created(module: str, record_type: str, *, result: Any) -> None:
    module_result = result["documents"][module]
    module_result["applied"] += 1
    module_result["created"] += 1
    result["created"][record_type] += 1
    result["changed"] = True


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def mark_updated(module: str, record_type: str, *, result: Any) -> None:
    module_result = result["documents"][module]
    module_result["applied"] += 1
    module_result["updated"] += 1
    result["updated"][record_type] += 1
    result["changed"] = True


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def mark_deleted(module: str, record_type: str, *, result: Any) -> None:
    module_result = result["documents"][module]
    module_result["deleted"] += 1
    result["deleted"][record_type] += 1
    result["changed"] = True


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def mark_skipped(module: str, record_type: str, message: str, *, warning: bool=False, result: Any) -> None:
    result["documents"][module]["skipped"] += 1
    result["skipped"][record_type] += 1
    target = result["warnings"] if warning else result["errors"]
    target.append(f"{module}: {message}")


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def process_entity(module: str, entry: Mapping[str, Any], *, result: Any, store: Any) -> None:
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
        owner_world_id = None
        if candidate["kind"] == "world_rule":
            owner_world_id = story_world_rule_sync.resolve_markdown_owner_world_id(
                store, entry.get("owner_world_name")
            )
        existing, _matched_by_source = _find_entity_for_rule(
            store.list_entities(status=None),
            entry,
            kind=candidate["kind"],
            name=name,
        )
        source_metadata = _story_rule_entity_metadata(entry)
        source_stamp = _story_rule_source_stamp(entry, f"{module}:{candidate['kind']}:{name}")
        if existing is None:
            created = store.create_entity(**candidate, metadata=source_metadata, source_stamp=source_stamp)
            if candidate["kind"] == "world_rule":
                story_world_rule_sync.apply_markdown_world_rule_owner(
                    store, created["id"], owner_world_id
                )
            elif candidate["kind"] == "character" and entry.get("profile_fields_present"):
                apply_markdown_character_profile(
                    store,
                    created["id"],
                    entry.get("profile") or {},
                )
            mark_created(module, "entities", result=result)
            return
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
        profile_changed = False
        if candidate["kind"] == "character" and entry.get("profile_fields_present"):
            parsed_profile = entry.get("profile") or {}
            profile_changed = apply_markdown_character_profile(
                store, existing["id"], parsed_profile
            )
        if entity_changed or profile_changed:
            mark_updated(module, "entities", result=result)
        else:
            result["documents"][module]["applied"] += 1
    except StoryStateError as exc:
        mark_skipped(module, "entities", f"{entry.get('name') or entry.get('title')}: {exc}", result=result)


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def process_relationship(entry: Mapping[str, Any], *, entities: Any, result: Any, store: Any) -> None:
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
        existing = _find_relationship_for_rule(
            store.list_relationships(),
            entry,
            source_id=source["id"],
            target_id=target["id"],
            relation_type=relation_type,
            direction=relation_spec["direction"],
        )
        source_metadata = _story_rule_source_metadata(entry)
        source_stamp = _story_rule_source_stamp(entry, relation_type)
        if existing is None:
            store.create_relationship(
                source_entity_id=source["id"],
                target_entity_id=target["id"],
                relation_type=relation_type,
                direction=relation_spec["direction"],
                status=status,
                source_stamp=source_stamp,
                metadata=source_metadata,
            )
            mark_created(module, "relationships", result=result)
        else:
            metadata = dict(existing.get("metadata") or {})
            if source_metadata["story_rule_source"].get("entry_key"):
                metadata["story_rule_source"] = source_metadata["story_rule_source"]
            changes: dict[str, Any] = {
                field: value
                for field, value in {
                    "source_entity_id": source["id"],
                    "target_entity_id": target["id"],
                    "relation_type": relation_type,
                    "direction": relation_spec["direction"],
                    "status": status,
                }.items()
                if existing.get(field) != value
            }
            changes["metadata"] = metadata
            if existing.get("source_stamp") != source_stamp:
                changes["source_stamp"] = source_stamp
            if changes and _sync_write(store, "relationship", existing, changes)[1]:
                mark_updated(module, "relationships", result=result)
            else:
                result["documents"][module]["applied"] += 1
    except StoryStateError as exc:
        mark_skipped(module, "relationships", f"{entry.get('title') or entry.get('source_name')}: {exc}", result=result)


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def process_fact(entry: Mapping[str, Any], *, entities: Any, result: Any, store: Any) -> None:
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
        existing = _find_fact_for_rule(
            store.list_facts(),
            entry,
            subject_id=subject["id"],
            predicate=predicate,
            object_entity_id=object_entity_id,
            object_value=object_value,
        )
        source_metadata = _story_rule_source_metadata(entry)
        source_stamp = _story_rule_source_stamp(entry, predicate)
        if existing is None:
            store.create_fact(
                subject_entity_id=subject["id"],
                predicate=predicate,
                object_entity_id=object_entity_id,
                object_value=object_value,
                status=status,
                source_stamp=source_stamp,
                metadata=source_metadata,
            )
            mark_created(module, "facts", result=result)
        else:
            metadata = dict(existing.get("metadata") or {})
            if source_metadata["story_rule_source"].get("entry_key"):
                metadata["story_rule_source"] = source_metadata["story_rule_source"]
            changes: dict[str, Any] = {
                field: value
                for field, value in {
                    "subject_entity_id": subject["id"],
                    "predicate": predicate,
                    "object_entity_id": object_entity_id,
                    "object_value": object_value,
                    "status": status,
                }.items()
                if existing.get(field) != value
            }
            changes["metadata"] = metadata
            if existing.get("source_stamp") != source_stamp:
                changes["source_stamp"] = source_stamp
            if changes and _sync_write(store, "fact", existing, changes)[1]:
                mark_updated(module, "facts", result=result)
            else:
                result["documents"][module]["applied"] += 1
    except StoryStateError as exc:
        mark_skipped(module, "facts", f"{entry.get('title') or entry.get('subject_name')}: {exc}", result=result)


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def can_reconcile(module: str, *, result: Any, view: Any) -> bool:
    document = view["documents"][module]
    module_result = result["documents"][module]
    return bool(
        document.get("exists")
        and document.get("valid")
        and document.get("has_rule_section")
        and module_result.get("skipped", 0) == 0
    )


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def source_belongs_to(record: Mapping[str, Any], module: str) -> bool:
    source = (record.get("metadata") or {}).get("story_rule_source") or {}
    return bool(
        _record_source_key(record)
        and source.get("module") == module
        and source.get("document_path") == STORY_ENTRY_DEFINITIONS[module]["path"]
    )


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def entity_natural_key(module: str, entry: Mapping[str, Any]) -> tuple[str, str] | None:
    try:
        candidate = _world_rule_entity(entry) if module == "world" else {
            "name": str(entry.get("name") or "").strip(),
            "kind": _canonical_rule_entity_kind(entry.get("kind")),
        }
    except StoryStateError:
        return None
    if not candidate.get("name"):
        return None
    return str(candidate["kind"]), str(candidate["name"])


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def remove_stale_record(record_type: str, record: Mapping[str, Any], *, notes_root: Any, result: Any, store: Any) -> None:
    """Remove state already deleted from Markdown.

    删除为什么带两枚令牌（K02 删除侧，DEV-20260927-028）：`revision_id` 服务端写一次
    不前进，只带它等于把作者刚改过的那一行静默删掉；`updated_at` 才是会前进的那枚。
    撞车抛 StoryStateError，外层那圈本来就 `mark_skipped` 并写进 `errors` ——
    "没删成"要报出来，不许藏。

    The target block is already gone. Dependent generated blocks still
    need removing, but positional hand-written blocks are left alone
    to avoid deleting a different block after indexes shift.
    """

    if record_type == "entity":
        relationships = store.list_relationships(entity_id=record["id"])
        facts = store.list_facts(entity_id=record["id"])
        for relationship in relationships:
            if _record_source_key(relationship).startswith("relationship:") or not _record_source_key(relationship):
                _remove_story_rule_block(notes_root, "relationship", relationship, store)
            store.delete_relationship(
                relationship["id"],
                expected_revision_id=relationship.get("revision_id"),
                expected_updated_at=relationship.get("updated_at"),
            )
            mark_deleted("relations", "relationships", result=result)
        for fact in facts:
            if _record_source_key(fact).startswith("fact:") or not _record_source_key(fact):
                _remove_story_rule_block(notes_root, "fact", fact, store)
            store.delete_fact(
                fact["id"],
                expected_revision_id=fact.get("revision_id"),
                expected_updated_at=fact.get("updated_at"),
            )
            mark_deleted("relations", "facts", result=result)
        _detach_entity_from_threads(store, str(record["id"]))
        # 上面几支子记录都带着会前进的令牌，实体自己也不能是裸的：
        # 这一支此前一枚都不带，作者刚改过的人物会被静默删掉（DEV-20260927-033 的判据）
        store.delete_entity(
            record["id"],
            expected_revision_id=record.get("revision_id"),
            expected_updated_at=record.get("updated_at"),
        )
        mark_deleted(_story_entity_module(record.get("kind")), "entities", result=result)
        return
    if record_type == "relationship":
        store.delete_relationship(
            record["id"],
            expected_revision_id=record.get("revision_id"),
            expected_updated_at=record.get("updated_at"),
        )
        mark_deleted("relations", "relationships", result=result)
        return
    if record_type == "fact":
        store.delete_fact(
            record["id"],
            expected_revision_id=record.get("revision_id"),
            expected_updated_at=record.get("updated_at"),
        )
        mark_deleted("relations", "facts", result=result)
        return
    store.delete_thread(
        record["id"],
        expected_revision_id=record.get("revision_id"),
        expected_updated_at=record.get("updated_at"),
    )
    mark_deleted("threads", "threads", result=result)

def sync_story_rule_documents(
    notes_root: str | Path,
    store: StoryStateStore,
) -> dict[str, Any]:
    """Import explicit root rule Markdown into the project's Story state.

    A valid document with an explicit rule section is reconciled in both
    directions: entries are imported/upserted and previously linked entries
    removed by the author are deleted from Story state. Missing files, empty
    files, invalid files, and files without an explicit rule section are never
    destructive. Natural keys keep hand-written blocks compatible while source
    metadata keeps generated GUI blocks tied to their exact identity.
    """

    with _STORY_RULE_WRITE_LOCK:
        view = read_story_rule_documents(notes_root, store.project_id)
        result = _sync_result(store.project_id)
        invalid_modules: set[str] = set()

        for module, document in view["documents"].items():
            module_result = {
                "path": document["path"],
                "status": document["status"],
                "valid": document["valid"],
                "entry_count": document.get("entry_count", 0),
                "applied": 0,
                "created": 0,
                "updated": 0,
                "deleted": 0,
                "skipped": 0,
            }
            result["documents"][module] = module_result
            for warning in document.get("warnings", []):
                result["warnings"].append(f"{module}: {warning}")
            if not document.get("valid", True):
                invalid_modules.add(module)
                for error in document.get("errors", []):
                    result["errors"].append(f"{module}: {error}")






        for module in ("world", "entities"):
            document = view["documents"][module]
            if module in invalid_modules or not document.get("exists") or not document.get("entry_count"):
                continue
            seen: set[tuple[str, str]] = set()
            for entry in document.get("entries", []):
                if module == "world":
                    candidate = _world_rule_entity(entry)
                else:
                    try:
                        candidate = {
                            "name": str(entry.get("name") or "").strip(),
                            "kind": _canonical_rule_entity_kind(entry.get("kind")),
                        }
                    except StoryStateError:
                        candidate = {"name": str(entry.get("name") or "").strip(), "kind": ""}
                key = (candidate["kind"], candidate["name"])
                if key in seen:
                    mark_skipped(module, "entities", f"duplicate entity block: {candidate['name']}", warning=True, result=result)
                    continue
                seen.add(key)
                process_entity(module, entry, result=result, store=store)

        entities = store.list_entities(status=None)



        relations_document = view["documents"]["relations"]
        if "relations" not in invalid_modules and relations_document.get("exists") and relations_document.get("entry_count"):
            seen_relationships: set[tuple[str, str, str]] = set()
            for entry in relations_document.get("relationships", []):
                key = (
                    str(entry.get("source_name") or "").strip(),
                    str(entry.get("target_name") or "").strip(),
                    str(entry.get("relation_type") or "").strip(),
                )
                if key in seen_relationships:
                    mark_skipped("relations", "relationships", f"duplicate relationship block: {key[0]}", warning=True, result=result)
                    continue
                seen_relationships.add(key)
                process_relationship(entry, entities=entities, result=result, store=store)
            seen_facts: set[tuple[str, str, str]] = set()
            for entry in relations_document.get("facts", []):
                key = (
                    str(entry.get("subject_name") or "").strip(),
                    str(entry.get("predicate") or "").strip(),
                    str(entry.get("object_name") or "").strip(),
                )
                if key in seen_facts:
                    mark_skipped("relations", "facts", f"duplicate fact block: {key[0]}", warning=True, result=result)
                    continue
                seen_facts.add(key)
                process_fact(entry, entities=entities, result=result, store=store)

        threads_document = view["documents"]["threads"]
        if "threads" not in invalid_modules and threads_document.get("exists") and threads_document.get("entry_count"):
            seen_titles: set[str] = set()
            chapters = store.list_chapters()
            for entry in threads_document.get("entries", []):
                title = str(entry.get("title") or "").strip()
                if title in seen_titles:
                    mark_skipped("threads", "threads", f"duplicate thread block: {title}", warning=True, result=result)
                    continue
                seen_titles.add(title)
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
                    source_key = str(entry.get("source_entry_key") or "").strip()
                    marker = entry.get("marker") or {}
                    marker_key = (
                        f"{marker.get('kind')}:{marker.get('id')}"
                        if marker.get("kind") and marker.get("id")
                        else ""
                    )
                    existing = next(
                        (
                            thread
                            for thread in store.list_threads()
                            if source_key
                            and _record_source_key(thread) in {source_key, marker_key}
                        ),
                        None,
                    )
                    if existing is None and marker.get("kind") == "thread" and marker.get("id"):
                        existing = next(
                            (
                                thread
                                for thread in store.list_threads()
                                if thread.get("id") == marker["id"]
                            ),
                            None,
                        )
                    if existing is None:
                        same_title = [thread for thread in store.list_threads() if thread.get("title") == title]
                        if len(same_title) > 1:
                            raise StoryStateError(f"ambiguous story line reference: {title}")
                    values = {
                        "title": title,
                        "summary": str(entry.get("summary") or "").strip(),
                        "status": status,
                        "entity_ids": entity_ids,
                        "chapter_ids": chapter_ids,
                    }
                    source_metadata = _story_rule_source_metadata(entry)
                    source_stamp = _story_rule_source_stamp(entry, title)
                    if existing is None:
                        store.create_thread(
                            **values,
                            source_stamp=source_stamp,
                            metadata=source_metadata,
                        )
                        mark_created("threads", "threads", result=result)
                    else:
                        metadata = dict(existing.get("metadata") or {})
                        if source_metadata["story_rule_source"].get("entry_key"):
                            metadata["story_rule_source"] = source_metadata["story_rule_source"]
                        changes = {
                            field: value
                            for field, value in values.items()
                            if existing.get(field) != value
                        }
                        changes["metadata"] = metadata
                        if existing.get("source_stamp") != source_stamp:
                            changes["source_stamp"] = source_stamp
                        if changes and _sync_write(store, "thread", existing, changes)[1]:
                            mark_updated("threads", "threads", result=result)
                        else:
                            result["documents"]["threads"]["applied"] += 1
                except StoryStateError as exc:
                    mark_skipped("threads", "threads", f"{title}: {exc}", result=result)





        if can_reconcile("world", result=result, view=view) or can_reconcile("entities", result=result, view=view):
            for module in ("world", "entities"):
                if not can_reconcile(module, result=result, view=view):
                    continue
                document = view["documents"][module]
                current_source_keys = {
                    str(entry.get("source_entry_key") or "").strip()
                    for entry in document.get("entries", [])
                    if str(entry.get("source_entry_key") or "").strip()
                }
                current_natural_keys = {
                    key
                    for entry in document.get("entries", [])
                    if (key := entity_natural_key(module, entry)) is not None
                }
                for entity in list(store.list_entities(status=None)):
                    if not source_belongs_to(entity, module):
                        continue
                    source_key = _record_source_key(entity)
                    natural_key = (entity.get("kind", ""), entity.get("name", ""))
                    if source_key in current_source_keys or natural_key in current_natural_keys:
                        continue
                    try:
                        remove_stale_record("entity", entity, notes_root=notes_root, result=result, store=store)
                    except StoryStateError as exc:
                        mark_skipped(module, "entities", f"delete {entity.get('name')}: {exc}", result=result)

        if can_reconcile("relations", result=result, view=view):
            entities = store.list_entities(status=None)
            document = view["documents"]["relations"]
            current_relationship_keys = {
                str(entry.get("source_entry_key") or "").strip()
                for entry in document.get("relationships", [])
                if str(entry.get("source_entry_key") or "").strip()
            }
            current_relationship_signatures: set[tuple[str, str, str]] = set()
            for entry in document.get("relationships", []):
                try:
                    source = _resolve_story_entity(entities, entry.get("source_name"))
                    target = _resolve_story_entity(entities, entry.get("target_name"))
                    relation_type = _resolve_rule_relation_type(store, entry.get("relation_type"))[0]
                except StoryStateError:
                    continue
                if source is not None and target is not None:
                    current_relationship_signatures.add((source["id"], target["id"], relation_type))

            for relationship in list(store.list_relationships()):
                if not source_belongs_to(relationship, "relations"):
                    continue
                source_key = _record_source_key(relationship)
                signature = (
                    relationship.get("source_entity_id"),
                    relationship.get("target_entity_id"),
                    relationship.get("relation_type"),
                )
                try:
                    relation_spec = store.resolve_relation_type(relationship.get("relation_type"))[1]
                except StoryStateError:
                    relation_spec = {}
                symmetric = relation_spec.get("direction") == "symmetric"
                present = signature in current_relationship_signatures or (
                    symmetric
                    and (signature[1], signature[0], signature[2]) in current_relationship_signatures
                )
                if source_key in current_relationship_keys or present:
                    continue
                try:
                    remove_stale_record("relationship", relationship, notes_root=notes_root, result=result, store=store)
                except StoryStateError as exc:
                    mark_skipped("relations", "relationships", f"delete relationship: {exc}", result=result)

            current_fact_keys = {
                str(entry.get("source_entry_key") or "").strip()
                for entry in document.get("facts", [])
                if str(entry.get("source_entry_key") or "").strip()
            }
            current_fact_signatures: set[tuple[Any, Any, Any, Any]] = set()
            for entry in document.get("facts", []):
                try:
                    subject = _resolve_story_entity(entities, entry.get("subject_name"))
                    object_entity = _resolve_story_entity(entities, entry.get("object_name"))
                except StoryStateError:
                    continue
                if subject is None:
                    continue
                object_id = object_entity["id"] if object_entity is not None else None
                object_value = None if object_entity is not None else str(entry.get("object_name") or "").strip()
                current_fact_signatures.add(
                    (subject["id"], str(entry.get("predicate") or "").strip().lower(), object_id, object_value)
                )
            for fact in list(store.list_facts()):
                if not source_belongs_to(fact, "relations"):
                    continue
                signature = (
                    fact.get("subject_entity_id"),
                    fact.get("predicate"),
                    fact.get("object_entity_id"),
                    fact.get("object_value"),
                )
                if _record_source_key(fact) in current_fact_keys or signature in current_fact_signatures:
                    continue
                try:
                    remove_stale_record("fact", fact, notes_root=notes_root, result=result, store=store)
                except StoryStateError as exc:
                    mark_skipped("relations", "facts", f"delete fact: {exc}", result=result)

        if can_reconcile("threads", result=result, view=view):
            document = view["documents"]["threads"]
            current_thread_keys = {
                str(entry.get("source_entry_key") or "").strip()
                for entry in document.get("entries", [])
                if str(entry.get("source_entry_key") or "").strip()
            }
            current_thread_titles = {
                str(entry.get("title") or "").strip() for entry in document.get("entries", [])
            }
            for thread in list(store.list_threads()):
                if not source_belongs_to(thread, "threads"):
                    continue
                if _record_source_key(thread) in current_thread_keys or thread.get("title") in current_thread_titles:
                    continue
                try:
                    remove_stale_record("thread", thread, notes_root=notes_root, result=result, store=store)
                except StoryStateError as exc:
                    mark_skipped("threads", "threads", f"delete {thread.get('title')}: {exc}", result=result)

        if invalid_modules:
            result["status"] = "partial" if result["changed"] else "invalid"
        elif result["errors"]:
            result["status"] = "partial"
        return result


def story_record_document_path(record_type: str, record: Mapping[str, Any]) -> str:
    """Return the project-relative author document owned by one Story record."""

    kind = str(record_type or "").strip().lower()
    if kind == "entity":
        module = _story_entity_module(record.get("kind"))
    elif kind in {"relationship", "fact"}:
        module = "relations"
    elif kind == "thread":
        module = "threads"
    else:
        raise StoryStateError(f"unsupported story record type: {record_type}")
    definition = STORY_ENTRY_DEFINITIONS.get(module)
    if definition is None:
        raise StoryStateError("unsupported story entry")
    return str(definition["path"])


def _story_entity_document_block(
    record: Mapping[str, Any], *, owner_world_name: str | None = None,
    character_profile: Mapping[str, Any] | None = None,
) -> tuple[str, str, str, str]:
    """Build the canonical marker block for an entity from the current record."""

    entity_kind = _single_line_rule_value(record.get("kind"))
    module = _story_entity_module(entity_kind)
    record_id = _single_line_rule_value(record.get("id"))
    marker = f"<!-- storyide:entity:{record_id} -->"
    name = _single_line_rule_value(record.get("name"))
    summary = _single_line_rule_value(record.get("summary"))
    if module == "entities":
        aliases = "、".join(
            _single_line_rule_value(alias)
            for alias in (record.get("aliases") or [])
            if _single_line_rule_value(alias)
        )
        block = _story_rule_block(
            marker,
            name,
            (
                ("类型", entity_kind),
                ("别名", aliases),
                ("简介", summary),
                ("状态", record.get("status")),
            ),
            status_allowed=ENTITY_STATUSES,
        )
        if entity_kind == "character":
            profile_lines = format_character_profile_lines(character_profile or {})
            if profile_lines:
                block = f"{block}\n" + "\n".join(profile_lines)
        return module, "人物", marker, block
    if module == "threads":
        block = _story_rule_block(
            marker,
            name,
            (("摘要", summary), ("状态", record.get("status"))),
            status_allowed=THREAD_STATUSES,
        )
        return module, "故事线", marker, block
    if module == "relations":
        block = _story_rule_block(
            marker,
            name,
            (("主体", name), ("关系", entity_kind), ("对象", summary or name), ("状态", record.get("status"))),
            status_allowed=RELATION_STATUSES,
        )
        return module, "关系", marker, block
    display_kind = _rule_display_entity_kind(entity_kind)
    world_value = summary or f"类型：{display_kind}"
    if summary:
        world_value = f"{summary}（类型：{display_kind}）"
    lines = [f"{marker}\n- {name}：{_single_line_rule_value(world_value)}"]
    if entity_kind == "world_rule":
        owner_field = format_owner_world_field(owner_world_name)
        if owner_field:
            lines.append(owner_field)
    block = "\n".join(lines)
    return module, "规则", marker, block


def _story_relationship_document_block(
    record: Mapping[str, Any], store: StoryStateStore
) -> tuple[str, str]:
    """Build the marker block for a relationship from project-owned endpoint names."""

    record_id = _single_line_rule_value(record.get("id"))
    source = store.get_entity(str(record.get("source_entity_id") or ""))
    target = store.get_entity(str(record.get("target_entity_id") or ""))
    if not record_id:
        raise StoryStateError("story relationship id is required for document sync")
    if source is None or target is None:
        raise StoryStateError("relationship endpoints must belong to this project")
    relation_type = _single_line_rule_value(record.get("relation_type"))
    try:
        canonical_type, relation_spec = store.resolve_relation_type(relation_type)
    except StoryStateError:
        canonical_type, relation_spec = relation_type, {}
    display_relation_type = (
        str(relation_spec.get("label") or canonical_type)
        if relation_spec.get("custom")
        else _rule_display_relation_type(canonical_type)
    )
    marker = f"<!-- storyide:relationship:{record_id} -->"
    block = _story_rule_block(
        marker,
        f"{source['name']}与{target['name']}：{display_relation_type}",
        (
            ("主体", source["name"]),
            ("关系", canonical_type),
            ("对象", target["name"]),
            ("状态", record.get("status")),
            ("说明", record.get("notes")),
        ),
        status_allowed=RELATION_STATUSES,
    )
    return marker, block


def _replace_story_entity_block(content: str, module: str, marker: str, block: str) -> str:
    """Replace exactly one generated entity block while retaining document surroundings."""

    marker_lines = _top_level_story_marker_indices(content)
    if len(marker_lines.get(marker, [])) != 1:
        raise StoryRevisionError(
            "story_document_source_conflict",
            "the linked entity marker is missing or duplicated",
            status=409,
        )

    lines = content.splitlines(keepends=True)
    start = marker_lines[marker][0]
    end = start + 1
    if module == "world":
        while end < len(lines) and not lines[end].strip():
            end += 1
        if end < len(lines) and lines[end].strip().startswith(("-", "*")):
            end += 1
            while end < len(lines):
                nested = lines[end].strip()
                if not nested.startswith(("-", "*")):
                    break
                field_text = nested[1:].strip()
                field_match = RULE_FIELD_RE.match(field_text)
                if not field_match or field_match.group("key").strip() != "所属世界":
                    break
                end += 1
    else:
        while end < len(lines) and not lines[end].strip():
            end += 1
        heading = HEADING_RE.match(lines[end].rstrip("\r\n")) if end < len(lines) else None
        if heading and len(heading.group("marks")) in {2, 3}:
            heading_level = len(heading.group("marks"))
            end += 1
            while end < len(lines):
                candidate = lines[end].rstrip("\r\n")
                next_heading = HEADING_RE.match(candidate)
                if _story_marker(candidate) or (next_heading and len(next_heading.group("marks")) <= heading_level):
                    break
                if candidate.strip() and not (
                    RULE_FIELD_RE.match(candidate) or candidate.strip().startswith(("-", "*"))
                ):
                    break
                end += 1
        else:
            while end < len(lines):
                candidate = lines[end].rstrip("\r\n")
                next_heading = HEADING_RE.match(candidate)
                if _story_marker(candidate) or (next_heading and len(next_heading.group("marks")) <= 3):
                    break
                end += 1
    while end < len(lines) and not lines[end].strip():
        end += 1

    newline = "\r\n" if "\r\n" in content else "\n"
    replacement = block.replace("\n", newline).rstrip("\r\n") + newline
    if end < len(lines):
        replacement += newline
    return "".join(lines[:start]) + replacement + "".join(lines[end:])


def sync_story_record(
    notes_root: str | Path,
    store: StoryStateStore,
    record_type: str,
    record: Mapping[str, Any],
    *,
    before_finalize: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Persist a newly-created Story record in its author-facing Markdown.

    SQLite remains the structured index, while the generated Markdown block is
    the visible, editable project document. This one entry point is shared by
    HTTP/MCP callers so the two representations cannot silently diverge on
    creation.
    """

    kind = str(record_type or "").strip().lower()
    record_id = _single_line_rule_value(record.get("id"))
    if not record_id:
        raise StoryStateError("story record id is required for document sync")
    # Store the generated marker identity before writing the block.  This is
    # what lets a later Markdown save distinguish “author removed this GUI
    # record” from an unrelated hand-written entry with the same title.
    persisted_record = _persist_story_record_source(store, kind, record)
    # API callers pass the freshly-created dict through this function. Keep
    # its revision/metadata current after the source link write so a delete
    # immediately following creation does not fail against a stale timestamp.
    if isinstance(record, dict):
        record.update(persisted_record)

    if kind == "entity":
        owner_world_name = None
        character_profile = None
        if str(record.get("kind") or "").strip() == "world_rule":
            owner = store.get_world_rule_owner(record_id)
            owner_world_name = (owner.get("owner_world") or {}).get("name")
        elif str(record.get("kind") or "").strip() == "character":
            character_profile = store.get_character_profile(record_id).get("profile") or {}
        module, section_title, marker, block = _story_entity_document_block(
            record, owner_world_name=owner_world_name, character_profile=character_profile
        )
        return _append_story_rule_block(
            notes_root, module, section_title, marker, block, store=store, before_finalize=before_finalize
        )

    if kind == "relationship":
        marker, block = _story_relationship_document_block(record, store)
        return _append_story_rule_block(
            notes_root, "relations", "关系", marker, block, store=store, before_finalize=before_finalize
        )

    if kind == "fact":
        subject = store.get_entity(str(record.get("subject_entity_id") or ""))
        if subject is None:
            raise StoryStateError("fact subject must belong to this project")
        object_entity = None
        if record.get("object_entity_id"):
            object_entity = store.get_entity(str(record["object_entity_id"]))
            if object_entity is None:
                raise StoryStateError("fact object must belong to this project")
        object_name = object_entity["name"] if object_entity else record.get("object_value")
        predicate = _single_line_rule_value(record.get("predicate"))
        marker = f"<!-- storyide:fact:{record_id} -->"
        block = _story_rule_block(
            marker,
            f"{subject['name']}{predicate}{object_name}",
            (
                ("主体", subject["name"]),
                ("谓词", predicate),
                ("对象", object_name),
                ("状态", record.get("status")),
            ),
            status_allowed=FACT_STATUSES,
        )
        return _append_story_rule_block(
            notes_root, "relations", "事实", marker, block, store=store, before_finalize=before_finalize
        )

    if kind == "thread":
        entity_names = []
        for entity_id in record.get("entity_ids") or []:
            entity = store.get_entity(str(entity_id))
            if entity is not None:
                entity_names.append(entity["name"])
        marker = f"<!-- storyide:thread:{record_id} -->"
        block = _story_rule_block(
            marker,
            record.get("title"),
            (
                ("摘要", record.get("summary")),
                ("状态", record.get("status")),
                ("人物", "、".join(entity_names)),
            ),
            status_allowed=THREAD_STATUSES,
        )
        return _append_story_rule_block(
            notes_root, "threads", "故事线", marker, block, store=store, before_finalize=before_finalize
        )

    raise StoryStateError(f"unsupported story record type: {record_type}")


def update_story_entity_record(
    notes_root: str | Path,
    store: StoryStateStore,
    entity_id: str,
    *,
    expected_revision_id: str | None,
    expected_updated_at: str | None = None,
    **changes: Any,
) -> dict[str, Any]:
    """Update an entity with CAS and synchronize its linked generated Markdown block."""

    current = store.get_entity(entity_id)
    if current is None:
        raise StoryStateError("entity not found")
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    if expected_revision_id != current.get("revision_id"):
        raise StoryRevisionError("revision_conflict", "revision conflict: the entity version is stale", status=409)
    if expected_updated_at is not None and expected_updated_at != current.get("updated_at"):
        raise StoryRevisionError("revision_conflict", "revision conflict: entity changed before it was saved", status=409)

    source = (current.get("metadata") or {}).get("story_rule_source")
    if not isinstance(source, Mapping) or not source:
        updated = store.update_entity(
            entity_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": None,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    source_module = str(source.get("module") or "").strip()
    source_path = str(source.get("document_path") or "").strip()
    definition = STORY_ENTRY_DEFINITIONS.get(source_module)
    if definition is None or source_path != definition["path"]:
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked entity document identity is invalid", status=409
        )
    if str(source.get("entry_key") or "") != f"entity:{entity_id}":
        raise StoryRevisionError(
            "story_document_source_conflict", "the entity does not own a generated marker block", status=409
        )

    updated_record = {**current, **changes}
    owner_world_name = None
    character_profile = None
    if str(updated_record.get("kind") or "").strip() == "world_rule":
        owner = store.get_world_rule_owner(entity_id)
        owner_world_name = (owner.get("owner_world") or {}).get("name")
    elif str(updated_record.get("kind") or "").strip() == "character":
        character_profile = store.get_character_profile(entity_id).get("profile") or {}
    module, _section_title, marker, block = _story_entity_document_block(
        updated_record, owner_world_name=owner_world_name, character_profile=character_profile
    )
    if module != source_module:
        raise StoryRevisionError(
            "story_document_source_conflict", "changing this entity type would move its linked document", status=409
        )

    root = Path(notes_root).expanduser().resolve()
    target = (root / source_path).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    if not target.is_file():
        raise StoryRevisionError(
            "story_document_source_conflict", "the linked entity document is missing", status=409
        )
    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc
    new_content = _replace_story_entity_block(content, module, marker, block)

    if new_content == content:
        updated = store.update_entity(
            entity_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": source_path,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    updated_entity: dict[str, Any] = {}

    def finalize_entity(_document_result: dict[str, Any]) -> None:
        updated_entity.update(
            store.update_entity(
                entity_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
                **changes,
            )
        )

    operation = _write_story_document(
        store,
        root,
        source_path,
        new_content,
        expected_fingerprint=content_fingerprint(content),
        before_finalize=finalize_entity,
    )
    updated_entity["document_sync"] = {
        "path": source_path,
        "changed": True,
        "operation_id": operation.get("operation_id"),
        "chapter_revision_id": operation.get("chapter_revision_id"),
    }
    return updated_entity


def update_story_relationship_record(
    notes_root: str | Path,
    store: StoryStateStore,
    relationship_id: str,
    *,
    expected_revision_id: str | None,
    expected_updated_at: str | None = None,
    **changes: Any,
) -> dict[str, Any]:
    """Update a relationship with CAS and synchronize its linked Markdown block."""

    current = store.get_relationship(relationship_id)
    if current is None:
        raise StoryStateError("relationship not found")
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError("expected_revision_required", "expected_revision_id is required")
    if expected_revision_id != current.get("revision_id"):
        raise StoryRevisionError("revision_conflict", "revision conflict: relationship version is stale", status=409)
    if expected_updated_at is not None and expected_updated_at != current.get("updated_at"):
        raise StoryRevisionError("revision_conflict", "revision conflict: relationship changed before it was saved", status=409)

    source = (current.get("metadata") or {}).get("story_rule_source")
    if not isinstance(source, Mapping) or not source:
        updated = store.update_relationship(
            relationship_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": None,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    source_path = str(source.get("document_path") or "").strip()
    definition = STORY_ENTRY_DEFINITIONS.get("relations")
    if (
        source.get("module") != "relations"
        or definition is None
        or source_path != definition["path"]
        or str(source.get("entry_key") or "") != f"relationship:{relationship_id}"
    ):
        raise StoryRevisionError(
            "story_document_source_conflict",
            "the linked relationship document identity is invalid",
            status=409,
        )

    validation_values = {
        key: current[key]
        for key in (
            "source_entity_id",
            "target_entity_id",
            "relation_type",
            "direction",
            "evidence",
            "status",
            "valid_from",
            "valid_to",
            "visibility",
            "source",
            "confidence",
            "revision_id",
            "source_stamp",
            "notes",
            "metadata",
        )
    }
    validation_values.update(changes)
    store.validate_relationship_input(**validation_values)
    updated_record = {**current, **changes}
    marker, block = _story_relationship_document_block(updated_record, store)
    root = Path(notes_root).expanduser().resolve()
    target = (root / source_path).resolve()
    if not validate_path_security(str(root), target):
        raise StoryStateError("invalid story rule document path")
    if not target.is_file():
        raise StoryRevisionError(
            "story_document_source_conflict",
            "the linked relationship document is missing",
            status=409,
        )
    try:
        content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc
    new_content = _replace_story_entity_block(content, "relations", marker, block)

    if new_content == content:
        updated = store.update_relationship(
            relationship_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **changes,
        )
        updated["document_sync"] = {
            "path": source_path,
            "changed": False,
            "operation_id": None,
            "chapter_revision_id": None,
        }
        return updated

    updated_relationship: dict[str, Any] = {}

    def finalize_relationship(_document_result: dict[str, Any]) -> None:
        updated_relationship.update(
            store.update_relationship(
                relationship_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
                **changes,
            )
        )

    operation = _write_story_document(
        store,
        root,
        source_path,
        new_content,
        expected_fingerprint=content_fingerprint(content),
        before_finalize=finalize_relationship,
    )
    updated_relationship["document_sync"] = {
        "path": source_path,
        "changed": True,
        "operation_id": operation.get("operation_id"),
        "chapter_revision_id": operation.get("chapter_revision_id"),
    }
    return updated_relationship
