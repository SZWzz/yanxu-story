"""H50-10（服务层）：作者计划用例 —— 候选、审阅、批准、暂停/恢复/取消、重规划。

语义（与方案 §4 / §3.4 对齐）：

* **模型只产生候选**：`create_candidate` 只写 `draft`（或由调用方显式转 `reviewing`），
  绝不自动批准；候选本身走现有会话的同一预算与归档（调用方负责）。
* **principal 来自服务端**：构造器接受一个 `principal`（认证入口给的身份），所有控制动作都用它，
  HTTP/DTO 里的任何 principal 字段都不读。
* **namespace 来自服务端**：`project_id` 一一映射 Plan namespace；跨项目调用在进入 store 前被拒。
* **批准绑定当前 revision**：`decide_approval` 要求 `expected_control_version` 与当前一致
  （CAS），并要求 `definition_digest`/`envelope_digest` 与已存定义相符 —— 改了计划就必须重审。
* **拒绝是可读机器码**：`PlanRefused.reason_code` 原样带出，不包装成 HTTP 200 空成功。

这一层不碰 HTTP/UI（路由与 DTO 是 H50-10 剩余的一半），也不替代章节正典或工具具体审批。
"""

from __future__ import annotations

import time

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from yanxu_harness.plans import criterion_digest
from yanxu_harness.plans.codec import definition_digest
from yanxu_harness.plans.types import (
    AcceptanceRecord,
    AcceptanceResult,
    PlanApprovalRequest,
    PlanDefinition,
    PlanRefused,
    PlanSnapshot,
    PlanStatus,
)

from .agent_control_store import AgentControlStore, ControlStoreDisabled

__all__ = [
    "AgentPlanService",
    "PlanCapabilityDisabled",
    "PlanControlConflict",
]


class PlanCapabilityDisabled(RuntimeError):
    """控制能力没开启：与 HTTP 层的稳定码一致，调用方不许把它当成"空计划"。"""

    code = "plan_capability_disabled"


class PlanControlConflict(RuntimeError):
    """控制版本/摘要不匹配：并发或计划已改，必须重新审阅。"""

    code = "plan_control_conflict"


@dataclass(frozen=True)
class PlanActor:
    """服务端认定的一次控制动作发起人。"""

    principal: str
    project_id: str

    def __post_init__(self) -> None:
        if not str(self.principal).strip():
            raise ValueError("plan actor requires a server-side principal")
        if not str(self.project_id).strip():
            raise ValueError("plan actor requires a project namespace")


def active_approval(snapshot: PlanSnapshot, *, now_ms: int) -> Any | None:
    """这一版当前有效的批准（撤销/过期/摘要不符都不算）；两步执行与 HTTP 门共用。"""

    record = snapshot.record
    definition = snapshot.definition
    revoked = {item.decision_id for item in snapshot.revocations}
    for approval in snapshot.approvals:
        if str(getattr(approval.decision, "value", approval.decision)) != "approved":
            continue
        if approval.revision != record.current_revision:
            continue
        if approval.definition_digest != record.definition_digest:
            continue
        if approval.decision_id in revoked:
            continue
        if approval.expires_at_ms is not None and int(approval.expires_at_ms) <= now_ms:
            continue
        if definition is not None and definition.envelope_digest != approval.execution_envelope_digest:
            continue
        return approval
    return None


