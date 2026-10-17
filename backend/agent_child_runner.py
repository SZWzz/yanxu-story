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
from typing import Any, Callable, Mapping, Sequence

from .agent_child_policy import (
    READONLY_DELEGATION_TOOL,
    ChildPlan,
    ChildRequest,
    DEFAULT_CHILD_POLICY,
    authorization_payload,
    plan_child_delegation,
)
from .agent_core.cancellation import CancellationToken
from yanxu_harness.tasks import BudgetUnit, ChildAuthorization
from .agent_runtime.runner import CoreHarness
from .agent_tools import AgentToolContext, AgentToolRegistry

READONLY_CHILD_INSTRUCTIONS = (
    "你是一个只读分析子任务，只回答被问到的那一件事。"
    "只读资料、只报告结论与来源，不得写入任何资料、不得改变权限、不得执行命令。"
    "资料不足时明确说明缺什么，不要猜测。"
)

CHILD_STATUS_TERMINAL = frozenset({"succeeded", "failed", "cancelled", "outcome_unknown"})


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
    material_reader: Callable[[str], Mapping[str, Any] | None] | None = None
    #: 父任务对某个引用有没有读权限（宿主自己的判定）。给了它就按逐条校验算范围。
    scope_validator: Callable[[str], bool] | None = None
    cancellation_token: Any = None
    max_turns_cap: int = 4
    #: 只有 `execute` 需要它；`start`（登记 + 挂起）不需要模型面，所以服务里那一跑的委派入口
    #: 可以只带登记能力（见 `AgentService._child_delegator_for_run`）。
    #: 发起这次委派的那一笔调用与它所在的模型动作批次。包内的 spawn 身份要求这两个都在
    #: （「同一段文字出现在另一个动作里就是另一个孩子」），所以缺了它们宁可拒绝也不猜。
    call_id: str = ""
    model_action_id: str = ""
    #: 最近一次子运行的收尾文本（`_run_child` 写入，`_answer_text` 读）。
    _last_answer: str = ""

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
            parent_visible_tools=self.visible_tool_names,
            parent_scope=self._parent_scope(request),
            parent_remaining=self.parent_remaining_budget,
            already_reserved=self.journal.reserved_child_budget(self.parent_context.turn_id),
            existing_children=len(self.journal.list_child_runs(self.parent_context.turn_id)),
            parent_task_id=self.parent_context.turn_id,
            model_action_id=model_action_id,
            call_id=call_id,
            namespace=self.parent_context.project_id,
            session_id=self.parent_context.session_id,
        )
        if outcome.plan is None:
            return {"status": "refused", "code": outcome.refused_code, "reason": outcome.reason}

        plan = outcome.plan
        row, created = self.journal.register_child_run(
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
            tools=plan.tools,
            dropped_tools=plan.dropped_tools,
            result_schema=dict(plan.authorization.result_schema),
            budget_unit=plan.budget_unit,
            budget_reserved=plan.budget_amount,
        )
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

    async def execute(self, child_run_id: str) -> Mapping[str, Any]:
        """领一条**已登记**的孩子并在自己的执行槽里跑完它，然后把结果写进账本。

        「领」是账本上的 CAS（`planned` → `running`）：两个 worker 抢同一条孩子时只有一个能进；
        已经终态的行直接读回结果，不重跑。父任务的取消令牌会传进来，父取消时孩子停并把预留还回去。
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

        try:
            self.journal.update_child_run(
                child_run_id, status="running", expected_statuses=("planned",)
            )
        except Exception as exc:  # noqa: BLE001 - 另一个 worker 已经领走了它
            current = self.journal.get_child_run(child_run_id) or {}
            return {
                "status": "claimed-elsewhere",
                "code": "child-run-already-claimed",
                "reason": f"{type(exc).__name__}: {exc}",
                "child_status": str(current.get("status") or ""),
            }

        plan = _plan_from_row(row)
        request = _request_from_row(row)
        if _is_cancelled(self.parent_context):
            cancelled = self.journal.update_child_run(
                child_run_id,
                status="cancelled",
                error_code="parent_cancelled",
                expected_statuses=("running",),
            )
            return _payload_from_row(cancelled)

        watcher = _watch_parent_cancel(self.parent_context, self.cancellation_token)
        try:
            child_outcome, used = await self._run_child(plan, request)
        except asyncio.CancelledError:
            self.journal.update_child_run(
                child_run_id, status="cancelled", error_code="cancelled", release_budget=True
            )
            raise
        finally:
            if watcher is not None:
                watcher.cancel()

        if _is_cancelled(self.parent_context):
            self.journal.update_child_run(
                child_run_id,
                status="cancelled",
                budget_used=used,
                error_code="parent_cancelled",
            )
            return {"status": "cancelled", "code": "parent_cancelled", "source": {"child_run_id": child_run_id}}

        status = "succeeded" if child_outcome == "completed" else "failed"
        source = {
            "child_run_id": child_run_id,
            "parent_turn_id": self.parent_context.turn_id,
            "spawn_identity": plan.spawn_identity,
        }
        version = self._material_versions(plan.material_refs)
        findings = self._answer_text(plan, request, child_outcome)
        payload = {
            "status": "succeeded" if status == "succeeded" else "failed",
            "findings": findings,
            "sources": list(plan.material_refs),
            "source": source,
            "version": version,
            "authorization": authorization_payload(plan),
            "budget": {"reserved": plan.budget_amount, "used": used, "unit": plan.budget_unit},
        }
        self.journal.update_child_run(
            child_run_id,
            status=status,
            budget_used=used,
            result={"findings": findings, "sources": list(plan.material_refs)},
            result_source=source,
            result_version=version,
            error_code="" if status == "succeeded" else "child_run_failed",
            release_budget=status != "succeeded",
        )
        return payload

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

    async def _run_child(self, plan: ChildPlan, request: ChildRequest) -> tuple[str, float]:
        tools = {definition.name: definition for definition in self.registry.definitions()}
        child_registry = AgentToolRegistry(
            [tools[name] for name in plan.tools if name in tools]
        )
        child_context = dataclasses.replace(
            self.parent_context,
            available_tool_names=frozenset(plan.tools),
            tool_call_id=None,
            child_delegator=None,
        )
        harness = CoreHarness(
            child_registry,
            stream_fn=_resolve_stream_fn(self.stream_fn),
            model=self.model,
            instructions_for=lambda _context, _plan: READONLY_CHILD_INSTRUCTIONS,
            max_turns=max(1, min(self.max_turns_cap, int(plan.budget_amount) or 1)),
        )
        events: list[Any] = []
        outcome = await harness.run(
            prompt=self._child_prompt(plan, request),
            context=child_context,
            on_event=_collect(events),
            cancellation_token=self.cancellation_token,
        )
        self._last_answer = str(getattr(outcome, "output", "") or "")
        used = _count_model_requests(events)
        return str(getattr(outcome, "status", "") or ""), used

    def _child_prompt(self, plan: ChildPlan, request: ChildRequest) -> str:
        return "\n".join(
            [
                "# 只读分析任务",
                request.instruction.strip(),
                "",
                "# 必要资料",
                _material_block(self.chosen_materials(plan)),
            ]
        )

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
        """子任务对父任务的回答就是它自己的收尾文本；没跑成时不编结论。"""

        answer = getattr(self, "_last_answer", "")
        if answer.strip():
            return answer.strip()
        return "" if status == "completed" else "子任务没有产出结论。"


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
    result = row.get("result") or {}
    if isinstance(result, Mapping) and result.get("findings"):
        return {
            "status": "succeeded",
            "findings": str(result.get("findings") or ""),
            "sources": list(result.get("sources") or []),
            "source": dict(row.get("result_source") or {}),
            "version": dict(row.get("result_version") or {}),
            "duplicate": True,
        }
    return {
        "status": str(row.get("status") or ""),
        "code": str(row.get("error_code") or "child_run_not_settled"),
        "source": dict(row.get("result_source") or {}),
        "duplicate": True,
    }


def _plan_from_row(row: Mapping[str, Any]) -> ChildPlan:
    """从账本行重建执行计划：一个**别的进程**也要只靠这条记录就能把孩子跑起来。"""

    tools = tuple(str(item) for item in (row.get("tools") or ()))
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
    )


def _request_from_row(row: Mapping[str, Any]) -> ChildRequest:
    return ChildRequest(
        instruction=str(row.get("instruction") or ""),
        material_refs=tuple(str(item) for item in (row.get("material_refs") or ())),
        requested_tools=tuple(str(item) for item in (row.get("tools") or ())),
        budget_amount=float(row.get("budget_reserved") or 0.0),
    )


def _as_request(raw: Mapping[str, Any]) -> ChildRequest:
    return ChildRequest(
        instruction=str(raw.get("instruction") or "").strip(),
        material_refs=tuple(str(item) for item in (raw.get("material_refs") or ())),
        requested_tools=tuple(str(item) for item in (raw.get("tools") or ())),
        budget_amount=float(raw.get("budget") or 4.0),
    )


def _is_cancelled(context: AgentToolContext) -> bool:
    checker = getattr(context, "is_cancelled", None)
    return bool(checker()) if callable(checker) else False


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


__all__ = ["CHILD_STATUS_TERMINAL", "READONLY_CHILD_INSTRUCTIONS", "ReadonlyChildRunner"]
