"""Checksum-verified StoryIDE ZIP backup and controlled new-directory restore."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import zipfile
from typing import Any, Mapping

logger = logging.getLogger("uvicorn.error")

from .agent_store import AGENT_SCHEMA_VERSION, AgentStore
from .story_plot_schema import PLOT_TABLES
from .agent_environment import AgentEnvironment
from .agent_memory import AgentMemoryStore
from .agent_memory_layers import (
    account_memory_path,
    account_memory_store,
    project_memory_path,
)
from .delivery_paths import (
    DELIVERY_EXTENSIONS,
    delivery_root,
    explain_delivery_path,
    relative_delivery_path,
    resolve_delivery_path,
)
from .document_store import DocumentStore
from .path_safety import has_link_below, is_link_or_junction
from .story_rag_index_repository import RagIndexRepository
from .provider_credentials import secret_file_paths
from .story_state import SCHEMA_NAME, SCHEMA_VERSION, StoryStateError, StoryStateStore


class BackupError(ValueError):
    pass


# Installation-wide rows are stored under this scope id instead of a project id by
# ``ai._GLOBAL_SCOPE_ID`` (model settings) and ``story_rag.RAG_GLOBAL_SCOPE_ID``. They
# carry provider names and retrieval tuning, never a key or manuscript text, and a
# restored project that forgot them comes back configured differently than it was.
_GLOBAL_SCOPE_ID = "__global__"


def _scoped_query(table: str, column: str = "project_id") -> tuple[str, str]:
    quoted = '"' + table.replace('"', '""') + '"'
    return quoted, f"DELETE FROM {quoted} WHERE {column} IS NOT NULL AND {column} NOT IN (?, ?)"


def _scope_snapshot(database: Path, project_id: str) -> None:
    """Cut every other project out of the SQLite snapshot.

    One vault directory holds one database shared by all of its projects, so a byte
    copy of it is a copy of every manuscript in the installation. A project backup is
    handed around as *that project's* data, so anything else it carries is a leak, and
    restoring it into a new directory would republish those rows.

    What is proven is that no other project's *rows* survive
    (``tests/test_backup_restore_gates.py``), and since the VACUUM below, that no
    other project's *bytes* survive either: the archive is handed around as this one
    project's data, so a deleted row that can still be read out of the file is a leak.
    """

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        ]
        for table in tables:
            if table.startswith("sqlite_"):
                continue
            columns = {str(row[1]) for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()}
            if "project_id" in columns:
                quoted, statement = _scoped_query(table)
                connection.execute(statement, (project_id, _GLOBAL_SCOPE_ID))
            elif table == "projects":
                connection.execute("DELETE FROM \"projects\" WHERE id NOT IN (?, ?)", (project_id, _GLOBAL_SCOPE_ID))
        connection.commit()
        # DELETE 只把页标成 free page，字节还在文件里：实测一条别的项目的事实
        # （"乙的秘密"）能从打包出来的 story.sqlite3 里原样读到 —— 而这个项目包是被
        # 当成"这一个项目的数据"递来递去的，删掉的行还能被读出来就等于没删。
        # VACUUM 重建文件，free page 随之消失；它不许在事务里跑，所以放在 commit 之后。
        connection.execute("VACUUM")
    finally:
        connection.close()


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _delivery_archive_member(artifact_id: str, suffix: str) -> str:
    key = hashlib.sha256(str(artifact_id).encode("utf-8")).hexdigest()
    return f"delivery-artifacts/{key}{suffix}"


def _safe_member(name: str) -> bool:
    path = PurePosixPath(name)
    return not (
        path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or "\\" in name
    )


def _safe_filename_component(name: str) -> bool:
    """A single filename that can be joined safely on both POSIX and Windows."""

    if (
        not name
        or any(ord(character) < 32 for character in name)
        or any(character in name for character in '<>:"/\\|?*')
        or name.endswith((" ", "."))
    ):
        return False
    if not _safe_member(name) or PurePosixPath(name).name != name:
        return False
    device_stem = name.split(".", 1)[0].upper()
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"COM{index}" for index in range(1, 10))
    reserved.update(f"LPT{index}" for index in range(1, 10))
    return device_stem not in reserved


_CORE_COUNTED_TABLES = (
    "chapters",
    "chapter_revisions",
    "entities",
    "facts",
    "relationships",
    "threads",
    "proposals",
)

# 懒建表也一律要对账：清单缺一条，恢复时就等于"这张表丢了也没人看"。
_OPTIONAL_COUNTED_TABLES = (
    *PLOT_TABLES,
    "project_relation_types",
    "story_entity_profiles",
    "story_world_profiles",
    "story_world_rule_profiles",
    "story_world_rule_owners",
    "story_organization_profiles",
    "story_faction_profiles",
    "story_place_profiles",
    "story_term_profiles",
    "story_object_profiles",
    "story_audits",
    "story_findings",
    "story_waivers",
    "story_proposal_meta",
    "story_jobs",
    "story_job_events",
    "card_sets",
    "story_cards",
    "narrative_runs",
    "draft_candidates",
    "setting_candidates",
    "delivery_artifacts",
    "story_model_settings",
    "story_commit_tags",
    # Document identity and its operation journal: without these two a restore
    # would verify every table except the ones that decide which file is which
    # document, so a lost identity row would pass as a healthy backup.
    "documents",
    "document_operations",
    # K01 数出来的漏账：提交历史整份在 story.sqlite3 里，却从没进过对账清单，
    # 于是"一次恢复少了若干 commit"读起来像健康备份。
    "story_commits",
    # K02 §4.1 的导航层级：投影也是项目数据，丢了目录与引用同样是数据丢失。
    "story_catalogs",
    "story_catalog_members",
    # AM04 的作者偏好：重点、标签与列表显示字段。作者亲手排的重点和写的标签
    # 不在正典里，也没有任何别的路径替它们对账 —— 不登记就等于“作者的重点静默清空”。
    "story_material_preferences",
    "story_material_preference_order",
    "story_material_tags",
    # AM10 的作者类型目录与绑定：类型名与“哪条属于哪个自定义类型”都是作者数据。
    "story_material_types",
    "story_material_bindings",
    # AM11 的扩展字段：定义、选项、条目绑定与值 —— 作者亲手填的东西也在清单里。
    "story_material_fields",
    "story_material_options",
    "story_material_field_bindings",
    "story_material_values",
    # AM18 的作者模板：只引用字段定义，不复制值，但它同样是作者数据。
    "story_material_templates",
    # AM20 的操作回执：恢复时“未终态先核对”也要看得见账本，所以进对账清单。
    "story_material_operations",
    # K03 §4.2 的故事位置与关系阶段：丢了它们，多阶段关系会退回"一条当前值"，
    # 也就是把作者写下的结盟→决裂→再结盟压平。
    "story_positions",
    "story_position_edges",
    "story_time_settings",
    "story_state_changes",
    "story_material_workflow_runs",
    "relationship_episodes",
    "story_events",
    "story_thread_nodes",
    # K04 §4.3 的认知与披露：丢了它们，恢复完"人物知道什么"会整体退回"没人知道"，
    # 而这正是 POV 生成最要命的一类静默失真。
    "story_cognitions",
    "story_disclosures",
    # DEC-007 的 POV 名单：丢了它，恢复完"这条只给谁看"会整体退回"没人被点过名"，
    # 而那一格在 POV 生成里读起来就是"作者还没写许可"，不是"许可被丢了"。
    "story_visibility_grants",
    # V08 形象图：挂靠关系本身就是作者写的正典（哪个槽挂着哪张图）。
    "story_assets",
    # 规则条目的可恢复删除（作者 2026-10-03 裁定"保留跨保存剪切恢复"）：这张表就是
    # "被剪下的条目还能不能粘回来"的全部依据 —— 恢复少了一行，就等于把作者的可恢复性
    # 静默降级成"永久删除"，而清单上看不出来。
    "story_entry_tombstones",
    # 蓝图四表是作者的长期规划：草稿、提案、不可变采用历史与幂等账本。它们不是缓存、
    # 不是派生投影，也不在正典里，所以恢复时没有任何别的路径替它们对账 —— 不登记就等于
    # "作者整本规划丢了也没人知道"。（B03 登记；B05 负责往返/删除/恢复判据。）
    "story_blueprint_heads",
    "story_blueprint_revisions",
    "story_blueprint_drafts",
    "story_blueprint_operations",
    "story_creation_guides",
    "story_creation_guide_operations",
    # 全书字数目标（2026-11-24 创作者缺失功能 2）。它是作者手设的长期目标，
    # 不是缓存 —— 恢复后丢了，作者会以为「我明明设过 40 万字」。
    "story_word_count_target",
    "story_chapter_word_targets",
    # 角色动态资源账本与变动流水（按 entity_id 归属正典时间线）：恢复后缺失会丢失道具/伤病状态轨迹。
    "story_entity_resources",
    "story_resource_deltas",
    # 只读分支沙盒推演记录：作者在采纳前可保留/对比的 What-If 推演卡片，归入可选对账表。
    "story_branch_sandboxes",
    # 章节连续性结算观察流水（追加写，不改写正典）：恢复后丢失会清空已生成的结算观测与作者修正。
    "story_chapter_settlements",
    "notifications",
)


def counted_table_names() -> tuple[str, ...]:
    """One source of truth for what a manifest claims to have counted.

    ``_counts`` reads this list, and `tests/test_story_navigation.py` checks every
    project-scoped table against it, so a new table cannot be added on one side only.
    """

    return _CORE_COUNTED_TABLES + _OPTIONAL_COUNTED_TABLES


# 不进对账清单的 project-scoped 表必须写明理由（作者 2026-09-25 第 7 条）。
# 空理由或没登记过的缺口都会让那条守卫红。
BACKUP_EXCLUSIONS = {
    # 派生缓存：内容随时可以从 Markdown 正文与嵌入服务重建，按行数对账会把
    # "缓存尚未重建"误判成正文丢失；正文与文档身份另有对账条目。
    "story_rag_chunks": "派生的检索分块与嵌入缓存，可从正文重建；行数对账量的是缓存而非正典",
    # SV02 的四张普通派生表：heads 是重建指针与身份，documents/vectors/tokens 是按
    # generation 重建的切片与向量。恢复时索引一律先 missing/dirty，由作者显式刷新重建，
    # 索引正文也不参与正典行数对账（SV08 补往返/删除/恢复判据）。
    "story_rag_index_heads": "派生索引指针与向量空间身份，可经作者显式刷新重建",
    "story_rag_index_documents": "派生索引的单文件版本台账，可从 Markdown 正文重建",
    "story_rag_index_vectors": "派生索引的切片与 float32 向量，可由模型重建",
    "story_rag_index_tokens": "派生索引的本地共同词元投影，可由同一 cjk_tokens 回调重建",
    # 以 __global__ 作用域共享的配置行：同一份全局行会被每个项目各数一次，
    # 别的项目改了配置就会让本项目的恢复对账凭空多出/少掉差异。
    "story_rag_settings": "按 __global__ 共享的检索配置，逐项目行数不对应本项目正典",
    "story_embedding_settings": "按 __global__ 共享的嵌入配置，同上",
    "story_reranker_settings": "按 __global__ 共享的重排配置，同上",
    "story_agentic_rag_settings": "按 __global__ 受控检索编排配置，同上",
    # 幂等账本记的是"这笔请求别重放"，恢复路径会按 job lease/attempt 状态重建；
    # 把它当正典对账，等于允许一次恢复去为一个已结束请求的重放结果负责。
    "story_review_idempotency": "评审侧重放防护账本，恢复后由 lease/attempt 状态重新建立",
    "story_job_idempotency": "作业侧重放防护账本，恢复时租约本就按 story_jobs 一起重置",
}


def _counts(store: StoryStateStore) -> dict[str, int]:
    names = _CORE_COUNTED_TABLES
    optional_names = _OPTIONAL_COUNTED_TABLES
    with store._connect() as connection:
        def count_project_rows(table: str) -> int:
            quoted_table = '"' + table.replace('"', '""') + '"'
            columns = {
                row[1]
                for row in connection.execute(
                    f"PRAGMA table_info({quoted_table})"
                ).fetchall()
            }
            if "project_id" in columns:
                # The same predicate ``_scope_snapshot`` cuts with, so the numbers in
                # the manifest describe the archive rather than the live vault.
                query = f"SELECT COUNT(*) FROM {quoted_table} WHERE project_id IN (?, ?)"
                return int(connection.execute(query, (store.project_id, _GLOBAL_SCOPE_ID)).fetchone()[0])
            return 0

        counts = {
            name: count_project_rows(name)
            for name in names
        }
        for name in optional_names:
            if StoryStateStore._table_exists(connection, name):
                counts[name] = count_project_rows(name)
    agent_store = AgentStore(store)
    with agent_store._connect() as connection:
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
            if str(row[0]).startswith(("agent_", "agent_v2_"))
            and "project_id" in {
                str(column[1])
                for column in connection.execute(
                    f'PRAGMA table_info("{str(row[0]).replace(chr(34), chr(34) * 2)}")'
                ).fetchall()
            }
        ]
        for table in tables:
            quoted_table = '"' + table.replace('"', '""') + '"'
            counts[table] = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM {quoted_table} WHERE project_id = ?",
                    (store.project_id,),
                ).fetchone()[0]
            )
    with RagIndexRepository(store).store._connect() as connection:
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        for table in tables:
            if table.startswith("sqlite_"):
                continue
            quoted_table = '"' + table.replace('"', '""') + '"'
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted_table})")
            }
            if "project_id" in columns:
                counts[table] = int(
                    connection.execute(
                        f"SELECT COUNT(*) FROM {quoted_table} WHERE project_id = ?",
                        (store.project_id,),
                    ).fetchone()[0]
                )
    return counts


def _backup_connection(source: sqlite3.Connection, destination: Path) -> None:
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
        target.commit()
        integrity = target.execute("PRAGMA quick_check").fetchone()
        if integrity is None or str(integrity[0]).lower() != "ok":
            raise BackupError(f"database snapshot integrity check failed: {destination.name}")
    finally:
        target.close()


def _make_snapshot_self_contained(database: Path) -> None:
    """Finalize a disposable SQLite image before hashing, archiving or restoring it.

    The ZIP carries only the main database. A WAL header can require new sidecars
    on first open even after SQLite's last checkpoint. Never switch the live vault.
    """

    connection = sqlite3.connect(database)
    try:
        mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()
        connection.commit()
        if mode is None or str(mode[0]).lower() != "delete":
            raise BackupError(f"{database.name} snapshot kept a sidecar journal mode: {mode}")
    finally:
        connection.close()


def _strip_legacy_agent_tables(database: Path) -> None:
    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            if str(row[0]).startswith(("agent_", "agent_v2_"))
        ]
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            connection.execute(f"DROP TABLE {quoted}")
        connection.commit()
        connection.execute("VACUUM")
    finally:
        connection.close()


def _scope_agent_snapshot(database: Path, project_id: str, *, _run_vacuum: bool = True) -> None:
    """Keep one project's Agent and Harness control-plane rows (fail-closed)."""

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
            if not str(row[0]).startswith("sqlite_")
        ]
        table_set = set(tables)
        placeholders = lambda values: ",".join("?" for _ in values) or "NULL"
        fts_table = "agent_v2_history_search_fts"
        fts_shadow_tables = {
            f"{fts_table}_config",
            f"{fts_table}_content",
            f"{fts_table}_data",
            f"{fts_table}_docsize",
            f"{fts_table}_idx",
        }
        has_history_fts = fts_table in table_set
        meta_tables = {
            "agent_db_migrations",
            "agent_v2_schema_meta",
            "blackboard_meta",
            "control_meta",
            "group_meta",
            "harness_meta",
            "peer_meta",
        }
        # Collect owning task/run/group identities before pruning control-plane tables.
        task_ids: set[str] = set()
        run_ids: set[str] = set()
        if "tasks" in table_set:
            task_cols = {str(r[1]) for r in connection.execute('PRAGMA table_info("tasks")').fetchall()}
            if "namespace" in task_cols:
                select_cols = "task_id" + (", run_id" if "run_id" in task_cols else "")
                for row in connection.execute(
                    f"SELECT {select_cols} FROM tasks WHERE namespace = ?", (project_id,)
                ).fetchall():
                    if row[0]:
                        task_ids.add(str(row[0]))
                    if len(row) > 1 and row[1]:
                        run_ids.add(str(row[1]))
        group_ids: set[str] = set()
        if "groups" in table_set:
            group_cols = {str(r[1]) for r in connection.execute('PRAGMA table_info("groups")').fetchall()}
            if "namespace" in group_cols:
                for row in connection.execute(
                    "SELECT group_id FROM groups WHERE namespace = ?", (project_id,)
                ).fetchall():
                    if row[0]:
                        group_ids.add(str(row[0]))

        # First pass: tables with an explicit owning column (project_id/namespace/owner_namespace).
        handled: set[str] = set()
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if has_history_fts and table in fts_shadow_tables:
                handled.add(table)
                continue
            if table in meta_tables:
                handled.add(table)
                continue
            if table == "leases":
                # Execution leases are never valid outside the live process.
                connection.execute(f"DELETE FROM {quoted}")
                handled.add(table)
                continue
            if "project_id" in columns:
                connection.execute(
                    f"DELETE FROM {quoted} WHERE project_id IS NULL OR project_id <> ?",
                    (project_id,),
                )
                handled.add(table)
            elif "namespace" in columns:
                connection.execute(
                    f"DELETE FROM {quoted} WHERE namespace IS NULL OR namespace <> ?",
                    (project_id,),
                )
                handled.add(table)
            elif "owner_namespace" in columns:
                connection.execute(
                    f"DELETE FROM {quoted} WHERE owner_namespace IS NULL OR owner_namespace <> ?",
                    (project_id,),
                )
                handled.add(table)

        # Second pass: child/control-plane tables scoped via task_id/run_id/group_id/reservation_id.
        for table in tables:
            if table in handled:
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
            }
            if table == "budgets":
                if task_ids:
                    marks = placeholders(task_ids)
                    connection.execute(
                        f"DELETE FROM {quoted} "
                        f"WHERE (task_id IS NULL OR task_id NOT IN ({marks})) "
                        f"AND (root_task_id IS NULL OR root_task_id NOT IN ({marks}))",
                        tuple(sorted(task_ids)) * 2,
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table in {"claim_counters", "inbox_counters", "task_claims"}:
                if task_ids:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE task_id IS NULL OR task_id NOT IN ({placeholders(task_ids)})",
                        tuple(sorted(task_ids)),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table == "runs":
                if run_ids:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE run_id IS NULL OR run_id NOT IN ({placeholders(run_ids)})",
                        tuple(sorted(run_ids)),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table == "events":
                clauses: list[str] = []
                params: list[str] = []
                if "group_id" in columns:
                    if group_ids:
                        clauses.append(f"(group_id IS NULL OR group_id NOT IN ({placeholders(group_ids)}))")
                        params.extend(sorted(group_ids))
                    else:
                        clauses.append("1=1")
                if "run_id" in columns:
                    if run_ids:
                        clauses.append(f"(run_id IS NULL OR run_id NOT IN ({placeholders(run_ids)}))")
                        params.extend(sorted(run_ids))
                    else:
                        clauses.append("1=1")
                if clauses:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE {' AND '.join(clauses)}",
                        tuple(params),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table == "inputs":
                if "task_id" in columns:
                    if task_ids:
                        connection.execute(
                            f"DELETE FROM {quoted} WHERE task_id IS NULL OR task_id NOT IN ({placeholders(task_ids)})",
                            tuple(sorted(task_ids)),
                        )
                    else:
                        connection.execute(f"DELETE FROM {quoted}")
                elif "run_id" in columns:
                    if run_ids:
                        connection.execute(
                            f"DELETE FROM {quoted} WHERE run_id IS NULL OR run_id NOT IN ({placeholders(run_ids)})",
                            tuple(sorted(run_ids)),
                        )
                    else:
                        connection.execute(f"DELETE FROM {quoted}")
                else:
                    count = int(connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0])
                    if count:
                        raise BackupError(f"Agent backup cannot safely scope unowned table: {table}")
            elif "reservation_id" in columns:
                checks: list[str] = []
                if "budgets" in table_set:
                    checks.append("(reservation_id IS NULL OR reservation_id NOT IN (SELECT reservation_id FROM budgets WHERE reservation_id IS NOT NULL))")
                if "typed_budget_dispatches" in table_set:
                    checks.append("(reservation_id IS NULL OR reservation_id NOT IN (SELECT reservation_id FROM typed_budget_dispatches WHERE reservation_id IS NOT NULL))")
                if checks:
                    connection.execute(f"DELETE FROM {quoted} WHERE {' AND '.join(checks)}")
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif "task_id" in columns:
                if task_ids:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE task_id IS NULL OR task_id NOT IN ({placeholders(task_ids)})",
                        tuple(sorted(task_ids)),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif "run_id" in columns:
                if run_ids:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE run_id IS NULL OR run_id NOT IN ({placeholders(run_ids)})",
                        tuple(sorted(run_ids)),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            else:
                count = int(connection.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0])
                if count:
                    raise BackupError(
                        f"Agent backup cannot safely scope unowned table: {table}"
                    )
        if has_history_fts:
            try:
                connection.execute(
                    f"INSERT INTO {fts_table}({fts_table}) VALUES ('rebuild')"
                )
            except sqlite3.OperationalError as exc:
                raise BackupError(
                    "Agent backup cannot rebuild its project-scoped history search index"
                ) from exc
        if "agent_db_migrations" in table_set:
            connection.execute(
                "UPDATE agent_db_migrations SET source_sha256 = ?, row_summary_json = ?",
                (
                    hashlib.sha256(f"project-backup:{project_id}".encode("utf-8")).hexdigest(),
                    json.dumps({"scope": "project", "project_id": project_id}, sort_keys=True),
                ),
            )
        connection.commit()
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise BackupError("Agent backup failed its foreign-key check")
        integrity = connection.execute("PRAGMA quick_check").fetchone()
        if integrity is None or str(integrity[0]).lower() != "ok":
            raise BackupError("Agent backup failed its database integrity check")
        if _run_vacuum:
            connection.execute("VACUUM")
    finally:
        connection.close()


