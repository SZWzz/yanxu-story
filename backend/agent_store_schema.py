"""Agent SQLite schema: DDL, indexes, and version gating.

`AgentStore` owns the connection, the lock and the write gate; this module owns
what gets created inside that connection. Moving the DDL out keeps the store from
being both the transaction owner and the schema textbook.

Split plan: docs/superpowers/plans/2026-10-02-backend-monolith-extraction-plan.md
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from typing import Any, Mapping

from .agent_store_util import _attempt_usage_json, _json, _now
from .schema_versions import AGENT_MCP_BINDING_SCHEMA_VERSION
from .schema_versions import AGENT_TEAM_COLLABORATION_SCHEMA_VERSION
from .schema_versions import AGENT_SCHEMA_VERSION as CURRENT_AGENT_SCHEMA_VERSION
from .story_state import StoryStateError, StoryStateStore



AGENT_TASK_SUMMARY_SCHEMA_VERSION = 4


AGENT_TASK_BATCH_SCHEMA_VERSION = 5


AGENT_TASK_BATCH_CONTROL_SCHEMA_VERSION = 6


AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION = 7


AGENT_ATTEMPT_USAGE_SCHEMA_VERSION = 8


AGENT_EVENT_RECOVERY_SCHEMA_VERSION = 9


AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION = 10


AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION = 11


AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION = 12


AGENT_ANSWER_FEEDBACK_SCHEMA_VERSION = 13


# TA01: 作者对一批具体提案的采用确认必须是一条服务端记录，而不是路由 profile/规则。
AGENT_AUTHOR_CONFIRMATION_SCHEMA_VERSION = 14


# Long chapter output is assembled from independently validated, session-scoped
# candidate segments; the final canonical write still goes through write_chapter.
AGENT_CHAPTER_DRAFT_SCHEMA_VERSION = 15


AGENT_TRANSCRIPT_ARCHIVE_SCHEMA_VERSION = 16


AGENT_CONTEXT_COMPRESSION_REVISION_SCHEMA_VERSION = 17


AGENT_CONTEXT_COMPRESSION_RECEIPT_SCHEMA_VERSION = 18


AGENT_SUBMISSION_SCHEMA_VERSION = 19


AGENT_SUBMISSION_REQUEST_SCHEMA_VERSION = 20


AGENT_CONTEXT_STATE_SCHEMA_VERSION = 21


AGENT_CONTEXT_COMPRESSION_RETRY_SCHEMA_VERSION = 22


# 只读子任务（subagent 首版）：父任务与孩子的关系必须是一条持久事实，重复委派靠
# (parent_task_id, spawn_identity) 幂等，预算从父任务额度里预留。
AGENT_CHILD_RUN_SCHEMA_VERSION = 23


# 长任务业务映射（HA05 第 3 层）：章节草稿的每一步都要能指回产生它的那一跑，否则业务游标与
# run 游标就是两个各自推进的东西。
AGENT_DRAFT_PROVENANCE_SCHEMA_VERSION = 24


# 写作任务归属（作者 2026-10-17 决定）：草稿绑定 project_id + writing_task_id，session_id 只保留
# 创建/修改来源；同一草稿只有一个归属任务，跨会话续写靠作者显式指定任务，不按「最近」猜。
AGENT_DRAFT_WRITING_TASK_SCHEMA_VERSION = 25


# C4 工具输出截断（作者 2026-10-17 决定：B 新表 + W1 执行时定形）：超限工具结果的**原文**
# 单独放一张内容寻址表 —— 原文不进作者成果列表；随会话删除级联、随项目前缀扫描删除、
# 随 agent 库快照进备份。同一原件在同一会话里只存一份。
AGENT_TOOL_OUTPUT_SCHEMA_VERSION = 26


# HR01（R1）：只读子任务的**资料范围事实**必须成为持久事实 —— 「同一条孩子换个进程/迟到重新
# 领取，还按父任务那一刻的 POV/时点判」不能靠内存里的委派参数。事实无凭据、有界、带指纹。
AGENT_CHILD_SCOPE_FACT_SCHEMA_VERSION = 27


# HR03（R3）：准入要区分「原始请求的额度」与「实际批准/预留的额度」——否则同一次委派在额度被
# 消费/释放之后重放会被误判成「参数变了」。请求值只有落库才能证明。
AGENT_CHILD_BUDGET_REQUEST_SCHEMA_VERSION = 28

#: 29：子运行变成**独立持久对象**——自己的 run id / attempt 行（含 lease、fencing、
#: 自有 history/checkpoint 引用、逐 attempt 用量）、取消版本、根任务绑定与绝对期限。
#: 关系行继续是唯一准入 owner；执行身份另立对象，不再拿父 run id 拼字符串。
AGENT_CHILD_RUN_IDENTITY_SCHEMA_VERSION = 29

#: 30：根任务预算（一个持久的 `limit/used/outstanding_reserved` 账本）与预算预留/结算表。
#: 父自身、全部子代、重试/恢复/摘要共用同一根余额；预留先于外部派发，结算幂等。
AGENT_ROOT_BUDGET_SCHEMA_VERSION = 30

#: 31：子关系行绑定**策略版本**（首版策略随接纳固定；改策略不改写历史孩子）。
AGENT_CHILD_POLICY_VERSION_SCHEMA_VERSION = 31

#: 32（RB01）：子运行的**完整原始历史**归档。旧实现把 attempt 的 `history_json` 用
#: `bounded_value(..., 48_000)` 当成权威历史，实际只留了 7 条消息、末条结构也不完整。
#: 这一版把权威换到**子运行自己的**归档（owner = child run + attempt）：消息级、幂等、分块、
#: 带 head 指纹与完整性状态；attempt 行只留有界预览与引用。旧行（有 history、无归档）标
#: `legacy_incomplete`，不补造、不复活。
AGENT_CHILD_ARCHIVE_SCHEMA_VERSION = 32


#: 33：项目级 MCP grant。表只存授权与冻结的绑定事实，不存任何调用结果或秘密。
AGENT_MCP_BINDING_SCHEMA_VERSION = AGENT_MCP_BINDING_SCHEMA_VERSION

#: 34：会话级智能体团队协作状态与下线 8 张废弃多目标任务表。
AGENT_TEAM_COLLABORATION_SCHEMA_VERSION = AGENT_TEAM_COLLABORATION_SCHEMA_VERSION

#: 已废弃的多目标任务表，按外键依赖逆序清理。
OBSOLETE_TASK_TABLES: tuple[str, ...] = (
    "agent_v2_task_batch_controls",
    "agent_v2_task_batch_items",
    "agent_v2_task_batches",
    "agent_v2_task_sessions",
    "agent_v2_task_summaries",
    "agent_v2_task_decisions",
    "agent_v2_task_items",
    "agent_v2_tasks",
)


AGENT_SCHEMA_VERSION = CURRENT_AGENT_SCHEMA_VERSION


AGENT_EVENT_RECOVERY_PROTOCOL_VERSION = 1


AGENT_TASK_LINK_SCHEMA_VERSION = 3


def agent_task_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }


def ensure_agent_identity_table(connection: sqlite3.Connection) -> None:
    """Create Agent identities without a cross-database Story foreign key."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_profiles (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL DEFAULT 'Yanxu Story Agent',
            memory_revision INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_profiles_project "
        "ON agent_profiles(project_id, id)"
    )


def create_event_recovery_tables(connection: sqlite3.Connection) -> None:
    """Install project-scoped event watermarks and durable recovery projections."""

    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_sessions_project_id "
        "ON agent_v2_sessions(project_id, id)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_event_state (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            epoch TEXT NOT NULL,
            last_sequence INTEGER NOT NULL CHECK(last_sequence >= 0),
            earliest_replayable_sequence INTEGER NOT NULL CHECK(earliest_replayable_sequence >= 1),
            snapshot_watermark INTEGER NOT NULL DEFAULT 0 CHECK(snapshot_watermark >= 0),
            protocol_version INTEGER NOT NULL,
            cleanup_enabled INTEGER NOT NULL DEFAULT 0 CHECK(cleanup_enabled IN (0, 1)),
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_event_snapshots (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            epoch TEXT NOT NULL,
            snapshot_schema_version INTEGER NOT NULL,
            watermark INTEGER NOT NULL CHECK(watermark >= 0),
            projection_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_event_snapshots_watermark "
        "ON agent_v2_event_snapshots(project_id, session_id, watermark)"
    )


def create_task_session_indexes(connection: sqlite3.Connection) -> None:
    """Enforce request and logical link uniqueness, including nullable item links."""

    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_request
        ON agent_v2_task_sessions(project_id, request_id)"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_task_scope
        ON agent_v2_task_sessions(project_id, task_id, session_id)
        WHERE item_id IS NULL"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_item_scope
        ON agent_v2_task_sessions(project_id, task_id, item_id, session_id)
        WHERE item_id IS NOT NULL"""
    )


def create_task_summary_indexes(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_summaries_request
        ON agent_v2_task_summaries(project_id, request_id)"""
    )


