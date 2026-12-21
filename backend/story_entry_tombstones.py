"""规则条目的可恢复删除（tombstone）：整行快照 → 移走 → 按原 ID 复活。

作者 2026-10-03 裁定「保留跨保存"剪下再粘回"的恢复能力」，因此反向同步的**清场不再物理删除**：
先把这条记录、以及它会被外键级联或显式清理掉的关联行**整行快照**进
`story_entry_tombstones`，再走**既有删除路径**把它从活表移走；粘回时按**原 ID** 把快照写回
（父先子后），立绘、关系/事实、认知、披露、档案、世界归属与故事线成员一并回来。

- 设计与逐项验收：`docs/superpowers/specs/2026-10-03-recoverable-entry-deletion-design.md`
- 决策记录：`docs/DEVELOPMENT.md#DEV-20261003-022`

**边界（三条，别越）**

1. 只有反向同步的**写路径**调用本模块。读入口（`read_story_rule_documents` 一族）一个字节都不写，
   不得调用它复活或清理。
2. 本模块**不碰作者的 Markdown**：不删生成块、不改正文。文件侧的事情归 promotion 与显式删除。
3. 只做"可恢复删除"这一件事，不当审计账、不当撤销历史。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Sequence

from .story_state_base import StoryStateError, _now
from .story_thread_repository import detach_entity

RETENTION_ENV = "STORYIDE_TOMBSTONE_RETENTION_DAYS"
DEFAULT_RETENTION_DAYS = 30
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 3650

#: 快照预算：超了**拒绝** tombstone（把记录留在活表里），不改小、不丢字段。
MAX_PAYLOAD_BYTES = 256 * 1024

#: 一趟写路径最多清掉多少条过期 tombstone（有界，避免清场顺手做长事务）。
PURGE_LIMIT = 50

#: 快照里的表 → 复活时的写入次序（父先子后）。矩阵由
#: `tests/test_story_tombstone_matrix.py` 用"量出来的分母"守着：新增会跟着记录消失的表，
#: 不登记就红。
_REFERENCE_TABLES = (
    "story_cognitions",
    "story_disclosures",
    "story_visibility_grants",
    "story_assets",
)

_RESTORE_ORDER: dict[str, tuple[str, ...]] = {
    "entity": (
        "entities",
        # 2026-12-02：字段变更流水按 entity_id 级联，删记录时会被带走；快照缺了它，
        # 粘回之后作者会看到"这段历史从来没发生过"（矩阵守卫量出了这个缺口）。
        "story_state_changes",
        "story_entity_resources",
        "story_resource_deltas",
        "relationships",
        "relationship_episodes",
        "facts",
        "story_cognitions",
        "story_disclosures",
        "story_visibility_grants",
        "story_assets",
        "story_entity_profiles",
        "story_world_profiles",
        "story_organization_profiles",
        "story_faction_profiles",
        "story_place_profiles",
        "story_term_profiles",
        "story_object_profiles",
        "story_world_rule_profiles",
        "story_world_rule_owners",
        # AM04 的作者偏好与标签：实体一没，它们就跟着没（外键级联），粘回时得一起回来。
        "story_material_preferences",
        "story_material_tags",
        "story_material_bindings",
        # AM11：私有字段、它的选项、条目绑定与值都随这条资料消失，粘回时要一起回来。
        "story_material_fields",
        "story_material_options",
        "story_material_field_bindings",
        "story_material_values",
    ),
    "relationship": (
        "relationships",
        "relationship_episodes",
        "story_cognitions",
        "story_disclosures",
        "story_visibility_grants",
        "story_assets",
    ),
    "fact": (
        "facts",
        "story_cognitions",
        "story_disclosures",
        "story_visibility_grants",
        "story_assets",
    ),
    "thread": ("threads", "story_thread_nodes"),
}

_DELETE_SQL = {
    "entity": "DELETE FROM entities WHERE id = ? AND project_id = ?",
    "relationship": "DELETE FROM relationships WHERE id = ? AND project_id = ?",
    "fact": "DELETE FROM facts WHERE id = ? AND project_id = ?",
    "thread": "DELETE FROM threads WHERE id = ? AND project_id = ?",
}


#: 快照**会写回**的全部表（`_RESTORE_ORDER` 的并集）。
#: `tests/test_story_tombstone_lifecycle.py` 拿它当分母的减数：凡"删掉一条记录会被它带走、
#: 或者按 (record_type, record_id) 间接指向它"的表，要么在里面，要么在排除清单里写明理由。
SNAPSHOT_TABLES: frozenset[str] = frozenset(
    table for tables in _RESTORE_ORDER.values() for table in tables
)


@dataclass(frozen=True)
class ReviveClaim:
    """一条粘回线索：优先按 marker 给的原 ID 认，其次按唯一自然键。"""

    record_type: str
    module: str
    marker_id: str = ""
    natural_key: str = ""


@dataclass
class ReviveResult:
    """一轮复活的回执（有界的公开投影：只报 id 与原因，不回吐正文）。"""

    revived: list[dict[str, Any]] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "revived": list(self.revived),
            "conflicts": list(self.conflicts),
            "missing": list(self.missing),
        }


def retention_days() -> int:
    """保留期限（天）。越界或非数字一律回默认值，不抛。"""

    raw = os.environ.get(RETENTION_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_RETENTION_DAYS
    try:
        value = int(str(raw).strip())
    except ValueError:
        return DEFAULT_RETENTION_DAYS
    if value < MIN_RETENTION_DAYS or value > MAX_RETENTION_DAYS:
        return DEFAULT_RETENTION_DAYS
    return value


# --------------------------------------------------------------------------- 读


def list_tombstones(
    store: Any,
    *,
    record_type: str | None = None,
    module: str | None = None,
) -> list[dict[str, Any]]:
    """项目作用域的只读投影（不带 payload，避免把快照当普通读路径的内容）。"""

    sql = (
        "SELECT id, project_id, record_type, module, record_id, marker_key, source_key,"
        " natural_key, operation_id, reason, tombstoned_at"
        " FROM story_entry_tombstones WHERE project_id = ?"
    )
    params: list[Any] = [store.project_id]
    if record_type:
        sql += " AND record_type = ?"
        params.append(str(record_type))
    if module:
        sql += " AND module = ?"
        params.append(str(module))
    sql += " ORDER BY tombstoned_at, id"
    with store._connect() as connection:
        return [dict(row) for row in connection.execute(sql, tuple(params)).fetchall()]


def forget_tombstones(store: Any, record_ids: Iterable[str]) -> list[str]:
    """忘掉这些记录（以及快照里提到它们的所有记录）遗留的 tombstone。

    **显式删除优先于可恢复删除**（恢复冲突 C6）：作者在详情页确认删掉的记录，不许以后再被一次
    "粘回"复活。级联那一半要连**已经进了 tombstone 的子记录**一起忘 —— 它们已经不在活表里，
    点不到名，所以按"整条 id 出现在快照里"来认（`payload_json` 里 id 一定带引号出现，
    是整 id 匹配而不是前缀模糊匹配）。
    """

    ids = [str(item) for item in record_ids if str(item or "").strip()]
    if not ids:
        return []
    forgotten: list[str] = []
    with store.transaction(immediate=True) as connection:
        for record_id in ids:
            rows = connection.execute(
                "SELECT id FROM story_entry_tombstones WHERE project_id = ?"
                " AND (record_id = ? OR payload_json LIKE ?)",
                (store.project_id, record_id, f'%"{record_id}"%'),
            ).fetchall()
            for row in rows:
                connection.execute(
                    "DELETE FROM story_entry_tombstones WHERE id = ? AND project_id = ?",
                    (str(row["id"]), store.project_id),
                )
                forgotten.append(str(row["id"]))
    return forgotten


def _row_list(connection: Any, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute(sql, tuple(params)).fetchall()]


def _children(
    connection: Any,
    tables: frozenset[str],
    table: str,
    column: str,
    parent_ids: Sequence[str],
) -> list[dict[str, Any]]:
    if not parent_ids or table not in tables:
        return []
    placeholders = ",".join("?" for _ in parent_ids)
    return _row_list(
        connection,
        f"SELECT * FROM {table} WHERE {column} IN ({placeholders})",
        list(parent_ids),
    )


def _json_ids(text: Any) -> list[str]:
    try:
        value = json.loads(text) if text else []
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _thread_memberships(connection: Any, project_id: str, entity_id: str) -> list[dict[str, Any]]:
    """删实体前，这条实体在哪些故事线里、成员表的**改前**样子。"""

    memberships: list[dict[str, Any]] = []
    rows = _row_list(
        connection,
        "SELECT id, entity_ids_json FROM threads WHERE project_id = ? ORDER BY id",
        (project_id,),
    )
    for row in rows:
        ids = _json_ids(row.get("entity_ids_json"))
        if entity_id in ids:
            memberships.append({"thread_id": str(row["id"]), "entity_ids": ids})
    return memberships


def _existing_tables(connection: Any) -> frozenset[str]:
    """这个库里**真的有**的表。

    快照矩阵里有几张表是后加的（`story_world_rule_profiles` 就是）：老库/别人的在途 worktree
    里可能还没有它。**表不存在就没什么可快照的** —— 直接跳过，而不是让整条可恢复删除报错。
    （分母也不是手抄的：`tests/test_story_tombstone_lifecycle.py` 按活库量出来再比矩阵。）
    """

    return frozenset(
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    )


def _maybe_rows(
    connection: Any, tables: frozenset[str], table: str, sql: str, params: Sequence[Any]
) -> list[dict[str, Any]]:
    if table not in tables:
        return []
    return _row_list(connection, sql, params)


def _references(
    connection: Any,
    tables: frozenset[str],
    project_id: str,
    record_type: str,
    record_id: str,
) -> dict[str, Any]:
    """四张按 (record_type, record_id) 间接引用的表 —— 它们在删除时是**显式**清理的。"""

    snapshot: dict[str, Any] = {}
    for table in _REFERENCE_TABLES:
        snapshot[table] = _maybe_rows(
            connection,
            tables,
            table,
            f"SELECT * FROM {table} WHERE project_id = ? AND record_type = ? AND record_id = ?",
            (project_id, record_type, record_id),
        )
    return snapshot


def _raw_row(connection: Any, table: str, project_id: str, record_id: str) -> dict[str, Any]:
    """整行原样读回来（**不是** repository 解码过的那份映射：`aliases_json` 那类列名对不上）。"""

    rows = _row_list(
        connection,
        f"SELECT * FROM {table} WHERE id = ? AND project_id = ?",
        (record_id, project_id),
    )
    if not rows:
        raise StoryStateError(f"{table} row {record_id} is not in this project")
    return rows[0]


def _snapshot(
    connection: Any, project_id: str, record_type: str, record: Mapping[str, Any]
) -> dict[str, Any]:
    """按 §3 矩阵读全"这条记录消失时会一起消失的行"（只读**这个库里真的有**的表）。"""

    record_id = str(record.get("id") or "")
    tables = _existing_tables(connection)

    if record_type == "entity":
        relationships = _row_list(
            connection,
            "SELECT * FROM relationships WHERE project_id = ?"
            " AND (source_entity_id = ? OR target_entity_id = ?)",
            (project_id, record_id, record_id),
        )
        facts = _row_list(
            connection,
            "SELECT * FROM facts WHERE project_id = ?"
            " AND (subject_entity_id = ? OR object_entity_id = ?)",
            (project_id, record_id, record_id),
        )
        snapshot: dict[str, Any] = {
            "entities": [_raw_row(connection, "entities", project_id, record_id)],
            "story_state_changes": _maybe_rows(
                connection,
                tables,
                "story_state_changes",
                "SELECT * FROM story_state_changes WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_entity_resources": _maybe_rows(
                connection,
                tables,
                "story_entity_resources",
                "SELECT * FROM story_entity_resources WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_resource_deltas": _maybe_rows(
                connection,
                tables,
                "story_resource_deltas",
                "SELECT * FROM story_resource_deltas WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "relationships": relationships,
            "relationship_episodes": _children(
                connection,
                tables,
                "relationship_episodes",
                "relationship_id",
                [row["id"] for row in relationships],
            ),
            "facts": facts,
            "story_cognitions": _maybe_rows(
                connection,
                tables,
                "story_cognitions",
                "SELECT * FROM story_cognitions WHERE project_id = ?"
                " AND (knower_entity_id = ? OR (record_type = 'entity' AND record_id = ?))",
                (project_id, record_id, record_id),
            ),
            "story_disclosures": _maybe_rows(
                connection,
                tables,
                "story_disclosures",
                "SELECT * FROM story_disclosures WHERE project_id = ?"
                " AND ((record_type = 'entity' AND record_id = ?) OR audience = ?)",
                (project_id, record_id, record_id),
            ),
            "story_visibility_grants": _maybe_rows(
                connection,
                tables,
                "story_visibility_grants",
                "SELECT * FROM story_visibility_grants WHERE project_id = ?"
                " AND (entity_id = ? OR (record_type = 'entity' AND record_id = ?))",
                (project_id, record_id, record_id),
            ),
            "story_assets": _maybe_rows(
                connection,
                tables,
                "story_assets",
                "SELECT * FROM story_assets WHERE project_id = ?"
                " AND record_type = 'entity' AND record_id = ?",
                (project_id, record_id),
            ),
            "story_entity_profiles": _maybe_rows(
                connection,
                tables,
                "story_entity_profiles",
                "SELECT * FROM story_entity_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_world_rule_profiles": _maybe_rows(
                connection,
                tables,
                "story_world_rule_profiles",
                "SELECT * FROM story_world_rule_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_world_profiles": _maybe_rows(
                connection,
                tables,
                "story_world_profiles",
                "SELECT * FROM story_world_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_organization_profiles": _maybe_rows(
                connection,
                tables,
                "story_organization_profiles",
                "SELECT * FROM story_organization_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
        "story_faction_profiles": _maybe_rows(
                connection,
                tables,
                "story_faction_profiles",
                "SELECT * FROM story_faction_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_place_profiles": _maybe_rows(
                connection,
                tables,
                "story_place_profiles",
                "SELECT * FROM story_place_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_term_profiles": _maybe_rows(
                connection,
                tables,
                "story_term_profiles",
                "SELECT * FROM story_term_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_object_profiles": _maybe_rows(
                connection,
                tables,
                "story_object_profiles",
                "SELECT * FROM story_object_profiles WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_world_rule_owners": _maybe_rows(
                connection,
                tables,
                "story_world_rule_owners",
                "SELECT * FROM story_world_rule_owners WHERE project_id = ?"
                " AND (rule_id = ? OR owner_world_id = ?)",
                (project_id, record_id, record_id),
            ),
            "story_material_preferences": _maybe_rows(
                connection,
                tables,
                "story_material_preferences",
                "SELECT * FROM story_material_preferences WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_material_bindings": _maybe_rows(
                connection,
                tables,
                "story_material_bindings",
                "SELECT * FROM story_material_bindings WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_material_fields": _maybe_rows(
                connection,
                tables,
                "story_material_fields",
                "SELECT * FROM story_material_fields WHERE project_id = ? AND owner_entity_id = ?",
                (project_id, record_id),
            ),
            "story_material_options": _maybe_rows(
                connection,
                tables,
                "story_material_options",
                "SELECT o.* FROM story_material_options o JOIN story_material_fields f"
                " ON f.project_id = o.project_id AND f.id = o.field_id"
                " WHERE o.project_id = ? AND f.owner_entity_id = ?",
                (project_id, record_id),
            ),
            "story_material_field_bindings": _maybe_rows(
                connection,
                tables,
                "story_material_field_bindings",
                "SELECT * FROM story_material_field_bindings WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_material_values": _maybe_rows(
                connection,
                tables,
                "story_material_values",
                "SELECT * FROM story_material_values WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "story_material_tags": _maybe_rows(
                connection,
                tables,
                "story_material_tags",
                "SELECT * FROM story_material_tags WHERE project_id = ? AND entity_id = ?",
                (project_id, record_id),
            ),
            "thread_memberships": _thread_memberships(connection, project_id, record_id),
        }
        return snapshot

    if record_type == "relationship":
        return {
            "relationships": [_raw_row(connection, "relationships", project_id, record_id)],
            "relationship_episodes": _children(
                connection, tables, "relationship_episodes", "relationship_id", [record_id]
            ),
            **_references(connection, tables, project_id, "relationship", record_id),
        }

    if record_type == "fact":
        return {
            "facts": [_raw_row(connection, "facts", project_id, record_id)],
            **_references(connection, tables, project_id, "fact", record_id),
        }

    return {
        "threads": [_raw_row(connection, "threads", project_id, record_id)],
        "story_thread_nodes": _children(
            connection, tables, "story_thread_nodes", "thread_id", [record_id]
        ),
    }


# --------------------------------------------------------------------------- 写


def tombstone_record(
    store: Any,
    record_type: str,
    record: Mapping[str, Any],
    *,
    module: str,
    source_key: str = "",
    natural_key: str = "",
    operation_id: str = "",
    reason: str = "rule-document-removal",
) -> dict[str, Any]:
    """把一条记录**可恢复地**删掉：一个事务里"快照 → 落 tombstone → 走既有删除路径"。

    任何一步失败（快照超预算、外键保护拒绝、CAS 撞车）⇒ 整个事务回滚，**记录留在活表里**，
    异常按既有口径冒给调用方去 `mark_skipped`。
    """

    clean_type = str(record_type or "").strip().lower()
    if clean_type not in _DELETE_SQL:
        raise StoryStateError(f"unsupported record type for tombstone: {record_type}")
    record_id = str(record.get("id") or "").strip()
    if not record_id:
        raise StoryStateError("story record id is required for tombstone")

    with store.transaction(immediate=True) as connection:
        payload = _snapshot(connection, store.project_id, clean_type, record)
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        if len(blob.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise StoryStateError(
                f"tombstone snapshot exceeds {MAX_PAYLOAD_BYTES} bytes;"
                f" {clean_type} {record_id} was kept live"
            )

        tombstone_id = store._new_id("tmb")
        marker_id = record_id if source_key.startswith(f"{clean_type}:") else ""
        connection.execute(
            "INSERT INTO story_entry_tombstones"
            " (id, project_id, record_type, module, record_id, marker_key, source_key,"
            " natural_key, payload_json, operation_id, reason, tombstoned_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                tombstone_id,
                store.project_id,
                clean_type,
                str(module or ""),
                record_id,
                marker_id,
                str(source_key or ""),
                str(natural_key or ""),
                blob,
                str(operation_id or ""),
                str(reason or "rule-document-removal"),
                _now(),
            ),
        )
        if clean_type == "entity":
            # 摘掉故事线成员必须在**删实体之前**：`update_thread` 会校验成员表里的每个 id
            # 仍属于本项目，先删实体就会把自己这一步的校验打红（实测踩过）。
            # 摘前的成员表已经随快照记下来了，粘回时按原位置放回去。
            detach_entity(store, record_id)
        _remove_live(store, clean_type, record)

    return {
        "tombstone_id": tombstone_id,
        "record_type": clean_type,
        "record_id": record_id,
        "module": str(module or ""),
        "reason": str(reason or "rule-document-removal"),
    }


def _remove_live(store: Any, record_type: str, record: Mapping[str, Any]) -> None:
    """今天那条删除路径（外键级联与非外键清理照旧），只是现在发生在一个事务里。"""

    record_id = str(record["id"])
    revision_id = record.get("revision_id")
    updated_at = record.get("updated_at")
    if record_type == "entity":
        store.delete_entity(record_id, expected_revision_id=revision_id, expected_updated_at=updated_at)
        return
    if record_type == "relationship":
        store.delete_relationship(
            record_id, expected_revision_id=revision_id, expected_updated_at=updated_at
        )
        return
    if record_type == "fact":
        store.delete_fact(record_id, expected_revision_id=revision_id, expected_updated_at=updated_at)
        return
    store.delete_thread(record_id, expected_revision_id=revision_id, expected_updated_at=updated_at)


def revive_tombstoned_entries(store: Any, claims: Iterable[ReviveClaim]) -> dict[str, Any]:
    """按线索复活（**写路径专用**）。同一轮里两个线索抢同一条 tombstone 时，那一条不复活。

    `missing` 只对**带 marker 的线索**说话：那是作者把一块连 marker 一起粘回来、而原记录已经
    不在（超过保留期限或被显式删掉）—— 调用方据此给出"原关联无法自动恢复"的可见提示。
    没有 marker 的普通新条目不算 missing（它本来就该新建）。
    """

    result = ReviveResult()
    with store._connect() as connection:
        rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM story_entry_tombstones WHERE project_id = ? ORDER BY tombstoned_at, id",
                (store.project_id,),
            ).fetchall()
        ]
    by_marker = {(str(row["record_type"]), str(row["record_id"])): row for row in rows}
    by_natural: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        by_natural.setdefault(
            (str(row["record_type"]), str(row["module"]), str(row["natural_key"])), []
        ).append(row)

    wanted: dict[str, list[ReviveClaim]] = {}
    claimed_rows: dict[str, dict[str, Any]] = {}
    for claim in claims:
        record_type = str(claim.record_type or "").strip().lower()
        marker_id = str(claim.marker_id or "").strip()
        natural_key = str(claim.natural_key or "").strip()
        module = str(claim.module or "").strip()
        row: dict[str, Any] | None = None
        if marker_id:
            row = by_marker.get((record_type, marker_id))
            if row is None:
                result.missing.append(
                    {
                        "record_type": record_type,
                        "module": module,
                        "marker_id": marker_id,
                        "reason": "no_tombstone_for_marker",
                    }
                )
                continue
        elif natural_key and module:
            matches = by_natural.get((record_type, module, natural_key), [])
            # 0 条 = 没有可复活的；多于 1 条 = 歧义，只能落成新建（让分配器自己去报 needs_decision）
            row = matches[0] if len(matches) == 1 else None
        if row is None:
            continue
        tombstone_id = str(row["id"])
        wanted.setdefault(tombstone_id, []).append(claim)
        claimed_rows[tombstone_id] = row

    for tombstone_id, group in wanted.items():
        if len(group) > 1:
            result.conflicts.append(
                {
                    "reason": "two_entries_claim_one_tombstone",
                    "tombstone_id": tombstone_id,
                    "record_type": group[0].record_type,
                    "module": group[0].module,
                }
            )
            continue
        try:
            result.revived.append(revive_tombstone(store, claimed_rows[tombstone_id]))
        except StoryStateError as exc:
            row = claimed_rows[tombstone_id]
            result.conflicts.append(
                {
                    "reason": "revive_refused",
                    "tombstone_id": tombstone_id,
                    "record_type": row.get("record_type"),
                    "record_id": row.get("record_id"),
                    "message": str(exc),
                }
            )
    return result.as_dict()


def revive_tombstone(store: Any, tombstone: Mapping[str, Any]) -> dict[str, Any]:
    """按原 ID 把快照写回（父先子后），并删掉这条 tombstone。"""

    record_type = str(tombstone.get("record_type") or "").strip().lower()
    record_id = str(tombstone.get("record_id") or "").strip()
    order = _RESTORE_ORDER.get(record_type)
    if order is None or not record_id:
        raise StoryStateError(f"unsupported tombstone: {record_type} {record_id}")
    payload = json.loads(str(tombstone.get("payload_json") or "{}"))

    with store.transaction(immediate=True) as connection:
        for table in order:
            for row in payload.get(table) or []:
                _insert_row(connection, table, row)
        for membership in payload.get("thread_memberships") or []:
            _restore_thread_membership(store, connection, membership)
        connection.execute(
            "DELETE FROM story_entry_tombstones WHERE id = ? AND project_id = ?",
            (str(tombstone["id"]), store.project_id),
        )
    return {
        "tombstone_id": str(tombstone.get("id")),
        "record_type": record_type,
        "record_id": record_id,
        "module": str(tombstone.get("module") or ""),
    }


def _insert_row(connection: Any, table: str, row: Mapping[str, Any]) -> None:
    columns = list(row.keys())
    placeholders = ",".join("?" for _ in columns)
    quoted = ",".join(f'"{column}"' for column in columns)
    try:
        connection.execute(
            f"INSERT INTO {table} ({quoted}) VALUES ({placeholders})",
            tuple(row[column] for column in columns),
        )
    except Exception as exc:  # sqlite3.IntegrityError 等：同 ID 已经在活表里（C5）
        raise StoryStateError(f"cannot revive {table} row: {exc}") from exc


def _restore_thread_membership(store: Any, connection: Any, membership: Mapping[str, Any]) -> None:
    thread_id = str(membership.get("thread_id") or "")
    wanted = [str(item) for item in membership.get("entity_ids") or []]
    if not thread_id or not wanted:
        return
    row = connection.execute(
        "SELECT id, entity_ids_json, revision_id, updated_at FROM threads"
        " WHERE id = ? AND project_id = ?",
        (thread_id, store.project_id),
    ).fetchone()
    if row is None:
        return
    current = _json_ids(row["entity_ids_json"])
    missing = [item for item in wanted if item not in current]
    if not missing:
        return
    restored: list[str] = []
    for item in wanted:
        if item in current:
            continue
        insert_at = min(wanted.index(item), len(current) + len(restored))
        restored.append(item)
        current.insert(insert_at, item)
    store.update_thread(
        thread_id,
        expected_revision_id=row["revision_id"],
        expected_updated_at=row["updated_at"],
        entity_ids=current,
    )


# ------------------------------------------------------------------------- 期限


def purge_expired_tombstones(
    store: Any,
    *,
    now: datetime | None = None,
    days: int | None = None,
    limit: int = PURGE_LIMIT,
) -> dict[str, Any]:
    """清掉超过保留期限的 tombstone（**只删这一张表的行**，活表里早就没有它们了）。"""

    horizon_days = retention_days() if days is None else int(days)
    moment = now or datetime.now(timezone.utc)
    cutoff = (moment - timedelta(days=horizon_days)).isoformat(timespec="microseconds")

    with store.transaction(immediate=True) as connection:
        rows = connection.execute(
            "SELECT id, tombstoned_at FROM story_entry_tombstones"
            " WHERE project_id = ? AND tombstoned_at < ?"
            " ORDER BY tombstoned_at, id LIMIT ?",
            (store.project_id, cutoff, max(1, int(limit))),
        ).fetchall()
        purged = [str(row["id"]) for row in rows]
        for tombstone_id in purged:
            connection.execute(
                "DELETE FROM story_entry_tombstones WHERE id = ? AND project_id = ?",
                (tombstone_id, store.project_id),
            )
    return {"purged": purged, "count": len(purged), "retention_days": horizon_days}
