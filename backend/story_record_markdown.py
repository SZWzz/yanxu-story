"""Generated Markdown blocks for story records plus the sync/update use cases writing them."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .story_documents import content_fingerprint
from .story_entry_identity import (
    AppliedRuleEntry,
    EntryDecision,
    assign_entries_to_records,
    entry_marker_key,
)
from .story_entry_tombstones import (
    ReviveClaim,
    forget_tombstones,
    purge_expired_tombstones,
    revive_tombstoned_entries,
    tombstone_record,
)
from . import story_thread_repository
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
from .story_world_rule_markdown import (
    format_owner_world_field,
    format_world_rule_profile_lines,
    is_owner_world_field,
    is_world_rule_profile_field,
)
from .story_profile_markdown import format_character_profile_lines
from .story_character_profile_sync import apply_markdown_character_profile
from .story_world_profile_markdown import format_world_profile_lines, is_world_profile_field
from .story_organization_profile_markdown import (
    format_organization_profile_lines,
    is_organization_profile_field,
)
from .story_faction_profile_markdown import format_faction_profile_lines, is_faction_profile_field
from .story_place_profile_markdown import format_place_profile_lines, is_place_profile_field
from .story_term_profile_markdown import format_term_profile_lines, is_term_profile_field
from .story_object_profile_markdown import format_object_profile_lines, is_object_profile_field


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

    唯一实现已搬到 `backend/story_thread_repository.py#detach_entity` ——
    **可恢复删除**那条路（tombstone，在 `backend/story_entry_tombstones.py` 里）与显式删除
    这条路共用同一份，不再各写一份（教训见 DEV-20260927-022）。这里保留同签名薄转发。
    """

    return story_thread_repository.detach_entity(store, entity_id)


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
        # 恢复冲突 C6：**显式删除优先于可恢复删除**。作者在详情页确认删掉的东西，不许以后再被
        # 一次"粘回"复活；连它级联删掉的子记录遗留的 tombstone 一起忘掉。
        forget_tombstones(store, [str(item["id"]) for _child_type, item in records])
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
        # 可恢复删除（tombstone）：进 tombstone **不算 deleted**。作者 2026-10-03 裁定"保留跨保存
        # 剪下再粘回的恢复能力"之后，"删掉"与"还能粘回来"是两件事，所以单开一桶；
        # 清场三门读的 `skipped`/`errors` 一律不动。
        "tombstoned": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        # 本轮按 marker/自然键粘回来的记录（可恢复删除的另一半）。
        "revived": [],
        "skipped": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
        "errors": [],
        "warnings": [],
        # 内部回执（§1.1/§1.3）：每条**真的写进数据库**的条目换成一个 AppliedRuleEntry，
        # 供 Plan B 的 promotion 使用。关系与事实分别编号，不能共用一个局部下标。
        "applied_entries": {
            key: [] for key in ("entities", "relationships", "facts", "world", "threads")
        },
        "needs_decision": [],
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
def mark_tombstoned(module: str, record_type: str, *, result: Any) -> None:
    """记一条**可恢复删除**：活表里的行没了，但它在 tombstone 里等着被粘回来。

    刻意不进 `deleted`（那是"真的没了"），也不动 `skipped`/`errors` ——
    清场的三道门（`#_module_has_application_error`、`#can_reconcile`、模块执行门）读的正是它们。
    """

    result["documents"][module]["tombstoned"] += 1
    result["tombstoned"][record_type] += 1
    result["changed"] = True


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def mark_skipped(module: str, record_type: str, message: str, *, warning: bool=False, result: Any) -> None:
    result["documents"][module]["skipped"] += 1
    result["skipped"][record_type] += 1
    target = result["warnings"] if warning else result["errors"]
    target.append(f"{module}: {message}")


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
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
        normalized_world_rule_profile = None
        if candidate["kind"] == "world_rule" and entry.get("profile_fields_present"):
            # Validate child fields before this generic sync path creates or
            # updates the parent entity. Invalid profile text must not leave a
            # partially imported world rule behind.
            from .story_world_rule_profile_rules import normalize_world_rule_profile

            normalized_world_rule_profile = normalize_world_rule_profile(entry.get("profile") or {})
        normalized_world_profile = None
        if candidate["kind"] == "world" and entry.get("world_profile_fields_present"):
            from .story_world_profile_rules import normalize_world_profile

            normalized_world_profile = normalize_world_profile(entry.get("world_profile") or {})
        normalized_organization_profile = None
        if candidate["kind"] == "organization" and entry.get("organization_profile_fields_present"):
            from .story_organization_profile_rules import normalize_organization_profile

            normalized_organization_profile = normalize_organization_profile(
                entry.get("organization_profile") or {}
            )
        normalized_faction_profile = None
        if candidate["kind"] == "faction" and entry.get("faction_profile_fields_present"):
            from .story_faction_profile_rules import normalize_faction_profile

            normalized_faction_profile = normalize_faction_profile(entry.get("faction_profile") or {})
        normalized_place_profile = None
        if candidate["kind"] in {"place", "location"} and entry.get("place_profile_fields_present"):
            from .story_place_profile_rules import normalize_place_profile

            normalized_place_profile = normalize_place_profile(entry.get("place_profile") or {})
        normalized_term_profile = None
        if candidate["kind"] == "term" and entry.get("term_profile_fields_present"):
            from .story_term_profile_rules import normalize_term_profile

            normalized_term_profile = normalize_term_profile(entry.get("term_profile") or {})
        normalized_object_profile = None
        if candidate["kind"] in {"object", "item"} and entry.get("object_profile_fields_present"):
            from .story_object_profile_rules import normalize_object_profile

            normalized_object_profile = normalize_object_profile(entry.get("object_profile") or {})
        owner_world_id = None
        if candidate["kind"] == "world_rule":
            owner_world_id = story_world_rule_sync.resolve_markdown_owner_world_id(
                store, entry.get("owner_world_name")
            )
        apply_world_rule_profile = None
        if candidate["kind"] == "world_rule" and entry.get("profile_fields_present"):
            from .story_world_rule_profile_sync import apply_markdown_world_rule_profile

            apply_world_rule_profile = apply_markdown_world_rule_profile
        apply_world_profile = None
        if candidate["kind"] == "world" and entry.get("world_profile_fields_present"):
            from .story_world_profile_sync import apply_markdown_world_profile

            apply_world_profile = apply_markdown_world_profile
        apply_organization_profile = None
        if candidate["kind"] == "organization" and entry.get("organization_profile_fields_present"):
            from .story_organization_profile_sync import apply_markdown_organization_profile

            apply_organization_profile = apply_markdown_organization_profile
        apply_faction_profile = None
        if candidate["kind"] == "faction" and entry.get("faction_profile_fields_present"):
            from .story_faction_profile_sync import apply_markdown_faction_profile

            apply_faction_profile = apply_markdown_faction_profile
        apply_place_profile = None
        if candidate["kind"] in {"place", "location"} and entry.get("place_profile_fields_present"):
            from .story_place_profile_sync import apply_markdown_place_profile

            apply_place_profile = apply_markdown_place_profile
        apply_term_profile = None
        if candidate["kind"] == "term" and entry.get("term_profile_fields_present"):
            from .story_term_profile_sync import apply_markdown_term_profile

            apply_term_profile = apply_markdown_term_profile
        apply_object_profile = None
        if candidate["kind"] in {"object", "item"} and entry.get("object_profile_fields_present"):
            from .story_object_profile_sync import apply_markdown_object_profile

            apply_object_profile = apply_markdown_object_profile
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
                if apply_world_rule_profile is not None:
                    apply_world_rule_profile(store, created["id"], normalized_world_rule_profile)
            elif apply_world_profile is not None:
                apply_world_profile(store, created["id"], normalized_world_profile)
            elif apply_organization_profile is not None:
                apply_organization_profile(store, created["id"], normalized_organization_profile)
            elif apply_faction_profile is not None:
                apply_faction_profile(store, created["id"], normalized_faction_profile)
            elif apply_place_profile is not None:
                apply_place_profile(store, created["id"], normalized_place_profile)
            elif apply_term_profile is not None:
                apply_term_profile(store, created["id"], normalized_term_profile)
            elif apply_object_profile is not None:
                apply_object_profile(store, created["id"], normalized_object_profile)
            elif candidate["kind"] == "character" and entry.get("profile_fields_present"):
                apply_markdown_character_profile(
                    store,
                    created["id"],
                    entry.get("profile") or {},
                )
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
        profile_changed = False
        if candidate["kind"] == "character" and entry.get("profile_fields_present"):
            parsed_profile = entry.get("profile") or {}
            profile_changed = apply_markdown_character_profile(
                store, existing["id"], parsed_profile
            )
        world_rule_profile_changed = False
        if apply_world_rule_profile is not None:
            world_rule_profile_changed = apply_world_rule_profile(
                store, existing["id"], normalized_world_rule_profile
            )
        world_profile_changed = False
        if apply_world_profile is not None:
            world_profile_changed = apply_world_profile(
                store, existing["id"], normalized_world_profile
            )
        organization_profile_changed = False
        if apply_organization_profile is not None:
            organization_profile_changed = apply_organization_profile(
                store, existing["id"], normalized_organization_profile
            )
        faction_profile_changed = False
        if apply_faction_profile is not None:
            faction_profile_changed = apply_faction_profile(store, existing["id"], normalized_faction_profile)
        place_profile_changed = False
        if apply_place_profile is not None:
            place_profile_changed = apply_place_profile(store, existing["id"], normalized_place_profile)
        term_profile_changed = False
        if apply_term_profile is not None:
            term_profile_changed = apply_term_profile(store, existing["id"], normalized_term_profile)
        object_profile_changed = False
        if apply_object_profile is not None:
            object_profile_changed = apply_object_profile(store, existing["id"], normalized_object_profile)
        if entity_changed or profile_changed or world_rule_profile_changed or world_profile_changed or organization_profile_changed or faction_profile_changed or place_profile_changed or term_profile_changed or object_profile_changed:
            mark_updated(module, "entities", result=result)
            return str(existing["id"]), "updated"
        result["documents"][module]["applied"] += 1
        return str(existing["id"]), "unchanged"
    except StoryStateError as exc:
        mark_skipped(module, "entities", f"{entry.get('name') or entry.get('title')}: {exc}", result=result)
        return None