def create_task_decision_indexes(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_decisions_request
        ON agent_v2_task_decisions(project_id, request_id)"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_task_decisions_accept_request
        ON agent_v2_task_decisions(project_id, accept_request_id)
        WHERE accept_request_id IS NOT NULL"""
    )


def create_child_run_tables(connection: sqlite3.Connection) -> None:
    """Install the parent/child relation for read-only delegated analysis (one level)."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_child_runs (
            child_run_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            parent_turn_id TEXT NOT NULL,
            parent_attempt_id TEXT NOT NULL,
            parent_run_id TEXT NOT NULL,
            parent_task_id TEXT NOT NULL,
            spawn_identity TEXT NOT NULL,
            call_id TEXT NOT NULL,
            model_action_id TEXT NOT NULL DEFAULT '',
            profile TEXT NOT NULL,
            depth INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'planned',
            instruction TEXT NOT NULL,
            material_refs_json TEXT NOT NULL DEFAULT '[]',
            tools_json TEXT NOT NULL DEFAULT '[]',
            dropped_tools_json TEXT NOT NULL DEFAULT '[]',
            dependency_tools_json TEXT NOT NULL DEFAULT '{}',
            result_schema_json TEXT NOT NULL DEFAULT '{}',
            options_json TEXT NOT NULL DEFAULT '{}',
            scope_fact_json TEXT NOT NULL DEFAULT '',
            scope_fingerprint TEXT NOT NULL DEFAULT '',
            run_id TEXT NOT NULL DEFAULT '',
            root_task_id TEXT NOT NULL DEFAULT '',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            current_attempt_id TEXT NOT NULL DEFAULT '',
            fence INTEGER NOT NULL DEFAULT 0,
            cancel_version INTEGER NOT NULL DEFAULT 0,
            deadline_at TEXT NOT NULL DEFAULT '',
            policy_version TEXT NOT NULL DEFAULT '',
            budget_requested REAL NOT NULL DEFAULT 0,
            budget_unit TEXT NOT NULL DEFAULT 'model_requests',
            budget_reserved REAL NOT NULL DEFAULT 0,
            budget_used REAL NOT NULL DEFAULT 0,
            result_json TEXT,
            result_source_json TEXT,
            result_version_json TEXT,
            error_code TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, child_run_id),
            UNIQUE(project_id, parent_task_id, spawn_identity),
            FOREIGN KEY(parent_turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_child_runs_parent "
        "ON agent_v2_child_runs(project_id, parent_turn_id, created_at)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_child_runs_status "
        "ON agent_v2_child_runs(project_id, status)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_child_attempts (
            attempt_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            child_run_id TEXT NOT NULL,
            attempt_no INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'running',
            worker_id TEXT NOT NULL DEFAULT '',
            lease_token TEXT NOT NULL DEFAULT '',
            lease_expires_at TEXT NOT NULL DEFAULT '',
            fence INTEGER NOT NULL DEFAULT 0,
            usage_json TEXT,
            history_json TEXT,
            checkpoint_json TEXT,
            error_code TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE(project_id, child_run_id, attempt_no),
            FOREIGN KEY(child_run_id) REFERENCES agent_v2_child_runs(child_run_id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_child_attempts_run "
        "ON agent_v2_child_attempts(project_id, child_run_id, attempt_no)"
    )


def create_child_archive_tables(connection: sqlite3.Connection) -> None:
    """子运行的原始历史归档（RB01）：owner 是 (child_run, attempt)，不是父 session。

    为什么另立两张表而不是复用 `agent_v2_transcript_*`：那两张表的 owner 是
    `session_id`，而孩子**共用**父会话 —— 直接写进去就等于把子消息混进父对话流，
    还会让父子争抢同一个 session head（CAS 冲突）。列/分块/hash 的形状与父侧一致，
    编解码复用同一份 `_normalize_transcript_entry`，不是第二套 codec。
    """

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_child_transcript_entries (
            project_id TEXT NOT NULL,
            child_run_id TEXT NOT NULL,
            attempt_id TEXT NOT NULL,
            entry_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            source_locator TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            tool_call_id TEXT,
            payload_json TEXT NOT NULL DEFAULT '',
            payload_bytes INTEGER NOT NULL DEFAULT 0,
            payload_sha256 TEXT NOT NULL DEFAULT '',
            chunk_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            PRIMARY KEY (project_id, child_run_id, attempt_id, entry_id)
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_child_transcript_sequence "
        "ON agent_v2_child_transcript_entries(project_id, child_run_id, attempt_id, sequence)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_child_transcript_chunks (
            project_id TEXT NOT NULL,
            child_run_id TEXT NOT NULL,
            attempt_id TEXT NOT NULL,
            entry_id TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            payload BLOB NOT NULL,
            payload_bytes INTEGER NOT NULL,
            payload_sha256 TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (project_id, child_run_id, attempt_id, entry_id, chunk_index)
        )"""
    )


def create_child_artifact_grant_tables(connection: sqlite3.Connection) -> None:
    """工具结果原文的**签发/授权**关系（RB02）：内容 hash 不是授权凭据。

    为什么不能只看 `agent_v2_tool_outputs`：那张表按 `(project, session, artifact)` 存字节，而孩子与
    父共用 session —— 「这条字节在这个会话里存在」不等于「这个孩子可以读它」。所以每一笔原文落地都
    记一条 owner：父侧工具结果记 `owner_kind='session'`（它本来就是父会话自己的东西），孩子侧记
    `owner_kind='child'` 并记录 child run / attempt / call / 工具名 / 范围指纹 / 来源版本。
    读取时按 owner 核验，不把 hash 当通行证；同一份字节可以被两个 owner 分别引用，**授权不合并**。
    """

    create_child_run_tables(connection)
    create_tool_output_tables(connection)
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_child_artifact_grants (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            artifact_id TEXT NOT NULL,
            owner_kind TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            child_run_id TEXT NOT NULL DEFAULT '',
            attempt_id TEXT NOT NULL DEFAULT '',
            call_id TEXT NOT NULL DEFAULT '',
            tool_name TEXT NOT NULL DEFAULT '',
            scope_fingerprint TEXT NOT NULL DEFAULT '',
            source_version TEXT NOT NULL DEFAULT '',
            char_length INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            PRIMARY KEY (project_id, session_id, artifact_id, owner_kind, owner_id)
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_child_artifact_grants_run "
        "ON agent_v2_child_artifact_grants(project_id, child_run_id, artifact_id)"
    )
    # 旧数据：这一版之前的原文只能按原来的会话隔离读。回填 `session` owner 保持旧行为
    # （"首次启动允许继续查看已存结果"），但**不**给任何孩子发授权 —— 旧引用不会变成新的读权限。
    connection.execute(
        """INSERT OR IGNORE INTO agent_v2_child_artifact_grants
               (project_id, session_id, artifact_id, owner_kind, owner_id, char_length, created_at)
           SELECT project_id, session_id, artifact_id, 'session', session_id, char_length, created_at
           FROM agent_v2_tool_outputs"""
    )


def migrate_child_archive(connection: sqlite3.Connection) -> None:
    """32：建子归档表、给 attempt 加归档 head/完整性列，并把旧历史如实标成不完整。

    旧 attempt 只有 `history_json`（可能已被 48K 裁过），没有归档 —— 它**不**被当成完整历史：
    `archive_complete = 0` 且原因写 `legacy_incomplete`。不补造、不重跑、不把旧预览当权威。
    """

    create_child_run_tables(connection)
    create_child_archive_tables(connection)
    create_child_artifact_grant_tables(connection)
    attempt_columns = {
        str(row[1])
        for row in connection.execute('PRAGMA table_info("agent_v2_child_attempts")').fetchall()
    }
    additions = {
        "archive_head_revision": "INTEGER NOT NULL DEFAULT 0",
        "archive_committed_sequence": "INTEGER NOT NULL DEFAULT 0",
        "archive_head_sha256": "TEXT NOT NULL DEFAULT ''",
        "archive_entry_count": "INTEGER NOT NULL DEFAULT 0",
        "archive_complete": "INTEGER NOT NULL DEFAULT 0",
        "archive_incomplete_reason": "TEXT NOT NULL DEFAULT ''",
        "history_preview_truncated": "INTEGER NOT NULL DEFAULT 0",
        #: RB02：读回依赖的机器可读来源理由（旧行回填空对象）。
        "dependency_tools_json": "TEXT NOT NULL DEFAULT '{}'",
    }
    for name, ddl in additions.items():
        if name not in attempt_columns:
            connection.execute(f"ALTER TABLE agent_v2_child_attempts ADD COLUMN {name} {ddl}")
    _ensure_child_runs_dependency_tools_column(connection)
    connection.execute(
        """UPDATE agent_v2_child_attempts
        SET archive_complete = 0,
            archive_incomplete_reason = CASE
                WHEN archive_incomplete_reason != '' THEN archive_incomplete_reason
                ELSE 'legacy_incomplete'
            END
        WHERE archive_entry_count = 0
          AND COALESCE(history_json, '') NOT IN ('', '[]', 'null')"""
    )
    connection.execute(
        """UPDATE agent_v2_child_attempts
        SET archive_complete = 1
        WHERE archive_entry_count = 0
          AND COALESCE(history_json, '') IN ('', '[]', 'null')"""
    )


def create_mcp_binding_tables(connection: sqlite3.Connection) -> None:
    """33：项目级 MCP grant。

    一行 = 一个项目对一个外部服务（`server_id`）的授权：是否启用、工具级绑定、明确的
    效果声明与 policy revision。它**不是** operation 账本，也不存秘密、连接或调用结果；
    服务被删除时只把 `enabled` 置 0 并把 `revision` 推进一步，历史行与冻结绑定都保留。
    """

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_v2_mcp_bindings (
            project_id TEXT NOT NULL,
            server_id TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 1,
            policy_revision TEXT NOT NULL DEFAULT '1',
            bindings_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (project_id, server_id)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_mcp_bindings_server "
        "ON agent_v2_mcp_bindings(project_id, server_id)"
    )


def migrate_mcp_binding(connection: sqlite3.Connection) -> None:
    """32 → 33：只建新表，不改既有列、不重写旧行。"""

    create_mcp_binding_tables(connection)


def migrate_team_collaboration_and_drop_legacy_tasks(connection: sqlite3.Connection) -> None:
    """33 → 34：为会话表补上团队协作开关与来源列，并清理 8 张废弃多目标任务表。"""

    session_columns = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(agent_v2_sessions)").fetchall()
    }
    if "team_collaboration_enabled" not in session_columns:
        connection.execute(
            "ALTER TABLE agent_v2_sessions "
            "ADD COLUMN team_collaboration_enabled INTEGER NOT NULL DEFAULT 0"
        )
    if "team_collaboration_source" not in session_columns:
        connection.execute(
            "ALTER TABLE agent_v2_sessions "
            "ADD COLUMN team_collaboration_source TEXT NOT NULL DEFAULT 'none'"
        )
    for table in OBSOLETE_TASK_TABLES:
        connection.execute(f'DROP TABLE IF EXISTS "{table}"')


def migrate_child_run_identity(connection: sqlite3.Connection) -> None:
    """29：把旧关系行增量升级成「独立运行对象」，并按证据回填 attempt。

    三条纪律：

    * 新增列/表幂等，可重入；
    * 旧行的 `run_id` 用**它自己的** child id 确定性回填（绝不拼父 id）；旧 attempt
      id 同理，重复迁移只会是同一条；
    * 缺证据的旧 `running/unknown` **不洗回 `planned`**：给它们落一条
      `outcome_unknown` 的 legacy attempt（保留旧用量），以后要重做只能在同一 child 下
      新建 attempt。
    """

    create_child_run_tables(connection)
    child_run_columns = {
        str(row[1])
        for row in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
    }
    additions = {
        "run_id": "TEXT NOT NULL DEFAULT ''",
        "root_task_id": "TEXT NOT NULL DEFAULT ''",
        "attempt_count": "INTEGER NOT NULL DEFAULT 0",
        "current_attempt_id": "TEXT NOT NULL DEFAULT ''",
        "fence": "INTEGER NOT NULL DEFAULT 0",
        "cancel_version": "INTEGER NOT NULL DEFAULT 0",
        "deadline_at": "TEXT NOT NULL DEFAULT ''",
    }
    for name, ddl in additions.items():
        if name not in child_run_columns:
            connection.execute(f"ALTER TABLE agent_v2_child_runs ADD COLUMN {name} {ddl}")
    connection.execute(
        "UPDATE agent_v2_child_runs SET run_id = 'childrun_' || child_run_id WHERE run_id = ''"
    )
    connection.execute(
        "UPDATE agent_v2_child_runs SET root_task_id = parent_task_id WHERE root_task_id = ''"
    )
    rows = connection.execute(
        "SELECT child_run_id, status, budget_used, error_code, created_at, updated_at "
        "FROM agent_v2_child_runs WHERE attempt_count = 0 AND current_attempt_id = ''"
    ).fetchall()
    for row in rows:
        child_run_id = str(row["child_run_id"])
        status = str(row["status"])
        if status == "planned":
            # 还没人领过：不造证据。
            continue
        attempt_id = f"childattempt_legacy_{child_run_id}"
        attempt_status = status if status in {
            "succeeded", "failed", "cancelled", "outcome_unknown",
        } else "outcome_unknown"
        usage = None
        used = float(row["budget_used"] or 0.0)
        if used > 0:
            usage = json.dumps({"model_requests": used}, ensure_ascii=False)
        completed_at = str(row["updated_at"]) if attempt_status != "running" else None
        connection.execute(
            """INSERT OR IGNORE INTO agent_v2_child_attempts
            (attempt_id, project_id, child_run_id, attempt_no, status, worker_id,
             lease_token, lease_expires_at, fence, usage_json, history_json, checkpoint_json,
             error_code, created_at, updated_at, completed_at)
            SELECT ?, project_id, child_run_id, 1, ?, '', '', '', 1, ?, NULL, NULL, ?, ?, ?, ?
            FROM agent_v2_child_runs WHERE child_run_id = ?""",
            (
                attempt_id, attempt_status, usage, str(row["error_code"] or ""),
                str(row["created_at"]), str(row["updated_at"]), completed_at, child_run_id,
            ),
        )
        connection.execute(
            "UPDATE agent_v2_child_runs SET attempt_count = 1, current_attempt_id = ?, fence = 1 "
            "WHERE child_run_id = ? AND attempt_count = 0 AND current_attempt_id = ''",
            (attempt_id, child_run_id),
        )


def create_root_budget_tables(connection: sqlite3.Connection) -> None:
    """根任务预算与预留：一个根一份余额，每次派发前预留，结算幂等。"""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_root_budgets (
            project_id TEXT NOT NULL,
            root_task_id TEXT NOT NULL,
            unit TEXT NOT NULL DEFAULT 'model_requests',
            limit_amount REAL NOT NULL,
            used REAL NOT NULL DEFAULT 0,
            outstanding_reserved REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, root_task_id, unit)
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_budget_reservations (
            reservation_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            root_task_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            unit TEXT NOT NULL DEFAULT 'model_requests',
            amount REAL NOT NULL,
            state TEXT NOT NULL DEFAULT 'reserved',
            settled_amount REAL,
            dispatch_identity TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, dispatch_identity)
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_budget_reservations_root "
        "ON agent_v2_budget_reservations(project_id, root_task_id, created_at)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_budget_reservations_state "
        "ON agent_v2_budget_reservations(project_id, root_task_id, state)"
    )


def migrate_child_policy_version(connection: sqlite3.Connection) -> None:
    """31：给关系行加策略版本列。旧行保持空串 = 「策略版本未知」，不冒充当前策略。"""

    columns = {
        str(row[1])
        for row in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
    }
    if "policy_version" not in columns:
        connection.execute(
            "ALTER TABLE agent_v2_child_runs ADD COLUMN policy_version TEXT NOT NULL DEFAULT ''"
        )


def migrate_root_budget(connection: sqlite3.Connection) -> None:
    """30：建根预算表；已有父子关系行的预留不改写（新账本从空开始，旧预留仍按原有列可见）。"""

    create_root_budget_tables(connection)


def create_task_batch_tables(connection: sqlite3.Connection) -> None:
    """Install project-scoped batch/item bindings to existing Agent attempts."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_task_batches (
            batch_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'planned',
            control_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, batch_id),
            UNIQUE(project_id, request_id),
            FOREIGN KEY(project_id, task_id)
                REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_task_batch_items (
            batch_item_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            ordinal INTEGER NOT NULL,
            turn_id TEXT,
            attempt_id TEXT,
            run_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, batch_item_id),
            UNIQUE(project_id, batch_id, item_id),
            UNIQUE(project_id, batch_id, ordinal),
            UNIQUE(project_id, turn_id),
            UNIQUE(project_id, attempt_id),
            FOREIGN KEY(project_id, batch_id)
                REFERENCES agent_v2_task_batches(project_id, batch_id) ON DELETE CASCADE,
            FOREIGN KEY(project_id, task_id, item_id)
                REFERENCES agent_v2_task_items(project_id, task_id, item_id) ON DELETE CASCADE,
            FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE SET NULL,
            FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE SET NULL
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_batches_task "
        "ON agent_v2_task_batches(project_id, task_id, created_at, batch_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_batch_items_order "
        "ON agent_v2_task_batch_items(project_id, batch_id, ordinal, batch_item_id)"
    )


