"""只读子任务执行器（HA05 S3）：按授权计划跑一次独立上下文的只读分析，把结果交回父任务。

作者 2026-10-17 定的语义在这一层落成的部分：

* **独立上下文**：子运行只拿任务说明与必要资料（当前版本正文 + 版本号），不继承父任务的 transcript；
* **工具取交集且只读**：只用 `plan.tools`（策略层已经保证与父任务取过交集、且都是只读）；
* **一层**：子运行的上下文里 `child_delegator` 为空，拿不到委派工具；
* **预算从父任务预留**：子运行的轮数上限就是预留额度；
* **结果带来源与版本**：回给父任务的载荷里有 `source`（child_run_id / 父回合）与 `version`（各资料引用
  的版本），父任务据此验收；
* **取消传播**：父任务的取消令牌会传给子运行，父取消时子运行停止并把孩子标成 cancelled。

模型侧工具（`delegate_readonly_analysis`）与界面入口是后续切片（S3b/S4）。这一层先给作者入口
一个可用的执行器。
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import math
import re
from typing import Any, Callable, Mapping, Sequence

from .agent_child_policy import (
    READONLY_DELEGATION_TOOL,
    ChildPlan,
    ChildRequest,
    DEFAULT_CHILD_POLICY,
    DEFAULT_ROOT_REQUEST_LIMIT,
    authorization_payload,
    plan_child_delegation,
)
from .agent_child_scope import CHILD_SCOPE_UNPROVABLE
from .agent_core.cancellation import CancellationToken
from datetime import datetime, timezone
from yanxu_harness.tasks import BudgetUnit, ChildAuthorization
from .agent_runtime.runner import CoreHarness
from .agent_tools import AgentToolContext, AgentToolRegistry

READONLY_CHILD_INSTRUCTIONS = (
    "你是一个只读分析子任务，只回答被问到的那一件事。"
    "只读资料、只报告结论与来源，不得写入任何资料、不得改变权限、不得执行命令。"
    "资料不足时明确说明缺什么，不要猜测。"
)

CHILD_STATUS_TERMINAL = frozenset({"succeeded", "failed", "cancelled", "outcome_unknown"})

#: 结论正文直接进关系行的上限；更长的结论进内容寻址的 durable artifact（按 ref 分片读回）。
CHILD_RESULT_INLINE_CHARS = 4_000

# --- RB03：完成度、停止原因与收尾请求 -------------------------------------------------

#: 完成度（与执行终态**分开**）：完整结论 / 部分结论 / 无结论 / 无法判断（旧记录）。
COMPLETION_COMPLETE = "complete"
COMPLETION_PARTIAL = "partial"
COMPLETION_NONE = "none"
COMPLETION_UNKNOWN = "unknown"
COMPLETIONS = frozenset({COMPLETION_COMPLETE, COMPLETION_PARTIAL, COMPLETION_NONE, COMPLETION_UNKNOWN})

#: 停止原因（安全分类）。
STOP_BUDGET_EXHAUSTED = "child_request_budget_exhausted"
STOP_DEADLINE = "child_deadline_exceeded"
STOP_PARENT_CANCELLED = "parent_cancelled"
STOP_CHILD_CANCELLED = "child_cancelled"
STOP_PROVIDER_FAILURE = "provider_failure"
STOP_AUTHOR_INTERACTION = "child_requested_author_interaction"
STOP_COMPLETED = "child_completed"
STOP_OPERATIONAL = "child_run_failed"

#: 收尾请求的声明集：**空集**。最后一请求不许再开新读取 —— 它只有机会整理，没有机会探索。
FINALIZATION_TOOL_NAMES: tuple[str, ...] = ()

#: 收尾交付块：模型在最后一条正文里给出完成度（宿主只校验**结构**，不把自报当成语义正确的证明）。
#: 没给出这个块的收尾请求不得被读成 `complete`。
FINALIZATION_BLOCK_RE = re.compile(
    r"\{[^{}]*\"completion\"\s*:\s*\"(?P<completion>complete|partial|none)\"[^{}]*\}",
    re.DOTALL,
)

#: 派发闸门拒绝的码（逐次占用用尽）里的“没有免费调用”分支。
BUDGET_REFUSAL_CODES = frozenset({"child-request-budget-exhausted", "child-budget-exhausted"})

#: 收尾请求的固定提示：真实剩余次数 + 已读来源 + 必须交付的结构。
FINALIZATION_HEADER = "# 最后一次请求（收尾）"


@dataclasses.dataclass
class ReadonlyChildRunner:
    """跑一次只读子任务所需的全部宿主依赖。"""

    registry: Any
    journal: Any
    story_store: Any
    notes_root: Any
    stream_fn: Any
    model: Any
    parent_context: AgentToolContext
    scope_refs: Sequence[str]
    parent_remaining_budget: float
    visible_tool_names: Sequence[str]
    child_run_id_factory: Callable[[], str]
    #: HR01：服务端算出的**范围事实**（版本化、有界、无凭据）。登记时落库，恢复时按它重建同一
    #: 约束；模型参数不能填它。为 None 时行上没有可核验范围，驱动按「不可核验」处理。
    scope_fact: Mapping[str, Any] | None = None
    material_reader: Callable[[str], Mapping[str, Any] | None] | None = None
    #: 父任务对某个引用有没有读权限（宿主自己的判定）。给了它就按逐条校验算范围。
    scope_validator: Callable[[str], bool] | None = None
    cancellation_token: Any = None
    #: 这一跑的轮数上限。**0 = 跟随获批额度**（默认）：策略给 8 次就真的能发 8 次，
    #: 不会"申请 8、暗中仍给 4"。要给更小的安全上限就显式传一个正数。
    max_turns_cap: int = 0
    #: 只有 `execute` 需要它；`start`（登记 + 挂起）不需要模型面，所以服务里那一跑的委派入口
    #: 可以只带登记能力（见 `AgentService._child_delegator_for_run`）。
    #: 发起这次委派的那一笔调用与它所在的模型动作批次。包内的 spawn 身份要求这两个都在
    #: （「同一段文字出现在另一个动作里就是另一个孩子」），所以缺了它们宁可拒绝也不猜。
    call_id: str = ""
    model_action_id: str = ""
    #: SA01a：根任务绑定与**绝对**期限。登记时写入关系行；重放/断点重做不刷新它。
    root_task_id: str = ""
    deadline_at: str = ""
    #: SA01c：根任务额度上限（部署可给更小值）；孩子的划拨从根余额里预留。
    root_budget_limit: float = DEFAULT_ROOT_REQUEST_LIMIT
    #: AC31/32：根 typed 账上的划拨入口（服务端注入）。None = 旧行为（测试夹具）。
    grant_reserver: Any = None
    grant_settler: Any = None
    #: RB03：这一跑适用的孩子策略。生产默认 `DEFAULT_CHILD_POLICY`（每孩子 4 次请求的上限）；
    #: 测试/部署要显式给一份别的策略才能改变它 —— 「获批 8 次」不能是伪装出来的。
    policy: Any = DEFAULT_CHILD_POLICY
    #: 最近一次子运行的收尾文本（`_run_child` 写入，`_answer_text` 读）。
    _last_answer: str = ""
    #: 最近一次真正**送进 prompt** 的那一份资料（读时绑定版本用；不在时退回重读）。
    _last_materials: list[tuple[str, Mapping[str, Any]]] = dataclasses.field(default_factory=list)

    async def start(self, raw_request: Mapping[str, Any]) -> Mapping[str, Any]:
        """登记一次委派并**不执行**：父任务据此挂起、把自己的执行槽放掉。

        返回 `{"status": "waiting", "child_run_id": …}`，或者一条明确的拒绝。重复的同一次委派
        （同一个 spawn 身份）拿回同一条孩子，不会再预留一次预算（AC17）。
        """

        request = _as_request(raw_request)
        # 调用身份优先来自这一次调用（模型侧工具把 `tool_context` 上的 call id 与批次引用递进来）；
        # 构造器上的那两个是作者入口（S3a）用的。
        call_id = str(
            raw_request.get("call_id") or self.call_id or getattr(self.parent_context, "tool_call_id", "") or ""
        ).strip()
        model_action_id = str(raw_request.get("model_action_id") or self.model_action_id or "").strip()
        if not call_id or not model_action_id:
            return {
                "status": "refused",
                "code": "missing-call-identity",
                "reason": "委派需要发起调用的 call id 与它所在的模型动作批次；缺了任何一个就无法稳定标识这次父子关系",
            }
        outcome = plan_child_delegation(
            registry=self.registry,
            request=request,
            policy=self.policy,
            parent_visible_tools=self.visible_tool_names,
            parent_scope=self._parent_scope(request),
            # HR03：名额/额度**不在这里**判。判在存储层的原子准入里 —— 否则「同一次委派在额度用尽
            # 之后重放」会先被这里的限额拦掉，拿不回已有孩子。这里的几次取值只用于过结构检查
            # （一层、工具交集、资料范围）。
            parent_remaining=float("inf"),
            already_reserved=0.0,
            existing_children=0,
            parent_task_id=self.parent_context.turn_id,
            model_action_id=model_action_id,
            call_id=call_id,
            namespace=self.parent_context.project_id,
            session_id=self.parent_context.session_id,
        )
        if outcome.plan is None:
            return {"status": "refused", "code": outcome.refused_code, "reason": outcome.reason}

        plan = outcome.plan
        scope_fact, scope_code, scope_reason = self._registration_scope_fact(request)
        if scope_fact is None:
            # 拿不出可核验范围就不登记：「没范围」既不是「作者档」也不是「全部资料」；
            # 请求一个**不是收窄**的视角同样拒绝（子任务不能比父任务看得多）。
            return {
                "status": "refused",
                "code": scope_code or CHILD_SCOPE_UNPROVABLE,
                "reason": scope_reason
                or (
                    "这次委派没有可核验的服务端资料范围事实（POV 档必须先解析出视角人物）；"
                    "不按当前默认配置或作者档补算范围。"
                ),
            }
        budget = float(self.parent_remaining_budget)
        grant_id: str | None = None
        if self.grant_reserver is not None and float(plan.budget_amount) > 0:
            grant_id = await self.grant_reserver(plan.spawn_identity, float(plan.budget_amount))
            if grant_id is None:
                return {
                    "status": "refused",
                    "code": "root_budget_exhausted",
                    "reason": "根任务额度不足，不能为这个子任务划拨请求额度。",
                }
        row, created, refused_code, reason = self.journal.register_child_run_admitted(
            child_run_id=self.child_run_id_factory(),
            parent_turn_id=self.parent_context.turn_id,
            parent_attempt_id=self.parent_context.attempt_id,
            parent_run_id=self.parent_context.run_id,
            parent_task_id=self.parent_context.turn_id,
            spawn_identity=plan.spawn_identity,
            call_id=call_id,
            instruction=request.instruction,
            profile=plan.profile,
            model_action_id=model_action_id,
            material_refs=plan.material_refs,
            # 业务工具与**服务端加的依赖**分开落库：`tools_json` 只装请求里那个交集
            # （同一个 spawn 身份的「行为参数」判据也只看它），依赖连同来源理由进
            # `dependency_tools_json`；重建计划时两者取并集（见 `_plan_from_row`）。
            tools=tuple(sorted(set(plan.tools) - set(plan.dependency_tools))),
            dropped_tools=plan.dropped_tools,
            dependency_tools=plan.dependency_tools,
            result_schema=dict(plan.authorization.result_schema),
            budget_unit=plan.budget_unit,
            budget_reserved=plan.budget_amount,
            budget_requested=float(request.budget_amount),
            scope_fact=scope_fact,
            max_children=int(getattr(self.policy, "max_children_per_parent", DEFAULT_CHILD_POLICY.max_children_per_parent)),
            # 生产入口现在传的是 `int`（根总预算还没接通，见方案 §5），那时不做额度门；
            # 有限额度一律在事务里判。
            # typed 划拨已占住根额度：旧表不再重复预留（避免两套账都扣）。
            parent_budget=(budget if math.isfinite(budget) else None) if grant_id is None else None,
            root_task_id=str(raw_request.get("root_task_id") or self.root_task_id or ""),
            deadline_at=str(raw_request.get("deadline_at") or self.deadline_at or ""),
            root_budget_limit=float(self.root_budget_limit),
        )
        if refused_code:
            return {"status": "refused", "code": refused_code, "reason": reason}
        if not created:
            # 重复启动：复用已有的孩子。已经跑完的直接拿回结果；还在跑的告诉调用方「等它」——
            # 两种都不再跑第二遍（AC17）。
            payload = _payload_from_row(row)
            if str(row.get("status") or "") in CHILD_STATUS_TERMINAL:
                return payload
            return {
                "status": "waiting",
                "child_run_id": row["child_run_id"],
                "duplicate": True,
                "authorization": authorization_payload(plan),
                "budget": {"reserved": float(row.get("budget_reserved") or 0.0), "unit": plan.budget_unit},
            }
        return {
            "status": "waiting",
            "child_run_id": row["child_run_id"],
            "authorization": authorization_payload(plan),
            "budget": {"reserved": plan.budget_amount, "unit": plan.budget_unit},
        }

    def _registration_scope_fact(
        self, request: ChildRequest | None = None
    ) -> tuple[Mapping[str, Any] | None, str, str]:
        """登记用的范围事实：构造时给的那份优先，否则从**构造时的父上下文快照**现算。

        两种来源都过同一个校验器；现算那一支走与生产委派入口同一份解析（`resolve_turn_scope`）——
        「本章视角」在快照里没有那个 id，不解析就会把 POV 档退化成作者档。最后 POV 档必须真的
        解析出视角人物：「解析不出人物」不是「按作者档读」的理由（与 `tool_scope` 同一条纪律）。

        SA03：请求可以把可见性**收窄**到某个视角人物（作者/全知档 → 该人物视角）；已经是 POV 档时
        换一个视角不算收窄（那是另一份可见集），直接拒绝 —— 子任务永远不能比父任务看得多。
        """

        from .agent_child_scope import build_scope_fact, verify_scope_fact

        fact = verify_scope_fact(self.scope_fact) if self.scope_fact else None
        if fact is None:
            snapshot = dict(getattr(self.parent_context, "context_snapshot", {}) or {})
            try:
                from .agent_tool_scope import resolve_turn_scope

                resolved = resolve_turn_scope(self.story_store, snapshot)
            except Exception:  # noqa: BLE001 - 解不出来就让事实缺 POV，下面按不可核验拒绝
                resolved = {}
            fact = build_scope_fact({**snapshot, **resolved})
        if fact.get("scope") == "pov" and not fact.get("viewer_entity_id"):
            return None, CHILD_SCOPE_UNPROVABLE, ""
        requested_viewer = str(getattr(request, "viewer_entity_id", "") or "").strip()
        requested_position = str(getattr(request, "story_position_id", "") or "").strip()
        parent_position = str(fact.get("story_position_id") or "").strip()
        if requested_position and parent_position and requested_position != parent_position:
            from .agent_child_policy import REFUSAL_SCOPE_NOT_NARROWER

            return (
                None,
                REFUSAL_SCOPE_NOT_NARROWER,
                "这次请求想换一个知识时点；自己的任务已经有知识时点时，子任务必须用同一个。",
            )
        if requested_viewer:
            if fact.get("scope") == "pov" and requested_viewer != str(fact.get("viewer_entity_id") or ""):
                from .agent_child_policy import REFUSAL_SCOPE_NOT_NARROWER

                return (
                    None,
                    REFUSAL_SCOPE_NOT_NARROWER,
                    "这次请求想把孩子的可见性换成另一个视角；首版只允许从全知档收窄到某一个视角，"
                    "不允许换视角或回到全知。",
                )
            position = requested_position or parent_position
            if not position:
                from .agent_child_policy import REFUSAL_POSITION_REQUIRED

                return (
                    None,
                    REFUSAL_POSITION_REQUIRED,
                    "把可见性收窄到某个视角时必须给出知识时点（story_position_id）：不静默按「最新」读，"
                    "也不替这次委派编一个时点。",
                )
            if self.story_store.get_position(position) is None:
                return None, "child-scope-position-unknown", f"这个知识时点不在项目里：{position}"
            fact = build_scope_fact(
                {
                    **fact,
                    "scope": "pov",
                    "viewer_entity_id": requested_viewer,
                    "viewer_entity_source": "child_request",
                    "story_position_id": position,
                    "reader_position_id": str(fact.get("reader_position_id") or position),
                }
            )
        return fact, "", ""

    async def execute(
        self,
        child_run_id: str,
        *,
        attempt: Mapping[str, Any] | None = None,
        worker_id: str = "",
        orphan_grace_seconds: float = 300.0,
    ) -> Mapping[str, Any]:
        """领一条**已登记**的孩子并在自己的执行槽里跑完它，然后把结果写进账本。

        「领」是账本上的独立 attempt：`claim_child_attempt` 在同一个事务里创建本次领取的
        run/attempt 身份（含 lease/fencing）。已经终态的行直接读回结果，不重跑；活 lease 被别的
        worker 持着时明确回 `claimed-elsewhere`。父任务的取消令牌会传进来，父取消时孩子停并把
        预留还回去（取消版本 +1，迟到写入被 fencing 拒掉）。

        `attempt` 已经给定时不再领取（调用方已经领过，例如驱动），执行身份就用它。
        """

        if self.stream_fn is None:
            # 「登记」不需要模型面；只有真正执行才需要。拿不到 stream 的实例（例如服务里这一跑的
            # 委派入口 —— 执行交给驱动）明确拒绝，而不是跑一半炸在 provider 适配器里。
            return {
                "status": "refused",
                "code": "child-execution-not-configured",
                "reason": "这个委派入口只负责登记；执行要交给驱动（run_pending_child_runs）",
            }
        row = self.journal.get_child_run(child_run_id)
        if row is None:
            return {"status": "refused", "code": "child-run-not-found", "reason": f"没有这条子任务：{child_run_id}"}
        if str(row.get("status") or "") in CHILD_STATUS_TERMINAL:
            return _payload_from_row(row)

        worker = str(worker_id or getattr(self, "worker_id", "") or "child-runner")
        claimed = None
        if attempt is None:
            claimed = self.journal.claim_child_attempt(
                child_run_id, worker_id=worker, orphan_grace_seconds=orphan_grace_seconds
            )
            if claimed is None:
                current = self.journal.get_child_run(child_run_id) or {}
                if str(current.get("status") or "") in CHILD_STATUS_TERMINAL:
                    # 终态已经是别人写的（例如刚被作者取消）：已经派发过的按累计消耗结清，
                    # 从未派发的取消必须**释放**，不能把这份预占留在根账上。
                    charged = float(self.journal.child_charged_requests(child_run_id))
                    terminal_status = str(current.get("status") or "")
                    if terminal_status == "outcome_unknown":
                        state = "unknown"
                    elif terminal_status == "cancelled" and charged <= 0.0:
                        state = "released"
                    else:
                        state = "settled"
                    await self._settle_grant(
                        current,
                        state=state,
                        actual=charged,
                        note="terminal before this claim",
                    )
                    return _payload_from_row(current)
                return {
                    "status": "claimed-elsewhere",
                    "code": "child-run-already-claimed",
                    "reason": "这条孩子被另一个 worker 或另一个 attempt 持有",
                    "child_status": str(current.get("status") or ""),
                }
            row = dict(claimed["run"])
            attempt = dict(claimed["attempt"])
        attempt_id = str(attempt.get("attempt_id") or "")
        lease_token = str(attempt.get("lease_token") or "")
        if not attempt_id or not lease_token:
            raise ValueError("execute needs a claimed child attempt")

        if _deadline_passed(row):
            # 绝对期限过了就不再发模型请求：明确记一笔失败，而不是拿剩余时间碰运气。
            failed = self.journal.complete_child_attempt(
                attempt_id,
                worker_id=worker,
                lease_token=lease_token,
                status="failed",
                usage={"model_requests": 0.0},
                error_code="child-deadline-exceeded",
                result={"findings": "", "sources": []},
                result_source={"child_run_id": child_run_id},
                release_budget=True,
            )
            # 没发过请求：划拨回给根账本（可证明未曾开始）。
            await self._settle_grant(row, state="released", note="deadline before dispatch")
            return _payload_from_row(failed)

        plan = _plan_from_row(row)
        request = _request_from_row(row)
        if _is_cancelled(self.parent_context):
            await self._settle_grant(row, state="released", note="cancelled before dispatch")
            cancelled = self.journal.cancel_child_run(child_run_id, error_code="parent_cancelled")
            return _payload_from_row(cancelled)

        # 取消要传到孩子**自己的**执行令牌上：账本上的 `cancel_version` 是权威（单孩子取消、
        # 父取消、跨进程取消都写它），但光落账不会打断正在飞的模型请求。这里派生一个子令牌
        # （父取消连带取消子、子取消不碰父），由两个观察者把「父上下文已取消」与「孩子行的
        # 取消版本动了」都翻成令牌上的取消；harness 在每个请求前查这个令牌。
        token = _derive_child_token(self.cancellation_token)
        watcher = _watch_parent_cancel(self.parent_context, token)
        # 账本上的取消版本是权威，但光落账不会打断已经在飞的子运行：循环每个动作之前都会读一次
        # 取消信号，所以这里给的是**同步读账本**的信号（不是轮询任务 —— 轮询会让「取消刚落地、
        # 下一个请求紧接着发出」这个窗口照样漏过去）。
        signal = _ChildCancelSignal(
            journal=self.journal, child_run_id=child_run_id, baseline=int(row.get("cancel_version") or 0), token=token
        )
        used = 0.0
        history: list[Any] = []
        facts: dict[str, Any] = {}
        try:
            child_outcome, used, history, facts = await self._run_child(
                plan,
                request,
                run_id=str(row.get("run_id") or ""),
                attempt_id=attempt_id,
                worker_id=worker,
                lease_token=lease_token,
                cancellation_token=signal,
            )
        except asyncio.CancelledError:
            try:
                # 已经在跑就被取消：无法证明未消耗，按未知保留这份划拨（不退额）。
                await self._settle_grant(row, state="unknown", note="cancelled mid-flight")
                self.journal.cancel_child_run(child_run_id, error_code="cancelled")
            except Exception:  # noqa: BLE001 - 终态已由别人写下：保留它，不覆盖
                pass
            raise
        finally:
            if watcher is not None:
                watcher.cancel()

        if _is_cancelled(self.parent_context):
            try:
                consumed = self.journal.child_charged_requests(child_run_id)
                await self._settle_grant(
                    row,
                    state="settled" if consumed > 0 else "unknown",
                    actual=consumed if consumed > 0 else None,
                    note="parent cancelled after dispatch",
                )
                self.journal.cancel_child_run(child_run_id, error_code="parent_cancelled")
            except Exception:  # noqa: BLE001 - 以账本终态为准
                pass
            current = self.journal.get_child_run(child_run_id) or {}
            return dict(_payload_from_row(current))

        completion = str(facts.get("completion") or COMPLETION_UNKNOWN)
        status = "succeeded" if completion == COMPLETION_COMPLETE else "failed"
        # 孩子挂起（例如它自己问了作者一个问题或请求审批）：首版**不伪造批准**，也不把它变成
        # 给作者看的审批卡 —— 它以明确失败结束，并把「它想要作者交互」这件事回传给父任务。
        outcome_error = (
            "child_requested_author_interaction"
            if str(child_outcome) == "suspended"
            else (str(getattr(self, "_last_failure_code", "") or "") or "child_run_failed")
        )
        source = {
            "child_run_id": child_run_id,
            "parent_turn_id": self.parent_context.turn_id,
            "spawn_identity": plan.spawn_identity,
        }
        version = self._bound_material_versions(plan.material_refs)
        findings = str(facts.get("findings") or "") or self._answer_text(plan, request, child_outcome)
        result_body = self._bounded_child_result(row, findings, plan.material_refs)
        findings = str(result_body["findings"])
        budget_state = _budget_state(
            row,
            plan,
            used,
            facts,
            charged=self.journal.child_charged_requests(child_run_id),
        )
        result_body.update(
            {
                "completion": completion,
                "stop_reason": str(facts.get("stop_reason") or STOP_OPERATIONAL),
                "checked": list(facts.get("checked") or ()),
                "unverified": list(facts.get("unverified") or ()),
                "completion_downgrades": list(facts.get("completion_downgrades") or ()),
                "scope_withheld": list(facts.get("scope_withheld") or ()),
                "finalization": dict(facts.get("finalization") or {}),
                "archive": dict(facts.get("archive") or {}),
                "budget": budget_state,
                # 内部读回用同一份事实（`_payload_from_row` 按这个名字恢复 `budget`）。
                "budget_state": budget_state,
            }
        )
        payload = {
            "status": status,
            "findings": findings,
            **({"code": outcome_error} if status != "succeeded" else {}),
            "truncated": bool(result_body.get("truncated")),
            "result_ref": str(result_body.get("result_ref") or ""),
            "result_sha256": str(result_body.get("result_sha256") or ""),
            "result_chars": int(result_body.get("result_chars") or len(findings)),
            "sources": list(plan.material_refs),
            "checked": list(result_body["checked"]),
            "unverified": list(result_body["unverified"]),
            "completion": completion,
            "stop_reason": result_body["stop_reason"],
            "completion_downgrades": list(result_body["completion_downgrades"]),
            "budget_violations": list((result_body["finalization"] or {}).get("violations") or ()),
            "scope_withheld": list(result_body.get("scope_withheld") or ()),
            "archive": dict(result_body["archive"]),
            "source": source,
            "version": version,
            "authorization": authorization_payload(plan),
            "budget": dict(result_body["budget_state"]),
        }
        if findings and status != "succeeded":
            # 部分正文可以带回父任务（它是有来源的材料），但这一点不改变终态。
            payload["partial"] = True
        try:
            # CAS：只从这一次 attempt 写终态。父任务取消/另一个 worker 先写了终态/这条孩子已经
            # 被新 attempt 接替时，这里必须失败 —— 迟到结果不得覆写取消或未知。
            self.journal.complete_child_attempt(
                attempt_id,
                worker_id=worker,
                lease_token=lease_token,
                status=status,
                usage={"model_requests": float(used)},
                history=history,
                checkpoint=self._attempt_checkpoint(row, plan, version, findings, used, facts),
                result=result_body,
                result_source=source,
                result_version=version,
                error_code="" if status == "succeeded" else outcome_error,
                release_budget=status != "succeeded",
            )
        except Exception:  # noqa: BLE001 - 别人先写了终态：以账本为准，不覆盖
            return dict(_payload_from_row(self.journal.get_child_run(child_run_id) or {}))
        # 孩子的实际消耗从划拨里结算：**持久占用**（每次派发前记的账 + 失联 reconcile），
        # 没用完的部分自然回到根余额（不是新额度）。
        await self._settle_grant(
            row,
            state="settled",
            actual=self.journal.child_charged_requests(child_run_id),
            note=f"child {status}",
        )
        return payload

    async def _settle_grant(
        self,
        row: Mapping[str, Any],
        *,
        state: str,
        actual: float | None = None,
        note: str = "",
    ) -> None:
        """把这份划拨结算回根账本（幂等）；旧行/测试夹具没有预留就是无操作。"""

        child_run_id = str(row.get("child_run_id") or "")
        if not child_run_id:
            return
        if self.grant_settler is not None:
            try:
                await self.grant_settler(
                    str(row.get("spawn_identity") or ""), state, actual, str(note or "")
                )
            except Exception:  # noqa: BLE001 - 已在别处结算：幂等边界在存储层
                return
        try:
            self.journal.settle_child_grant(
                child_run_id, state=state, actual=actual, note=str(note or "")
            )
        except Exception:  # noqa: BLE001 - 已在别处结算：幂等边界在存储层
            return

    async def delegate(self, raw_request: Mapping[str, Any]) -> Mapping[str, Any]:
        """作者入口的一次性版本：登记 + 立刻在自己的执行槽里跑完（S3a 的行为，保留）。"""

        started = await self.start(raw_request)
        if str(started.get("status") or "") != "waiting":
            return started
        return await self.execute(str(started["child_run_id"]))

    def _parent_scope(self, request: ChildRequest) -> tuple[str, ...]:
        """父任务的可读范围：给了校验器就按它逐条判，否则用构造时给的那一组。

        校验器是宿主自己的读授权（同一份判定），所以「父任务读得到，孩子才可以读」这条语义
        不需要适配层另造一套白名单。
        """

        if self.scope_validator is None:
            return tuple(str(item) for item in self.scope_refs)
        allowed: list[str] = []
        for ref in request.material_refs:
            try:
                if self.scope_validator(str(ref)):
                    allowed.append(str(ref))
            except Exception:  # noqa: BLE001 - 判不动就不给它（保守侧）
                continue
        return tuple(allowed)

    # -- 子运行 -----------------------------------------------------------------

    def _child_archive(
        self, *, child_run_id: str, attempt_id: str, worker_id: str, lease_token: str
    ) -> "_ChildArchive":
        return _ChildArchive(
            journal=self.journal,
            child_run_id=str(child_run_id),
            attempt_id=str(attempt_id),
            worker_id=str(worker_id),
            lease_token=str(lease_token),
        )

    async def _run_child(
        self,
        plan: ChildPlan,
        request: ChildRequest,
        *,
        run_id: str = "",
        attempt_id: str = "",
        worker_id: str = "",
        lease_token: str = "",
        cancellation_token: Any = None,
    ) -> tuple[str, float, list[Any], dict[str, Any]]:
        """跑一次子分析，返回 `(终态, 模型请求次数, 孩子自己的历史, 完成度事实)`。

        执行身份用子运行**自己**的 run/attempt（不是父的）；历史只包含孩子自己的消息，
        父 transcript 不在这里，也不写进父的账本。

        RB01：每轮结算后把当轮消息**增量**写进孩子自己的归档（owner = child run + attempt）；
        跑完再补上最后一条，并定完整性。
        RB03：额度内最后一次请求是收尾请求 —— 它的可声明工具集被收成空集，上下文给出真实剩余
        次数、已读来源与缺项，要求交付结果/缺项。
        """

        tools = {definition.name: definition for definition in self.registry.definitions()}
        child_context = dataclasses.replace(
            self.parent_context,
            run_id=str(run_id or self.parent_context.run_id),
            attempt_id=str(attempt_id or self.parent_context.attempt_id),
            deployable_tool_names=frozenset(plan.tools),
            available_tool_names=frozenset(plan.tools),
            tool_call_id=None,
            child_delegator=None,
            # 孩子的执行权是它自己 attempt 行上的 CAS/lease，不继承父回合的 worker 租约：
            # 带着父租约去写父回合（exposure manifest）会写错对象，也会让子运行的写入看起来
            # 像父任务写的。
            worker_id=None,
            lease_token=None,
            lease_is_valid=None,
        )
        child_run_id = str(
            (self.journal.get_child_attempt(str(attempt_id)) or {}).get("child_run_id") or ""
        ) if attempt_id else ""
        run_row = self.journal.get_child_run(child_run_id) if child_run_id else None
        granted = float(
            (run_row or {}).get("budget_reserved")
            or (run_row or {}).get("budget_requested")
            or plan.budget_amount
            or 0.0
        )
        archive = (
            self._child_archive(
                child_run_id=child_run_id, attempt_id=str(attempt_id),
                worker_id=str(worker_id), lease_token=str(lease_token),
            )
            if child_run_id and worker_id and lease_token
            else None
        )
        finalization = _FinalizationState(
            granted=granted,
            charged=self.journal.child_charged_requests(child_run_id) if child_run_id else 0.0,
        )
        # 第一请求就是收尾请求的两种情形：额度只有一次（或更少），或者这是一次**恢复**而剩余额度
        # 已经只剩一格（失联重领不许重获收尾机会）。两种情形下声明集从一开始就是空集，不诱使模型
        # 先去探索再没机会收尾。
        first_request_is_final = (
            finalization.granted <= 1
            or (finalization.granted > 0 and finalization.charged + 1.0 >= finalization.granted)
        )
        if first_request_is_final:
            finalization.mark_next_request_final(at=0)
        deployable = tuple(FINALIZATION_TOOL_NAMES) if first_request_is_final else tuple(plan.tools)
        child_context = dataclasses.replace(
            child_context,
            deployable_tool_names=frozenset(deployable),
            available_tool_names=frozenset(deployable),
            # RB02：引用授权事实（服务端写，模型参数碰不到）。带 child run / attempt / 范围指纹 ——
            # 孩子自己的工具结果只签给它自己，读回时按同一份范围指纹核验。
            context_snapshot={
                **dict(child_context.context_snapshot),
                "_child_artifact_scope": {
                    "child_run_id": child_run_id,
                    "attempt_id": str(attempt_id),
                    "scope_fingerprint": str((run_row or {}).get("scope_fingerprint") or ""),
                },
            },
        )
        child_registry = AgentToolRegistry([tools[name] for name in deployable if name in tools])

        def turn_hook(completed: Any) -> Mapping[str, Any] | None:
            """每轮之后：归档当轮消息；决定下一次请求是不是收尾请求。"""

            # 归档只在有执行身份时写；但**消息数**（收尾轮的定位标记）与它无关，必须总是算 ——
            # 否则没有 archive 的那条路径会在这里 `UnboundLocalError`（押发不了下一步请求）。
            messages = list(getattr(getattr(completed, "context", None), "messages", ()) or ())
            if archive is not None:
                archive.ingest(messages)
            charged_now = self.journal.child_charged_requests(child_run_id) if child_run_id else 0.0
            finalization.note_turn(charged_now)
            if finalization.granted > 0 and charged_now + 1.0 >= finalization.granted:
                finalization.mark_next_request_final(at=len(messages))
                return {
                    "messages": [
                        _finalization_message(
                            granted=finalization.granted,
                            charged=charged_now,
                            read_sources=archive.read_sources() if archive is not None else (),
                        )
                    ]
                }
            return None

        def tool_policy(facts: Mapping[str, Any]) -> Sequence[str] | None:
            """收尾请求的声明集：只沿现有集合向下收，不能添加任何工具。"""

            charged_now = self.journal.child_charged_requests(child_run_id) if child_run_id else 0.0
            declared = tuple(str(name) for name in (facts.get("declared_tool_names") or ()))
            if finalization.granted > 0 and charged_now + 1.0 >= finalization.granted:
                finalization.mark_next_request_final()
                return tuple(name for name in declared if name in FINALIZATION_TOOL_NAMES)
            return None

        harness = CoreHarness(
            child_registry,
            stream_fn=_resolve_stream_fn(self.stream_fn),
            model=self.model,
            instructions_for=lambda _context, _plan: READONLY_CHILD_INSTRUCTIONS,
            max_turns=(
                max(1, int(plan.budget_amount) or 1)
                if int(self.max_turns_cap) <= 0
                else max(1, min(int(self.max_turns_cap), int(plan.budget_amount) or 1))
            ),
            # 逐次占用：**每次**子模型派发前从同一份持久账里扣一次。额度不够就不发请求，
            # 这一跑以 `child-budget-exhausted` 结束（复验条件 1）。
            dispatch_guard=lambda: self.journal.charge_child_request(
                child_run_id, attempt_id=str(attempt_id)
            )["code"] if child_run_id else "child-attempt-not-found",
            prepare_next_turn=turn_hook,
            tool_policy=tool_policy,
        )
        events: list[Any] = []
        self._last_failure_code = ""
        # 资料只读一次：prompt 里那一份与报回父任务的版本必须是**同一份**，不能在完成时重读新修订
        # 给旧正文作证。
        self._last_materials = self.chosen_materials(plan)
        outcome = await harness.run(
            prompt=self._child_prompt(plan, request, self._last_materials),
            context=child_context,
            on_event=_collect(events),
            cancellation_token=(
                self.cancellation_token if cancellation_token is None else cancellation_token
            ),
        )
        self._last_answer = str(getattr(outcome, "output", "") or "")
        detail = getattr(outcome, "detail", None)
        self._last_failure_code = (
            str(detail.get("code") or "") if isinstance(detail, Mapping) else ""
        )
        # 派发闸门拒绝时的**机器码**从事件原样取：宿主的 `_finish` 只认下划线形状的码，
        # 带连字符的码会被折成 `agent_failed`，那就丢掉了「额度用尽」这个事实。
        for event in events:
            payload = getattr(event, "payload", None)
            kind = str(getattr(event, "type", "") or getattr(event, "kind", "") or "")
            if kind in {"request_budget", "dispatch_refused"} and isinstance(payload, Mapping):
                code = str(payload.get("code") or "")
                if code:
                    self._last_failure_code = code
                    break
        # 记账权威是**持久占用**（这次 attempt 派发前逐次记的账）：事件推断只是下限。
        # 注意读的是 **attempt** 的占用，不是 child 的累计 —— 后者会让第二次 attempt 的 usage
        # 把第一次的消耗也算进去（复验条件 3 要的就是逐次可对账）。
        attempt_usage = (
            (self.journal.get_child_attempt(str(attempt_id)) or {}).get("usage") or {}
        ) if attempt_id else {}
        durable = float((attempt_usage or {}).get("charged_requests") or 0.0)
        used = max(float(_count_model_requests(events)), durable)
        history: list[Any] = []
        messages_json: list[Any] = []
        try:
            from .agent_runtime.history import core_history_json

            messages_json = list(core_history_json(list(getattr(outcome, "messages", ()) or ())))
            history = messages_json
        except Exception:  # noqa: BLE001 - 历史只用于留存/审计，落不下来不影响终态
            history = []
            messages_json = []
        # RB01：最后一条消息（收尾正文）也要落归档；随后才把完整性置位。归档先、终态后，
        # 所以"终态说完整"一定意味着消息已经落盘。
        archive_head: dict[str, Any] = {}
        if archive is not None:
            if messages_json:
                archive.ingest(list(getattr(outcome, "messages", ()) or ()))
            archive_head = archive.finish()
        finalization.note_turn(
            self.journal.child_charged_requests(child_run_id) if child_run_id else 0.0
        )
        # RB03：收尾请求里模型仍要去探索（声明已经收成空集）→ 记证据，不因此多发一次请求。
        for name in _finalization_violations(messages_json, finalization.marker):
            finalization.note_violation(name)
        facts = self._completion_facts(
            outcome=outcome,
            history=messages_json,
            used=used,
            granted=granted,
            finalization=finalization,
            archive_head=archive_head,
        )
        return str(getattr(outcome, "status", "") or ""), used, history, facts

    def _completion_facts(
        self,
        *,
        outcome: Any,
        history: Sequence[Any],
        used: float,
        granted: float,
        finalization: "_FinalizationState",
        archive_head: Mapping[str, Any],
    ) -> dict[str, Any]:
        """完成度 / 停止原因 / 已读来源 / 缺项 —— 与执行终态**分开**的四个事实。

        规则（计划 §2.2/§2.3，写在代码里而不是只写在提示词里）：

        * 模型在自己还能探索的一轮里主动收尾 -> 没自报缺项就是 `complete`；
        * 收尾请求（最后一格）里交付的正文 -> 必须有机器可读的完成度声明；没声明不得读成
          `complete`，默认 `partial`；
        * Provider 故障/取消/期限各有自己的 `stop_reason`，额度用尽不等于服务商冷却；
        * `complete` 的自报还要过**结构校验**：无正文或无已读来源一律降级为 `partial` 并记原因 ——
          模型自报不是全文语义正确的证明，但没有结构就不是完整交付。
        """

        status = str(getattr(outcome, "status", "") or "")
        answer = str(getattr(outcome, "output", "") or "").strip()
        clean_answer = FINALIZATION_BLOCK_RE.sub("", answer).strip()
        code = str(self._last_failure_code or "")
        material_evidence, unreadable, withheld = self._material_evidence()
        checked = [*material_evidence, *_read_sources(history)]
        unverified: list[str] = [
            f"资料读不到：{name}" for name in unreadable
        ]
        downgrades: list[str] = []
        declared = _declared_completion(answer) if answer else ""
        if finalization.final_request_used:
            stop_reason = STOP_BUDGET_EXHAUSTED
            cited = _cites_read_evidence(answer, checked)
            if declared:
                completion = declared
                if declared == COMPLETION_COMPLETE and not cited:
                    downgrades.append("finalization_complete_without_cited_evidence")
            else:
                completion = (
                    COMPLETION_COMPLETE
                    if answer and cited
                    else COMPLETION_PARTIAL if answer
                    else COMPLETION_NONE
                )
                if answer:
                    downgrades.append("finalization_response_missing_declaration")
        elif status == "completed":
            stop_reason = STOP_COMPLETED
            completion = declared or (COMPLETION_COMPLETE if answer else COMPLETION_NONE)
        elif status == "suspended":
            stop_reason = STOP_AUTHOR_INTERACTION
            completion = COMPLETION_PARTIAL if answer else COMPLETION_NONE
        elif status in {"canceled", "cancelled"}:
            stop_reason = STOP_CHILD_CANCELLED
            completion = COMPLETION_PARTIAL if answer else COMPLETION_NONE
        elif code in BUDGET_REFUSAL_CODES:
            stop_reason = STOP_BUDGET_EXHAUSTED
            completion = COMPLETION_PARTIAL if answer else COMPLETION_NONE
        elif code == STOP_DEADLINE:
            stop_reason = STOP_DEADLINE
            completion = COMPLETION_NONE
        elif code.startswith("provider"):
            stop_reason = STOP_PROVIDER_FAILURE
            completion = COMPLETION_PARTIAL if answer else COMPLETION_NONE
        else:
            stop_reason = STOP_OPERATIONAL
            completion = COMPLETION_PARTIAL if answer else COMPLETION_NONE
        if completion == COMPLETION_COMPLETE:
            if not answer:
                completion = COMPLETION_NONE
                downgrades.append("complete_without_answer")
            elif not checked:
                # 结构校验：完整交付必须能指出"读到了什么"——没读到任何来源的"结论"不算完整。
                completion = COMPLETION_PARTIAL
                downgrades.append("complete_without_read_evidence")
            elif unreadable:
                # 请求里明确要读、却没读到的那一份：来源覆盖不能只靠"我检查完了"。
                # 缺项已经写进 `unverified`，完成度也要跟着降级（不得自称完整）。
                completion = COMPLETION_PARTIAL
                downgrades.append("requested_material_unreadable")
        if finalization.violations:
            unverified.extend(
                f"收尾请求里仍要调用的工具被拒：{name}" for name in finalization.violations
            )
        if finalization.final_request_used and completion != COMPLETION_COMPLETE:
            unverified.append("额度内最后一次请求已用于收尾；未覆盖的部分未核")
        if used < granted:
            unverified.append(f"额度未用完就停了（已发 {used:g}/{granted:g} 次请求）")
        if not answer:
            unverified.append("没有产出可交付的正文")
        return {
            "completion": completion,
            "stop_reason": stop_reason,
            "findings": clean_answer,
            "checked": checked,
            "unverified": unverified,
            "completion_downgrades": downgrades,
            # 范围按规则没提供的资料：这是判定事实，不是这一跑的缺项（作者能看到"为什么不给"）。
            "scope_withheld": withheld,
            "finalization": {
                "granted": float(granted),
                "charged": float(used),
                "final_request_used": bool(finalization.final_request_used),
                "tools_withheld": list(finalization.withheld_tools),
                "violations": list(finalization.violations),
            },
            "archive": {
                "head_sha256": str(archive_head.get("head_sha256") or ""),
                "entry_count": int(archive_head.get("entry_count") or 0),
                "complete": bool(archive_head.get("complete", False)),
                "incomplete_reason": str(archive_head.get("incomplete_reason") or ""),
                "head_revision": int(archive_head.get("head_revision") or 0),
                "committed_sequence": int(archive_head.get("committed_sequence") or 0),
            },
        }

    def _material_evidence(
        self,
    ) -> tuple[list[dict[str, Any]], list[str], list[dict[str, str]]]:
        """这一趟**真的送进 prompt** 的资料（读时绑定）：已读证据 + 缺项 + 按范围未提供的。

        只看 `self._last_materials`（`_run_child` 在发请求前只读一次的那一份），不看请求里抄的
        material_refs —— 请求里有的不等于读到了。

        「读不到」与「范围按规则没提供」分开（见 `agent_child_scope.material_reader`）：只有前者是
        这一跑的缺项；后者是范围事实（POV 人物不知道、投影不出来），把它算成缺项就会把一次完整的
        视角核查降级成 partial —— 那正是 SA05 的 POV 用例在小结里抓到的错。
        """

        evidence: list[dict[str, Any]] = []
        unreadable: list[str] = []
        withheld: list[dict[str, str]] = []
        explain = getattr(self.material_reader, "explain", None)
        for ref, material in getattr(self, "_last_materials", []) or []:
            item = material if isinstance(material, Mapping) else {}
            if not item or item.get("unavailable"):
                reason = ""
                if callable(explain):
                    try:
                        reason = str(explain(str(ref)) or "")
                    except Exception:  # noqa: BLE001 - 判不动按「读不到」处理（保守侧）
                        reason = ""
                if reason:
                    withheld.append({"ref": str(ref), "reason": reason})
                else:
                    unreadable.append(str(ref))
                continue
            evidence.append(
                {
                    "kind": "material",
                    "ref": str(ref),
                    "name": str(item.get("name") or ""),
                    "version": _material_version(item),
                }
            )
        return evidence, unreadable, withheld

    def _bounded_child_result(
        self, row: Mapping[str, Any], findings: str, sources: Sequence[str]
    ) -> dict[str, Any]:
        """结论正文有界：超过上限的部分进内容寻址的 durable artifact，行里只留预览与 ref。

        引用（ref/sha/字符数）与来源一起回给父任务：需要全文的人按 ref 分片读回，
        不必把整段结论塞进关系行、事件和公开 DTO。
        """

        body: dict[str, Any] = {"findings": str(findings or ""), "sources": list(sources)}
        if len(body["findings"]) <= CHILD_RESULT_INLINE_CHARS:
            body["truncated"] = False
            body["result_chars"] = len(body["findings"])
            return body
        stored = self.journal.put_tool_output(
            session_id=self.parent_context.session_id,
            content=body["findings"].encode("utf-8"),
            media_type="text/plain",
            source_call_id=str(row.get("call_id") or ""),
            source_tool_name=READONLY_DELEGATION_TOOL,
            turn_id=self.parent_context.turn_id,
        )
        digest = str(stored.get("artifact_id") or "").removeprefix("sha256:")
        body.update(
            {
                "findings": body["findings"][:CHILD_RESULT_INLINE_CHARS],
                "truncated": True,
                "result_ref": str(stored.get("artifact_id") or ""),
                "result_sha256": digest,
                "result_chars": int(stored.get("char_length") or len(findings)),
            }
        )
        return body

    def _attempt_checkpoint(
        self,
        row: Mapping[str, Any],
        plan: ChildPlan,
        version: Mapping[str, Any],
        findings: str,
        used: float,
        facts: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """attempt 的 checkpoint 引用：身份、实际读入版本、用量、产出长度与**归档 head**。

        RB01：checkpoint 绑定归档 head 与完整性状态 —— 恢复/审计拿它判断"已保存到哪一步"，
        不再看 48K 预览。它仍然不含父材料正文。
        """

        facts = facts or {}
        archive = facts.get("archive") if isinstance(facts.get("archive"), Mapping) else {}
        return {
            "schema_version": 2,
            "child_run_id": str(row.get("child_run_id") or ""),
            "run_id": str(row.get("run_id") or ""),
            "parent_turn_id": str(row.get("parent_turn_id") or ""),
            "spawn_identity": plan.spawn_identity,
            "material_refs": list(plan.material_refs),
            "material_versions": dict(version),
            "model_requests": float(used),
            "findings_chars": len(str(findings or "")),
            "completion": str(facts.get("completion") or ""),
            "stop_reason": str(facts.get("stop_reason") or ""),
            "finalization": dict(facts.get("finalization") or {}),
            "archive": dict(archive or {}),
        }

    def _child_prompt(
        self,
        plan: ChildPlan,
        request: ChildRequest,
        materials: Sequence[tuple[str, Mapping[str, Any]]] | None = None,
    ) -> str:
        return "\n".join(
            [
                "# 只读分析任务",
                request.instruction.strip(),
                "",
                "# 必要资料",
                _material_block(materials if materials is not None else self.chosen_materials(plan)),
            ]
        )

    def _bound_material_versions(self, refs: Sequence[str]) -> dict[str, str]:
        """读时绑定：用**送进 prompt 的那一份**算版本；没有读时快照（例如 _run_child 被替身
        换掉）才退回重读账本/仓库。"""

        bound = {str(ref): material for ref, material in getattr(self, "_last_materials", [])}
        if bound:
            return {ref: _material_version(bound.get(ref) or {}) for ref in refs}
        return self._material_versions(refs)

    def chosen_materials(self, plan: ChildPlan) -> list[tuple[str, Mapping[str, Any]]]:
        if self.material_reader is None:
            return []
        out: list[tuple[str, Mapping[str, Any]]] = []
        for ref in plan.material_refs:
            try:
                material = self.material_reader(ref)
            except Exception:  # noqa: BLE001 - 资料读不到时子任务应当明说缺什么
                material = None
            out.append((ref, dict(material or {"unavailable": True})))
        return out

    def _material_versions(self, refs: Sequence[str]) -> dict[str, str]:
        if self.material_reader is None:
            return {ref: "unknown" for ref in refs}
        versions: dict[str, str] = {}
        for ref in refs:
            try:
                material = self.material_reader(ref) or {}
            except Exception:  # noqa: BLE001
                material = {}
            versions[ref] = _material_version(material)
        return versions

    def _answer_text(self, plan: ChildPlan, request: ChildRequest, status: str) -> str:
        """子任务对父任务的回答就是它自己的收尾文本；没跑成时不编结论。

        RB03：**不**再拿“子任务没有产出结论。”这样的占位句充当交付 —— 没有正文就是没有正文，
        缺项和停止原因走 `unverified` / `stop_reason` 两个结构化字段，不冒充结论。
        """

        return str(getattr(self, "_last_answer", "") or "").strip()


@dataclasses.dataclass
class _FinalizationState:
    """收尾窗口的事实：获批多少、走到哪一次、收尾时被拒的探索。

    `granted` 只读一次（登记的划拨），`charged` 每轮从**持久账**重读 —— 不用进程内的计数
    推剩余额度，孤儿恢复/重启也就不会重获一次收尾。
    """

    granted: float = 0.0
    charged: float = 0.0
    final_request_used: bool = False
    withheld_tools: tuple[str, ...] = ()
    violations: list[str] = dataclasses.field(default_factory=list)
    #: 收尾请求发出**之前**已归档的消息数：它之后的消息就是收尾那一轮的回答。
    marker: int = -1
    _marked: bool = False

    def note_turn(self, charged: float) -> None:
        self.charged = float(charged)

    def mark_next_request_final(self, *, at: int | None = None) -> None:
        self.final_request_used = True
        self._marked = True
        if at is not None and self.marker < 0:
            self.marker = int(at)

    def note_withheld(self, names: Sequence[str]) -> None:
        self.withheld_tools = tuple(sorted(set(str(name) for name in names)))

    def note_violation(self, name: str) -> None:
        if name and name not in self.violations:
            self.violations.append(str(name))


@dataclasses.dataclass
class _ChildArchive:
    """子运行归档的写入器（RB01）：消息级、幂等、增量。

    为什么按**整段 transcript** 而不是“只给增量”收：调用方拿到的 `new_messages` 是这一跑
    累计的增量（同一批消息会在下一轮再出现一次），而 entry id 由（下标 + 内容 hash）派生，
    重复 ingest 只会是同一批 entry、不会重复写。这样就不会出现“少存一跳”的窗口。
    """

    journal: Any
    child_run_id: str
    attempt_id: str
    worker_id: str
    lease_token: str
    ingested: int = 0
    _sources: dict[str, dict[str, Any]] = dataclasses.field(default_factory=dict)
    _head: dict[str, Any] = dataclasses.field(default_factory=dict)

    def ingest(self, messages: Sequence[Any]) -> dict[str, Any]:
        if not messages:
            return {}
        entries = _child_entries(messages)
        if not entries:
            return {}
        self._head = self.journal.append_child_transcript_entries(
            self.child_run_id,
            attempt_id=self.attempt_id,
            worker_id=self.worker_id,
            lease_token=self.lease_token,
            entries=entries,
        )
        self.ingested = max(self.ingested, len(entries))
        self._collect_sources(entries)
        return self._head

    def finish(self, *, incomplete_reason: str = "") -> dict[str, Any]:
        """定完整性：没失败就是完整（消息已经逐条落盘）。"""

        self._head = self.journal.append_child_transcript_entries(
            self.child_run_id,
            attempt_id=self.attempt_id,
            worker_id=self.worker_id,
            lease_token=self.lease_token,
            entries=[],
            complete=not incomplete_reason,
            incomplete_reason=str(incomplete_reason or ""),
        )
        return dict(self._head)

    def read_sources(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._sources.values())

    def _collect_sources(self, entries: Sequence[Mapping[str, Any]]) -> None:
        for entry in entries:
            message = entry.get("message")
            if not isinstance(message, Mapping):
                continue
            role = str(message.get("role") or "")
            if role == "toolResult":
                name = str(message.get("tool_name") or "")
                tool_call_id = str(message.get("tool_call_id") or "")
                details = message.get("details") if isinstance(message.get("details"), Mapping) else {}
                bounded = details.get("bounded_output") if isinstance(details, Mapping) else None
                if not isinstance(bounded, Mapping):
                    bounded = {}
                self._sources[tool_call_id or f"{name}#{len(self._sources)}"] = {
                    "kind": "tool_result",
                    "tool": name,
                    "call_id": tool_call_id,
                    "value": entry.get("entry_id"),
                    "is_error": bool(message.get("is_error")),
                    **({
                        "artifact_ref": str(bounded.get("artifact_id") or ""),
                        "original_chars": int(bounded.get("original_chars") or 0),
                        "omitted_chars": int(bounded.get("omitted_chars") or 0),
                    } if bounded else {}),
                }


class _CompletionOutcome(tuple):
    """微小的四元组别名（只读名字，不改行为）。"""


def _child_entries(messages: Sequence[Any]) -> list[dict[str, Any]]:
    """把中立消息摊成归档入口：entry id = `childmsg:<下标>:<内容 hash 前 20>`。

    下标 + 内容 hash 两个都要：光靠 hash 会把同一段正文在两轮里的位置抹平，光靠下标则不能
    幂等（重放时同一位置换了内容也不会被发现）。
    """

    from .agent_core.types import message_to_json

    entries: list[dict[str, Any]] = []
    for index, message in enumerate(messages):
        payload = dict(message) if isinstance(message, Mapping) else message_to_json(message)
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        digest = __import__("hashlib").sha256(encoded).hexdigest()
        entries.append(
            {
                "entry_id": f"childmsg:{index}:{digest[:20]}",
                "source_locator": f"child_transcript[{index}]",
                "role": str(payload.get("role") or ""),
                "tool_call_id": payload.get("tool_call_id"),
                "message": payload,
            }
        )
    return entries


def _budget_state(
    row: Mapping[str, Any],
    plan: ChildPlan,
    used: float,
    facts: Mapping[str, Any],
    *,
    charged: float | None = None,
) -> dict[str, Any]:
    """四个分开的额度事实：requested / granted / charged / remaining。

    `granted` 取**实际批准**的那一笔（准入时同一事务里判的策略 cap 与根预算交集），
    不是请求值：申请 8、批准 4 时这两个数必须同时可读，不能把 8 粉饰成获批值。
    """

    requested = float(row.get("budget_requested") or 0.0) or float(plan.budget_amount or 0.0)
    granted = float(row.get("budget_reserved") or 0.0) or float(plan.budget_amount or 0.0)
    # charged 是**孩子的持久占用**（含失联 attempt 已经真实发出去的那些），不是这一次 attempt 的
    # 用量：`used`（逐 attempt）只用于 usage_json 的逐次对账，不能拿它当"这个孩子花了多少"。
    # `row` 是领 attempt 时读的那一份快照，可能早于本轮的逐次占用，所以调用方给的持久值优先。
    durable = (
        float(charged)
        if charged is not None
        else max(float(row.get("budget_used") or 0.0), float(used or 0.0))
    )
    finalization = facts.get("finalization") if isinstance(facts.get("finalization"), Mapping) else {}
    return {
        "requested": requested,
        "granted": granted,
        "charged": charged,
        "remaining": max(0.0, granted - charged),
        "unit": str(plan.budget_unit or "model_requests"),
        "limited_by_cap": bool(requested > granted + 1e-9),
        "finalization_used": bool((finalization or {}).get("final_request_used")),
    }


def _read_sources(history: Sequence[Any]) -> list[dict[str, Any]]:
    """从孩子自己的 transcript 抽“实际读了什么”（工具名 + 调用 id + 引用/区间）。

    这是**已读证据**，不是请求清单的拷贝：没执行过的工具不会出现在这里。
    """

    reads: list[dict[str, Any]] = []
    for message in history:
        if not isinstance(message, Mapping) or str(message.get("role") or "") != "toolResult":
            continue
        details = message.get("details") if isinstance(message.get("details"), Mapping) else {}
        bounded = details.get("bounded_output") if isinstance(details, Mapping) else None
        record: dict[str, Any] = {
            "kind": "tool_result",
            "tool": str(message.get("tool_name") or ""),
            "call_id": str(message.get("tool_call_id") or ""),
            "is_error": bool(message.get("is_error")),
        }
        if isinstance(bounded, Mapping):
            record.update(
                {
                    "artifact_ref": str(bounded.get("artifact_id") or ""),
                    "original_chars": int(bounded.get("original_chars") or 0),
                    "omitted_chars": int(bounded.get("omitted_chars") or 0),
                }
            )
        reads.append(record)
    return reads


def _finalization_violations(messages: Sequence[Any], marker: int) -> list[str]:
    """收尾那一轮里模型还想调的探索工具名（宿主已把它们从声明里撤下）。

    `marker` 是收尾请求发出前的消息数（<0 表示这一跑没有收尾请求）：它之后的消息属于收尾轮，
    其中的 toolCall 就是"被明确拒绝的探索"的证据。
    """

    if marker < 0:
        return []
    names: list[str] = []
    for message in list(messages)[marker:]:
        if not isinstance(message, Mapping) or str(message.get("role") or "") != "assistant":
            continue
        for block in message.get("content") or ():
            if isinstance(block, Mapping) and str(block.get("type") or "") == "toolCall":
                name = str(block.get("name") or "")
                if name and name not in names:
                    names.append(name)
    return names


def _cites_read_evidence(answer: str, checked: Sequence[Mapping[str, Any]]) -> bool:
    """收尾正文里是否**指名**了至少一条已读来源（宿主可机械校验的那部分）。

    它是“随口正文”与“带来源的结论”之间的可判定边界：身份证号（引用 ref / 修订号 / artifact
    引用 / 实际执行过的工具名）至少出现一个。判定不了文学推论对不对，也不伪称能判。
    """

    text = str(answer or "")
    if not text or not checked:
        return False
    for item in checked:
        candidates = (
            item.get("ref"),
            item.get("version") if str(item.get("version") or "") not in {"", "unknown"} else None,
            item.get("artifact_ref"),
            item.get("tool"),
        )
        for candidate in candidates:
            value = str(candidate or "").strip()
            if value and value in text:
                return True
    return False


def _declared_completion(answer: str) -> str:
    """取模型在收尾交付块里自报的完成度；没声明 / 非法一律返回空串。

    只做**结构**校验：枚举合法、字段在。不做语义判定（那不在宿主的能力范围内，也不该冒充）。
    """

    match = FINALIZATION_BLOCK_RE.search(answer or "")
    if match is None:
        return ""
    value = str(match.group("completion") or "")
    return value if value in COMPLETIONS else ""


def _finalization_message(
    *, granted: float, charged: float, read_sources: Sequence[Mapping[str, Any]]
) -> Any:
    """收尾请求的上下文：真实剩余次数 + 已读来源 + 要求交付的结构。

    这是**提示**，执行侧的收紧在 `tool_policy`（声明集收成空集）—— 两者不是互为替代。
    """

    from .agent_core.types import SystemMessage

    sources = "; ".join(
        f"{item.get('tool') or '工具'}({item.get('call_id') or '?'})"
        + (f" -> {item.get('artifact_ref')}" if item.get("artifact_ref") else "")
        for item in read_sources
    ) or "（这一趟还没有成功读到任何来源）"
    remaining = max(0.0, float(granted) - float(charged))
    body = "\n".join(
        [
            FINALIZATION_HEADER,
            (
                f"你获批的模型请求次数共 {float(granted):g} 次，已经用掉 {float(charged):g} 次，"
                f"这是最后一次（剩余 {remaining:g} 次）。这一次之后不会再有任何请求。"
            ),
            "现在必须交付：有来源的结论 + 未核部分（缺项）+ 停止原因。不要再探索：",
            "本次请求没有可用的探索工具，调用任何工具都会被服务端拒绝。",
            f"已读来源：{sources}",
            (
                "最后请在正文末尾给出机器可读的交付块（宿主只校验结构与来源证据，不代替独立验收）："
                '{"completion": "complete|partial|none", "unverified": ["未核的条目", ...]}'
            ),
            "只有确实覆盖了任务才写 complete；有部分结论写 partial 并列缺项；拿不到可信结论写 none。",
        ]
    )
    return SystemMessage(content=body)


def _deadline_passed(row: Mapping[str, Any]) -> bool:
    """绝对期限到了没有：没有期限就是没过；解不开的时间按「已过期」保守处理。"""

    raw = str(row.get("deadline_at") or "").strip()
    if not raw:
        return False
    try:
        deadline = datetime.fromisoformat(raw)
    except ValueError:
        return True
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    return deadline <= datetime.now(timezone.utc)


def _collect(events: list[Any]) -> Any:
    async def sink(event: Any) -> None:
        events.append(event)

    return sink


def _count_model_requests(events: Sequence[Any]) -> float:
    ids = set()
    for event in events:
        payload = getattr(event, "payload", None)
        kind = str(getattr(event, "type", "") or getattr(event, "kind", "") or "")
        if isinstance(payload, Mapping) and kind in {"context_dispatched", "request_budget"}:
            request_id = str(payload.get("model_request_id") or "")
            if request_id:
                ids.add(request_id)
    return float(len(ids))


def _material_version(material: Mapping[str, Any]) -> str:
    """资料版本号：宿主实体用 `revision_id`，文档类用 `revision`/`version`；都没有就写 unknown。"""

    for key in ("revision_id", "revision", "version", "source_stamp"):
        value = material.get(key)
        if value:
            return str(value)
    return "unknown"


def _material_block(materials: Sequence[tuple[str, Mapping[str, Any]]]) -> str:
    if not materials:
        return "（没有额外资料：只按任务说明作答，缺资料就说明缺什么。）"
    lines: list[str] = []
    for ref, material in materials:
        if not material or material.get("unavailable"):
            lines.append(f"- {ref}: 读不到（请在结论里说明这一项缺失）")
            continue
        name = str(material.get("name") or ref)
        revision = _material_version(material)
        body = str(material.get("text") or material.get("summary") or "").strip()
        lines.append(f"- {ref}（{name}，版本 {revision}）：{body}")
    return "\n".join(lines)


def _payload_from_row(row: Mapping[str, Any]) -> Mapping[str, Any]:
    """以**持久状态**为首要事实重建结果：有没有正文都不改变终态。

    正文是「带来源的部分材料」，不是执行回执，也不是可采用的完成结论 —— 所以失败/取消/未知
    即使带着非空 findings 也仍然是失败/取消/未知（原来的规则是「findings 非空就当成功」）。
    状态不合法或载荷损坏一律回失败，不给「默认成功」留位置。

    RB03：完成度/停止原因/缺项/额度四元组与终态一起回放。旧记录没有这些字段时，`completion`
    如实给 `unknown`，**不**拿旧成功补一个 `complete`。
    """

    status = str(row.get("status") or "")
    result = row.get("result")
    findings = ""
    sources: list[Any] = []
    if isinstance(result, Mapping):
        findings = str(result.get("findings") or "")
        raw_sources = result.get("sources")
        if isinstance(raw_sources, (list, tuple)):
            sources = list(raw_sources)
    source = dict(row.get("result_source") or {})
    version = dict(row.get("result_version") or {})
    extra = {
        key: result.get(key)
        for key in (
            "truncated", "result_ref", "result_sha256", "result_chars",
            "completion", "stop_reason", "checked", "unverified",
            "completion_downgrades", "finalization", "archive",
        )
        if isinstance(result, Mapping) and result.get(key) is not None
    }
    if "completion" not in extra:
        # 旧记录：给它补一个完成度就是编造事实。`unknown` 是它能被读成的最强的那个值。
        extra["completion"] = COMPLETION_UNKNOWN
    if "stop_reason" not in extra:
        extra["stop_reason"] = (
            STOP_BUDGET_EXHAUSTED
            if str(row.get("error_code") or "") in BUDGET_REFUSAL_CODES | {"usage_limit_exceeded"}
            else STOP_OPERATIONAL
        )
    stored_budget = result.get("budget_state") if isinstance(result, Mapping) else None
    charged = float(row.get("budget_used") or 0.0)
    requested = float(row.get("budget_requested") or 0.0)
    granted = float(row.get("budget_reserved") or 0.0) or requested
    if isinstance(stored_budget, Mapping):
        budget = {**dict(stored_budget)}
        budget["charged"] = float(budget.get("charged") or charged)
    else:
        budget = {
            "requested": requested,
            "granted": granted,
            "charged": charged,
            "remaining": max(0.0, granted - charged),
            "unit": str(row.get("budget_unit") or "model_requests"),
            "limited_by_cap": requested > granted + 1e-9,
            "finalization_used": False,
        }
    extra["budget"] = budget
    if status == "succeeded":
        return {
            "status": "succeeded",
            "findings": findings,
            "sources": sources,
            "source": source,
            "version": version,
            "duplicate": True,
            **extra,
        }
    if status in {"failed", "cancelled", "outcome_unknown"}:
        payload: dict[str, Any] = {
            "status": status,
            "code": str(row.get("error_code") or f"child_run_{status}"),
            "findings": findings,
            "sources": sources,
            "source": source,
            "version": version,
            "duplicate": True,
            **extra,
        }
        if findings:
            # 部分正文可以带回来（它是有来源的材料），但这一点不影响终态。
            payload["partial"] = True
        return payload
    return {
        "status": "failed",
        "code": "child_run_status_invalid",
        "reason": f"子任务行的状态不是合法终态：{status or '（空）'}",
        "findings": findings,
        "sources": sources,
        "source": source,
        "version": version,
        "duplicate": True,
    }


def _plan_from_row(row: Mapping[str, Any]) -> ChildPlan:
    """从账本行重建执行计划：一个**别的进程**也要只靠这条记录就能把孩子跑起来。"""

    dependency_tools = {
        str(key): str(value) for key, value in dict(row.get("dependency_tools") or {}).items()
    }
    tools = tuple(sorted({*(str(item) for item in (row.get("tools") or ())), *dependency_tools}))
    reserved = float(row.get("budget_reserved") or 0.0)
    schema = dict(row.get("result_schema") or {})
    authorization = ChildAuthorization(
        profile=str(row.get("profile") or ""),
        tools=tools,
        workspace_ref=str(row.get("project_id") or ""),
        result_schema=schema,
        budget_unit=BudgetUnit(str(row.get("budget_unit") or BudgetUnit.MODEL_REQUESTS.value)),
        budget_amount=reserved,
        budget_cap=reserved,
        max_depth=1,
    )
    return ChildPlan(
        spawn_identity=str(row.get("spawn_identity") or ""),
        profile=str(row.get("profile") or ""),
        tools=tools,
        material_refs=tuple(str(item) for item in (row.get("material_refs") or ())),
        budget_unit=str(row.get("budget_unit") or BudgetUnit.MODEL_REQUESTS.value),
        budget_amount=reserved,
        max_depth=1,
        authorization=authorization,
        dropped_tools=tuple(str(item) for item in (row.get("dropped_tools") or ())),
        dependency_tools=dependency_tools,
    )


def _request_from_row(row: Mapping[str, Any]) -> ChildRequest:
    return ChildRequest(
        instruction=str(row.get("instruction") or ""),
        material_refs=tuple(str(item) for item in (row.get("material_refs") or ())),
        requested_tools=tuple(str(item) for item in (row.get("tools") or ())),
        budget_amount=float(row.get("budget_reserved") or 0.0),
    )


def _as_request(raw: Mapping[str, Any]) -> ChildRequest:
    """把模型/作者给的参数翻成请求对象。

    额度：显式的 `0` 就是 0（要在准入被拒），**不能**用 `or 4.0` 把它补成"没填"——
    那会让 N=0 悄悄获得一次免费派发（RB03 的 RED 证据抓到的正是这一条）。缺参数（None/空串）
    才落到默认值。
    """

    raw_budget = raw.get("budget")
    if raw_budget is None or (isinstance(raw_budget, str) and not raw_budget.strip()):
        budget = 4.0
    else:
        budget = float(raw_budget)
    return ChildRequest(
        instruction=str(raw.get("instruction") or "").strip(),
        material_refs=tuple(str(item) for item in (raw.get("material_refs") or ())),
        requested_tools=tuple(str(item) for item in (raw.get("tools") or ())),
        budget_amount=budget,
        viewer_entity_id=str(raw.get("viewer_entity_id") or ""),
        story_position_id=str(raw.get("story_position_id") or ""),
    )


def _is_cancelled(context: AgentToolContext) -> bool:
    checker = getattr(context, "is_cancelled", None)
    return bool(checker()) if callable(checker) else False


def _derive_child_token(token: Any) -> Any:
    """派生子令牌：父取消连带取消子，子取消不碰父（包内 `CancellationToken.child` 的语义）。

    拿不到派生能力（替身令牌/没有令牌）时原样用父令牌：取消仍然有效，只是会更粗。
    """

    if token is None:
        return None
    derive = getattr(token, "child", None)
    if callable(derive):
        try:
            return derive("child-run")
        except Exception:  # noqa: BLE001 - 派生失败不阻断执行，退回父令牌
            return token
    return token


class _ChildCancelSignal:
    """孩子执行用的取消信号：`cancelled` 每次读都**同步查一次账本**。

    包的循环在每个动作（＝每个模型请求）之前读一次 `signal.cancelled`，所以这里的读法决定了
    「取消落地到下一次派发」是不是原子的：轮询任务有 20 ms 窗口，而同步读没有。取消的权威在
    账本上（单孩子取消、父取消、跨进程取消都推进 `cancel_version`），令牌是执行器内部的来源。
    """

    __slots__ = ("_journal", "_child_run_id", "_baseline", "_token")

    def __init__(self, *, journal: Any, child_run_id: str, baseline: int, token: Any) -> None:
        self._journal = journal
        self._child_run_id = str(child_run_id or "")
        self._baseline = int(baseline)
        self._token = token

    def _cancelled_by_ledger(self) -> bool:
        if not self._child_run_id:
            return False
        try:
            row = self._journal.get_child_run(self._child_run_id) or {}
        except Exception:  # noqa: BLE001 - 账本读不到时不擅自取消（保住「不确定≠取消」）
            return False
        if str(row.get("status") or "") == "cancelled":
            return True
        return int(row.get("cancel_version") or 0) != self._baseline

    @property
    def cancelled(self) -> bool:
        if bool(getattr(self._token, "cancelled", False)):
            return True
        return self._cancelled_by_ledger()

    @property
    def reason(self) -> str:
        reason = str(getattr(self._token, "reason", "") or "")
        return reason or ("child cancelled" if self._cancelled_by_ledger() else "")

    def cancel(self, reason: str | None = None) -> bool:
        self._baseline = -1  # 本地取消也走同一条「已取消」读法
        canceller = getattr(self._token, "cancel", None)
        if callable(canceller):
            return bool(canceller(reason))
        return True


def _watch_parent_cancel(context: AgentToolContext, token: Any) -> Any:
    if token is None or not hasattr(token, "cancel"):
        return None

    async def watch() -> None:
        while not _is_cancelled(context):
            await asyncio.sleep(0.02)
        token.cancel("parent cancelled")

    return asyncio.create_task(watch())


def _resolve_stream_fn(stream_fn: Any) -> Any:
    return stream_fn


__all__ = [
    "CHILD_RESULT_INLINE_CHARS",
    "CHILD_STATUS_TERMINAL",
    "READONLY_CHILD_INSTRUCTIONS",
    "ReadonlyChildRunner",
]
