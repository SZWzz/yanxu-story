"""Scope-aware read adapters for project Agent memory."""

from __future__ import annotations

from typing import Any, Mapping

from .agent_limits import bounded_value as _bounded
from .agent_memory import (
    AgentMemoryConflict,
    AgentMemoryStore,
    memory_needs_scope_gate,
    memory_reference_records,
)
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


def _references_record(row: Mapping[str, Any], record_type: str, record_id: str) -> bool:
    """这条记忆引用了指定的那条记录吗？只认 `source_refs` 里的精确 id。"""

    for reference in row.get("source_refs") or []:
        if not isinstance(reference, Mapping):
            continue
        kind = str(reference.get("record_type") or reference.get("type") or "").strip()
        identifier = str(reference.get("record_id") or reference.get("id") or "").strip()
        if kind == record_type and identifier == record_id:
            return True
    return False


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
            # 判不动：没有可判引用，或引用全都不可判。
            # 偏好 / 工作约定 / 教训 / 约束是作者层的语气与流程，不含剧透 ⇒ 放行；
            # 情节类与工作记忆仍按 DEC-005 裁掉。**判过且被挡**的那一支在上面，与 kind 无关。
            if memory_needs_scope_gate(item):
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

    if args.record_type and args.record_id:
        # 按记录精确查：只回引用了这条记录的记忆。这一支不走分页窗口 ——
        # 过滤发生在取数之后，先切再筛会漏掉排在后面的那几条。
        rows = [
            row
            for row in memory.list_long_term(status="active", limit=50)
            if _references_record(row, args.record_type, args.record_id)
        ]
        long_term, withheld = judge(rows[: args.limit])
    else:
        # 检索列按词面 + 时间排（同分稳定），所以这一格也能"往下走一格"：
        # 被挡的那条不许占掉可给那条的名额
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
    if args.layer in {"author", "project"}:
        return {
            "operation": "propose_agent_memory",
            "summary": (
                "写入作者偏好（立即生效，所有视角）"
                if args.layer == "author"
                else "写入项目约定（立即生效，仅作者档）"
            ),
            "target": "作者偏好" if args.layer == "author" else "项目约定",
            "layer": args.layer,
            "content_preview": str(args.content or "")[:800],
            "canonical": False,
            "risk": "low",
            "reversible": True,
            "requires_author_confirmation": True,
        }
    return {
        "operation": "propose_agent_memory",
        "summary": f"保存一条待作者确认的 Agent 长期记忆（{args.kind}）",
        "target": "Agent 长期记忆",
        "kind": args.kind,
        "record_refs": [
            {"record_type": ref.record_type, "record_id": ref.record_id}
            for ref in args.record_refs
        ],
        "content_preview": str(args.content or "")[:800],
        "canonical": False,
        "risk": "medium",
        "reversible": True,
        "requires_author_confirmation": True,
    }


def _layered_store(ctx: AgentToolContext, layer: str):
    from .agent_memory_layers import account_memory_store, project_memory_store

    if layer == "author":
        return account_memory_store(ctx.store.vault_root)
    return project_memory_store(ctx.store)


def _write_layered_memory(ctx: AgentToolContext, args: ProposeAgentMemoryArgs) -> dict[str, Any]:
    """Write one entry to the account or project layer.

    These two layers are always-on and author-editable, so a write takes effect on the
    next turn instead of waiting for a candidate to be adopted.  Over capacity is an
    explicit refusal that hands back the current list — never a silent truncation.
    """

    from .agent_memory_layers import LayeredMemoryOverCapacity

    active = _tool_scope(ctx, allow_missing_pov=True)
    is_restricted_scope = bool(active.get("filtered") or active.get("missing_viewer"))
    if args.layer == "project" and is_restricted_scope:
        raise StoryStateError(
            "project layered memory cannot be written from a filtered POV or missing-POV scope"
        )
    store = _layered_store(ctx, args.layer)
    try:
        written = store.add(args.content)
    except LayeredMemoryOverCapacity as exc:
        usage: dict[str, Any] = {
            "used_chars": exc.used_chars,
            "max_chars": exc.max_chars,
        }
        if not is_restricted_scope:
            usage["entries"] = exc.entries
        return {
            "project_id": ctx.project_id,
            "layer": args.layer,
            "status": "over_capacity",
            "message": "这一层已经写满；先合并或删掉一条再写。",
            "usage": usage,
        }
    entries = written["entries"]
    return {
        "project_id": ctx.project_id,
        "layer": args.layer,
        "status": "active",
        "entry": entries[-1] if entries else None,
        "revision": int(written["revision"]),
        "usage": {
            "used_chars": sum(len(entry["text"]) for entry in entries),
            "max_chars": store.max_chars,
        },
        "message": (
            "已写入作者偏好，下一轮起在所有视角生效。"
            if args.layer == "author"
            else "已写入项目约定，下一轮起在作者档生效。"
        ),
    }


