"""Render and update generated Markdown blocks, with compatibility exports for reverse sync."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from . import story_record_import as _importer, story_record_sync as _sync
from .story_documents import content_fingerprint
from .story_entry_tombstones import forget_tombstones
from . import story_thread_repository
from .story_rule_documents import (
    HEADING_RE,
    RULE_FIELD_RE,
    STORY_ENTRY_DEFINITIONS,
    _STORY_RULE_WRITE_LOCK,
    _append_story_rule_block,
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
from .story_world_rule_markdown import (
    format_owner_world_field,
    format_world_rule_profile_lines,
    is_owner_world_field,
    is_world_rule_profile_field,
)
from .story_profile_markdown import format_character_profile_lines
from .story_world_profile_markdown import format_world_profile_lines, is_world_profile_field
from .story_organization_profile_markdown import (
    format_organization_profile_lines,
    is_organization_profile_field,
)
from .story_faction_profile_markdown import format_faction_profile_lines, is_faction_profile_field
from .story_place_profile_markdown import format_place_profile_lines, is_place_profile_field
from .story_term_profile_markdown import format_term_profile_lines, is_term_profile_field
from .story_object_profile_markdown import format_object_profile_lines, is_object_profile_field


# Preserve the historical story_knowledge bindings and the shared document lock.
_SYNC_OWNED_METADATA_KEY = _importer._SYNC_OWNED_METADATA_KEY
_find_chapter_for_rule = _importer._find_chapter_for_rule
_find_entity_by_key = _importer._find_entity_by_key
_find_entity_for_rule = _importer._find_entity_for_rule
_find_fact_for_rule = _importer._find_fact_for_rule
_find_relationship_for_rule = _importer._find_relationship_for_rule
_record_source_key = _importer._record_source_key
_resolve_story_entity = _importer._resolve_story_entity
_story_rule_entity_metadata = _importer._story_rule_entity_metadata
_story_rule_source_stamp = _importer._story_rule_source_stamp
_sync_write = _importer._sync_write
mark_created = _importer.mark_created
mark_skipped = _importer.mark_skipped
mark_updated = _importer.mark_updated
process_entity = _importer.process_entity
process_fact = _importer.process_fact
process_relationship = _importer.process_relationship
_sync_result = _sync._sync_result
_module_has_application_error = _sync._module_has_application_error
apply_document_decision = _sync.apply_document_decision
can_reconcile = _sync.can_reconcile
entity_natural_key = _sync.entity_natural_key
mark_tombstoned = _sync.mark_tombstoned
PreparedDocumentEntries = _sync.PreparedDocumentEntries
PreparedEntry = _sync.PreparedEntry
remove_stale_record = _sync.remove_stale_record
source_belongs_to = _sync.source_belongs_to
sync_story_rule_documents = _sync.sync_story_rule_documents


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
    if module in {"entities", "world_profiles"}:
        aliases = "、".join(
            value for alias in (record.get("aliases") or [])
            if (value := _single_line_rule_value(alias))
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
        profile_lines = []
        if module == "world_profiles":
            profile_lines = format_world_profile_lines(world_profile or {})
        elif entity_kind == "character":
            profile_lines = format_character_profile_lines(character_profile or {})
        elif entity_kind == "organization":
            profile_lines = format_organization_profile_lines(organization_profile or {})
        elif entity_kind == "faction":
            profile_lines = format_faction_profile_lines(faction_profile or {})
        if profile_lines:
            block = f"{block}\n" + "\n".join(profile_lines)
        section = "世界" if module == "world_profiles" else "人物"
        return module, section, marker, block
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


def _entity_block_with_profile(
    store: StoryStateStore, record: Mapping[str, Any], entity_id: str
) -> tuple[str, str, str, str]:
    """Use the same profile and legacy kind aliases for newly linked and updated blocks."""
    kind = str(record.get("kind") or "").strip()
    if kind == "world_rule":
        owner = store.get_world_rule_owner(entity_id)
        return _story_entity_document_block(
            record,
            owner_world_name=(owner.get("owner_world") or {}).get("name"),
            world_rule_profile=store.get_world_rule_profile(entity_id).get("profile") or {},
        )
    if kind == "character":
        return _story_entity_document_block(
            record, character_profile=store.get_character_profile(entity_id).get("profile") or {}
        )
    if kind == "world":
        return _story_entity_document_block(
            record, world_profile=store.get_world_profile(entity_id).get("profile") or {}
        )
    if kind == "organization":
        return _story_entity_document_block(
            record, organization_profile=store.get_organization_profile(entity_id).get("profile") or {}
        )
    if kind == "faction":
        return _story_entity_document_block(
            record, faction_profile=store.get_faction_profile(entity_id).get("profile") or {}
        )
    if kind in {"place", "location"}:
        return _story_entity_document_block(
            record, place_profile=store.get_place_profile(entity_id).get("profile") or {}
        )
    if kind == "term":
        return _story_entity_document_block(
            record, term_profile=store.get_term_profile(entity_id).get("profile") or {}
        )
    if kind in {"object", "item"}:
        return _story_entity_document_block(
            record, object_profile=store.get_object_profile(entity_id).get("profile") or {}
        )
    return _story_entity_document_block(record)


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
        module, section_title, marker, block = _entity_block_with_profile(store, record, record_id)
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
    module, _section_title, marker, block = _entity_block_with_profile(store, updated_record, entity_id)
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
