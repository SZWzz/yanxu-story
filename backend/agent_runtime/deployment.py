"""H50-05（第一片）：把宿主现有的工具/技能贡献冻结成**一个**部署身份。

方案 §3.4 要求部署来自真实装配，而不是让模型挑 import 路径或凭据：

* 贡献是数据：宿主工具用 `harness_definition_for` 投影成包的 `ToolDefinition`，
  validator/preview/effects 仍由宿主网关持有（这里不重建第二套）；
* 冻结走包的公开 API：`plan_extensions(...)` → `open_extensions(plan)` → `deployment.open()`，
  fingerprint 由包计算（`sha256:` 前缀），宿主不自己发明摘要算法；
* 生命周期按包的状态机：`READY → CLOSED`，`aclose()` 幂等；没有 `owned/borrowed`
  区分的资源（MCP manager）留给 H50-06 接，本模块不假装已经管了它们。

这一片**不是** H50-05 的完整交付：扩展 manifest、MCP 绑定工厂、skills 的
`SkillContribution` 冻结、撤权/关闭旧引用都还没接。它交付的是可被 H50-06 引用的
稳定部署身份，以及"同贡献同摘要、变一处变摘要"的机器证明。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from yanxu_harness.extensions import (
    CloseReport,
    ExtensionDeployment,
    ExtensionState,
    open_extensions,
    plan_extensions,
)

from ..agent_tools import AgentToolContext, AgentToolRegistry
from .harness_gateway import harness_definition_for

__all__ = ["FrozenDeployment", "build_frozen_deployment"]


@dataclass(frozen=True)
class FrozenDeployment:
    """一次真实装配的结果；只放可公开的稳定身份，不放凭据与绝对路径。

    两个身份来源必须分开看（0.5.0a1 的公开语义）：

    * `fingerprint` 是**包的部署指纹**，由贡献（工具/技能/扩展）算出 —— 实测同一批
      贡献换 `namespace`/`authorization_scope`/`config_revision` 时它**不变**；
    * `plan_namespace` 来自扩展绑定（`ExtensionBinding`）。宿主本地工具不算扩展，
      所以只有本地贡献时它是空的，接入 MCP/扩展绑定之后才有值；
    * 宿主自己的 `host_namespace`/`host_authorization_scope`/`host_config_revision`
      是输入事实，`identity` 把它们和指纹拼成一行稳定身份（H50-06 的漂移判据）。
    """

    fingerprint: str
    host_namespace: str
    host_authorization_scope: str
    host_config_revision: str
    plan_namespace: str
    tools: tuple[str, ...]
    _deployment: ExtensionDeployment

    @property
    def identity(self) -> str:
        return deployment_identity(self.to_record())

    @property
    def state(self) -> ExtensionState:
        return self._deployment.state

    @property
    def registry(self) -> Any:
        return self._deployment.registry

    def to_record(self) -> dict[str, Any]:
        """给 Plan binding / 诊断用的公开描述（不含任何 secret 或机器路径）。"""

        return {
            "fingerprint": self.fingerprint,
            "host_namespace": self.host_namespace,
            "host_authorization_scope": self.host_authorization_scope,
            "host_config_revision": self.host_config_revision,
            "plan_namespace": self.plan_namespace,
            "tools": list(self.tools),
            "state": self.state.value,
        }

    async def aclose(self) -> CloseReport:
        return await self._deployment.aclose()


async def build_frozen_deployment(
    registry: AgentToolRegistry,
    context: AgentToolContext,
    *,
    namespace: str,
    authorization_scope: str = "",
    config_revision: str = "",
    extra_definitions: Sequence[Any] = (),
) -> FrozenDeployment:
    """冻结当前可见工具集合。

    可见性用**当前上下文**判定（与运行期同一判据），因此撤权/换项目之后冻结出的
    工具集合不同 → 摘要不同 —— 这正是 H50-06 要用的"漂移检测"输入。
    """

    definitions = [harness_definition_for(definition) for definition in registry.visible_definitions(context)]
    definitions.extend(extra_definitions)
    plan = plan_extensions(
        manifests=(),
        factories={},
        bindings=(),
        local_tools=tuple(definitions),
        host_skills=(),
    )
    # 同名工具出现两次就不是"多一个能力"，而是两套语义：plan_extensions 会拒绝；
    # 这里再兜一条，避免以后换实现时静默合并。
    names = [definition.name for definition in definitions]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError(f"frozen deployment has duplicate tool names: {duplicates}")

    deployment = open_extensions(plan)
    await deployment.open()
    return FrozenDeployment(
        fingerprint=deployment.fingerprint,
        host_namespace=namespace,
        host_authorization_scope=authorization_scope,
        host_config_revision=config_revision,
        plan_namespace=deployment.namespace,
        tools=tuple(sorted(deployment.registry.names())),
        _deployment=deployment,
    )


def deployment_identity(record: Mapping[str, Any]) -> str:
    """稳定身份串：同一部署在任何进程里都得到同一行（用于日志/证据对照）。"""

    tools = ",".join(str(name) for name in record.get("tools") or ())
    return "|".join(
        (
            str(record.get("fingerprint") or ""),
            str(record.get("host_namespace") or ""),
            str(record.get("host_authorization_scope") or ""),
            str(record.get("host_config_revision") or ""),
            str(record.get("plan_namespace") or ""),
            tools,
        )
    )