# Lifted from the nested closure in sync_story_rule_documents (step 2b, 2026-10-02).
def process_relationship(
    entry: Mapping[str, Any],
    *,
    entities: Any,
    result: Any,
    store: Any,
    assigned: Any = _UNASSIGNED,
) -> None:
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
def process_fact(
    entry: Mapping[str, Any],
    *,
    entities: Any,
    result: Any,
    store: Any,
    assigned: Any = _UNASSIGNED,
) -> None:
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
_TOMBSTONE_BUCKETS = {
    "entity": "entities",
    "relationship": "relationships",
    "fact": "facts",
    "thread": "threads",
}


def remove_stale_record(record_type: str, record: Mapping[str, Any], *, notes_root: Any, result: Any, store: Any) -> None:
    """把"已经从 Markdown 里消失"的记录**可恢复地**删掉（tombstone）。

    作者 2026-10-03 裁定保留跨保存"剪下再粘回"的恢复能力（`docs/DEVELOPMENT.md#DEV-20261003-022`，
    设计 §4.2），所以这里**不再物理删除、也不再动作者的 Markdown**：整行快照（含会被外键级联或
    显式清理带走的关联行）落进 `story_entry_tombstones`，然后才走既有的删除路径把活表里的行移走。
    粘回时按原 ID 写回 —— `backend/story_entry_tombstones.py#revive_tombstoned_entries`。

    两条边界：

    * 删除为什么带两枚令牌（K02 删除侧，DEV-20260927-028）：`revision_id` 服务端写一次不前进，
      只带它等于把作者刚改过的那一行静默删掉；`updated_at` 才是会前进的那枚。撞车抛
      `StoryStateError`，外层那圈本来就 `mark_skipped` 并写进 `errors` —— "没删成"要报出来，不许藏。
    * `notes_root` 留在签名里（四个清场调用点按这个形状读），但**本函数不再写盘**：删生成块那件事
      归显式删除那条路（`#_delete_story_record_impl`），可恢复删除的判据里没有"文件副作用"这一项。
    """

    if record_type == "entity":
        module = _story_entity_module(record.get("kind"))
        natural_key = f"{record.get('kind', '')}:{record.get('name', '')}"
    elif record_type in {"relationship", "fact"}:
        module, natural_key = "relations", ""
    else:
        module, natural_key = "threads", ""
    tombstone_record(
        store,
        record_type,
        record,
        module=module,
        source_key=_record_source_key(record),
        natural_key=natural_key,
        reason="rule-document-removal",
    )
    mark_tombstoned(module, _TOMBSTONE_BUCKETS[record_type], result=result)

@dataclass(frozen=True)
class PreparedEntry:
    """一条通过预检的条目：原始条目 + 预检算好的候选（名字/类型）。"""

    entry: Mapping[str, Any]
    candidate: Mapping[str, Any]


