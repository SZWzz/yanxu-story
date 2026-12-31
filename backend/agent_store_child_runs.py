"""Child run registration, transcripts, attempts, leases, and cancellation for AgentStore."""

from __future__ import annotations

from .agent_child_policy import CHILD_POLICY_VERSION
from .agent_child_policy import DEFAULT_CHILD_CONCURRENCY
from .agent_child_policy import DEFAULT_ROOT_REQUEST_LIMIT
from .agent_child_policy import normalize_child_options
from .agent_contracts import AUTHOR_CHILD_PREFIX, public_child_run
from .agent_limits import bounded_value
from .agent_store_util import _json
from .execution_admission import execution_admission_lock
from .execution_admission import has_execution_slot
from .story_state import StoryStateError
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any
from typing import Mapping
from typing import Sequence
import hashlib
import json
import sqlite3
import uuid
from . import agent_store as _store_host


class AgentChildRunStoreMixin:
    """Child run registration, transcripts, attempts, leases, and cancellation for AgentStore."""
    @staticmethod
    def _child_run_row(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        for key in ("material_refs_json", "tools_json", "dropped_tools_json"):
            item[key.removesuffix("_json")] = _json(item.pop(key), [])
        item["dependency_tools"] = _json(item.pop("dependency_tools_json", None), {})
        item["options"] = _json(item.pop("options_json", None), {})
        item["result_schema"] = _json(item.pop("result_schema_json"), {})
        item["scope_fact"] = _json(item.pop("scope_fact_json", None), None)
        item["result"] = _json(item.pop("result_json", None), None)
        item["result_source"] = _json(item.pop("result_source_json", None), None)
        item["result_version"] = _json(item.pop("result_version_json", None), None)
        return item

    @staticmethod
    def _child_attempt_row(row: sqlite3.Row | None) -> dict[str, Any]:
        """一次领取的独立执行对象：lease/fencing、自己的 history/checkpoint 与用量。"""

        if row is None:
            return {}
        item = dict(row)
        for key in ("usage_json", "history_json", "checkpoint_json"):
            item[key.removesuffix("_json")] = _json(item.pop(key), None)
        return item

    def _child_run_id_for(self, run_id: str) -> str:
        return str(run_id or f"childrun_{uuid.uuid4().hex}")

    def register_child_run(
        self,
        *,
        child_run_id: str,
        parent_turn_id: str,
        parent_attempt_id: str,
        parent_run_id: str,
        parent_task_id: str,
        spawn_identity: str,
        call_id: str,
        instruction: str,
        profile: str = "readonly-analysis",
        model_action_id: str = "",
        material_refs: Sequence[str] = (),
        tools: Sequence[str] = (),
        dropped_tools: Sequence[str] = (),
        result_schema: Mapping[str, Any] | None = None,
        budget_unit: str = "model_requests",
        budget_reserved: float = 0.0,
        depth: int = 1,
        scope_fact: Mapping[str, Any] | None = None,
        options: Mapping[str, Any] | None = None,
        budget_requested: float | None = None,
        root_task_id: str = "",
        deadline_at: str = "",
        run_id: str = "",
    ) -> tuple[dict[str, Any], bool]:
        """Record one child delegation. Same (parent task, spawn identity) → the same child.

        返回 ``(row, created)``：`created=False` 表示这是一次**重复启动**，调用方应当复用已有孩子
        （拿回已写下的预算预留与状态），而不是再跑一遍。身份对不上（同一个 spawn identity 却是
        另一次调用）直接拒绝，避免把一次委派读成另一次的结果。

        真正的实现在 `register_child_run_admitted`：查重、行为参数一致、名额/额度判定与插入必须同处
        一个事务 —— 进程内锁证明不了多 worker 正确。
        """

        row, created, refused, reason = self.register_child_run_admitted(
            child_run_id=child_run_id,
            parent_turn_id=parent_turn_id,
            parent_attempt_id=parent_attempt_id,
            parent_run_id=parent_run_id,
            parent_task_id=parent_task_id,
            spawn_identity=spawn_identity,
            call_id=call_id,
            instruction=instruction,
            profile=profile,
            model_action_id=model_action_id,
            material_refs=material_refs,
            tools=tools,
            dropped_tools=dropped_tools,
            result_schema=result_schema,
            budget_unit=budget_unit,
            budget_reserved=budget_reserved,
            budget_requested=budget_requested,
            depth=depth,
            scope_fact=scope_fact,
            options=options,
            root_task_id=root_task_id,
            deadline_at=deadline_at,
            run_id=run_id,
        )
        if refused:  # pragma: no cover - 不带限额时不会产生拒绝
            raise _store_host.AgentConflict(f"{refused}: {reason}")
        return row, created

    def register_child_run_admitted(
        self,
        *,
        child_run_id: str,
        parent_turn_id: str,
        parent_attempt_id: str,
        parent_run_id: str,
        parent_task_id: str,
        spawn_identity: str,
        call_id: str,
        instruction: str,
        profile: str = "readonly-analysis",
        model_action_id: str = "",
        material_refs: Sequence[str] = (),
        tools: Sequence[str] = (),
        dropped_tools: Sequence[str] = (),
        #: RB02：服务端自动装配的依赖工具与其机器可读来源理由（读回依赖）。
        dependency_tools: Mapping[str, str] | None = None,
        result_schema: Mapping[str, Any] | None = None,
        budget_unit: str = "model_requests",
        budget_reserved: float = 0.0,
        budget_requested: float | None = None,
        depth: int = 1,
        scope_fact: Mapping[str, Any] | None = None,
        options: Mapping[str, Any] | None = None,
        max_children: int | None = None,
        parent_budget: float | None = None,
        root_task_id: str = "",
        deadline_at: str = "",
        run_id: str = "",
        root_budget_limit: float = DEFAULT_ROOT_REQUEST_LIMIT,
    ) -> tuple[dict[str, Any], bool, str, str]:
        """**原子准入**：查重 → 行为参数一致 → 名额/额度 → 插入，全在一个 `BEGIN IMMEDIATE` 里。

        返回 ``(row, created, refused_code, reason)``：`created=False` 且 ``refused_code == ""``
        表示这是同一次委派的重放（拿回已有孩子）；有名目时表示「确实要新增，但准入不通过」。

        两条纪律写在实现里：查重排在限额**前面**（同一个 spawn 身份就是同一次委派，额度被消费/释放
        之后重放它仍然是同一次）；名额与额度判定必须与插入在同一个事务里（跨连接/进程同时争最后一格
        时只有一个能进）。行为参数的一致性用**原始请求**的额度比，不比「已批准/已预留」那一格。
        """

        material_json = json.dumps([str(item) for item in material_refs], ensure_ascii=False)
        tools_json = json.dumps([str(item) for item in tools], ensure_ascii=False)
        dropped_json = json.dumps([str(item) for item in dropped_tools], ensure_ascii=False)
        dependency_json = json.dumps(
            {str(key): str(value) for key, value in (dependency_tools or {}).items()},
            ensure_ascii=False, sort_keys=True,
        )
        schema_json = json.dumps(dict(result_schema or {}), ensure_ascii=False, sort_keys=True)
        normalized_options = normalize_child_options(options)
        options_json = json.dumps(
            normalized_options, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        # HR01：服务端范围事实随孩子一起落库。它由调用方从**父任务快照**算出（模型参数碰不到），
        # 指纹单独存一列，重复委派时拿它做一致性检查。
        scope_json = (
            json.dumps(dict(scope_fact), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if scope_fact
            else ""
        )
        scope_digest = str((scope_fact or {}).get("fingerprint") or "")
        requested_amount = float(budget_reserved if budget_requested is None else budget_requested)
        wanted = float(budget_reserved)
        # SA01a：子运行是独立持久对象。run id 只属于它自己（不拼父 id）；根绑定与绝对期限
        # 随关系行一起落库，重放拿回的就是同一条。
        child_run_id = str(child_run_id)
        wanted_run_id = str(run_id or f"childrun_{uuid.uuid4().hex}")
        wanted_root = str(root_task_id or parent_task_id)
        wanted_deadline = str(deadline_at or "")
        now = _store_host._now()
        wanted_identity = {
            "call_id": str(call_id),
            "model_action_id": str(model_action_id),
            "instruction": str(instruction),
            "tools": tools_json,
            "material_refs": material_json,
            "budget_requested": round(requested_amount, 6),
            "scope_fact": scope_digest,
            "options": options_json,
        }
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_task_id = ? "
                "AND spawn_identity = ?",
                (self.project_id, str(parent_task_id), str(spawn_identity)),
            ).fetchone()
            if existing is not None:
                self._assert_child_identity_matches(existing, wanted_identity)
                return self._child_run_row(existing), False, "", ""
            if max_children is not None:
                is_continuation = bool(
                    str(normalized_options.get("continued_from_child_run_id") or "").strip()
                )
                existing_rows = connection.execute(
                    "SELECT options_json FROM agent_v2_child_runs "
                    "WHERE project_id = ? AND parent_task_id = ?",
                    (self.project_id, str(parent_task_id)),
                ).fetchall()
                total_count = len(existing_rows)
                total_cap = max(int(max_children) * 3, int(max_children) + 1)
                if is_continuation:
                    if total_count >= total_cap:
                        return (
                            {},
                            False,
                            "too-many-children-for-parent",
                            f"父任务总子任务数（含续跑链）达到安全上限 {total_cap}",
                        )
                else:
                    root_count = 0
                    for existing_row in existing_rows:
                        raw_opts = _json(existing_row["options_json"], {}) if "options_json" in existing_row.keys() else {}
                        if not isinstance(raw_opts, Mapping) or not str(
                            raw_opts.get("continued_from_child_run_id") or ""
                        ).strip():
                            root_count += 1
                    if root_count >= int(max_children) or total_count >= total_cap:
                        return (
                            {},
                            False,
                            "too-many-children-for-parent",
                            f"父任务已有的孩子数达到上限 {int(max_children)}",
                        )
            if parent_budget is not None:
                already = float(
                    connection.execute(
                        "SELECT COALESCE(SUM(budget_reserved), 0) FROM agent_v2_child_runs "
                        "WHERE project_id = ? AND parent_task_id = ? AND status IN ('planned', 'running')",
                        (self.project_id, str(parent_task_id)),
                    ).fetchone()[0]
                    or 0.0
                )
                if already + wanted > float(parent_budget):
                    return (
                        {},
                        False,
                        "parent-budget-insufficient",
                        f"父任务剩余额度不足：剩 {float(parent_budget)}、已预留 {already}、这次要 {wanted}",
                    )
            # SA01c：孩子的额度是**从根余额划拨**的一份预留；它必须与名额/身份/关系行同一个事务
            # （两个进程争最后一格时只能有一个能进）。重放已经在上面拿回同一孩子，不会重复预留。
            if wanted_root and wanted > 0:
                budget_row, _, _ = self._budget_connection_row(
                    connection, wanted_root, unit=str(budget_unit), limit=root_budget_limit
                )
                available = (
                    float(budget_row["limit_amount"])
                    - float(budget_row["used"])
                    - float(budget_row["outstanding_reserved"])
                )
                if wanted > available + 1e-9:
                    return (
                        {},
                        False,
                        "root-budget-insufficient",
                        f"根任务额度不足：可用 {round(max(0.0, available), 6)}、这次要 {wanted}",
                    )
                grant_id = f"grant:{wanted_root}:{spawn_identity}"
                connection.execute(
                    """INSERT INTO agent_v2_budget_reservations
                    (reservation_id, project_id, root_task_id, task_id, unit, amount, state,
                     settled_amount, dispatch_identity, note, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'reserved', NULL, ?, '', ?, ?)
                    ON CONFLICT(project_id, dispatch_identity) DO NOTHING""",
                    (
                        grant_id, self.project_id, wanted_root, str(parent_task_id),
                        str(budget_unit), wanted, f"grant:{spawn_identity}", now, now,
                    ),
                )
                inserted_grant = connection.execute(
                    "SELECT reservation_id FROM agent_v2_budget_reservations "
                    "WHERE project_id = ? AND reservation_id = ?",
                    (self.project_id, grant_id),
                ).fetchone()
                if inserted_grant is not None:
                    connection.execute(
                        "UPDATE agent_v2_root_budgets SET outstanding_reserved = outstanding_reserved + ?, "
                        "updated_at = ? WHERE project_id = ? AND root_task_id = ? AND unit = ?",
                        (wanted, now, self.project_id, wanted_root, str(budget_unit)),
                    )
            inserted = connection.execute(
                """INSERT INTO agent_v2_child_runs
                (child_run_id, project_id, parent_turn_id, parent_attempt_id, parent_run_id,
                 parent_task_id, spawn_identity, call_id, model_action_id, profile, depth, status,
                 instruction, material_refs_json, tools_json, dropped_tools_json, result_schema_json,
                 dependency_tools_json, options_json,
                 scope_fact_json, scope_fingerprint, budget_requested,
                 budget_unit, budget_reserved, budget_used, run_id, root_task_id, deadline_at,
                 policy_version, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        0, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, parent_task_id, spawn_identity) DO NOTHING""",
                (
                    child_run_id, self.project_id, parent_turn_id, parent_attempt_id, parent_run_id,
                    parent_task_id, spawn_identity, call_id, model_action_id, profile, int(depth),
                    instruction, material_json, tools_json, dropped_json, schema_json,
                    dependency_json, options_json,
                    scope_json, scope_digest, requested_amount,
                    budget_unit, wanted, wanted_run_id, wanted_root, wanted_deadline,
                    CHILD_POLICY_VERSION, now, now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_task_id = ? "
                "AND spawn_identity = ?",
                (self.project_id, str(parent_task_id), str(spawn_identity)),
            ).fetchone()
            # 「是不是这一次插入的」只能看 INSERT 的行数：调用方每次都会生成一个新 child_run_id，
            # 用 id 相等去判会把「复用了已有孩子」误判成「刚创建」（重复委派于是又跑一遍）。
            created = int(inserted.rowcount or 0) == 1
            if row is not None and not created:
                self._assert_child_identity_matches(row, wanted_identity)
        return self._child_run_row(row), created, "", ""

    @staticmethod
    def _assert_child_identity_matches(row: sqlite3.Row, wanted: Mapping[str, Any]) -> None:
        """同一个 spawn 身份必须是同一次委派：行为参数任何一格不同都直接冲突，不复用结果。"""

        actual_options_raw = str(row["options_json"]) if "options_json" in row.keys() else "{}"
        actual_options_parsed = _json(actual_options_raw, {})
        if isinstance(actual_options_parsed, Mapping) and "inbox" in actual_options_parsed:
            filtered_options = {k: v for k, v in actual_options_parsed.items() if k != "inbox"}
            actual_options_normalized = json.dumps(
                filtered_options, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
        else:
            actual_options_normalized = actual_options_raw
        actual = {
            "call_id": str(row["call_id"]),
            "model_action_id": str(row["model_action_id"]),
            "instruction": str(row["instruction"]),
            "tools": str(row["tools_json"]),
            "material_refs": str(row["material_refs_json"]),
            "budget_requested": round(float(row["budget_requested"] or 0.0), 6),
            "scope_fact": str(row["scope_fingerprint"] or ""),
            "options": actual_options_normalized,
        }
        mismatched = [label for label, value in wanted.items() if actual[label] != value]
        if mismatched:
            raise _store_host.AgentConflict("child delegation identity conflict: " + ", ".join(mismatched))

    def get_child_run(self, child_run_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
        return self._child_run_row(row) if row is not None else None

    def get_child_run_by_spawn(self, parent_task_id: str, spawn_identity: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_task_id = ? "
                "AND spawn_identity = ?",
                (self.project_id, str(parent_task_id), str(spawn_identity)),
            ).fetchone()
        return self._child_run_row(row) if row is not None else None

    def list_pending_child_runs(self, *, limit: int = 4) -> list[dict[str, Any]]:
        """还等着被执行的孩子（`planned`），最老的先来。

        走到「准备重做」那一步的孤儿由 `list_claimable_child_runs` 负责；这个入口只给
        「还没人领过」的看，免得把 `running` 当成可重领状态。
        """

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND status = 'planned' "
                "ORDER BY created_at, child_run_id LIMIT ?",
                (self.project_id, int(limit)),
            ).fetchall()
        return [self._child_run_row(row) for row in rows]

    def list_claimable_child_runs(
        self, *, limit: int = DEFAULT_CHILD_CONCURRENCY, orphan_grace_seconds: float = 300.0, now: str | None = None
    ) -> list[dict[str, Any]]:
        """可以拿去领取的孩子：`planned`，或者 **lease 已过期**的 `running`。

        为什么不用 `updated_at` 单独判定：时间戳只说明「很久没动」，不说明旧 worker 真的停了。
        所以重领一个失联 attempt 的前提是 lease 过期（显式证据）；没有 attempt 的旧格式行只作为
        过渡：过了宽限期后，它们的重做仍会走「同 child 新 attempt + 旧 attempt 记未知」。
        """

        moment = str(now or _store_host._now())
        cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=max(0.0, float(orphan_grace_seconds)))
        ).isoformat(timespec="microseconds")
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                """SELECT run.* FROM agent_v2_child_runs AS run
                LEFT JOIN agent_v2_child_attempts AS attempt
                  ON attempt.project_id = run.project_id
                 AND attempt.attempt_id = run.current_attempt_id
                -- Plot reviewers require a fresh, authorized in-memory snapshot.
                -- Only their host can claim them. Generic recovery cannot replay one.
                WHERE run.project_id = ? AND run.child_run_id NOT GLOB 'child_plot_review_*'
                    AND run.child_run_id NOT GLOB 'child_creative_*' AND (
                    run.status = 'planned'
                    OR (run.status = 'running' AND run.current_attempt_id = '' AND run.updated_at < ?)
                    OR (run.status = 'running' AND attempt.status = 'running'
                        AND attempt.lease_expires_at <> '' AND attempt.lease_expires_at <= ?)
                )
                ORDER BY run.created_at, run.child_run_id LIMIT ?""",
                (self.project_id, cutoff, moment, int(limit)),
            ).fetchall()
        return [self._child_run_row(row) for row in rows]

    def get_child_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
        return self._child_attempt_row(row) if row is not None else None

    @staticmethod
    def _unknown_attempt_reconcile(previous: sqlite3.Row) -> tuple[dict[str, Any], float]:
        """失联 attempt 的账：回 `(要写回的 usage, 需要补进 child 账的差额)`。

        口径：`model_requests` 是这个 attempt 自己报过的量，`charged_requests` 是派发前逐次
        占用过的量；真实消耗取两者的较大者。差额补进 `child_runs.budget_used`，已经占用过的
        部分不重复计。
        """

        try:
            reported = _json(previous["usage_json"], {}) or {}
        except Exception:  # noqa: BLE001 - 坏格式按「没报过」处理
            reported = {}
        reported = dict(reported) if isinstance(reported, Mapping) else {}
        spent = float(reported.get("model_requests") or 0.0)
        charged = float(reported.get("charged_requests") or 0.0)
        if spent > charged:
            reported["charged_requests"] = spent
        reported["unknown_attempt"] = 1
        return reported, max(0.0, spent - charged)

    def list_child_attempts(self, child_run_id: str) -> list[dict[str, Any]]:
        """这一条 child 的全部 attempt（按 attempt_no 升序）——每次领取都是新的一行。"""

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND child_run_id = ? "
                "ORDER BY attempt_no, attempt_id",
                (self.project_id, str(child_run_id)),
            ).fetchall()
        return [self._child_attempt_row(row) for row in rows]

    def append_child_transcript_entries(
        self,
        child_run_id: str,
        *,
        attempt_id: str,
        worker_id: str,
        lease_token: str,
        entries: Sequence[Mapping[str, Any]],
        complete: bool | None = None,
        incomplete_reason: str = "",
    ) -> dict[str, Any]:
        """把这一次 attempt 的消息**增量**写进它自己的归档（owner = child run + attempt）。

    四条约束，全在同一个事务里：

    * **fencing**：只有这一条 attempt 的当前 lease 主人能写，且 run 的 current attempt 还是它 ——
      旧 worker 的迟到 append 撞上 `AgentConflict`，不污染新 attempt；
    * **幂等**：`entry_id` 在同一个 owner 内唯一；同 id 同内容不重复写、不重复推进 head，
      同 id 不同内容直接拒（原始记录被不同内容复用）；
    * **分块**：大消息切块存（与父侧同一份 `_normalize_transcript_entry`），head 逐条链式推进；
    * **完整性显式**：`complete=True` 才把 `archive_complete` 置 1；不传就不动这一格（表示"还在写"）。

    返回本次追加后的 head 事实（`appended_count` 为 0 且 head 未变表示重放）。
    """

        created_at = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
            if attempt is None or str(attempt["child_run_id"]) != str(child_run_id):
                raise _store_host.AgentConflict("child attempt does not exist for this archive")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                raise _store_host.AgentConflict("child run does not exist for this archive")
            lease_holder = (
                str(attempt["worker_id"]) == str(worker_id)
                and str(attempt["lease_token"]) == str(lease_token)
            )
            current_attempt = str(run["current_attempt_id"] or "") == str(attempt_id)
            if entries and not (lease_holder and current_attempt):
                # 旧 worker / 旧 attempt 的迟到 append 一律到这里被拒 —— 归档不能被别人追加。
                # 终态与归档是**两笔**独立的持久事实（归档先、终态后），所以这里不看 attempt 的
                # 终态：取消/失联的 attempt 取消前已经拿到的消息仍然应当如实归档（那正是故障审计
                # 要看的）。无限追加由租约与 entry id 幂等两层兜住。
                raise _store_host.AgentConflict("child archive is not writable by this writer")
            normalized: dict[str, dict[str, Any]] = {}
            for entry in entries:
                item = self._normalize_transcript_entry(entry)
                previous = normalized.get(item["entry_id"])
                if previous is not None and previous["payload_sha256"] != item["payload_sha256"]:
                    raise _store_host.AgentConflict("原始记录 ID 已被不同内容使用")
                normalized[item["entry_id"]] = item
            revision = int(attempt["archive_head_revision"] or 0)
            sequence = int(attempt["archive_committed_sequence"] or 0)
            head_sha256 = str(attempt["archive_head_sha256"] or "")
            entry_count = int(attempt["archive_entry_count"] or 0)
            appended = 0
            for item in normalized.values():
                existing = connection.execute(
                    """SELECT role, tool_call_id, payload_sha256
                    FROM agent_v2_child_transcript_entries
                    WHERE project_id = ? AND child_run_id = ? AND attempt_id = ? AND entry_id = ?""",
                    (self.project_id, str(child_run_id), str(attempt_id), item["entry_id"]),
                ).fetchone()
                if existing is not None:
                    if (
                        str(existing["payload_sha256"]) != item["payload_sha256"]
                        or str(existing["role"]) != item["role"]
                        or (existing["tool_call_id"] or None) != item["tool_call_id"]
                    ):
                        raise _store_host.AgentConflict("原始记录 ID 已被不同内容使用")
                    continue
                sequence += 1
                connection.execute(
                    """INSERT INTO agent_v2_child_transcript_entries
                    (project_id, child_run_id, attempt_id, entry_id, sequence, source_locator,
                     role, tool_call_id, payload_json, payload_bytes, payload_sha256,
                     chunk_count, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        self.project_id, str(child_run_id), str(attempt_id), item["entry_id"],
                        sequence, item["source_locator"], item["role"], item["tool_call_id"],
                        item["payload_json"], item["payload_bytes"], item["payload_sha256"],
                        item["chunk_count"], created_at,
                    ),
                )
                for chunk_index in range(item["chunk_count"]):
                    start = chunk_index * _store_host.TRANSCRIPT_CHUNK_BYTES
                    chunk = item["payload"][start : start + _store_host.TRANSCRIPT_CHUNK_BYTES]
                    connection.execute(
                        """INSERT INTO agent_v2_child_transcript_chunks
                        (project_id, child_run_id, attempt_id, entry_id, chunk_index, payload,
                         payload_bytes, payload_sha256)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            self.project_id, str(child_run_id), str(attempt_id), item["entry_id"],
                            chunk_index, sqlite3.Binary(chunk), len(chunk),
                            hashlib.sha256(chunk).hexdigest(),
                        ),
                    )
                head_sha256 = hashlib.sha256(
                    f"{head_sha256}\n{sequence}\n{item['entry_id']}\n{item['payload_sha256']}".encode("utf-8")
                ).hexdigest()
                entry_count += 1
                appended += 1
            fields = [
                "archive_head_revision = ?",
                "archive_committed_sequence = ?",
                "archive_head_sha256 = ?",
                "archive_entry_count = ?",
                "updated_at = ?",
            ]
            values: list[Any] = [revision + (1 if appended else 0), sequence, head_sha256, entry_count, created_at]
            if complete is not None:
                fields.extend(("archive_complete = ?", "archive_incomplete_reason = ?"))
                values.extend((1 if complete else 0, "" if complete else str(incomplete_reason or "")))
            values.extend((self.project_id, str(attempt_id)))
            cursor = connection.execute(
                f"UPDATE agent_v2_child_attempts SET {', '.join(fields)} "
                "WHERE project_id = ? AND attempt_id = ?",
                values,
            )
            if cursor.rowcount == 0:
                raise _store_host.AgentConflict("child attempt disappeared under this archive writer")
            final_complete = bool(complete) if complete is not None else bool(int(attempt["archive_complete"] or 0))
            final_reason = (
                "" if complete else str(incomplete_reason or "")
            ) if complete is not None else str(attempt["archive_incomplete_reason"] or "")
        return {
            "appended_count": appended,
            "entry_count": entry_count,
            "head_revision": revision + (1 if appended else 0),
            "committed_sequence": sequence,
            "head_sha256": head_sha256,
            "complete": final_complete,
            "incomplete_reason": final_reason,
        }

    def list_child_transcript_entries(
        self,
        child_run_id: str,
        *,
        attempt_id: str = "",
        after_sequence: int = 0,
        limit: int = 0,
    ) -> dict[str, Any]:
        """读回这一条 child 的归档消息（默认取**最新一次 attempt**）。

    返回值里 `messages` 是中立形状（与 `core_history_json` 同形，可直接喂回引擎），`complete` /
    `incomplete_reason` / `head_sha256` 是权威完整性事实。缺块、坏 hash、head 不一致都是**显式
    错误**（`StoryStateError`），不返回一份"看起来完整"的历史。
        """

        attempts = self.list_child_attempts(str(child_run_id))
        if not attempts:
            return {
                "attempt_id": "", "messages": [], "entry_count": 0, "complete": False,
                "incomplete_reason": "child_attempt_missing", "head_sha256": "",
                "head_revision": 0, "committed_sequence": 0, "truncated": False,
            }
        target = None
        if attempt_id:
            target = next((item for item in attempts if str(item["attempt_id"]) == str(attempt_id)), None)
            if target is None:
                raise StoryStateError(f"child attempt not found for archive: {attempt_id}")
        else:
            target = attempts[-1]
        owner_attempt_id = str(target["attempt_id"])
        with self._lock, self._connect() as connection:
            head = connection.execute(
                """SELECT archive_head_revision, archive_committed_sequence, archive_head_sha256,
                          archive_entry_count, archive_complete, archive_incomplete_reason
                FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?""",
                (self.project_id, owner_attempt_id),
            ).fetchone()
            rows = connection.execute(
                """SELECT entry_id, sequence, role, tool_call_id, payload_json, payload_bytes,
                          payload_sha256, chunk_count
                FROM agent_v2_child_transcript_entries
                WHERE project_id = ? AND child_run_id = ? AND attempt_id = ? AND sequence > ?
                ORDER BY sequence LIMIT ?""",
                (self.project_id, str(child_run_id), owner_attempt_id, int(after_sequence), int(limit))
                if int(limit) > 0
                else (self.project_id, str(child_run_id), owner_attempt_id, int(after_sequence), -1),
            ).fetchall()
            entries: list[dict[str, Any]] = []
            head_sha256 = ""
            for row in rows:
                payload = self._read_child_transcript_payload(
                    connection, str(child_run_id), owner_attempt_id, row
                )
                digest = hashlib.sha256(payload).hexdigest()
                if digest != str(row["payload_sha256"]):
                    raise StoryStateError(
                        f"child archive payload hash mismatch at {row['entry_id']}: "
                        f"{digest} != {row['payload_sha256']}"
                    )
                head_sha256 = hashlib.sha256(
                    f"{head_sha256}\n{int(row['sequence'])}\n{row['entry_id']}\n{digest}".encode("utf-8")
                ).hexdigest()
                message = _json(payload.decode("utf-8", errors="replace"), {})
                entries.append(
                    {
                        "entry_id": str(row["entry_id"]),
                        "sequence": int(row["sequence"]),
                        "role": str(row["role"] or ""),
                        "tool_call_id": row["tool_call_id"],
                        "message": message,
                    }
                )
        committed_sequence = int(head["archive_committed_sequence"] or 0) if head is not None else 0
        complete = bool(int(head["archive_complete"] or 0)) if head is not None else False
        reason = str(head["archive_incomplete_reason"] or "") if head is not None else "child_attempt_missing"
        if head is not None and str(head["archive_head_sha256"] or "") and not int(after_sequence):
            # head 是**整条历史**的链式指纹；只读了一部分（或 limit 截断）时不能拿它冒充全文，
            # 所以只有完整读回（after_sequence=0 且没有 limit 截断）才核一次，不一致就是显式失败。
            if head_sha256 != str(head["archive_head_sha256"] or ""):
                raise StoryStateError(
                    "child archive head mismatch: 归档内容与记录的 head 指纹不一致"
                )
        return {
            "attempt_id": owner_attempt_id,
            "messages": [item["message"] for item in entries],
            "entries": entries,
            "entry_count": int(head["archive_entry_count"] or 0) if head is not None else 0,
            "complete": complete,
            "incomplete_reason": reason,
            "head_sha256": str(head["archive_head_sha256"] or "") if head is not None else "",
            "head_revision": int(head["archive_head_revision"] or 0) if head is not None else 0,
            "committed_sequence": committed_sequence,
            "truncated": bool(limit and len(entries) < committed_sequence - int(after_sequence)),
        }

    def _read_child_transcript_payload(
        self,
        connection: sqlite3.Connection,
        child_run_id: str,
        attempt_id: str,
        row: sqlite3.Row,
    ) -> bytes:
        """取一条归档消息的字节：内联列优先，分块表次之；缺块是显式错误。"""

        chunk_count = int(row["chunk_count"] or 0)
        if not chunk_count:
            return str(row["payload_json"] or "").encode("utf-8")
        chunks = connection.execute(
            """SELECT chunk_index, payload, payload_sha256
            FROM agent_v2_child_transcript_chunks
            WHERE project_id = ? AND child_run_id = ? AND attempt_id = ? AND entry_id = ?
            ORDER BY chunk_index""",
            (self.project_id, str(child_run_id), str(attempt_id), str(row["entry_id"])),
        ).fetchall()
        if len(chunks) != chunk_count:
            raise StoryStateError(
                f"child archive chunk missing at {row['entry_id']}: "
                f"{len(chunks)} of {chunk_count}"
            )
        parts: list[bytes] = []
        for index, chunk in enumerate(chunks):
            if int(chunk["chunk_index"]) != index:
                raise StoryStateError(f"child archive chunk out of order at {row['entry_id']}")
            blob = bytes(chunk["payload"])
            if hashlib.sha256(blob).hexdigest() != str(chunk["payload_sha256"]):
                raise StoryStateError(f"child archive chunk hash mismatch at {row['entry_id']}#{index}")
            parts.append(blob)
        return b"".join(parts)

    def claim_child_attempt(
        self,
        child_run_id: str,
        *,
        worker_id: str,
        lease_seconds: float = 120.0,
        orphan_grace_seconds: float = 300.0,
        now: str | None = None,
    ) -> dict[str, Any] | None:
        """领取一次子运行：创建**新 attempt**，带 lease/fencing；已终态、活 lease 或执行池满时回 `None`。

        领取与「上一个 attempt 失联」的判定在同一个 `BEGIN IMMEDIATE` 里：过期 lease 之后是
        **同 child 下的新 attempt**，旧 attempt 留成 `outcome_unknown` 并保留它已报告的用量，
        绝不把旧行洗回 `planned`。

        执行池：子运行占的是**同一个**共享执行池（`MAX_ACTIVE_RUNS_GLOBAL`），所以领取也在
        `execution_admission_lock` 里拿槽位；容量为 1 时，父任务等待释放槽位后孩子才能跑，
        孩子跑完父任务才能续跑。
        """

        moment = str(now or _store_host._now())
        worker = str(worker_id or "").strip() or "worker"
        ttl = max(0.001, float(lease_seconds))
        lease_until = (
            datetime.fromisoformat(moment) + timedelta(seconds=ttl)
        ).isoformat(timespec="microseconds")
        attempt_id = f"childattempt_{uuid.uuid4().hex}"
        with execution_admission_lock(
            self.story_store.state_dir
        ), self._lock, self._connect() as connection, self.story_store._connect() as story_connection:
            connection.execute("BEGIN IMMEDIATE")
            parent_attempt_id = ""
            parent_lease_token = ""
            run_row = connection.execute(
                "SELECT parent_attempt_id, root_task_id FROM agent_v2_child_runs "
                "WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run_row is not None and str(run_row["parent_attempt_id"] or ""):
                parent_row = connection.execute(
                    "SELECT id, lease_token, lease_expires_at FROM agent_v2_attempts "
                    "WHERE project_id = ? AND id = ? AND status = 'running'",
                    (self.project_id, str(run_row["parent_attempt_id"])),
                ).fetchone()
                if parent_row is not None and str(parent_row["lease_token"] or ""):
                    parent_attempt_id = str(parent_row["id"])
                    parent_lease_token = str(parent_row["lease_token"])
            root_task_id = str(run_row["root_task_id"] or "") if run_row is not None else ""
            if not has_execution_slot(
                connection,
                project_id=self.project_id,
                agent_connection=connection,
                story_connection=story_connection,
                # 正在等的那个父 attempt 不重复占孩子的槽：它就是「等这个孩子」的那份工作本身。
                # （生产里父任务此刻已经挂起、本来也不计数；这一格只覆盖登记到挂起之间的窗口。）
                parent_attempt_id=parent_attempt_id or None,
                parent_lease_token=parent_lease_token or None,
                # 同根兄弟子代理共享同一个根执行槽位，改由下方 DEFAULT_CHILD_CONCURRENCY 约束。
                root_task_id=root_task_id or None,
            ):
                return None
            # 根内并发上限（DEFAULT_CHILD_CONCURRENCY）：同一根下已在跑的子 attempt 数达到上限时不再领新孩子。
            # 这条与共享执行池是两层约束：池限制整个部署的并发根数，这里限制单个根，二者都要满足。
            if root_task_id:
                active = connection.execute(
                    "SELECT COUNT(*) FROM agent_v2_child_attempts AS attempt "
                    "JOIN agent_v2_child_runs AS run "
                    "ON run.project_id = attempt.project_id AND run.child_run_id = attempt.child_run_id "
                    "WHERE attempt.project_id = ? AND attempt.status = 'running' "
                    "AND attempt.lease_expires_at > ? AND run.root_task_id = ?",
                    (self.project_id, moment, root_task_id),
                ).fetchone()
                if int(active[0] if active else 0) >= DEFAULT_CHILD_CONCURRENCY:
                    return None
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                return None
            status = str(run["status"])
            if status in self.CHILD_TERMINAL_STATUSES:
                return None
            previous: sqlite3.Row | None = None
            if status == "running":
                current_id = str(run["current_attempt_id"] or "")
                if current_id:
                    previous = connection.execute(
                        "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                        (self.project_id, current_id),
                    ).fetchone()
                lease_until_previous = str(previous["lease_expires_at"] or "") if previous is not None else ""
                if lease_until_previous and lease_until_previous > moment:
                    return None  # 活 lease：另一个 worker 在执行。
                if not lease_until_previous and str(run["updated_at"]) > (
                    datetime.fromisoformat(moment)
                    - timedelta(seconds=max(0.0, float(orphan_grace_seconds)))
                ).isoformat(timespec="microseconds"):
                    # 旧格式行（没有 attempt/lease）：至少等过宽限期，不能拿时间戳当唯一证据抢跑。
                    return None
                if previous is not None and str(previous["status"]) == "running":
                    # 失联 attempt 的账：**逐次派发的占用**已经在派发前落过账（那是真实发出去的
                    # 证据），这里只把它自己报过、但还没占用过的差额补上。领取租约本身不算消耗
                    # （复验条件 2：领了租约不等于真的发过请求），所以没有「最低收费 1 次」。
                    reported_usage, extra = self._unknown_attempt_reconcile(previous)
                    connection.execute(
                        "UPDATE agent_v2_child_attempts SET status = 'outcome_unknown', "
                        "error_code = CASE WHEN error_code = '' THEN 'lease_expired' ELSE error_code END, "
                        "usage_json = ?, updated_at = ?, completed_at = ? "
                        "WHERE project_id = ? AND attempt_id = ?",
                        (
                            json.dumps(reported_usage, ensure_ascii=False, default=str),
                            moment,
                            moment,
                            self.project_id,
                            str(previous["attempt_id"]),
                        ),
                    )
                    if extra > 0:
                        connection.execute(
                            "UPDATE agent_v2_child_runs SET budget_used = budget_used + ?, updated_at = ? "
                            "WHERE project_id = ? AND child_run_id = ?",
                            (extra, moment, self.project_id, str(child_run_id)),
                        )
            # 孩子自己的额度是全 child 共享的（重试/恢复都从同一份划拨里花）：已经花满时不再
            # 派发新 attempt —— 「失联」不是再送一次的免费券。判据是**逐次占用**的持久账
            # （`budget_used`），不是「领过几次租约」。这里在事务里定终态，父任务那一笔等待由
            # 既有的终态结算路径收尾。
            spent = float(run["budget_used"] or 0.0)
            granted = float(run["budget_reserved"] or 0.0) or float(run["budget_requested"] or 0.0)
            if granted > 0 and spent + 1.0 > granted + 1e-9:
                connection.execute(
                    "UPDATE agent_v2_child_runs SET status = 'failed', budget_reserved = 0, "
                    "error_code = 'child-budget-exhausted', updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (moment, self.project_id, str(child_run_id)),
                )
                self._record_author_child_result(connection, child_run_id)
                return None
            attempt_no = int(run["attempt_count"] or 0) + 1
            fence = int(run["fence"] or 0) + 1
            connection.execute(
                """INSERT INTO agent_v2_child_attempts
                (attempt_id, project_id, child_run_id, attempt_no, status, worker_id,
                 lease_token, lease_expires_at, fence, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?)""",
                (
                    attempt_id, self.project_id, str(child_run_id), attempt_no, worker,
                    uuid.uuid4().hex, lease_until, fence, moment, moment,
                ),
            )
            connection.execute(
                "UPDATE agent_v2_child_runs SET status = 'running', attempt_count = ?, "
                "current_attempt_id = ?, fence = ?, updated_at = ? "
                "WHERE project_id = ? AND child_run_id = ? AND status IN ('planned', 'running')",
                (attempt_no, attempt_id, fence, moment, self.project_id, str(child_run_id)),
            )
            where = "project_id = ? AND child_run_id = ?"
            params: list[Any] = [self.project_id, str(child_run_id)]
            if status == "planned":
                where += " AND status = 'running' AND current_attempt_id = ?"
                params.append(attempt_id)
            row = connection.execute(
                f"SELECT * FROM agent_v2_child_runs WHERE {where}", params
            ).fetchone()
            if row is None or str(row["current_attempt_id"]) != attempt_id:
                return None
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, attempt_id),
            ).fetchone()
        return {
            "run": self._child_run_row(row),
            "attempt": self._child_attempt_row(attempt),
        }

    def renew_child_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        lease_seconds: float = 120.0,
        now: str | None = None,
    ) -> dict[str, Any] | None:
        """续约：只有 lease 主人能续，且只续正在跑的 attempt。"""

        moment = str(now or _store_host._now())
        lease_until = (
            datetime.fromisoformat(moment) + timedelta(seconds=max(0.001, float(lease_seconds)))
        ).isoformat(timespec="microseconds")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE agent_v2_child_attempts SET lease_expires_at = ?, updated_at = ? "
                "WHERE project_id = ? AND attempt_id = ? AND status = 'running' "
                "AND worker_id = ? AND lease_token = ?",
                (lease_until, moment, self.project_id, str(attempt_id), str(worker_id), str(lease_token)),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
        return self._child_attempt_row(row)

    def record_child_attempt_checkpoint(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        usage: Mapping[str, Any] | None = None,
        history: Sequence[Any] | None = None,
        checkpoint: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """在 attempt 还在跑时记下它自己的用量/history/checkpoint（有界，不带父 transcript）。"""

        if not any((usage is not None, history is not None, checkpoint is not None)):
            raise ValueError("record_child_attempt_checkpoint needs at least one field")
        fields: list[str] = []
        values: list[Any] = []
        if usage is not None:
            fields.append("usage_json = ?")
            values.append(json.dumps(bounded_value(dict(usage), 8_000), ensure_ascii=False, default=str))
        if history is not None:
            # RB01：这里存的是**有界预览**，不再是权威历史。权威在子运行自己的归档
            # （`append_child_transcript_entries`）里；这一列只给列表/诊断用，所以它被裁时
            # 必须把"被裁过"写下来，不能让人把预览读成完整历史。
            preview = bounded_value(list(history), 48_000)
            fields.append("history_json = ?")
            values.append(json.dumps(preview, ensure_ascii=False, default=str))
            fields.append("history_preview_truncated = ?")
            values.append(0 if len(preview) == len(list(history)) else 1)
        if checkpoint is not None:
            fields.append("checkpoint_json = ?")
            values.append(json.dumps(bounded_value(dict(checkpoint), 16_000), ensure_ascii=False, default=str))
        fields.append("updated_at = ?")
        values.append(_store_host._now())
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                f"UPDATE agent_v2_child_attempts SET {', '.join(fields)} WHERE project_id = ? "
                "AND attempt_id = ? AND status = 'running' AND worker_id = ? AND lease_token = ?",
                (*values, self.project_id, str(attempt_id), str(worker_id), str(lease_token)),
            )
            if cursor.rowcount == 0:
                raise _store_host.AgentConflict("child attempt is no longer writable")
            row = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
        return self._child_attempt_row(row)

    def _record_author_child_result(self, connection: sqlite3.Connection, child_run_id: str) -> None:
        """Commit the direct reply notification with the terminal row, without a parent wakeup."""

        if not child_run_id.startswith(AUTHOR_CHILD_PREFIX):
            return
        row = self._child_run_row(connection.execute(
            "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
            (self.project_id, child_run_id),
        ).fetchone())
        turn = self._get_turn_connection(connection, row["parent_turn_id"])
        if not turn:
            return
        child = public_child_run(row)
        self._append_event_connection(
            connection, turn["session_id"], turn_id=turn["id"], run_id=row["parent_run_id"],
            attempt_id=row["parent_attempt_id"], event_type="child_result",
            status=turn["status"], created_at=row["updated_at"],
            payload={
                "child_run_id": child_run_id,
                "author_followup": True,
                "status": row["status"],
                "child_status": row["status"],
                "findings_chars": (child.get("result") or {}).get("result_chars", 0),
                **{key: child[key] for key in (
                    "completion", "stop_reason", "partial", "delivery_state", "budget", "unverified",
                )},
            },
        )

    def complete_child_attempt(
        self,
        attempt_id: str,
        *,
        worker_id: str,
        lease_token: str,
        status: str,
        usage: Mapping[str, Any] | None = None,
        history: Sequence[Any] | None = None,
        checkpoint: Mapping[str, Any] | None = None,
        error_code: str = "",
        result: Any = None,
        result_source: Any = None,
        result_version: Any = None,
        release_budget: bool | None = None,
    ) -> dict[str, Any]:
        """把 attempt 与 child run 一起写终态，带 attempt + fence 的 fencing。

        旧 worker（attempt 已被新一次领取换掉）或取消之后的迟到写入一律 `AgentConflict`，
        绝不覆写更新 attempt 或取消终态。
        """

        if status not in self.CHILD_TERMINAL_STATUSES:
            raise ValueError("invalid child attempt terminal status")
        moment = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = connection.execute(
                "SELECT * FROM agent_v2_child_attempts WHERE project_id = ? AND attempt_id = ?",
                (self.project_id, str(attempt_id)),
            ).fetchone()
            if attempt is None:
                raise _store_host.AgentConflict("child attempt does not exist")
            if (
                str(attempt["status"]) != "running"
                or str(attempt["worker_id"]) != str(worker_id)
                or str(attempt["lease_token"]) != str(lease_token)
            ):
                raise _store_host.AgentConflict("child attempt lease no longer matches this writer")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(attempt["child_run_id"])),
            ).fetchone()
            if run is None or str(run["current_attempt_id"]) != str(attempt_id):
                raise _store_host.AgentConflict("child run moved on to another attempt")
            if str(run["status"]) in self.CHILD_TERMINAL_STATUSES:
                raise _store_host.AgentConflict("child run is already terminal")
            existing_usage = _json(attempt["usage_json"], {}) or {}
            existing_usage = dict(existing_usage) if isinstance(existing_usage, Mapping) else {}
            usage_json = None
            reported_requests = 0.0
            charged_requests = float(existing_usage.get("charged_requests") or 0.0)
            if usage is not None:
                # **并进**已占用的账，不覆盖：`charged_requests` 是派发前逐次记的持久占用，
                # 不能被这次终态写入抹掉（那会让后续 reconcile 重复计额）。
                reported_requests = float(dict(usage).get("model_requests") or 0.0)
                merged = {**existing_usage, **dict(usage)}
                merged["charged_requests"] = max(charged_requests, reported_requests)
                usage_json = json.dumps(bounded_value(merged, 8_000), ensure_ascii=False, default=str)
            history_json = (
                json.dumps(bounded_value(list(history), 48_000), ensure_ascii=False, default=str)
                if history is not None else None
            )
            history_truncated = (
                0 if history is not None and len(bounded_value(list(history), 48_000)) == len(list(history))
                else 1 if history is not None else None
            )
            checkpoint_json = (
                json.dumps(bounded_value(dict(checkpoint), 16_000), ensure_ascii=False, default=str)
                if checkpoint is not None else None
            )
            connection.execute(
                """UPDATE agent_v2_child_attempts SET status = ?, error_code = ?,
                usage_json = COALESCE(?, usage_json), history_json = COALESCE(?, history_json),
                history_preview_truncated = COALESCE(?, history_preview_truncated),
                checkpoint_json = COALESCE(?, checkpoint_json), updated_at = ?, completed_at = ?
                WHERE project_id = ? AND attempt_id = ?""",
                (
                    status, str(error_code or ""), usage_json, history_json, history_truncated,
                    checkpoint_json, moment, moment, self.project_id, str(attempt_id),
                ),
            )
            fields = ["status = ?", "error_code = ?", "updated_at = ?"]
            values: list[Any] = [status, str(error_code or ""), moment]
            if usage is not None:
                # child 的持久占用是**逐次派发前**记的账（`charge_child_request`）。这里只把它
                # 自己报过、但还没占用过的差额补上：报告的用量只增不减，绝不把账记小。
                if reported_requests > charged_requests:
                    fields.append("budget_used = budget_used + ?")
                    values.append(reported_requests - charged_requests)
            if result is not None:
                fields.append("result_json = ?")
                values.append(json.dumps(result, ensure_ascii=False, default=str))
            if result_source is not None:
                fields.append("result_source_json = ?")
                values.append(json.dumps(result_source, ensure_ascii=False, default=str))
            if result_version is not None:
                fields.append("result_version_json = ?")
                values.append(json.dumps(result_version, ensure_ascii=False, default=str))
            total_used = float(run["budget_used"] or 0.0) + max(0.0, reported_requests - charged_requests)
            release = release_budget
            if release is None:
                # 只有尚未实际消耗模型请求的未派发失败/取消才把 budget_reserved 清零；
                # 已实耗的 partial/failed 保留获批值，避免出现 requested=16, reserved=0, used=16 的怪象。
                release = status in {"failed", "cancelled"} and total_used <= 0.0
            if release:
                fields.append("budget_reserved = 0")
            values.extend((self.project_id, str(attempt["child_run_id"])))
            cursor = connection.execute(
                f"UPDATE agent_v2_child_runs SET {', '.join(fields)} "
                "WHERE project_id = ? AND child_run_id = ?",
                values,
            )
            if cursor.rowcount == 0:
                raise _store_host.AgentConflict("child run disappeared under this writer")
            self._record_author_child_result(connection, str(attempt["child_run_id"]))
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(attempt["child_run_id"])),
            ).fetchone()
        return self._child_run_row(row)

    def list_unsettled_terminal_child_runs(self, *, limit: int = 8) -> list[dict[str, Any]]:
        """终态已落、父任务那一笔却还没结算的孩子（「孩子写完了、父等待没唤醒」的故障窗口）。

        只负责**找出来**：结算仍走 `_settle_child_wait`（幂等地消费既有结果），所以重复扫到不会
        重复唤醒。匹配用的是同一个 `find_child_wait_interaction`，不在这里另造一套对应关系。
        """

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT run.* FROM agent_v2_child_runs AS run "
                "WHERE run.project_id = ? "
                "AND run.status IN ('succeeded', 'failed', 'cancelled', 'outcome_unknown') "
                "AND EXISTS ("
                "  SELECT 1 FROM agent_v2_interactions AS i "
                "  WHERE i.project_id = run.project_id "
                "    AND i.turn_id = run.parent_turn_id "
                "    AND i.kind = 'child_wait' "
                "    AND i.status = 'pending'"
                ") "
                "ORDER BY run.updated_at, run.child_run_id LIMIT ?",
                (self.project_id, int(limit)),
            ).fetchall()
        unsettled: list[dict[str, Any]] = []
        for row in rows:
            item = self._child_run_row(row)
            interaction = self.find_child_wait_interaction(
                str(item.get("parent_turn_id") or ""),
                call_id=str(item.get("call_id") or ""),
                child_run_id=str(item.get("child_run_id") or ""),
            )
            if interaction is None:
                continue
            if str(interaction.get("status") or "") != "pending":
                continue
            unsettled.append(item)
        return unsettled

    def find_child_wait_interaction(
        self, parent_turn_id: str, *, call_id: str = "", child_run_id: str = ""
    ) -> dict[str, Any] | None:
        """父任务里那一条「等这个孩子」的交互记录。

        匹配用**发起委派的那一笔调用 id**（`call_id`）：它同时写在孩子行和 pending 载荷的每一项上，
        所以不依赖宿主把某几个自定义字段抄进载荷。`child_run_id` 只在已解决、载荷被清掉之后作为兜底
        （那时 decision 里带着它）。
        """

        if not parent_turn_id or not (call_id or child_run_id):
            return None
        turn = self.get_turn(parent_turn_id) or {}
        pending = turn.get("pending_interaction") if isinstance(turn.get("pending_interaction"), Mapping) else {}
        for item in pending.get("items") or ():
            if not isinstance(item, Mapping):
                continue
            if call_id and str(item.get("tool_call_id") or "") == str(call_id):
                pass
            elif child_run_id and str(item.get("child_run_id") or "") == str(child_run_id):
                pass
            else:
                continue
            interaction_id = str(item.get("interaction_id") or "")
            if not interaction_id:
                continue
            found = self.get_interaction(interaction_id)
            if found is not None:
                return found
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_interactions WHERE project_id = ? AND turn_id = ? "
                "AND kind = 'child_wait' ORDER BY created_at DESC LIMIT 50",
                (self.project_id, str(parent_turn_id)),
            ).fetchall()
        for row in rows:
            item = self._interaction_row(row) or {}
            if call_id and str(item.get("tool_call_id") or "") == str(call_id):
                return item
            if child_run_id and _store_host._child_run_id_of(item) == str(child_run_id):
                return item
        return None

    def list_child_runs(self, parent_turn_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND parent_turn_id = ? "
                "ORDER BY created_at, child_run_id",
                (self.project_id, str(parent_turn_id)),
            ).fetchall()
        return [self._child_run_row(row) for row in rows]

    def list_session_child_runs(self, session_id: str, *, limit: int = 24) -> list[dict[str, Any]]:
        """按项目 + 会话严格隔离列出子任务（最近创建在前），供 manage_subagents 使用。"""

        safe_limit = max(1, min(int(limit or 24), 100))
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT r.* FROM agent_v2_child_runs AS r "
                "JOIN agent_v2_turns AS t "
                "  ON t.project_id = r.project_id AND t.id = r.parent_turn_id "
                "WHERE r.project_id = ? AND t.session_id = ? "
                "ORDER BY r.created_at DESC, r.child_run_id DESC LIMIT ?",
                (self.project_id, str(session_id), safe_limit),
            ).fetchall()
        return [self._child_run_row(row) for row in rows]

    def enqueue_child_message(
        self,
        child_run_id: str,
        content: str,
        *,
        sender: str = "parent",
    ) -> dict[str, Any]:
        """原子写入子任务持久化收件箱（`options_json['inbox']`，上限 16 条 / 每条 <= 4,000 字）。"""

        clean = str(content or "").strip()
        if not clean:
            raise ValueError("steering message content is required")
        if len(clean) > 4_000:
            raise ValueError("steering message content exceeds 4000 characters")
        now = _store_host._now()
        msg_id = f"cmsg_{uuid.uuid4().hex[:16]}"
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT status, options_json FROM agent_v2_child_runs "
                "WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if row is None:
                raise KeyError("child run not found")
            status = str(row["status"] or "")
            if status not in {"planned", "running"}:
                return {
                    "status": "refused",
                    "code": "child-not-active",
                    "child_status": status,
                    "reason": f"子任务当前不是活跃状态（{status}），不能注入运行中补充指令。",
                }
            options = _json(row["options_json"], {}) if "options_json" in row.keys() else {}
            if not isinstance(options, dict):
                options = {}
            if options.get("builtin_expert") and options.get("subagent_type") == "expert_reader":
                return {
                    "status": "refused",
                    "code": "reader-expert-steering-forbidden",
                    "child_status": status,
                    "reason": "为避免剧透，盲读期间不能补充说明。",
                }
            inbox = options.get("inbox")
            inbox_list = list(inbox) if isinstance(inbox, list) else []
            if len(inbox_list) >= 16:
                return {
                    "status": "refused",
                    "code": "child-inbox-full",
                    "child_status": status,
                    "reason": "子任务收件箱已满（上限 16 条），请等待其消费或完成后续跑。",
                }
            entry = {
                "id": msg_id,
                "sender": str(sender or "parent")[:40],
                "content": clean,
                "created_at": now,
                "consumed_at": "",
            }
            inbox_list.append(entry)
            options["inbox"] = inbox_list
            connection.execute(
                "UPDATE agent_v2_child_runs SET options_json = ?, updated_at = ? "
                "WHERE project_id = ? AND child_run_id = ?",
                (
                    json.dumps(options, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                    now,
                    self.project_id,
                    str(child_run_id),
                ),
            )
            pending_count = sum(
                1 for item in inbox_list if isinstance(item, Mapping) and not item.get("consumed_at")
            )
        return {
            "status": "delivered",
            "mode": "mid_run_steering",
            "child_run_id": str(child_run_id),
            "message_id": msg_id,
            "child_status": status,
            "pending_count": pending_count,
        }

    def consume_child_messages(self, child_run_id: str) -> list[dict[str, Any]]:
        """原子消费子任务收件箱中尚未读取的补充指令（标 `consumed_at` 后只返回本次新消费列表）。"""

        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT options_json FROM agent_v2_child_runs "
                "WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if row is None:
                return []
            options = _json(row["options_json"], {}) if "options_json" in row.keys() else {}
            if not isinstance(options, dict):
                return []
            inbox = options.get("inbox")
            if not isinstance(inbox, list) or not inbox:
                return []
            consumed: list[dict[str, Any]] = []
            updated_inbox: list[Any] = []
            changed = False
            for item in inbox:
                if not isinstance(item, Mapping):
                    updated_inbox.append(item)
                    continue
                if not item.get("consumed_at"):
                    updated = dict(item)
                    updated["consumed_at"] = now
                    updated_inbox.append(updated)
                    consumed.append(updated)
                    changed = True
                else:
                    updated_inbox.append(dict(item))
            if not changed:
                return []
            options["inbox"] = updated_inbox
            connection.execute(
                "UPDATE agent_v2_child_runs SET options_json = ?, updated_at = ? "
                "WHERE project_id = ? AND child_run_id = ?",
                (
                    json.dumps(options, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                    now,
                    self.project_id,
                    str(child_run_id),
                ),
            )
            return consumed

    def reserved_child_budget(self, parent_task_id: str) -> float:
        """这个父任务当前活跃（未终态）子任务预留出去的额度（孩子不各自拿一份完整额度）。"""

        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT COALESCE(SUM(budget_reserved), 0) FROM agent_v2_child_runs "
                "WHERE project_id = ? AND parent_task_id = ? AND status IN ('planned', 'running')",
                (self.project_id, str(parent_task_id)),
            ).fetchone()
        return float(row[0] or 0.0)

    def update_child_run(
        self,
        child_run_id: str,
        *,
        status: str | None = None,
        budget_used: float | None = None,
        release_budget: bool | None = None,
        result: Any = None,
        result_source: Any = None,
        result_version: Any = None,
        error_code: str | None = None,
        expected_statuses: Sequence[str] | None = None,
        expected_attempt_id: str | None = None,
        expected_fence: int | None = None,
    ) -> dict[str, Any]:
        """CAS 状态迁移。终态（失败/取消）默认**释放**预留额度，并记下真实用掉的部分。

        `expected_attempt_id`/`expected_fence` 是 SA01a 的 fencing：旧 worker 拿着已被换掉的
        attempt 写入时必领失败，不能覆盖新 attempt 或取消终态。
        """

        if status is not None and status not in {
            "planned", "running", "succeeded", "failed", "cancelled", "outcome_unknown",
        }:
            raise ValueError("invalid child run status")
        fields: list[str] = []
        values: list[Any] = []
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if budget_used is not None:
            fields.append("budget_used = ?")
            values.append(float(budget_used))
        release = release_budget
        if release is None:
            release = status in {"failed", "cancelled"}
        if release:
            fields.append("budget_reserved = 0")
        if result is not None:
            fields.append("result_json = ?")
            values.append(json.dumps(result, ensure_ascii=False, default=str))
        if result_source is not None:
            fields.append("result_source_json = ?")
            values.append(json.dumps(result_source, ensure_ascii=False, default=str))
        if result_version is not None:
            fields.append("result_version_json = ?")
            values.append(json.dumps(result_version, ensure_ascii=False, default=str))
        if error_code is not None:
            fields.append("error_code = ?")
            values.append(str(error_code))
        fields.append("updated_at = ?")
        values.append(_store_host._now())
        if not fields:  # pragma: no cover - 调用方至少要改一栏
            raise ValueError("update_child_run needs at least one field")

        where = "project_id = ? AND child_run_id = ?"
        params: list[Any] = [*values, self.project_id, str(child_run_id)]
        if expected_statuses:
            placeholders = ", ".join("?" for _ in expected_statuses)
            where += f" AND status IN ({placeholders})"
            params.extend(str(item) for item in expected_statuses)
        if expected_attempt_id is not None:
            where += " AND current_attempt_id = ?"
            params.append(str(expected_attempt_id))
        if expected_fence is not None:
            where += " AND fence = ?"
            params.append(int(expected_fence))
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                f"UPDATE agent_v2_child_runs SET {', '.join(fields)} WHERE {where}", params
            )
            if cursor.rowcount == 0:
                raise _store_host.AgentConflict("child run status changed under this writer")
            if status in self.CHILD_TERMINAL_STATUSES:
                self._record_author_child_result(connection, child_run_id)
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
        return self._child_run_row(row)

    def cancel_child_runs(self, parent_turn_id: str) -> int:
        """父任务取消：名下还活着的孩子、正在跑的 attempt 与预留额度一起收掉。

        取消版本在同一个事务里 +1：取消之后到场的旧 worker 写入会被 fencing 拒掉。
        """

        moment = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT child_run_id, current_attempt_id FROM agent_v2_child_runs "
                "WHERE project_id = ? AND parent_turn_id = ? AND status IN ('planned', 'running')",
                (self.project_id, str(parent_turn_id)),
            ).fetchall()
            for row in rows:
                attempt_id = str(row["current_attempt_id"] or "")
                if attempt_id:
                    connection.execute(
                        "UPDATE agent_v2_child_attempts SET status = 'cancelled', error_code = 'parent_cancelled', "
                        "updated_at = ?, completed_at = ? WHERE project_id = ? AND attempt_id = ? "
                        "AND status = 'running'",
                        (moment, moment, self.project_id, attempt_id),
                    )
            cursor = connection.execute(
                "UPDATE agent_v2_child_runs SET status = 'cancelled', budget_reserved = 0, "
                "cancel_version = cancel_version + 1, error_code = 'parent_cancelled', updated_at = ? "
                "WHERE project_id = ? AND parent_turn_id = ? AND status IN ('planned', 'running')",
                (moment, self.project_id, str(parent_turn_id)),
            )
            for row in rows:
                self._record_author_child_result(connection, str(row["child_run_id"]))
            return int(cursor.rowcount or 0)

    def cancel_child_run(self, child_run_id: str, *, error_code: str = "child_cancelled") -> dict[str, Any]:
        """取消**单个**孩子：取消版本 +1、在跑的 attempt 收掉、预留释放；兄弟不受影响。"""

        moment = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            run = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
            if run is None:
                raise KeyError("child run not found")
            attempt_id = str(run["current_attempt_id"] or "")
            if attempt_id:
                connection.execute(
                    "UPDATE agent_v2_child_attempts SET status = 'cancelled', error_code = ?, "
                    "updated_at = ?, completed_at = ? WHERE project_id = ? AND attempt_id = ? "
                    "AND status = 'running'",
                    (str(error_code), moment, moment, self.project_id, attempt_id),
                )
            if str(run["status"]) not in self.CHILD_TERMINAL_STATUSES:
                connection.execute(
                    "UPDATE agent_v2_child_runs SET status = 'cancelled', budget_reserved = 0, "
                    "cancel_version = cancel_version + 1, error_code = ?, updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (str(error_code), moment, self.project_id, str(child_run_id)),
                )
                self._record_author_child_result(connection, child_run_id)
            else:
                # 已经是终态：只推进取消版本，让迟到写入被拒，不改写终态。
                connection.execute(
                    "UPDATE agent_v2_child_runs SET cancel_version = cancel_version + 1, updated_at = ? "
                    "WHERE project_id = ? AND child_run_id = ?",
                    (moment, self.project_id, str(child_run_id)),
                )
            row = connection.execute(
                "SELECT * FROM agent_v2_child_runs WHERE project_id = ? AND child_run_id = ?",
                (self.project_id, str(child_run_id)),
            ).fetchone()
        return self._child_run_row(row)
