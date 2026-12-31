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

from .agent_context_compaction import split_history_for_projection
from .agent_context_policy import ContextPolicyError, resolve_context_policy
from .scope_projection import belief_projection_text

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
    "blind_reader_review": "盲读审稿",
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


def _estimate_tokens(text: str) -> int:
    return max(1, len(str(text or "")) // 3) if text else 0


def snapshot_section_limit(context_window: int | None) -> int:
    """Scale per-section snapshot character limit based on the model's context window."""
    if not isinstance(context_window, int) or isinstance(context_window, bool) or context_window <= 32_768:
        return 2600
    if context_window <= 65_536:
        return 6000
    if context_window <= 131_072:
        return 12_000
    return 24_000


def compact_actor_messages(
    system_prompt: str,
    history_messages: Sequence[Mapping[str, Any]],
    *,
    context_window: int | None,
    max_output_tokens: int | None = None,
    provider: str = "",
    model: str = "",
    force: bool = False,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Build standard multi-turn messages with lightweight in-memory auto-compaction.

    Never reads or mutates any session DB ``context_checkpoint``. When total
    estimated tokens exceed the resolved policy threshold (or ``force=True``),
    older conversational turns are deterministically condensed into a single
    leading summary message while preserving ``system_prompt`` and recent turns.
    """
    clean_history: list[dict[str, str]] = []
    for item in history_messages:
        if not isinstance(item, Mapping):
            continue
        role = str(item.get("role") or "user").strip().lower()
        if role == "system":
            continue
        if role not in {"user", "assistant"}:
            role = "user"
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        clean_history.append({"role": role, "content": content})

    if not clean_history:
        clean_history = [{"role": "user", "content": "请先发表你的开场观点或行动。"}]

    sys_text = str(system_prompt or "").strip()
    system_tokens = _estimate_tokens(sys_text)
    history_tokens = sum(_estimate_tokens(m["content"]) for m in clean_history)
    tokens_before = system_tokens + history_tokens

    trigger_threshold: int | None = None
    keep_recent_tokens = 20_000
    if isinstance(context_window, int) and not isinstance(context_window, bool) and context_window > 0:
        try:
            policy = resolve_context_policy(
                context_window,
                output_tokens=max_output_tokens,
                provider=provider,
                model=model,
            )
            trigger_threshold = policy.trigger_threshold
            keep_recent_tokens = policy.keep_recent_tokens
        except ContextPolicyError:
            reserve = max(256, min(max_output_tokens or 512, context_window // 3))
            trigger_threshold = max(256, context_window - reserve - 128)
            keep_recent_tokens = max(256, trigger_threshold // 2)

    should_compact = force or (trigger_threshold is not None and tokens_before > trigger_threshold)
    if not should_compact or len(clean_history) <= 1:
        msgs: list[dict[str, str]] = []
        if sys_text:
            msgs.append({"role": "system", "content": sys_text})
        msgs.extend(clean_history)
        return msgs, {
            "compacted": False,
            "dropped_count": 0,
            "estimated_tokens_before": tokens_before,
            "estimated_tokens_after": tokens_before,
            "trigger_threshold": trigger_threshold,
        }

    # Reserve room for system prompt + summary block; keep at least the latest turn.
    budget_for_recent = (
        max(256, min(keep_recent_tokens, max(256, int((trigger_threshold - system_tokens) * 0.55))))
        if trigger_threshold is not None
        else max(256, history_tokens // 2)
    )
    if force and trigger_threshold is None:
        budget_for_recent = max(128, history_tokens // 2)

    older, recent = split_history_for_projection(clean_history, keep_recent_tokens=budget_for_recent)
    if not older and len(clean_history) > 1:
        # Force mode or oversized recent turns: keep at least the last message verbatim.
        older = clean_history[:-1]
        recent = clean_history[-1:]

    summary_budget_chars = max(320, min(3200, (max(256, (trigger_threshold or 4096) - system_tokens - budget_for_recent)) * 2))
    per_line_limit = max(60, min(220, summary_budget_chars // max(1, len(older))))
    digest_lines: list[str] = []
    used_chars = 0
    for idx, msg in enumerate(older, start=1):
        snippet = " ".join(msg["content"].split())
        if len(snippet) > per_line_limit:
            snippet = snippet[:per_line_limit] + "…"
        line = f"{idx}. [{msg['role']}] {snippet}"
        if used_chars + len(line) > summary_budget_chars and digest_lines:
            digest_lines.append(f"…（另有 {len(older) - idx + 1} 条较早消息已折叠）")
            break
        digest_lines.append(line)
        used_chars += len(line) + 1

    summary_msg = {
        "role": "user",
        "content": "【较早群聊历史自动摘要（内存压缩，仅本轮使用）】\n" + "\n".join(digest_lines),
    }
    compacted: list[dict[str, str]] = []
    if sys_text:
        compacted.append({"role": "system", "content": sys_text})
    compacted.append(summary_msg)
    for item in recent:
        compacted.append({"role": str(item.get("role") or "user"), "content": str(item.get("content") or "")})

    tokens_after = sum(_estimate_tokens(m["content"]) for m in compacted)
    return compacted, {
        "compacted": True,
        "dropped_count": len(older),
        "estimated_tokens_before": tokens_before,
        "estimated_tokens_after": tokens_after,
        "trigger_threshold": trigger_threshold,
    }


def _pov_record_verdict(
    story_store: Any,
    *,
    record_type: str,
    record_id: str,
    viewer_entity_id: str,
    story_position_id: str,
) -> Mapping[str, Any] | None:
    """Resolve POV scope via ``story_store.record_scope``. Returns ``None`` on fail-closed."""
    scope_fn = getattr(story_store, "record_scope", None)
    if not callable(scope_fn) or not record_id:
        return None
    try:
        verdict = scope_fn(
            record_type=record_type,
            record_id=record_id,
            viewer_entity_id=viewer_entity_id,
            at_position_id=story_position_id or None,
            reader_position_id=story_position_id or None,
        )
        return verdict if isinstance(verdict, Mapping) else None
    except Exception:
        return None


def _resolve_story_position_id(story_store: Any, chapter_id: str) -> str:
    if not chapter_id:
        return ""
    getter = getattr(story_store, "get_chapter", None)
    if callable(getter):
        try:
            chapter = getter(chapter_id)
            if isinstance(chapter, Mapping):
                for key in ("story_position_id", "position_id", "timeline_position_id"):
                    val = str(chapter.get(key) or "").strip()
                    if val:
                        return val
        except Exception:
            pass
    return ""


def _chapters_section(
    story_store: Any,
    *,
    chapter_id: str,
    query_text: str,
    max_chars: int,
    viewer_entity_id: str = "",
    story_position_id: str = "",
) -> str:
    rows = story_store.list_chapters()
    if not rows:
        return "【章节目录】当前项目暂无章节。"
    is_pov = bool(viewer_entity_id)
    scope_available = callable(getattr(story_store, "record_scope", None)) if is_pov else True
    lines = [
        f"【章节目录】（共 {len(rows)} 章，{'POV 视角受限只读' if is_pov else '只读'}）"
    ]
    if is_pov and not scope_available:
        lines.append("（未能解析角色视角安全范围，已按失败关闭原则隐藏章节合同与正文内容，仅列公开章节标题。）")
    query_lower = (query_text or "").lower()
    excerpts: list[str] = []
    withheld_count = 0
    for idx, row in enumerate(rows, start=1):
        cid = str(row.get("id") or "")
        title = str(row.get("title") or row.get("note_path") or cid).strip()
        path = str(row.get("note_path") or "").strip()
        status = str(row.get("status") or "").strip()
        if is_pov:
            if not scope_available:
                lines.append(f"{idx}. {title}（id={cid}）")
                continue
            verdict = _pov_record_verdict(
                story_store,
                record_type="chapter",
                record_id=cid,
                viewer_entity_id=viewer_entity_id,
                story_position_id=story_position_id,
            )
            if not verdict or not verdict.get("allowed"):
                withheld_count += 1
                continue
            lines.append(f"{idx}. {title}（id={cid}，路径={path}，状态={status or '未标'}）")
            content = str(row.get("content") or "").strip()
            if content and ((chapter_id and cid == chapter_id) or (title and title.lower() in query_lower)):
                excerpts.append(f"《{title}》摘录：{_truncate(content, max(200, max_chars // 2))}")
            continue
        contract_summary = _summarize_contract(row.get("contract"))
        meta = f"{idx}. {title}（id={cid}，路径={path}，状态={status or '未标'}）"
        if contract_summary:
            meta += f" — {contract_summary}"
        lines.append(meta)
        content = str(row.get("content") or "").strip()
        if content and ((chapter_id and cid == chapter_id) or (title and title.lower() in query_lower)):
            excerpts.append(f"《{title}》摘录：{_truncate(content, max(200, max_chars // 2))}")
    if withheld_count:
        lines.append(f"（另有 {withheld_count} 章超出当前角色认知时点，已按 POV 防剧透隐藏。）")
    if excerpts:
        lines.extend(excerpts[:2])
    return _truncate("\n".join(lines), max_chars)


def _entities_section(
    story_store: Any,
    *,
    max_chars: int,
    viewer_entity_id: str = "",
    story_position_id: str = "",
) -> str:
    is_pov = bool(viewer_entity_id)
    if is_pov and not callable(getattr(story_store, "record_scope", None)):
        return "【故事资料】未能解析角色视角安全范围，已按失败关闭原则隐藏设定档案、事实与伏笔。"
    lines: list[str] = []
    entity_names: dict[str, str] = {}
    entities = story_store.list_entities(limit=120)
    visible_entities: list[Mapping[str, Any]] = []
    withheld_entities = 0
    for row in entities:
        if is_pov:
            verdict = _pov_record_verdict(
                story_store,
                record_type="entity",
                record_id=str(row.get("id") or ""),
                viewer_entity_id=viewer_entity_id,
                story_position_id=story_position_id,
            )
            if not verdict or not verdict.get("allowed"):
                withheld_entities += 1
                continue
        visible_entities.append(row)
    if not visible_entities:
        lines.append("【故事资料】当前视角暂无可见实体档案。")
    else:
        grouped: dict[str, list[str]] = {}
        missing_summary = 0
        for row in visible_entities:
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
        header_note = "POV 可见索引" if is_pov else "只读全量索引"
        lines.append(
            f"【故事资料】（共 {len(visible_entities)} 条，缺简介 {missing_summary} 条，{header_note}）"
        )
        for kind, items in grouped.items():
            lines.append(f"- {kind}（{len(items)}）：" + "、".join(items))
    if withheld_entities:
        lines.append(f"（另有 {withheld_entities} 条实体超出当前角色认知范围，已隐藏。）")
    try:
        facts = story_store.list_facts(limit=80)
        if facts:
            fact_lines: list[str] = []
            withheld_facts = 0
            for f in facts[:32 if not is_pov else 80]:
                if is_pov:
                    fid = str(f.get("id") or "").strip()
                    verdict = _pov_record_verdict(
                        story_store,
                        record_type="fact",
                        record_id=fid,
                        viewer_entity_id=viewer_entity_id,
                        story_position_id=story_position_id,
                    )
                    if not verdict or not verdict.get("allowed"):
                        withheld_facts += 1
                        continue
                    subj_id = str(f.get("subject_entity_id") or "").strip()
                    obj_id = str(f.get("object_entity_id") or "").strip()
                    subj = entity_names.get(subj_id, subj_id)
                    pred = str(f.get("predicate") or "").strip()
                    obj = str(f.get("object_value") or f.get("summary") or entity_names.get(obj_id, obj_id) or "").strip()
                    canonical = " ".join(p for p in (subj, pred, obj) if p)
                    projection = belief_projection_text(canonical, verdict, record_type="fact")
                    if projection is None:
                        withheld_facts += 1
                        continue
                    label, body = projection
                    fact_lines.append(f"[{label}] {body.splitlines()[-1][:120]}")
                    continue
                subj_id = str(f.get("subject_entity_id") or "").strip()
                obj_id = str(f.get("object_entity_id") or "").strip()
                subj = entity_names.get(subj_id, subj_id)
                pred = str(f.get("predicate") or "").strip()
                obj = str(f.get("object_value") or f.get("summary") or entity_names.get(obj_id, obj_id) or "").strip()
                piece = " ".join(p for p in (subj, pred, obj[:36]) if p)
                if piece:
                    fact_lines.append(piece)
            if fact_lines:
                lines.append(
                    f"【{'角色认知事实' if is_pov else '已记录事实'}】（{len(fact_lines) if is_pov else len(facts)} 条）："
                    + "；".join(fact_lines[:16 if not is_pov else 24])
                )
            if withheld_facts:
                lines.append(f"（另有 {withheld_facts} 条事实未向当前角色披露，已按 POV 防剧透隐藏。）")
    except Exception as exc:
        lines.append(f"【已记录事实】读取失败：{exc}")
    try:
        threads = story_store.list_threads(limit=60)
        if threads:
            thread_lines: list[str] = []
            withheld_threads = 0
            for t in threads[:16 if not is_pov else 60]:
                if is_pov:
                    tid = str(t.get("id") or "").strip()
                    verdict = _pov_record_verdict(
                        story_store,
                        record_type="thread",
                        record_id=tid,
                        viewer_entity_id=viewer_entity_id,
                        story_position_id=story_position_id,
                    )
                    if not verdict or not verdict.get("allowed"):
                        withheld_threads += 1
                        continue
                    canonical = " ".join(
                        p for p in (str(t.get("title") or "").strip(), str(t.get("summary") or "").strip()) if p
                    )
                    projection = belief_projection_text(canonical, verdict, record_type="thread")
                    if projection is None:
                        withheld_threads += 1
                        continue
                    label, body = projection
                    thread_lines.append(f"[{label}] {body.splitlines()[-1][:100]}")
                    continue
                thread_lines.append(
                    f"{str(t.get('title') or '').strip()}({t.get('status') or 'open'}"
                    + (f",最晚第{t.get('payoff_max_chapter')}章" if t.get("payoff_max_chapter") is not None else "")
                    + ")"
                )
            if thread_lines:
                lines.append(
                    f"【{'角色已知线索' if is_pov else '故事线与伏笔'}】（{len(thread_lines) if is_pov else len(threads)} 条）："
                    + "；".join(thread_lines)
                )
            if withheld_threads:
                lines.append(f"（另有 {withheld_threads} 条线索未向当前角色披露，已隐藏。）")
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
    max_section_chars: int | None = None,
    context_window: int | None = None,
    viewer_entity_id: str = "",
    story_position_id: str = "",
) -> str:
    """Build a strictly permission-gated (and POV-projected when bound to an entity) read-only snapshot."""
    tool_set = {str(t).strip() for t in allowed_tools if str(t).strip()}
    if not (tool_set & set(READ_ONLY_TOOLS)):
        return ""
    effective_limit = (
        int(max_section_chars)
        if max_section_chars is not None
        else (snapshot_section_limit(context_window) if context_window is not None else 3200)
    )
    clean_viewer = str(viewer_entity_id or "").strip()
    resolved_position = (
        str(story_position_id or "").strip()
        or (_resolve_story_position_id(story_store, chapter_id) if clean_viewer else "")
    )
    scope_label = "（严格按角色 POV 视角投影与防剧透过滤）" if clean_viewer else "（严格按你已授权的读取权限提供）"
    sections: list[str] = [f"当前项目（{project_id}）的只读事实快照{scope_label}："]
    if "read_chapters" in tool_set:
        try:
            sections.append(
                _chapters_section(
                    story_store,
                    chapter_id=chapter_id,
                    query_text=query_text,
                    max_chars=effective_limit,
                    viewer_entity_id=clean_viewer,
                    story_position_id=resolved_position,
                )
            )
        except Exception as exc:
            sections.append(f"【章节目录】读取失败：{exc}")
    if "read_story_entities" in tool_set:
        try:
            sections.append(
                _entities_section(
                    story_store,
                    max_chars=effective_limit,
                    viewer_entity_id=clean_viewer,
                    story_position_id=resolved_position,
                )
            )
        except Exception as exc:
            sections.append(f"【故事资料】读取失败：{exc}")
    if "read_blueprint" in tool_set:
        if clean_viewer:
            sections.append("【蓝图摘要】已按角色 POV 视角隐藏（防止未来情节剧透）。")
        else:
            try:
                sections.append(_blueprint_section(story_store, max_chars=effective_limit))
            except Exception as exc:
                sections.append(f"【蓝图摘要】读取失败：{exc}")
    if "check_continuity" in tool_set:
        if clean_viewer:
            sections.append("【连续性与资源账本】已按角色 POV 视角隐藏全局伏笔与他方资源账本。")
        else:
            try:
                sections.append(
                    _continuity_section(
                        story_store,
                        chapter_id=chapter_id,
                        manifest=manifest,
                        cognition_gaps=cognition_gaps,
                        max_chars=effective_limit,
                    )
                )
            except Exception as exc:
                sections.append(f"【连续性与资源账本】读取失败：{exc}")
    return "\n\n".join(sections)
