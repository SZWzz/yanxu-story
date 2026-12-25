"""Child delegation, grant hooks, execution, cancellation, and result settlement for AgentService."""

from __future__ import annotations

from .agent_core.types import Model
from .agent_store import AgentConflict
from .agent_store import AgentStore
from .agent_tool_scope import resolve_turn_scope
from .agent_tools import AgentToolContext
from .agent_tools import AgentToolRegistry
from collections.abc import Mapping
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
    ) -> Any:
        """这一跑的只读子任务入口：**登记**由它做，执行交给驱动（`run_pending_child_runs`）。

        它**不建 stream factory**：这一跑的主执行只允许创建一个本地 stream（`test_core_service_flow`
        有这条守卫），而登记根本不需要模型面。真正的执行在驱动里另建实例（那条路不在回合内，也在
        自己的执行槽里）。
        """

        import uuid as _uuid

        from .agent_child_runner import ReadonlyChildRunner
        from .agent_child_scope import ChildMaterialScope, build_scope_fact, material_reader
        from .agent_tool_scope import resolve_turn_scope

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
        # SA01c：生产入口的额度必须来自真实根余额。没有余额行时先建一份（默认 32，部署可更低）。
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
            deadline_at=self._child_deadline_for(store, context),
            root_budget_limit=float(self.agent_root_request_limit),
            grant_reserver=reserver,
            grant_settler=settler,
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
        """子运行的绝对期限 = 父任务这一跑的 `created_at` + 配置的运行期限（没有配置就是空）。

        绝对时刻，不是「现在 + N 秒」：子任务、恢复与新 attempt 都不得把它往后推。
        """

        seconds = self.agent_run_deadline_seconds
        if seconds is None or float(seconds) <= 0:
            return ""
        attempt = store.get_attempt(str(context.attempt_id or "")) or {}
        created = str(attempt.get("created_at") or "").strip()
        if not created:
            return ""
        try:
            started = datetime.fromisoformat(created)
        except ValueError:
            return ""
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        return (started + timedelta(seconds=float(seconds))).isoformat()

    async def run_pending_child_runs(
        self,
        project_id: str,
        *,
        limit: int = 4,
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
        limit: int = 4,
        orphan_grace_seconds: float = 300.0,
    ) -> list[dict[str, Any]]:
        store = self._store(project_id)
        reports: list[dict[str, Any]] = []
        # 先把「孩子终态已落、父等待还没结算」这一类补齐（崩溃/抢占留下的窗口）：
        # 只消费既有结果，不重跑模型、不新增行或额度，而且结算本身幂等。
        for row in store.list_unsettled_terminal_child_runs():
            reports.append(await self._settle_terminal_child_run(project_id, store, row))
        # 可领取 = `planned`，或 lease 已过期的 `running`（失联 attempt）。后者不是「洗回 queued」：
        # `claim_child_attempt` 会在同一 child 下建**新 attempt**，并把旧 attempt 留成未知。
        claimable = store.list_claimable_child_runs(
            limit=limit, orphan_grace_seconds=orphan_grace_seconds
        )
        for row in claimable:
            reports.append(
                await self._run_one_child_run(
                    project_id,
                    store,
                    row,
                    requeued_as_orphan=str(row.get("status") or "") == "running",
                    orphan_grace_seconds=orphan_grace_seconds,
                )
            )
        return reports

    async def _run_one_child_run(
        self,
        project_id: str,
        store: AgentStore,
        row: Mapping[str, Any],
        *,
        requeued_as_orphan: bool = False,
        orphan_grace_seconds: float = 300.0,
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
        scope = ChildMaterialScope(store.story_store, scope_fact)
        parent_attempt = store.get_attempt(str(row.get("parent_attempt_id") or "")) or {}
        settings = dict(parent_attempt.get("config") or {})
        provider = str(settings.get("provider") or "")
        model_id = str(settings.get("model") or "")
        notes_root = Path(self.notes_root_provider(project_id)).resolve()
        # 孩子的执行身份与父任务**分开**：独立 run/attempt 对象由 `ReadonlyChildRunner.execute`
        # 在同一子行上领取（lease/fencing），这里的上下文只是工具调用的 provenance 与取消源。
        # 读工具不写 operation journal，所以子工具调用不形成业务写入。
        context = AgentToolContext(
            project_id=project_id,
            session_id=session_id,
            turn_id=str(row.get("parent_turn_id") or ""),
            run_id=str(row.get("run_id") or ""),
            attempt_id=str(row.get("current_attempt_id") or ""),
            store=store.story_store,
            notes_root=notes_root,
            workspace_root=Path(self.workspace_root_provider(project_id)).resolve(),
            operation_journal=store,
            authorization_mode="auto",
            # 与父任务**同一份** POV/时点/作用域档（不是会话当前设置）：孩子自己的读工具与
            # 初始资料因此拿的是同一条范围判定。
            context_snapshot=scope.context_snapshot(),
            # 不设 `worker_id`/`lease_token`：孩子的执行权是那条孩子行上的 CAS，不是父任务的租约。
            # `CoreHarness` 对没有服务租约的调用者本来就不落 exposure manifest（那条分支就是给
            # 「没有服务持久化边界」的调用者留的），而这个子任务跑的全是只读工具。
            model_provider=provider,
            model_id=model_id,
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
            )
            _reserver, settle = self._child_grant_hooks(ledger, root_task_id=root_task_id)
            await settle(spawn_identity, state, actual, note)

        runner = ReadonlyChildRunner(
            registry=self.registry_factory(),
            journal=store,
            story_store=store.story_store,
            notes_root=notes_root,
            stream_fn=self._core_stream_fn(
                store.story_store,
                settings,
                provider=provider,
                model=model_id,
                session_id=session_id,
                project_id=project_id,
            ),
            model=Model(
                id=model_id,
                provider=provider,
                context_window=settings.get("context_window"),
                max_output_tokens=settings.get("max_output_tokens"),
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
            material_reader=material_reader(scope),
            call_id=str(row.get("call_id") or ""),
            model_action_id=str(row.get("model_action_id") or ""),
            grant_settler=settler,
        )
        payload = await runner.execute(child_run_id, orphan_grace_seconds=orphan_grace_seconds)
        settled = await self._settle_child_wait(project_id, store, row, payload)
        return {
            "child_run_id": child_run_id,
            "payload": dict(payload),
            "parent": settled,
            "requeued_as_orphan": requeued_as_orphan,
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
        await self._settle_typed_grant(
            project_id,
            root_task_id=str(row.get("root_task_id") or row.get("parent_task_id") or ""),
            spawn_identity=str(row.get("spawn_identity") or ""),
            state=state,
            actual=actual,
            note="terminal child settled without a runner",
        )
        try:
            store.settle_child_grant(
                child_run_id,
                state=state,
                actual=actual,
                note="terminal child settled without a runner",
            )
        except Exception:  # noqa: BLE001 - 已经结清过就以账本为准
            pass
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
        """这条孩子该按哪份范围事实跑：先读行上的持久事实，再试**原持久父快照**的确定性回填。

        两条都拿不出时回 `None`（= 不可核验）—— 调用方只能走失败/阻塞，不能猜一个范围。
        """

        from .agent_child_scope import verify_scope_fact

        fact = verify_scope_fact(row.get("scope_fact"))
        if fact is not None:
            return fact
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
        fact = build_scope_fact(candidate)
        if fact.get("scope") == "pov" and not fact.get("viewer_entity_id"):
            # 缺视角人物的 POV 档无法证明当时能读什么（也不许降级成作者档）。
            return None
        return fact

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
            "reason": "这条子任务没有可核验的服务端资料范围事实：不按当前默认配置或作者档补算范围，也不调用模型。",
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

    async def cancel_child_runs(self, project_id: str, session_id: str, turn_id: str) -> dict[str, Any]:
        """作者取消这一回合的只读子任务：孩子停止、预留释放，父任务带着「已取消」继续（不是卡在等待）。

        取消必须**同时**结算父任务在等的那一笔：只把孩子标成取消，父任务会永远停在 `waiting_user`
        —— 那正是「取消之后什么都没发生，但界面还在等」的那类假状态。
        """

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or str(turn.get("session_id") or "") != str(session_id):
            raise KeyError("agent turn not found")
        pending = [
            row for row in store.list_child_runs(turn_id) if str(row.get("status") or "") in {"planned", "running"}
        ]
        store.cancel_child_runs(turn_id)
        settled: list[dict[str, Any]] = []
        for row in pending:
            # 根账本上的那份划拨也要收掉：未派发的释放，已经在跑的按未知保留（不退）。
            await self._settle_child_grant_for_row(store, row, {"status": "cancelled"})
            payload = {
                "status": "cancelled",
                "code": "child_cancelled",
                "reason": "作者取消了这次只读子任务。",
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

        from .agent_contracts import public_child_run

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or str(turn.get("session_id") or "") != str(session_id):
            raise KeyError("agent turn not found")
        row = store.get_child_run(child_run_id)
        if row is None or str(row.get("parent_turn_id") or "") != str(turn_id):
            raise KeyError("child run not found")
        if str(row.get("status") or "") in {"succeeded", "failed", "cancelled", "outcome_unknown"}:
            return {"child": public_child_run(row), "changed": False, "settled": None}

        cancelled = store.cancel_child_run(child_run_id, error_code="author_cancelled")
        await self._settle_child_grant_for_row(store, row, {"status": "cancelled"})
        payload = {
            "status": "cancelled",
            "code": "child_cancelled",
            "reason": "作者取消了这次只读子任务。",
            "source": {"child_run_id": child_run_id},
        }
        settled = await self._settle_child_wait(project_id, store, cancelled, payload)
        await self._notify_session(project_id, session_id)
        return {
            "child": public_child_run(store.get_child_run(child_run_id) or cancelled),
            "changed": True,
            "settled": settled,
        }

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
            raise KeyError("agent turn not found")
        row = store.get_child_run(child_run_id)
        if row is None or str(row.get("parent_turn_id") or "") != str(turn_id):
            raise KeyError("child run not found")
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
            raise KeyError("child result artifact not found")
        digest = hashlib.sha256(raw).hexdigest()
        expected = str(result.get("result_sha256") or ref.removeprefix("sha256:"))
        if digest != expected:
            raise AgentConflict("child result artifact does not match its recorded digest")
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
        interaction = store.find_child_wait_interaction(
            str(row.get("parent_turn_id") or ""),
            call_id=str(row.get("call_id") or ""),
            child_run_id=child_run_id,
        )
        if interaction is None:
            # 作者入口那一跑没有等待中的父任务（`delegate` 直接跑完），这里没什么可唤醒的。
            return {"woke": False, "reason": "no waiting parent interaction"}
        status = str(interaction.get("status") or "")
        if status in {"resolved", "canceled"}:
            # 挂起补结算（`_settle_terminal_children_in_pending`）可能已经消费了这一笔：
            # 决定里记着同一个 `child_run_id` 才算「这次结果已送进父任务」；早先因别的原因
            # 解决（例如没有父任务在等）仍算没唤醒，且绝不重复写决定。
            decided = interaction.get("decision") if isinstance(interaction.get("decision"), Mapping) else {}
            already = child_run_id and str(decided.get("child_run_id") or "") == child_run_id
            return {"woke": bool(already), "reason": "interaction already resolved"}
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
            },
            "source": dict(payload.get("source") or {}),
            "version": dict(payload.get("version") or {}),
            "code": str(payload.get("code") or ""),
            "reason": str(payload.get("reason") or payload.get("findings") or ""),
        }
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