def _snapshot_counts(
    story_database: Path, agent_database: Path, knowledge_database: Path, project_id: str
) -> dict[str, int]:
    counts: dict[str, int] = {}
    connection = sqlite3.connect(story_database)
    try:
        for table in _CORE_COUNTED_TABLES:
            counts[table] = _count_snapshot_table(connection, table, project_id)
        for table in _OPTIONAL_COUNTED_TABLES:
            if StoryStateStore._table_exists(connection, table):
                counts[table] = _count_snapshot_table(connection, table, project_id)
    finally:
        connection.close()
    agent = sqlite3.connect(agent_database)
    try:
        for row in agent.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall():
            table = str(row[0])
            if not table.startswith(("agent_", "agent_v2_")):
                continue
            columns = {
                str(column[1])
                for column in agent.execute(f'PRAGMA table_info("{table}")').fetchall()
            }
            if "project_id" in columns:
                counts[table] = _count_snapshot_table(agent, table, project_id)
    finally:
        agent.close()
    knowledge = sqlite3.connect(knowledge_database)
    try:
        for row in knowledge.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall():
            table = str(row[0])
            if table.startswith("sqlite_"):
                continue
            columns = {
                str(column[1])
                for column in knowledge.execute(f'PRAGMA table_info("{table}")').fetchall()
            }
            if "project_id" in columns:
                counts[table] = _count_snapshot_table(knowledge, table, project_id)
    finally:
        knowledge.close()
    return counts


