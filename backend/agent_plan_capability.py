"""HUP-03：执行计划能力的唯一描述与拒绝语义。

为什么单独一格：`agent_plans_enabled` 之前只在路由里当布尔用，前端与执行桥各写一套判断时，
“关闭”“库不在”“schema 版本读不懂”会退化成同一个 500 或空列表。这里把能力说成一份带原因的
只读事实，路由、执行桥与 UI 都引用同一份，未知就明确 unknown，不填成可用。

能力是**两层**的：

1. 配置层：`config.storage.agent_plans_enabled` 允许这个部署提供 Plan 能力（默认关闭）；
2. 数据层：项目自己的 `agent.sqlite3` 必须有可读的控制 schema，且版本在包支持范围内。

任何一层不满足 → `available=False` 且 `reason` 可读。真正的开启入口（项目设置）与候选生成在
HUP-08 接线；本模块只负责“现在能不能用、为什么不能”。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from yanxu_harness.tasks.inbox import SUPPORTED_CONTROL_SCHEMA_VERSIONS

__all__ = [
    "PlanCapability",
    "describe_plan_capability",
    "plan_capability_config_enabled",
    "REASON_DATABASE_MISSING",
    "REASON_DISABLED",
    "REASON_PROJECT_NOT_ENABLED",
    "REASON_SCHEMA_MISSING",
    "REASON_SCHEMA_UNSUPPORTED",
]

REASON_DISABLED = "disabled"
REASON_DATABASE_MISSING = "database_missing"
REASON_SCHEMA_MISSING = "schema_missing"
REASON_PROJECT_NOT_ENABLED = "project_not_enabled"
REASON_SCHEMA_UNSUPPORTED = "schema_unsupported"


def plan_capability_config_enabled(storage: Mapping[str, Any] | None) -> bool:
    """与旧路由同一条解析规则（字符串 "true"/"1" 也算开）。

    2026-12-02 裁定 A（三态）：配置里**没写** `agent_plans_enabled` 时，如果能力闸门
    已开启且本机 license 解锁了 `agent.plans`，就视为开启 —— 买断用户不必手改
    config.yaml；**显式写 false 仍是硬关**；闸门关闭时保持旧默认（关）。
    """

    settings = dict(storage or {})
    if "agent_plans_enabled" in settings:
        value = settings["agent_plans_enabled"]
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    from .licensing_gate import active_features, enforce_enabled

    if not enforce_enabled():
        return False
    return "agent.plans" in active_features()


@dataclass(frozen=True)
class PlanCapability:
    """一次只读能力判定；`available` 为假时 `reason` 必须有值。"""

    project_id: str
    config_enabled: bool
    available: bool
    reason: str
    control_schema_version: int | None = None
    detail: str = ""

    @property
    def code(self) -> str:
        return "" if self.available else "plan_capability_disabled"

    def to_dto(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "available": self.available,
            "reason": self.reason,
            "code": self.code,
            "config_enabled": self.config_enabled,
            "control_schema_version": self.control_schema_version,
            "detail": self.detail,
        }


def describe_plan_capability(
    storage: Mapping[str, Any] | None,
    *,
    project_id: str,
    agent_db_path: str | Path | None,
) -> PlanCapability:
    """配置 + 项目控制库的统一判定，不打开写连接、不建表、不迁移。"""

    enabled = plan_capability_config_enabled(storage)
    if not enabled:
        return PlanCapability(
            project_id=project_id,
            config_enabled=False,
            available=False,
            reason=REASON_DISABLED,
            detail="config.storage.agent_plans_enabled 未开启",
        )
    if agent_db_path is None:
        return PlanCapability(
            project_id=project_id,
            config_enabled=True,
            available=False,
            reason=REASON_DATABASE_MISSING,
            detail="项目没有 agent.sqlite3 路径",
        )
    path = Path(agent_db_path)
    if not path.is_file():
        return PlanCapability(
            project_id=project_id,
            config_enabled=True,
            available=False,
            reason=REASON_DATABASE_MISSING,
            detail=str(path),
        )

    from .agent_control_store import AgentControlStore

    report = AgentControlStore.inspect(path)
    version = report.get("control_schema_version")
    if not report.get("present") or version is None:
        return PlanCapability(
            project_id=project_id,
            config_enabled=True,
            available=False,
            reason=REASON_SCHEMA_MISSING,
            control_schema_version=None,
            detail="项目还没建立控制 schema；需要显式开启并预检",
        )
    try:
        supported = int(version) in set(SUPPORTED_CONTROL_SCHEMA_VERSIONS)
    except (TypeError, ValueError):
        supported = False
    if not supported:
        return PlanCapability(
            project_id=project_id,
            config_enabled=True,
            available=False,
            reason=REASON_SCHEMA_UNSUPPORTED,
            control_schema_version=int(version) if isinstance(version, int) else None,
            detail=f"control schema {version} 不在支持列表 {sorted(SUPPORTED_CONTROL_SCHEMA_VERSIONS)} 中",
        )
    if str((report.get("meta") or {}).get("host_plan_capability_enabled") or "") != "1":
        return PlanCapability(
            project_id=project_id,
            config_enabled=True,
            available=False,
            reason=REASON_PROJECT_NOT_ENABLED,
            control_schema_version=int(version),
            detail="这个项目还没有显式开启执行计划能力",
        )
    return PlanCapability(
        project_id=project_id,
        config_enabled=True,
        available=True,
        reason="",
        control_schema_version=int(version),
    )
