"""Child delegation, grant hooks, execution, cancellation, and result settlement for AgentService."""

from __future__ import annotations

from .agent_child_policy import (
    DEFAULT_CHILD_CONCURRENCY,
    PLOT_REVIEW_PREFIX,
    child_staging_restriction,
    normalize_target_scope,
    verified_child_scope,
)
from .agent_contracts import AUTHOR_CHILD_PREFIX, public_child_run, public_expert_kind
from .agent_core.types import Model
from .agent_store import AgentConflict
from .agent_store import AgentStore
from .agent_tool_scope import resolve_turn_scope
from .agent_tools import AgentToolContext
from .agent_tools import AgentToolRegistry
from collections.abc import Callable, Mapping
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from pathlib import Path
from typing import Any
import asyncio
import hashlib


class AgentChildServiceMixin:
    """Child delegation, grant hooks, execution, cancellation, and result settlement for AgentService."""
    def _child_delegator_for_run(
        self,
        *,
        project_id: str,
        session_id: str,
        store: AgentStore,
        context: AgentToolContext,
        registry: AgentToolRegistry,
        settings: Mapping[str, Any],
        provider: str,
        budget_ledger: Any = None,
        parent_remaining_budget: float | None = None,
        parent_request_reserve: int | None = 1,
    ) -> Any:
        """这一跑的只读子任务入口：**登记**由它做，执行交给驱动（`run_pending_child_runs`）。

        它**不建 stream factory**：这一跑的主执行只允许创建一个本地 stream（`test_core_service_flow`
        有这条守卫），而登记根本不需要模型面。真正的执行在驱动里另建实例（那条路不在回合内，也在
        自己的执行槽里）。

        默认给主代理留一次收尾请求。已结束主任务的作者追问可传 0，固定额度的专用审查传 None。
        """

        import uuid as _uuid

        from .agent_child_runner import ReadonlyChildRunner
        from .agent_child_scope import ChildMaterialScope, build_scope_fact, material_reader

        notes_root = Path(self.notes_root_provider(project_id)).resolve()
        story_store = store.story_store
        # HR01：范围事实由服务端从**父任务已解析好的范围**算出（模型参数碰不到它），登记与执行
        # 都走同一份判定。旧的「同项目 get_entity 存在就算可读」不再用作读资格。
        # 必须用 `resolve_turn_scope` 的结果，而不是快照原始字段：「本章视角」在快照里根本没有那个
        # id，直接取字段会把 POV 档退化成作者档。
        snapshot = dict(context.context_snapshot or {})
        try:
            resolved = resolve_turn_scope(story_store, snapshot)
        except Exception:  # noqa: BLE001 - 解不出来就让事实缺 POV，执行时按不可核验处理
            resolved = {}
        scope_fact = build_scope_fact({**snapshot, **resolved})
        scope = ChildMaterialScope(story_store, scope_fact)
        root_task_id = str(context.turn_id)
        # 无 typed 账时仍走原有的固定额度准入。
        parent_remaining = (
            float(parent_remaining_budget)
            if parent_remaining_budget is not None
            else float(self.agent_root_request_limit)
        )
        reserver, settler = (
            self._child_grant_hooks(budget_ledger, root_task_id=root_task_id)
            if budget_ledger is not None
            else (None, None)
        )

        async def available_requests() -> int:
            # 以委派当时的余额为准。两份账都含子任务预留，取较小值，不能重复扣减。
            live = await budget_ledger.balance(root_task_id=root_task_id, limit=self.agent_root_request_limit)
            available = int(live["available"])
            local = store.get_root_budget(root_task_id)
            if local is not None:
                available = min(available, int(local["available"]))
            return max(0, available - int(parent_request_reserve or 0))

        return ReadonlyChildRunner(
            registry=registry,
            journal=store,
            story_store=story_store,
            notes_root=notes_root,
            # 登记不需要模型面：这一跑的委派入口只负责 `start`。
            stream_fn=None,
            model=None,
            parent_context=context,
            scope_fact=scope_fact,
            scope_refs=(),
            scope_validator=scope.allowed,
            parent_remaining_budget=parent_remaining,
            visible_tool_names=tuple(
                definition.name for definition in registry.visible_definitions(context)
            ),
            child_run_id_factory=lambda: f"child_{_uuid.uuid4().hex}",
            # 带 `explain` 的读取器：读不到时要能分清「范围没提供」与「这一跑缺项」。
            material_reader=material_reader(scope),
            # SA01a：子运行自带根绑定与绝对期限（登记时算一次，之后不刷新）。
            root_task_id=root_task_id,
            deadline_factory=lambda: self._child_deadline_for(store, context),
            root_budget_limit=float(self.agent_root_request_limit),
            grant_reserver=reserver,
            grant_settler=settler,
            available_requests=(
                available_requests if budget_ledger is not None and parent_request_reserve is not None else None
            ),
            on_schedule_background=lambda: self.schedule_child_driver(project_id),
            on_cancel_child=lambda turn_id, cid: self.cancel_child_run(
                project_id, session_id, turn_id, cid
            ),
            live_progress_lookup=lambda cid: dict(
                getattr(self, "_live_child_progress", {}).get((project_id, str(cid))) or {}
            ) or None,
        )

    def _child_grant_hooks(self, ledger: Any, *, root_task_id: str) -> tuple[Any, Any]:
        """子任务划拨的 typed 入口：预留占住根额度，结算按孩子真实消耗（AC31/32）。"""

        limit = float(self.agent_root_request_limit)

        async def reserver(spawn_identity: str, amount: float) -> str | None:
            reservation = await ledger.reserve(
                root_task_id=str(root_task_id),
                dispatch_identity=f"grant:{spawn_identity}",
                amount=int(max(1, int(amount))),
            )
            reservation_id = str(getattr(reservation, "reservation_id", ""))
            return reservation_id or None

        async def settler(spawn_identity: str, state: str, actual: float | None, note: str) -> None:
            reservation_id = await ledger.find_reserved(
                root_task_id=str(root_task_id), dispatch_identity=f"grant:{spawn_identity}"
            )
            if not reservation_id:
                return
            if state == "settled":
                await ledger.settle(reservation_id, actual=int(actual or 0))
            elif state == "unknown":
                await ledger.settle(reservation_id, unknown=True, note=note)
            else:
                await ledger.settle(reservation_id, release=True, note=note)

        void = limit  # 保留 limit 读取，便于以后按 owner 覆盖
        assert void > 0
        return reserver, settler

    def _child_deadline_for(self, store: AgentStore, context: AgentToolContext) -> str:
        """子任务从本次登记起计时，父任务的期限仍锚定原 attempt。重放和恢复沿用已存期限。"""

        parent_seconds = self.agent_run_deadline_seconds
        child_seconds = getattr(self, "child_deadline_seconds", None)
        now = datetime.now(timezone.utc)
        deadlines: list[datetime] = []
        if child_seconds is not None and float(child_seconds) > 0:
            deadlines.append(now + timedelta(seconds=float(child_seconds)))
        if parent_seconds is not None and float(parent_seconds) > 0:
            attempt = store.get_attempt(str(context.attempt_id or "")) or {}
            try:
                started = datetime.fromisoformat(str(attempt.get("created_at") or "").strip())
            except ValueError:
                started = now
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            deadlines.append(started + timedelta(seconds=float(parent_seconds)))
        return min(deadlines).isoformat() if deadlines else ""

    async def run_pending_child_runs(
        self,
        project_id: str,
        *,
        limit: int = DEFAULT_CHILD_CONCURRENCY,
        orphan_grace_seconds: float = 300.0,
    ) -> list[dict[str, Any]]:
        """领并跑完登记在册的只读子任务，然后把父任务等的那一笔结算掉、唤醒它（HA05 第 3–4 层）。

        父任务在委派那一刻已经挂起并**释放了自己的执行槽**（`ToolDeferred` → 持久交互 + checkpoint），
        所以每个孩子用它**自己**的执行身份跑：执行权是 `agent_v2_child_runs` 上的 CAS
        （`planned` → `running`），两个 driver 抢同一条孩子只有一个能进；已经终态的直接读回结果。
        """

        lock = self._child_run_locks.get(project_id)
        if lock is None:
            lock = asyncio.Lock()
            self._child_run_locks[project_id] = lock
        async with lock:
            return await self._run_pending_child_runs_locked(
                project_id, limit=limit, orphan_grace_seconds=orphan_grace_seconds
            )

    async def _run_pending_child_runs_locked(
        self,
        project_id: str,
        *,
        limit: int = DEFAULT_CHILD_CONCURRENCY,
        orphan_grace_seconds: float = 300.0,
    ) -> list[dict[str, Any]]:
        store = self._store(project_id)
        reports: list[dict[str, Any]] = []
        # 先把「孩子终态已落、父等待还没结算」这一类补齐（崩溃/抢占留下的窗口）：
        # 只消费既有结果，不重跑模型、不新增行或额度，而且结算本身幂等。
        # 单条历史异常行绝不能毒死整项目的驱动循环，阻断后续新登记的 planned 子代理领取。
        for row in store.list_unsettled_terminal_child_runs():
            try:
                reports.append(await self._settle_terminal_child_run(project_id, store, row))
            except Exception:  # noqa: BLE001 - 单条历史补结算失败不得阻断新子代理执行
                continue

        # 单项目单驱动批次拥有权由外层 `lock` 保护，防止后台 `_drive_child_runs` 抢走
        # 同批后续子任务导致调用方丢报告；本批次内所有已领取的子任务通过 Semaphore + gather
        # 真正并发执行（取消路径不拿这把锁，因此仍可即时中断在跑子任务）。
        concurrency = max(1, int(DEFAULT_CHILD_CONCURRENCY))
        semaphore = asyncio.Semaphore(concurrency)
        handled_ids: set[str] = set()
        worker_id = "child-runner"
        remaining_budget = max(1, int(limit))

        while len(handled_ids) < remaining_budget:
            claimed_batch: list[tuple[Mapping[str, Any], Mapping[str, Any] | None, bool]] = []
            claimable = store.list_claimable_child_runs(
                limit=remaining_budget, orphan_grace_seconds=orphan_grace_seconds
            )
            for row in claimable:
                child_run_id = str(row.get("child_run_id") or "")
                if not child_run_id or child_run_id in handled_ids:
                    continue
                requeued = str(row.get("status") or "") == "running"
                turn = store.get_turn(str(row.get("parent_turn_id") or "")) or {}
                if self._child_scope_fact_for_row(store, row, turn) is None:
                    handled_ids.add(child_run_id)
                    claimed_batch.append((dict(row), None, requeued))
                    continue
                claimed = store.claim_child_attempt(
                    child_run_id,
                    worker_id=worker_id,
                    orphan_grace_seconds=orphan_grace_seconds,
                )
                if claimed is None:
                    if claimed_batch:
                        # 本批已经占住共享执行池/根内并发槽位：留待本批结束后下一轮继续领，
                        # 绝不能提前标成已处理而丢掉同批后续子任务。
                        break
                    handled_ids.add(child_run_id)
                    claimed_batch.append((dict(row), None, requeued))
                    continue
                handled_ids.add(child_run_id)
                claimed_row = dict(claimed["run"])
                claimed_batch.append((claimed_row, dict(claimed["attempt"]), requeued))
                self._emit_child_progress(project_id, claimed_row, activity="协作助手正在整理参考资料。")
                c_turn_id = str(claimed_row.get("parent_turn_id") or "")
                c_session_id = str(claimed_row.get("session_id") or turn.get("session_id") or "")
                if c_session_id and c_turn_id:
                    await self._notify_session(project_id, c_session_id)
                if len(handled_ids) >= remaining_budget:
                    break
            if not claimed_batch:
                break

            scope_locks: dict[tuple[str, str], asyncio.Lock] = getattr(self, "_staged_scope_locks", None)
            if scope_locks is None:
                scope_locks = {}
                self._staged_scope_locks = scope_locks

            async def _exec_claimed(
                c_row: Mapping[str, Any],
                c_attempt: Mapping[str, Any] | None,
                c_requeued: bool,
            ) -> dict[str, Any]:
                c_options = c_row.get("options") if isinstance(c_row.get("options"), Mapping) else {}
                c_profile = str(c_row.get("profile") or "").strip()
                c_target = normalize_target_scope(
                    str(c_options.get("target_scope") or ""),
                    profile=c_profile,
                    material_refs=tuple(str(r) for r in (c_row.get("material_refs") or ())),
                    scope_fact=c_row.get("scope_fact") if isinstance(c_row.get("scope_fact"), Mapping) else None,
                )
                scope_lock: asyncio.Lock | None = None
                if c_profile == "staged-collaboration" and c_target:
                    lock_key = (str(project_id), c_target)
                    scope_lock = scope_locks.get(lock_key)
                    if scope_lock is None:
                        scope_lock = asyncio.Lock()
                        scope_locks[lock_key] = scope_lock
                if scope_lock is not None:
                    async with scope_lock:
                        async with semaphore:
                            return await self._run_one_child_run(
                                project_id,
                                store,
                                c_row,
                                requeued_as_orphan=c_requeued,
                                orphan_grace_seconds=orphan_grace_seconds,
                                attempt=c_attempt,
                                worker_id=worker_id,
                            )
                async with semaphore:
                    try:
                        return await self._run_one_child_run(
                            project_id,
                            store,
                            c_row,
                            requeued_as_orphan=c_requeued,
                            orphan_grace_seconds=orphan_grace_seconds,
                            attempt=c_attempt,
                            worker_id=worker_id,
                        )
                    except Exception:
                        cid = str(c_row.get("child_run_id") or "")
                        if not cid.startswith(AUTHOR_CHILD_PREFIX) or not c_attempt:
                            raise
                        # Provider construction may fail before the runner takes
                        # over. Never re-dispatch a question with an uncertain result.
                        charged = store.child_charged_requests(cid)
                        try:
                            terminal = store.complete_child_attempt(
                                c_attempt["attempt_id"], worker_id=worker_id,
                                lease_token=c_attempt["lease_token"],
                                status="outcome_unknown" if charged else "failed",
                                error_code="child_outcome_unknown" if charged else "provider_unavailable",
                            )
                        except AgentConflict:
                            terminal = store.get_child_run(cid) or {}
                            if terminal.get("status") not in store.CHILD_TERMINAL_STATUSES:
                                raise
                        return await self._settle_terminal_child_run(project_id, store, terminal)

            batch_reports = await asyncio.gather(
                *[_exec_claimed(c_row, c_attempt, c_requeued) for c_row, c_attempt, c_requeued in claimed_batch]
            )
            reports.extend(batch_reports)
        return reports

    def _emit_child_progress(
        self,
        project_id: str,
        row: Mapping[str, Any],
        *,
        current_tool: str = "",
        activity: str = "",
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        """发布轻量 ephemeral `child_progress` 事件（不写 SQLite，不推进 durable sequence）。"""

        turn_id = str(row.get("parent_turn_id") or "")
        session_id = str(row.get("session_id") or "")
        if not session_id and turn_id:
            try:
                turn = self._store(project_id).get_turn(turn_id) or {}
                session_id = str(turn.get("session_id") or "")
            except Exception:  # noqa: BLE001
                session_id = ""
        if not session_id:
            return
        options = row.get("options") if isinstance(row.get("options"), Mapping) else {}
        payload: dict[str, Any] = {
            "child_run_id": str(row.get("child_run_id") or ""),
            "tool_call_id": str(row.get("call_id") or ""),
            "status": "running",
            "profile": str(row.get("profile") or ""),
            "instruction": str(row.get("instruction") or "")[:200],
            "role": str(options.get("role") or "")[:80],
            "subagent_type": str(options.get("subagent_type") or "")[:64],
            **public_expert_kind(options),
            "model_tier": str(options.get("model_tier") or "inherit"),
            "execution_mode": str(options.get("execution_mode") or "sync"),
            "target_scope": str(options.get("target_scope") or "")[:120],
            "continued_from_child_run_id": str(options.get("continued_from_child_run_id") or "")[:120],
            "charged": float(row.get("budget_used") or 0.0),
            "granted": float(row.get("budget_reserved") or row.get("budget_requested") or 0.0),
            "current_tool": str(current_tool or ""),
            "activity": str(activity or ""),
        }
        if isinstance(extra, Mapping):
            for key in (
                "child_run_id",
                "tool_call_id",
                "status",
                "profile",
                "instruction",
                "role",
                "subagent_type",
                "model_tier",
                "execution_mode",
                "target_scope",
                "continued_from_child_run_id",
                "charged",
                "granted",
                "current_tool",
                "activity",
                "error_code",
            ):
                if key in extra:
                    payload[key] = extra[key]
        child_run_id = str(payload.get("child_run_id") or "")
        if child_run_id:
            live_progress = getattr(self, "_live_child_progress", None)
            if not isinstance(live_progress, dict):
                live_progress = {}
                self._live_child_progress = live_progress
            if str(payload.get("status") or "running") in {
                "succeeded", "failed", "cancelled", "outcome_unknown"
            }:
                live_progress.pop((project_id, child_run_id), None)
            else:
                live_progress[(project_id, child_run_id)] = {
                    "charged": float(payload.get("charged") or 0.0),
                    "granted": float(payload.get("granted") or 0.0),
                    "current_tool": str(payload.get("current_tool") or ""),
                    "activity": str(payload.get("activity") or ""),
                }
        event = {
            "project_id": str(project_id),
            "session_id": session_id,
            "turn_id": turn_id,
            "type": "child_progress",
            "status": "running",
            "payload": payload,
        }
        try:
            self._publish(project_id, session_id, event)
        except Exception:  # noqa: BLE001 - 实时进度推送失败不得影响子运行执行
            return

    def _resolve_child_custom_agent_overlay(
        self, store: AgentStore, custom_agent_id: str, notes_root: Path
    ) -> str:
        """读取项目内自定义智能体的 SOUL.md / persona_prompt（仅作低优先级偏好覆层）。"""

        agent_id = str(custom_agent_id or "").strip()
        if not agent_id:
            return ""
        try:
            from .agent_environment import AgentEnvironment
            from .agent_simulations import get_story_custom_agent

            custom_agent = get_story_custom_agent(store.story_store, agent_id)
        except Exception:  # noqa: BLE001
            return ""
        if custom_agent is None or custom_agent.get("enabled") is False:
            return ""
        try:
            env = AgentEnvironment(notes_root, agent_id)
            soul = env.read_soul().strip()
        except Exception:  # noqa: BLE001
            soul = ""
        text = soul or str(custom_agent.get("persona_prompt") or "").strip()
        return text[:4_000]

    def _resolve_child_model_config(
        self,
        project_id: str,
        store: AgentStore,
        *,
        parent_attempt: Mapping[str, Any],
        parent_session: Mapping[str, Any],
        turn: Mapping[str, Any],
        model_tier: str = "inherit",
        child_custom_agent_id: str = "",
    ) -> tuple[dict[str, Any], str, str, int | None, int | None, str, dict[str, Any] | None]:
        """继承父任务真实生效的模型配置（含自定义 agent profile / provider_route / reasoning_effort / model_tier）。"""

        settings = dict(parent_attempt.get("config") or {})
        effective_provider = str(settings.get("provider") or "")
        effective_model = str(settings.get("model") or "")
        raw_cw = settings.get("context_window")
        effective_context_window = int(raw_cw) if isinstance(raw_cw, int) and raw_cw > 0 else None
        raw_out = settings.get("max_output_tokens")
        effective_output_tokens = int(raw_out) if isinstance(raw_out, int) and raw_out > 0 else None
        turn_ctx = turn.get("context") if isinstance(turn.get("context"), Mapping) else {}
        effective_reasoning_effort = str(
            turn_ctx.get("reasoning_effort") or settings.get("reasoning_effort") or "none"
        )
        custom_endpoint_override: dict[str, Any] | None = None

        session_ctx = parent_session.get("context") if isinstance(parent_session, Mapping) else {}
        explicit_child_agent = str(child_custom_agent_id or "").strip()
        custom_agent_id = explicit_child_agent or (
            str(session_ctx.get("custom_agent_id") or "").strip()
            if isinstance(session_ctx, Mapping)
            else ""
        )
        if custom_agent_id:
            try:
                from .agent_environment import resolve_endpoint_for_agent
                from .agent_simulations import get_story_custom_agent

                custom_agent = get_story_custom_agent(store.story_store, custom_agent_id)
            except Exception as exc:  # noqa: BLE001 - 显式指定的子代理必须可解析；会话级安全回退
                if explicit_child_agent:
                    raise RuntimeError(f"child-custom-agent-unavailable: {custom_agent_id}") from exc
                custom_agent = None
            if explicit_child_agent and (custom_agent is None or custom_agent.get("enabled") is False):
                raise RuntimeError(f"child-custom-agent-unavailable: {custom_agent_id}")
            if custom_agent is not None and custom_agent.get("enabled") is not False:
                agent_model_profile = (
                    custom_agent.get("model_profile")
                    if isinstance(custom_agent.get("model_profile"), Mapping)
                    else {}
                )
                profile_cw = agent_model_profile.get("context_window_override")
                if isinstance(profile_cw, int) and profile_cw > 0:
                    effective_context_window = profile_cw
                profile_max_tokens = agent_model_profile.get("max_output_tokens") or custom_agent.get("max_output_tokens")
                if isinstance(profile_max_tokens, int) and profile_max_tokens > 0:
                    effective_output_tokens = (
                        min(effective_output_tokens, profile_max_tokens)
                        if effective_output_tokens is not None
                        else profile_max_tokens
                    )
                if agent_model_profile.get("reasoning_effort"):
                    effective_reasoning_effort = str(agent_model_profile["reasoning_effort"])
                agent_provider_route = str(custom_agent.get("provider_route") or "").strip()
                agent_model_override = str(custom_agent.get("model") or "").strip()
                has_profile_override = any(
                    agent_model_profile.get(k) not in (None, "", [])
                    for k in ("reasoning_effort", "context_window_override", "max_output_tokens", "temperature", "top_p", "timeout_seconds")
                )
                if (agent_provider_route or agent_model_override or has_profile_override) and self.stream_fn_factory is None:
                    resolved_ep = resolve_endpoint_for_agent(
                        store.story_store,
                        provider_route=agent_provider_route,
                        model=agent_model_override,
                        model_profile=agent_model_profile,
                    )
                    effective_provider = str(resolved_ep.get("provider") or effective_provider)
                    effective_model = str(resolved_ep.get("model") or effective_model)
                    if resolved_ep.get("context_window"):
                        effective_context_window = int(resolved_ep["context_window"])
                    if resolved_ep.get("max_output_tokens"):
                        ep_out = int(resolved_ep["max_output_tokens"])
                        effective_output_tokens = (
                            min(effective_output_tokens, ep_out)
                            if effective_output_tokens is not None
                            else ep_out
                        )
                    if resolved_ep.get("reasoning_effort"):
                        effective_reasoning_effort = str(resolved_ep["reasoning_effort"])
                    custom_endpoint_override = resolved_ep

        normalized_tier = str(model_tier or "inherit").strip().lower()
        if normalized_tier == "fast" and custom_endpoint_override is None:
            # 轻量档位：优先路由到作者配置的 fast 子代理槽位；不可用或未配置时降为无重推理回退父模型。
            effective_reasoning_effort = "none"
            fast_provider = ""
            fast_model = ""
            try:
                from .model_settings import get_model_settings, normalize_provider_name

                ms = get_model_settings(store.story_store)
                raw_fp = str(ms.get("subagent_fast_provider") or "").strip()
                fast_provider = (
                    normalize_provider_name(raw_fp)
                    if raw_fp and raw_fp.lower() != "offline"
                    else ""
                )
                fast_model = str(ms.get("subagent_fast_model") or "").strip()
            except Exception:  # noqa: BLE001 - 设置不可读时退回父 attempt 配置快照
                raw_fp = str(settings.get("subagent_fast_provider") or "").strip()
                fast_provider = raw_fp.lower() if raw_fp and raw_fp.lower() != "offline" else ""
                fast_model = str(settings.get("subagent_fast_model") or "").strip()
            if fast_provider or fast_model:
                if self.stream_fn_factory is None:
                    try:
                        from .agent_environment import resolve_endpoint_for_agent

                        resolved_fast = resolve_endpoint_for_agent(
                            store.story_store,
                            provider_route=fast_provider,
                            model=fast_model,
                            model_profile={"reasoning_effort": "none"},
                        )
                        effective_provider = str(resolved_fast.get("provider") or effective_provider)
                        effective_model = str(resolved_fast.get("model") or effective_model)
                        if resolved_fast.get("context_window"):
                            effective_context_window = int(resolved_fast["context_window"])
                        if resolved_fast.get("max_output_tokens"):
                            ep_out = int(resolved_fast["max_output_tokens"])
                            effective_output_tokens = (
                                min(effective_output_tokens, ep_out)
                                if effective_output_tokens is not None
                                else ep_out
                            )
                        effective_reasoning_effort = "none"
                        custom_endpoint_override = resolved_fast
                    except Exception:  # noqa: BLE001 - fast 槽位不可用时优雅回退父模型（降推理）
                        import logging as _logging

                        _logging.getLogger(__name__).warning(
                            "fast subagent slot unavailable (provider=%s, model=%s); falling back to parent model",
                            fast_provider,
                            fast_model,
                        )
                else:
                    if fast_provider:
                        effective_provider = fast_provider
                    if fast_model:
                        effective_model = fast_model

        settings["provider"] = effective_provider
        settings["model"] = effective_model
        if effective_context_window is not None:
            settings["context_window"] = effective_context_window
        if effective_output_tokens is not None:
            settings["max_output_tokens"] = effective_output_tokens
        settings["reasoning_effort"] = effective_reasoning_effort
        return (
            settings,
            effective_provider,
            effective_model,
            effective_context_window,
            effective_output_tokens,
            effective_reasoning_effort,
            custom_endpoint_override,
        )

    async def _run_one_child_run(
        self,
        project_id: str,
        store: AgentStore,
        row: Mapping[str, Any],
        *,
        requeued_as_orphan: bool = False,
        orphan_grace_seconds: float = 300.0,
        attempt: Mapping[str, Any] | None = None,
        worker_id: str = "",
        scoped_materials: Mapping[str, Mapping[str, Any]] | None = None,
        creative_material: str = "",
        dispatch_allowed: Callable[[], bool] | None = None,
        host_timeout_expired: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        from .agent_child_runner import ReadonlyChildRunner
        from .agent_child_scope import CHILD_SCOPE_UNPROVABLE, ChildMaterialScope, material_reader

        child_run_id = str(row.get("child_run_id") or "")
        turn = store.get_turn(str(row.get("parent_turn_id") or "")) or {}
        session_id = str(row.get("session_id") or turn.get("session_id") or "")
        # HR01：执行/恢复只能按**持久事实**重建父任务那一刻的范围。拿不出可核验事实就不跑模型 ——
        # 不能按当前默认配置/作者档补算，也不能把「没范围」当成「全部范围」。
        scope_fact = self._child_scope_fact_for_row(store, row, turn)
        if scope_fact is None:
            return await self._fail_unprovable_child_run(
                project_id, store, row, requeued_as_orphan=requeued_as_orphan
            )
        parent_attempt = store.get_attempt(str(row.get("parent_attempt_id") or "")) or {}
        parent_session = store.get_session(session_id) or {}
        row_options = dict(row.get("options") or {}) if isinstance(row.get("options"), Mapping) else {}
        model_tier = str(row_options.get("model_tier") or "inherit").strip().lower()
        child_custom_agent_id = str(row_options.get("custom_agent_id") or "").strip()
        try:
            (
                settings,
                provider,
                model_id,
                effective_context_window,
                effective_output_tokens,
                effective_reasoning_effort,
                custom_endpoint_override,
            ) = self._resolve_child_model_config(
                project_id,
                store,
                parent_attempt=parent_attempt,
                parent_session=parent_session,
                turn=turn,
                model_tier=model_tier,
                child_custom_agent_id=child_custom_agent_id,
            )
        except RuntimeError as exc:
            if "child-custom-agent-unavailable" not in str(exc):
                raise
            return await self._fail_unavailable_custom_agent_child(
                project_id, store, row, child_custom_agent_id, requeued_as_orphan=requeued_as_orphan
            )
        scope = ChildMaterialScope(
            store.story_store, scope_fact, context_window=effective_context_window
        )
        notes_root = Path(self.notes_root_provider(project_id)).resolve()
        custom_agent_overlay = (
            self._resolve_child_custom_agent_overlay(store, child_custom_agent_id, notes_root)
            if child_custom_agent_id
            else ""
        )
        subagent_type = str(row_options.get("subagent_type") or "").strip().lower()
        prose_excerpts = ()
        if row_options.get("builtin_expert") and "read_chapter" in (row.get("tools") or ()):
            from .agent_experts import PROSE_REVIEWERS, prose_review_material

            if subagent_type in PROSE_REVIEWERS:
                previous_id = row_options.get("continued_from_child_run_id")
                previous = store.get_child_run(previous_id) if previous_id else None
                if not previous_id or (previous and previous["parent_turn_id"] == row["parent_turn_id"]):
                    creative_material, prose_excerpts = prose_review_material(
                        scope, turn, creative_material, followup=bool(previous_id),
                    )
        if subagent_type and not row_options.get("builtin_expert") and hasattr(store, "get_session_subagent_definition"):
            try:
                sub_def = store.get_session_subagent_definition(session_id, subagent_type)
            except Exception:  # noqa: BLE001
                sub_def = None
            if isinstance(sub_def, Mapping):
                sub_prompt = str(sub_def.get("system_prompt") or "").strip()
                if sub_prompt:
                    custom_agent_overlay = (
                        f"{custom_agent_overlay}\n\n{sub_prompt}" if custom_agent_overlay else sub_prompt
                    )[:4_000]
        # 孩子的执行身份与父任务**分开**：独立 run/attempt 对象由 `ReadonlyChildRunner.execute`
        # 在同一子行上领取（lease/fencing），这里的上下文只是工具调用的 provenance 与取消源。
        # 读工具不写 operation journal，所以子工具调用不形成业务写入。
        from .agent_authorization import normalize_authorization_mode

        parent_auth_mode = normalize_authorization_mode(
            parent_session.get("authorization_mode") or "auto"
        )
        child_context_snapshot = dict(scope.context_snapshot())
        # Also cover pending rows admitted before the continuation grant was narrowed.
        parent_snapshot = turn.get("context")
        if isinstance(parent_snapshot, Mapping) and child_staging_restriction(parent_snapshot):
            child_context_snapshot["write_policy"] = "no_write"
        parent_attempt_id = str(row.get("parent_attempt_id") or "")
        if parent_attempt_id:
            child_context_snapshot["_operation_attempt_id"] = parent_attempt_id
        context = AgentToolContext(
            project_id=project_id,
            session_id=session_id,
            turn_id=str(row.get("parent_turn_id") or ""),
            run_id=str(row.get("run_id") or ""),
            attempt_id=str(row.get("current_attempt_id") or ""),
            store=store.story_store,
            agent_store=store,
            notes_root=notes_root,
            workspace_root=Path(self.workspace_root_provider(project_id)).resolve(),
            operation_journal=store,
            authorization_mode=parent_auth_mode,
            # 与父任务**同一份** POV/时点/作用域档（不是会话当前设置）：孩子自己的读工具与
            # 初始资料因此拿的是同一条范围判定。
            context_snapshot=child_context_snapshot,
            # 不设 `worker_id`/`lease_token`：孩子的执行权是那条孩子行上的 CAS，不是父任务的租约。
            # `CoreHarness` 对没有服务租约的调用者本来就不落 exposure manifest（那条分支就是给
            # 「没有服务持久化边界」的调用者留的）。
            model_provider=provider,
            model_id=model_id,
            model_context_window=effective_context_window,
        )
        # 划拨结算只在孩子**已经领取并跑完**之后才需要账本；这里不提前 await 打开句柄，
        # 否则会给另一个 driver pass 插队领取的窗口（显式 run_pending_child_runs 会先输）。
        async def settler(spawn_identity: str, state: str, actual, note: str) -> None:  # noqa: ANN001
            ledger = await self._budget_ledger(project_id)
            root_task_id = str(row.get("root_task_id") or "")
            await ledger.ensure_root(
                root_task_id=root_task_id,
                session_id=session_id,
                limit=float(self.agent_root_request_limit),
                dispatch_limit=int(self.agent_root_dispatch_limit),
            )
            _reserver, settle = self._child_grant_hooks(ledger, root_task_id=root_task_id)
            await settle(spawn_identity, state, actual, note)

        if custom_endpoint_override is not None:
            from .agent_runtime.provider import OpenAICompatStreamFn
            from .agent_service import (
                ASSISTANT_DELTA_BATCH_CHARS,
                ASSISTANT_DELTA_BATCH_MAX_WAIT_SECONDS,
                agent_wire_headers,
            )

            child_stream_fn = OpenAICompatStreamFn(
                base_url=custom_endpoint_override["base_url"],
                provider=custom_endpoint_override["provider"],
                endpoint_kind=custom_endpoint_override["endpoint_kind"],
                model_name=custom_endpoint_override["model"],
                api_key=custom_endpoint_override["api_key"],
                timeout_seconds=float(custom_endpoint_override["timeout_seconds"] or 120.0),
                header_builder=lambda _payload: agent_wire_headers(
                    custom_endpoint_override["provider"],
                    session_id,
                    project_id,
                ),
                session_id=session_id,
                text_delta_batch_chars=ASSISTANT_DELTA_BATCH_CHARS,
                text_delta_batch_max_wait_seconds=ASSISTANT_DELTA_BATCH_MAX_WAIT_SECONDS,
                context_policy_options=settings.get("context_policy_options"),
                temperature=custom_endpoint_override.get("temperature"),
                top_p=custom_endpoint_override.get("top_p"),
                reasoning_effort_override=(
                    effective_reasoning_effort if effective_reasoning_effort not in ("", "none") else None
                ),
            )
        else:
            child_stream_fn = self._core_stream_fn(
                store.story_store,
                settings,
                provider=provider,
                model=model_id,
                session_id=session_id,
                project_id=project_id,
            )

        async def _on_child_progress(progress_payload: Mapping[str, Any]) -> None:
            self._emit_child_progress(project_id, row, extra=progress_payload)

        runner = ReadonlyChildRunner(
            registry=self.registry_factory(),
            journal=store,
            story_store=store.story_store,
            notes_root=notes_root,
            stream_fn=child_stream_fn,
            model=Model(
                id=model_id,
                provider=provider,
                context_window=effective_context_window,
                max_output_tokens=effective_output_tokens,
            ),
            parent_context=context,
            scope_fact=scope_fact,
            scope_refs=tuple(str(item) for item in (row.get("material_refs") or ())),
            # 孩子的额度已经在登记时从根余额划拨（不再二次扣减）；执行本身不再需父余额。
            parent_remaining_budget=float(row.get("budget_reserved") or 0.0),
            visible_tool_names=tuple(str(item) for item in (row.get("tools") or ())),
            child_run_id_factory=lambda: child_run_id,
            scope_validator=scope.allowed,
            # 带 `explain` 的读取器：读不到时要能分清「范围没提供」与「这一跑缺项」。
            material_reader=scoped_materials.get if scoped_materials is not None else material_reader(scope),
            dispatch_allowed=dispatch_allowed,
            call_id=str(row.get("call_id") or ""),
            model_action_id=str(row.get("model_action_id") or ""),
            grant_settler=settler,
            reasoning_effort=effective_reasoning_effort,
            settings_snapshot=settings,
            on_progress=_on_child_progress,
            custom_agent_overlay=custom_agent_overlay,
            creative_material=creative_material,
            prose_excerpts=prose_excerpts,
        )
        if child_run_id.startswith(AUTHOR_CHILD_PREFIX):
            from .agent_plot_reviewer import bind_review_findings

            try:
                await bind_review_findings(self, store, session_id, row, runner)
            except AgentConflict:
                # Without a verified binding, execute's preflight will fail the
                # claimed attempt and release its grant before any dispatch.
                runner.plot_findings_ref = ""
        payload = await runner.execute(
            child_run_id,
            attempt=attempt,
            worker_id=worker_id,
            orphan_grace_seconds=orphan_grace_seconds,
            host_timeout_expired=host_timeout_expired,
        )
        settled = await self._settle_child_wait(project_id, store, row, payload)
        return {
            "child_run_id": child_run_id,
            "payload": dict(payload),
            "parent": settled,
            "requeued_as_orphan": requeued_as_orphan,
            "provider": provider,
            "model": model_id,
        }

    async def _settle_terminal_child_run(
        self,
        project_id: str,
        store: AgentStore,
        row: Mapping[str, Any],
    ) -> dict[str, Any]:
        """把一条**已经是终态**的孩子的结果结算给父任务（不跑模型）。"""

        from .agent_child_runner import _payload_from_row

        child_run_id = str(row.get("child_run_id") or "")
        payload = dict(_payload_from_row(row))
        status = str(payload.get("status") or row.get("status") or "")
        charged = float(store.child_charged_requests(child_run_id))
        # 崩溃可能停在「终态已落、划拨还没结算」这一格：按终态与累计消耗补结算（幂等）。
        # 从未派发的取消必须释放；未知按未知保留；其余按实际用量结清。
        if status == "outcome_unknown":
            state, actual = "unknown", None
        elif status == "cancelled" and charged <= 0.0:
            state, actual = "released", None
        else:
            state, actual = "settled", charged
        await self._settle_child_grant(
            store,
            root_task_id=str(row.get("root_task_id") or row.get("parent_task_id") or ""),
            spawn_identity=str(row.get("spawn_identity") or ""),
            state=state,
            actual=actual,
            note="terminal child settled without a runner",
            project_id=project_id,
        )
        settled = await self._settle_child_wait(project_id, store, row, payload)
        return {
            "child_run_id": child_run_id,
            "payload": payload,
            "parent": settled,
            "requeued_as_orphan": False,
            "settled_terminal": True,
        }

    def _child_scope_fact_for_row(
        self,
        store: AgentStore,
        row: Mapping[str, Any],
        turn: Mapping[str, Any],
    ) -> Mapping[str, Any] | None:
        """仅无范围事实和指纹的旧行可回填。子任务可能比父任务更窄，损坏时不得退回父范围。"""

        if row.get("scope_fact") is not None or row.get("scope_fingerprint"):
            return verified_child_scope(
                row.get("scope_fact"), expected_fingerprint=str(row.get("scope_fingerprint") or ""),
            )
        return self._backfill_child_scope_fact(store, row, turn)

    def _backfill_child_scope_fact(
        self,
        store: AgentStore,
        row: Mapping[str, Any],
        turn: Mapping[str, Any],
    ) -> Mapping[str, Any] | None:
        """旧行回填：父提交里的 `scope_snapshot` 是**当时**持久下来的同一份快照。

        可确定性引用它（不可变、服务端写的），所以旧行不是一律判死；但**会话当前设置/默认配置**
        不是历史事实，这里一律不读。回填出来的事实必须能证明 POV 或显式作者档，否则算不可核验。
        """

        from .agent_child_scope import build_scope_fact

        request_id = str(turn.get("request_id") or "")
        session_id = str(row.get("session_id") or turn.get("session_id") or "")
        if not request_id or not session_id:
            return None
        try:
            submission = store.get_submission_private(session_id, request_id)
        except Exception:  # noqa: BLE001 - 读不出父快照就只能算不可核验
            return None
        snapshot = dict((submission or {}).get("scope_snapshot") or {})
        source = snapshot.get("context")
        if not isinstance(source, Mapping):
            source = snapshot
        if not isinstance(source, Mapping) or not source:
            return None
        candidate = {
            **source,
            "chapter_id": source.get("chapter_id") or snapshot.get("chapter_id") or "",
        }
        return verified_child_scope(build_scope_fact(candidate))

    async def _fail_unprovable_child_run(
        self,
        project_id: str,
        store: AgentStore,
        row: Mapping[str, Any],
        *,
        requeued_as_orphan: bool,
    ) -> dict[str, Any]:
        """没有可核验范围事实的孩子：**不调用模型**，写失败终态并结算父任务在等的那一笔。"""

        from .agent_child_scope import CHILD_SCOPE_UNPROVABLE

        child_run_id = str(row.get("child_run_id") or "")
        source = {"child_run_id": child_run_id}
        payload: dict[str, Any] = {
            "status": "failed",
            "code": CHILD_SCOPE_UNPROVABLE,
            "reason": "无法确认协作助手可查阅的资料范围。本次没有向模型发送请求，也没有改用默认设置或作者视角。",
            "findings": "",
            "sources": [],
            "source": source,
            "version": {},
        }
        try:
            store.update_child_run(
                child_run_id,
                status="failed",
                error_code=CHILD_SCOPE_UNPROVABLE,
                result={"findings": "", "sources": []},
                result_source=source,
                expected_statuses=("planned", "running"),
            )
        except Exception:  # noqa: BLE001 - 别人已经把它推到终态了：以账本为准，不覆盖
            current = store.get_child_run(child_run_id) or {}
            payload["status"] = str(current.get("status") or "failed")
            payload["code"] = str(current.get("error_code") or CHILD_SCOPE_UNPROVABLE)
        # 不可核验的孩子**没发过请求**：这份划拨回到根余额（可证明未曾开始）。
        root_task_id = str(row.get("root_task_id") or row.get("parent_task_id") or "")
        if root_task_id:
            charged = float(store.child_charged_requests(child_run_id))
            await self._settle_child_grant(
                store,
                root_task_id=root_task_id,
                spawn_identity=str(row.get("spawn_identity") or ""),
                state="released" if charged <= 0.0 else "settled",
                actual=None if charged <= 0.0 else charged,
                note="scope unprovable",
            )
        settled = await self._settle_child_wait(project_id, store, row, payload)
        return {
            "child_run_id": child_run_id,
            "payload": dict(payload),
            "parent": settled,
            "requeued_as_orphan": requeued_as_orphan,
        }

    async def _fail_unavailable_custom_agent_child(
        self,
        project_id: str,
        store: AgentStore,
        row: Mapping[str, Any],
        custom_agent_id: str,
        *,
        requeued_as_orphan: bool,
    ) -> dict[str, Any]:
        """自定义智能体缺失或已禁用时明确失败，不静默回退到父配置。"""

        from .agent_child_policy import REFUSAL_CUSTOM_AGENT_UNAVAILABLE

        child_run_id = str(row.get("child_run_id") or "")
        source = {"child_run_id": child_run_id}
        payload: dict[str, Any] = {
            "status": "failed",
            "code": REFUSAL_CUSTOM_AGENT_UNAVAILABLE,
            "reason": f"你选择的智能体「{custom_agent_id}」不可用或已停用，无法参与协作。",
            "findings": "",
            "sources": [],
            "source": source,
            "version": {},
        }
        try:
            store.update_child_run(
                child_run_id,
                status="failed",
                error_code=REFUSAL_CUSTOM_AGENT_UNAVAILABLE,
                result={"findings": "", "sources": []},
                result_source=source,
                expected_statuses=("planned", "running"),
            )
        except Exception:  # noqa: BLE001
            current = store.get_child_run(child_run_id) or {}
            payload["status"] = str(current.get("status") or "failed")
            payload["code"] = str(current.get("error_code") or REFUSAL_CUSTOM_AGENT_UNAVAILABLE)
        root_task_id = str(row.get("root_task_id") or row.get("parent_task_id") or "")
        if root_task_id:
            charged = float(store.child_charged_requests(child_run_id))
            await self._settle_child_grant(
                store,
                root_task_id=root_task_id,
                spawn_identity=str(row.get("spawn_identity") or ""),
                state="released" if charged <= 0.0 else "settled",
                actual=None if charged <= 0.0 else charged,
                note="custom agent unavailable",
                project_id=project_id,
            )
        settled = await self._settle_child_wait(project_id, store, row, payload)
        return {
            "child_run_id": child_run_id,
            "payload": dict(payload),
            "parent": settled,
            "requeued_as_orphan": requeued_as_orphan,
        }

    async def cancel_child_runs(self, project_id: str, session_id: str, turn_id: str) -> dict[str, Any]:
        """作者取消这一回合的只读子任务：孩子停止、预留释放，父任务带着「已取消」继续（不是卡在等待）。

        取消必须**同时**结算父任务在等的那一笔：只把孩子标成取消，父任务会永远停在 `waiting_user`
        —— 那正是「取消之后什么都没发生，但界面还在等」的那类假状态。
        """

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or str(turn.get("session_id") or "") != str(session_id):
            raise KeyError("找不到这轮对话。")
        pending = [
            row for row in store.list_child_runs(turn_id) if str(row.get("status") or "") in {"planned", "running"}
        ]
        store.cancel_child_runs(turn_id)
        live_progress = getattr(self, "_live_child_progress", None)
        settled: list[dict[str, Any]] = []
        for row in pending:
            if isinstance(live_progress, dict):
                live_progress.pop((project_id, str(row.get("child_run_id") or "")), None)
            # 根账本上的那份划拨也要收掉：未派发的释放，已经在跑的按未知保留（不退）。
            await self._settle_child_grant_for_row(store, row, {"status": "cancelled"})
            payload = {
                "status": "cancelled",
                "code": "child_cancelled",
                "reason": "作者已取消协作助手的这项任务。",
                "source": {"child_run_id": str(row.get("child_run_id") or "")},
            }
            settled.append(await self._settle_child_wait(project_id, store, row, payload))
        if not pending:
            # 没有在跑的孩子：也许它已经跑完只是还没结算 —— 让驱动按正常路径收尾。
            return {"cancelled": 0, "settled": settled}
        return {"cancelled": len(pending), "settled": settled}

    async def cancel_child_run(
        self, project_id: str, session_id: str, turn_id: str, child_run_id: str
    ) -> dict[str, Any]:
        """作者取消**单个**只读子任务：只收它自己（兄弟与父任务不受影响），重复调用幂等。

        归属在服务端核对：项目/会话/回合/孩子四层都对得上才动；终态的孩子原样回读，不改写。
        """

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or str(turn.get("session_id") or "") != str(session_id):
            raise KeyError("找不到这轮对话。")
        row = store.get_child_run(child_run_id)
        if row is None or str(row.get("parent_turn_id") or "") != str(turn_id):
            raise KeyError("找不到这项协作任务。")
        if str(row.get("status") or "") in {"succeeded", "failed", "cancelled", "outcome_unknown"}:
            return {"child": public_child_run(row), "changed": False, "settled": None}

        cancelled = store.cancel_child_run(child_run_id, error_code="author_cancelled")
        live_progress = getattr(self, "_live_child_progress", None)
        if isinstance(live_progress, dict):
            live_progress.pop((project_id, child_run_id), None)
        await self._settle_child_grant_for_row(store, row, {"status": "cancelled"})
        payload = {
            "status": "cancelled",
            "code": "child_cancelled",
            "reason": "作者已取消协作助手的这项任务。",
            "source": {"child_run_id": child_run_id},
        }
        settled = await self._settle_child_wait(project_id, store, cancelled, payload)
        await self._notify_session(project_id, session_id)
        return {
            "child": public_child_run(store.get_child_run(child_run_id) or cancelled),
            "changed": True,
            "settled": settled,
        }

    async def send_child_message(
        self, project_id: str, session_id: str, turn_id: str, child_run_id: str,
        *, request_id: str, message: str,
    ) -> dict[str, Any]:
        """Continue a finished child under the original root, without resuming the parent."""

        from .agent_child_policy import CONTINUE_CHILD_TOOL, DEFAULT_CHILD_POLICY, SEND_SUBAGENT_MESSAGE_TOOL
        from .agent_plot_reviewer import bind_review_findings
        from .agent_service_environment import RunEnvironment
        from .agent_service_run_state import CoreRunFailed
        from .story_canonical import canonical_hash

        store = self._store(project_id)
        session = store.get_session(session_id)
        turn = store.get_turn(turn_id)
        if not session or not turn or turn["session_id"] != session_id:
            raise KeyError("找不到这轮对话。")
        source = store.get_child_run(child_run_id)
        if not source or source["parent_turn_id"] != turn_id:
            raise KeyError("找不到这项协作任务。")
        instruction = message.strip()
        if not instruction or not request_id.strip() or len(message) > 4_000 or len(request_id) > 160:
            raise ValueError("无法发送追问。请检查问题是否为空或超过 4000 个字符。")
        # Resolve replays before checking the current budget or allocating another grant.
        cid = AUTHOR_CHILD_PREFIX + canonical_hash([project_id, session_id, turn_id, request_id])

        def checked_response(row):
            if (
                row["parent_turn_id"] != turn_id
                or row["instruction"] != instruction
                or row["options"].get("continued_from_child_run_id") != child_run_id
            ):
                raise AgentConflict("这次追问的编号已被其他消息使用。请先核对协作助手的对话记录。")
            return {"child": public_child_run(row)}

        existing = store.get_child_run(cid)
        if existing:
            return checked_response(existing)
        if not self._accepting or session.get("archived"):
            raise AgentConflict("暂时无法在这段对话中追问协作助手。")
        if source["status"] not in {"succeeded", "failed"}:
            raise AgentConflict("只有任务已完成或已失败时，才能向协作助手追问。")
        attempt = store.get_attempt(source["parent_attempt_id"]) or {}
        if attempt.get("turn_id") != turn_id or attempt.get("session_id") != session_id:
            raise AgentConflict("无法确认协作助手原来负责的任务，不能继续追问。")
        snapshot = dict(turn.get("context") or {})
        snapshot["chapter_id"] = turn.get("chapter_id") or snapshot.get("chapter_id")
        context = AgentToolContext(
            project_id=project_id, session_id=session_id, turn_id=turn_id,
            run_id=attempt["run_id"], attempt_id=attempt["id"],
            store=store.story_store, agent_store=store,
            notes_root=Path(self.notes_root_provider(project_id)),
            context_snapshot={**snapshot, "write_policy": "no_write"},
            authorization_mode=session["authorization_mode"],
        )
        try:
            environment = RunEnvironment.load(store, session, context)
            context, _, registry = environment.scope_tools(context, [], self.registry_factory)
        except CoreRunFailed as exc:
            raise AgentConflict(exc.message) from exc
        if not {CONTINUE_CHILD_TOOL, SEND_SUBAGENT_MESSAGE_TOOL}.intersection(context.available_tool_names or ()):
            raise AgentConflict("当前智能体无权向协作助手追问。")

        ledger = await self._budget_ledger(project_id)
        await ledger.ensure_root(
            root_task_id=turn_id, session_id=session_id,
            limit=self.agent_root_request_limit, dispatch_limit=self.agent_root_dispatch_limit,
        )
        runner = self._child_delegator_for_run(
            project_id=project_id, session_id=session_id, store=store, context=context,
            registry=registry, settings=attempt.get("config") or {}, provider=turn.get("provider") or "",
            budget_ledger=ledger,
            parent_request_reserve=int(turn["status"] in {"queued", "running", "waiting_user"}),
        )
        runner.auto_enable_team = False
        runner.child_run_id_factory = lambda: cid
        await bind_review_findings(self, store, session_id, source, runner)
        # An author can ask days after the old attempt. Only a new question gets a
        # new deadline; its retries and recovery retain the persisted absolute time.
        seconds = min((t for t in (self.child_deadline_seconds, self.agent_run_deadline_seconds) if t), default=None)
        deadline = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat() if seconds else ""
        started = await runner.continue_from({
            "child_run_id": child_run_id, "instruction": instruction,
            "call_id": cid, "model_action_id": f"author:{cid}",
            "budget": DEFAULT_CHILD_POLICY.budget_units["model_requests"],
            "execution_mode": "sync", "deadline_at": deadline,
        })
        row = store.get_child_run(cid)
        if not row:
            raise AgentConflict(str(started.get("reason") or "暂时无法向协作助手发送追问。"))
        self.schedule_child_driver(project_id)
        return checked_response(row)

    async def read_child_result(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        child_run_id: str,
        *,
        offset: int = 0,
        limit: int = 20_000,
    ) -> dict[str, Any]:
        """按 ref 分片读回长结论：校验归属与摘要，返回这一段与前一段之后的游标。

        行里只有有界预览；全文在内容寻址的 durable artifact 里（按项目/会话隔离）。
        摘要对不上就明确冲突，而不是交回一份「看起来像原文」的字节。
        """

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or str(turn.get("session_id") or "") != str(session_id):
            raise KeyError("找不到这轮对话。")
        row = store.get_child_run(child_run_id)
        if row is None or str(row.get("parent_turn_id") or "") != str(turn_id):
            raise KeyError("找不到这项协作任务。")
        result = row.get("result") if isinstance(row.get("result"), Mapping) else {}
        ref = str(result.get("result_ref") or "")
        if not ref:
            text = str(result.get("findings") or "")
            return {
                "child_run_id": child_run_id,
                "offset": 0,
                "limit": len(text),
                "text": text,
                "char_length": len(text),
                "byte_length": len(text.encode("utf-8")),
                "sha256": "",
                "complete": True,
                "next_offset": None,
                "truncated": bool(result.get("truncated")),
            }
        raw = store.get_tool_output(session_id, ref)
        if raw is None:
            raise KeyError("找不到协作助手的完整答复。")
        digest = hashlib.sha256(raw).hexdigest()
        expected = str(result.get("result_sha256") or ref.removeprefix("sha256:"))
        if digest != expected:
            raise AgentConflict("协作助手的完整答复与保存时的记录不符，无法显示。")
        text = raw.decode("utf-8", errors="replace")
        start = max(0, int(offset))
        window = max(1, min(int(limit), 200_000))
        chunk = text[start : start + window]
        next_offset = start + len(chunk) if start + len(chunk) < len(text) else None
        return {
            "child_run_id": child_run_id,
            "offset": start,
            "limit": window,
            "text": chunk,
            "char_length": len(text),
            "byte_length": len(raw),
            "sha256": digest,
            "complete": next_offset is None,
            "next_offset": next_offset,
            "truncated": True,
        }

    async def read_child_transcript(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        child_run_id: str,
        *,
        limit: int = 80,
    ) -> dict[str, Any]:
        """Project a child run's RB01 archive into safe, author-readable trace steps."""

        import json as _json

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or str(turn.get("session_id") or "") != str(session_id):
            raise KeyError("找不到这轮对话。")
        row = store.get_child_run(child_run_id)
        if row is None or str(row.get("parent_turn_id") or "") != str(turn_id):
            raise KeyError("找不到这项协作任务。")

        archive = store.list_child_transcript_entries(child_run_id)
        cap = max(1, min(int(limit), 120))
        steps: list[dict[str, Any]] = []
        seen_task = False

        def _extract_text(content: Any) -> str:
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, (list, tuple)):
                parts: list[str] = []
                for block in content:
                    if isinstance(block, str):
                        parts.append(block)
                    elif isinstance(block, Mapping) and str(block.get("type") or "") == "text":
                        txt = block.get("text")
                        if txt is not None:
                            parts.append(str(txt))
                return "".join(parts).strip()
            return ""

        messages = archive.get("messages") or []
        continued = (row.get("options") or {}).get("continued_from_child_run_id")
        if continued:
            from .agent_child_policy import CHILD_PROFILES
            from .agent_child_runner import child_task_header

            # RB01 retains the replayed exchanges. Find the newest matching task
            # before applying the display limit, skipping any later steering or
            # output recovery prompts. A queued staged run may execute read-only.
            instruction = row["instruction"].strip()
            options = row.get("options") or {}
            if options.get("builtin_expert") and options.get("subagent_type") == "expert_reader":
                from .agent_experts import reader_followup

                instruction = reader_followup(instruction)
            headers = tuple(child_task_header(profile, instruction) + "\n\n" for profile in CHILD_PROFILES)
            for index in reversed(range(len(messages))):
                item = messages[index]
                if not isinstance(item, Mapping) or item.get("role") != "user":
                    continue
                text = _extract_text(item.get("content"))
                if text == instruction or text.startswith(headers):
                    messages = messages[index:]
                    break
            else:
                # A partial archive without this task cannot attest to any of its steps.
                messages = []

        for message in messages:
            if len(steps) >= cap:
                break
            if not isinstance(message, Mapping):
                continue
            role = str(message.get("role") or "")
            if role == "system":
                continue
            if role == "user":
                if child_run_id.startswith(PLOT_REVIEW_PREFIX) or (continued and not seen_task):
                    # Keep private review snapshots and prior-context fallbacks out of task summaries.
                    if not seen_task:
                        steps.append({"kind": "task", "summary": row["instruction"][:400]})
                        seen_task = True
                    continue
                text = _extract_text(message.get("content"))
                if not text:
                    continue
                if text.startswith("[父代理补充指令]"):
                    steps.append({"kind": "steering", "summary": text[:400]})
                elif not seen_task:
                    seen_task = True
                    steps.append({"kind": "task", "summary": text[:400]})
                continue
            if role == "assistant":
                content = message.get("content")
                if isinstance(content, str):
                    text = content.strip()
                    if text:
                        steps.append({"kind": "assistant", "summary": text[:1_200]})
                    continue
                if isinstance(content, (list, tuple)):
                    text_buf: list[str] = []

                    def _flush_text_buf() -> None:
                        if not text_buf or len(steps) >= cap:
                            text_buf.clear()
                            return
                        merged = "".join(text_buf).strip()
                        text_buf.clear()
                        if merged:
                            steps.append({"kind": "assistant", "summary": merged[:1_200]})

                    for block in content:
                        if len(steps) >= cap:
                            break
                        if isinstance(block, str):
                            text_buf.append(block)
                            continue
                        if not isinstance(block, Mapping):
                            continue
                        btype = str(block.get("type") or "")
                        if btype == "text":
                            txt = block.get("text")
                            if txt is not None:
                                text_buf.append(str(txt))
                            continue
                        if btype in {"thinking", "reasoning"}:
                            _flush_text_buf()
                            if len(steps) >= cap:
                                break
                            raw_thinking = block.get("thinking") or block.get("text") or ""
                            thinking_text = str(raw_thinking).strip()
                            redacted = bool(block.get("redacted"))
                            if thinking_text or redacted:
                                thinking_step: dict[str, Any] = {
                                    "kind": "thinking",
                                    "summary": (
                                        thinking_text[:2_000]
                                        if thinking_text
                                        else "（模型思考过程已由服务商隐藏）"
                                    ),
                                }
                                if redacted:
                                    thinking_step["redacted"] = True
                                steps.append(thinking_step)
                            continue
                        if btype in {"toolCall", "tool_call"}:
                            _flush_text_buf()
                            if len(steps) >= cap:
                                break
                            tool_name = str(block.get("name") or block.get("tool_name") or "").strip()[:120]
                            raw_args = block.get("arguments")
                            if raw_args is None:
                                raw_args = block.get("args")
                            if isinstance(raw_args, Mapping):
                                preview = _json.dumps(
                                    dict(raw_args), ensure_ascii=False, separators=(",", ":"), default=str
                                )
                            else:
                                preview = str(raw_args or "")
                            call_id = str(block.get("id") or "").strip()[:120]
                            call_step: dict[str, Any] = {
                                "kind": "tool_call",
                                "tool_name": tool_name,
                                "summary": preview[:240],
                            }
                            if call_id:
                                call_step["call_id"] = call_id
                            steps.append(call_step)
                    _flush_text_buf()
                continue
            if role in {"toolResult", "tool"}:
                tool_name = str(message.get("tool_name") or message.get("name") or "").strip()[:120]
                call_id = str(message.get("tool_call_id") or "").strip()[:120]
                is_error = bool(message.get("is_error") or message.get("isError"))
                details = message.get("details") if isinstance(message.get("details"), Mapping) else {}
                bounded = details.get("bounded_output") if isinstance(details.get("bounded_output"), Mapping) else None
                artifact_ref = (
                    str(bounded.get("artifact_id") or "")
                    if isinstance(bounded, Mapping)
                    else str(details.get("artifact_id") or details.get("artifact_ref") or "")
                )
                summary = _extract_text(message.get("content"))[:300]
                step: dict[str, Any] = {
                    "kind": "tool_result",
                    "tool_name": tool_name,
                    "is_error": is_error,
                    "summary": summary,
                }
                if call_id:
                    step["call_id"] = call_id
                if artifact_ref:
                    step["artifact_ref"] = artifact_ref
                steps.append(step)

        indexed_steps = [{"index": idx, **step} for idx, step in enumerate(steps[:cap])]
        thinking_count = sum(1 for step in indexed_steps if step.get("kind") == "thinking")
        tool_call_count = sum(1 for step in indexed_steps if step.get("kind") == "tool_call")
        return {
            "child_run_id": child_run_id,
            "child": public_child_run(row),
            "complete": bool(archive.get("complete")),
            "entry_count": int(archive.get("entry_count") or 0),
            "thinking_count": thinking_count,
            "tool_call_count": tool_call_count,
            "steps": indexed_steps,
        }

    async def _settle_terminal_children_in_pending(
        self, project_id: str, store: AgentStore, turn_id: str
    ) -> None:
        """挂起时补结算：这一回合已经终态的孩子先唤醒一次（幂等）。

        pending 载荷的每项不保证带 `child_run_id`（宿主按调用 id 关联），所以这里按
        **回合的孩子行**找，而不是逐项取字段；只结算终态行，未开始的交给驱动。
        """

        terminal = {"succeeded", "failed", "cancelled", "refused", "outcome_unknown"}
        for row in store.list_child_runs(turn_id):
            if str(row.get("status") or "") not in terminal:
                continue
            try:
                await self._settle_terminal_child_run(project_id, store, row)
            except Exception:  # noqa: BLE001 - 结算失败保留 pending，交给下一次驱动
                continue

    async def _settle_child_wait(
        self,
        project_id: str,
        store: AgentStore,
        row: Mapping[str, Any],
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """把孩子带回的结果写进父任务在等的那一笔，并唤醒它（重入是幂等的）。"""

        child_run_id = str(row.get("child_run_id") or "")
        live_progress = getattr(self, "_live_child_progress", None)
        if isinstance(live_progress, dict) and child_run_id:
            live_progress.pop((project_id, child_run_id), None)
        if child_run_id.startswith(AUTHOR_CHILD_PREFIX):
            # The terminal transaction wrote child_result. Wake the session
            # stream to read that sequence without resolving any parent call.
            turn = store.get_turn(str(row["parent_turn_id"]))
            if turn:
                self._publish(project_id, turn["session_id"], {"type": "child_result"})
            return {"woke": False, "reason": "author follow-up"}
        interaction = store.find_child_wait_interaction(
            str(row.get("parent_turn_id") or ""),
            call_id=str(row.get("call_id") or ""),
            child_run_id=child_run_id,
        )
        if interaction is None:
            options = row.get("options") if isinstance(row.get("options"), Mapping) else {}
            status_val = str(payload.get("status") or "")
            if (
                str(options.get("execution_mode") or "") == "background"
                and status_val in {"succeeded", "failed", "cancelled", "outcome_unknown"}
            ):
                error_code = str(row.get("error_code") or payload.get("code") or "")
                if status_val == "cancelled" and error_code in {"parent_cancelled", "author_cancelled"}:
                    return {
                        "woke": False,
                        "reason": "background child cancelled by author/parent",
                        "mode": "background_wakeup",
                    }
                return await self._wake_session_for_background_child(project_id, store, row, payload)
            # 作者入口那一跑没有等待中的父任务（`delegate` 直接跑完），这里没什么可唤醒的。
            return {"woke": False, "reason": "no waiting parent interaction"}
        status = str(interaction.get("status") or "")
        if status != "pending":
            # 挂起补结算（`_settle_terminal_children_in_pending`）或过期/取消可能已经结束这一笔：
            # 决定里记着同一个 `child_run_id` 才算「这次结果已送进父任务」；已过期/已取消/陈旧的
            # 历史交互绝不再调 `resolve_interaction` 抛 AgentExpired/AgentConflict。
            decided = interaction.get("decision") if isinstance(interaction.get("decision"), Mapping) else {}
            already = child_run_id and str(decided.get("child_run_id") or "") == child_run_id
            reason = (
                "interaction already resolved"
                if status in {"resolved", "canceled", "cancelled"}
                else f"interaction is no longer pending: {status or 'unknown'}"
            )
            return {"woke": bool(already), "reason": reason}
        if str(payload.get("status") or "") not in {
            "succeeded", "failed", "cancelled", "refused", "outcome_unknown",
        }:
            return {"woke": False, "reason": f"child payload is not terminal: {payload.get('status')!r}"}

        decision = {
            "child_run_id": child_run_id,
            "child_status": str(payload.get("status") or ""),
            "result": {
                "findings": str(payload.get("findings") or ""),
                "sources": list(payload.get("sources") or []),
                # 长结论的全文在 durable artifact 里：父任务/作者按 ref 分片读回。
                "truncated": bool(payload.get("truncated")),
                "result_ref": str(payload.get("result_ref") or ""),
                "result_sha256": str(payload.get("result_sha256") or ""),
                "result_chars": int(payload.get("result_chars") or 0),
                # RB03：完成度 / 停止原因 / 已读证据 / 缺项 / 额度四元组 —— 父任务在同一份
                # 决定里就能看到"查到什么、哪些没查、为什么停、用了几次"。
                "completion": str(payload.get("completion") or "unknown"),
                "stop_reason": str(payload.get("stop_reason") or ""),
                "checked": list(payload.get("checked") or []),
                "unverified": list(payload.get("unverified") or []),
                "budget": dict(payload.get("budget") or {}),
                "completion_downgrades": list(payload.get("completion_downgrades") or []),
                "partial": bool(payload.get("partial")),
                "cited_evidence": bool(payload.get("cited_evidence")),
                "delivery_state": str(payload.get("delivery_state") or ""),
            },
            "source": dict(payload.get("source") or {}),
            "version": dict(payload.get("version") or {}),
            "code": str(payload.get("code") or ""),
            "reason": str(payload.get("reason") or payload.get("findings") or ""),
        }
        if isinstance(payload.get("clarification"), Mapping):
            raw_c = payload["clarification"]
            c_q = str(raw_c.get("question") or "").strip()[:600]
            if c_q:
                c_opts = [
                    str(opt).strip()[:200]
                    for opt in (raw_c.get("options") or ())
                    if str(opt).strip()
                ][:6]
                decision["result"]["clarification"] = {"question": c_q, "options": c_opts}
        turn_id = str(row.get("parent_turn_id") or "")
        turn = store.get_turn(turn_id) or {}
        resolved = store.resolve_interaction(
            turn_id=turn_id,
            interaction_id=str(interaction.get("id") or ""),
            decision=decision,
        )
        session_id = str(turn.get("session_id") or "")
        attempt = store.get_attempt(str(turn.get("current_attempt_id") or "")) or {}
        self._append(
            project_id,
            session_id,
            turn_id=turn_id,
            run_id=str(attempt.get("run_id") or row.get("parent_run_id") or ""),
            attempt_id=str(attempt.get("id") or row.get("parent_attempt_id") or ""),
            event_type="child_result",
            status="queued" if resolved.get("resume_attempt") else "waiting_user",
            payload={
                "child_run_id": child_run_id,
                "child_status": decision["child_status"],
                "sources": decision["result"]["sources"],
                "findings_chars": len(decision["result"]["findings"]),
                # RB03：作者侧事件里也要能看到完成度/停止原因/缺项，而不是只有"成功/失败"。
                "completion": decision["result"]["completion"],
                "stop_reason": decision["result"]["stop_reason"],
                "unverified": decision["result"]["unverified"],
                "budget": decision["result"]["budget"],
                "partial": decision["result"]["partial"],
                "delivery_state": decision["result"]["delivery_state"],
                **(
                    {"clarification": decision["result"]["clarification"]}
                    if "clarification" in decision["result"]
                    else {}
                ),
            },
        )
        resume_attempt = resolved.get("resume_attempt")
        if resume_attempt and session_id:
            self._schedule_turn(
                project_id,
                session_id,
                store.get_turn(turn_id) or turn,
                attempt_id=str(resume_attempt["id"]),
                run_id=str(resume_attempt.get("run_id") or ""),
            )
        if session_id:
            await self._notify_session(project_id, session_id)
        return {"woke": resume_attempt is not None, "idempotent": bool(resolved.get("idempotent"))}

    async def _wake_session_for_background_child(
        self,
        project_id: str,
        store: AgentStore,
        row: Mapping[str, Any],
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """后台非阻塞子代理终态完成后的独立反应式唤醒（严格幂等，保持父回合原 POV/范围）。"""

        import sqlite3

        child_run_id = str(row.get("child_run_id") or "")
        parent_turn_id = str(row.get("parent_turn_id") or "")
        parent_turn = store.get_turn(parent_turn_id) or {}
        session_id = str(parent_turn.get("session_id") or row.get("session_id") or "")
        if not session_id or not child_run_id:
            return {"woke": False, "reason": "missing session or child_run_id", "mode": "background_wakeup"}

        request_id = f"child-wakeup:{child_run_id}"
        options = row.get("options") if isinstance(row.get("options"), Mapping) else {}
        role = str(options.get("role") or "").strip()[:80]
        status_val = str(payload.get("status") or row.get("status") or "unknown")
        completion = str(payload.get("completion") or "unknown")
        stop_reason = str(payload.get("stop_reason") or "")
        findings = str(payload.get("findings") or "").strip()[:4_000]
        sources = [str(s) for s in (payload.get("sources") or ())][:32]
        unverified = [str(u)[:200] for u in (payload.get("unverified") or ())][:16]
        budget = dict(payload.get("budget") or {})
        result_ref = str(payload.get("result_ref") or "")
        partial = bool(payload.get("partial"))
        delivery_state = str(payload.get("delivery_state") or "")
        clarification: dict[str, Any] | None = None
        raw_clarification = payload.get("clarification")
        if isinstance(raw_clarification, Mapping):
            c_q = str(raw_clarification.get("question") or "").strip()[:600]
            if c_q:
                c_opts = [
                    str(opt).strip()[:200]
                    for opt in (raw_clarification.get("options") or ())
                    if str(opt).strip()
                ][:6]
                clarification = {"question": c_q, "options": c_opts}

        lines = [
            "[子代理完成通知]",
            f"- child_run_id: {child_run_id}",
            *([f"- role: {role}"] if role else []),
            f"- status: {status_val}",
            f"- completion: {completion}",
            *([f"- stop_reason: {stop_reason}"] if stop_reason else []),
            *([f"- budget: {budget}"] if budget else []),
            *([f"- result_ref: {result_ref}"] if result_ref else []),
            *([f"- sources: {', '.join(sources)}"] if sources else []),
            *([f"- unverified: {'; '.join(unverified)}"] if unverified else []),
        ]
        if clarification is not None:
            lines.extend(["", "需要澄清的问题：", clarification["question"]])
            if clarification["options"]:
                lines.append("可选方案：" + " / ".join(clarification["options"]))
            lines.append(
                "你可以通过 send_subagent_message / continue_child_run 回复该子代理，或先向作者确认。"
            )
        if findings:
            lines.extend(["", "结论摘要：", findings])
        report_section = "\n".join(lines)
        footer = "请结合上述子代理结果继续处理（如有未核项、待澄清问题或部分结论，请如实向作者说明）。"

        parent_context = parent_turn.get("context") if isinstance(parent_turn.get("context"), Mapping) else {}
        wakeup_context = {
            k: v
            for k, v in parent_context.items()
            if not str(k).startswith("_")
            and k not in {
                "prepared_context_snapshot",
                "context_preparation_id",
                "context_fingerprint",
                "tool_exposure_manifest",
            }
        }
        parent_attempt = store.get_attempt(str(parent_turn.get("current_attempt_id") or "")) or {}
        parent_config = dict(parent_attempt.get("config") or {}) if isinstance(parent_attempt.get("config"), Mapping) else {}
        provider = str(parent_turn.get("provider") or parent_config.get("provider") or "offline")
        model = str(parent_turn.get("model") or parent_config.get("model") or "")
        reasoning_effort = str(parent_turn.get("reasoning_effort") or parent_config.get("reasoning_effort") or "none")
        if not parent_config:
            parent_config = {"provider": provider, "model": model, "reasoning_effort": reasoning_effort}

        try:
            wakeup_turn, mode = store.coalesce_or_create_wakeup_turn(
                session_id,
                child_run_id=child_run_id,
                child_role=role,
                child_status=status_val,
                completion=completion,
                report_section=report_section,
                footer=footer,
                chapter_id=parent_turn.get("chapter_id"),
                context=wakeup_context,
                provider=provider,
                model=model,
                reasoning_effort=reasoning_effort,
                config=parent_config,
                clarification=clarification,
            )
        except sqlite3.IntegrityError:
            existing_race = store.find_turn_by_request(session_id, request_id)
            return {
                "woke": False,
                "coalesced": False,
                "idempotent": True,
                "mode": "background_wakeup",
                "wakeup_turn_id": str((existing_race or {}).get("id") or ""),
            }

        wakeup_turn_id = str(wakeup_turn.get("id") or "")
        if mode == "idempotent":
            return {
                "woke": False,
                "coalesced": False,
                "idempotent": True,
                "mode": "background_wakeup",
                "wakeup_turn_id": wakeup_turn_id,
            }

        coalesced = mode == "coalesced"
        self._append(
            project_id,
            session_id,
            turn_id=parent_turn_id,
            run_id=str(parent_attempt.get("run_id") or row.get("parent_run_id") or ""),
            attempt_id=str(parent_attempt.get("id") or row.get("parent_attempt_id") or ""),
            event_type="child_result",
            status="queued",
            payload={
                "child_run_id": child_run_id,
                "child_status": status_val,
                "execution_mode": "background",
                "sources": sources,
                "findings_chars": len(findings),
                "completion": completion,
                "stop_reason": stop_reason,
                "unverified": unverified,
                "budget": budget,
                "partial": partial,
                "delivery_state": delivery_state,
                "wakeup_turn_id": wakeup_turn_id,
                "coalesced": coalesced,
                **({"clarification": clarification} if clarification is not None else {}),
            },
        )

        w_ctx = wakeup_turn.get("context") if isinstance(wakeup_turn.get("context"), Mapping) else {}
        w_attempt_id = str(wakeup_turn.get("current_attempt_id") or "")
        w_attempt = store.get_attempt(w_attempt_id) if w_attempt_id else None
        w_run_id = str((w_attempt or {}).get("run_id") or "")
        self._append(
            project_id,
            session_id,
            turn_id=wakeup_turn_id,
            run_id=w_run_id,
            attempt_id=w_attempt_id,
            event_type="run_queued",
            status="queued",
            payload={
                "request_id": str(wakeup_turn.get("request_id") or request_id),
                "trigger": "subagent_wakeup",
                "child_run_id": child_run_id,
                "child_run_ids": list(w_ctx.get("child_run_ids") or [child_run_id]),
                "child_count": int(w_ctx.get("child_count") or 1),
                "child_role": role,
                "child_status": status_val,
                "child_summaries": list(w_ctx.get("child_summaries") or ()),
                "coalesced": coalesced,
            },
        )
        if not coalesced:
            self._schedule_turn(project_id, session_id, wakeup_turn, attempt_id=w_attempt_id, run_id=w_run_id)
        await self._notify_session(project_id, session_id)
        return {
            "woke": True,
            "coalesced": coalesced,
            "idempotent": False,
            "mode": "background_wakeup",
            "wakeup_turn_id": wakeup_turn_id,
        }