def _custom_agent_env(ctx: AgentToolContext):
    """Return the isolated ``AgentEnvironment`` for an active custom agent, else ``None``."""
    from pathlib import Path
    from .agent_environment import AgentEnvironment

    custom_agent_id = str(ctx.context_snapshot.get("_custom_agent_id") or "").strip()
    if not custom_agent_id:
        return None
    env_root = str(ctx.context_snapshot.get("_agent_env_root") or "").strip()
    root = Path(env_root) if env_root else Path(ctx.notes_root)
    env = AgentEnvironment(root, custom_agent_id)
    env.ensure_initialized()
    return env


async def _propose_agent_memory(
    ctx: AgentToolContext,
    args: ProposeAgentMemoryArgs,
) -> dict[str, Any]:
    mem_write_mode = str(ctx.context_snapshot.get("_agent_memory_write_mode") or "").strip().lower()
    if mem_write_mode == "read_only":
        raise StoryStateError("memory_read_only: 当前智能体处于只读记忆模式，禁止写入记忆。")
    custom_env = _custom_agent_env(ctx)
    if custom_env is not None:
        # Strictly isolate custom-agent memory writes inside that agent's own
        # AgentEnvironment (facts.json / working.md); never bleed into global memory.
        text = str(args.content or "").strip()
        if not text:
            raise StoryStateError("记忆内容不能为空")
        if str(args.kind or "").strip().lower() == "working":
            existing = custom_env.read_working_memory().strip()
            merged = f"{existing}\n\n{text}".strip() if existing else text
            custom_env.write_working_memory(merged)
            return {
                "project_id": ctx.project_id,
                "agent_id": custom_env.agent_id,
                "memory": {"kind": "working", "text": text},
                "status": "saved",
                "isolated": True,
                "message": "已写入该智能体独立工作记忆（不影响全局或其他智能体）。",
            }
        fact = custom_env.add_fact(text, kind=str(args.kind or "constraint"))
        return {
            "project_id": ctx.project_id,
            "agent_id": custom_env.agent_id,
            "memory": fact,
            "status": "saved",
            "isolated": True,
            "message": "已写入该智能体独立记忆（不影响全局或其他智能体）。",
        }
    if args.layer in {"author", "project"}:
        return _write_layered_memory(ctx, args)
    # 情节层必须指明它讲的是哪条记录：没有可判引用的笔记在 POV 档里只能被裁掉，
    # 与其让它静默消失，不如在写入端就拒绝，并指向项目约定层。
    references = [
        {"type": ref.record_type, "id": ref.record_id} for ref in args.record_refs
    ]
    judgeable = ctx.store.judgeable_records(
        [(ref.record_type, ref.record_id) for ref in args.record_refs]
    )
    if not judgeable:
        raise StoryStateError(
            "情节笔记必须指明它讲的是哪条记录（entity / fact / relationship / event / "
            "thread / thread_node / chapter）；没有可判引用的笔记请写进项目约定层。"
        )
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
            *references,
            {
                "type": "agent_turn",
                "session_id": ctx.session_id,
                "turn_id": ctx.turn_id,
            },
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
    mem_write_mode = str(ctx.context_snapshot.get("_agent_memory_write_mode") or "").strip().lower()
    if mem_write_mode == "read_only":
        raise StoryStateError("memory_read_only: 当前智能体处于只读记忆模式，禁止删除记忆。")
    custom_env = _custom_agent_env(ctx)
    if custom_env is not None:
        deleted = custom_env.delete_fact(args.memory_id)
        if not deleted:
            raise StoryStateError("Agent memory not found")
        return {
            "project_id": ctx.project_id,
            "agent_id": custom_env.agent_id,
            "memory": {"id": args.memory_id},
            "status": "deleted",
            "isolated": True,
        }
    memory = AgentMemoryStore(ctx.store)
    item = memory.delete_long_term(args.memory_id, expected_revision=args.expected_revision)
    return {
        "project_id": ctx.project_id,
        "agent_id": memory.agent_id,
        "memory": item,
        "status": "deleted",
    }
