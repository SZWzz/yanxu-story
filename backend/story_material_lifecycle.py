"""D 阶段资料的**生命周期矩阵**（AM13）。

新增一张表最容易漏的不是 DDL，而是“它什么时候跟着数据一起走”：

* 备份对账清单（`story_backup.counted_table_names`）—— 漏了，恢复完少了行也没人看；
* 提交快照域（`story_commit_protocol.SNAPSHOT_DOMAINS`）—— 漏了，恢复一版正典会把作者资料丢下；
* 实体可恢复删除（`story_entry_tombstones`）—— 漏了，粘回一条资料时它的字段与值不会回来；
* 项目作用域（`StoryStateStore._project_scoped_tables`）—— 漏了，删项目会留残渣；
* 项目备份/恢复与显式删除 —— 同上。

这个模块把这些“必须登记在哪”写成一张**可核对的矩阵**，并提供一个断言入口：
任何一张材料表没登记全，就会在测试里红，而不是等一次真实恢复才发现。
"""

from __future__ import annotations

from typing import Any, Mapping

#: D 阶段的全部材料表（AM04/AM10/AM11 落地的九张）。
MATERIAL_TABLES: tuple[str, ...] = (
    "story_material_preferences",
    "story_material_preference_order",
    "story_material_tags",
    "story_material_types",
    "story_material_bindings",
    "story_material_fields",
    "story_material_options",
    "story_material_field_bindings",
    "story_material_values",
    "story_material_templates",
)

#: 每张表的存在方式：实体级（随实体走）还是项目级（随项目走）。
ENTITY_SCOPED_MATERIAL_TABLES: tuple[str, ...] = (
    "story_material_preferences",
    "story_material_tags",
    "story_material_bindings",
    "story_material_fields",
    # 选项是“双性质”：私有字段的选项随条目一起消失（所以要在实体快照里），
    # 共享字段的选项留在类型侧、不跟着任何一条资料走。
    "story_material_options",
    "story_material_field_bindings",
    "story_material_values",
)
PROJECT_SCOPED_MATERIAL_TABLES: tuple[str, ...] = (
    "story_material_preference_order",
    "story_material_types",
    # 模板引用字段定义、不随任何一条资料走。
    "story_material_templates",
)

#: 提交快照域里的材料键（口径：快照里出现的那几个 collection 名）。
MATERIAL_SNAPSHOT_KEYS: tuple[str, ...] = (
    "material_preferences",
    "material_preference_order",
    "material_tags",
    "material_types",
    "material_bindings",
    "material_fields",
    "material_options",
    "material_field_bindings",
    "material_values",
    "material_templates",
)


def lifecycle_matrix() -> dict[str, dict[str, Any]]:
    """逐表列出“它登记在哪”（不查库，只看登记表本身 —— 登记是代码事实）。"""

    from .story_backup import BACKUP_EXCLUSIONS, counted_table_names
    from .story_commit_protocol import SNAPSHOT_DOMAINS
    from .story_entry_tombstones import SNAPSHOT_TABLES, _RESTORE_ORDER

    counted = set(counted_table_names())
    excluded = set(BACKUP_EXCLUSIONS)
    snapshot_keys: set[str] = set()
    for domain in SNAPSHOT_DOMAINS:
        snapshot_keys.update(domain.keys)
    tombstone_restore = set(_RESTORE_ORDER.get("entity", ()))

    matrix: dict[str, dict[str, Any]] = {}
    for table in MATERIAL_TABLES:
        matrix[table] = {
            "scope": "entity" if table in ENTITY_SCOPED_MATERIAL_TABLES else "project",
            "backup_counted": table in counted,
            "backup_excluded": table in excluded,
            "tombstone_restore": table in tombstone_restore,
            "tombstone_snapshot": table in SNAPSHOT_TABLES,
            "commit_snapshot": _snapshot_key_for(table) in snapshot_keys,
        }
    return matrix


def _snapshot_key_for(table: str) -> str:
    return {
        "story_material_preferences": "material_preferences",
        "story_material_preference_order": "material_preference_order",
        "story_material_tags": "material_tags",
        "story_material_types": "material_types",
        "story_material_bindings": "material_bindings",
        "story_material_fields": "material_fields",
        "story_material_options": "material_options",
        "story_material_field_bindings": "material_field_bindings",
        "story_material_values": "material_values",
        "story_material_templates": "material_templates",
    }[table]


def unregistered_material_tables() -> list[str]:
    """既不在备份对账清单、也没写排除理由的表。"""

    matrix = lifecycle_matrix()
    return [
        table for table, row in matrix.items()
        if not row["backup_counted"] and not row["backup_excluded"]
    ]


def lifecycle_gaps() -> list[str]:
    """所有“登记不全”的格子，按 `表.缺失项` 报出来。"""

    gaps: list[str] = []
    for table, row in lifecycle_matrix().items():
        if not row["backup_counted"] and not row["backup_excluded"]:
            gaps.append(f"{table}.backup")
        if not row["commit_snapshot"]:
            gaps.append(f"{table}.commit_snapshot")
        if row["scope"] == "entity" and not row["tombstone_restore"]:
            gaps.append(f"{table}.tombstone_restore")
        if row["scope"] == "project" and row["tombstone_restore"]:
            gaps.append(f"{table}.tombstone_should_not_be_entity_scoped")
    return sorted(gaps)


def assert_material_lifecycle_registered() -> None:
    gaps = lifecycle_gaps()
    if gaps:
        raise AssertionError(
            "material tables with an incomplete lifecycle registration: " + ", ".join(gaps)
        )


def delete_strategy(table: str) -> Mapping[str, str]:
    """这张表在“删一条资料 / 删一个项目 / 显式删除”下各自由谁负责。"""

    if table not in MATERIAL_TABLES:
        raise ValueError(f"unsupported material table: {table}")
    if table in ENTITY_SCOPED_MATERIAL_TABLES:
        return {
            "entity_delete": "foreign key cascade from entities (bindings/values cascade onward)",
            "project_delete": "project-scoped table sweep",
            "explicit_delete": "deleted with its entry; tombstones carry the rows for revive",
        }
    return {
        "entity_delete": "not entity-scoped: stays until the type/project goes away",
        "project_delete": "project-scoped table sweep",
        "explicit_delete": "type deletion refuses while entries or fields still reference it",
    }
