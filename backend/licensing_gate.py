"""买断能力闸门：一处判定，两处执行面（HTTP 中间件 + 工具网关）。

口径（[计划 §4.3](../../docs/superpowers/plans/2026-12-02-p0-p1-remediation-plan.md)）：

* **`licensing.enforce` 默认 false** —— 合入闸门当天行为零变化；作者装好自己的
  买断 license 后再打开。没有这个开关，"先合代码、再发 license"根本没法分两步走。
* 未授权**只挡调用，不挡数据**：已有结果、历史会话、索引内容照常可读可导出；
  被挡的入口返回 `403 {"detail": {"code": "license_required", ...}}`。
* 免费档不受影响的回归必须有一条：`enforce=false` 时，七个能力的入口与今天完全相同。

为什么用**中间件**而不是给每条路由挂依赖：这些能力的入口分散在五个 router 里，
逐条挂依赖会在下一次加路由时漏掉；路线表集中在这里，加路由时只改一处。
工具面走 `AgentToolRegistry._invoke_definition` 这一唯一网关（同样只改一处）。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Mapping

from fastapi import HTTPException, Request

from .licensing import LICENSE_FEATURES, license_status

logger = logging.getLogger("uvicorn.error")

#: 路线表：路径前缀 → 能力 id。**顺序无关**（每条独立匹配），但要写全。
#: 知识库（`knowledge.cross_project`）今天没有 HTTP 入口，只有工具面，所以不在这里。
ROUTE_FEATURES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("agent.plans", re.compile(r"^/api/projects/[^/]+/agent/plans(?:/|$)")),
    ("agent.child_runs", re.compile(r"^/api/agent/sessions/[^/]+/turns/[^/]+/child-runs(?:/|$)")),
    ("agent.memory", re.compile(r"^/api/agent/memory(?:/|$)")),
    (
        "retrieval.local_rag",
        re.compile(
            r"^/api/story/(?:rag(?:/|$)|rag-settings|local-rag-models|agentic-rag-settings)"
        ),
    ),
    (
        "tools.mcp",
        re.compile(r"^/api/(?:mcp(?:/|$)|projects/[^/]+/mcp-bindings(?:/|$))"),
    ),
)

#: 工具 → 能力。只登记"整个能力只在工具面出现"的那些；MCP 工具的名字由服务端定义，
#: 统一按 `mcp.` 前缀在 `capability_for_tool` 里兜住。
TOOL_FEATURES: dict[str, str] = {
    "get_agent_memory": "agent.memory",
    "search_agent_memory": "agent.memory",
    "propose_agent_memory": "agent.memory",
    "forget_agent_memory": "agent.memory",
    "delegate_readonly_analysis": "agent.child_runs",
    "delegate_staged_task": "agent.child_runs",
    "continue_child_run": "agent.child_runs",
    "define_subagent": "agent.child_runs",
    "send_subagent_message": "agent.child_runs",
    "manage_subagents": "agent.child_runs",
    "search_story_context": "retrieval.local_rag",
    "preview_story_context": "retrieval.local_rag",
    "search_story": "retrieval.local_rag",
    "find_story_semantic_references": "retrieval.local_rag",
    "open_story_knowledge": "knowledge.cross_project",
}

_TRUTHY = {"1", "true", "yes", "on"}


def _config(config: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if config is not None:
        return config
    from .bootstrap.runtime import current_runtime

    try:
        return current_runtime().config
    except RuntimeError:
        # 没有绑定运行时（导入期、纯单元测试）：当作"未开启"，绝不让闸门在
        # 一个读不到配置的进程里误挡作者。
        return None


def enforce_enabled(config: Mapping[str, Any] | None = None) -> bool:
    """闸门总开关；配置缺失或形状不对一律 false（默认安全 = 不改变行为）。"""

    settings = _config(config)
    if settings is None:
        return False
    value = (settings.get("licensing") or {}).get("enforce", False)
    if isinstance(value, str):
        return value.strip().lower() in _TRUTHY
    return bool(value)


def active_features() -> frozenset[str]:
    """当前有效 license 解锁的能力；没有授权就是一个空集，不抛。"""

    status = license_status()
    if status.get("state") != "active":
        return frozenset()
    return frozenset(str(item) for item in status.get("features") or [])


def capability_denied(
    feature: str,
    *,
    config: Mapping[str, Any] | None = None,
    features: frozenset[str] | None = None,
) -> bool:
    """这一次调用是否该被挡。`features` 只为测试注入，生产一律现读。"""

    if not enforce_enabled(config):
        return False
    unlocked = active_features() if features is None else frozenset(features)
    return feature not in unlocked


def denial_detail(feature: str) -> dict[str, Any]:
    status = license_status()
    return {
        "code": "license_required",
        "capability": feature,
        "state": str(status.get("state") or "none"),
        "message": (
            f"这项能力（{feature}）需要买断授权；当前授权状态："
            f"{status.get('state') or 'none'}。免费档的数据与导出不受影响。"
        ),
    }


def capability_for_tool(name: str) -> str:
    feature = TOOL_FEATURES.get(str(name))
    if feature:
        return feature
    if str(name).startswith("mcp."):
        return "tools.mcp"
    return ""


def feature_for_path(path: str) -> str:
    for feature, pattern in ROUTE_FEATURES:
        if pattern.match(path):
            return feature
    return ""


def require_capability(feature: str):
    """FastAPI 依赖版本；当前入口走中间件，这个留给以后新增的路由。"""

    def dependency() -> None:
        if capability_denied(feature):
            raise HTTPException(status_code=403, detail=denial_detail(feature))

    return dependency


def require_license_for_request(request: Request) -> None:
    """Router dependency executed after authentication so anonymous callers get 401 first."""
    if request.method.upper() == "OPTIONS":
        return
    feature = feature_for_path(request.url.path)
    if feature and capability_denied(feature):
        raise HTTPException(status_code=403, detail=denial_detail(feature))


class LicenseGateMiddleware:
    """在能力专属路径上提前回 403；其余请求原样放行。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):  # noqa: ANN001 - ASGI 签名
        if scope.get("type") == "http" and str(scope.get("method", "")).upper() != "OPTIONS":
            from .auth.service import auth_required_in
            from .bootstrap.runtime import current_runtime

            try:
                auth_on = auth_required_in(current_runtime())
            except RuntimeError:
                auth_on = False
            # When authentication is enabled, let matched routes run require_auth first
            # (the api_router dependency runs require_license_for_request immediately after).
            if not auth_on:
                feature = feature_for_path(str(scope.get("path") or ""))
                if feature and capability_denied(feature):
                    from starlette.responses import JSONResponse

                    response = JSONResponse(
                        status_code=403,
                        content={"detail": denial_detail(feature)},
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


__all__ = [
    "LICENSE_FEATURES",
    "LicenseGateMiddleware",
    "TOOL_FEATURES",
    "active_features",
    "capability_denied",
    "capability_for_tool",
    "denial_detail",
    "enforce_enabled",
    "feature_for_path",
    "require_capability",
    "require_license_for_request",
]