@dataclass
class PreparedDocumentEntries:
    """一个模块的条目预检结果：任何 mutation 之前算好，供执行门消费。"""

    entries: list[PreparedEntry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _prepare_entity_entries(
    module: str, entries: Sequence[Mapping[str, Any]]
) -> PreparedDocumentEntries:
    """世界/人物条目的模块预检（§1.3）。

    解析不了的条目（未知类型、缺名字）进 `errors` ⇒ **整个模块冻结**：不猜 kind、不猜名字、
    不写任何一行。这是修订设计比原稿更严的地方（§0.2），也是"安全阀在写入之前"的一部分。
    """

    prepared = PreparedDocumentEntries()
    for entry in entries:
        try:
            if module == "world":
                candidate = _world_rule_entity(entry)
                if not str(candidate.get("name") or "").strip():
                    raise StoryStateError("world rule name is required")
            else:
                name = str(entry.get("name") or "").strip()
                if not name:
                    raise StoryStateError("entity name is required")
                kind = _canonical_rule_entity_kind(entry.get("kind"))
                if module == "world_profiles" and kind != "world":
                    raise StoryStateError("world profile documents may only contain world entries")
                candidate = {
                    "name": name,
                    "kind": kind,
                }
                if module == "world_profiles" and entry.get("world_profile_fields_present"):
                    from .story_world_profile_rules import normalize_world_profile

                    normalize_world_profile(entry.get("world_profile") or {})
                if kind == "organization" and entry.get("organization_profile_fields_present"):
                    from .story_organization_profile_rules import normalize_organization_profile

                    normalize_organization_profile(entry.get("organization_profile") or {})
                if kind == "faction" and entry.get("faction_profile_fields_present"):
                    from .story_faction_profile_rules import normalize_faction_profile

                    normalize_faction_profile(entry.get("faction_profile") or {})
            if module == "world" and candidate.get("kind") in {"place", "location"} and entry.get("place_profile_fields_present"):
                from .story_place_profile_rules import normalize_place_profile

                normalize_place_profile(entry.get("place_profile") or {})
            if module == "world" and candidate.get("kind") == "term" and entry.get("term_profile_fields_present"):
                from .story_term_profile_rules import normalize_term_profile

                normalize_term_profile(entry.get("term_profile") or {})
            if module == "world" and candidate.get("kind") in {"object", "item"} and entry.get("object_profile_fields_present"):
                from .story_object_profile_rules import normalize_object_profile

                normalize_object_profile(entry.get("object_profile") or {})
            prepared.entries.append(PreparedEntry(entry=entry, candidate=candidate))
        except StoryStateError as exc:
            prepared.errors.append(f"{entry.get('name') or entry.get('title') or '?'}: {exc}")
    return prepared


def _report_module_blocked(
    module: str,
    decision: EntryDecision,
    prepared: PreparedDocumentEntries,
    *,
    result: dict[str, Any],
) -> None:
    """把"本轮不动这一模块"的原因与**有界**候选报出去（§1.3、§1.1 的公开投影）。"""

    for error in prepared.errors:
        result["errors"].append(f"{module}: {error}")
    for item in decision.needs_decision:
        entry = item.get("entry") or {}
        result["needs_decision"].append(
            {
                "module": module,
                "reason": item.get("reason"),
                "entry": {
                    "name": entry.get("name"),
                    "source_entry_key": entry.get("source_entry_key"),
                    "source_line": entry.get("source_line"),
                },
                "candidates": [
                    {
                        "id": row.get("id"),
                        "name": row.get("name"),
                        "source_entry_key": row.get("source_entry_key"),
                    }
                    for row in (item.get("records") or [])
                ],
            }
        )
    document = result["documents"].setdefault(module, {})
    # 只在真的发生时加这两格：既有 GOLDEN 投影对 module 字典是**逐键**比较，稳定顺序的夹具
    # 不该因为"多了一个恒为 0 的字段"而变化。
    if decision.needs_decision or prepared.errors:
        document["needs_decision"] = len(decision.needs_decision) + len(prepared.errors)
        document["sync_status"] = "needs_author_decision"
        if result["status"] == "synced":
            result["status"] = "needs_author_decision"


def _module_has_application_error(module: str, *, result: Mapping[str, Any]) -> bool:
    """本轮这个模块有没有"没写成功"的记录：有就不清场（§1.3 的后置门）。"""

    document = (result.get("documents") or {}).get(module) or {}
    if document.get("skipped"):
        return True
    prefix = f"{module}:"
    return any(str(item).startswith(prefix) for item in (result.get("errors") or []))


def apply_document_decision(
    module: str,
    entries: Sequence[Mapping[str, Any]],
    records: Sequence[Mapping[str, Any]],
    decision: EntryDecision,
    prepared: PreparedDocumentEntries,
    *,
    result: dict[str, Any],
    view: Any,
    report_module_blocked: Callable[..., None],
    apply_prepared_entry: Callable[..., tuple[str, str, str] | None],
    module_has_application_error: Callable[..., bool],
    can_reconcile: Callable[..., bool],
    reconcile_stale_candidates: Callable[[], None],
) -> list[AppliedRuleEntry]:
    """§1.3 的模块执行门：裁决与预检错误必须在**任何写入之前**生效。

    裁决 ⇒ 本模块本轮不更新、不创建、不删除（§0.2 的文档模块冻结），连 `decision.matched`
    里那些"看起来安全"的认领也不执行 —— 整模块冻结才是可解释的语义，部分执行会让下一次
    同步面对一个半新半旧的状态。

    `apply_prepared_entry` 返回 `(record_type, record_id, action)`，且**只有真的写进数据库**
    才返回；写失败（含被 CAS 挡下）返回 `None`，于是 promotion 回执里不会出现一个假 ID。
    """

    if decision.needs_decision or prepared.errors:
        report_module_blocked(module, decision, prepared, result=result)
        return []

    applied_entries: list[AppliedRuleEntry] = []
    allowed = set(decision.matched) | set(decision.created)
    for entry_index in range(len(entries)):
        if entry_index not in allowed:
            continue
        existing_index = decision.matched.get(entry_index)
        existing = records[existing_index] if existing_index is not None else None
        applied = apply_prepared_entry(
            prepared.entries[entry_index], existing=existing, entry_index=entry_index
        )
        if applied is None:
            continue
        record_type, record_id, action = applied
        applied_entries.append(
            AppliedRuleEntry(
                entry_index=entry_index,
                record_type=record_type,
                record_id=record_id,
                action=action,
            )
        )

    # can_reconcile 必须在执行后的 skipped/errors 已知时再检查（§1.3）。
    if not module_has_application_error(module, result=result) and can_reconcile(
        module, result=result, view=view
    ):
        reconcile_stale_candidates()
    return applied_entries


def _reconcile_stale_candidates_claimed(
    module: str,
    *,
    store: Any,
    notes_root: Any,
    records: Sequence[Mapping[str, Any]],
    stale_indexes: Sequence[int],
    result: dict[str, Any],
) -> None:
    """清场：判据换成"**本轮没有被认领**"（§4.2），动作换成可恢复删除（tombstone）。

    为什么这两件事必须同一次换（设计 §10）：按认领判定会拿掉"位置键还在文档里"那层豁免
    —— 删掉「甲」之后「乙」占了 `position:0`，旧判据因此把甲那条记录豁免掉，留下一个删不掉的
    幽灵；只有动作已经是 tombstone，这一步才不销毁作者的数据。

    CAS 用**本轮读到的快照**（`records` 就是那一份，`stale_indexes` 是它的下标）：
    重读一遍会把并发写者的新令牌当成自己的基准，那样"带着过期令牌的删除"照样落地
    （`tests/test_story_knowledge_cas.py` 钉的就是这一幕）。
    """

    for index in stale_indexes:
        record = records[index]
        try:
            remove_stale_record(
                "entity", record, notes_root=notes_root, result=result, store=store
            )
        except StoryStateError as exc:
            mark_skipped(module, "entities", f"delete {record.get('name')}: {exc}", result=result)



def _endpoints_key(source_id: Any, target_id: Any, *, symmetric: bool) -> tuple[str, str]:
    """对称类型的端点排序后取键：`甲→乙` 与 `乙→甲` 是同一件事。"""

    pair = (str(source_id or ""), str(target_id or ""))
    return (pair[1], pair[0]) if symmetric else pair


def _entry_relationship_key(
    store: Any, entities: Any, entry: Mapping[str, Any]
) -> tuple[str, tuple[str, str]] | None:
    """关系条目的自然键：`(规范化关系类型, 端点)`；解析不出来回 `None`（处理器会报错跳过）。"""

    try:
        relation_type, relation_spec = _resolve_rule_relation_type(store, entry.get("relation_type"))
        source = _resolve_story_entity(entities, entry.get("source_name"))
        target = _resolve_story_entity(entities, entry.get("target_name"))
    except StoryStateError:
        return None
    if source is None or target is None:
        return None
    return (
        relation_type,
        _endpoints_key(
            source["id"], target["id"], symmetric=relation_spec.get("direction") == "symmetric"
        ),
    )


def _stored_relationship_key(store: Any, row: Mapping[str, Any]) -> Any:
    try:
        relation_type, relation_spec = store.resolve_relation_type(row.get("relation_type"))
    except StoryStateError:
        return None
    return (
        relation_type,
        _endpoints_key(
            row.get("source_entity_id"),
            row.get("target_entity_id"),
            symmetric=relation_spec.get("direction") == "symmetric",
        ),
    )


def _entry_fact_key(entities: Any, entry: Mapping[str, Any]) -> tuple[Any, ...] | None:
    """事实的自然键：`(主体, 谓词, 对象实体 或 文字值)`。

    实体对象与文字值**不合并成同一个键**（§1.2）：`对象：乙` 与 `对象：雾港` 是两条事实。
    """

    try:
        subject = _resolve_story_entity(entities, entry.get("subject_name"))
    except StoryStateError:
        return None
    if subject is None:
        return None
    predicate = str(entry.get("predicate") or "").strip().lower()
    if not predicate:
        return None
    try:
        object_entity = _resolve_story_entity(entities, entry.get("object_name"))
    except StoryStateError:
        return None
    if object_entity is not None:
        return (str(subject["id"]), predicate, str(object_entity["id"]), None)
    return (str(subject["id"]), predicate, None, str(entry.get("object_name") or "").strip())


def _stored_fact_key(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        str(row.get("subject_entity_id") or ""),
        str(row.get("predicate") or ""),
        row.get("object_entity_id"),
        row.get("object_value"),
    )


def _entry_thread_key(entry: Mapping[str, Any]) -> tuple[str, str] | None:
    title = str(entry.get("title") or "").strip()
    return ("thread", title) if title else None


def _stored_thread_key(row: Mapping[str, Any]) -> tuple[str, str] | None:
    title = str(row.get("title") or "").strip()
    return ("thread", title) if title else None



def _created_record_id(fresh_records: Any, key_of: Any, entry_key: Any) -> str:
    """新建条目的真实 ID：按自然键在**刚写完**的快照里找它自己那一条。"""

    if entry_key is None:
        return ""
    for row in fresh_records:
        if key_of(row) == entry_key:
            return str(row.get("id") or "")
    return ""

def _applied_from_counters(
    before: tuple[int, int, int], after: tuple[int, int, int], record_id: str, record_type: str
) -> AppliedRuleEntry | None:
    """由计数器差值判断这一步真的写成了什么；没有变化说明它被跳过了 ⇒ 不产生回执。"""

    created, updated, applied = (after[index] - before[index] for index in range(3))
    if created > 0:
        return AppliedRuleEntry(0, record_type, record_id, "created")
    if updated > 0:
        return AppliedRuleEntry(0, record_type, record_id, "updated")
    if applied > 0:
        return AppliedRuleEntry(0, record_type, record_id, "unchanged")
    return None


def _module_counters(result: Mapping[str, Any], module: str, bucket: str) -> int:
    return int(((result.get(bucket) or {}).get(module) or 0))


def _thread_counters(result: Mapping[str, Any]) -> tuple[int, int, int]:
    return (
        _module_counters(result, "threads", "created"),
        _module_counters(result, "threads", "updated"),
        int(((result.get("documents") or {}).get("threads") or {}).get("applied") or 0),
    )


def _relationship_counters(result: Mapping[str, Any]) -> tuple[int, int, int]:
    return (
        _module_counters(result, "relationships", "created"),
        _module_counters(result, "relationships", "updated"),
        int(((result.get("documents") or {}).get("relations") or {}).get("applied") or 0),
    )


def _fact_counters(result: Mapping[str, Any]) -> tuple[int, int, int]:
    return (
        _module_counters(result, "facts", "created"),
        _module_counters(result, "facts", "updated"),
        int(((result.get("documents") or {}).get("relations") or {}).get("applied") or 0),
    )


def _report_blocked_dependency(module: str, *, result: dict[str, Any]) -> None:
    """上游（世界/人物）冻结或写入出错时，不许拿旧人名索引继续写关系/故事线。"""

    document = result["documents"].setdefault(module, {})
    document["sync_status"] = "blocked_dependency"
    result["errors"].append(f"{module}: blocked_dependency: upstream entity module is not settled")
    if result["status"] == "synced":
        result["status"] = "blocked_dependency"



def _marker_record_id(marker_key: str) -> str:
    """`entity:ent_x` → `ent_x`；没有 marker 时回空串。"""

    key = str(marker_key or "").strip()
    if ":" not in key:
        return ""
    return key.split(":", 1)[1].strip()


def _revive_claimed_tombstones(store: Any, view: Mapping[str, Any], *, result: dict[str, Any]) -> None:
    """**写路径专用**：按本轮文档里的线索复活 tombstone（marker 优先，其次唯一自然键）。

    读入口（`#read_story_rule_documents` 一族）绝不能调它：读路径一个字节都不写
    （修订 Plan A §3 Task 4 Step 3 的边界，`tests/test_story_rule_read_boundary.py` 守着）。
    """

    documents = view.get("documents") or {}
    claims: list[ReviveClaim] = []
    for module in ("world", "world_profiles", "entities"):
        document = documents.get(module) or {}
        if not document.get("exists") or not document.get("valid", True):
            continue
        for entry in document.get("entries") or []:
            marker_id = _marker_record_id(entry_marker_key(entry, "entity"))
            natural_key = ""
            if not marker_id:
                key = entity_natural_key(module, entry)
                natural_key = f"{key[0]}:{key[1]}" if key else ""
            claims.append(
                ReviveClaim(
                    record_type="entity",
                    module=module,
                    marker_id=marker_id,
                    natural_key=natural_key,
                )
            )
    relations = documents.get("relations") or {}
    if relations.get("exists") and relations.get("valid", True):
        for document_key, record_type in (("relationships", "relationship"), ("facts", "fact")):
            for entry in relations.get(document_key) or []:
                marker_id = _marker_record_id(entry_marker_key(entry, record_type))
                if marker_id:
                    claims.append(
                        ReviveClaim(record_type=record_type, module="relations", marker_id=marker_id)
                    )
    threads = documents.get("threads") or {}
    if threads.get("exists") and threads.get("valid", True):
        for entry in threads.get("entries") or []:
            marker_id = _marker_record_id(entry_marker_key(entry, "thread"))
            if marker_id:
                claims.append(
                    ReviveClaim(record_type="thread", module="threads", marker_id=marker_id)
                )
    if not claims:
        return
    outcome = revive_tombstoned_entries(store, claims)
    result["revived"] = list(outcome["revived"])
    for conflict in outcome["conflicts"]:
        result["needs_decision"].append(
            {
                "reason": str(conflict.get("reason") or "revive_conflict"),
                "entry": None,
                "records": [
                    {
                        "id": str(conflict.get("record_id") or conflict.get("tombstone_id") or ""),
                        "name": "",
                        "source_entry_key": "",
                    }
                ],
                "message": str(conflict.get("message") or ""),
            }
        )
    for missing in outcome["missing"]:
        # C4：marker 指向的记录已经不在可恢复范围内（超过保留期限，或作者显式删过）。
        # 这时按新建处理，但必须**说出来** —— 原关联无法自动恢复。
        result["warnings"].append(
            f"{missing.get('module')}: marker {missing.get('marker_id')} 指向的记录已不可恢复"
            "（超过保留期限或已被显式删除），原关联无法自动恢复"
        )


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
        # 先清掉已过期的 tombstone，再按本轮文档线索复活仍在保留期内的记录。
        # 复活必须早于后续分配，否则 marker 指向的记录不在快照里，分配器只能报 needs_decision 并冻结模块。
        # 清理有界且只发生在写路径，读路径一次都不做。
        purge_expired_tombstones(store)
        _revive_claimed_tombstones(store, view, result=result)
        if result["revived"]:
            result["changed"] = True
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
                "tombstoned": 0,
                "skipped": 0,
            }
            result["documents"][module] = module_result
            for warning in document.get("warnings", []):
                result["warnings"].append(f"{module}: {warning}")
            if not document.get("valid", True):
                invalid_modules.add(module)
                for error in document.get("errors", []):
                    result["errors"].append(f"{module}: {error}")






        claimed_in_other_documents: set[str] = set()
        # 每个模块的清场候选：`(本轮读到的快照, decision.stale 里那些下标)`。
        # 判据是"本轮没有被认领"，动作是可恢复删除（见 `_reconcile_stale_candidates_claimed`）。
        stale_candidates: dict[str, tuple[list[Any], list[int]]] = {}
        # 清场延后到它原来的位置执行（见 `_reconcile_stale_candidates_claimed` 的注释），
        # 这里登记本轮通过后置门的模块。
        cleared_for_cleanup: list[str] = []
        for module in ("world", "world_profiles", "entities"):
            document = view["documents"][module]
            # 注意**不**用 entry_count 做门槛：显式存在、但作者刚把最后一条删掉的规则 section
            # 仍然要跑这一趟 —— 清场正是为这一幕存在的（缺失文件/空正文/无规则 section 由
            # can_reconcile 挡住，不受这条影响）。
            if module in invalid_modules or not document.get("exists"):
                continue
            entries = list(document.get("entries", []))
            # §1.1：显式 marker 在**整个项目快照**里找记录（来源 metadata 被作者替换也要认领，
            # 否则会新建第二条），而自然键兼容匹配与清场只作用于本模块 own 的记录。
            records = list(store.list_entities(status=None))
            owned_record_ids = frozenset(
                str(row.get("id") or "")
                for row in records
                if source_belongs_to(row, module)
            )
            prepared = _prepare_entity_entries(module, entries)
            decision = assign_entries_to_records(
                entries,
                records,
                owned_record_ids=owned_record_ids,
                record_type="entity",
                stored_key=_record_source_key,
                entry_natural_key=lambda item, module=module: entity_natural_key(module, item),
                record_natural_key=lambda item: (item.get("kind", ""), item.get("name", "")),
            )
            for warning in decision.warnings:
                result["warnings"].append(f"{module}: {warning}")

            # §1.2 规则 1 的后半：同一个真实记录不能在两个文档里各被认领一次。
            crossed = {
                str(records[index].get("id") or "")
                for index in decision.matched.values()
                if str(records[index].get("id") or "") in claimed_in_other_documents
            }
            if crossed:
                decision = EntryDecision(
                    matched=decision.matched,
                    created=[],
                    stale=[],
                    needs_decision=[
                        {
                            "reason": "record_claimed_by_another_document",
                            "entry": None,
                            "records": [
                                {
                                    "id": record_id,
                                    "name": "",
                                    "source_entry_key": "",
                                }
                                for record_id in sorted(crossed)
                            ],
                        }
                    ],
                    warnings=decision.warnings,
                )

            # 清场候选就在这里定下来：`decision.stale` 是 `records` 的下标，而 `records` 正是
            # 本轮读到的快照 —— 清场上的 CAS 必须对着它做（重读一遍会把并发写者的新令牌
            # 当成自己的基准）。
            stale_candidates[module] = (records, list(decision.stale))

            def _apply_entity_entry(
                prepared_entry: PreparedEntry,
                *,
                existing: Mapping[str, Any] | None,
                entry_index: int,
                _module: str = module,
            ) -> tuple[str, str, str] | None:
                # `existing` 直接来自分配：处理器的哨兵语义保证它不会再按名字查一次。
                applied = process_entity(
                    _module,
                    prepared_entry.entry,
                    result=result,
                    store=store,
                    assigned=existing,
                )
                if applied is None:
                    return None
                record_id, action = applied
                return "entity", record_id, action

            def _reconcile_stale(_module: str = module) -> None:
                # 清场的**判据与时机**都保持原样（见 `_reconcile_stale_candidates_incumbent`）：
                # 这里只登记"这个模块通过了后置门"，真正的删除仍在原来的位置执行。提前到模块内
                # 会改变与关系/故事线写入的先后次序 —— 实测那样会让并发加进故事线的成员被抹掉
                # （tests/test_story_knowledge_cas.py#test_removing_an_entity_from_a_rule_document_must_not_erase_a_concurrently_added_thread_member）。
                cleared_for_cleanup.append(_module)

            applied = apply_document_decision(
                module,
                entries,
                records,
                decision,
                prepared,
                result=result,
                view=view,
                report_module_blocked=_report_module_blocked,
                apply_prepared_entry=_apply_entity_entry,
                module_has_application_error=_module_has_application_error,
                can_reconcile=can_reconcile,
                reconcile_stale_candidates=_reconcile_stale,
            )
            result["applied_entries"][module] = applied
            # A·Task 4 存量告警：本轮被**认领**的记录若仍靠位置键识别、而条目现在的位置键与它不同，
            # 那它的身份事实上已经随条目增删漂移。这里只**告警**（不写库、不改数据、不动判据），
            # 提示作者保存一次即可写入显式 marker；位置稳定的文档（含 GOLDEN 夹具）不会触发。
            drifted_position_keys = 0
            for entry_index, record_index in decision.matched.items():
                stored_key = str(_record_source_key(records[record_index]) or "")
                if not stored_key.startswith("position:"):
                    continue
                if str(entries[entry_index].get("source_entry_key") or "") != stored_key:
                    drifted_position_keys += 1
            if drifted_position_keys:
                result["warnings"].append(
                    f"{module}: 有 {drifted_position_keys} 条存量条目仍靠位置键识别（位置已变）；"
                    "保存一次即可写入显式 marker"
                )
            claimed_in_other_documents.update(item.record_id for item in applied)

        entities = store.list_entities(status=None)



        # 上游（世界/人物）本轮若冻结或写入出错，关系与故事线都不得拿旧人名索引继续写。
        # 冻结或阻塞的模块连清场都不许跑（§0.2）：关系/事实/故事线共用正文，这里按模块登记。
        # 清场必须对着**本轮读到的快照**做 CAS：重读一遍会把并发写者的新令牌当成自己的基准，
        # 那样"带着过期令牌的删除"照样落地（tests/test_story_knowledge_cas.py 钉的就是这一幕）。
        relations_cleanup_snapshot: list[Any] = []
        facts_cleanup_snapshot: list[Any] = []
        stalled_modules: set[str] = set()
        upstream_blocked = any(
            (result["documents"].get(name) or {}).get("sync_status") == "needs_author_decision"
            or _module_has_application_error(name, result=result)
            for name in ("world", "world_profiles", "entities")
        )
        relations_document = view["documents"]["relations"]
        if "relations" not in invalid_modules and relations_document.get("exists"):
            relationship_entries = list(relations_document.get("relationships", []))
            fact_entries = list(relations_document.get("facts", []))
            relationship_records = list(store.list_relationships())
            fact_records = list(store.list_facts())
            relations_cleanup_snapshot = relationship_records
            facts_cleanup_snapshot = fact_records
            relationship_decision = assign_entries_to_records(
                relationship_entries,
                relationship_records,
                owned_record_ids=frozenset(
                    str(row.get("id") or "")
                    for row in relationship_records
                    if source_belongs_to(row, "relations")
                ),
                record_type="relationship",
                stored_key=_record_source_key,
                entry_natural_key=lambda item: _entry_relationship_key(store, entities, item),
                record_natural_key=lambda row: _stored_relationship_key(store, row),
            )
            fact_decision = assign_entries_to_records(
                fact_entries,
                fact_records,
                owned_record_ids=frozenset(
                    str(row.get("id") or "")
                    for row in fact_records
                    if source_belongs_to(row, "relations")
                ),
                record_type="fact",
                stored_key=_record_source_key,
                entry_natural_key=lambda item: _entry_fact_key(entities, item),
                record_natural_key=_stored_fact_key,
            )
            for warning in list(relationship_decision.warnings) + list(fact_decision.warnings):
                result["warnings"].append(f"relations: {warning}")

            if upstream_blocked:
                _report_blocked_dependency("relations", result=result)
                stalled_modules.add("relations")
            elif relationship_decision.needs_decision or fact_decision.needs_decision:
                # 关系与事实共用一份正文：其中之一歧义 ⇒ 两者都不许写（§1.3 的共同冻结）。
                stalled_modules.add("relations")
                _report_module_blocked(
                    "relations",
                    relationship_decision,
                    PreparedDocumentEntries(),
                    result=result,
                )
                _report_module_blocked("relations", fact_decision, PreparedDocumentEntries(), result=result)
            else:
                seen_relationships: set[tuple[str, str, str]] = set()
                for entry_index, entry in enumerate(relationship_entries):
                    if entry_index not in set(relationship_decision.matched) | set(relationship_decision.created):
                        continue
                    key = (
                        str(entry.get("source_name") or "").strip(),
                        str(entry.get("target_name") or "").strip(),
                        str(entry.get("relation_type") or "").strip(),
                    )
                    if key in seen_relationships:
                        mark_skipped("relations", "relationships", f"duplicate relationship block: {key[0]}", warning=True, result=result)
                        continue
                    seen_relationships.add(key)
                    before = _relationship_counters(result)
                    process_relationship(
                        entry,
                        entities=entities,
                        result=result,
                        store=store,
                        assigned=(None if entry_index in set(relationship_decision.created)
                                  else relationship_records[relationship_decision.matched[entry_index]]),
                    )
                    record_index = relationship_decision.matched.get(entry_index)
                    if record_index is None:
                        record_id = _created_record_id(
                            store.list_relationships(),
                            lambda row: _stored_relationship_key(store, row),
                            _entry_relationship_key(store, entities, entry),
                        )
                    else:
                        record_id = str(relationship_records[record_index].get("id") or "")
                    if not record_id:
                        continue
                    applied = _applied_from_counters(
                        before,
                        _relationship_counters(result),
                        record_id,
                        "relationship",
                    )
                    if applied is not None:
                        result["applied_entries"]["relationships"].append(
                            AppliedRuleEntry(entry_index, "relationship", applied.record_id, applied.action)
                        )
                seen_facts: set[tuple[str, str, str]] = set()
                for entry_index, entry in enumerate(fact_entries):
                    if entry_index not in set(fact_decision.matched) | set(fact_decision.created):
                        continue
                    key = (
                        str(entry.get("subject_name") or "").strip(),
                        str(entry.get("predicate") or "").strip(),
                        str(entry.get("object_name") or "").strip(),
                    )
                    if key in seen_facts:
                        mark_skipped("relations", "facts", f"duplicate fact block: {key[0]}", warning=True, result=result)
                        continue
                    seen_facts.add(key)
                    before = _fact_counters(result)
                    process_fact(
                        entry,
                        entities=entities,
                        result=result,
                        store=store,
                        assigned=(None if entry_index in set(fact_decision.created)
                                  else fact_records[fact_decision.matched[entry_index]]),
                    )
                    record_index = fact_decision.matched.get(entry_index)
                    if record_index is None:
                        record_id = _created_record_id(
                            store.list_facts(), _stored_fact_key, _entry_fact_key(entities, entry)
                        )
                    else:
                        record_id = str(fact_records[record_index].get("id") or "")
                    if not record_id:
                        continue
                    applied = _applied_from_counters(
                        before,
                        _fact_counters(result),
                        record_id,
                        "fact",
                    )
                    if applied is not None:
                        result["applied_entries"]["facts"].append(
                            AppliedRuleEntry(entry_index, "fact", applied.record_id, applied.action)
                        )
        threads_document = view["documents"]["threads"]
        if "threads" not in invalid_modules and threads_document.get("exists"):
            thread_entries = list(threads_document.get("entries", []))
            thread_records = list(store.list_threads())
            thread_decision = assign_entries_to_records(
                thread_entries,
                thread_records,
                owned_record_ids=frozenset(
                    str(row.get("id") or "")
                    for row in thread_records
                    if source_belongs_to(row, "threads")
                ),
                record_type="thread",
                stored_key=_record_source_key,
                entry_natural_key=_entry_thread_key,
                record_natural_key=_stored_thread_key,
            )
            for warning in thread_decision.warnings:
                result["warnings"].append(f"threads: {warning}")
            if upstream_blocked:
                _report_blocked_dependency("threads", result=result)
                stalled_modules.add("threads")
            elif thread_decision.needs_decision:
                stalled_modules.add("threads")
                _report_module_blocked("threads", thread_decision, PreparedDocumentEntries(), result=result)
            else:
              allowed_threads = set(thread_decision.matched) | set(thread_decision.created)
              seen_titles: set[str] = set()
              chapters = store.list_chapters()
              for entry_index, entry in enumerate(thread_entries):
                if entry_index not in allowed_threads:
                    continue
                thread_record_index = thread_decision.matched.get(entry_index)
                title = str(entry.get("title") or "").strip()
                if title in seen_titles:
                    mark_skipped("threads", "threads", f"duplicate thread block: {title}", warning=True, result=result)
                    continue
                seen_titles.add(title)
                thread_before = _thread_counters(result)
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
                    # 身份由分配决定，不再按来源键/标题查一次（§1.3）。
                    existing = (
                        None
                        if thread_record_index is None
                        else thread_records[thread_record_index]
                    )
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
                    continue
                if thread_record_index is None:
                    thread_record_id = _created_record_id(
                        store.list_threads(), _stored_thread_key, _entry_thread_key(entry)
                    )
                else:
                    thread_record_id = str(thread_records[thread_record_index].get("id") or "")
                if not thread_record_id:
                    continue
                thread_applied = _applied_from_counters(
                    thread_before,
                    _thread_counters(result),
                    thread_record_id,
                    "thread",
                )
                if thread_applied is not None:
                    result["applied_entries"]["threads"].append(
                        AppliedRuleEntry(entry_index, "thread", thread_applied.record_id, thread_applied.action)
                    )





        # 实体/世界的清场：仍在**原来的位置**执行（关系与故事线写完之后），但只对通过了模块
        # 执行门的模块放行 —— 冻结或写入出错的模块连清场都不许发生（§0.2）。判据是"本轮没有被
        # 认领"（`decision.stale`），动作是可恢复删除。
        for module in ("world", "world_profiles", "entities"):
            if module not in cleared_for_cleanup:
                continue
            if _module_has_application_error(module, result=result):
                continue
            if not can_reconcile(module, result=result, view=view):
                continue
            records, stale_indexes = stale_candidates.get(module, ([], []))
            if not stale_indexes:
                continue
            _reconcile_stale_candidates_claimed(
                module,
                store=store,
                notes_root=notes_root,
                records=records,
                stale_indexes=stale_indexes,
                result=result,
            )

        if "relations" not in stalled_modules and can_reconcile(
            "relations", result=result, view=view
        ):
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

            for relationship in relations_cleanup_snapshot or list(store.list_relationships()):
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
            for fact in facts_cleanup_snapshot or list(store.list_facts()):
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

        if "threads" not in stalled_modules and can_reconcile(
            "threads", result=result, view=view
        ):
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
    world_rule_profile: Mapping[str, Any] | None = None,
    world_profile: Mapping[str, Any] | None = None,
    organization_profile: Mapping[str, Any] | None = None,
    faction_profile: Mapping[str, Any] | None = None,
    place_profile: Mapping[str, Any] | None = None,
    term_profile: Mapping[str, Any] | None = None,
    object_profile: Mapping[str, Any] | None = None,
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
        elif entity_kind == "organization":
            profile_lines = format_organization_profile_lines(organization_profile or {})
            if profile_lines:
                block = f"{block}\n" + "\n".join(profile_lines)
        elif entity_kind == "faction":
            profile_lines = format_faction_profile_lines(faction_profile or {})
            if profile_lines:
                block = f"{block}\n" + "\n".join(profile_lines)
        return module, "人物", marker, block
    if module == "world_profiles":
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
        profile_lines = format_world_profile_lines(world_profile or {})
        if profile_lines:
            block = f"{block}\n" + "\n".join(profile_lines)
        return module, "世界", marker, block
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
    # Legacy aliases keep their stored kind when their linked Markdown block
    # is rewritten; "地点" is the canonical label for place, while "位置"
    # round-trips to the historical location kind.
    display_kind = "位置" if entity_kind == "location" else _rule_display_entity_kind(entity_kind)
    world_value = summary or f"类型：{display_kind}"
    if summary:
        world_value = f"{summary}（类型：{display_kind}）"
    lines = [f"{marker}\n- {name}：{_single_line_rule_value(world_value)}"]
    if entity_kind == "world_rule":
        owner_field = format_owner_world_field(owner_world_name)
        if owner_field:
            lines.append(owner_field)
        profile_lines = format_world_rule_profile_lines(world_rule_profile or {})
        lines.extend(profile_lines)
    elif entity_kind in {"place", "location"}:
        lines.extend(format_place_profile_lines(place_profile or {}))
    elif entity_kind == "term":
        lines.extend(format_term_profile_lines(term_profile or {}))
    elif entity_kind in {"object", "item"}:
        lines.extend(format_object_profile_lines(object_profile or {}))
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


