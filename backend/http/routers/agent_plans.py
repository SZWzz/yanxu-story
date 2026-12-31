"""H50-10：作者计划控制 API（`/api/projects/{project_id}/agent/plans`，`api_router` 已带 `/api`）。

设计要点：

* **认证沿用现有入口**：本路由挂在 `api_router` 下，继承 `require_auth`；不新造身份。
* **principal 服务端生成**：本地单作者应用里，认证会话对应项目的作者，所以 principal 由
  `project_id` 派生，**不读**请求体里的任何 principal/授权字段。
* **能力默认关闭**：`config.storage.agent_plans_enabled` 为真才提供服务；否则 409
  `plan_capability_disabled`（不是空列表、不是 200）。
* **冲突用机器码**：`PlanRefused`/`PlanControlConflict`/`ValueError` 分别映射到稳定 code + 可读
  message，不返回 HTTP 200 空成功。
* 每个请求自己开关一次控制库连接（`with AgentControlStore(...)`），不做进程级缓存。

尚未接：候选生成走会话（模型产候选）——本路由只接收**已结构化**的候选定义；前端组件见 H50-13。
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from ..dependencies import require_auth  # noqa: F401  (挂在 api_router 时由上层注入)
from ...agent_contracts import AgentPlanStepInteractionRequest
from ...agent_control_store import AgentControlStore, ControlStoreDisabled
from ...agent_budget_projection import plan_acceptances, plan_budget_summary
from ...agent_plan_projection import plan_steps_projection
from ...agent_plan_service import AgentPlanService, PlanActor, PlanCapabilityDisabled, PlanControlConflict
from ...agent_plan_draft import PlanDraftError
from ...agent_plan_capability import (
    PlanCapability,
    describe_plan_capability,
    plan_capability_config_enabled,
)
from ...bootstrap.runtime import current_runtime
from ...provider_contracts import ProviderUnavailable
from .agent import get_story_agent_service, get_story_store
from yanxu_harness.plans.bindings import ExecutionEnvelope, VersionedRef
from yanxu_harness.plans.types import (
    AcceptanceCriterion,
    PlanDefinition,
    PlanRefused,
    StepDefinition,
)

# `api_router` 本身已带 `/api` 前缀：这里只挂项目内的相对路径。
plan_routes = APIRouter(prefix="/projects/{project_id}/agent/plans", tags=["agent-plans"])


# -- 辅助 ---------------------------------------------------------------------------


def _project_id(value: str) -> str:
    return str(value or "").strip() or current_runtime().project_id


def _enabled() -> bool:
    return plan_capability_config_enabled(current_runtime().config.get("storage") or {})


def _capability(project_id: str) -> PlanCapability:
    """统一能力事实：配置 + 项目控制库预检（不建表、不迁移）。"""

    storage = current_runtime().config.get("storage") or {}
    if not plan_capability_config_enabled(storage):
        return describe_plan_capability(storage, project_id=project_id, agent_db_path=None)
    from ...story_state import StoryStateError

    try:
        story = get_story_store(project_id)
    except StoryStateError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "project_not_found", "message": str(exc)},
        ) from exc
    return describe_plan_capability(
        storage, project_id=project_id, agent_db_path=getattr(story, "agent_db_path", None)
    )


def _control(project_id: str, *, enable_project: bool = False) -> AgentControlStore:
    capability = _capability(project_id)
    # “缺库/缺 schema”在**显式开启后**可以由宿主第一次使用时初始化（下面 ensure_agent_database）；
    # 只有“部署未开启”和“schema 版本读不懂”是自动修不了的，直接拒绝。
    if not capability.available and capability.reason not in {
        "database_missing",
        "schema_missing",
        "project_not_enabled",
    }:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "plan_capability_disabled",
                "reason": capability.reason,
                "message": "计划控制能力不可用：" + (capability.detail or capability.reason),
            },
        )
    from ...story_state import StoryStateError

    try:
        story = get_story_store(project_id)
    except StoryStateError as exc:
        # 不存在的项目是 404，不是 500：控制面不能因为"项目没有"泄漏栈。
        raise HTTPException(
            status_code=404,
            detail={"code": "project_not_found", "message": str(exc)},
        ) from exc
    # 控制面就住在项目的 agent.sqlite3 里：第一次使用前先让宿主把库初始化好
    # （与 Agent 会话同一份文件，不另建 control.db）。
    from ...agent_database import ensure_agent_database

    ensure_agent_database(story)
    control = AgentControlStore(story, enable_orchestration=True, enable_typed_budgets=True)
    if enable_project:
        # 作者的显式写入（创建/审阅/批准/控制/执行/拟稿）就是项目级 opt-in；
        # 只读能力查询永远不写这个开关。
        try:
            control.set_host_flag(AgentControlStore.HOST_PLAN_ENABLED_KEY, "1")
        except Exception:  # noqa: BLE001 - 写入能力已由 require_orchestration 判定
            pass
    return control


def _service(control: AgentControlStore, project_id: str) -> AgentPlanService:
    return AgentPlanService(control, actor=PlanActor(principal=f"author:{project_id}", project_id=project_id))


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        # 路由自己抛的 4xx 不要再被折成 422。
        return exc
    if isinstance(exc, PlanCapabilityDisabled) or isinstance(exc, ControlStoreDisabled):
        return HTTPException(
            status_code=409,
            detail={"code": "plan_capability_disabled", "message": str(exc)},
        )
    if isinstance(exc, PlanControlConflict):
        return HTTPException(
            status_code=409, detail={"code": "plan_control_conflict", "message": str(exc)}
        )
    if isinstance(exc, PlanRefused):
        return HTTPException(
            status_code=getattr(exc, "reason_code", "") == "unknown_plan" and 404 or 409,
            detail={"code": getattr(exc, "reason_code", "plan_refused"), "message": str(exc)},
        )
    return HTTPException(status_code=422, detail={"code": "invalid_plan_request", "message": str(exc)})


def _versioned_ref(payload: Any, fallback_ref: str) -> VersionedRef:
    if isinstance(payload, dict):
        ref = str(payload.get("ref") or fallback_ref)
        version = str(payload.get("version") or "1")
        return VersionedRef(ref, version)
    return VersionedRef(fallback_ref, "1")


def _definition(project_id: str, data: dict) -> PlanDefinition:
    """把浏览器可编辑字段解析成受限的 PlanDefinition（没有任意代码/路径/凭据）。"""

    steps_payload = data.get("steps")
    if not isinstance(steps_payload, list) or not steps_payload:
        raise ValueError("a plan candidate needs at least one step")
    steps = []
    for index, item in enumerate(steps_payload, start=1):
        if not isinstance(item, dict):
            raise ValueError("each step must be an object")
        raw_criteria = [c for c in (item.get("acceptance") or ()) if isinstance(c, dict)]
        if not raw_criteria:
            # 验收预设由**服务端**给：界面不提交任意 verifier，更不能自己发明一个。
            raw_criteria = [
                {
                    "criterion_id": "candidate_present",
                    "verifier_id": "plan.candidate_present",
                    "verifier_version": "1",
                }
            ]
        criteria = []
        for criterion in raw_criteria:
            verifier_id = str(criterion.get("verifier_id") or "plan.candidate_present")
            if verifier_id not in {"plan.candidate_present", "plan.candidate_min_chars"}:
                raise ValueError(f"unsupported verifier {verifier_id!r}")
            config = criterion.get("config") or {}
            if verifier_id == "plan.candidate_min_chars":
                minimum = config.get("min_chars") if isinstance(config, dict) else None
                if not isinstance(minimum, int) or isinstance(minimum, bool) or not 1 <= minimum <= 10000:
                    raise ValueError("plan.candidate_min_chars requires config.min_chars in 1..10000")
            criteria.append(
                AcceptanceCriterion(
                    criterion_id=str(criterion.get("criterion_id") or "candidate_present"),
                    verifier_id=verifier_id,
                    verifier_version=str(criterion.get("verifier_version") or "1"),
                    # 判据的 config 是作者声明的一部分（例如 min_chars）；丢掉它会让
                    # verifier 退回默认阈值，看起来“已验收”但条件根本没执行。
                    config=dict(config) if isinstance(config, dict) else {},
                )
            )
        steps.append(
            StepDefinition(
                step_id=str(item.get("step_id") or f"step-{index}"),
                title=str(item.get("title") or ""),
                instruction=str(item.get("instruction") or ""),
                acceptance_criteria=tuple(criteria),
                depends_on=tuple(str(dep) for dep in item.get("depends_on") or ()),
            )
        )
    envelope = data.get("execution_envelope") or {}
    return PlanDefinition(
        namespace=project_id,
        session_id=str(data.get("session_id") or ""),
        plan_id=str(data.get("plan_id") or f"plan-{uuid.uuid4().hex}"),
        revision=int(data.get("revision") or 1),
        title=str(data.get("title") or ""),
        goal=str(data.get("goal") or ""),
        steps=tuple(steps),
        execution_envelope=ExecutionEnvelope(
            profile_ref=_versioned_ref(envelope.get("profile_ref"), "profile:default"),
            workspace_ref=_versioned_ref(envelope.get("workspace_ref"), f"workspace:{project_id}"),
            policy_ref=_versioned_ref(envelope.get("policy_ref"), "policy:author"),
            deployment_ref=_versioned_ref(envelope.get("deployment_ref"), "deployment:local"),
            budget_ref=_versioned_ref(envelope.get("budget_ref"), "budget:step"),
        ),
        created_at=float(data.get("created_at") or 0.0),
        supersedes_revision=(
            int(data["supersedes_revision"]) if data.get("supersedes_revision") is not None else None
        ),
        replan_reason=str(data.get("replan_reason") or ""),
    )


async def _server_envelope(project_id: str) -> dict[str, Any]:
    """执行边界由服务端盖章：浏览器只提交自然语言与受限候选字段。"""

    envelope = await get_story_agent_service().build_plan_execution_envelope(project_id)
    return {
        "profile_ref": {"ref": envelope.profile_ref.ref, "version": envelope.profile_ref.version},
        "workspace_ref": {
            "ref": envelope.workspace_ref.ref,
            "version": envelope.workspace_ref.version,
        },
        "policy_ref": {"ref": envelope.policy_ref.ref, "version": envelope.policy_ref.version},
        "deployment_ref": {
            "ref": envelope.deployment_ref.ref,
            "version": envelope.deployment_ref.version,
        },
        "budget_ref": {"ref": envelope.budget_ref.ref, "version": envelope.budget_ref.version},
    }


# -- 路由 ---------------------------------------------------------------------------


@plan_routes.get("/capability")
async def read_plan_capability(project_id: str) -> dict[str, Any]:
    """能力事实：关闭/缺库/schema 读不懂都是 200 + `available=false` + 具体原因。

    这个端点不建表、不迁移：前端只靠它决定“显示执行入口”还是“显示具体原因”。
    """

    resolved = _project_id(project_id)
    return {"capability": _capability(resolved).to_dto()}


@plan_routes.get("")
async def list_plans(
    project_id: str,
    session_id: str | None = None,
    limit: int = 20,
    before: float | None = None,
) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved)
    try:
        service = _service(control, resolved)
        rows = await service.list_for_session(
            session_id or "", limit=max(1, min(int(limit), 100)), before=before
        ) if session_id else []
        return {"plans": rows, "next_before": (rows[-1]["updated_at"] if len(rows) >= limit else None)}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.post("/draft")
async def draft_plan_candidate(project_id: str, data: dict) -> dict[str, Any]:
    """HUP-08/AC17：模型只拟候选（受根预算），不落计划；作者审阅后才提交。"""

    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    control.close()
    session_id = str(data.get("session_id") or "")
    service = get_story_agent_service()
    if not session_id or not service.has_session(resolved, session_id):
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": "拟计划必须属于一个存在的会话"},
        )
    try:
        candidate = await service.draft_plan(
            resolved,
            session_id,
            str(data.get("goal") or ""),
            title=str(data.get("title") or ""),
            max_steps=max(1, min(int(data.get("max_steps") or 8), 32)),
        )
        return {"candidate": candidate}
    except PlanDraftError as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    except ProviderUnavailable as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "provider_unavailable", "message": str(exc)},
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": "拟计划必须属于一个存在的会话"},
        ) from exc


@plan_routes.post("/enable")
async def enable_plan_capability(project_id: str) -> dict[str, Any]:
    """作者显式开启：只做一次 preflight + 控制 schema 初始化，不批准也不执行任何计划。

    读能力（GET capability）永远不迁移；只有这一次显式动作会建表。
    """

    resolved = _project_id(project_id)
    capability = _capability(resolved)
    if not capability.config_enabled:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "plan_capability_disabled",
                "reason": capability.reason,
                "message": "这个部署没有开启执行计划能力（storage.agent_plans_enabled）",
            },
        )
    if capability.reason not in {"schema_missing", "database_missing", "project_not_enabled", ""}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "plan_capability_disabled",
                "reason": capability.reason,
                "message": "执行计划能力不可用：" + (capability.detail or capability.reason),
            },
        )
    control = _control(resolved)
    try:
        control.set_host_flag(AgentControlStore.HOST_PLAN_ENABLED_KEY, "1")
    finally:
        control.close()
    return {"capability": _capability(resolved).to_dto()}


@plan_routes.post("")
async def create_plan_candidate(project_id: str, data: dict) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        session_id = str(data.get("session_id") or "")
        if not session_id or not get_story_agent_service().has_session(resolved, session_id):
            raise HTTPException(
                status_code=404,
                detail={"code": "session_not_found", "message": "计划必须属于一个存在的会话"},
            )
        payload = dict(data)
        if not payload.get("execution_envelope"):
            payload["execution_envelope"] = await _server_envelope(resolved)
        service = _service(control, resolved)
        snapshot = await service.create_candidate(
            _definition(resolved, payload),
            request_id=str(data.get("request_id") or ""),
            submit_for_review=bool(data.get("submit_for_review")),
        )
        return {"plan": service.to_dto(snapshot)}
    except Exception as exc:  # noqa: BLE001 - 统一映射成稳定码
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.get("/{plan_id}")
async def read_plan(project_id: str, plan_id: str) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved)
    try:
        service = _service(control, resolved)
        return {"plan": service.to_dto(await service.read(plan_id))}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.get("/{plan_id}/steps")
async def read_plan_steps(project_id: str, plan_id: str) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved)
    try:
        return {"steps": await plan_steps_projection(control._store, resolved, plan_id)}
    finally:
        control.close()


@plan_routes.get("/{plan_id}/events")
async def read_plan_events(project_id: str, plan_id: str, limit: int = 100) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved)
    try:
        service = _service(control, resolved)
        events = await service.read_events(plan_id, limit=max(1, min(int(limit), 200)))
        return {
            "events": [
                {
                    "event_id": event.event_id,
                    "control_version": event.control_version,
                    "type": event.event_type,
                    "created_at": event.created_at,
                }
                for event in events
            ]
        }
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.get("/{plan_id}/budget")
async def read_plan_budget(project_id: str, plan_id: str) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved)
    try:
        return await plan_budget_summary(control._store, resolved, plan_id)
    finally:
        control.close()


@plan_routes.get("/{plan_id}/acceptances")
async def read_plan_acceptances(project_id: str, plan_id: str) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved)
    try:
        return {"acceptances": await plan_acceptances(control._store, resolved, plan_id)}
    finally:
        control.close()


@plan_routes.post("/{plan_id}/review")
async def request_plan_review(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        service = _service(control, resolved)
        snapshot = await service.request_review(
            plan_id,
            expected_control_version=int(data.get("expected_control_version")),
            request_id=str(data.get("request_id") or ""),
        )
        return {"plan": service.to_dto(snapshot)}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


def _status_of(snapshot: Any) -> str:
    return str(getattr(getattr(snapshot, "record", None), "status", "") or "").rsplit(".", 1)[-1].lower()


async def _decide(project_id: str, plan_id: str, data: dict, decision: str) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        service = _service(control, resolved)
        draft = await service.read(plan_id)
        snapshot = await service.decide_approval(
            plan_id,
            decision=decision,
            decision_id=str(data.get("decision_id") or ""),
            expected_control_version=int(data.get("expected_control_version")),
            request_id=str(data.get("request_id") or ""),
            draft=draft,
            approval_policy_version=str(data.get("approval_policy_version") or "1"),
            expires_at_ms=(
                int(data["expires_at_ms"]) if data.get("expires_at_ms") is not None else None
            ),
            reason=str(data.get("reason") or ""),
        )
        # 实测：对 `paused` 计划发 approve，存储层会返回记录但状态不变（200 伪成功）。
        # 这里显式判后置条件，避免"批了但没批"。
        if decision == "approved" and _status_of(snapshot) != "approved":
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "plan_not_approvable",
                    "message": f"计划当前状态 {_status_of(snapshot)} 不能批准",
                },
            )
        return {"plan": service.to_dto(snapshot)}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.post("/{plan_id}/approve")
async def approve_plan(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    # 批准只改控制事实；唤醒由作者的同一次动作显式调用 `execute`（界面在批准后立即调用），
    # 这样"批了什么"与"开始执行"各自有可核对的回执，也不会让只读轮询意外触发执行。
    return await _decide(project_id, plan_id, data, "approved")


@plan_routes.post("/{plan_id}/execute")
async def execute_plan(project_id: str, plan_id: str) -> dict[str, Any]:
    """显式唤醒（恢复/重试/批准后调度失败时用）；重复调用只保留一个驱动。"""

    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        await _service(control, resolved).require_executable(plan_id)
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()
    scheduled = get_story_agent_service().start_plan_execution(resolved, plan_id)
    return {"plan_id": plan_id, "scheduled": bool(scheduled)}


@plan_routes.post("/{plan_id}/revision")
async def publish_plan_revision(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    """受限编辑后的新版本：服务端分配 revision，旧批准自动失效（必须重审）。"""

    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        service = _service(control, resolved)
        current = await service.read(plan_id)
        payload = dict(data)
        payload["plan_id"] = plan_id
        payload["session_id"] = current.record.session_id
        payload["revision"] = current.record.current_revision + 1
        payload["supersedes_revision"] = current.record.current_revision
        payload["replan_reason"] = str(data.get("reason") or "author_edit")
        if not payload.get("execution_envelope"):
            payload["execution_envelope"] = await _server_envelope(resolved)
        definition = _definition(resolved, payload)
        snapshot = await service.publish_revision(
            definition,
            expected_control_version=int(data.get("expected_control_version")),
            request_id=str(data.get("request_id") or ""),
        )
        return {"plan": service.to_dto(snapshot)}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.post("/{plan_id}/steps/{step_id}/interaction")
async def resolve_plan_step_interaction(
    project_id: str, plan_id: str, step_id: str, data: dict
) -> dict[str, Any]:
    """AC20：作者对挂起步骤里的具体工具调用做批准/拒绝，随后唤醒计划驱动恢复。"""

    resolved = _project_id(project_id)
    try:
        request = AgentPlanStepInteractionRequest.model_validate(data)
    except ValidationError as exc:
        raise _error(ValueError("请提供明确的审批决定和对应的工具调用。")) from exc
    try:
        result = await get_story_agent_service().resolve_plan_step_interaction(
            resolved,
            plan_id,
            step_id,
            approved=request.approved,
            interaction_id=request.interaction_id or None,
            tool_call_id=request.tool_call_id or None,
            reason=request.reason,
        )
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    return result


@plan_routes.post("/{plan_id}/steps/{step_id}/retry")
async def retry_plan_step(project_id: str, plan_id: str, step_id: str, data: dict) -> dict[str, Any]:
    """只对最新、确定 rejected 的绑定开放；新 Task 保留谱系（累计预算不刷新）。"""

    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        service = _service(control, resolved)
        claim = await service.retry_rejected_step(
            plan_id,
            step_id,
            retries_binding_id=str(data.get("retries_binding_id") or ""),
            expected_control_version=int(data.get("expected_control_version")),
            request_id=str(data.get("request_id") or ""),
            holder=str(data.get("holder") or "author"),
        )
        # retry 准入新 binding 后要真的跑：与 approve→execute 一样把唤醒显式接上，
        # 否则界面只看到“已重试”而计划永远不动。
        scheduled = False
        try:
            scheduled = bool(get_story_agent_service().start_plan_execution(resolved, plan_id))
        except Exception:  # noqa: BLE001 - 调度失败不撤销已提交的重试事实
            scheduled = False
        return {
            "plan_id": plan_id,
            "step_id": step_id,
            "binding_id": str(getattr(claim, "binding_id", "")),
            "scheduled": scheduled,
        }
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.post("/{plan_id}/steps/{step_id}/reject")
async def reject_plan_step(project_id: str, plan_id: str, step_id: str, data: dict) -> dict[str, Any]:
    """作者拒绝一个已完成步骤的候选；binding 变为 rejected 后重试入口才出现。"""

    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        service = _service(control, resolved)
        snapshot = await service.reject_step(
            plan_id,
            step_id,
            expected_control_version=int(data.get("expected_control_version")),
            request_id=str(data.get("request_id") or ""),
            reason=str(data.get("reason") or ""),
        )
        return {"plan": service.to_dto(snapshot)}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.post("/{plan_id}/reject")
async def reject_plan(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    return await _decide(project_id, plan_id, data, "rejected")


@plan_routes.post("/{plan_id}/revoke")
async def revoke_plan_approval(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        service = _service(control, resolved)
        snapshot = await service.revoke_approval(
            plan_id,
            str(data.get("decision_id") or ""),
            reason=str(data.get("reason") or ""),
            expected_control_version=int(data.get("expected_control_version")),
            request_id=str(data.get("request_id") or ""),
        )
        try:
            get_story_agent_service().cancel_plan_execution(resolved, plan_id)
        except Exception:  # noqa: BLE001 - 调度不可用不影响撤销批准事实
            pass
        return {"plan": service.to_dto(snapshot)}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


async def _control_action(project_id: str, plan_id: str, data: dict, action: str) -> dict[str, Any]:
    resolved = _project_id(project_id)
    control = _control(resolved, enable_project=True)
    try:
        service = _service(control, resolved)
        version = int(data.get("expected_control_version"))
        request_id = str(data.get("request_id") or "")
        if action == "pause":
            snapshot = await service.pause(
                plan_id, reason=str(data.get("reason") or ""), expected_control_version=version, request_id=request_id
            )
        elif action == "resume":
            snapshot = await service.resume(plan_id, expected_control_version=version, request_id=request_id)
        elif action == "cancel":
            snapshot = await service.cancel(
                plan_id, reason=str(data.get("reason") or ""), expected_control_version=version, request_id=request_id
            )
            # 取消意图落库后先触发在途执行取消，再唤醒收敛驱动；它只会在静止条件满足时 finalize。
            try:
                host_service = get_story_agent_service()
                host_service.cancel_plan_execution(resolved, plan_id)
                host_service.start_plan_execution(resolved, plan_id)
            except Exception:  # noqa: BLE001 - 调度不可用不影响取消事实
                pass
        else:
            snapshot = await service.request_replan(
                plan_id, reason=str(data.get("reason") or ""), expected_control_version=version, request_id=request_id
            )
        return {"plan": service.to_dto(snapshot)}
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    finally:
        control.close()


@plan_routes.post("/{plan_id}/pause")
async def pause_plan(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    return await _control_action(project_id, plan_id, data, "pause")


@plan_routes.post("/{plan_id}/resume")
async def resume_plan(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    return await _control_action(project_id, plan_id, data, "resume")


@plan_routes.post("/{plan_id}/cancel")
async def cancel_plan(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    return await _control_action(project_id, plan_id, data, "cancel")


@plan_routes.post("/{plan_id}/replan")
async def replan_plan(project_id: str, plan_id: str, data: dict) -> dict[str, Any]:
    return await _control_action(project_id, plan_id, data, "replan")