def create_task_batch_control_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_task_batch_controls (
            control_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            action TEXT NOT NULL CHECK(action IN ('pause', 'resume')),
            expected_control_version INTEGER NOT NULL,
            result_control_version INTEGER NOT NULL,
            result_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(project_id, control_id),
            UNIQUE(project_id, batch_id, request_id),
            FOREIGN KEY(project_id, batch_id)
                REFERENCES agent_v2_task_batches(project_id, batch_id) ON DELETE CASCADE
        )"""
    )


def create_context_compression_tables(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_context_compressions (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN (
                'running', 'preview_ready', 'failed', 'canceled', 'outcome_unknown', 'confirmed'
            )),
            source_history_fingerprint TEXT NOT NULL,
            covered_history_fingerprint TEXT NOT NULL,
            scope_fingerprint TEXT NOT NULL,
            covered_message_count INTEGER NOT NULL CHECK(covered_message_count >= 0),
            expected_checkpoint_version INTEGER NOT NULL CHECK(expected_checkpoint_version >= 0),
            summary_text TEXT NOT NULL DEFAULT '',
            error_code TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, operation_id),
            UNIQUE(project_id, session_id, operation_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )

    if "agent_v2_task_batch_controls" in agent_task_tables(connection):
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_batch_controls_batch "
            "ON agent_v2_task_batch_controls(project_id, batch_id, created_at, control_id)"
        )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_context_compressions_session "
        "ON agent_v2_context_compressions(project_id, session_id, created_at, operation_id)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_context_checkpoints (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            version INTEGER NOT NULL CHECK(version >= 1),
            summary_text TEXT NOT NULL CHECK(length(summary_text) BETWEEN 1 AND 24000),
            source_history_fingerprint TEXT NOT NULL,
            covered_history_fingerprint TEXT NOT NULL,
            covered_message_count INTEGER NOT NULL CHECK(covered_message_count >= 0),
            scope_fingerprint TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(project_id, session_id, operation_id)
                REFERENCES agent_v2_context_compressions(project_id, session_id, operation_id)
                ON DELETE CASCADE
        )"""
    )


def create_context_compression_revision_tables(connection: sqlite3.Connection) -> None:
    """Install the immutable revision ledger behind the active compression pointer."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_context_compression_revisions (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            version INTEGER NOT NULL CHECK(version >= 1),
            operation_id TEXT NOT NULL,
            parent_version INTEGER CHECK(parent_version IS NULL OR parent_version < version),
            request_hash TEXT NOT NULL,
            algorithm_version INTEGER NOT NULL CHECK(algorithm_version >= 0),
            chunker_version INTEGER NOT NULL CHECK(chunker_version >= 0),
            summary_text TEXT NOT NULL CHECK(length(summary_text) BETWEEN 1 AND 24000),
            summary_sha256 TEXT NOT NULL CHECK(length(summary_sha256) = 64),
            source_history_fingerprint TEXT NOT NULL,
            covered_history_fingerprint TEXT NOT NULL,
            covered_message_count INTEGER NOT NULL CHECK(covered_message_count >= 0),
            scope_fingerprint TEXT NOT NULL,
            summary_usage_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, version),
            UNIQUE(project_id, operation_id),
            FOREIGN KEY(project_id, session_id, operation_id)
                REFERENCES agent_v2_context_compressions(project_id, session_id, operation_id)
                ON DELETE CASCADE,
            FOREIGN KEY(project_id, session_id, parent_version)
                REFERENCES agent_v2_context_compression_revisions(project_id, session_id, version)
                ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_context_compression_revisions_session "
        "ON agent_v2_context_compression_revisions(project_id, session_id, version)"
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS agent_v2_context_compression_revisions_immutable
        BEFORE UPDATE ON agent_v2_context_compression_revisions
        BEGIN SELECT RAISE(ABORT, 'immutable compression revision'); END"""
    )


