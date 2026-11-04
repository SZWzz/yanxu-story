"""H50-04：项目自己的 `agent.sqlite3` 同时就是 Harness 控制库（宿主适配层）。

决定见 `docs/architecture/adr-h50-host-control-store.md`：控制面用发行物公开的
`yanxu_harness.tasks.SqliteControlStore`，**同一个文件**、**同一个事务**；执行仍走现有
`CoreHarness`，不并排启动第二套 worker。

这个模块只做四件事，都是宿主侧的必要适配：

1. **定位**：数据库路径取 `StoryStateStore.agent_db_path`（项目唯一数据目录），不接受模型或
   HTTP 参数传入路径；
2. **能力开关**：新能力默认关闭。关闭时**一个表都不建**（连只读探针都不开，避免顺手迁移），
   并给出稳定机器码 `control_store_disabled`；
3. **拒绝语义**：`require_orchestration()` 不能只信 `require_execution_bindings`（它只看方法在不在，
   探针实测在关闭态也会返回 store），必须同时检查 `orchestration_enabled` 并真的读一次控制事实；
4. **只读预检**：`inspect()` 用只读连接报告 schema 存在性与版本，供开启前的 preflight 使用。

尚未接线的部分（H50-06 之后的执行桥、预算、Step 投影、Plan 服务）不在本模块里假装实现。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from yanxu_harness.errors import ContractError, VersionRefused
from yanxu_harness.plans.ports import require_orchestration as _require_orchestration
from yanxu_harness.plans.types import PlanRefused
from yanxu_harness.tasks import SqliteControlStore

__all__ = [
    "AgentControlStore",
    "ControlCapabilities",
    "ControlStoreDisabled",
]


class ControlStoreDisabled(RuntimeError):
    """控制能力没开启（或没通过预检）：新功能显式不可用，而不是静默返回空。"""

    code = "control_store_disabled"


@dataclass(frozen=True)
class ControlCapabilities:
    """宿主这一侧看到的能力事实；`available=False` 时必须带原因。"""

    path: str
    orchestration_requested: bool
    typed_budgets_requested: bool
    orchestration_enabled: bool = False
    typed_budgets_enabled: bool = False
    control_schema_version: int | None = None
    reason: str = ""

    @property
    def available(self) -> bool:
        return self.orchestration_enabled and not self.reason

    def to_record(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "orchestration_requested": self.orchestration_requested,
            "typed_budgets_requested": self.typed_budgets_requested,
            "orchestration_enabled": self.orchestration_enabled,
            "typed_budgets_enabled": self.typed_budgets_enabled,
            "control_schema_version": self.control_schema_version,
            "reason": self.reason,
            "available": self.available,
        }


class AgentControlStore:
    """一个项目一份控制库句柄；`with` 退出时关闭连接（不做任何回写）。"""

    def __init__(
        self,
        story_store: Any,
        *,
        enable_orchestration: bool = False,
        enable_typed_budgets: bool = False,
    ) -> None:
        path = getattr(story_store, "agent_db_path", None)
        if path is None:
            raise ControlStoreDisabled("项目没有 agent.sqlite3 路径，无法承载控制事实")
        self.path = Path(path)
        self._story_store = story_store
        self.story_store = story_store
        self._requested = (bool(enable_orchestration), bool(enable_typed_budgets))
        self._store: SqliteControlStore | None = None
        self.capabilities = self._open()

    # -- lifecycle -----------------------------------------------------------------

    def _open(self) -> ControlCapabilities:
        requested_orchestration, requested_budgets = self._requested
        base = {
            "path": str(self.path),
            "orchestration_requested": requested_orchestration,
            "typed_budgets_requested": requested_budgets,
        }
        if not requested_orchestration and not requested_budgets:
            # 两个能力都关闭：**不打开**任何 store（写连接会顺手建表，等于未经作者同意迁移数据）。
            return ControlCapabilities(**base, reason="not_enabled")
        if not self.path.is_file():
            return ControlCapabilities(**base, reason="database_missing")
        try:
            self._store = SqliteControlStore(
                self.path,
                # 两个开关是**独立**的（AC31/路线 A）：typed 预算是宿主基础能力，不需要打开
                # Plan/orchestration，也就不会建 `plan_*` 表。
                enable_orchestration=bool(requested_orchestration),
                enable_typed_budgets=bool(requested_budgets),
            )
        except (ContractError, VersionRefused, sqlite3.Error) as exc:
            # 未来版本的库/未知 schema 不是“坏文件”，但也读不动：构造期把它变成可读的能力原因，
            # 而不是把 VersionRefused 裸抛给调用方（那条路径会看起来像“程序崩了”）。
            return ControlCapabilities(**base, reason=f"open_failed:{type(exc).__name__}")
        version = self._control_schema_version()
        enabled = bool(requested_orchestration) and bool(
            getattr(self._store, "orchestration_enabled", False)
        )
        typed_enabled = bool(requested_budgets) and bool(
            getattr(self._store, "_typed_budget_enabled", False)
        )
        if enabled:
            reason = ""
        elif requested_orchestration:
            reason = "orchestration_not_enabled"
        else:
            reason = "typed_budgets_only"
        return ControlCapabilities(
            **base,
            orchestration_enabled=enabled,
            typed_budgets_enabled=typed_enabled,
            control_schema_version=version,
            reason=reason,
        )

    def _control_schema_version(self) -> int | None:
        if self._store is None:
            return None
        try:
            row = self._store._connection.execute(  # noqa: SLF001 - 只读元数据，无公开读法
                "SELECT value FROM control_meta WHERE key = 'control_schema_version'"
            ).fetchone()
        except sqlite3.Error:
            return None
        try:
            return int(row[0]) if row else None
        except (TypeError, ValueError):
            return None

    def close(self) -> None:
        store, self._store = self._store, None
        if store is not None:
            store.close()

    def __enter__(self) -> "AgentControlStore":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- capability gates -----------------------------------------------------------

    def _refuse(self, what: str) -> ControlStoreDisabled:
        reason = self.capabilities.reason or "not_enabled"
        return ControlStoreDisabled(f"{what} 不可用（{reason}）；控制能力默认关闭，需要显式开启并预检")

    def require_orchestration(self) -> SqliteControlStore:
        """返回控制库，或抛显式拒绝。

        三重判据，缺一不可：作者/配置显式开启、store 自报 `orchestration_enabled`、
        并且真的读一次控制事实（方法在 ≠ 能力开，见 ADR §5）。
        """

        if self._store is None or not self.capabilities.available:
            raise self._refuse("Plan/控制存储")
        try:
            _require_orchestration(self._store)
        except PlanRefused as exc:
            raise self._refuse("Plan/控制存储") from exc
        if not bool(getattr(self._store, "orchestration_enabled", False)):
            raise self._refuse("Plan/控制存储")
        return self._store

    def require_typed_budgets(self) -> SqliteControlStore:
        if self._store is None or not self.capabilities.typed_budgets_enabled:
            raise self._refuse("typed 预算")
        return self._store

    # -- host-side read-only projections --------------------------------------------

    def list_plan_records(
        self,
        namespace: str,
        *,
        session_id: str | None = None,
        limit: int = 20,
        before_updated_at: float | None = None,
    ) -> list[dict[str, Any]]:
        """按会话列出计划记录（只读投影，不建表、不迁移）。

        包的公开 port 没有"列计划"方法（`read_plan` 只按 id 读）；界面需要"本会话的计划"
        才能从时间线重开一张卡，所以这里对**已公开的控制 schema**（`plan_records`）做只读分页。
        不返回 payload，只返回身份/状态/版本；细节仍由 `read_plan` 走 port。
        """

        store = self.require_orchestration()
        size = max(1, min(int(limit), 100))
        sql = (
            "SELECT plan_id, session_id, current_revision, control_version, status, updated_at "
            "FROM plan_records WHERE namespace = ?"
        )
        params: list[Any] = [str(namespace)]
        if session_id is not None:
            sql += " AND session_id = ?"
            params.append(str(session_id))
        if before_updated_at is not None:
            sql += " AND updated_at < ?"
            params.append(float(before_updated_at))
        sql += " ORDER BY updated_at DESC, plan_id DESC LIMIT ?"
        params.append(size)
        rows = store._connection.execute(sql, tuple(params)).fetchall()  # noqa: SLF001 - 只读投影
        return [
            {
                "plan_id": str(row[0]),
                "session_id": str(row[1]),
                "current_revision": int(row[2]),
                "control_version": int(row[3]),
                "status": str(row[4]),
                "updated_at": float(row[5]),
            }
            for row in rows
        ]

    # -- host-owned project flags ---------------------------------------------------

    HOST_PLAN_ENABLED_KEY = "host_plan_capability_enabled"

    def read_host_flag(self, key: str) -> str:
        store = self.require_orchestration()
        row = store._connection.execute(  # noqa: SLF001 - 只读宿主元数据
            "SELECT value FROM control_meta WHERE key = ?", (str(key),)
        ).fetchone()
        return str(row[0]) if row is not None else ""

    def set_host_flag(self, key: str, value: str) -> None:
        """写宿主自己的项目级开关（`host_*` 命名空间，不改包的状态机）。"""

        store = self.require_orchestration()
        with store._connection:  # noqa: SLF001 - 宿主元数据，单条 upsert
            store._connection.execute(  # noqa: SLF001
                "INSERT INTO control_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(key), str(value)),
            )

    # -- read-only preflight --------------------------------------------------------

    @staticmethod
    def inspect(path: str | Path) -> dict[str, Any]:
        """只读预检：报告控制 schema 是否已存在，**不建表、不迁移、不建库**。

        真正的连接在持久层（`backend/agent_database.read_control_schema`）：宿主只允许
        那一层打开数据库连接，这条守卫见
        `tests/test_agent_core_boundaries.py::test_only_the_persistence_layer_opens_a_database_connection`。
        """

        from .agent_database import read_control_schema

        report = read_control_schema(path)
        database = Path(path)
        tables = list(report.get("tables") or ())
        return {
            "path": str(database),
            "present": bool(report.get("present")),
            "tables": tables,
            "control_tables": [name for name in tables if name in _CONTROL_TABLE_NAMES],
            "control_schema_version": report.get("control_schema_version"),
            "meta": dict(report.get("meta") or {}),
        }


#: 包（0.5.0a1）在同一个文件里会登记的控制面表名；预检只**看**这些名字，不创建。
_CONTROL_TABLE_NAMES = frozenset(
    {
        "harness_meta",
        "runs",
        "leases",
        "events",
        "control_meta",
        "tasks",
        "inputs",
        "children",
        "task_outbox",
        "plan_records",
        "plan_revisions",
        "plan_approvals",
        "plan_approval_revocations",
        "plan_events",
        "plan_outbox",
        "plan_requests",
        "plan_bindings",
        "plan_execution_bindings",
        "plan_acceptances",
        "budget_policies",
        "budget_policy_changes",
        "budget_reservations",
        "budget_usage",
    }
)
