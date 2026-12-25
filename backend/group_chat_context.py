"""Permission-gated read-only context and roster helpers for author group chats.

Every function here is strictly read-only and scoped to a single ``project_id``.
A member only receives raw repository snapshots for tools granted in its
``allowed_tools`` (with Decision 1A: an unconfigured ``default`` writer agent
receives the four read-only scopes in ``group_chat`` mode so it can inspect
the book out of the box and hand verified facts off to specialist reviewers).
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping, Sequence

READ_ONLY_TOOLS: tuple[str, ...] = (
    "read_chapters",
    "read_story_entities",
    "read_blueprint",
    "check_continuity",
)

TOOL_SHORT_LABELS: dict[str, str] = {
    "read_chapters": "章节",
    "read_story_entities": "故事资料",
    "read_blueprint": "蓝图",
    "check_continuity": "连续性",
    "blackboard_post": "黑板",
    "propose_story_changes": "资料提案",
    "propose_blueprint_changes": "蓝图提案",
}

ROLE_LABELS: dict[str, str] = {
    "director": "主持",
    "character": "角色",
    "analyst": "审校",
    "critic": "节奏编辑",
}

_HEADING_PREFIX_RE = re.compile(r"^[#>*\-\d.\s]+")


def has_read_permission(tools: Sequence[str]) -> bool:
    return any(str(tool).strip() in READ_ONLY_TOOLS for tool in tools)


def effective_group_chat_tools(
    member_tools: Sequence[str] | None,
    saved_agent: Mapping[str, Any] | None,
    *,
    is_default: bool = False,
) -> list[str]:
    """Resolve effective tools for a group chat member.

    Live ``saved_agent["allowed_tools"]`` wins when present so permission edits
    take effect without rebuilding the room. When an unconfigured default
    writer agent has no explicit list, it receives ``READ_ONLY_TOOLS``.
    """
    raw_saved = saved_agent.get("allowed_tools") if isinstance(saved_agent, Mapping) else None
    if isinstance(raw_saved, (list, tuple)):
        # A live saved list, including an explicit empty list, is the author's
        # current permission decision. Only an unconfigured agent inherits the
        # room-time cast snapshot.
        tools = [str(item).strip() for item in raw_saved if str(item).strip()]
    else:
        tools = [str(item).strip() for item in (member_tools or ()) if str(item).strip()]
    if not tools and is_default:
        return list(READ_ONLY_TOOLS)
    seen: set[str] = set()
    deduped: list[str] = []
    for tool in tools:
        if tool not in seen:
            seen.add(tool)
            deduped.append(tool)
    return deduped


def format_readable_scopes(tools: Sequence[str]) -> str:
    labels = [TOOL_SHORT_LABELS[t] for t in READ_ONLY_TOOLS if t in tools]
    return "、".join(labels) if labels else "仅群聊公开消息"


def format_proposal_scopes(tools: Sequence[str]) -> str:
    labels = [
        TOOL_SHORT_LABELS[t]
        for t in ("propose_story_changes", "propose_blueprint_changes")
        if t in tools
    ]
    return "、".join(labels)


def extract_specialty(saved_agent: Mapping[str, Any] | None, member: Any) -> str:
    """Return a concise one-line specialty summary from SOUL mission or persona."""
    source = ""
    if saved_agent:
        sections = saved_agent.get("soul_sections")
        if isinstance(sections, Mapping):
            source = str(sections.get("mission") or "").strip()
        if not source:
            source = str(saved_agent.get("persona_prompt") or "").strip()
    if not source:
        source = str(getattr(member, "persona_prompt", "") or "").strip()
    for line in source.splitlines():
        cleaned = _HEADING_PREFIX_RE.sub("", line).strip()
        if cleaned:
            return cleaned[:80]
    role_kind = str(getattr(member, "role_kind", "") or "")
    return ROLE_LABELS.get(role_kind, role_kind or "通用协作")


def build_group_chat_roster(
    cast: Sequence[Any],
    *,
    reader_actor_id: str,
    agent_lookup: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> list[dict[str, Any]]:
    roster: list[dict[str, Any]] = []
    for member in cast:
        actor_id = str(getattr(member, "actor_id", "") or "").strip()
        saved = agent_lookup(actor_id) if agent_lookup else None
        is_default = bool((saved or {}).get("is_default")) or actor_id == "default"
        tools = effective_group_chat_tools(
            getattr(member, "allowed_tools", ()),
            saved,
            is_default=is_default,
        )
        name = str((saved or {}).get("name") or getattr(member, "name", "") or actor_id).strip()
        role_kind = str(getattr(member, "role_kind", "") or "")
        roster.append(
            {
                "actor_id": actor_id,
                "name": name,
                "role_kind": role_kind,
                "role_label": ROLE_LABELS.get(role_kind, role_kind),
                "specialty": extract_specialty(saved, member),
                "readable_scopes": format_readable_scopes(tools),
                "proposal_scopes": format_proposal_scopes(tools),
                "has_read_access": has_read_permission(tools),
                "can_post_blackboard": "blackboard_post" in tools,
                "is_self": actor_id == reader_actor_id,
            }
        )
    return roster


def format_roster_prompt(roster: Sequence[Mapping[str, Any]] | None) -> str:
    if not roster:
        return ""
    lines = ["当前群聊成员与分工（可按分工用 @精确名字 接力）："]
    for item in roster:
        name = str(item.get("name") or item.get("actor_id") or "")
        role_label = str(item.get("role_label") or item.get("role_kind") or "")
        scopes = str(item.get("readable_scopes") or "仅群聊公开消息")
        prop_scopes = str(item.get("proposal_scopes") or "")
        specialty = str(item.get("specialty") or "")
        self_tag = "（你）" if item.get("is_self") else ""
        extra = f"｜可提案：{prop_scopes}" if prop_scopes else ""
        lines.append(f"- @{name}{self_tag}（{role_label}）｜可读：{scopes}{extra}｜分工：{specialty}")
    return "\n".join(lines)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}…（已截断，原长 {len(text)} 字）"


def _summarize_contract(contract: Any) -> str:
    if not isinstance(contract, Mapping):
        return ""
    parts: list[str] = []
    goals = contract.get("goals")
    if isinstance(goals, list):
        texts = [
            str(g.get("text") or "").strip()
            for g in goals
            if isinstance(g, Mapping) and str(g.get("text") or "").strip()
        ]
        if texts:
            parts.append("目标：" + "；".join(texts[:4]))
    notes = str(contract.get("author_notes") or "").strip()
    if notes:
        parts.append("备注：" + notes[:120])
    return " | ".join(parts)


def _compact_json(value: Any, limit: int) -> str:
    try:
        rendered = json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        rendered = str(value)
    return _truncate(rendered, limit)


def _chapters_section(
    story_store: Any,
    *,
    chapter_id: str,
    query_text: str,
    max_chars: int,
) -> str:
    rows = story_store.list_chapters()
    if not rows:
        return "【章节目录】当前项目暂无章节。"
    lines = [f"【章节目录】（共 {len(rows)} 章，只读）"]
    query_lower = (query_text or "").lower()
    excerpts: list[str] = []
    for idx, row in enumerate(rows, start=1):
        cid = str(row.get("id") or "")
        title = str(row.get("title") or row.get("note_path") or cid).strip()
        path = str(row.get("note_path") or "").strip()
        status = str(row.get("status") or "").strip()
        contract_summary = _summarize_contract(row.get("contract"))
        meta = f"{idx}. {title}（id={cid}，路径={path}，状态={status or '未标'}）"
        if contract_summary:
            meta += f" — {contract_summary}"
        lines.append(meta)
        content = str(row.get("content") or "").strip()
        if content and ((chapter_id and cid == chapter_id) or (title and title.lower() in query_lower)):
            excerpts.append(f"《{title}》摘录：{_truncate(content, max(200, max_chars // 2))}")
    if excerpts:
        lines.extend(excerpts[:2])
    return _truncate("\n".join(lines), max_chars)


def _entities_section(story_store: Any, *, max_chars: int) -> str:
    lines: list[str] = []
    entity_names: dict[str, str] = {}
    entities = story_store.list_entities(limit=120)
    if not entities:
        lines.append("【故事资料】当前项目暂无实体档案。")
    else:
        grouped: dict[str, list[str]] = {}
        missing_summary = 0
        for row in entities:
            eid = str(row.get("id") or "").strip()
            kind = str(row.get("kind") or "other")
            name = str(row.get("name") or eid).strip()
            if eid and name:
                entity_names[eid] = name
            summary = str(row.get("summary") or "").strip()
            aliases = row.get("aliases")
            alias_text = (
                f"（{'/'.join(str(a) for a in aliases[:2])}）"
                if isinstance(aliases, list) and aliases
                else ""
            )
            if not summary:
                missing_summary += 1
                marker = "[缺简介]"
            else:
                marker = ""
            grouped.setdefault(kind, []).append(f"{name}{alias_text}{marker}")
        lines.append(
            f"【故事资料】（共 {len(entities)} 条，缺简介 {missing_summary} 条，只读全量索引）"
        )
        for kind, items in grouped.items():
            lines.append(f"- {kind}（{len(items)}）：" + "、".join(items))
    try:
        facts = story_store.list_facts(limit=80)
        if facts:
            fact_lines: list[str] = []
            for f in facts[:16]:
                subj_id = str(f.get("subject_entity_id") or "").strip()
                obj_id = str(f.get("object_entity_id") or "").strip()
                subj = entity_names.get(subj_id, subj_id)
                pred = str(f.get("predicate") or "").strip()
                obj = str(f.get("object_value") or f.get("summary") or entity_names.get(obj_id, obj_id) or "").strip()
                piece = " ".join(p for p in (subj, pred, obj[:36]) if p)
                if piece:
                    fact_lines.append(piece)
            if fact_lines:
                lines.append(f"【已记录事实】（{len(facts)} 条）：" + "；".join(fact_lines))
    except Exception as exc:
        lines.append(f"【已记录事实】读取失败：{exc}")
    try:
        threads = story_store.list_threads(limit=60)
        if threads:
            thread_lines = [
                f"{str(t.get('title') or '').strip()}({t.get('status') or 'open'}"
                + (f",最晚第{t.get('payoff_max_chapter')}章" if t.get("payoff_max_chapter") is not None else "")
                + ")"
                for t in threads[:16]
            ]
            lines.append(f"【故事线与伏笔】（{len(threads)} 条）：" + "；".join(thread_lines))
    except Exception as exc:
        lines.append(f"【故事线与伏笔】读取失败：{exc}")
    return _truncate("\n".join(lines), max_chars)


def _blueprint_section(story_store: Any, *, max_chars: int) -> str:
    service = story_store.blueprint_service()
    lines = ["【蓝图摘要】（只读）"]
    book = service.current("book")
    content = book.get("content") if isinstance(book, Mapping) else {}
    if isinstance(content, Mapping) and content:
        lines.append(f"全书蓝图：{_compact_json(content, max(300, max_chars // 2))}")
    else:
        lines.append("全书蓝图：暂无。")
    outline = service.outline(limit=20)
    items = outline.get("items") if isinstance(outline, Mapping) else []
    if isinstance(items, list) and items:
        for item in items[:20]:
            if not isinstance(item, Mapping):
                continue
            order = item.get("chapter_order")
            title = str(item.get("title") or "").strip()
            goal = str(item.get("goal") or "").strip()
            prefix = f"第{order}章 " if order is not None else ""
            lines.append(f"- {prefix}{title}" + (f"：{goal[:80]}" if goal else ""))
    return _truncate("\n".join(lines), max_chars)


def _continuity_section(
    story_store: Any,
    *,
    chapter_id: str,
    manifest: Mapping[str, Any] | None,
    cognition_gaps: Mapping[str, Any] | None,
    max_chars: int,
) -> str:
    lines = ["【连续性与资源账本】（只读）"]
    if manifest:
        lines.append(f"账本快照：{_compact_json(manifest, max(300, max_chars // 2))}")
    if cognition_gaps:
        lines.append(f"认知差快照：{_compact_json(cognition_gaps, max(200, max_chars // 3))}")
    try:
        payoff = story_store.evaluate_thread_payoff_windows(chapter_id=chapter_id or None)
        if isinstance(payoff, Mapping):
            overdue = int(payoff.get("overdue_count") or 0)
            approaching = int(payoff.get("approaching_count") or 0)
            lines.append(f"伏笔窗口：超期 {overdue}，临近 {approaching}")
            items = payoff.get("items")
            if isinstance(items, list):
                urgent = [
                    str(it.get("title") or "")
                    for it in items
                    if isinstance(it, Mapping) and it.get("urgency_status") in {"overdue", "approaching"}
                ]
                if urgent:
                    lines.append("重点伏笔：" + "、".join(urgent[:10]))
    except Exception as exc:
        lines.append(f"伏笔窗口读取失败：{exc}")
    return _truncate("\n".join(lines), max_chars)


def build_readonly_project_snapshot(
    project_id: str,
    *,
    allowed_tools: Sequence[str],
    story_store: Any,
    query_text: str = "",
    chapter_id: str = "",
    manifest: Mapping[str, Any] | None = None,
    cognition_gaps: Mapping[str, Any] | None = None,
    max_section_chars: int = 3200,
) -> str:
    """Build a strictly permission-gated read-only snapshot for a single project."""
    tool_set = {str(t).strip() for t in allowed_tools if str(t).strip()}
    if not (tool_set & set(READ_ONLY_TOOLS)):
        return ""
    sections: list[str] = [f"当前项目（{project_id}）的只读事实快照（严格按你已授权的读取权限提供）："]
    if "read_chapters" in tool_set:
        try:
            sections.append(
                _chapters_section(
                    story_store,
                    chapter_id=chapter_id,
                    query_text=query_text,
                    max_chars=max_section_chars,
                )
            )
        except Exception as exc:
            sections.append(f"【章节目录】读取失败：{exc}")
    if "read_story_entities" in tool_set:
        try:
            sections.append(_entities_section(story_store, max_chars=max_section_chars))
        except Exception as exc:
            sections.append(f"【故事资料】读取失败：{exc}")
    if "read_blueprint" in tool_set:
        try:
            sections.append(_blueprint_section(story_store, max_chars=max_section_chars))
        except Exception as exc:
            sections.append(f"【蓝图摘要】读取失败：{exc}")
    if "check_continuity" in tool_set:
        try:
            sections.append(
                _continuity_section(
                    story_store,
                    chapter_id=chapter_id,
                    manifest=manifest,
                    cognition_gaps=cognition_gaps,
                    max_chars=max_section_chars,
                )
            )
        except Exception as exc:
            sections.append(f"【连续性与资源账本】读取失败：{exc}")
    return "\n\n".join(sections)