def create_agent_submission_tables(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_submissions (
            submission_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            request_hash TEXT NOT NULL CHECK(length(request_hash) = 64),
            status TEXT NOT NULL CHECK(status IN (
                'waiting_predecessor', 'preparing', 'compacting', 'queued',
                'failed', 'canceled', 'outcome_unknown'
            )),
            turn_id TEXT,
            preparation_attempt INTEGER NOT NULL DEFAULT 1 CHECK(preparation_attempt >= 1),
            worker_id TEXT NOT NULL DEFAULT '',
            lease_token TEXT NOT NULL DEFAULT '',
            lease_expires_at TEXT NOT NULL DEFAULT '',
            error_code TEXT NOT NULL DEFAULT '',
            error_message TEXT NOT NULL DEFAULT '',
            request_payload_json TEXT NOT NULL DEFAULT '{}',
            scope_snapshot_json TEXT NOT NULL DEFAULT '{}',
            policy_snapshot_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(project_id, session_id, request_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_submissions_status_lease "
        "ON agent_v2_submissions(project_id, status, lease_expires_at, created_at)"
    )


def backfill_context_compression_revisions(connection: sqlite3.Connection) -> None:
    """Preserve each pre-v17 active checkpoint as a legacy immutable revision."""

    legacy_usage = json.dumps(
        {"measurement_source": "unreported", "legacy_unknown": True},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    connection.execute(
        "UPDATE agent_v2_context_compressions SET summary_usage_json = ? "
        "WHERE summary_usage_json IS NULL OR summary_usage_json = '{}'",
        (legacy_usage,),
    )
    rows = connection.execute(
        """SELECT checkpoint.project_id, checkpoint.session_id, checkpoint.version,
                  checkpoint.summary_text, checkpoint.source_history_fingerprint,
                  checkpoint.covered_history_fingerprint, checkpoint.covered_message_count,
                  checkpoint.scope_fingerprint, checkpoint.operation_id,
                  checkpoint.updated_at, operation.request_hash, operation.summary_usage_json
           FROM agent_v2_context_checkpoints AS checkpoint
           JOIN agent_v2_context_compressions AS operation
             ON operation.project_id = checkpoint.project_id
            AND operation.session_id = checkpoint.session_id
            AND operation.operation_id = checkpoint.operation_id
           ORDER BY checkpoint.project_id, checkpoint.session_id"""
    ).fetchall()
    for row in rows:
        summary = str(row["summary_text"] or "")
        connection.execute(
            """INSERT OR IGNORE INTO agent_v2_context_compression_revisions(
                project_id, session_id, version, operation_id, parent_version, request_hash,
                algorithm_version, chunker_version, summary_text, summary_sha256,
                source_history_fingerprint, covered_history_fingerprint,
                covered_message_count, scope_fingerprint, summary_usage_json, created_at
            ) VALUES (?, ?, ?, ?, NULL, ?, 0, 0, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                row["project_id"], row["session_id"], int(row["version"]),
                row["operation_id"], row["request_hash"], summary,
                hashlib.sha256(summary.encode("utf-8")).hexdigest(),
                row["source_history_fingerprint"], row["covered_history_fingerprint"],
                int(row["covered_message_count"]), row["scope_fingerprint"],
                row["summary_usage_json"] or legacy_usage, row["updated_at"],
            ),
        )
def create_session_knowledge_tables(connection: sqlite3.Connection) -> None:
    """Install per-session continuation summaries and rebuildable history search."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_session_summaries (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            source_turn_id TEXT NOT NULL,
            scope_fingerprint TEXT NOT NULL,
            summary_text TEXT NOT NULL CHECK(length(summary_text) BETWEEN 1 AND 8000),
            summary_sha256 TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_history_messages (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            speaker TEXT NOT NULL CHECK(speaker IN ('user', 'assistant')),
            content TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, turn_id, speaker),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_history_messages_turn "
        "ON agent_v2_history_messages(project_id, session_id, turn_id, speaker)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_history_terms (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            speaker TEXT NOT NULL CHECK(speaker IN ('user', 'assistant')),
            term TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, turn_id, speaker, term),
            FOREIGN KEY(project_id, session_id, turn_id, speaker)
                REFERENCES agent_v2_history_messages(project_id, session_id, turn_id, speaker)
                ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_history_terms_lookup "
        "ON agent_v2_history_terms(project_id, term, session_id, turn_id, speaker)"
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_history_index_state (
            project_id TEXT PRIMARY KEY,
            mode TEXT NOT NULL CHECK(mode IN ('fts5', 'sqlite_bigrams')),
            needs_rebuild INTEGER NOT NULL DEFAULT 1 CHECK(needs_rebuild IN (0, 1)),
            updated_at TEXT NOT NULL
        )"""
    )
    mode = "fts5"
    try:
        connection.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS agent_v2_history_search_fts USING fts5(
                project_id UNINDEXED,
                session_id UNINDEXED,
                turn_id UNINDEXED,
                speaker UNINDEXED,
                terms,
                tokenize='unicode61 remove_diacritics 2'
            )"""
        )
        connection.execute("SELECT 1 FROM agent_v2_history_search_fts LIMIT 0")
    except sqlite3.OperationalError:
        mode = "sqlite_bigrams"
    now = _now()
    projects = connection.execute(
        "SELECT DISTINCT project_id FROM agent_v2_sessions ORDER BY project_id"
    ).fetchall()
    for row in projects:
        connection.execute(
            """INSERT INTO agent_v2_history_index_state(project_id, mode, needs_rebuild, updated_at)
            VALUES (?, ?, 1, ?) ON CONFLICT(project_id) DO NOTHING""",
            (str(row[0]), mode, now),
        )


def create_context_preparation_tables(connection: sqlite3.Connection) -> None:
    """Persist bounded author-reviewed context bundles until they are submitted."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_context_preparations (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            preparation_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            input_fingerprint TEXT NOT NULL,
            source_generation TEXT,
            memory_revision INTEGER NOT NULL,
            bundle_json TEXT NOT NULL,
            dependencies_json TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, preparation_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_context_preparations_expiry "
        "ON agent_v2_context_preparations(project_id, session_id, expires_at, created_at)"
    )


def create_answer_feedback_tables(connection: sqlite3.Connection) -> None:
    """Persist author ratings against the exact successful attempt they reviewed."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_answer_feedback (
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            attempt_id TEXT NOT NULL,
            rating TEXT NOT NULL CHECK (rating IN ('up', 'down')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, attempt_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
            FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_answer_feedback_session "
        "ON agent_v2_answer_feedback(project_id, session_id, updated_at, attempt_id)"
    )
def create_author_confirmation_tables(connection: sqlite3.Connection) -> None:
    """Persist a server-recorded author confirmation for one exact adoption scope.

    The row is written from the author's own message (resolved against this
    session's pending proposals), never from model output. The execution
    gateway reads it instead of trusting a routing profile or rule id.
    """

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_author_confirmations (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            attempt_id TEXT NOT NULL,
            action TEXT NOT NULL,
            scope_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            UNIQUE(project_id, turn_id, action),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
            FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_author_confirmations_turn "
        "ON agent_v2_author_confirmations(project_id, turn_id, action, status)"
    )


#: `agent_v2_tool_outputs` 的完整列集（`preflight` 用它区分"迁移中途崩掉"与"完整但版本号被调低"）。
_TOOL_OUTPUT_COLUMNS = frozenset({
    "artifact_id", "project_id", "session_id", "turn_id", "content", "media_type",
    "content_sha256", "byte_length", "char_length", "source_call_id", "source_tool_name", "created_at",
})


#: `agent_v2_child_attempts` 的 RB01 归档列（preflight 用它区分"迁移跑到一半"与"完整但版本号被调低"）。
_CHILD_ARCHIVE_COLUMNS = frozenset(
    {
        "archive_head_revision",
        "archive_committed_sequence",
        "archive_head_sha256",
        "archive_entry_count",
        "archive_complete",
        "archive_incomplete_reason",
        "history_preview_truncated",
    }
)


def create_tool_output_tables(connection: sqlite3.Connection) -> None:
    """C4 原文表：内容寻址、按 (project, session) 隔离、随会话删除级联。

    `PRIMARY KEY(project_id, session_id, artifact_id)` 是隔离的**结构**保证：读取时只可能命中
    本会话那一行，跨项目/跨会话的 ref 在这台 store 里就是「没有这个 id」——不靠额外判断。
    `turn_id` 只作来源与诊断，不参与主键（同一份原文可以被同一会话的多个回合引用）。
    """

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_tool_outputs (
            artifact_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL DEFAULT '',
            content BLOB NOT NULL,
            media_type TEXT NOT NULL DEFAULT 'text/plain',
            content_sha256 TEXT NOT NULL,
            byte_length INTEGER NOT NULL,
            char_length INTEGER NOT NULL,
            source_call_id TEXT NOT NULL DEFAULT '',
            source_tool_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, session_id, artifact_id),
            FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_tool_outputs_session "
        "ON agent_v2_tool_outputs(project_id, session_id, created_at)"
    )


def create_chapter_draft_tables(connection: sqlite3.Connection) -> None:
    """Install project/session-scoped candidate storage for segmented chapters."""

    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_chapter_drafts (
            draft_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            chapter_id TEXT NOT NULL,
            expected_revision_id TEXT NOT NULL DEFAULT '',
            base_content_fingerprint TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'building'
                CHECK(status IN ('building', 'ready', 'applied', 'stale')),
            segment_count INTEGER NOT NULL DEFAULT 0
                CHECK(segment_count BETWEEN 0 AND 40),
            content_sha256 TEXT NOT NULL DEFAULT '',
            content_chars INTEGER NOT NULL DEFAULT 0
                CHECK(content_chars BETWEEN 0 AND 200000),
            applied_operation_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(project_id, draft_id),
            FOREIGN KEY(project_id, session_id)
                REFERENCES agent_v2_sessions(project_id, id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS agent_v2_chapter_draft_segments (
            project_id TEXT NOT NULL,
            draft_id TEXT NOT NULL,
            segment_index INTEGER NOT NULL CHECK(segment_index BETWEEN 1 AND 40),
            content TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            content_chars INTEGER NOT NULL CHECK(content_chars BETWEEN 1 AND 5000),
            created_at TEXT NOT NULL,
            PRIMARY KEY(project_id, draft_id, segment_index),
            FOREIGN KEY(project_id, draft_id)
                REFERENCES agent_v2_chapter_drafts(project_id, draft_id) ON DELETE CASCADE
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_v2_chapter_drafts_session "
        "ON agent_v2_chapter_drafts(project_id, session_id, status, updated_at)"
    )


def preflight_task_schema(connection: sqlite3.Connection) -> int:
    """Reject an unknown/partial task schema before Agent initialization writes."""

    tables = agent_task_tables(connection)
    task_tables = {
        "agent_v2_tasks",
        "agent_v2_task_items",
        "agent_v2_task_sessions",
        "agent_v2_task_summaries",
        "agent_v2_task_decisions",
    }
    batch_tables = {"agent_v2_task_batches", "agent_v2_task_batch_items"}
    batch_control_table = "agent_v2_task_batch_controls"
    event_recovery_tables = {"agent_v2_event_state", "agent_v2_event_snapshots"}
    compression_tables = {"agent_v2_context_compressions", "agent_v2_context_checkpoints"}
    compression_revision_table = "agent_v2_context_compression_revisions"
    submission_table = "agent_v2_submissions"
    session_knowledge_tables = {
        "agent_v2_session_summaries",
        "agent_v2_history_messages",
        "agent_v2_history_terms",
        "agent_v2_history_index_state",
    }
    context_preparation_tables = {"agent_v2_context_preparations"}
    answer_feedback_tables = {"agent_v2_answer_feedback"}
    author_confirmation_tables = {"agent_v2_author_confirmations"}
    chapter_draft_tables = {
        "agent_v2_chapter_drafts",
        "agent_v2_chapter_draft_segments",
    }
    transcript_archive_tables = {
        "agent_v2_transcript_entries",
        "agent_v2_transcript_chunks",
        "agent_v2_transcript_snapshots",
    }
    if "agent_v2_schema_meta" not in tables:
        if (
            task_tables | event_recovery_tables | compression_tables
            | session_knowledge_tables | context_preparation_tables | answer_feedback_tables
                    | author_confirmation_tables | chapter_draft_tables
                    | {compression_revision_table, submission_table}
        ) & tables:
            raise StoryStateError("Agent task schema marker is missing; refusing to modify this database")
        return 1  # The pre-N Agent v2 schema was unversioned and is treated as v1.

    columns = {
        str(row[1])
        for row in connection.execute('PRAGMA table_info("agent_v2_schema_meta")').fetchall()
    }
    if not {"id", "schema_version"}.issubset(columns):
        raise StoryStateError("Agent schema metadata is invalid")
    row = connection.execute(
        "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
    ).fetchone()
    if row is None:
        raise StoryStateError("Agent schema metadata is incomplete")
    try:
        version = int(row[0])
    except (TypeError, ValueError) as exc:
        raise StoryStateError("Agent schema metadata is invalid") from exc
    if version < 1 or version > AGENT_SCHEMA_VERSION:
        raise StoryStateError(
            f"unsupported Agent schema version: {version} (supported: {AGENT_SCHEMA_VERSION})"
        )
    if version < AGENT_EVENT_RECOVERY_SCHEMA_VERSION and event_recovery_tables & tables:
        raise StoryStateError("Agent event recovery schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION and compression_tables & tables:
        raise StoryStateError("Agent context compression schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CONTEXT_COMPRESSION_REVISION_SCHEMA_VERSION and compression_revision_table in tables:
        raise StoryStateError("Agent context compression revision schema is partially upgraded; refusing to modify this database")
    if version < AGENT_SUBMISSION_SCHEMA_VERSION and submission_table in tables:
        raise StoryStateError("Agent submission schema is partially upgraded; refusing to modify this database")
    if version < AGENT_SUBMISSION_REQUEST_SCHEMA_VERSION and submission_table in tables:
        submission_columns = {
            str(row[1])
            for row in connection.execute(f'PRAGMA table_info("{submission_table}")').fetchall()
        }
        submission_request_columns = {
            "request_payload_json", "scope_snapshot_json", "policy_snapshot_json",
        }
        present_submission_request_columns = submission_request_columns & submission_columns
        if present_submission_request_columns and present_submission_request_columns != submission_request_columns:
            raise StoryStateError("Agent submission request schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CONTEXT_STATE_SCHEMA_VERSION and "agent_v2_event_state" in tables:
        event_state_columns = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_event_state")').fetchall()
        }
        if "context_state_json" in event_state_columns:
            raise StoryStateError("Agent context state schema is partially upgraded; refusing to modify this database")
    if version < AGENT_DRAFT_WRITING_TASK_SCHEMA_VERSION and "agent_v2_chapter_drafts" in tables:
        draft_columns = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_chapter_drafts")').fetchall()
        }
        if {"writing_task_id", "draft_version"} & draft_columns:
            raise StoryStateError(
                "Agent chapter draft writing-task schema is partially upgraded; refusing to modify this database"
            )
    if version < AGENT_DRAFT_PROVENANCE_SCHEMA_VERSION and "agent_v2_chapter_draft_segments" in tables:
        segment_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_draft_segments")'
            ).fetchall()
        }
        if {"turn_id", "attempt_id", "operation_id"} & segment_columns:
            raise StoryStateError(
                "Agent chapter draft provenance schema is partially upgraded; refusing to modify this database"
            )
    if version < AGENT_CHILD_RUN_SCHEMA_VERSION and "agent_v2_child_runs" in tables:
        raise StoryStateError("Agent child run schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CONTEXT_COMPRESSION_RETRY_SCHEMA_VERSION and "agent_v2_context_compressions" in tables:
        compression_columns = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_context_compressions")').fetchall()
        }
        if "retry_of_operation_id" in compression_columns:
            raise StoryStateError("Agent context compression retry schema is partially upgraded; refusing to modify this database")
    if version >= AGENT_CONTEXT_STATE_SCHEMA_VERSION:
        event_state_columns = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_event_state")').fetchall()
        }
        if "context_state_json" not in event_state_columns:
            raise StoryStateError("Agent context state schema is incomplete")
    if version < AGENT_CHILD_SCOPE_FACT_SCHEMA_VERSION and "agent_v2_child_runs" in tables:
        child_run_columns = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
        }
        if {"scope_fact_json", "scope_fingerprint"} & child_run_columns:
            # 和工具输出那一格同一条纪律：两列都在 = 已经具备这份 schema（新库先建表再抬版本号
            # 就是这个形状）；只有一半才是「迁移跑到一半」。
            if not {"scope_fact_json", "scope_fingerprint"} <= child_run_columns:
                raise StoryStateError(
                    "Agent child scope fact schema is partially upgraded; refusing to modify this database"
                )
    if version < AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION and session_knowledge_tables & tables:
        raise StoryStateError("Agent session knowledge schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION and context_preparation_tables & tables:
        raise StoryStateError("Agent context preparation schema is partially upgraded; refusing to modify this database")
    if version < AGENT_ANSWER_FEEDBACK_SCHEMA_VERSION and answer_feedback_tables & tables:
        raise StoryStateError("Agent answer feedback schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CHAPTER_DRAFT_SCHEMA_VERSION and chapter_draft_tables & tables:
        raise StoryStateError("Agent chapter draft schema is partially upgraded; refusing to modify this database")
    if version < AGENT_TOOL_OUTPUT_SCHEMA_VERSION and "agent_v2_tool_outputs" in tables:
        # 表在、版本号却在下面：要么是"迁移跑到一半"，要么是"有人在完整的新库上把版本号调低"
        # （降级夹具就是这么造场景的）。两者的区别可以量：列不全才是中途崩掉，列全了就是已经具备
        # 这份 schema —— 后者不该被当成损坏拒掉，否则任何一个"先建新库再改版本号"的演练都跑不起来。
        present = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_tool_outputs")').fetchall()
        }
        if not _TOOL_OUTPUT_COLUMNS <= present:
            raise StoryStateError(
                "Agent tool output schema is partially upgraded; refusing to modify this database"
            )
    present_transcript_tables = transcript_archive_tables & tables
    if version < AGENT_TRANSCRIPT_ARCHIVE_SCHEMA_VERSION and present_transcript_tables and present_transcript_tables != transcript_archive_tables:
        raise StoryStateError("Agent transcript archive schema is partially upgraded; refusing to modify this database")
    if version < AGENT_CHILD_ARCHIVE_SCHEMA_VERSION and "agent_v2_child_attempts" in tables:
        present_child_archive = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_child_attempts")').fetchall()
        }
        if _CHILD_ARCHIVE_COLUMNS & present_child_archive and not _CHILD_ARCHIVE_COLUMNS <= present_child_archive:
            raise StoryStateError(
                "Agent child archive schema is partially upgraded; refusing to modify this database"
            )
    if version == 1 and (task_tables | batch_tables | {batch_control_table}) & tables:
        raise StoryStateError("Agent task schema is partially upgraded; refusing to modify this database")
    if version >= 2:
        required_columns: dict[str, set[str]] = {}
        session_cols_for_preflight = {
            str(row[1])
            for row in connection.execute('PRAGMA table_info("agent_v2_sessions")').fetchall()
        } if "agent_v2_sessions" in tables else set()
        legacy_tasks_already_retired = (
            "team_collaboration_enabled" in session_cols_for_preflight
            and not ((task_tables | batch_tables | {batch_control_table}) & tables)
        )
        check_legacy_tasks = (
            version < AGENT_TEAM_COLLABORATION_SCHEMA_VERSION
            and not legacy_tasks_already_retired
        )
        if check_legacy_tasks:
            missing = task_tables - tables
            if missing:
                raise StoryStateError(
                    "Agent task schema is incomplete: " + ", ".join(sorted(missing))
                )
            required_columns.update(
                {
                    "agent_v2_tasks": {
                        "task_id", "project_id", "request_id", "request_hash", "title",
                        "status", "control_version", "created_at", "updated_at",
                    },
                    "agent_v2_task_items": {
                        "item_id", "project_id", "task_id", "target_kind", "target_id",
                        "base_version", "label", "ordinal", "status", "version",
                        "created_at", "updated_at",
                    },
                    "agent_v2_task_sessions": {
                        "link_id", "project_id", "task_id", "item_id", "session_id",
                        "relation", "created_at",
                    },
                    "agent_v2_task_summaries": {
                        "summary_id", "project_id", "task_id", "item_id", "revision",
                        "status", "content_text", "source_turn_id", "source_artifact_id",
                        "source_version", "version", "created_at", "updated_at",
                    },
                    "agent_v2_task_decisions": {
                        "decision_id", "project_id", "task_id", "item_id", "revision",
                        "status", "content_text", "source_turn_id", "source_artifact_id",
                        "source_version", "accepted_at", "version", "created_at", "updated_at",
                    },
                }
            )
        if 3 <= version and check_legacy_tasks:
            required_columns["agent_v2_task_sessions"].update({"request_id", "request_hash"})
        if 4 <= version and check_legacy_tasks:
            required_columns["agent_v2_task_summaries"].update(
                {"request_id", "request_hash", "stale_reason"}
            )
            required_columns["agent_v2_task_decisions"].update(
                {
                    "request_id", "request_hash", "accept_request_id",
                    "accept_request_hash", "source_summary_id", "stale_reason",
                }
            )
        if 5 <= version and check_legacy_tasks:
            missing_batches = batch_tables - tables
            if missing_batches:
                raise StoryStateError(
                    "Agent task batch schema is incomplete: "
                    + ", ".join(sorted(missing_batches))
                )
            required_columns["agent_v2_task_batches"] = {
                "batch_id", "project_id", "task_id", "request_id", "request_hash",
                "status", "control_version", "created_at", "updated_at",
            }
            required_columns["agent_v2_task_batch_items"] = {
                "batch_item_id", "project_id", "task_id", "batch_id", "item_id",
                "ordinal", "turn_id", "attempt_id", "run_id", "created_at", "updated_at",
            }
        if 6 <= version and check_legacy_tasks:
            if batch_control_table not in tables:
                raise StoryStateError("Agent task batch control schema is incomplete")
            required_columns[batch_control_table] = {
                "control_id", "project_id", "task_id", "batch_id", "request_id",
                "request_hash", "action", "expected_control_version",
                "result_control_version", "result_status", "created_at",
            }
        if version >= AGENT_DRAFT_WRITING_TASK_SCHEMA_VERSION:
            if "agent_v2_chapter_drafts" not in tables:
                raise StoryStateError("Agent chapter draft schema is incomplete")
            required_columns.setdefault("agent_v2_chapter_drafts", set()).update(
                {"writing_task_id", "draft_version"}
            )
        if version >= AGENT_DRAFT_PROVENANCE_SCHEMA_VERSION:
            if "agent_v2_chapter_draft_segments" not in tables:
                raise StoryStateError("Agent chapter draft schema is incomplete")
            required_columns.setdefault("agent_v2_chapter_draft_segments", set()).update(
                {"turn_id", "attempt_id", "operation_id"}
            )
        if version >= AGENT_CHILD_RUN_SCHEMA_VERSION:
            if "agent_v2_child_runs" not in tables:
                raise StoryStateError("Agent child run schema is incomplete")
            required_columns["agent_v2_child_runs"] = {
                "child_run_id", "project_id", "parent_turn_id", "parent_attempt_id",
                "parent_run_id", "parent_task_id", "spawn_identity", "call_id",
                "model_action_id", "profile", "depth", "status", "instruction",
                "material_refs_json", "tools_json", "dropped_tools_json",
                "result_schema_json", "budget_unit", "budget_reserved", "budget_used",
                "result_json", "result_source_json", "result_version_json",
                "error_code", "created_at", "updated_at",
            }
        if version >= AGENT_CHILD_SCOPE_FACT_SCHEMA_VERSION:
            if "agent_v2_child_runs" not in tables:
                raise StoryStateError("Agent child scope fact schema is incomplete")
            required_columns.setdefault("agent_v2_child_runs", set()).update(
                {"scope_fact_json", "scope_fingerprint"}
            )
        if version >= AGENT_CHILD_BUDGET_REQUEST_SCHEMA_VERSION:
            required_columns.setdefault("agent_v2_child_runs", set()).add("budget_requested")
        if version >= AGENT_CHILD_RUN_IDENTITY_SCHEMA_VERSION:
            if "agent_v2_child_attempts" not in tables:
                raise StoryStateError("Agent child run identity schema is incomplete")
            required_columns.setdefault("agent_v2_child_runs", set()).update(
                {
                    "run_id", "root_task_id", "attempt_count", "current_attempt_id",
                    "fence", "cancel_version", "deadline_at",
                }
            )
            required_columns["agent_v2_child_attempts"] = {
                "attempt_id", "project_id", "child_run_id", "attempt_no", "status",
                "worker_id", "lease_token", "lease_expires_at", "fence",
                "usage_json", "history_json", "checkpoint_json", "error_code",
                "created_at", "updated_at", "completed_at",
            }
        if version >= AGENT_ROOT_BUDGET_SCHEMA_VERSION:
            for required_table in ("agent_v2_root_budgets", "agent_v2_budget_reservations"):
                if required_table not in tables:
                    raise StoryStateError("Agent root budget schema is incomplete")
            required_columns["agent_v2_root_budgets"] = {
                "project_id", "root_task_id", "unit", "limit_amount", "used",
                "outstanding_reserved", "created_at", "updated_at",
            }
            required_columns["agent_v2_budget_reservations"] = {
                "reservation_id", "project_id", "root_task_id", "task_id", "unit",
                "amount", "state", "settled_amount", "dispatch_identity", "note",
                "created_at", "updated_at",
            }
        if version >= AGENT_CHILD_POLICY_VERSION_SCHEMA_VERSION:
            required_columns.setdefault("agent_v2_child_runs", set()).add("policy_version")
        if version >= AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION:
            required_columns.setdefault("agent_v2_artifacts", set()).add("parent_artifact_id")
        if version >= AGENT_ATTEMPT_USAGE_SCHEMA_VERSION:
            required_columns.setdefault("agent_v2_artifacts", set()).add("applied_result_json")
            required_columns.setdefault("agent_v2_attempts", set()).update(
                {"retry_of_attempt_id", "usage_json"}
            )
        if version >= AGENT_EVENT_RECOVERY_SCHEMA_VERSION:
            missing_event_tables = event_recovery_tables - tables
            if missing_event_tables:
                raise StoryStateError(
                    "Agent event recovery schema is incomplete: "
                    + ", ".join(sorted(missing_event_tables))
                )
            required_columns["agent_v2_event_state"] = {
                "project_id", "session_id", "epoch", "last_sequence",
                "earliest_replayable_sequence", "snapshot_watermark", "protocol_version",
                "cleanup_enabled", "updated_at",
            }
            required_columns["agent_v2_event_snapshots"] = {
                "project_id", "session_id", "epoch", "snapshot_schema_version",
                "watermark", "projection_json", "created_at",
            }
        if version >= AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION:
            missing_compression_tables = compression_tables - tables
            if missing_compression_tables:
                raise StoryStateError(
                    "Agent context compression schema is incomplete: "
                    + ", ".join(sorted(missing_compression_tables))
                )
            required_columns["agent_v2_context_compressions"] = {
                "project_id", "session_id", "operation_id", "request_hash", "status",
                "source_history_fingerprint", "scope_fingerprint", "covered_message_count",
                "covered_history_fingerprint",
                "expected_checkpoint_version", "summary_text", "error_code", "error_message",
                "version", "created_at", "updated_at",
            }
            required_columns["agent_v2_context_checkpoints"] = {
                "project_id", "session_id", "version", "summary_text",
                "source_history_fingerprint", "covered_message_count", "scope_fingerprint",
                "covered_history_fingerprint", "operation_id", "updated_at",
            }
        if version >= AGENT_CONTEXT_COMPRESSION_REVISION_SCHEMA_VERSION:
            if compression_revision_table not in tables:
                raise StoryStateError("Agent context compression revision schema is incomplete")
            required_columns[compression_revision_table] = {
                "project_id", "session_id", "version", "operation_id", "parent_version",
                "request_hash", "algorithm_version", "chunker_version", "summary_text",
                "summary_sha256", "source_history_fingerprint", "covered_history_fingerprint",
                "covered_message_count", "scope_fingerprint", "summary_usage_json", "created_at",
            }
            required_columns["agent_v2_context_compressions"].add("summary_usage_json")
        if version >= AGENT_CONTEXT_COMPRESSION_RECEIPT_SCHEMA_VERSION:
            required_columns["agent_v2_context_compressions"].add("stable_receipts_json")
            required_columns[compression_revision_table].add("stable_receipts_json")
        if version >= AGENT_CONTEXT_COMPRESSION_RETRY_SCHEMA_VERSION:
            required_columns["agent_v2_context_compressions"].add("retry_of_operation_id")
        if version >= AGENT_SUBMISSION_SCHEMA_VERSION:
            if submission_table not in tables:
                raise StoryStateError("Agent submission schema is incomplete")
            required_columns[submission_table] = {
                "submission_id", "project_id", "session_id", "request_id", "request_hash",
                "status", "turn_id", "preparation_attempt", "worker_id", "lease_token",
                "lease_expires_at", "error_code", "error_message", "created_at", "updated_at",
            }
        if version >= AGENT_SUBMISSION_REQUEST_SCHEMA_VERSION:
            required_columns[submission_table].update(
                {"request_payload_json", "scope_snapshot_json", "policy_snapshot_json"}
            )
        if version >= AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION:
            missing_session_knowledge = session_knowledge_tables - tables
            if missing_session_knowledge:
                raise StoryStateError(
                    "Agent session knowledge schema is incomplete: "
                    + ", ".join(sorted(missing_session_knowledge))
                )
            required_columns["agent_v2_session_summaries"] = {
                "project_id", "session_id", "source_turn_id", "scope_fingerprint",
                "summary_text", "summary_sha256", "version", "updated_at",
            }
            required_columns["agent_v2_history_messages"] = {
                "project_id", "session_id", "turn_id", "speaker", "content",
                "content_sha256", "created_at",
            }
            required_columns["agent_v2_history_terms"] = {
                "project_id", "session_id", "turn_id", "speaker", "term",
            }
            required_columns["agent_v2_history_index_state"] = {
                "project_id", "mode", "needs_rebuild", "updated_at",
            }
        if version >= AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION:
            missing_context_preparations = context_preparation_tables - tables
            if missing_context_preparations:
                raise StoryStateError(
                    "Agent context preparation schema is incomplete: "
                    + ", ".join(sorted(missing_context_preparations))
                )
            required_columns["agent_v2_context_preparations"] = {
                "project_id", "session_id", "preparation_id", "fingerprint",
                "input_fingerprint", "source_generation", "memory_revision",
                "bundle_json", "dependencies_json", "expires_at", "created_at",
            }
        if version >= AGENT_ANSWER_FEEDBACK_SCHEMA_VERSION:
            missing_feedback = answer_feedback_tables - tables
            if missing_feedback:
                raise StoryStateError(
                    "Agent answer feedback schema is incomplete: "
                    + ", ".join(sorted(missing_feedback))
                )
            required_columns["agent_v2_answer_feedback"] = {
                "project_id", "session_id", "turn_id", "attempt_id", "rating",
                "created_at", "updated_at",
            }
        if version >= AGENT_AUTHOR_CONFIRMATION_SCHEMA_VERSION:
            missing_author_confirmations = author_confirmation_tables - tables
            if missing_author_confirmations:
                raise StoryStateError(
                    "Agent author confirmation schema is incomplete: "
                    + ", ".join(sorted(missing_author_confirmations))
                )
            required_columns["agent_v2_author_confirmations"] = {
                "id", "project_id", "session_id", "turn_id", "attempt_id",
                "action", "scope_json", "status", "created_at",
            }
        if version >= AGENT_CHAPTER_DRAFT_SCHEMA_VERSION:
            missing_chapter_drafts = chapter_draft_tables - tables
            if missing_chapter_drafts:
                raise StoryStateError(
                    "Agent chapter draft schema is incomplete: "
                    + ", ".join(sorted(missing_chapter_drafts))
                )
            required_columns["agent_v2_chapter_drafts"] = {
                "draft_id", "project_id", "session_id", "chapter_id",
                "expected_revision_id", "base_content_fingerprint", "status",
                "segment_count", "content_sha256", "content_chars",
                "applied_operation_id", "created_at", "updated_at",
            }
            required_columns["agent_v2_chapter_draft_segments"] = {
                "project_id", "draft_id", "segment_index", "content",
                "content_sha256", "content_chars", "created_at",
            }
        if version >= AGENT_TRANSCRIPT_ARCHIVE_SCHEMA_VERSION:
            missing_transcript_archive = transcript_archive_tables - tables
            if missing_transcript_archive:
                raise StoryStateError(
                    "Agent transcript archive schema is incomplete: "
                    + ", ".join(sorted(missing_transcript_archive))
                )
            required_columns["agent_v2_transcript_entries"] = {
                "project_id", "session_id", "entry_id", "sequence", "source_locator",
                "turn_id", "attempt_id", "role", "tool_call_id", "operation_id",
                "visibility_json", "payload_json", "payload_bytes", "payload_sha256",
                "chunk_count", "created_at",
            }
            required_columns["agent_v2_transcript_chunks"] = {
                "project_id", "session_id", "entry_id", "chunk_index", "payload",
                "payload_bytes", "payload_sha256",
            }
            required_columns["agent_v2_transcript_snapshots"] = {
                "project_id", "session_id", "snapshot_id", "head_revision",
                "committed_sequence", "head_sha256", "source_turn_id",
                "source_attempt_id", "created_at",
            }
        if version >= AGENT_MCP_BINDING_SCHEMA_VERSION:
            if "agent_v2_mcp_bindings" not in tables:
                raise StoryStateError("Agent MCP binding schema is incomplete")
            required_columns["agent_v2_mcp_bindings"] = {
                "project_id", "server_id", "enabled", "revision",
                "policy_revision", "bindings_json", "created_at", "updated_at",
            }
        if version >= AGENT_TEAM_COLLABORATION_SCHEMA_VERSION:
            required_columns.setdefault("agent_v2_sessions", set()).update(
                {"team_collaboration_enabled", "team_collaboration_source"}
            )
        incomplete = []
        for table, required in required_columns.items():
            present = {
                str(column[1])
                for column in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
            }
            absent = required - present
            if absent:
                incomplete.append(f"{table} ({', '.join(sorted(absent))})")
        if incomplete:
            raise StoryStateError("Agent task schema is incomplete: " + "; ".join(incomplete))
    return version


