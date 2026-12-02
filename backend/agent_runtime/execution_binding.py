"""H50-06（第一片）：可信 resolver + 派发前漂移/撤权闸门。

方案 §3.4/§3.3 的要求：descriptor 由**真实装配**产生；resolver 只读；guard 在**每一次**
模型/工具真实派发前复查部署、范围与撤权；已有 receipt 的读取/结算仍可进行。

实现选择（与 ADR 一致）：不自己发明协议，直接用发行物 `yanxu_harness.plans.bindings` 的
公开类型 —— `ExecutionDeploymentDescriptor`、`ResolvedExecutionBinding`、
`ExecutionBindingGuardResult`、`ExecutionDispatchBoundary`，以及宿主的
`policy_for_context` / `policy_fingerprint`。

这一片接的是宿主已有的 `CoreHarness(dispatch_guard=...)` 同步闸门（模型派发前 + retry 前
都会调用），返回 `"代码: 人话"` 或空串。选它的理由：它已经是**唯一**的派发入口，且拒绝时
`runner` 会发 `request_budget/dispatch_refused`（`dispatch_attempted=False`）并落失败终态，
不会碰 Provider。

尚未接的部分（H50-06 剩余）：把 `ResolvedExecutionBinding` 与 execution Task 原子持久绑定
（`claim_plan_step_with_execution_binding`）、工具派发前的同一条 guard、以及"撤权后仍可读取/
结算旧 receipt"的跨进程用例。本模块不假装这些已经完成。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Sequence

from yanxu_harness.plans.bindings import (
    ExecutionBindingGuardResult,
    ExecutionBindingRefused,
    ExecutionBindingRequest,
    ExecutionDeploymentDescriptor,
    ExecutionDispatchBoundary,
    ResolvedExecutionBinding,
    VersionedRef,
)

from ..agent_tool_provenance import policy_fingerprint, policy_for_context
from ..agent_tools import AgentToolContext, AgentToolRegistry

def refusing_dispatch_hook(guard: Callable[[], str]) -> Callable[[], None]:
    """把返回拒绝码的闸门包成**会抛**的 `before_model_dispatch` 钩子。

    包里的循环只是 `await _maybe(hook())`，返回值会被丢掉；所以拒绝必须靠异常，
    否则闸门说的话没人听。
    """

    def _hook() -> None:
        code = guard()
        if code:
            raise ExecutionBindingRefused(code, f"dispatch refused before the model call: {code}")

    return _hook


__all__ = [
    "DeploymentFacts",
    "HostExecutionBindingGuard",
    "HostExecutionBindingResolver",
    "live_deployment_facts",
    "make_dispatch_guard",
    "refusing_dispatch_hook",
    "describe_deployment",
]


def _digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class DeploymentFacts:
    """一次派发前**现算**的宿主事实；只包含可公开身份，不含凭据与绝对路径。"""

    tool_names: tuple[str, ...]
    authorization_mode: str
    policy_fingerprint: str
    workspace_identity: str
    workspace_version: str

    def tool_visibility_fingerprint(self) -> str:
        return _digest(list(self.tool_names))

    def profile_fingerprint(self) -> str:
        return _digest({"authorization_mode": self.authorization_mode, "tools": len(self.tool_names)})


def live_deployment_facts(
    registry: AgentToolRegistry,
    context: AgentToolContext,
    *,
    workspace_identity: str = "",
    workspace_version: str = "",
) -> DeploymentFacts:
    """按**当前**上下文重算部署事实（撤权/换项目/换范围都会改变它）。"""

    visible = registry.visible_definitions(context)
    return DeploymentFacts(
        tool_names=tuple(sorted(definition.name for definition in visible)),
        authorization_mode=str(getattr(context, "authorization_mode", "") or ""),
        policy_fingerprint=policy_fingerprint(policy_for_context(context)),
        workspace_identity=str(workspace_identity or getattr(context, "project_id", "") or ""),
        workspace_version=str(workspace_version or ""),
    )


def describe_deployment(
    facts: DeploymentFacts,
    *,
    deployment_fingerprint: str,
    budget_fingerprint: str,
    capabilities: Sequence[str] = (),
) -> ExecutionDeploymentDescriptor:
    """把宿主事实摊成包的 descriptor（决定性：同一事实得到同一描述）。"""

    if not deployment_fingerprint:
        raise ExecutionBindingRefused("deployment_unknown", "no frozen deployment was assembled")
    return ExecutionDeploymentDescriptor(
        profile_fingerprint=facts.profile_fingerprint(),
        tool_visibility_fingerprint=facts.tool_visibility_fingerprint(),
        policy_fingerprint=facts.policy_fingerprint,
        deployment_fingerprint=deployment_fingerprint,
        budget_fingerprint=budget_fingerprint or _digest({"budget": "unset"}),
        workspace_identity=facts.workspace_identity or "project:unknown",
        workspace_version=facts.workspace_version or "0",
        capabilities=tuple(capabilities),
    )


class HostExecutionBindingResolver:
    """只读 resolver：把一次批准的引用解析成不可变的实际部署描述。

    漂移判据：request 里写的引用版本必须与**现在**读到的实际部署一致，否则拒绝 ——
    不能靠"恢复时按当前配置回填旧身份"。
    """

    def __init__(
        self,
        facts_for: Callable[[], DeploymentFacts],
        *,
        deployment_fingerprint: str,
        budget_fingerprint: str = "",
        profile_version: str = "1",
        resolver_ref: VersionedRef = VersionedRef("host:execution-binding", "1"),
        capabilities: Sequence[str] = (),
    ) -> None:
        self._facts_for = facts_for
        self._deployment_fingerprint = deployment_fingerprint
        self._budget_fingerprint = budget_fingerprint
        self._profile_version = str(profile_version)
        self._resolver_ref = resolver_ref
        self._capabilities = tuple(capabilities)

    async def resolve(self, request: ExecutionBindingRequest) -> ResolvedExecutionBinding:
        if not isinstance(request, ExecutionBindingRequest):
            raise ExecutionBindingRefused("invalid_request", "resolver got an unsupported request object")
        actual = describe_deployment(
            self._facts_for(),
            deployment_fingerprint=self._deployment_fingerprint,
            budget_fingerprint=self._budget_fingerprint,
            capabilities=self._capabilities,
        )
        references = request.references
        # 批准时冻结的部署指纹必须等于**现在**这批工具/技能贡献的指纹：
        # 只看 profile/workspace 版本会让"批准后换了工具集"仍能派发（HUP-04 的实测缺口）。
        approved_deployment = str(getattr(references.deployment_ref, "version", "") or "")
        if (
            approved_deployment
            and self._deployment_fingerprint
            and approved_deployment != self._deployment_fingerprint
        ):
            raise ExecutionBindingRefused(
                "deployment_drift",
                "the approved deployment fingerprint does not match the running deployment",
            )
        # 批准时写进 envelope 的是**版本**（profile/workspace 各自的修订号），
        # 不是运行期才可算的指纹：所以这里比版本，不比摘要。
        expected = {
            "profile_ref": self._profile_version,
            "workspace_ref": actual.workspace_version,
        }
        got = {
            "profile_ref": str(getattr(references.profile_ref, "version", "")),
            "workspace_ref": str(getattr(references.workspace_ref, "version", "")),
        }
        drift = sorted(key for key in expected if expected[key] and got[key] and expected[key] != got[key])
        if drift:
            raise ExecutionBindingRefused(
                "reference_drift", "approved references no longer match the running deployment: " + ",".join(drift)
            )
        return ResolvedExecutionBinding(request=request, resolver_ref=self._resolver_ref, actual=actual)


class HostExecutionBindingGuard:
    """派发前复查：实际部署是否仍等于绑定时冻结的那一份，以及是否已被撤权。"""

    def __init__(
        self,
        facts_for: Callable[[], DeploymentFacts],
        *,
        deployment_fingerprint: str,
        budget_fingerprint: str = "",
        authorized: Callable[[], bool] | None = None,
        capabilities: Sequence[str] = (),
    ) -> None:
        self._facts_for = facts_for
        self._deployment_fingerprint = deployment_fingerprint
        self._budget_fingerprint = budget_fingerprint
        self._authorized = authorized
        self._capabilities = tuple(capabilities)

    def _actual(self) -> ExecutionDeploymentDescriptor:
        return describe_deployment(
            self._facts_for(),
            deployment_fingerprint=self._deployment_fingerprint,
            budget_fingerprint=self._budget_fingerprint,
            capabilities=self._capabilities,
        )

    def check_sync(self, binding: ResolvedExecutionBinding) -> str:
        """同步闸门：返回 `""` 或 `代码: 人话`（CoreHarness 的 dispatch_guard 契约）。"""

        if self._authorized is not None:
            try:
                still = bool(self._authorized())
            except Exception as exc:  # noqa: BLE001 - 查不到授权时按撤权处理（fail closed）
                return f"authorization_unavailable: 授权状态查询失败（{type(exc).__name__}）"
            if not still:
                return "authorization_revoked: 这一跑的授权已被撤销，不再派发"
        try:
            actual = self._actual()
        except ExecutionBindingRefused as refusal:
            return f"{refusal.reason_code}: {refusal.detail}"
        if actual != binding.actual:
            return "deployment_drift: 运行中的部署与批准时冻结的那一份不一致"
        return ""

    async def check(
        self,
        binding: ResolvedExecutionBinding,
        actual: ExecutionDeploymentDescriptor,
        *,
        boundary: ExecutionDispatchBoundary,
    ) -> ExecutionBindingGuardResult:
        if boundary not in (ExecutionDispatchBoundary.MODEL_DISPATCH, ExecutionDispatchBoundary.TOOL_DISPATCH):
            raise ExecutionBindingRefused("invalid_boundary", "unsupported dispatch boundary")
        refusal = self.check_sync(binding)
        if refusal:
            code, _, detail = refusal.partition(":")
            return ExecutionBindingGuardResult(allowed=False, reason_code=code.strip(), detail=detail.strip())
        return ExecutionBindingGuardResult(allowed=True)


def make_dispatch_guard(
    binding: ResolvedExecutionBinding,
    *,
    facts_for: Callable[[], DeploymentFacts],
    deployment_fingerprint: str,
    budget_fingerprint: str = "",
    authorized: Callable[[], bool] | None = None,
    deployed_open: Callable[[], bool] | None = None,
) -> Callable[[], str]:
    """给 `CoreHarness(dispatch_guard=...)` 用的同步闸门。

    `deployed_open` 是**生命周期**判据：指纹不变不代表部署还活着。实测：`aclose()` 之后
    只比指纹的闸门仍然返回"放行"，于是已撤销部署的旧绑定还能派发（AC20 的缺口）。
    """

    def _check() -> str:
        if deployed_open is not None and not deployed_open():
            return "deployment_closed"
        return guard.check_sync(binding)

    guard = HostExecutionBindingGuard(
        facts_for,
        deployment_fingerprint=deployment_fingerprint,
        budget_fingerprint=budget_fingerprint,
        authorized=authorized,
    )
    return _check
