"""Local lookup over the current server-owned tool directory. No model call or grant."""
from __future__ import annotations

import re
from typing import Any

from .agent_tool_contracts import AgentToolContext
from .agent_tool_routing import ROUTING_CAPABILITIES
from .agent_tool_schemas import ToolSearchArgs


# Search vocabulary only. These terms can never select a profile or authorize a call.
_LABELS = {
    "read": "读取 查看 查询", "list": "列出 列表 查询", "search": "搜索 查找",
    "write": "写入 保存 修改", "stage": "暂存 候选 提案", "apply": "采用 批准",
    "entity": "人物 角色 实体", "entities": "人物 角色 实体",
    "chapter": "章节 正文", "blueprint": "蓝图 大纲", "settlement": "结算",
    "plot": "剧情图 走向", "node": "节点 场景", "patch": "重推 推演", "confirmation": "交审",
    "blind": "盲读", "seam": "接缝 章界", "review": "审稿 审阅", "audit": "审计",
    "relationship": "关系", "relationships": "关系", "thread": "伏笔 故事线",
    "context": "上下文", "preview": "预览", "goal": "目标", "skill": "技能",
    "creation": "创作阶段 开书 构思", "suggest": "建议", "step": "下一步 引导",
}
_GROUPS = {cap.id: cap for cap in ROUTING_CAPABILITIES}


def _terms(text: str) -> set[str]:
    terms = set(re.findall(r"[a-z0-9]+", text.casefold()))
    for phrase in re.findall(r"[\u3400-\u9fff]+", text):
        terms.update(phrase[i:i + 2] for i in range(len(phrase) - 1))
    return terms


def search_deployable_tools(ctx: AgentToolContext, args: ToolSearchArgs) -> dict[str, Any]:
    """Rank only visible names. Never index external descriptions, arguments or project data."""
    snapshot = ctx.context_snapshot
    members = snapshot.get("_tool_routing_capability_tools") or {}
    visible = set(snapshot.get("_tool_routing_candidate_names") or ())
    visible.intersection_update(snapshot.get("_tool_routing_registered_names") or ())
    if ctx.allowed_tool_names is not None:
        visible.intersection_update(ctx.allowed_tool_names)
    query = args.query.strip().casefold()
    terms = _terms(query)
    declared = set(ctx.available_tool_names or ())
    hits = []
    for group in snapshot.get("_tool_routing_eligible_groups") or ():
        if ctx.declaration_plan is not None and ctx.declaration_plan.resolve(group, declared) is None:
            continue
        cap = _GROUPS.get(group)
        description = f"{cap.title} {cap.description}" if cap else ""
        common = len(terms & _terms(f"{group} {description}"))
        for name in members.get(group, ()):
            if name not in visible or group == "routing.discovery":
                continue
            labels = " ".join(_LABELS.get(word, "") for word in name.split("_")) if cap else ""
            score = 4 * len(terms & _terms(f"{name} {labels}")) + common
            if query == name.casefold():
                score += 1000
            elif query in name.casefold() or query == group.casefold():
                score += 100
            if score:
                hits.append((-score, name, group))
    return {
        "matches": [
            {"tool": name, "group": group, "declared": name in declared}
            for _, name, group in sorted(hits)[:args.limit]
        ],
        "note": "For deferred operations request up to 3 group IDs with request_tool_capabilities. No operation was approved.",
    }
