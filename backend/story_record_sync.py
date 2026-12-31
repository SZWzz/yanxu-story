"""Coordinate rule-document assignment, writes, recoverable removals and revival."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .story_entry_identity import (
    AppliedRuleEntry,
    EntryDecision,
    NaturalKey,
    assign_entries_to_records,
    entry_marker_key,
)
from .story_entry_tombstones import (
    ReviveClaim,
    purge_expired_tombstones,
    revive_tombstoned_entries,
    tombstone_record,
)
from .story_record_import import (
    _record_source_key,
    _resolve_rule_relation_type,
    _resolve_story_entity,
    mark_skipped,
    prepare_profile,
    process_entity,
    process_fact,
    process_relationship,
    process_thread,
)
from .story_rule_documents import (
    STORY_ENTRY_DEFINITIONS,
    STORY_RULE_FORMAT_VERSION,
    _STORY_RULE_WRITE_LOCK,
    _canonical_rule_entity_kind,
    _story_entity_module,
    _world_rule_entity,
    read_story_rule_documents,
)
from .story_state import StoryStateError, StoryStateStore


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


def mark_tombstoned(module: str, record_type: str, *, result: Any) -> None:
    """记一条**可恢复删除**：活表里的行没了，但它在 tombstone 里等着被粘回来。

    刻意不进 `deleted`（那是"真的没了"），也不动 `skipped`/`errors` ——
    清场的三道门（`#_module_has_application_error`、`#can_reconcile`、模块执行门）读的正是它们。
    """

    result["documents"][module]["tombstoned"] += 1
    result["tombstoned"][record_type] += 1
    result["changed"] = True


def can_reconcile(module: str, *, result: Any, view: Any) -> bool:
    document = view["documents"][module]
    module_result = result["documents"][module]
    return bool(
        document.get("exists")
        and document.get("valid")
        and document.get("has_rule_section")
        and module_result.get("skipped", 0) == 0
    )


def source_belongs_to(record: Mapping[str, Any], module: str) -> bool:
    source = (record.get("metadata") or {}).get("story_rule_source") or {}
    return bool(
        _record_source_key(record)
        and source.get("module") == module
        and source.get("document_path") == STORY_ENTRY_DEFINITIONS[module]["path"]
    )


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
            # Character and rule profiles historically report per-entry errors at write time.
            if candidate["kind"] not in {"world_rule", "character"}:
                prepare_profile(candidate["kind"], entry)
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
    return (pair[1], pair[0]) if symmetric and pair[1] < pair[0] else pair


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


def _sync_entity_documents(
    store: StoryStateStore,
    view: Mapping[str, Any],
    result: dict[str, Any],
    invalid_modules: set[str],
) -> dict[str, tuple[list[Any], list[int]]]:
    """Only queue cleanup after a successful assignment and write pass."""
    claimed_in_other_documents: set[str] = set()
    # 每个模块的清场候选：`(本轮读到的快照, decision.stale 里那些下标)`。
    # 判据是"本轮没有被认领"，动作是可恢复删除（见 `_reconcile_stale_candidates_claimed`）。
    stale_candidates: dict[str, tuple[list[Any], list[int]]] = {}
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

        def _reconcile_stale(
            _module: str = module, snapshot: list[Any] = records, assignment: EntryDecision = decision
        ) -> None:
            # Defer removal until after thread writes, preserving the original CAS tokens.
            stale_candidates[_module] = (snapshot, list(assignment.stale))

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

    return stale_candidates


@dataclass(frozen=True)
class _LinkedEntries:
    """The assignment and its original row versions travel together through cleanup."""

    kind: str
    entries: list[Mapping[str, Any]]
    records: list[Mapping[str, Any]]
    decision: EntryDecision
    entry_key: NaturalKey
    record_key: NaturalKey

    def apply(
        self, result: dict[str, Any], key_fields: tuple[str, ...],
        process: Callable[..., tuple[str, str] | None],
    ) -> None:
        allowed = set(self.decision.matched) | set(self.decision.created)
        seen: set[tuple[str, ...]] = set()
        module = "threads" if self.kind == "thread" else "relations"
        bucket = _TOMBSTONE_BUCKETS[self.kind]
        for index, entry in enumerate(self.entries):
            if index not in allowed:
                continue
            key = tuple(str(entry.get(field) or "").strip() for field in key_fields)
            if key in seen:
                mark_skipped(module, bucket, f"duplicate {self.kind} block: {key[0]}", warning=True, result=result)
                continue
            seen.add(key)
            record_index = self.decision.matched.get(index)
            existing = self.records[record_index] if record_index is not None else None
            applied = process(entry, assigned=existing)
            if applied is not None:
                record_id, action = applied
                result["applied_entries"][bucket].append(
                    AppliedRuleEntry(index, self.kind, record_id, action)
                )


def _assign_linked(
    kind: str,
    entries: list[Mapping[str, Any]],
    records: list[Mapping[str, Any]],
    entry_natural_key: NaturalKey,
    record_natural_key: NaturalKey,
    result: dict[str, Any],
) -> _LinkedEntries:
    module = "threads" if kind == "thread" else "relations"
    decision = assign_entries_to_records(
        entries, records,
        owned_record_ids=frozenset(
            str(row.get("id") or "") for row in records if source_belongs_to(row, module)
        ),
        record_type=kind,
        stored_key=_record_source_key,
        entry_natural_key=entry_natural_key,
        record_natural_key=record_natural_key,
    )
    for warning in decision.warnings:
        result["warnings"].append(f"{module}: {warning}")
    return _LinkedEntries(kind, entries, records, decision, entry_natural_key, record_natural_key)


def _sync_linked_documents(
    store: StoryStateStore,
    view: Mapping[str, Any],
    result: dict[str, Any],
    invalid_modules: set[str],
) -> list[_LinkedEntries]:
    """Freeze relationships and facts together. Neither they nor threads may use a stale entity index."""
    entities = store.list_entities(status=None)
    cleanup: list[_LinkedEntries] = []
    upstream_blocked = any(
        (result["documents"].get(name) or {}).get("sync_status") == "needs_author_decision"
        or _module_has_application_error(name, result=result)
        for name in ("world", "world_profiles", "entities")
    )
    relations = view["documents"]["relations"]
    if "relations" not in invalid_modules and relations.get("exists"):
        relationship_rows = list(store.list_relationships())
        fact_rows = list(store.list_facts())
        relationships = _assign_linked(
            "relationship", list(relations.get("relationships", [])), relationship_rows,
            partial(_entry_relationship_key, store, entities), partial(_stored_relationship_key, store), result,
        )
        facts = _assign_linked(
            "fact", list(relations.get("facts", [])), fact_rows,
            partial(_entry_fact_key, entities), _stored_fact_key, result,
        )
        if upstream_blocked:
            _report_blocked_dependency("relations", result=result)
        elif relationships.decision.needs_decision or facts.decision.needs_decision:
            for group in (relationships, facts):
                _report_module_blocked("relations", group.decision, PreparedDocumentEntries(), result=result)
        else:
            relationships.apply(
                result, ("source_name", "target_name", "relation_type"),
                partial(process_relationship, entities=entities, store=store, result=result),
            )
            facts.apply(
                result, ("subject_name", "predicate", "object_name"),
                partial(process_fact, entities=entities, store=store, result=result),
            )
            if can_reconcile("relations", result=result, view=view):
                cleanup.extend((relationships, facts))

    document = view["documents"]["threads"]
    if "threads" not in invalid_modules and document.get("exists"):
        threads = _assign_linked(
            "thread", list(document.get("entries", [])), list(store.list_threads()),
            _entry_thread_key, _entry_thread_key, result,
        )
        if upstream_blocked:
            _report_blocked_dependency("threads", result=result)
        elif threads.decision.needs_decision:
            _report_module_blocked("threads", threads.decision, PreparedDocumentEntries(), result=result)
        else:
            threads.apply(
                result, ("title",),
                partial(process_thread, entities=entities, store=store, result=result, chapters=store.list_chapters()),
            )
            if can_reconcile("threads", result=result, view=view):
                cleanup.append(threads)
    return cleanup


def _reconcile_linked(
    store: StoryStateStore,
    notes_root: str | Path,
    result: dict[str, Any],
    groups: list[_LinkedEntries],
) -> bool:
    """Return whether entity cascades can proceed without bypassing a failed linked deletion."""
    succeeded = True
    for group in groups:
        if not group.decision.stale:
            continue
        module = "threads" if group.kind == "thread" else "relations"
        source_keys = {str(entry.get("source_entry_key") or "").strip() for entry in group.entries}
        signatures = {signature for entry in group.entries if (signature := group.entry_key(entry)) is not None}
        # An empty snapshot is authoritative. Never re-read a concurrent insertion or a fresher CAS token.
        for index in group.decision.stale:
            row = group.records[index]
            if _record_source_key(row) in source_keys or group.record_key(row) in signatures:
                continue
            try:
                remove_stale_record(group.kind, row, notes_root=notes_root, result=result, store=store)
            except StoryStateError as exc:
                succeeded = False
                label = row.get("title") if group.kind == "thread" else group.kind
                mark_skipped(module, _TOMBSTONE_BUCKETS[group.kind], f"delete {label}: {exc}", result=result)
    return succeeded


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

        stale_candidates = _sync_entity_documents(store, view, result, invalid_modules)
        linked = _sync_linked_documents(store, view, result, invalid_modules)

        # An entity removal cascades to its relationships/facts and changes thread revisions.
        # Snapshot independently removed links first so each marker can restore its own record.
        linked_cleanup_ok = _reconcile_linked(store, notes_root, result, linked)
        for module, (records, stale_indexes) in stale_candidates.items():
            if not linked_cleanup_ok:
                for index in stale_indexes:
                    mark_skipped(
                        module, "entities", f"delete {records[index].get('name')}: linked removal failed",
                        result=result,
                    )
                continue
            if _module_has_application_error(module, result=result):
                continue
            if not can_reconcile(module, result=result, view=view):
                continue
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

        if invalid_modules:
            result["status"] = "partial" if result["changed"] else "invalid"
        elif result["errors"]:
            result["status"] = "partial"
        return result
