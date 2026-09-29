"""Scope-aware read adapters for project Agent memory."""

from __future__ import annotations

from typing import Any, Mapping

from .agent_limits import bounded_value as _bounded
from .agent_memory import AgentMemoryConflict, AgentMemoryStore, memory_reference_records
from .agent_tool_contracts import AgentToolContext, _agent_idempotency_key
from .agent_tool_files import project_skill_material_hidden as _project_skill_material_hidden
from .agent_tool_schemas import (
    ForgetAgentMemoryArgs,
    GetAgentMemoryArgs,
    ProposeAgentMemoryArgs,
    SearchAgentMemoryArgs,
)
from .agent_tool_scope import _judgeable, _scope_window, tool_scope as _tool_scope
from .story_state import COGNITION_BEARING_RECORD_TYPES, StoryStateError


def _memory_gate(
    ctx: AgentToolContext, active: Mapping[str, Any], rows: list[Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """按一条记忆**引用的那些记录**判它能不能给本回合看。

    记忆不是正典记录：没有 `visibility`，也没人会给它写认知行，所以能判的只有"它引了什么"。
    判不动的那些（没有引用、或引用全都不可判）自 DEC-005 起**不进模型输入**，
    但仍然单独计数报成 `unjudged_prose` —— 不许让一个空的 `withheld` 被模型或作者读成
    "这一批已按视角核过"，也不许让"没带"被读成"项目里没有"。
    "判不动"的定义与打包层、运行时那两处**同一个口径**：问的是"有没有一条引用是判得出的"，
    不是"引用列表空不空"（工具面此前只看后者，悬空引用那条会被算成已放行 —— 本片按实测统一）。
    """

    if not active["filtered"]:
        return [dict(row) for row in rows if isinstance(row, Mapping)], [], 0
    universe = _judgeable(
        ctx.store,
        [
            record
            for row in rows
            if isinstance(row, Mapping)
            for record in memory_reference_records(row)
        ],
    )
    blocked: set[tuple[str, str]] = set()
    reasons: dict[tuple[str, str], str] = {}
    if universe:
        verdicts = ctx.store.filter_records_for_scope(
            universe,
            viewer_entity_id=active["viewer_entity_id"] or None,
            at_position_id=active["story_position_id"] or None,
            reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
        )
        for row in verdicts["excluded"]:
            key = (str(row["record_type"]), str(row["record_id"]))
            blocked.add(key)
            reasons[key] = str(row.get("reason") or "")
        for row in verdicts["allowed"]:
            key = (str(row["record_type"]), str(row["record_id"]))
            if (
                key[0] in COGNITION_BEARING_RECORD_TYPES
                and str(row.get("epistemic") or "") != "confirmed"
            ):
                blocked.add(key)
                reasons[key] = (
                    "该记忆引用的人物认知与正典不同；记忆正文没有可验证的信念投影，已省略"
                )
    kept: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    unjudged = 0
    judgeable_keys = set(universe)
    for row in rows:
        if not isinstance(row, Mapping):
            kept.append(row)
            continue
        item = dict(row)
        references = memory_reference_records(item)
        hits = [record for record in references if record in blocked]
        if hits:
            withheld.append(
                {
                    "record_type": "agent_memory",
                    "record_id": str(item.get("id") or ""),
                    # 只说"引用了不可用的资料"，不把记忆正文、也不把那条被挡记录的名字带出来
                    "reason": "；".join(
                        dict.fromkeys(reasons[key] for key in hits if reasons.get(key))
                    )
                    or "该记忆引用的资料在本回合视角不可用",
                    "epistemic": "unknown",
                    "coverage_gap": False,
                    "viewer_entity_id": active["viewer_entity_id"],
                }
            )
            continue
        if not any(record in judgeable_keys for record in references):
            # DEC-005：判不动 ⇒ 计数之后丢掉（不留行、也不把正文留在回包里）
            unjudged += 1
            continue
        kept.append(item)
    return kept, withheld, unjudged


async def _search_agent_memory(ctx: AgentToolContext, args: SearchAgentMemoryArgs) -> dict[str, Any]:
    """Search the current project's Agent memory without crossing projects."""

    active = _tool_scope(ctx)
    memory = AgentMemoryStore(ctx.store)
    short_term = memory.read_short_term()
    unjudged = 0

    def judge(page: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
        nonlocal unjudged
        kept, blocked, page_unjudged = _memory_gate(ctx, active, page)
        unjudged += page_unjudged
        return kept, blocked

    # 检索列按融合分数排（同分稳定），所以这一格也能"往下走一格"：被挡的那条不许占掉可给那条的名额
    long_term, withheld = _scope_window(
        args.limit,
        lambda offset, size: memory.search(args.query, limit=size, offset=offset),
        judge,
    )
    short_term_content = str(short_term.get("content") or "")
    if active["filtered"] and short_term_content.strip():
        # 工作记忆是一份自由文本，没有任何记录引用可判：它照样能抄进秘密
        unjudged += 1
    return _bounded(
        {
            "project_id": ctx.project_id,
            "agent_id": memory.agent_id,
            "query": args.query,
            "short_term": {
                # DEC-005：工作记忆是一份没有任何引用的自由文本，判定对它没有答案 ⇒
                # 被过滤的那一趟不带正文，只留指纹/修订号与一句"判不动"。
                # 指纹留下是有意的：作者界面与模型都要能确认"那段确实存在、只是这一趟没给"，
                # 而不是被读成"工作记忆是空的"。
                "content": "" if _project_skill_material_hidden(ctx) else short_term_content[:12_000],
                "content_fingerprint": short_term.get("content_fingerprint"),
                "memory_revision": short_term.get("memory_revision"),
                "status": short_term.get("status"),
            },
            "long_term": long_term,
            "withheld": withheld,
            "excluded": {
                # 工作记忆那一段被裁掉时也要报数，不报名字也不报内容
                "working_memory": 1 if short_term_content and _project_skill_material_hidden(ctx) else 0,
            },
            "retrieval": {
                "channels": ["working-memory", "lexical", "dense", "recency"],
                "scope": "project_agent",
            },
            "scope": {**active, "unjudged_prose": unjudged},
        },
        24_000,
    )


async def _get_agent_memory(ctx: AgentToolContext, args: GetAgentMemoryArgs) -> dict[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.get_long_term(args.memory_id)
    if item is None:
        raise StoryStateError("Agent memory not found")
    active = _tool_scope(ctx)
    kept, withheld, unjudged = _memory_gate(ctx, active, [item])
    if not kept and not withheld:
        # 判不动 ⇒ 这一条整条不给。原来那句 `kept[0] if kept else item` 在这里会把整条原文
        # 端回去 —— 那是本片把"判不动"从"照给"改成"裁掉"之后**新造出来的**一条漏，
        # 不是既有缺陷；判据 `test_reading_one_unjudgeable_memory_by_id_does_not_fall_back_to_the_row` 钉住它。
        return {
            "project_id": ctx.project_id,
            "agent_id": memory.agent_id,
            "memory": None,
            "scope": {**active, "unjudged_prose": unjudged},
            "withheld": [],
        }
    if withheld:
        return {
            "project_id": ctx.project_id,
            "agent_id": memory.agent_id,
            "memory": None,
            "scope": {**active, "unjudged_prose": unjudged},
            "withheld": withheld,
        }
    return {
        "project_id": ctx.project_id,
        "agent_id": memory.agent_id,
        "memory": kept[0] if kept else item,
        "scope": {**active, "unjudged_prose": unjudged},
        "withheld": [],
    }


def _preview_propose_agent_memory(
    ctx: AgentToolContext,
    args: ProposeAgentMemoryArgs,
) -> Mapping[str, Any]:
    del ctx
    return {
        "operation": "propose_agent_memory",
        "summary": f"保存一条待作者确认的 Agent 长期记忆（{args.kind}）",
        "target": "Agent 长期记忆",
        "kind": args.kind,
        "content_preview": str(args.content or "")[:800],
        "canonical": False,
        "risk": "medium",
        "reversible": True,
        "requires_author_confirmation": True,
    }


async def _propose_agent_memory(
    ctx: AgentToolContext,
    args: ProposeAgentMemoryArgs,
) -> dict[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.propose_long_term(
        kind=args.kind,
        content=args.content,
        title=args.title,
        summary=args.summary,
        confidence=args.confidence,
        source_session_id=ctx.session_id,
        source_turn_id=ctx.turn_id,
        source_refs=[
            {
                "type": "agent_turn",
                "session_id": ctx.session_id,
                "turn_id": ctx.turn_id,
            }
        ],
        idempotency_key=_agent_idempotency_key(ctx, "propose_agent_memory"),
    )
    return {
        "project_id": ctx.project_id,
        "agent_id": memory.agent_id,
        "memory": item,
        "status": "candidate",
        "message": "已保存为 Agent 候选记忆，等待作者确认后才会进入长期记忆。",
    }


def _preview_forget_agent_memory(
    ctx: AgentToolContext,
    args: ForgetAgentMemoryArgs,
) -> Mapping[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.get_long_term(args.memory_id)
    if item is None:
        raise StoryStateError("Agent memory not found")
    if int(item.get("revision") or 0) != int(args.expected_revision):
        raise AgentMemoryConflict("Agent memory revision conflict")
    return {
        "operation": "forget_agent_memory",
        "summary": "删除一条作者确认过的 Agent 长期记忆",
        "target": str(item.get("title") or item.get("kind") or args.memory_id),
        "memory_id": args.memory_id,
        "expected_revision": args.expected_revision,
        "before": str(item.get("content") or "")[:800],
        "canonical": False,
        "risk": "medium",
        "reversible": False,
        "requires_author_confirmation": True,
    }


async def _forget_agent_memory(
    ctx: AgentToolContext,
    args: ForgetAgentMemoryArgs,
) -> dict[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.delete_long_term(args.memory_id, expected_revision=args.expected_revision)
    return {
        "project_id": ctx.project_id,
        "agent_id": memory.agent_id,
        "memory": item,
        "status": "deleted",
    }