def _count_snapshot_table(connection: sqlite3.Connection, table: str, project_id: str) -> int:
    quoted = '"' + table.replace('"', '""') + '"'
    columns = {
        str(row[1])
        for row in connection.execute(f"PRAGMA table_info({quoted})").fetchall()
    }
    if "project_id" not in columns:
        return 0
    return int(
        connection.execute(
            f"SELECT COUNT(*) FROM {quoted} WHERE project_id IN (?, ?)",
            (project_id, _GLOBAL_SCOPE_ID),
        ).fetchone()[0]
    )


def backup_directory(store: StoryStateStore, notes_root: str | Path) -> Path:
    """备份落在 `<vault>/.storyide/backups/` —— 与库同级，不散在项目目录里。"""

    vault = Path(notes_root).expanduser().resolve()
    return vault / ".storyide" / "backups"


def backup_age_seconds(store: StoryStateStore, notes_root: str | Path) -> float | None:
    """最近一次备份距今多少秒；一次都没有时返回 `None`。

    2026-11-28 审计 A2：以前没有任何地方能回答「上次备份是多久以前」，
    于是备份停在 20 天前也没人知道。
    """

    directory = backup_directory(store, notes_root)
    if not directory.is_dir():
        return None
    newest = 0.0
    for path in directory.glob("*.zip"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
    if newest <= 0:
        return None
    return max(0.0, time.time() - newest)


def backup_is_stale(
    store: StoryStateStore,
    notes_root: str | Path,
    *,
    max_age_seconds: float = 24 * 3600,
) -> bool:
    """备份是否该做了：没有备份、或比 `max_age_seconds` 更旧。"""

    age = backup_age_seconds(store, notes_root)
    if age is None:
        return True
    return age > max_age_seconds


#: 默认保留份数与总量上限。"份数"优先：最新 N 份永远在，总量上限只在**多出来的旧份**里裁。
DEFAULT_BACKUP_KEEP = 7
DEFAULT_BACKUP_MAX_BYTES = 1536 * 1024 * 1024


def storage_backup_limits(config: Mapping[str, Any] | None) -> tuple[int, int]:
    """Resolve backup retention limits from optional ``config['storage']`` overrides."""

    storage = (config or {}).get("storage") if isinstance(config, Mapping) else None
    keep = DEFAULT_BACKUP_KEEP
    max_bytes = DEFAULT_BACKUP_MAX_BYTES
    if isinstance(storage, Mapping):
        raw_keep = storage.get("backup_keep")
        if isinstance(raw_keep, int) and not isinstance(raw_keep, bool) and raw_keep >= 1:
            keep = raw_keep
        raw_max = storage.get("backup_max_bytes")
        if isinstance(raw_max, int) and not isinstance(raw_max, bool) and raw_max >= 0:
            max_bytes = raw_max
    return keep, max_bytes


def _is_readable_backup(path: Path) -> bool:
    """坏 zip 不删：删掉就再也查不出它为什么坏，也失去了"这份备份曾经存在"的证据。"""

    try:
        with zipfile.ZipFile(path) as archive:
            return "manifest.json" in archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def prune_story_backups(
    store: StoryStateStore,
    notes_root: str | Path,
    *,
    keep: int = DEFAULT_BACKUP_KEEP,
    max_total_bytes: int = DEFAULT_BACKUP_MAX_BYTES,
) -> dict[str, Any]:
    """清理旧的自动备份：只碰 `auto-*.zip`，永不删最新一份，坏 zip 跳过并报名字。

    返回值本身就是证据：`removed` / `skipped` / `kept` / `total_bytes`。
    """

    directory = backup_directory(store, notes_root)
    if not directory.is_dir():
        return {"removed": [], "skipped": [], "kept": 0, "total_bytes": 0,
                "max_total_bytes": int(max_total_bytes)}
    candidates = sorted(
        (path for path in directory.glob("auto-*.zip") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        return {"removed": [], "skipped": [], "kept": 0, "total_bytes": 0,
                "max_total_bytes": int(max_total_bytes)}
    keep = max(1, int(keep))
    total = sum(path.stat().st_size for path in candidates)
    removed: list[str] = []
    skipped: list[str] = []

    def drop(path: Path) -> None:
        nonlocal total
        if not _is_readable_backup(path):
            skipped.append(path.name)
            return
        try:
            size = path.stat().st_size
            path.unlink()
        except OSError as exc:  # 删不动不该让启动或备份失败
            logger.warning("backup prune could not remove %s: %s", path, exc)
            skipped.append(path.name)
            return
        total -= size
        removed.append(path.name)

    # 1) 份数：超出 keep 的旧份一律删
    for path in reversed(candidates[keep:]):
        drop(path)
    # 2) 总量：继续从最旧删，但**最新一份永远不动**
    for path in reversed(candidates[1:]):
        if total <= max_total_bytes:
            break
        if path.exists():
            drop(path)
    kept = len([path for path in candidates if path.exists()])
    return {
        "removed": removed,
        "skipped": skipped,
        "kept": kept,
        "total_bytes": total,
        "max_total_bytes": int(max_total_bytes),
    }


def ensure_fresh_backup(
    store: StoryStateStore,
    notes_root: str | Path,
    *,
    max_age_seconds: float = 24 * 3600,
    keep: int = DEFAULT_BACKUP_KEEP,
    max_total_bytes: int = DEFAULT_BACKUP_MAX_BYTES,
) -> bool:
    """备份过期就补一次；返回「这次有没有真的备份」。

    2026-11-28 审计 A2：以前只有手动触发，作者不点就永远不备份 ——
    实测备份停在 20 天前，story 库从 166MB 涨到 200MB。
    启动时调这个，把「该备份了」变成「已经备份了」。

    失败不抛：备份失败不该让应用起不来，但会返回 False 让调用方记日志。
    """

    if not backup_is_stale(store, notes_root, max_age_seconds=max_age_seconds):
        # Even when fresh, trim any excess auto backups left behind by older defaults.
        try:
            prune_story_backups(store, notes_root, keep=keep, max_total_bytes=max_total_bytes)
        except Exception:  # noqa: BLE001
            logger.warning("backup prune failed on non-stale vault", exc_info=True)
        return False
    stamp = time.strftime("%Y%m%d-%H%M%S")
    destination = backup_directory(store, notes_root) / f"auto-{stamp}.zip"
    try:
        create_story_backup(store, notes_root, destination)
    except Exception:  # noqa: BLE001 - 备份失败不该让应用起不来
        return False
    # 备份成功之后再清旧的：清理失败只记日志，不把"备份成功"降级成失败。
    try:
        prune_story_backups(store, notes_root, keep=keep, max_total_bytes=max_total_bytes)
    except Exception:  # noqa: BLE001
        logger.warning("backup prune failed after a fresh backup", exc_info=True)
    return True


def _scope_goal_snapshot(source: Path, destination: Path, project_id: str) -> None:
    """Copy one goal/evidence SQLite file and remove other projects' rows."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    reader = sqlite3.connect(str(source), timeout=30)
    writer = sqlite3.connect(str(destination))
    try:
        reader.backup(writer)
        writer.row_factory = sqlite3.Row
        tables = {
            str(row[0])
            for row in writer.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        known_goal_tables = {
            "goal_rounds",
            "goal_events",
            "goal_requests",
            "goal_records",
            "goal_evidence",
        }
        keep_goal_meta = {"goal_meta", "goals_meta", "harness_meta"}
        for table in sorted(tables):
            if table.startswith("sqlite_") or table in keep_goal_meta:
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            if table in known_goal_tables:
                writer.execute(f"DELETE FROM {quoted} WHERE namespace IS NULL OR namespace <> ?", (project_id,))
                continue
            columns = {
                str(row[1])
                for row in writer.execute(f"PRAGMA table_info({quoted})")
            }
            if "namespace" in columns:
                writer.execute(f"DELETE FROM {quoted} WHERE namespace IS NULL OR namespace <> ?", (project_id,))
            else:
                count = int(writer.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0])
                if count:
                    raise BackupError(f"Goal backup cannot safely scope unowned table: {table}")
        writer.commit()
        writer.execute("VACUUM")
    finally:
        writer.close()
        reader.close()


def _scope_simulation_snapshot(database: Path, project_id: str) -> None:
    """Keep only one project's simulation rows in a vault-wide SQLite copy."""

    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        placeholders = lambda values: ",".join("?" for _ in values) or "NULL"
        group_ids = {
            str(row[0])
            for table in ("story_simulation_bindings", "groups")
            if table in tables
            for row in connection.execute(
                f"SELECT group_id FROM {table} WHERE "
                + ("project_id = ?" if table == "story_simulation_bindings" else "namespace = ?"),
                (project_id,),
            )
        }
        task_ids = {
            str(row[0])
            for row in connection.execute(
                "SELECT task_id FROM tasks WHERE namespace = ?", (project_id,)
            )
        } if "tasks" in tables else set()
        run_ids = {
            str(row[0])
            for row in connection.execute(
                "SELECT run_id FROM tasks WHERE namespace = ? AND run_id <> ''",
                (project_id,),
            )
        } if "tasks" in tables else set()
        task_cols = ("root_task_id", "task_id")
        keep_meta = {
            "blackboard_meta", "control_meta", "group_meta",
            "harness_meta", "peer_meta",
        }
        for table in sorted(tables):
            if table.startswith("sqlite_") or table in keep_meta:
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            columns = {
                str(row[1])
                for row in connection.execute(f"PRAGMA table_info({quoted})")
            }
            if table == "story_simulation_run_reservations":
                # A copied worker lease is never valid after restore or export.
                connection.execute(f"DELETE FROM {quoted}")
            elif table.startswith(("story_simulation_bindings", "story_custom_agents",
                                 "story_simulation_presets", "story_simulation_meta")):
                connection.execute(f"DELETE FROM {quoted} WHERE project_id IS NULL OR project_id <> ?", (project_id,))
            elif "namespace" in columns:
                connection.execute(f"DELETE FROM {quoted} WHERE namespace IS NULL OR namespace <> ?", (project_id,))
            elif table == "events":
                if group_ids:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE group_id IS NULL OR group_id NOT IN ({placeholders(group_ids)})",
                        tuple(sorted(group_ids)),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table in {"claim_counters", "inbox_counters", "task_claims"}:
                if task_ids:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE task_id IS NULL OR task_id NOT IN ({placeholders(task_ids)})",
                        tuple(sorted(task_ids)),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table == "budgets":
                if task_ids:
                    marks = placeholders(task_ids)
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE (task_id IS NULL OR task_id NOT IN ({marks})) "
                        f"AND (root_task_id IS NULL OR root_task_id NOT IN ({marks}))",
                        tuple(sorted(task_ids)) * 2,
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table == "runs":
                if run_ids:
                    connection.execute(
                        f"DELETE FROM {quoted} WHERE run_id IS NULL OR run_id NOT IN ({placeholders(run_ids)})",
                        tuple(sorted(run_ids)),
                    )
                else:
                    connection.execute(f"DELETE FROM {quoted}")
            elif table == "leases":
                # A copied execution lease is not valid outside its process.
                connection.execute(f"DELETE FROM {quoted}")
            else:
                raise BackupError(f"simulation backup cannot safely scope unowned table: {table}")
        connection.commit()
        connection.execute("VACUUM")
    finally:
        connection.close()


def _simulation_counts(database: Path) -> dict[str, int]:
    connection = sqlite3.connect(database)
    try:
        tables = [
            str(row[0]) for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        counts: dict[str, int] = {}
        for table in tables:
            if table.startswith("sqlite_"):
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            counts[table] = int(connection.execute(f'SELECT COUNT(*) FROM {quoted}').fetchone()[0])
        return counts
    finally:
        connection.close()


def _backup_files(root: Path, *, include_hidden: bool) -> Iterator[Path]:
    """Fail before following a redirect or silently omitting a user file."""
    pending = [root]
    while pending:
        directory = pending.pop()
        if is_link_or_junction(directory) or not directory.resolve().is_relative_to(root):
            raise BackupError(f"backup directory is a link: {directory.relative_to(root)}")
        for path in sorted(directory.iterdir()):
            if not include_hidden and path.name.startswith("."):
                continue
            if is_link_or_junction(path):
                raise BackupError(f"backup contains a link: {path.relative_to(root)}")
            if path.is_dir():
                pending.append(path)
            elif path.is_file() and path.resolve().is_relative_to(root):
                yield path
            else:
                raise BackupError(f"backup contains a special file: {path.relative_to(root)}")


def _agent_environment_members(
    env: Any,
    prefix: str,
    files: dict[str, dict[str, Any]],
    payloads: dict[str, bytes],
) -> None:
    """Collect only one project's agent environment, refusing links outside it."""

    root = env.root
    if has_link_below(env.vault_root, root):
        raise BackupError(f"agent environment contains a link: {prefix}")
    if not root.exists():
        return
    if not root.is_dir():
        raise BackupError(f"agent environment is not a regular directory: {prefix}")
    for path in _backup_files(root, include_hidden=True):
        relative = path.relative_to(root).as_posix()
        if not relative or not _safe_member(relative):
            raise BackupError(f"agent environment contains an unsafe path: {prefix}")
        member = f"{prefix}/{relative}"
        payload = path.read_bytes()
        if member in files:
            raise BackupError(f"duplicate agent environment member: {member}")
        payloads[member] = payload
        files[member] = {"sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}


def create_story_backup(
    store: StoryStateStore,
    notes_root: str | Path,
    destination: str | Path,
) -> Path:
    destination = Path(destination).expanduser().resolve()
    notes_root = Path(notes_root).expanduser().resolve()
    # Everything the notes tree holds is archived as writing, which is the right guess
    # for a chapter and the wrong one for a key file. Refusing is the only answer that
    # cannot quietly lose author data.
    leaked = [path for path in secret_file_paths() if path.is_file() and notes_root in path.resolve().parents]
    if leaked:
        raise BackupError(
            "secret material (provider, MCP or session) must live outside the vault: "
            + ", ".join(str(path) for path in leaked)
            + " would be archived as writing; move it out or point"
            " STORYIDE_PROVIDER_CONFIG_FILE / STORYIDE_MCP_CONFIG_FILE /"
            " STORYIDE_MCP_SECRETS_FILE / OPENCODE_AUTH_FILE / STORYIDE_SESSION_SECRET_FILE outside it"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination in {
        store.db_path.resolve(), store.agent_db_path.resolve(), store.knowledge_db_path.resolve()
    }:
        raise BackupError("backup destination must differ from the source database")
    with tempfile.TemporaryDirectory(prefix="storyide-backup-") as temporary:
        temporary_path = Path(temporary)
        database = temporary_path / "story.sqlite3"
        agent_database = temporary_path / "agent.sqlite3"
        knowledge_database = temporary_path / "knowledge.sqlite3"
        try:
            # Task rows are durable Agent project state. Initialize the additive
            # Agent schema before taking a snapshot so its tables and schema
            # version are represented by the same database image.
            agent_store = AgentStore(store)
            # Initialize the project Agent memory schema before taking the
            # SQLite snapshot so counts, rows, and the working Markdown file
            # describe the same point in time.
            memory = AgentMemoryStore(store)
            # Same for document identity: a backup should always say how many
            # documents it covers, including when that answer is zero.
            DocumentStore(store)
            # Ensure the derived store is migrated and has its current schema before
            # all three writer reservations establish one stable backup point.
            knowledge_repository = RagIndexRepository(store)
            knowledge_repository.ensure_schema()
            # The lock order is Story, Agent, then Knowledge for all backup snapshots.
            story_gate = store._connect()
            agent_gate = agent_store._connect()
            knowledge_gate = knowledge_repository.store._connect()
            story_reader: sqlite3.Connection | None = None
            agent_reader: sqlite3.Connection | None = None
            knowledge_reader: sqlite3.Connection | None = None
            try:
                story_gate.execute("BEGIN IMMEDIATE")
                agent_gate.execute("BEGIN IMMEDIATE")
                knowledge_gate.execute("BEGIN IMMEDIATE")
                story_reader = sqlite3.connect(
                    store.db_path.as_uri() + "?mode=ro", uri=True, timeout=30
                )
                agent_reader = sqlite3.connect(
                    store.agent_db_path.as_uri() + "?mode=ro", uri=True, timeout=30
                )
                knowledge_reader = sqlite3.connect(
                    store.knowledge_db_path.as_uri() + "?mode=ro", uri=True, timeout=30
                )
                _backup_connection(story_reader, database)
                _backup_connection(agent_reader, agent_database)
                _backup_connection(knowledge_reader, knowledge_database)
            finally:
                for connection in (
                    knowledge_reader, agent_reader, story_reader,
                    knowledge_gate, agent_gate, story_gate,
                ):
                    if connection is None:
                        continue
                    try:
                        connection.rollback()
                    finally:
                        connection.close()
            _scope_snapshot(database, store.project_id)
            _strip_legacy_agent_tables(database)
            _scope_agent_snapshot(agent_database, store.project_id, _run_vacuum=False)
            # Strip regenerable runtime noise on the *snapshot copy only* before
            # VACUUM and manifest counting so counts match restored DBs 100%.
            # Leave inline transcripts uncompressed here so ZIP_DEFLATED achieves
            # best compression ratio without base64 expansion.
            from .agent_store_compaction import compact_agent_sqlite_file

            compact_agent_sqlite_file(
                agent_database,
                project_id=store.project_id,
                keep_recent_turns_per_session=3,
                compress_transcripts=False,
                vacuum=True,
                dry_run=False,
            )
            _scope_snapshot(knowledge_database, store.project_id)
        except StoryStateError as exc:
            raise BackupError(str(exc)) from exc
        simulation_database: Path | None = None
        simulation_store_path = store.state_dir / "simulations.sqlite3"
        if simulation_store_path.is_file():
            # Initialize additive tables on a throwaway snapshot, never on the source.
            simulation_database = temporary_path / "simulations.sqlite3"
            reader = sqlite3.connect(simulation_store_path, timeout=30)
            writer = sqlite3.connect(simulation_database)
            try:
                reader.backup(writer)
            finally:
                writer.close()
                reader.close()
            _scope_simulation_snapshot(simulation_database, store.project_id)
        goal_members: dict[str, Path] = {}
        from .vault_storage_registry import backup_domain_pairs

        for name, member in backup_domain_pairs("goals", "goal_evidence"):
            source_goal = store.state_dir / name
            if source_goal.is_file():
                scoped_goal = temporary_path / name
                _scope_goal_snapshot(source_goal, scoped_goal, store.project_id)
                goal_members[member] = scoped_goal
        for snapshot in (database, agent_database, knowledge_database, *goal_members.values()):
            _make_snapshot_self_contained(snapshot)
        files: dict[str, dict[str, Any]] = {
            "story.sqlite3": {"sha256": _digest(database), "size": database.stat().st_size},
            "agent.sqlite3": {"sha256": _digest(agent_database), "size": agent_database.stat().st_size},
            "knowledge.sqlite3": {
                "sha256": _digest(knowledge_database), "size": knowledge_database.stat().st_size
            },
        }
        for member, path in goal_members.items():
            files[member] = {"sha256": _digest(path), "size": path.stat().st_size}
        delivery_files: dict[str, dict[str, str]] = {}
        delivery_payloads: dict[str, bytes] = {}
        connection = sqlite3.connect(database)
        try:
            if StoryStateStore._table_exists(connection, "delivery_artifacts"):
                delivery_rows = connection.execute(
                    "SELECT id, format, artifact_path FROM delivery_artifacts WHERE project_id = ? ORDER BY id",
                    (store.project_id,),
                ).fetchall()
            else:
                delivery_rows = []
        finally:
            connection.close()
        agent_payloads: dict[str, bytes] = {}
        env_root = notes_root / ".storyide"
        _agent_environment_members(
            AgentEnvironment(notes_root, "default"),
            "agent-env/default",
            files,
            agent_payloads,
        )
        if simulation_database is not None:
            from .agent_simulations import SimulationStore

            sim_reader = SimulationStore(simulation_database)
            try:
                agent_ids = [str(row["agent_id"]) for row in sim_reader.list_agents(store.project_id)]
            finally:
                sim_reader.close()
            for agent_id in sorted(set(agent_ids)):
                _agent_environment_members(
                    AgentEnvironment(notes_root, agent_id),
                    f"agent-env/custom/{agent_id}",
                    files,
                    agent_payloads,
                )
            _make_snapshot_self_contained(simulation_database)
            files["simulations.sqlite3"] = {
                "sha256": _digest(simulation_database),
                "size": simulation_database.stat().st_size,
            }
        delivery_directory = delivery_root(store.vault_root, store.project_id)
        delivery_filenames: set[str] = set()
        for artifact_id, artifact_format, artifact_path in delivery_rows:
            # 库里存的是相对 vault 根的路径；解析器负责把它变成"确实存在、且在本项目
            # 交付目录里"的绝对路径（P0-2）。以前这里直接 `Path(...).resolve()`，
            # 于是相对路径会被当成相对**进程 cwd**，整个备份被拒。
            resolved, why = explain_delivery_path(store.vault_root, store.project_id, artifact_path)
            if resolved is None:
                if why == "outside":
                    raise BackupError(
                        f"delivery artifact path is not a direct child of this project's delivery directory: {artifact_id}"
                    )
                raise BackupError(f"delivery artifact file is missing: {artifact_id}")
            if resolved == destination:
                raise BackupError("backup destination must differ from a delivery artifact")
            if resolved.parent != delivery_directory:
                raise BackupError(
                    f"delivery artifact path is not a direct child of this project's delivery directory: {artifact_id}"
                )
            expected_suffix = DELIVERY_EXTENSIONS.get(str(artifact_format))
            suffix = resolved.suffix.lower()
            if expected_suffix is None or suffix != expected_suffix:
                raise BackupError(f"delivery artifact format does not match its file: {artifact_id}")
            filename = resolved.name
            if not _safe_filename_component(filename):
                raise BackupError(f"delivery artifact has an unsafe filename: {artifact_id}")
            if filename in delivery_filenames:
                raise BackupError(f"delivery artifact filenames are not unique: {artifact_id}")
            delivery_filenames.add(filename)
            member = _delivery_archive_member(str(artifact_id), suffix)
            payload = resolved.read_bytes()
            delivery_files[str(artifact_id)] = {"member": member, "filename": filename}
            delivery_payloads[member] = payload
            files[member] = {
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size": len(payload),
            }
        document_paths: list[tuple[Path, str]] = []
        if notes_root.exists():
            for path in _backup_files(notes_root, include_hidden=False):
                if path.resolve() == destination:
                    continue
                relative = path.relative_to(notes_root).as_posix()
                member = f"documents/{relative}"
                document_paths.append((path, member))
                files[member] = {"sha256": _digest(path), "size": path.stat().st_size}
        memory_path = memory.working_path
        memory_member = "agent-memory/working.md"
        if memory_path.exists() and memory_path.is_file():
            files[memory_member] = {
                "sha256": _digest(memory_path),
                "size": memory_path.stat().st_size,
            }
        # 2026-12-10 记忆三层：项目层在 vault 里，账户层在 vault 外（跟着账号走）。
        # 两层都是作者手写的、不可再生的内容，备份必须带上；账户层在恢复时另有守卫。
        project_memory_file = project_memory_path(store)
        project_memory_member = "agent-memory/project.json"
        if project_memory_file.is_file():
            files[project_memory_member] = {
                "sha256": _digest(project_memory_file),
                "size": project_memory_file.stat().st_size,
            }
        account_memory_file = account_memory_path(store.vault_root)
        account_memory_member = "agent-memory/account.json"
        if account_memory_file.is_file():
            files[account_memory_member] = {
                "sha256": _digest(account_memory_file),
                "size": account_memory_file.stat().st_size,
            }
        counts = _snapshot_counts(database, agent_database, knowledge_database, store.project_id)
        manifest = {
            "format": "storyide-backup",
            "backup_format_version": 4,
            "schema_name": SCHEMA_NAME,
            "schema_version": SCHEMA_VERSION,
            "agent_schema_version": AgentStore.get_agent_schema_version(store),
            "project_id": store.project_id,
            "files": files,
            # Only database-referenced, project-local exports are included; the rest of
            # the engine directory remains private runtime state and is not archived.
            "delivery_files": delivery_files,
            "counts": counts,
            "simulation_counts": (
                _simulation_counts(simulation_database)
                if simulation_database is not None else {}
            ),
            # Which tables this backup claims to have counted. Without it, "the manifest
            # says nothing about that table" means either "an older program could not
            # have known it" or "someone deleted the line", and the restore gate has to
            # refuse both to be safe — which refuses every good T15-era backup too.
            "counted_tables": sorted(counts),
        }
        temporary_zip = temporary_path / "backup.zip"
        with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True))
            archive.write(database, "story.sqlite3")
            archive.write(agent_database, "agent.sqlite3")
            archive.write(knowledge_database, "knowledge.sqlite3")
            if simulation_database is not None:
                archive.write(simulation_database, "simulations.sqlite3")
            for member, path in goal_members.items():
                archive.write(path, member)
            for path, member in document_paths:
                if has_link_below(notes_root, path) or not path.resolve().is_relative_to(notes_root):
                    raise BackupError(f"document changed to a link during backup: {member}")
                archive.write(path, member)
            for member, payload in delivery_payloads.items():
                archive.writestr(member, payload)
            for member, payload in agent_payloads.items():
                temporary_member = temporary_path / "agent-env.zip-member"
                temporary_member.write_bytes(payload)
                archive.write(temporary_member, member)
                temporary_member.unlink()
            if memory_member in files:
                archive.write(memory_path, memory_member)
            if project_memory_member in files:
                archive.write(project_memory_file, project_memory_member)
            if account_memory_member in files:
                archive.write(account_memory_file, account_memory_member)
        staged_dest = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
        try:
            shutil.copyfile(temporary_zip, staged_dest)
            os.replace(staged_dest, destination)
        except Exception:
            staged_dest.unlink(missing_ok=True)
            raise
    return destination


def _counts_match(expected: Any, actual: dict[str, int], counted: Any = None) -> bool:
    """Compare a restore against the manifest it came from.

    Every table the manifest reports has to match exactly; that is the loss check.
    A table it does not report was filled in by newer code than the backup ran, and a
    manifest cannot be blamed for not knowing about it — refusing instead would make
    every backup taken between two schema additions unrestorable, which is worse than
    the blind spot. What the blind spot is *not* allowed to become is a torn manifest:
    ``counted_tables`` records which tables a backup claims to have counted, so deleting
    a line out of ``counts`` without also deleting the claim is refused. That claim is
    absent from pre-T19 manifests, which is exactly what identifies them as older.
    """
    if not isinstance(expected, dict):
        return False
    if isinstance(counted, list) and (set(counted) != set(expected) or any(name not in actual for name in counted)):
        return False
    return all(actual.get(name) == value for name, value in expected.items())




def restore_story_backup(
    artifact: str | Path,
    new_directory: str | Path,
    *,
    project_id: str,
) -> dict[str, Any]:
    source = Path(artifact).expanduser().resolve()
    target = Path(new_directory).expanduser().resolve()
    if not source.is_file():
        raise BackupError("backup file not found")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError("restore target must be new or empty")
    staging_parent = target.parent
    staging_parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.restore-", dir=staging_parent))
    published = False
    try:
        try:
            with zipfile.ZipFile(source, "r") as archive:
                infos = archive.infolist()
                names_list = [info.filename for info in infos]
                names = set(names_list)
                if len(names_list) != len(names):
                    raise BackupError("backup contains duplicate members")
                if "manifest.json" not in names or "story.sqlite3" not in names:
                    raise BackupError("backup is missing required members")
                if any(not _safe_member(name) for name in names):
                    raise BackupError("backup contains unsafe member")
                manifest = json.loads(archive.read("manifest.json"))
                backup_schema_version = int(manifest.get("schema_version", -1))
                try:
                    backup_agent_schema_version = int(manifest.get("agent_schema_version", 1))
                except (TypeError, ValueError) as exc:
                    raise BackupError("unsupported backup Agent schema") from exc
                if (
                    manifest.get("format") != "storyide-backup"
                    or manifest.get("schema_name") != SCHEMA_NAME
                    or backup_schema_version < 1
                    or backup_schema_version > SCHEMA_VERSION
                    or backup_agent_schema_version < 1
                    or backup_agent_schema_version > AGENT_SCHEMA_VERSION
                    or str(manifest.get("project_id")) != str(project_id)
                ):
                    raise BackupError("unsupported backup identity or schema")
                try:
                    backup_format_version = int(manifest.get("backup_format_version", 1))
                except (TypeError, ValueError) as exc:
                    raise BackupError("unsupported backup format") from exc
                if backup_format_version < 1 or backup_format_version > 4:
                    raise BackupError("unsupported backup format")
                has_agent_database = "agent.sqlite3" in names
                if backup_format_version >= 2 and not has_agent_database:
                    raise BackupError("backup is missing its Agent database")
                has_knowledge_database = "knowledge.sqlite3" in names
                if backup_format_version >= 3 and not has_knowledge_database:
                    raise BackupError("backup is missing its Knowledge database")
                expected_files = manifest.get("files")
                if not isinstance(expected_files, dict) or set(expected_files) != names - {"manifest.json"}:
                    raise BackupError("backup manifest does not match members")
                has_delivery_file_map = "delivery_files" in manifest
                delivery_files = manifest.get("delivery_files", {})
                if not isinstance(delivery_files, dict):
                    raise BackupError("backup delivery file map is invalid")
                validated_delivery_files: dict[str, dict[str, str]] = {}
                delivery_filenames: set[str] = set()
                delivery_file_members: set[str] = set()
                for artifact_id, entry in delivery_files.items():
                    if not isinstance(entry, dict):
                        raise BackupError("backup delivery file entry is invalid")
                    member = str(entry.get("member") or "")
                    filename = str(entry.get("filename") or "")
                    if (
                        member not in expected_files
                        or not member.startswith("delivery-artifacts/")
                        or not _safe_member(member)
                        or not _safe_filename_component(filename)
                        or not str(artifact_id).strip()
                        or filename in delivery_filenames
                        or member in delivery_file_members
                    ):
                        raise BackupError("backup delivery file map does not match members")
                    validated_delivery_files[str(artifact_id)] = {"member": member, "filename": filename}
                    delivery_filenames.add(filename)
                    delivery_file_members.add(member)
                if has_delivery_file_map:
                    delivery_members = {name for name in names if name.startswith("delivery-artifacts/")}
                    if delivery_members != {entry["member"] for entry in validated_delivery_files.values()}:
                        raise BackupError("backup delivery file map does not match members")
                elif any(name.startswith("delivery-artifacts/") for name in names):
                    raise BackupError("backup delivery file map is missing")
                max_restore_bytes = 2 * 1024 * 1024 * 1024
                total_restored = 0
                for member in sorted(names - {"manifest.json"}):
                    info = expected_files.get(member) or {}
                    expected_size = int(info.get("size", -1))
                    if expected_size < 0 or total_restored + expected_size > max_restore_bytes:
                        raise BackupError(f"backup member exceeds restore size limit: {member}")
                    output = staging / member
                    output.parent.mkdir(parents=True, exist_ok=True)
                    written = 0
                    with archive.open(member) as input_stream, output.open("wb") as output_stream:
                        while True:
                            chunk = input_stream.read(64 * 1024)
                            if not chunk:
                                break
                            written += len(chunk)
                            total_restored += len(chunk)
                            if written > expected_size or total_restored > max_restore_bytes:
                                raise BackupError(f"backup member exceeds expected size: {member}")
                            output_stream.write(chunk)
                    if expected_size != written or info.get("sha256") != _digest(output):
                        raise BackupError(f"backup checksum mismatch: {member}")
            if has_agent_database:
                agent_connection = sqlite3.connect(staging / "agent.sqlite3")
                try:
                    has_schema_marker = agent_connection.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_v2_schema_meta'"
                    ).fetchone()
                    if has_schema_marker is None:
                        stored_agent_schema_version = 1
                    else:
                        schema_row = agent_connection.execute(
                            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
                        ).fetchone()
                        if schema_row is None:
                            raise BackupError("backup Agent schema metadata is incomplete")
                        stored_agent_schema_version = int(schema_row[0])
                except sqlite3.Error as exc:
                    raise BackupError(f"backup Agent database is invalid: {exc}") from exc
                except (TypeError, ValueError) as exc:
                    raise BackupError("backup Agent schema metadata is invalid") from exc
                finally:
                    agent_connection.close()
                if stored_agent_schema_version != backup_agent_schema_version:
                    raise BackupError("backup Agent schema metadata does not match its database")
        except BackupError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
            raise BackupError(f"restore failed: {exc}") from exc

        restored_root = staging / "published"
        restored_root.mkdir()
        (restored_root / ".storyide").mkdir()
        shutil.copy2(staging / "story.sqlite3", restored_root / ".storyide" / "story.sqlite3")
        if has_agent_database:
            shutil.copy2(staging / "agent.sqlite3", restored_root / ".storyide" / "agent.sqlite3")
            _make_snapshot_self_contained(
                restored_root / ".storyide" / "agent.sqlite3"
            )
        if has_knowledge_database:
            shutil.copy2(
                staging / "knowledge.sqlite3",
                restored_root / ".storyide" / "knowledge.sqlite3",
            )
        has_simulation_database = "simulations.sqlite3" in names
        if has_simulation_database:
            shutil.copy2(
                staging / "simulations.sqlite3",
                restored_root / ".storyide" / "simulations.sqlite3",
            )
        from .vault_storage_registry import backup_domain_pairs as _backup_domain_pairs

        for member, target_name in (
            (member, name) for name, member in _backup_domain_pairs("goals", "goal_evidence")
        ):
            if (staging / member).is_file():
                shutil.copy2(staging / member, restored_root / ".storyide" / target_name)
        for document in sorted((staging / "documents").rglob("*")) if (staging / "documents").exists() else []:
            if document.is_file():
                relative = document.relative_to(staging / "documents")
                output = restored_root / relative
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(document, output)
        if has_simulation_database:
            from .agent_simulations import SimulationStore

            simulation_counts = manifest.get("simulation_counts")
            if not isinstance(simulation_counts, dict) or not simulation_counts:
                raise BackupError("backup simulation database has no row counts")
            restored_simulation = restored_root / ".storyide" / "simulations.sqlite3"
            if _simulation_counts(restored_simulation) != simulation_counts:
                raise BackupError("restored simulation state counts do not match manifest")
        restored_notes = (
            restored_root if project_id == "default"
            else restored_root / ".storyide" / "projects" / project_id / "notes"
        )
        for member in sorted(names):
            if member.startswith("agent-env/default/"):
                relative = member[len("agent-env/default/"):]
                output = restored_notes / ".storyide" / "agent" / relative
            elif member.startswith("agent-env/custom/"):
                rest = member[len("agent-env/custom/"):]
                agent_id, separator, relative = rest.partition("/")
                if not separator or not relative:
                    raise BackupError("backup agent environment member is invalid")
                from .agent_environment import sanitize_agent_id
                try:
                    sanitize_agent_id(agent_id)
                except ValueError as exc:
                    raise BackupError("backup agent environment identifier is invalid") from exc
                output = restored_notes / ".storyide" / "agents" / agent_id / relative
            else:
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / member, output)
        if has_delivery_file_map:
            restored_database = restored_root / ".storyide" / "story.sqlite3"
            connection = sqlite3.connect(restored_database)
            try:
                has_delivery_table = StoryStateStore._table_exists(connection, "delivery_artifacts")
                if not has_delivery_table and validated_delivery_files:
                    raise BackupError("restored database is missing delivery artifact records")
                restored_formats: dict[str, str] = {}
                if has_delivery_table:
                    rows = connection.execute(
                        "SELECT id, format FROM delivery_artifacts WHERE project_id = ?",
                        (project_id,),
                    ).fetchall()
                    restored_formats = {str(row[0]): str(row[1]) for row in rows}
                    if set(restored_formats) != set(validated_delivery_files):
                        raise BackupError("backup delivery file map does not match restored records")
                if validated_delivery_files:
                    delivery_directory = restored_root / ".storyide" / "deliveries" / project_id
                    delivery_directory.mkdir(parents=True, exist_ok=True)
                for artifact_id, entry in validated_delivery_files.items():
                    expected_suffix = DELIVERY_EXTENSIONS.get(restored_formats[artifact_id])
                    if expected_suffix is None or Path(entry["filename"]).suffix.lower() != expected_suffix:
                        raise BackupError("backup delivery filename does not match restored format")
                    source = staging / entry["member"]
                    delivery_directory = restored_root / ".storyide" / "deliveries" / project_id
                    output = delivery_directory / entry["filename"]
                    shutil.copy2(source, output)
                    updated = connection.execute(
                        "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ? AND project_id = ?",
                        # 恢复出来的库也存相对路径 —— 否则"恢复到别处"立刻重演 P0-2。
                        (relative_delivery_path(project_id, entry["filename"]), artifact_id, project_id),
                    )
                    if int(updated.rowcount or 0) != 1:
                        raise BackupError(f"restored delivery artifact record is missing: {artifact_id}")
                connection.commit()
            finally:
                connection.close()
        restored_store = StoryStateStore(restored_root, project_id=project_id)
        # The restored project is opened by the current code, which owns the
        # document tables; creating them here is what makes an older backup (whose
        # manifest predates them) restore into a usable project instead of a
        # half-migrated one.
        DocumentStore(restored_store)
        if restored_store.get_project()["id"] != project_id:
            raise BackupError("restored project identity mismatch")
        AgentStore(restored_store)
        if AgentStore.get_agent_schema_version(restored_store) != AGENT_SCHEMA_VERSION:
            raise BackupError("restored Agent database did not reach the current schema")
        # Current backups restore their knowledge image; older single-database
        # backups migrate any legacy RAG rows from Story into a fresh Knowledge DB.
        RagIndexRepository(restored_store).ensure_schema()
        if (staging / "agent-memory" / "working.md").exists():
            restored_memory = AgentMemoryStore(restored_store)
            restored_memory.working_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / "agent-memory" / "working.md", restored_memory.working_path)
        if (staging / "agent-memory" / "project.json").exists():
            restored_project_memory = project_memory_path(restored_store)
            restored_project_memory.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / "agent-memory" / "project.json", restored_project_memory)
        if (staging / "agent-memory" / "account.json").exists():
            # 账户层跨书共享：只在当前为空时写回。否则一次旧备份会把另一本书里
            # 刚改过的偏好回滚掉，而作者不会知道。
            # 账户层按**最终目录**落键，不是 staging：staging 是随机临时名，
            # 按它算出来的档案恢复完就再也找不到了。
            restored_account_memory = account_memory_store(target)
            if not restored_account_memory.read()["entries"]:
                restored_account_path = account_memory_path(target)
                restored_account_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(staging / "agent-memory" / "account.json", restored_account_path)
        actual_counts = _counts(restored_store)
        # A legacy book can supply a first profile for a character. Reconcile
        # only rows actually inserted by this restore's one-time schema upgrade.
        archive_counts = dict(actual_counts)
        if restored_store.migrated_voice_profile_count:
            archive_counts["story_entity_profiles"] -= restored_store.migrated_voice_profile_count
        if not _counts_match(manifest.get("counts"), archive_counts, manifest.get("counted_tables")):
            raise BackupError("restored state counts do not match manifest")
        # A copied worker lease cannot be trusted after restore. Keep the job
        # record but require explicit recovery rather than resending a model
        # request automatically.
        with restored_store._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'story_jobs'"
            ).fetchone():
                connection.execute(
                    """
                    UPDATE story_jobs SET status = 'outcome_unknown', lease_token = NULL,
                        lease_expires_at = NULL, worker_id = NULL,
                        error_json = ?, updated_at = datetime('now')
                    WHERE status IN ('queued', 'running') AND project_id = ?
                    """,
                    (json.dumps({"code": "recovery_required"}, ensure_ascii=False), project_id),
                )
            # A restored outbox must not start a real model request. Retain the
            # historical receipt but require the author to rebind the copy.
            connection.execute(
                """UPDATE story_plot_audits SET status='outcome_unknown', message='已恢复备份，请核对审查记录。'
                   WHERE project_id=? AND status IN ('queued','running')""", (project_id,)
            )
            connection.execute(
                """UPDATE story_plot_workflows SET status='stale', confirmation_id=NULL
                   WHERE project_id=? AND status IN ('building','confirmed_pending','drafting','draft_ready')""",
                (project_id,),
            )
            connection.execute(
                """UPDATE story_plot_batches SET status='paused',revision=revision+1
                   WHERE project_id=? AND status='active'""", (project_id,)
            )
        # Same reasoning for an Agent run, and the same hole if it is skipped:
        # ``recover_incomplete_turns`` only converges runs whose lease already
        # expired, so a backup taken mid-run would restore as a turn that reads as
        # live forever, and a session with a live turn cannot be archived.
        with restored_store._agent_connect() as connection:
            if connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_v2_attempts'"
            ).fetchone():
                running = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT id FROM agent_v2_attempts WHERE project_id = ? AND status = 'running'",
                        (project_id,),
                    ).fetchall()
                ]
                for attempt_id in running:
                    connection.execute(
                        """
                        UPDATE agent_v2_operations SET status = 'outcome_unknown', error_json = ?, updated_at = datetime('now')
                        WHERE attempt_id = ? AND status IN ('planned', 'running')
                        """,
                        (
                            json.dumps(
                                {"code": "recovery_required", "message": "副作用结果未知，请先核对工作区。"},
                                ensure_ascii=False,
                            ),
                            attempt_id,
                        ),
                    )
                    connection.execute(
                        """
                        UPDATE agent_v2_attempts SET status = 'outcome_unknown', error_code = 'recovery_required',
                            error_message = ?, completed_at = datetime('now'), lease_token = NULL,
                            lease_expires_at = NULL, version = version + 1
                        WHERE id = ? AND status = 'running'
                        """,
                        ("备份恢复不信任复制来的运行租约，请重新发起。", attempt_id),
                    )
                connection.execute(
                    """
                    UPDATE agent_v2_turns SET status = 'outcome_unknown', error_code = 'recovery_required',
                        error_message = ?, pending_json = '', version = version + 1, updated_at = datetime('now')
                    WHERE project_id = ? AND status = 'running'
                    """,
                    ("备份恢复不信任复制来的运行租约，请重新发起。", project_id),
                )
        if target.exists():
            target.rmdir()
        restored_root.replace(target)
        published = True
        # `published` is the commit point. Clean up the extracted archive afterwards;
        # a cleanup failure must not report a failed restore after the target is live.
        shutil.rmtree(staging, ignore_errors=True)
        return {
            "project_id": project_id,
            "schema_version": SCHEMA_VERSION,
            "target_path": str(target),
            "counts": actual_counts,
        }
    finally:
        if not published:
            shutil.rmtree(staging, ignore_errors=True)
