"""0.6.0 P07：能力扩展目录（计划 §70 的 `extensions/`，§8 第 2/6 条的开关面）。

规则只有一条：**一个工具属不属于某个扩展，由注册表算得出，不由调用点说得清**。
所以这里不列工具名清单，而是按 `ToolDefinition.category` 的前缀归类 —— 前缀表是显式
Python 注册（可信来源，无市场/远程安装），新增工具自动落到它自己的扩展里；
`tests/agent_runtime/test_extensions.py` 的覆盖守卫保证「落不到任何扩展也没进基础集」的
新工具直接把测试打红，而不是悄悄变成 always-on 的能力。

关掉 `novel` 之后仍保留 StoryIDE 的基础 Agent 能力：工作区读写、Git 状态、运行环境、
网页搜索与基础对话；小说领域工具不会因此露出。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from ..agent_core.types import ToolSpec
from ..agent_tools import AgentToolContext, AgentToolRegistry, ToolDefinition
from .tools import core_tools

__all__ = [
    "EXTENSIONS",
    "HOST_MANAGED_EXTERNAL_CATEGORIES",
    "extension_of",
    "tool_names_for",
    "core_tools_for",
    "base_only",
]


# 外部扩展（插件工具与 MCP 外部工具）不由 core `EXTENSIONS` 开关表管理；
# 其可见性由插件启停开关、MCP 项目 grant 与自定义智能体 `allowed_tools` 统一控制。
HOST_MANAGED_EXTERNAL_CATEGORIES: frozenset[str] = frozenset({
    "plugin",
    "mcp.external",
})


@dataclass(frozen=True)
class Extension:
    name: str
    title: str
    category_prefixes: tuple[str, ...]
    # 关掉它只剩「模型 + 工作区」那条最小回路，所以基础组合按扩展登记、不按扩展关闭。
    required: bool = False


EXTENSIONS: tuple[Extension, ...] = (
    Extension("workspace", "工作区与命令", ("workspace.", "runtime.read", "context.artifact")),
    Extension("memory", "会话记忆与历史", ("agent.memory", "agent.history")),
    Extension("skills", "技能", ("skills.",)),
    # 会话目标读写独立于小说创作开关，关掉小说后仍可查看/推进当前目标。
    Extension("goal", "会话目标", ("agent.goal",)),
    Extension("conversation", "对话控制", ("conversation.question",)),
    # 只读子任务：它是基础能力（模型在当前任务范围内委派一次只读分析），不随小说创作开关起落。
    Extension("delegation", "只读子任务", ("agent.delegation",), required=True),
    Extension("math", "基础计算", ("math.",), required=True),
    Extension("web", "网页搜索", ("web.search",), required=True),
    Extension("novel", "小说创作", ("story.", "blueprint.", "conversation.story_direction")),
)

_BY_NAME = {extension.name: extension for extension in EXTENSIONS}


def extension_of(definition: ToolDefinition) -> Extension | None:
    matched = [
        extension
        for extension in EXTENSIONS
        if definition.category.startswith(extension.category_prefixes)
    ]
    if len(matched) > 1:
        # 前缀互相盖住时不能靠元组顺序猜：那会让同一个工具在两个开关下都出现（或都不出现）。
        raise ValueError(f"工具 {definition.name} 的分类 {definition.category} 命中多个扩展：{[m.name for m in matched]}")
    return matched[0] if matched else None


def tool_names_for(registry: AgentToolRegistry, *, enabled: Iterable[str]) -> set[str]:
    """当前启用的扩展下、这个会话能给模型用的工具名（可见性仍由网关判定）。"""
    allowed = set(enabled)
    names: set[str] = set()
    for definition in registry.definitions():
        extension = extension_of(definition)
        if extension is not None and not extension.required and extension.name not in allowed:
            continue
        names.add(definition.name)
    return names


def core_tools_for(
    registry: AgentToolRegistry,
    context: AgentToolContext,
    *,
    enabled: Iterable[str] | None = None,
) -> list[ToolSpec]:
    """按扩展组合投影 core 工具集；`enabled=None` 表示全开。"""
    if enabled is None:
        return core_tools(registry, context)
    keep = tool_names_for(registry, enabled=enabled) & {
        definition.name for definition in registry.visible_definitions(context)
    }
    return core_tools(registry, context, definitions=sorted(keep))


def base_only() -> frozenset[str]:
    """关掉小说：保留工作区、网页搜索与基础对话能力。"""
    return frozenset(name for name in _BY_NAME if name != "novel")