class AgentPlanService:
    """一个项目内的计划控制用例；所有写动作都经包的 CAS 语义。"""

    def __init__(self, control: AgentControlStore, *, actor: PlanActor) -> None:
        self._control = control
        self._actor = actor

    # -- helpers --------------------------------------------------------------------

    def _port(self):
        try:
            return self._control.require_orchestration()
        except ControlStoreDisabled as exc:  # 明确拒绝，不是"没有计划"
            raise PlanCapabilityDisabled(str(exc)) from exc

    def _namespace(self, namespace: str | None) -> str:
        """URL/请求里带的 namespace 只能等于服务端认定的那个项目。"""

        requested = str(namespace or "").strip()
        if requested and requested != self._actor.project_id:
            raise PlanRefused("cross_project", "plan namespace must be the authenticated project")
        return self._actor.project_id

    def _notify(self, snapshot: PlanSnapshot, event_type: str) -> None:
        """把控制变化投影进现有 session 流；通知失败不改写控制事实。

        2026-11-26：写库之后还要**唤醒** SSE 连接。以前只写库不 publish，
        而 `events_stream` 的 heartbeat 间隔是 15s —— 于是「批准了但界面停在
        『待你确认』」最长要等 15s，`plan-stream-recovery.spec.ts` 等 15s 正好卡在边界。
        唤醒是 best-effort：拿不到 fanout 就退回 heartbeat，不影响控制事实。
        """

        try:
            from .agent_store import AgentStore

            written = AgentStore(self._control.story_store).append_plan_control_event(
                session_id=snapshot.record.session_id,
                plan_id=snapshot.record.plan_id,
                revision=snapshot.record.current_revision,
                control_version=snapshot.record.control_version,
                event_type=event_type,
            )
        except Exception:  # noqa: BLE001 - 事件是通知，不能回滚已提交的控制动作
            return
        self._wake_stream(snapshot, event_type)

    def _wake_stream(self, snapshot: PlanSnapshot, event_type: str) -> None:
        """让订阅了这个会话的 SSE 连接立刻重读持久日志（不携带载荷）。"""

        try:
            from .agent_host import get_story_agent_service

            service = get_story_agent_service()
            # 唤醒帧**不带 sequence**：它不是一个事件位置，只是「去重读」的信号。
            #
            # 两次踩坑记录：
            # * `sequence: 0` —— `PlanPanel` 的 effect 依赖 `projection.lastSequence`
            #   变化，0 不会让它变，界面永远不重读（停在「执行中」）。
            # * `sequence: head` —— 和刚写的 `plan_changed` 撞同一个 sequence，
            #   `applyEvent` 的「重复 sequence 丢弃」把**真事件**丢了
            #   （`plan-authoring.spec.ts` 的 `plan_paused` 计数变 0）。
            #
            # 正确做法：前端在 `applyEvent` **之前**拦下它，只 bump 一个独立的
            # `planWake` 计数（`PlanPanel` 监听它），不碰 `events` / `lastSequence`。
            service._publish(  # noqa: SLF001 - 同一进程内的唤醒通道
                str(getattr(self._control.story_store, "project_id", self._actor.project_id)),
                str(snapshot.record.session_id),
                {
                    "sequence": None,
                    "type": "plan_control_wake",
                    "status": "succeeded",
                    "turn_id": "",
                    "run_id": "",
                    "attempt_id": "",
                    "payload": {
                        "plan_id": str(snapshot.record.plan_id),
                        "control_version": int(snapshot.record.control_version),
                        "event_type": str(event_type),
                    },
                },
            )
        except Exception:  # noqa: BLE001 - 唤醒失败就退回 heartbeat
            return

    # -- 读 -------------------------------------------------------------------------

    async def read(self, plan_id: str, *, namespace: str | None = None) -> PlanSnapshot:
        port = self._port()
        snapshot = await port.read_plan(self._namespace(namespace), plan_id)
        if snapshot is None:
            raise PlanRefused("unknown_plan", f"no plan {plan_id!r} in this project")
        return snapshot

    async def read_events(self, plan_id: str, *, namespace: str | None = None, limit: int = 100):
        port = self._port()
        snapshot = await self.read(plan_id, namespace=namespace)
        return await port.read_plan_events(
            self._namespace(namespace),
            snapshot.record.plan_id,
            after_control_version=0,
            limit=limit,
        )

    # -- 候选与审阅 ------------------------------------------------------------------

    async def create_candidate(
        self,
        definition: PlanDefinition,
        *,
        request_id: str,
        submit_for_review: bool = False,
    ) -> PlanSnapshot:
        port = self._port()
        if definition.namespace != self._actor.project_id:
            raise PlanRefused("cross_project", "candidate namespace must be the authenticated project")
        created = await port.create_plan(
            definition, request_id=request_id, principal=self._actor.principal
        )
        snapshot = await self.read(created.plan_id)
        self._notify(snapshot, "created")
        if submit_for_review:
            created = await port.request_plan_review(
                created.namespace,
                created.plan_id,
                expected_control_version=created.control_version,
                request_id=f"{request_id}:review",
                principal=self._actor.principal,
            )
            snapshot = await self.read(created.plan_id)
            self._notify(snapshot, "review_requested")
        return snapshot

    async def request_review(
        self, plan_id: str, *, expected_control_version: int, request_id: str
    ) -> PlanSnapshot:
        port = self._port()
        record = await port.request_plan_review(
            self._actor.project_id,
            plan_id,
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "review_requested")
        return snapshot

    async def decide_approval(
        self,
        plan_id: str,
        *,
        decision: str,
        decision_id: str,
        expected_control_version: int,
        request_id: str,
        draft: PlanSnapshot,
        approval_policy_version: str = "1",
        expires_at_ms: int | None = None,
        reason: str = "",
    ) -> PlanSnapshot:
        """批准/拒绝当前 revision；摘要不符 = 计划已改，必须重审。"""

        port = self._port()
        if draft.record.plan_id != plan_id:
            raise PlanRefused("invalid_definition", "draft does not describe the requested plan")
        if draft.definition is None:
            raise PlanRefused("invalid_definition", "plan revision is missing from the snapshot")
        if definition_digest(draft.definition) != draft.record.definition_digest:
            raise PlanControlConflict("stored definition digest does not match its revision")
        if expected_control_version != draft.record.control_version:
            raise PlanControlConflict(
                f"plan is at control_version {draft.record.control_version}, not {expected_control_version}"
            )
        record = await port.decide_plan_approval(
            self._actor.project_id,
            plan_id,
            PlanApprovalRequest(
                decision_id=decision_id,
                decision=decision,
                approval_policy_version=approval_policy_version,
                expires_at_ms=expires_at_ms,
                reason=reason,
            ),
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "approval_decided")
        return snapshot

    async def revoke_approval(
        self, plan_id: str, decision_id: str, *, reason: str, expected_control_version: int, request_id: str
    ) -> PlanSnapshot:
        port = self._port()
        record = await port.revoke_plan_approval(
            self._actor.project_id,
            plan_id,
            decision_id,
            reason=reason,
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "approval_revoked")
        return snapshot

    # -- 执行控制 --------------------------------------------------------------------

    async def pause(self, plan_id: str, *, reason: str, expected_control_version: int, request_id: str) -> PlanSnapshot:
        port = self._port()
        record = await port.pause_plan(
            self._actor.project_id,
            plan_id,
            reason=reason,
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "plan_paused")
        return snapshot

    async def resume(self, plan_id: str, *, expected_control_version: int, request_id: str) -> PlanSnapshot:
        port = self._port()
        record = await port.resume_plan(
            self._actor.project_id,
            plan_id,
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "plan_resumed")
        return snapshot

    async def cancel(self, plan_id: str, *, reason: str, expected_control_version: int, request_id: str) -> PlanSnapshot:
        port = self._port()
        record = await port.request_plan_cancel(
            self._actor.project_id,
            plan_id,
            reason=reason,
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "cancel_requested")
        return snapshot

    async def request_replan(
        self, plan_id: str, *, reason: str, expected_control_version: int, request_id: str
    ) -> PlanSnapshot:
        port = self._port()
        record = await port.request_replan(
            self._actor.project_id,
            plan_id,
            reason=reason,
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "replan_requested")
        return snapshot

    async def publish_revision(
        self, definition: PlanDefinition, *, expected_control_version: int, request_id: str
    ) -> PlanSnapshot:
        """发布新 revision：**不带**旧批准（新 revision 必须重新审阅）。"""

        port = self._port()
        if definition.namespace != self._actor.project_id:
            raise PlanRefused("cross_project", "revision namespace must be the authenticated project")
        if definition.revision <= 1:
            raise PlanRefused("invalid_definition", "a published revision must be > 1")
        current = await self.read(definition.plan_id)
        if current.record.status is not PlanStatus.REPLANNING:
            # 包的合同：新 revision 只能从 replanning 发布（旧版必须先静止）。
            # 作者点"保存为新版本"就是一次显式重规划；这里把两步合成一个用例。
            current = await self.read(definition.plan_id)
            await port.request_replan(
                self._actor.project_id,
                definition.plan_id,
                reason=str(definition.replan_reason or "author_edit"),
                expected_control_version=expected_control_version,
                request_id=f"{request_id}:replan",
                principal=self._actor.principal,
            )
            current = await self.read(definition.plan_id)
            expected_control_version = current.record.control_version
        record = await port.publish_plan_revision(
            definition,
            expected_control_version=expected_control_version,
            request_id=request_id,
            principal=self._actor.principal,
        )
        snapshot = await self.read(record.plan_id)
        self._notify(snapshot, "revision_published")
        if snapshot.record.status in {PlanStatus.APPROVED, PlanStatus.EXECUTING}:
            raise PlanControlConflict("a new revision must not inherit the previous approval")
        # 新版本必须重新审阅：发布后直接送审（仍要作者显式批准，不自动执行）。
        reviewed = await port.request_plan_review(
            self._actor.project_id,
            record.plan_id,
            expected_control_version=snapshot.record.control_version,
            request_id=f"{request_id}:review",
            principal=self._actor.principal,
        )
        snapshot = await self.read(reviewed.plan_id)
        self._notify(snapshot, "review_requested")
        return snapshot

    async def retry_rejected_step(
        self,
        plan_id: str,
        step_id: str,
        *,
        retries_binding_id: str,
        expected_control_version: int,
        request_id: str,
        holder: str,
        # 这次 claim 只用于原子地准入新 binding；真正执行由计划驱动用**它自己的**
        # holder 重新领。留 60s 会让新 Task 被一个不执行的 holder 占住（AC21 的
        # “retry 之后没有下文”），所以默认只留一个提交后立刻过期的占位。
        ttl_seconds: float = 0.001,
    ):
        port = self._port()
        snapshot = await self.read(plan_id)
        status = str(getattr(snapshot.record.status, "value", snapshot.record.status))
        version = int(expected_control_version)
        if status == "paused":
            # 作者点「重试」的语义就是继续：被拒绝的步骤让计划暂停，先恢复控制事实，
            # 否则 retry_step 会以 plan_control_closed 拒绝，界面只剩一个死按钮。
            resumed = await self.resume(
                plan_id,
                expected_control_version=int(snapshot.record.control_version),
                request_id=f"{request_id}:resume",
            )
            version = int(resumed.record.control_version)
        claim = await port.retry_step(
            self._actor.project_id,
            plan_id,
            step_id,
            retries_binding_id=retries_binding_id,
            expected_control_version=version,
            request_id=request_id,
            principal=self._actor.principal,
            holder=holder,
            ttl_seconds=ttl_seconds,
        )
        snapshot = await self.read(plan_id)
        self._notify(snapshot, "step_retry_requested")
        return claim

    async def reject_step(
        self,
        plan_id: str,
        step_id: str,
        *,
        expected_control_version: int,
        request_id: str,
        reason: str = "",
    ) -> PlanSnapshot:
        """作者明确拒绝一个**已产出候选**的步骤：写正式 rejected 验收，binding 变为 rejected。

        这是 rejected→retry 的生产判据：不靠系统把失败/取消自动记成 rejected（那会绕过作者
        对取消的意图），也不伪造某个 verifier 的结论；拒绝是谁做的就记谁。
        """

        namespace = self._actor.project_id
        port = self._port()
        snapshot = await self.read(plan_id)
        if snapshot.definition is None:
            raise PlanRefused("invalid_definition", "plan revision is missing from the snapshot")
        if int(expected_control_version) != int(snapshot.record.control_version):
            raise PlanControlConflict(
                f"plan is at control_version {snapshot.record.control_version}, "
                f"not {expected_control_version}"
            )
        step = next(
            (item for item in snapshot.definition.steps if item.step_id == str(step_id)), None
        )
        if step is None:
            raise PlanRefused("unknown_reference", f"no step {step_id!r} in this revision")
        bindings = [
            item
            for item in await port.read_plan_bindings(
                namespace, plan_id, snapshot.record.current_revision
            )
            if item.step_id == str(step_id)
        ]
        if not bindings:
            raise PlanRefused("step_not_reviewable", "this step has no execution binding yet")
        binding = bindings[-1]
        if str(binding.binding_status) == "rejected":
            return snapshot
        if str(binding.binding_status) == "admitted":
            raise PlanRefused("step_not_reviewable", "this step is still executing")
        run = await port.load_run(str(binding.run_id))
        run_version = int(max(1, int(getattr(run, "version", 0) or 0)))
        stamp_ms = int(time.time() * 1000)
        reason_code = str(reason or "").strip() or "author_rejected"
        current_version = int(snapshot.record.control_version)
        for criterion in step.acceptance_criteria:
            record = AcceptanceRecord(
                acceptance_id=(
                    f"author-reject:{binding.binding_id}:{criterion.criterion_id}:{request_id}"
                ),
                namespace=namespace,
                plan_id=plan_id,
                revision=int(binding.revision),
                step_id=str(step_id),
                binding_id=str(binding.binding_id),
                criterion_id=str(criterion.criterion_id),
                verifier_id=str(criterion.verifier_id),
                verifier_version=str(criterion.verifier_version),
                criterion_digest=criterion_digest(criterion),
                result=AcceptanceResult.REJECTED,
                evidence_refs=(),
                source_snapshot_digest=f"author-rejected:{binding.binding_id}",
                decided_by=self._actor.principal,
                decided_at_ms=stamp_ms,
                request_id=str(request_id),
                reason_code=reason_code[:120],
                scope="step",
                run_version=run_version,
            )
            await port.record_acceptance(
                record,
                expected_control_version=current_version,
                principal=self._actor.principal,
            )
            latest = await self.read(plan_id)
            current_version = int(latest.record.control_version)
        rejected = await self.read(plan_id)
        self._notify(rejected, "step_rejected")
        return rejected

    # -- 只读诊断 --------------------------------------------------------------------

    async def require_executable(self, plan_id: str) -> PlanSnapshot:
        """HTTP/调度前置：状态与批准都有效才允许唤醒执行。"""

        snapshot = await self.read(plan_id)
        if snapshot.record.status.value not in {"approved", "executing"}:
            raise PlanRefused(
                "plan_not_approved", f"plan status {snapshot.record.status.value} cannot execute"
            )
        if active_approval(snapshot, now_ms=int(time.time() * 1000)) is None:
            raise PlanRefused("plan_not_approved", "this revision has no active approval")
        return snapshot

    async def ready_steps(self, *, limit: int = 64, cursor: str | None = None):
        return await self._port().read_ready_steps(self._actor.project_id, limit=limit, cursor=cursor)

    async def acceptances(self, plan_id: str, *, revision: int | None = None) -> Sequence[Any]:
        return await self._port().read_plan_acceptances(
            self._actor.project_id, plan_id, revision=revision
        )

    async def approvals(self, plan_id: str):
        return await self._port().read_plan_approvals(self._actor.project_id, plan_id)

    async def list_for_session(self, session_id: str, *, limit: int = 20, before: float | None = None):
        """会话内的计划分页（控制事实；`available` 之外不猜任何执行状态）。"""

        records = self._control.list_plan_records(
            self._actor.project_id, session_id=session_id, limit=limit, before_updated_at=before
        )
        rows = []
        for record in records:
            try:
                snapshot = await self.read(record["plan_id"])
            except PlanRefused:
                continue
            rows.append(self.to_summary_dto(snapshot))
        return rows

    def to_summary_dto(self, snapshot: PlanSnapshot) -> Mapping[str, Any]:
        record = snapshot.record
        definition = snapshot.definition
        return {
            "plan_id": record.plan_id,
            "session_id": record.session_id,
            "revision": record.current_revision,
            "control_version": record.control_version,
            "status": record.status.value,
            "definition_digest": record.definition_digest,
            "active_approval_id": record.active_approval_id,
            "reason": str(getattr(record, "reason", "") or ""),
            "title": getattr(definition, "title", ""),
            "goal": getattr(definition, "goal", ""),
            "step_count": len(getattr(definition, "steps", ()) or ()),
            "reason": str(getattr(record, "reason", "") or ""),
            "updated_at": record.updated_at if hasattr(record, "updated_at") else 0.0,
        }

    def to_dto(self, snapshot: PlanSnapshot) -> Mapping[str, Any]:
        """安全 DTO：只放控制事实，不放工具参数、路径或凭据。"""

        record = snapshot.record
        definition = snapshot.definition
        return {
            "plan_id": record.plan_id,
            "session_id": record.session_id,
            "revision": record.current_revision,
            "control_version": record.control_version,
            "status": record.status.value,
            "definition_digest": record.definition_digest,
            "active_approval_id": record.active_approval_id,
            "title": getattr(definition, "title", ""),
            "goal": getattr(definition, "goal", ""),
            "steps": [
                {
                    "step_id": step.step_id,
                    "title": step.title,
                    "instruction": step.instruction,
                    "depends_on": list(step.depends_on),
                    "acceptance": [
                        {
                            "criterion_id": criterion.criterion_id,
                            "verifier_id": criterion.verifier_id,
                            "verifier_version": criterion.verifier_version,
                            # 作者声明的阈值（例如 min_chars）是可见的验收条件，
                            # 不能只留在服务端内部让界面无法解释“为什么被拒绝”。
                            "config": dict(getattr(criterion, "config", {}) or {}),
                        }
                        for criterion in step.acceptance_criteria
                    ],
                }
                for step in (getattr(definition, "steps", ()) or ())
            ],
            "approvals": [
                {
                    "decision_id": approval.decision_id,
                    "decision": approval.decision.value,
                    "revision": approval.revision,
                    "definition_digest": approval.definition_digest,
                    "expires_at_ms": approval.expires_at_ms,
                }
                for approval in snapshot.approvals
            ],
            "revocations": [
                {
                    "decision_id": revocation.decision_id,
                    "reason": revocation.reason,
                }
                for revocation in snapshot.revocations
            ],
        }