def _ensure_child_runs_dependency_tools_column(connection: sqlite3.Connection) -> bool:
    """Repair legacy upgraded vaults where RB02 added `dependency_tools_json` to
    `agent_v2_child_attempts` instead of `agent_v2_child_runs`."""
    tables = agent_task_tables(connection)
    if "agent_v2_child_runs" not in tables:
        return False
    columns = {
        str(row[1])
        for row in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
    }
    if "dependency_tools_json" in columns:
        return False
    connection.execute(
        "ALTER TABLE agent_v2_child_runs ADD COLUMN dependency_tools_json TEXT NOT NULL DEFAULT '{}'"
    )
    return True


def _ensure_child_runs_options_column(connection: sqlite3.Connection) -> bool:
    """Idempotently add `options_json` to `agent_v2_child_runs` for P1-P2 child options."""
    tables = agent_task_tables(connection)
    if "agent_v2_child_runs" not in tables:
        return False
    columns = {
        str(row[1])
        for row in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
    }
    if "options_json" in columns:
        return False
    connection.execute(
        "ALTER TABLE agent_v2_child_runs ADD COLUMN options_json TEXT NOT NULL DEFAULT '{}'"
    )
    return True


def initialize_task_schema(connection: sqlite3.Connection) -> None:
    """Install the additive N02 schema and marker as one SQLite transaction."""

    version = preflight_task_schema(connection)
    if version == AGENT_SCHEMA_VERSION:
        repaired_dep = _ensure_child_runs_dependency_tools_column(connection)
        repaired_opt = _ensure_child_runs_options_column(connection)
        if repaired_dep or repaired_opt:
            connection.commit()
        return
    # The legacy Agent tables/columns above are idempotently prepared first.
    # Commit that compatibility step, then keep every N table and its version
    # marker atomic: a crash cannot leave unversioned task rows behind.
    connection.commit()
    connection.execute("BEGIN IMMEDIATE")
    try:
        current = connection.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone() if "agent_v2_schema_meta" in agent_task_tables(connection) else None
        current_version = int(current[0]) if current is not None else 1
        if current_version > AGENT_SCHEMA_VERSION:
            raise StoryStateError(
                f"unsupported Agent schema version: {current_version} (supported: {AGENT_SCHEMA_VERSION})"
            )
        if current_version == AGENT_SCHEMA_VERSION:
            connection.commit()
            return
        if current_version == AGENT_TASK_BATCH_SCHEMA_VERSION:
            create_task_batch_control_table(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_BATCH_CONTROL_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_TASK_BATCH_CONTROL_SCHEMA_VERSION:
            artifact_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_artifacts")').fetchall()
            }
            if "parent_artifact_id" not in artifact_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_artifacts ADD COLUMN parent_artifact_id TEXT"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_parent "
                "ON agent_v2_artifacts(project_id, parent_artifact_id) "
                "WHERE parent_artifact_id IS NOT NULL"
            )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_ARTIFACT_LINEAGE_SCHEMA_VERSION:
            attempt_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_attempts")').fetchall()
            }
            if "retry_of_attempt_id" not in attempt_columns:
                connection.execute("ALTER TABLE agent_v2_attempts ADD COLUMN retry_of_attempt_id TEXT")
            if "usage_json" not in attempt_columns:
                connection.execute("ALTER TABLE agent_v2_attempts ADD COLUMN usage_json TEXT")
            artifact_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_artifacts")').fetchall()
            }
            if "applied_result_json" not in artifact_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_artifacts "
                    "ADD COLUMN applied_result_json TEXT NOT NULL DEFAULT '{}'"
                )
            # Before v8, only a successful turn retained usage. Associate that
            # snapshot with its successful current attempt; earlier failed runs
            # remain explicitly unknown because no durable evidence exists.
            rows = connection.execute(
                """SELECT attempt.id, turn.usage_json FROM agent_v2_attempts AS attempt
                JOIN agent_v2_turns AS turn ON turn.project_id = attempt.project_id
                  AND turn.id = attempt.turn_id AND turn.current_attempt_id = attempt.id
                WHERE attempt.status = 'succeeded' AND attempt.usage_json IS NULL
                  AND turn.usage_json IS NOT NULL AND turn.usage_json != '' AND turn.usage_json != '{}'"""
            ).fetchall()
            for row in rows:
                legacy_usage = _json(row["usage_json"], {})
                if isinstance(legacy_usage, Mapping):
                    normalized_usage = _attempt_usage_json(legacy_usage)
                    if normalized_usage is None:
                        continue
                    connection.execute(
                        "UPDATE agent_v2_attempts SET usage_json = ? WHERE id = ? AND usage_json IS NULL",
                        (normalized_usage, row["id"]),
                    )
            event_rows = connection.execute(
                """SELECT event.project_id, event.payload_json FROM agent_v2_events AS event
                WHERE event.type = 'artifact_applied'
                ORDER BY event.sequence""",
            ).fetchall()
            for event_row in event_rows:
                payload = _json(event_row["payload_json"], {})
                if not isinstance(payload, Mapping) or not payload.get("artifact_id"):
                    continue
                result = {
                    key: payload[key]
                    for key in ("operation_id", "document_id", "path", "content_sha256")
                    if key in payload
                }
                if result:
                    connection.execute(
                        "UPDATE agent_v2_artifacts SET applied_result_json = ? "
                        "WHERE project_id = ? AND artifact_id = ? AND status = 'applied' "
                        "AND applied_result_json = '{}'",
                        (
                            json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                            event_row["project_id"],
                            payload["artifact_id"],
                        ),
                    )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_v2_attempts_retry_source "
                "ON agent_v2_attempts(project_id, retry_of_attempt_id) "
                "WHERE retry_of_attempt_id IS NOT NULL"
            )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_ATTEMPT_USAGE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_ATTEMPT_USAGE_SCHEMA_VERSION:
            create_event_recovery_tables(connection)
            now = _now()
            sessions = connection.execute(
                "SELECT id, project_id FROM agent_v2_sessions ORDER BY project_id, id"
            ).fetchall()
            for session in sessions:
                last_sequence = connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) FROM agent_v2_events "
                    "WHERE project_id = ? AND session_id = ?",
                    (session["project_id"], session["id"]),
                ).fetchone()[0]
                connection.execute(
                    """INSERT INTO agent_v2_event_state(
                        project_id, session_id, epoch, last_sequence,
                        earliest_replayable_sequence, snapshot_watermark,
                        protocol_version, cleanup_enabled, updated_at
                    ) VALUES (?, ?, ?, ?, 1, 0, ?, 0, ?)""",
                    (
                        session["project_id"], session["id"], uuid.uuid4().hex,
                        int(last_sequence), AGENT_EVENT_RECOVERY_PROTOCOL_VERSION, now,
                    ),
                )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_EVENT_RECOVERY_SCHEMA_VERSION, now),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_TRANSCRIPT_ARCHIVE_SCHEMA_VERSION:
            compression_columns = {
                str(row[1])
                for row in connection.execute(
                    'PRAGMA table_info("agent_v2_context_compressions")'
                ).fetchall()
            }
            if "summary_usage_json" not in compression_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_context_compressions "
                    "ADD COLUMN summary_usage_json TEXT NOT NULL DEFAULT '{}'"
                )
            create_context_compression_revision_tables(connection)
            backfill_context_compression_revisions(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_COMPRESSION_REVISION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CONTEXT_COMPRESSION_REVISION_SCHEMA_VERSION:
            additions = {
                "agent_v2_context_compressions": {"stable_receipts_json": "TEXT NOT NULL DEFAULT '[]'"},
                "agent_v2_context_compression_revisions": {"stable_receipts_json": "TEXT NOT NULL DEFAULT '[]'"},
            }
            for table, columns in additions.items():
                present = {
                    str(row[1])
                    for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
                }
                for name, declaration in columns.items():
                    if name not in present:
                        connection.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {declaration}')
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_COMPRESSION_RECEIPT_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CONTEXT_COMPRESSION_RECEIPT_SCHEMA_VERSION:
            create_agent_submission_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_SUBMISSION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_SUBMISSION_SCHEMA_VERSION:
            submission_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_submissions")').fetchall()
            }
            for name in ("request_payload_json", "scope_snapshot_json", "policy_snapshot_json"):
                if name not in submission_columns:
                    connection.execute(
                        f"ALTER TABLE agent_v2_submissions ADD COLUMN {name} TEXT NOT NULL DEFAULT '{{}}'"
                    )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_SUBMISSION_REQUEST_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_SUBMISSION_REQUEST_SCHEMA_VERSION:
            event_state_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_event_state")').fetchall()
            }
            if "context_state_json" not in event_state_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_event_state "
                    "ADD COLUMN context_state_json TEXT NOT NULL DEFAULT '{}'"
                )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_STATE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CONTEXT_STATE_SCHEMA_VERSION:
            compression_columns = {
                str(row[1])
                for row in connection.execute(
                    'PRAGMA table_info("agent_v2_context_compressions")'
                ).fetchall()
            }
            if "retry_of_operation_id" not in compression_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_context_compressions "
                    "ADD COLUMN retry_of_operation_id TEXT"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_v2_context_compressions_retry_source "
                "ON agent_v2_context_compressions(project_id, retry_of_operation_id) "
                "WHERE retry_of_operation_id IS NOT NULL"
            )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_COMPRESSION_RETRY_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CONTEXT_COMPRESSION_RETRY_SCHEMA_VERSION:
            create_child_run_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CHILD_RUN_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CHILD_RUN_SCHEMA_VERSION:
            segment_columns = {
                str(row[1])
                for row in connection.execute(
                    'PRAGMA table_info("agent_v2_chapter_draft_segments")'
                ).fetchall()
            }
            for column in ("turn_id", "attempt_id", "operation_id"):
                if column not in segment_columns:
                    connection.execute(
                        f"ALTER TABLE agent_v2_chapter_draft_segments "
                        f"ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                    )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_DRAFT_PROVENANCE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_DRAFT_PROVENANCE_SCHEMA_VERSION:
            draft_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_chapter_drafts")').fetchall()
            }
            if "writing_task_id" not in draft_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_chapter_drafts "
                    "ADD COLUMN writing_task_id TEXT NOT NULL DEFAULT ''"
                )
            if "draft_version" not in draft_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_chapter_drafts "
                    "ADD COLUMN draft_version INTEGER NOT NULL DEFAULT 0"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_v2_chapter_drafts_task "
                "ON agent_v2_chapter_drafts(project_id, writing_task_id) "
                "WHERE writing_task_id <> ''"
            )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_DRAFT_WRITING_TASK_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_DRAFT_WRITING_TASK_SCHEMA_VERSION:
            create_tool_output_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TOOL_OUTPUT_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_TOOL_OUTPUT_SCHEMA_VERSION:
            child_run_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
            }
            for name in ("scope_fact_json", "scope_fingerprint"):
                if name not in child_run_columns:
                    connection.execute(
                        f"ALTER TABLE agent_v2_child_runs ADD COLUMN {name} TEXT NOT NULL DEFAULT ''"
                    )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CHILD_SCOPE_FACT_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CHILD_SCOPE_FACT_SCHEMA_VERSION:
            child_run_columns = {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("agent_v2_child_runs")').fetchall()
            }
            if "budget_requested" not in child_run_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_child_runs ADD COLUMN budget_requested REAL NOT NULL DEFAULT 0"
                )
                # 老行回填：没有请求值的历史行，用已批准的预留当请求值（两者在旧语义下同一格）。
                connection.execute(
                    "UPDATE agent_v2_child_runs SET budget_requested = budget_reserved "
                    "WHERE budget_requested = 0 AND budget_reserved > 0"
                )
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CHILD_BUDGET_REQUEST_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CHILD_BUDGET_REQUEST_SCHEMA_VERSION:
            migrate_child_run_identity(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CHILD_RUN_IDENTITY_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CHILD_RUN_IDENTITY_SCHEMA_VERSION:
            migrate_root_budget(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_ROOT_BUDGET_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_ROOT_BUDGET_SCHEMA_VERSION:
            migrate_child_policy_version(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CHILD_POLICY_VERSION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CHILD_POLICY_VERSION_SCHEMA_VERSION:
            migrate_child_archive(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CHILD_ARCHIVE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CHILD_ARCHIVE_SCHEMA_VERSION:
            migrate_mcp_binding(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_MCP_BINDING_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_MCP_BINDING_SCHEMA_VERSION:
            migrate_team_collaboration_and_drop_legacy_tasks(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TEAM_COLLABORATION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_EVENT_RECOVERY_SCHEMA_VERSION:
            create_context_compression_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CONTEXT_COMPRESSION_SCHEMA_VERSION:
            create_session_knowledge_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == 4:
            create_task_batch_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_BATCH_SCHEMA_VERSION, _now()),
            )
            # Do not stamp a partial v5 shape as current (for example, if
            # an interrupted/manual migration left one table behind).
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_SESSION_KNOWLEDGE_SCHEMA_VERSION:
            create_context_preparation_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CONTEXT_PREPARATION_SCHEMA_VERSION:
            create_answer_feedback_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_ANSWER_FEEDBACK_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_ANSWER_FEEDBACK_SCHEMA_VERSION:
            create_author_confirmation_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_AUTHOR_CONFIRMATION_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_AUTHOR_CONFIRMATION_SCHEMA_VERSION:
            create_chapter_draft_tables(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_CHAPTER_DRAFT_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == 2:
            duplicate_unscoped = connection.execute(
                """SELECT 1 FROM agent_v2_task_sessions
                WHERE item_id IS NULL
                GROUP BY project_id, task_id, session_id
                HAVING COUNT(*) > 1 LIMIT 1"""
            ).fetchone()
            if duplicate_unscoped is not None:
                raise StoryStateError(
                    "Agent task session schema has duplicate task/session links; refusing to upgrade"
                )
            link_columns = {
                str(row[1])
                for row in connection.execute(
                    'PRAGMA table_info("agent_v2_task_sessions")'
                ).fetchall()
            }
            if "request_id" not in link_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_task_sessions "
                    "ADD COLUMN request_id TEXT NOT NULL DEFAULT ''"
                )
            if "request_hash" not in link_columns:
                connection.execute(
                    "ALTER TABLE agent_v2_task_sessions "
                    "ADD COLUMN request_hash TEXT NOT NULL DEFAULT ''"
                )
            connection.execute(
                """UPDATE agent_v2_task_sessions
                SET request_id = 'legacy:' || link_id
                WHERE request_id IS NULL OR request_id = ''"""
            )
            connection.execute(
                """UPDATE agent_v2_task_sessions
                SET request_hash = 'legacy:' || link_id
                WHERE request_hash IS NULL OR request_hash = ''"""
            )
            create_task_session_indexes(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_LINK_SCHEMA_VERSION, _now()),
            )
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == AGENT_CHAPTER_DRAFT_SCHEMA_VERSION:
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TRANSCRIPT_ARCHIVE_SCHEMA_VERSION, _now()),
            )
            preflight_task_schema(connection)
            connection.commit()
            return initialize_task_schema(connection)
        if current_version == 3:
            columns_by_table = {
                table: {
                    str(row[1])
                    for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
                }
                for table in ("agent_v2_task_summaries", "agent_v2_task_decisions")
            }
            additions = {
                "agent_v2_task_summaries": {
                    "request_id": "TEXT NOT NULL DEFAULT ''",
                    "request_hash": "TEXT NOT NULL DEFAULT ''",
                    "stale_reason": "TEXT NOT NULL DEFAULT ''",
                },
                "agent_v2_task_decisions": {
                    "request_id": "TEXT NOT NULL DEFAULT ''",
                    "request_hash": "TEXT NOT NULL DEFAULT ''",
                    "accept_request_id": "TEXT",
                    "accept_request_hash": "TEXT",
                    "source_summary_id": "TEXT",
                    "stale_reason": "TEXT NOT NULL DEFAULT ''",
                },
            }
            for table, fields in additions.items():
                for column, declaration in fields.items():
                    if column not in columns_by_table[table]:
                        connection.execute(
                            f'ALTER TABLE "{table}" ADD COLUMN "{column}" {declaration}'
                        )
            connection.execute(
                """UPDATE agent_v2_task_summaries
                SET request_id = 'legacy:summary:' || summary_id,
                    request_hash = 'legacy:summary:' || summary_id
                WHERE request_id IS NULL OR request_id = '' OR request_hash IS NULL OR request_hash = ''"""
            )
            connection.execute(
                """UPDATE agent_v2_task_decisions
                SET request_id = 'legacy:decision:' || decision_id,
                    request_hash = 'legacy:decision:' || decision_id
                WHERE request_id IS NULL OR request_id = '' OR request_hash IS NULL OR request_hash = ''"""
            )
            create_task_summary_indexes(connection)
            create_task_decision_indexes(connection)
            connection.execute(
                "UPDATE agent_v2_schema_meta SET schema_version = ?, updated_at = ? WHERE id = 1",
                (AGENT_TASK_SUMMARY_SCHEMA_VERSION, _now()),
            )
            connection.commit()
            return initialize_task_schema(connection)
        if current_version != 1:
            raise StoryStateError("Agent schema metadata is invalid")

        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_tasks (
                task_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'planned',
                control_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, task_id),
                UNIQUE(project_id, request_id)
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_items (
                item_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                target_kind TEXT NOT NULL CHECK(target_kind IN ('chapter', 'document')),
                target_id TEXT NOT NULL,
                base_version TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                ordinal INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, item_id),
                UNIQUE(project_id, task_id, item_id),
                UNIQUE(project_id, task_id, target_kind, target_id),
                UNIQUE(project_id, task_id, ordinal),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE
            )"""
        )
        connection.execute(
            """CREATE INDEX IF NOT EXISTS idx_agent_v2_task_items_order
                ON agent_v2_task_items(project_id, task_id, ordinal, item_id)"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_sessions (
                link_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                session_id TEXT NOT NULL,
                relation TEXT NOT NULL DEFAULT 'continuation',
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(project_id, link_id),
                UNIQUE(project_id, task_id, item_id, session_id),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_sessions_session "
            "ON agent_v2_task_sessions(project_id, session_id, task_id)"
        )
        create_task_session_indexes(connection)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_summaries (
                summary_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending_review',
                content_text TEXT NOT NULL,
                source_turn_id TEXT,
                source_artifact_id TEXT,
                source_version TEXT,
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                stale_reason TEXT NOT NULL DEFAULT '',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, summary_id),
                UNIQUE(project_id, task_id, revision),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id),
                FOREIGN KEY(source_artifact_id) REFERENCES agent_v2_artifacts(artifact_id)
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_summaries_source "
            "ON agent_v2_task_summaries(project_id, task_id, status, revision)"
        )
        create_task_summary_indexes(connection)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_task_decisions (
                decision_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                item_id TEXT,
                revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'proposed',
                content_text TEXT NOT NULL,
                source_turn_id TEXT,
                source_artifact_id TEXT,
                source_version TEXT,
                source_summary_id TEXT,
                accepted_at TEXT,
                request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                accept_request_id TEXT,
                accept_request_hash TEXT,
                stale_reason TEXT NOT NULL DEFAULT '',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, decision_id),
                UNIQUE(project_id, task_id, revision),
                FOREIGN KEY(project_id, task_id)
                    REFERENCES agent_v2_tasks(project_id, task_id) ON DELETE CASCADE,
                FOREIGN KEY(project_id, item_id)
                    REFERENCES agent_v2_task_items(project_id, item_id) ON DELETE CASCADE,
                FOREIGN KEY(source_turn_id) REFERENCES agent_v2_turns(id),
                FOREIGN KEY(source_artifact_id) REFERENCES agent_v2_artifacts(artifact_id)
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_agent_v2_task_decisions_source "
            "ON agent_v2_task_decisions(project_id, task_id, status, revision)"
        )
        create_task_decision_indexes(connection)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS agent_v2_schema_meta (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                schema_version INTEGER NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO agent_v2_schema_meta(id, schema_version, updated_at) VALUES(1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET schema_version = excluded.schema_version, "
            "updated_at = excluded.updated_at",
            (AGENT_TASK_SUMMARY_SCHEMA_VERSION, _now()),
        )
        connection.commit()
        return initialize_task_schema(connection)
    except Exception:
        connection.rollback()
        raise


def initialize_agent_schema(connection: sqlite3.Connection, project_id: str) -> None:
        # This read-only check must happen before CREATE/ALTER or project-row
        # backfills below. Older code must not mutate a database owned by a
        # newer Agent schema.
        preflight_task_schema(connection)
        # The control store opens this same database in WAL mode on the first
        # turn. Switch before concurrent session readers can block that change.
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_v2_sessions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                agent_id TEXT NOT NULL DEFAULT '',
                chapter_id TEXT,
                context_json TEXT NOT NULL DEFAULT '{}',
                title TEXT NOT NULL DEFAULT '',
                authorization_mode TEXT NOT NULL DEFAULT 'ask',
                team_collaboration_enabled INTEGER NOT NULL DEFAULT 0,
                team_collaboration_source TEXT NOT NULL DEFAULT 'none',
                message_history_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_v2_turns (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                prompt TEXT NOT NULL,
                chapter_id TEXT,
                context_json TEXT NOT NULL DEFAULT '{}',
                provider TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                reasoning_effort TEXT NOT NULL DEFAULT 'none',
                status TEXT NOT NULL DEFAULT 'queued',
                assistant_text TEXT NOT NULL DEFAULT '',
                message_history_json TEXT NOT NULL DEFAULT '[]',
                pending_json TEXT NOT NULL DEFAULT '',
                error_code TEXT,
                error_message TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                current_attempt_id TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                usage_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(session_id, request_id),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS agent_v2_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                UNIQUE(session_id, sequence),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_agent_v2_turns_session
                ON agent_v2_turns(project_id, session_id, created_at, id);
            CREATE INDEX IF NOT EXISTS idx_agent_v2_events_session_sequence
                ON agent_v2_events(project_id, session_id, sequence);

            CREATE TABLE IF NOT EXISTS agent_v2_attempts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                attempt_no INTEGER NOT NULL,
                trigger TEXT NOT NULL DEFAULT 'submit',
                retry_of_attempt_id TEXT,
                status TEXT NOT NULL DEFAULT 'queued',
                base_history_json TEXT NOT NULL DEFAULT '[]',
                result_history_json TEXT NOT NULL DEFAULT '[]',
                deferred_results_json TEXT NOT NULL DEFAULT '{}',
                config_json TEXT NOT NULL DEFAULT '{}',
                worker_id TEXT,
                lease_token TEXT,
                lease_expires_at TEXT,
                cancel_requested INTEGER NOT NULL DEFAULT 0,
                error_code TEXT,
                error_message TEXT,
                usage_json TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                UNIQUE(turn_id, attempt_no),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_agent_v2_attempts_claim
                ON agent_v2_attempts(project_id, status, created_at, id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_v2_attempts_one_active
                ON agent_v2_attempts(turn_id)
                WHERE status IN ('queued', 'running', 'waiting_user');

            CREATE TABLE IF NOT EXISTS agent_v2_interactions (
                id TEXT PRIMARY KEY,
                batch_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                tool_call_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                args_json TEXT NOT NULL DEFAULT '{}',
                args_hash TEXT NOT NULL,
                preview_json TEXT NOT NULL DEFAULT '{}',
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                version INTEGER NOT NULL DEFAULT 1,
                expires_at TEXT,
                decision_json TEXT,
                resume_attempt_id TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT,
                UNIQUE(project_id, turn_id, tool_call_id),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_agent_v2_interactions_pending
                ON agent_v2_interactions(project_id, turn_id, status, expires_at);

            CREATE TABLE IF NOT EXISTS agent_v2_operations (
                operation_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                tool_call_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                args_hash TEXT NOT NULL,
                preview_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'planned',
                result_json TEXT,
                error_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_operations_turn
                ON agent_v2_operations(project_id, turn_id, created_at);

            CREATE TABLE IF NOT EXISTS agent_v2_checkpoints (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                schema_version INTEGER NOT NULL,
                engine_id TEXT NOT NULL,
                outcome_status TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(project_id, turn_id, run_id),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE,
                FOREIGN KEY(attempt_id) REFERENCES agent_v2_attempts(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_checkpoints_turn
                ON agent_v2_checkpoints(project_id, turn_id, created_at, id);

            CREATE TABLE IF NOT EXISTS agent_v2_history_envelopes (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                schema_version INTEGER NOT NULL,
                source_engine TEXT NOT NULL,
                engine_id TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                fingerprint_json TEXT NOT NULL DEFAULT '{}',
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, session_id),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_history_status
                ON agent_v2_history_envelopes(project_id, status, updated_at);

            CREATE TABLE IF NOT EXISTS agent_v2_transcript_entries (
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                entry_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                source_locator TEXT NOT NULL DEFAULT '',
                turn_id TEXT,
                attempt_id TEXT,
                role TEXT NOT NULL DEFAULT '',
                tool_call_id TEXT,
                operation_id TEXT,
                visibility_json TEXT NOT NULL DEFAULT '"model_history"',
                payload_json TEXT NOT NULL DEFAULT '',
                payload_bytes INTEGER NOT NULL,
                payload_sha256 TEXT NOT NULL,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                PRIMARY KEY(project_id, session_id, entry_id),
                UNIQUE(project_id, session_id, sequence),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_transcript_sequence
                ON agent_v2_transcript_entries(project_id, session_id, sequence);

            CREATE TABLE IF NOT EXISTS agent_v2_transcript_chunks (
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                entry_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                payload BLOB NOT NULL,
                payload_bytes INTEGER NOT NULL,
                payload_sha256 TEXT NOT NULL,
                PRIMARY KEY(project_id, session_id, entry_id, chunk_index),
                FOREIGN KEY(project_id, session_id, entry_id)
                    REFERENCES agent_v2_transcript_entries(project_id, session_id, entry_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS agent_v2_transcript_snapshots (
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                snapshot_id TEXT NOT NULL,
                head_revision INTEGER NOT NULL,
                committed_sequence INTEGER NOT NULL,
                head_sha256 TEXT NOT NULL,
                source_turn_id TEXT,
                source_attempt_id TEXT,
                created_at TEXT NOT NULL,
                PRIMARY KEY(project_id, session_id, snapshot_id),
                FOREIGN KEY(session_id) REFERENCES agent_v2_sessions(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_transcript_snapshots_session
                ON agent_v2_transcript_snapshots(project_id, session_id, head_revision);

            CREATE TABLE IF NOT EXISTS agent_v2_artifacts (
                artifact_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                attempt_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                artifact_version INTEGER NOT NULL DEFAULT 1,
                target_document_id TEXT,
                target_chapter_id TEXT,
                base_fingerprint TEXT,
                content_text TEXT NOT NULL,
                content_sha256 TEXT NOT NULL,
                content_chars INTEGER NOT NULL,
                source_manifest_json TEXT NOT NULL DEFAULT '{}',
                applied_result_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'staged',
                incomplete INTEGER NOT NULL DEFAULT 0,
                applied_operation_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, artifact_id),
                FOREIGN KEY(turn_id) REFERENCES agent_v2_turns(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_session
                ON agent_v2_artifacts(project_id, session_id, created_at, artifact_id);
            CREATE INDEX IF NOT EXISTS idx_agent_v2_artifacts_target
                ON agent_v2_artifacts(project_id, session_id, kind, status);
            """
        )
        # The Agent v2 tables were introduced while the development
        # service was already running.  Keep upgrades idempotent so an
        # existing local project gains conversation history without a
        # destructive migration or a second database.
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_sessions)").fetchall()
        }
        for name, definition in (
            ("agent_id", "TEXT NOT NULL DEFAULT ''"),
            ("title", "TEXT NOT NULL DEFAULT ''"),
            ("authorization_mode", "TEXT NOT NULL DEFAULT 'ask'"),
            ("message_history_json", "TEXT NOT NULL DEFAULT '[]'"),
            # T13: a task stays a session, so archiving is one more column on
            # the same row rather than a second store or a status value that would
            # collide with the turn lifecycle.
            ("archived", "INTEGER NOT NULL DEFAULT 0"),
            # 迁移期一个会话只跟一个引擎。空串 = 旧库里没人写过它，读出来按 `pydantic-ai`
            # 推导（`session_engine`），但**不顺手写回** —— 推导不是事实来源。
            ("engine", "TEXT NOT NULL DEFAULT ''"),
            ("transcript_head_revision", "INTEGER NOT NULL DEFAULT 0"),
            ("transcript_committed_sequence", "INTEGER NOT NULL DEFAULT 0"),
            ("transcript_head_sha256", "TEXT NOT NULL DEFAULT ''"),
            ("transcript_legacy_incomplete", "INTEGER NOT NULL DEFAULT 0"),
            ("transcript_legacy_migrated", "INTEGER NOT NULL DEFAULT 0"),
            ("team_collaboration_enabled", "INTEGER NOT NULL DEFAULT 0"),
            ("team_collaboration_source", "TEXT NOT NULL DEFAULT 'none'"),
        ):
            if name not in columns:
                connection.execute(f"ALTER TABLE agent_v2_sessions ADD COLUMN {name} {definition}")
        agent_profile = connection.execute(
            "SELECT id FROM agent_profiles WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if agent_profile is not None:
            connection.execute(
                """
                UPDATE agent_v2_sessions
                SET agent_id = ?
                WHERE project_id = ? AND (agent_id IS NULL OR agent_id = '')
                """,
                (str(agent_profile[0]), project_id),
            )
        turn_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_turns)").fetchall()
        }
        for name, definition in (
            ("current_attempt_id", "TEXT"),
            ("version", "INTEGER NOT NULL DEFAULT 1"),
            ("usage_json", "TEXT NOT NULL DEFAULT '{}'"),
        ):
            if name not in turn_columns:
                connection.execute(f"ALTER TABLE agent_v2_turns ADD COLUMN {name} {definition}")
        attempt_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_attempts)").fetchall()
        }
        if "config_json" not in attempt_columns:
            connection.execute(
                "ALTER TABLE agent_v2_attempts ADD COLUMN config_json TEXT NOT NULL DEFAULT '{}'"
            )
        if "cancel_requested" not in attempt_columns:
            connection.execute(
                "ALTER TABLE agent_v2_attempts ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0"
            )
        if "transcript_snapshot_id" not in attempt_columns:
            connection.execute(
                "ALTER TABLE agent_v2_attempts ADD COLUMN transcript_snapshot_id TEXT"
            )
        transcript_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_transcript_entries)").fetchall()
        }
        if "source_locator" not in transcript_columns:
            connection.execute(
                "ALTER TABLE agent_v2_transcript_entries ADD COLUMN source_locator TEXT NOT NULL DEFAULT ''"
            )
        snapshot_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_transcript_snapshots)").fetchall()
        }
        for name in ("source_turn_id", "source_attempt_id"):
            if name not in snapshot_columns:
                connection.execute(f"ALTER TABLE agent_v2_transcript_snapshots ADD COLUMN {name} TEXT")
        operation_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(agent_v2_operations)").fetchall()
        }
        if "preview_json" not in operation_columns:
            connection.execute(
                "ALTER TABLE agent_v2_operations ADD COLUMN preview_json TEXT NOT NULL DEFAULT '{}'"
            )
        initialize_task_schema(connection)


def agent_schema_version(story_store: StoryStateStore) -> int:
    with story_store._agent_connect() as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_v2_schema_meta'"
        ).fetchone()
        if exists is None:
            return 1
        row = connection.execute(
            "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
        ).fetchone()
        if row is None:
            raise StoryStateError("Agent schema metadata is incomplete")
        return int(row[0])
