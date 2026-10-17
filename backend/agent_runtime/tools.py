"""0.6.0 P07：StoryIDE 工具注册表 → Python core 的 `ToolSpec` 投影。

core 只认两样东西：模型可见的声明，和一个 `execute(tool_call_id, args, signal, on_update)`。
授权判定、args 指纹与 preview 冻结、operation 幂等、lease/unknown 结算全在
`AgentToolRegistry._invoke_definition` 那**一座**网关里 —— 本模块不重写其中任何一步，只做
两件事：

1. 投影：可见性沿用 `registry.visible_definitions(context)` 的判定结果，不在这里再抄一遍规则
   （抄一遍就会有第二份 `run_bash` 只在 full 下露出的逻辑，那是最容易先腐烂的东西）；
2. 折形：中立结果 → core 的结果形状。

挂起不是失败。`ToolDeferred` 折成 `details[SUSPEND_KEY]` + `terminate=True`；上游的
`_should_terminate` 要求**整批**都 terminate，所以并行批次里只有一笔挂起时，run 由宿主用
`stop_for_suspension` 作 `should_stop_after_turn` 收口 —— 这样 core 不需要任何新钩子。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
import json
from typing import Any, Mapping, Sequence

from pydantic import ValidationError

from ..agent_core.types import TextContent, ToolSpec
from ..agent_tool_outcomes import ToolArgsInvalid, ToolDeferred, ToolRejected
from ..agent_tool_provenance import PROVENANCE_KEY, classify_tool_sources
from ..agent_tools import (
    SCOPE_AUDIT_KEY,
    AgentLoopCircuitOpen,
    AgentPlanBudgetExceeded,
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    scope_lookup_unavailable_for_model,
    withheld_for_model,
)

__all__ = [
    "STOP_RUN_KEY",
    "SUSPEND_KEY",
    "argument_validator_for",
    "core_tools",
    "run_gateway_tool",
    "stop_for_suspension",
    "suspension_payload",
]


@lru_cache(maxsize=None)
def _cached_args_schema(args_model: type[Any]) -> dict[str, Any]:
    """Pydantic tool schemas are static per args model; keep one template per class."""
    return args_model.model_json_schema()


def args_schema_for_projection(args_model: type[Any]) -> dict[str, Any]:
    """Pin 一份隔离的 schema：一个 ToolSpec / 一条声明改不动后面那次请求。

    这是**全进程唯一**的 schema 缓存入口（工具投影与曝光声明共用它）：两个入口各缓存一份，
    等于让"缓存失效"有两套真相。缓存键就是 args 模型类本身 —— 定义换了就是新的类对象，
    旧条目自然不再命中。
    """

    return deepcopy(_cached_args_schema(args_model))


# 兼容旧名字：调用点很多，改名不必连带改一圈
_args_schema_for_projection = args_schema_for_projection

SUSPEND_KEY = "storyide_suspend"
# 宿主的「停下整跑」信号在 core 结果里的那一格。core 的执行器按上游形状把任何异常折成
# `is_error` 结果 —— 对普通工具失败是对的，对停止信号是错的：一次本该立刻结束的跑会一路
# 烧到轮数上限，作者读到的代码也从 `agent_loop_circuit_open` 变成「达到上限」。
STOP_RUN_KEY = "storyide_stop_run"


def _model_text(value: Any) -> str:
    """工具结果给模型看的那一份：紧凑 JSON，非序列化对象退化成 str 而不是整条丢掉。"""
    try:
        return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
    except (TypeError, ValueError):
        return str(value)


async def run_gateway_tool(
    registry: AgentToolRegistry,
    context: AgentToolContext,
    *,
    name: str,
    tool_call_id: str,
    args: Mapping[str, Any],
) -> dict:
    """跑一次共享网关，产出 core 的结果 dict。

    拒绝/参数错/取消通常把中立类型原样抛出，由 core 的执行器按上游语义转成 `is_error` 结果。
    DEC-003④ 的 POV 单条直查例外由宿主投影成统一的 unavailable 回包，避免模型用 blocked/missing
    两种响应探测记录存在性。
    """
    # 唯一可执行路径：harness 网关（delegated 模式）→ 宿主 Registry 网关。
    # 授权、参数指纹、operation journal、interaction 与 Story Commit 仍在宿主那一层；
    # 这里只多了一层固定顺序（可见→校验→策略→批准→intent→执行→settle）与一套显式状态。
    # 两条路的等价性由 `tests/agent_runtime/test_dual_execution_contract.py` 逐例对照。
    from .harness_gateway import HarnessToolPath

    try:
        result = await HarnessToolPath(registry).invoke(name, context, tool_call_id, args)
    except ToolDeferred as deferred:
        # 挂起载荷里必须带着参数：审批卡片、`approval_required` 事件与 durable interaction
        # 读的都是这一份，缺了参数就等于让作者批准一个看不见的操作。
        metadata = {"args": dict(args or {}), **dict(deferred.metadata)}
        return {
            "content": [TextContent(text="等待作者回答后继续。")],
            "details": {"kind": deferred.kind, SUSPEND_KEY: metadata},
            "usage": None,
            "terminate": True,
        }
    except (AgentLoopCircuitOpen, AgentPlanBudgetExceeded, AgentPlanPhaseViolation) as stop:
        # 这三种是循环安全/计划边界的判定，语义是「这一跑到此为止」，不是「再问模型一次」。
        return {
            "content": [TextContent(text=str(stop))],
            "details": {"kind": "stop_run", STOP_RUN_KEY: {"code": stop.code, "message": str(stop)}},
            "usage": None,
            "terminate": True,
        }
    except ToolRejected as rejected:
        unavailable = scope_lookup_unavailable_for_model(context, name, error=rejected)
        if unavailable is None:
            raise
        return {
            "content": [TextContent(text=_model_text(unavailable))],
            "details": {"kind": "unavailable"},
            "usage": None,
            "terminate": None,
        }
    safe_result, scope_audit = withheld_for_model(result)
    unavailable = scope_lookup_unavailable_for_model(context, name, result=result)
    if unavailable is not None:
        safe_result = unavailable
    provenance = classify_tool_sources(
        context,
        tool_name=name,
        tool_call_id=tool_call_id,
        arguments=args,
        result=result,
    )
    details: dict[str, Any] = {"kind": "unavailable" if unavailable is not None else "ok"}
    if name == "request_tool_capabilities" and isinstance(safe_result, Mapping):
        groups = safe_result.get("groups")
        if isinstance(groups, (list, tuple)):
            status_keys = (
                "capability",
                "status",
                "resolution",
                "status_schema_version",
                "request_id",
                "declaration_state",
                "reason_code",
                "approval_requirement",
                "next_action",
                "exposure_version",
                "source_tool_call_id",
            )
            details["capability_statuses"] = [
                {key: row[key] for key in status_keys if key in row}
                for row in groups[:3]
                if isinstance(row, Mapping)
            ]
    payload: dict[str, Any] = {
        "content": [TextContent(text=_model_text(safe_result))],
        "details": details,
        "usage": None,
        "terminate": None,
        # Host-only metadata is promoted into the native history message by
        # the core adapter; it is intentionally not part of details/content.
        PROVENANCE_KEY: provenance,
    }
    if scope_audit is not None:
        # DEC-003：带身份的留痕只交给作者侧。core 的 `_result_message` 与续跑侧的 runner 都只把
        # content/details/usage 抄进消息 —— 消息才会进历史、才会被下一轮重放给模型，
        # 所以这个顶层键进不了模型那一侧，只随 `tool_execution_end` 事件落进会话事件表给作者读。
        payload[SCOPE_AUDIT_KEY] = {"tool_name": name, **scope_audit}
    return payload


def argument_validator_for(registry: AgentToolRegistry):
    """core 的参数校验器：用宿主自己的 `args_model`，错误消息与旧引擎一致。

    PydanticAI 是靠工具函数的签名 schema 校验并自动回 `ModelRetry` 的；core 把校验做成了
    注入点（计划 §78），所以这里必须给出**同样的**形状与措辞，否则模型会看到一套没见过的
    提示词，重试行为也就没法和旧路径对比。
    """

    def validate(tool: ToolSpec, args: dict) -> dict:
        definition = registry.get(tool.name)
        try:
            definition.args_model.model_validate(dict(args or {}))
        except ValidationError as exc:
            raise ToolArgsInvalid(f"Invalid arguments for {definition.name}: {exc}") from exc
        # 原样回传：归一化是网关里 `args_model.model_validate` 那一步的事。
        # 校验器若把 `model_dump()` 的补全结果交回去，会凭空多出带默认值的键，
        # args 指纹就再也不等于作者批准时看到的那份 —— 每笔批准的写都会被拒。
        return dict(args or {})

    return validate


def core_tools(
    registry: AgentToolRegistry,
    context: AgentToolContext,
    *,
    definitions: Sequence[str] | None = None,
) -> list[ToolSpec]:
    """把「这个会话此刻能给模型用的工具」投影成 core 的 `ToolSpec` 列表。"""
    allowed = None if definitions is None else set(definitions)
    specs: list[ToolSpec] = []
    for definition in registry.visible_definitions(context):
        if allowed is not None and definition.name not in allowed:
            continue

        async def execute(
            call_id: str,
            args: Any,
            _signal: Any = None,
            _on_update: Any = None,
            # 参数名必须叫 `model_action_id`：包的 `accepts_batch_reference` 按签名判断要不要把
            # 批次引用传进来（老工具照旧四个参数被调用，行为不变）。
            model_action_id: str = "",
            _definition=definition,
            _registry=registry,
            _context=context,
        ) -> dict:
            return await run_gateway_tool(
                _registry,
                replace(_context, model_action_id=str(model_action_id or "")),
                name=_definition.name,
                tool_call_id=call_id,
                args=args,
            )

        specs.append(
            ToolSpec(
                name=definition.name,
                description=definition.description,
                parameters=_args_schema_for_projection(definition.args_model),
                label=definition.name,
                execute=execute,
                # §5.1#5：能停下来等作者的调用必须串行执行 —— 并行会让一笔还没批的写和后面的
                # 读同时跑，checkpoint 也就说不清哪几笔已经落了。这是宿主的结构规则，不是工具
                # 作者的自觉：忘了标 `sequential` 的审批工具在这里被兜住。
                execution_mode=(
                    "sequential" if (definition.sequential or definition.requires_approval) else None
                ),
                # 结果未知时不重放：`outcome_unknown` 是宿主事实，模型循环不该替作者决定再来一次。
                replay="never",
            )
        )
    return specs


def suspension_payload(results: Sequence[Any]) -> Mapping[str, Any] | None:
    """从一批工具结果里取出挂起载荷（宿主据此落 durable interaction）。"""
    for message in results:
        details = getattr(message, "details", None)
        if isinstance(details, Mapping) and details.get(SUSPEND_KEY) is not None:
            return dict(details[SUSPEND_KEY])
    return None


def stop_run_payload(results: Sequence[Any]) -> Mapping[str, Any] | None:
    """从一批工具结果里取出宿主那份「停下整跑」载荷（代码与人话都在里面）。"""
    for message in results:
        details = getattr(message, "details", None)
        if isinstance(details, Mapping) and details.get(STOP_RUN_KEY) is not None:
            return dict(details[STOP_RUN_KEY])
    return None


def stop_for_suspension(turn_end: Any) -> bool:
    """`should_stop_after_turn`：这一批里有挂起或有停止信号就收尾，不再发第二次模型请求。"""
    results = getattr(turn_end, "tool_results", ()) or ()
    return (
        suspension_payload(results) is not None
        or stop_run_payload(results) is not None
    )