def _replace_story_entity_block(
    content: str,
    module: str,
    marker: str,
    block: str,
    *,
    is_owned_field: Callable[[str], bool] | None = None,
) -> str:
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
        parent_index = end
        if end < len(lines) and lines[end].strip().startswith(("-", "*")):
            end += 1
            while end < len(lines):
                candidate = lines[end].rstrip("\r\n")
                stripped = candidate.strip()
                if not stripped:
                    end += 1
                    continue
                if _story_marker(candidate) or HEADING_RE.match(candidate):
                    break
                field_match = RULE_FIELD_RE.match(stripped)
                field_name = field_match.group("key").strip() if field_match else ""
                recognized_child = (
                    is_owner_world_field(field_name)
                    or is_world_rule_profile_field(field_name)
                    or (is_owned_field is not None and is_owned_field(field_name))
                )
                indent = len(candidate) - len(candidate.lstrip())
                if indent == 0 and stripped.startswith(("-", "*")) and not recognized_child:
                    break
                end += 1
            # Replace every recognized owner/profile field in this entry, even
            # when author-authored nested bullets or blank lines separate them.
            # Preserve other child content verbatim after the generated fields.
            preserved_children = []
            for candidate in lines[parent_index + 1:end]:
                nested = candidate.strip()
                field_match = RULE_FIELD_RE.match(nested)
                field_name = field_match.group("key").strip() if field_match else ""
                recognized_child = (
                    is_owner_world_field(field_name)
                    or is_world_rule_profile_field(field_name)
                    or (is_owned_field is not None and is_owned_field(field_name))
                )
                if not recognized_child:
                    preserved_children.append(candidate)
            newline = "\r\n" if "\r\n" in content else "\n"
            replacement = block.replace("\n", newline).rstrip("\r\n") + newline
            replacement += "".join(preserved_children)
            return "".join(lines[:start]) + replacement + "".join(lines[end:])
    elif module == "world_profiles" or (module == "entities" and is_owned_field):
        while end < len(lines) and not lines[end].strip():
            end += 1
        heading = HEADING_RE.match(lines[end].rstrip("\r\n")) if end < len(lines) else None
        if not heading or len(heading.group("marks")) != 3:
            raise StoryRevisionError(
                "story_document_source_conflict",
                "the linked world profile heading is invalid",
                status=409,
            )
        heading_level = len(heading.group("marks"))
        end += 1
        child_start = end
        while end < len(lines):
            candidate = lines[end].rstrip("\r\n")
            next_heading = HEADING_RE.match(candidate)
            if _story_marker(candidate) or (next_heading and len(next_heading.group("marks")) <= heading_level):
                break
            end += 1

        generic_fields = {
            "类型", "kind", "别名", "aliases", "简介", "摘要", "描述", "summary", "description",
            "状态", "status",
        }
        normalized_generic_fields = {_normalized_rule_key(field) for field in generic_fields}
        preserved_children = []
        for candidate in lines[child_start:end]:
            field_match = RULE_FIELD_RE.match(candidate.strip())
            field_name = field_match.group("key").strip() if field_match else ""
            normalized_field = _normalized_rule_key(field_name)
            if normalized_field in normalized_generic_fields:
                continue
            if (
                (module == "world_profiles" and is_world_profile_field(field_name))
                or (is_owned_field is not None and is_owned_field(field_name))
            ):
                continue
            preserved_children.append(candidate)
        newline = "\r\n" if "\r\n" in content else "\n"
        replacement = block.replace("\n", newline).rstrip("\r\n") + newline
        replacement += "".join(preserved_children)
        return "".join(lines[:start]) + replacement + "".join(lines[end:])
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
        world_rule_profile = None
        world_profile = None
        organization_profile = None
        faction_profile = None
        place_profile = None
        term_profile = None
        object_profile = None
        if str(record.get("kind") or "").strip() == "world_rule":
            owner = store.get_world_rule_owner(record_id)
            owner_world_name = (owner.get("owner_world") or {}).get("name")
            world_rule_profile = store.get_world_rule_profile(record_id).get("profile") or {}
        elif str(record.get("kind") or "").strip() == "character":
            character_profile = store.get_character_profile(record_id).get("profile") or {}
        elif str(record.get("kind") or "").strip() == "world":
            world_profile = store.get_world_profile(record_id).get("profile") or {}
        elif str(record.get("kind") or "").strip() == "organization":
            organization_profile = store.get_organization_profile(record_id).get("profile") or {}
        elif str(record.get("kind") or "").strip() == "faction":
            faction_profile = store.get_faction_profile(record_id).get("profile") or {}
        elif str(record.get("kind") or "").strip() in {"place", "location"}:
            place_profile = store.get_place_profile(record_id).get("profile") or {}
        elif str(record.get("kind") or "").strip() == "term":
            term_profile = store.get_term_profile(record_id).get("profile") or {}
        elif str(record.get("kind") or "").strip() in {"object", "item"}:
            object_profile = store.get_object_profile(record_id).get("profile") or {}
        module, section_title, marker, block = _story_entity_document_block(
            record,
            owner_world_name=owner_world_name,
            character_profile=character_profile,
            world_rule_profile=world_rule_profile,
            world_profile=world_profile,
            organization_profile=organization_profile,
            faction_profile=faction_profile,
            place_profile=place_profile,
            term_profile=term_profile,
            object_profile=object_profile,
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

    updated_record = {**current, **changes}
    prepared = prepare_story_entity_document_update(
        notes_root, store, current, updated_record
    )
    if prepared is None:  # pragma: no cover - source was checked above
        raise StoryStateError("linked entity document disappeared during preparation")
    source_path = str(prepared["path"])
    content = str(prepared["before"])
    new_content = str(prepared["after"])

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

    root = Path(notes_root).expanduser().resolve()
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


def prepare_story_entity_document_update(
    notes_root: str | Path,
    store: StoryStateStore,
    current: Mapping[str, Any],
    updated_record: Mapping[str, Any],
    *,
    content_override: str | None = None,
) -> dict[str, str] | None:
    """Prepare a linked entity's marker block without writing the document or DB."""

    entity_id = str(current.get("id") or "").strip()
    source = (current.get("metadata") or {}).get("story_rule_source")
    if not isinstance(source, Mapping) or not source:
        return None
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

    kind = str(updated_record.get("kind") or "").strip()
    owner_world_name = None
    character_profile = None
    world_rule_profile = None
    world_profile = None
    organization_profile = None
    faction_profile = None
    place_profile = None
    term_profile = None
    object_profile = None
    if kind == "world_rule":
        owner = store.get_world_rule_owner(entity_id)
        owner_world_name = (owner.get("owner_world") or {}).get("name")
        world_rule_profile = store.get_world_rule_profile(entity_id).get("profile") or {}
    elif kind == "character":
        character_profile = store.get_character_profile(entity_id).get("profile") or {}
    elif kind == "world":
        world_profile = store.get_world_profile(entity_id).get("profile") or {}
    elif kind == "organization":
        organization_profile = store.get_organization_profile(entity_id).get("profile") or {}
    elif kind == "faction":
        faction_profile = store.get_faction_profile(entity_id).get("profile") or {}
    elif kind in {"place", "location"}:
        place_profile = store.get_place_profile(entity_id).get("profile") or {}
    elif kind == "term":
        term_profile = store.get_term_profile(entity_id).get("profile") or {}
    elif kind in {"object", "item"}:
        object_profile = store.get_object_profile(entity_id).get("profile") or {}
    module, _section_title, marker, block = _story_entity_document_block(
        updated_record,
        owner_world_name=owner_world_name,
        character_profile=character_profile,
        world_rule_profile=world_rule_profile,
        world_profile=world_profile,
        organization_profile=organization_profile,
        faction_profile=faction_profile,
        place_profile=place_profile,
        term_profile=term_profile,
        object_profile=object_profile,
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
        disk_content = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise StoryStateError("failed to read story rule document") from exc
    content = disk_content if content_override is None else content_override
    new_content = _replace_story_entity_block(
        content,
        module,
        marker,
        block,
        is_owned_field=(
            is_organization_profile_field if kind == "organization"
            else is_faction_profile_field if kind == "faction"
            else is_place_profile_field if kind in {"place", "location"}
            else is_term_profile_field if kind == "term"
            else is_object_profile_field if kind in {"object", "item"}
            else None
        ),
    )
    return {"path": source_path, "before": disk_content, "after": new_content}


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
