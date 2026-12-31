"""Author-reviewable StoryIDE context assembly.

Context sources are assembled from the hybrid RAG contract. Every retrieved
note keeps its channel and graph/backlink evidence in the review manifest so
the author can review why a source was included before any author-controlled
write is proposed.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping
import unicodedata

from .agent_memory import AgentMemoryStore
from .scope_projection import visible_projection
from .story_rag import retrieve_story_context
from .story_state import StoryStateError, StoryStateStore, THREAD_NODE_STAGE_LABELS
from .story_knowledge import STORY_ENTRY_DEFINITIONS, normalize_tag
from .story_rule_documents import (
    _canonical_rule_entity_kind,
    extract_story_rule_entry_markdown,
    story_rule_module_for_entity_kind,
)
from .utils import get_note_content, get_notes_by_tag, scan_notes_fast_walk


SCENES = {
    "chapter_generation",
    "relationship_analysis",
    "continuity_review",
    "outline_direction",
}
MAX_CONTEXT_CHARS = 50_000
MIN_CONTEXT_TOKENS = 128
MAX_CONTEXT_TOKENS = 200_000
CONTEXT_BUILDER_VERSION = "0.4.3"


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _short(value: Any, limit: int = 1400) -> str:
    text = _text(value).replace("\x00", "")
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


#: How many earlier chapters get a summary in the `recent_summary` bucket.
#: The bucket holds 10% of the budget (5k chars at the 50k ceiling); at ~300 chars a
#: summary that is ~16 chapters, so 12 keeps richer long-form continuity.
CHAPTER_SUMMARY_WINDOW = 12
#: A summary is a *bounded* statement of what happened, not a second copy of the prose.
CHAPTER_SUMMARY_MAX_CHARS = 320


def _chapter_summary_entry(chapter: Mapping[str, Any], body: str) -> tuple[str, str, str]:
    """Return ``(text, reason, summary_source)`` for one earlier chapter."""

    contract = chapter.get("contract") if isinstance(chapter.get("contract"), Mapping) else {}
    written = _text(contract.get("summary")).strip()
    if written:
        return (
            _short(written, CHAPTER_SUMMARY_MAX_CHARS),
            "作者或 Agent 写下的章节摘要",
            "author_confirmed",
        )

    # 跳过 Markdown 标题：它和 label 重复，占掉摘要额度却不带信息。
    paragraphs = [
        line.strip()
        for line in _text(body).splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not paragraphs:
        return "", "", ""
    head = paragraphs[0]
    tail = paragraphs[-1] if len(paragraphs) > 1 else ""
    budget = CHAPTER_SUMMARY_MAX_CHARS - (len(tail) + 1 if tail else 0)
    digest = head[: max(0, budget)]
    if tail and tail != head:
        digest = f"{digest}…{tail}" if digest else tail
    return (
        _short(digest, CHAPTER_SUMMARY_MAX_CHARS),
        "自动摘录（本章开头与结尾；作者可写 contract.summary 替换）",
        "auto_excerpt",
    )


def _chapter_summary_text(chapter: Mapping[str, Any], body: str) -> tuple[str, str]:
    """Return ``(text, reason)`` for one earlier chapter."""
    text, reason, _source_kind = _chapter_summary_entry(chapter, body)
    return text, reason


def estimate_context_tokens(value: Any) -> int:
    """Estimate provider tokens conservatively without requiring a tokenizer.

    StoryIDE supports arbitrary OpenAI-compatible providers, so a provider
    tokenizer cannot be assumed to be installed locally. East Asian wide/full
    width characters are counted as one token and other characters as roughly
    four characters per token. This is a packing guard, not billing metadata.
    """

    text = _text(value)
    if not text:
        return 0
    weighted = 0.0
    for char in text:
        width = unicodedata.east_asian_width(char)
        weighted += 1.0 if width in {"W", "F"} else 0.25
    return max(1, int(math.ceil(weighted)))


def truncate_context_tokens(value: Any, max_tokens: int) -> str:
    """Truncate text to the conservative local token estimate."""

    text = _text(value)
    if not text or max_tokens <= 0:
        return ""
    if estimate_context_tokens(text) <= max_tokens:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if estimate_context_tokens(text[:middle]) <= max_tokens:
            low = middle
        else:
            high = middle - 1
    return text[:low]


def _fingerprint(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _source(
    source_id: str,
    source_type: str,
    label: str,
    text: str,
    *,
    priority: int,
    reason: str,
    project_id: str,
    path: str = "",
    locator: str = "",
    status: str = "",
    revision_id: str = "",
    summary_source: str = "",
) -> dict[str, Any]:
    item = {
        "source_id": source_id,
        "type": source_type,
        "label": _text(label) or source_id,
        "path": path,
        "locator": locator,
        "revision_id": revision_id,
        "status": status,
        "priority": priority,
        "reason": reason,
        "project_id": project_id,
        "excerpt": _short(text),
        "text": _text(text),
        "content_fingerprint": hashlib.sha256(_text(text).encode("utf-8")).hexdigest(),
        "selected": False,
        "omitted_reason": "",
        "included_chars": 0,
        "included_tokens": 0,
    }
    if summary_source:
        item["summary_source"] = summary_source
    return item


def _entity_source(store: StoryStateStore, entity_id: str, *, priority: int, reason: str) -> dict[str, Any] | None:
    entity = store.get_entity(entity_id)
    if entity is None:
        return None
    aliases = ", ".join(entity.get("aliases") or [])
    text = "\n".join(
        item
        for item in (
            f"类型：{entity.get('kind', '')}",
            f"名称：{entity.get('name', '')}",
            f"别名：{aliases}" if aliases else "",
            f"摘要：{entity.get('summary', '')}" if entity.get("summary") else "",
            f"状态：{entity.get('status', '')}",
        )
        if item
    )
    return _source(
        f"entity:{entity_id}",
        "entity",
        entity.get("name", entity_id),
        text,
        priority=priority,
        reason=reason,
        project_id=store.project_id,
        status=entity.get("status", ""),
    )


def _entity_markdown_entry_source(
    store: StoryStateStore,
    entity_id: str,
    *,
    notes_root: str | Path,
    priority: int,
    reason: str,
) -> dict[str, Any] | None:
    """Resolve one entity to its exact current canonical Markdown entry."""

    entity = store.get_entity(entity_id)
    if entity is None:
        return None
    module = story_rule_module_for_entity_kind(str(entity.get("kind") or ""))
    if module is None:
        return None

    metadata = entity.get("metadata") if isinstance(entity.get("metadata"), Mapping) else {}
    source = metadata.get("story_rule_source") if isinstance(metadata, Mapping) else {}
    source = source if isinstance(source, Mapping) else {}
    stored_module = _text(source.get("module"))
    stored_path = _text(source.get("document_path"))
    expected_path = str((STORY_ENTRY_DEFINITIONS.get(module) or {}).get("path") or "")
    if (stored_module and stored_module != module) or (stored_path and stored_path != expected_path):
        return None
    source_entry_key = _text(source.get("entry_key")) or f"entity:{entity_id}"
    entry = extract_story_rule_entry_markdown(
        notes_root,
        store.project_id,
        module,
        source_entry_key,
    )
    if entry is None:
        return None
    try:
        stored_kind = _canonical_rule_entity_kind(entity.get("kind"))
        entry_kind = _canonical_rule_entity_kind(entry.get("kind"))
    except StoryStateError:
        return None
    if entry_kind != stored_kind or _text(entry.get("name")).casefold() != _text(entity.get("name")).casefold():
        # The Markdown may have changed since its structured identity was last
        # synchronized. Never attach a stale entity's scope verdict to a new
        # or renamed entry.
        return None

    result = _source(
        f"entity:{entity_id}",
        "entity",
        entity.get("name", entity_id),
        entry["text"],
        priority=priority,
        reason=reason,
        project_id=store.project_id,
        path=entry["path"],
        locator=entry["locator"],
        status=entity.get("status", ""),
        revision_id=entry["revision_id"],
    )
    # `_apply_scope` needs this proof to distinguish an identity-bound entry
    # from an unjudgeable free-text rule document. It is stripped before the
    # preview manifest is produced.
    result["record_scoped_document_entry"] = True
    return result


def _event_context(store: StoryStateStore, event: Mapping[str, Any]) -> tuple[str, str, str]:
    occurrence = _text(event.get("occurrence"))
    occurrence_label = "计划中，尚未发生" if occurrence == "planned" else "已发生"
    position = store.get_position(str(event.get("position_id") or "")) if event.get("position_id") else None
    lines = [
        f"事件：{_text(event.get('title')) or '故事事件'}",
        f"发生状态：{occurrence_label}",
        f"故事位置：{position.get('label') if position else '未知'}",
    ]
    if event.get("summary"):
        lines.append(f"摘要：{event['summary']}")
    return str(event.get("title") or "故事事件"), "\n".join(lines), occurrence


def _thread_node_context(store: StoryStateStore, node: Mapping[str, Any]) -> tuple[str, str, str]:
    occurrence = _text(node.get("occurrence"))
    occurrence_label = "计划中，尚未发生" if occurrence == "planned" else "已发生"
    stage = _text(node.get("stage"))
    stage_label = THREAD_NODE_STAGE_LABELS.get(stage, stage or "故事线节点")
    position = store.get_position(str(node.get("position_id") or "")) if node.get("position_id") else None
    lines = [
        f"阶段：{stage_label}",
        f"发生状态：{occurrence_label}",
        f"故事位置：{position.get('label') if position else '未知'}",
    ]
    if node.get("note"):
        lines.append(f"节点备注：{node['note']}")
    # The parent thread is a separate scoped record. Do not copy its title into
    # this node source, where it could bypass a stricter thread-level gate.
    label = f"故事线节点 · {stage_label}"
    return label, "\n".join(lines), occurrence


def _story_sources(
    store: StoryStateStore,
    *,
    query: str,
    scene: str,
    chapter: Mapping[str, Any] | None,
    scope: str,
    at_position_id: str | None = None,
) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    entities = {item["id"]: item for item in store.list_entities(status=None)}
    if chapter:
        from .story_resource_repository import previous_chapter_id_for, project_entity_resources

        prev_chapter_id = previous_chapter_id_for(store, str(chapter["id"]))
        participant_ids = list(chapter.get("participant_entity_ids") or [])
        if chapter.get("pov_entity_id"):
            participant_ids.insert(0, chapter["pov_entity_id"])
        for entity_id in dict.fromkeys(participant_ids):
            entity_source = _entity_source(store, entity_id, priority=20, reason="当前章节视角或参与者")
            if entity_source:
                sources.append(entity_source)
            if scope != "pov":
                ledger = project_entity_resources(
                    store,
                    entity_id=entity_id,
                    up_to_chapter_id=prev_chapter_id,
                )
                if ledger["items"]:
                    entity_row = entities.get(entity_id, {})
                    summary_lines = [
                        f"{item['name']}：{item['value_after'] or item['status_label']}（{item['status_label']}"
                        + (f"，{item['latest_chapter_title']}" if item.get("latest_chapter_title") else "")
                        + "）"
                        for item in ledger["items"][:12]
                    ]
                    sources.append(
                        _source(
                            f"resource_ledger:{entity_id}",
                            "resource_ledger",
                            f"{entity_row.get('name', entity_id)} 动态资源账本",
                            "；".join(summary_lines),
                            priority=17,
                            reason="在场角色截止上一章末的动态资源与伤病快照",
                            project_id=store.project_id,
                            status="active",
                        )
                    )

    # Author-level context must be able to see the current canon,
    # not only entities explicitly linked to the open chapter. Keep the
    # chapter and its linked entities highest priority, then add the rest of
    # the project-scoped entities as traceable sources.
    if scope in {"author", "project"}:
        linked_ids = {
            str(item).strip()
            for item in (
                list(chapter.get("participant_entity_ids") or []) if chapter else []
            )
            if str(item).strip()
        }
        if chapter and chapter.get("pov_entity_id"):
            linked_ids.add(str(chapter["pov_entity_id"]).strip())
        for entity in entities.values():
            if entity.get("status") in {"archived", "deleted"} or entity["id"] in linked_ids:
                continue
            entity_source = _entity_source(
                store,
                entity["id"],
                priority=25,
                reason="项目故事正典",
            )
            if entity_source:
                sources.append(entity_source)

    for fact in store.list_facts():
        if fact.get("status") not in {"active", "confirmed", "open", "proposed"}:
            continue
        subject = entities.get(fact.get("subject_entity_id"), {})
        object_entity = entities.get(fact.get("object_entity_id"), {})
        object_label = object_entity.get("name") or fact.get("object_value") or ""
        text = f"{subject.get('name', '')} {fact.get('predicate', '')} {object_label}"
        if fact.get("notes"):
            text += f"\n备注：{fact['notes']}"
        sources.append(
            _source(
                f"fact:{fact['id']}",
                "fact",
                fact.get("predicate", "事实"),
                text,
                priority=30,
                reason="已记录的故事事实",
                project_id=store.project_id,
                status=fact.get("status", ""),
                revision_id=str(fact.get("revision_id") or ""),
            )
        )

    for relationship in store.list_relationships():
        # K03 片 4：这条关系在**所读的那一幕**是什么状态，决定它算不算现场材料。
        # 只看关系行上的当前投影会在两个方向上都答反：行已被旧接口改成 ended 而那一幕仍在同盟 ⇒ 少给；
        # 行还 active 而那一幕早已决裂 ⇒ 多给。问不到阶段（没有时点的 legacy 基线、区间没覆盖、争议）
        # 时沿用当前投影，但要把"这是沿用不是阶段答案"写进 reason —— 未知不等于"已知就是活跃"。
        status = _text(relationship.get("status"))
        reason = "已记录的故事关系"
        if at_position_id:
            phase = store.relationship_episode_at(relationship["id"], at_position_id=at_position_id)
            phase_status = _text(phase.get("status"))
            # "有没有已发生的那一段"要遍历候选来判，不能读查到的第一条：
            # 同一时点上并排挂着 occurred + planned 两段（状态相同）时，head 是哪一段取决于行序，
            # 按 head 写文案会让同一份材料在两种说法之间漂。
            occurrence = "occurred" if any(
                _text(item.get("occurrence")) == "occurred" for item in (phase.get("candidates") or [])
            ) else _text(phase.get("occurrence"))
            if phase_status == "disputed":
                reason = f"已记录的故事关系（所读那一幕有争议阶段，沿用关系行当前投影 {status}，不替作者挑一答）"
            elif occurrence == "planned":
                # K03 §先测第四条"计划事件不作为既成事实"：`RELATION_STATUSES` 里没有 proposed/confirmed，
                # "还在计划里"只由 occurrence 表达，所以**不能**拿计划阶段改写那一幕的现值 ——
                # 否则一段"作者打算让它在第9幕破裂"的关系会直接被挤出材料，或反过来把没发生的当已发生。
                reason = f"已记录的故事关系（所读那一幕只有计划中的阶段，未当既成事实采用，按关系行当前投影 {status}）"
            elif phase_status and phase_status not in {"unknown", "disputed"}:
                status = phase_status
                reason = f"已记录的故事关系（按所读那一幕已发生的阶段：{status}）"
            else:
                reason = f"已记录的故事关系（所读那一幕问不到阶段，沿用关系行当前投影 {status}）"
        if status not in {"active", "confirmed", "proposed"}:
            continue
        source_entity = entities.get(relationship.get("source_entity_id"), {})
        target_entity = entities.get(relationship.get("target_entity_id"), {})
        text = f"{source_entity.get('name', '')} {relationship.get('relation_type', '')} {target_entity.get('name', '')}"
        sources.append(
            _source(
                f"relationship:{relationship['id']}",
                "relationship",
                relationship.get("relation_type", "关系"),
                text,
                priority=30,
                reason=reason,
                project_id=store.project_id,
                status=status,
                revision_id=str(relationship.get("revision_id") or ""),
            )
        )

    payoff_report = store.evaluate_thread_payoff_windows(
        chapter_id=str(chapter["id"]) if chapter else None
    )
    payoff_by_id = {item["thread_id"]: item for item in payoff_report.get("items", [])}
    for thread in store.list_threads():
        if thread.get("status") in {"open", "active", "proposed"}:
            payoff_info = payoff_by_id.get(thread["id"], {})
            urgency = payoff_info.get("urgency_status", "unscheduled")
            min_ch = payoff_info.get("payoff_min_chapter")
            max_ch = payoff_info.get("payoff_max_chapter")
            priority = 40
            reason = "尚未关闭的故事线或伏笔"
            summary_text = _text(thread.get("summary", ""))
            if urgency == "overdue":
                priority = 12
                reason = f"超期未兑现伏笔（预期第 {max_ch or min_ch} 章前兑现，已超 {payoff_info.get('overdue_by', 0)} 章）"
                summary_text = f"{summary_text} [兑现提醒：{reason}]".strip()
            elif urgency == "approaching":
                priority = 18
                window_label = (
                    f"第 {min_ch}~{max_ch} 章"
                    if min_ch is not None and max_ch is not None
                    else f"第 {max_ch or min_ch} 章前后"
                )
                reason = f"临近兑现伏笔（预计 {window_label} 兑现）"
                summary_text = f"{summary_text} [兑现提醒：{reason}]".strip()
            sources.append(
                _source(
                    f"thread:{thread['id']}",
                    "thread",
                    thread.get("title", "故事线"),
                    summary_text,
                    priority=priority,
                    reason=reason,
                    project_id=store.project_id,
                    status=thread.get("status", ""),
                    revision_id=str(thread.get("revision_id") or ""),
                )
            )
        # K03 author decision: events and storyline nodes are model-context
        # candidates. Their stable record identities let context_prep apply
        # the same cognition/disclosure/evidence scope gate used by other
        # canon sources before any text reaches a model.
        for node in store.list_thread_nodes(thread["id"]):
            label, text, occurrence = _thread_node_context(store, node)
            sources.append(
                _source(
                    f"thread_node:{node['id']}",
                    "thread_node",
                    label,
                    text,
                    priority=42,
                    reason="故事线节点（计划状态与所连事件正文分开）",
                    project_id=store.project_id,
                    status=occurrence,
                    revision_id=str(node.get("revision_id") or ""),
                )
            )

    for event in store.list_events():
        label, text, occurrence = _event_context(store, event)
        sources.append(
            _source(
                f"event:{event['id']}",
                "event",
                label,
                text,
                priority=35,
                reason="已记录的故事事件（计划事件明确标为尚未发生）",
                project_id=store.project_id,
                status=occurrence,
                revision_id=str(event.get("revision_id") or ""),
            )
        )

    if query.strip():
        for result in store.search_story(query, limit=100):
            source_id = f"{result.get('type', 'story')}:{result.get('id', '')}"
            if source_id.endswith(":"):
                continue
            sources.append(
                _source(
                    source_id,
                    result.get("type", "story"),
                    result.get("label", source_id),
                    result.get("summary", result.get("label", "")),
                    priority=45,
                    reason="故事状态检索命中",
                    project_id=store.project_id,
                )
            )
    return sources


def _note_sources(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    query: str,
    scene: str,
    chapter: Mapping[str, Any] | None,
    tag_filters: Iterable[str],
    scope: str,
    rag_context: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    root = Path(notes_root).expanduser().resolve()
    notes, _folders = scan_notes_fast_walk(str(root), include_media=False)
    note_map = {note.get("path", ""): note for note in notes if note.get("type") == "note"}
    sources: list[dict[str, Any]] = []

    if scope in {"author", "project"}:
        for definition in STORY_ENTRY_DEFINITIONS.values():
            path = _text(definition.get("path")).replace("\\", "/")
            if path not in note_map:
                continue
            content = get_note_content(str(root), path) or ""
            sources.append(
                _source(
                    f"note:{path}",
                    "story_document",
                    definition.get("title", Path(path).stem),
                    content,
                    priority=35,
                    reason="项目故事设定文档",
                    project_id=store.project_id,
                    path=path,
                )
            )

    if chapter:
        note_path = _text(chapter.get("note_path")).replace("\\", "/")
        if note_path and note_path in note_map:
            content = get_note_content(str(root), note_path) or ""
            sources.append(
                _source(
                    f"note:{note_path}",
                    "note",
                    chapter.get("title", Path(note_path).stem),
                    content,
                    priority=15,
                    reason="当前章节正文来源",
                    project_id=store.project_id,
                    path=note_path,
                    status=chapter.get("status", ""),
                )
            )

    if chapter:
        # "之前各章"问的是稿件顺序，不是最后改动过哪一篇：这里必须用 `chapter_sequence`，
        # 用 `list_chapters`（`updated_at` 序）的话作者重排一次，前文就随"最近编辑的那篇"漂
        # （实测重排后前文漂成空集，DEV-20260926-019）。
        chapter_list = store.chapter_sequence()
        try:
            current_index = next(index for index, item in enumerate(chapter_list) if item["id"] == chapter["id"])
        except StopIteration:
            current_index = len(chapter_list)
        earlier = chapter_list[:current_index]
        for previous in earlier:
            note_path = _text(previous.get("note_path")).replace("\\", "/")
            if note_path not in note_map:
                continue
            content = get_note_content(str(root), note_path) or ""
            sources.append(
                _source(
                    f"chapter:{previous['id']}",
                    "chapter_text",
                    previous.get("title", Path(note_path).stem),
                    content,
                    priority=50,
                    reason=(
                        "稿件顺序在目标章之前的章节正文"
                        f"（章节状态：{_text(previous.get('status')) or 'unknown'}）"
                    ),
                    project_id=store.project_id,
                    path=note_path,
                    status=previous.get("status", ""),
                )
            )

        # 更早的章节进不了全文，但必须进摘要 —— 否则写到第 100 章时模型只看得到第 99 章。
        # 紧邻的上一章已经有全文（`context_prep` 把它标成 required），不再占摘要额度。
        # 窗口取最近 N 章：`recent_summary` 桶只有 10% 预算，全量摘要会把它撑爆。
        for previous in earlier[-CHAPTER_SUMMARY_WINDOW - 1 : -1]:
            note_path = _text(previous.get("note_path")).replace("\\", "/")
            if note_path not in note_map:
                continue
            content = get_note_content(str(root), note_path) or ""
            summary, summary_reason, summary_source = _chapter_summary_entry(previous, content)
            if not summary:
                continue
            sources.append(
                _source(
                    f"chapter_summary:{previous['id']}",
                    "chapter_summary",
                    previous.get("title", Path(note_path).stem),
                    summary,
                    priority=55,
                    reason=summary_reason,
                    project_id=store.project_id,
                    path=note_path,
                    status=previous.get("status", ""),
                    revision_id=str(previous.get("current_revision_id") or ""),
                    summary_source=summary_source,
                )
            )

    normalized_filters = [normalize_tag(tag) for tag in tag_filters if normalize_tag(tag)]
    for tag in normalized_filters:
        for note in get_notes_by_tag(str(root), tag):
            path = _text(note.get("path")).replace("\\", "/")
            if path not in note_map:
                continue
            content = get_note_content(str(root), path) or ""
            sources.append(
                _source(
                    f"note:{path}",
                    "note",
                    note.get("name", Path(path).stem),
                    content,
                    priority=60,
                    reason=f"标签筛选：{tag}",
                    project_id=store.project_id,
                    path=path,
                )
            )

    if query.strip():
        for result in (rag_context or {}).get("results", []):
            path = _text(result.get("path")).replace("\\", "/")
            if path not in note_map:
                continue
            channels = [str(item) for item in (result.get("channels") or []) if str(item)]
            channel_label = "、".join(channels) if channels else "词法"
            graph_evidence = result.get("graph_evidence") or []
            evidence_lines = [
                f"检索通道：{channel_label}",
                *(
                    f"关联证据：{item.get('edge_type') or item.get('type') or 'graph'}"
                    for item in graph_evidence[:4]
                    if isinstance(item, Mapping)
                ),
            ]
            snippet = str(result.get("snippet", ""))
            start = result.get("snippet_start")
            end = result.get("snippet_end")
            locator = (
                f"{start}-{end}"
                if isinstance(start, int) and isinstance(end, int) and 0 <= start < end
                else "search-snippet"
            )
            source = _source(
                f"note:{path}",
                "note",
                result.get("title", Path(path).stem),
                "\n".join(item for item in (snippet, *evidence_lines) if item),
                priority=70,
                reason=f"混合 RAG 命中：{channel_label}",
                project_id=store.project_id,
                path=path,
                locator=locator,
            )
            source.update(
                {
                    "channels": channels,
                    "context_window_atomic": bool(result.get("context_window_atomic", True)),
                    "document_span_text": snippet,
                    "retrieval_score": result.get("score", 0),
                    "content_fingerprint": str(
                        result.get("content_fingerprint") or source.get("content_fingerprint") or ""
                    ),
                    "graph_evidence": graph_evidence,
                    "lexical_score": result.get("lexical_score", 0),
                    "dense_score": result.get("dense_score", 0),
                    "graph_score": result.get("graph_score", 0),
                }
            )
            sources.append(
                source
            )
    return sources


def _project_inventory(notes_root: str | Path, store: StoryStateStore) -> dict[str, Any]:
    """Return existence/provenance facts for the bounded initial prompt.

    This is deliberately a compact inventory rather than a second copy of the
    canon. Detailed records remain tool-readable and all document fingerprints
    are tied to the current project root.
    """

    root = Path(notes_root).expanduser().resolve()
    documents: dict[str, dict[str, Any]] = {}
    for module, definition in STORY_ENTRY_DEFINITIONS.items():
        relative_path = str(definition.get("path") or "").replace("\\", "/")
        target = (root / relative_path).resolve()
        exists = target.is_file() and root in target.parents
        content = ""
        if exists:
            try:
                content = target.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                content = ""
        documents[module] = {
            "path": relative_path,
            "title": definition.get("title", module),
            "exists": exists,
            "status": "present" if exists else "missing",
            "fingerprint": hashlib.sha256(content.encode("utf-8")).hexdigest() if exists else "",
            "content_length": len(content),
        }

    entities = store.list_entities(status=None)
    relationships = store.list_relationships()
    facts = store.list_facts()
    threads = store.list_threads()
    chapters = store.list_chapters()
    return {
        "documents": documents,
        "entities": {
            "exists": bool(entities),
            "count": len(entities),
            "summary": [{"id": item.get("id"), "kind": item.get("kind"), "name": item.get("name"), "status": item.get("status")} for item in entities[:20]],
        },
        "relationships": {
            "exists": bool(relationships),
            "count": len(relationships),
            "summary": [{"id": item.get("id"), "relation_type": item.get("relation_type"), "status": item.get("status")} for item in relationships[:20]],
        },
        "facts": {"exists": bool(facts), "count": len(facts)},
        "threads": {
            "exists": bool(threads),
            "count": len(threads),
            "summary": [{"id": item.get("id"), "title": item.get("title"), "status": item.get("status")} for item in threads[:20]],
        },
        "chapters": {
            "exists": bool(chapters),
            "count": len(chapters),
            "current": [
                {
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "note_path": item.get("note_path", ""),
                    "revision_id": item.get("current_revision_id"),
                    "status": item.get("status"),
                    "pov_entity_id": item.get("pov_entity_id"),
                    "participant_entity_ids": list(item.get("participant_entity_ids") or []),
                    "contract": dict(item.get("contract") or {}),
                    "content_summary": _short(
                        get_note_content(str(root), str(item.get("note_path") or "")) or "",
                        1_000,
                    ),
                }
                for item in chapters[:20]
            ],
        },
    }


# 旧 `scene` 词表到 §5.2 四类任务的映射：`relationship_analysis` 走检查，
# 因为它要的是一大半对照证据，不是续写现场。
TASK_TYPE_BY_SCENE = {
    "chapter_generation": "continue",
    "continuity_review": "check",
    "outline_direction": "plan",
    "relationship_analysis": "check",
}


def collect_context_candidates(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    scene: str,
    chapter: dict[str, Any] | None,
    query: str = "",
    tag_filters: Iterable[str] = (),
    source_ids: Iterable[str] = (),
    scope: str = "pov",
    story_position_id: str | None = None,
    agent_memory_sources_sink: list[dict[str, Any]] | None = None,
    agent_memory_source_count_sink: list[int] | None = None,
    include_agent_memory_candidates: bool = True,
    include_agent_working_memory_candidates: bool = False,
    agent_memory_sources_override: list[dict[str, Any]] | None = None,
    provider_session_id: str = "",
    allow_agentic_rag: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """发现候选资料 —— **只有一个所有者**。

    §5.1 要求"避免两套选择策略长期并行"，所以候选发现（当前章、故事记录、笔记与标签、RAG、
    Agent 记忆、作者固定来源）全部走这里，`build_context` 与 `context_prep` 都是它的调用方：
    第二个入口若自己再发现一遍，两处就会对"什么算相关"各说一套，而这类分叉只在产物里看得见。
    返回按 `source_id` 合并过的候选（同优先级取最高、理由合并）与本次的检索轨迹。

    `story_position_id` 是**所读的那一幕**：关系要按那一幕的阶段决定算不算现场材料（K03 片 4），
    所以它必须跟发现走，不能只在后面的判定里被用上 —— 那样两个方向都会答反。
    """
    rag_context = retrieve_story_context(
        notes_root,
        store,
        _text(query),
        limit=100,
        include_story_data=False,
        provider_session_id=provider_session_id,
        allow_agentic_rag=allow_agentic_rag,
    )

    candidates: list[dict[str, Any]] = []
    if chapter:
        contract = json.dumps(chapter.get("contract") or {}, ensure_ascii=False, sort_keys=True)
        candidates.append(
            _source(
                f"chapter:{chapter['id']}",
                "chapter",
                chapter.get("title", "当前章节"),
                f"章节状态：{chapter.get('status', '')}\n视角实体：{chapter.get('pov_entity_id') or '未设置'}\n章节契约：{contract}",
                priority=10,
                reason="当前章节契约",
                project_id=store.project_id,
                path=chapter.get("note_path", ""),
                status=chapter.get("status", ""),
            )
        )

    candidates.extend(
        _story_sources(
            store,
            query=_text(query),
            scene=scene,
            chapter=chapter,
            scope=scope,
            at_position_id=_text(story_position_id) or None,
        )
    )
    candidates.extend(
        _note_sources(
            notes_root,
            store,
            query=_text(query),
            scene=scene,
            chapter=chapter,
            tag_filters=tag_filters,
            scope=scope,
            rag_context=rag_context,
        )
    )
    # Agent memory is a separate, lower-trust retrieval channel.  It is
    # project-Agent scoped and may explain working preferences or prior
    # decisions, but it never replaces the current chapter or StoryState
    # canon. The mutable working-memory source can be omitted from durable child
    # tasks while author-confirmed long-term memories remain eligible. The outer
    # packer applies the same provider-derived budget.
    agent_memory = AgentMemoryStore(store)
    if include_agent_memory_candidates:
        memory_sources = (
            [dict(source) for source in agent_memory_sources_override if isinstance(source, Mapping)]
            if agent_memory_sources_override is not None
            else agent_memory.context_sources(
                _text(query),
                limit=8,
                include_working_memory=include_agent_working_memory_candidates,
            )
        )
        memory_source_count = len(memory_sources)
    else:
        # A POV with no resolved reader cannot use any Agent memory. Keep the
        # audit count without reading and hashing the full working-memory file.
        memory_sources = []
        memory_source_count = (
            agent_memory.context_source_count(
                _text(query),
                limit=8,
                include_working_memory=include_agent_working_memory_candidates,
            )
            if agent_memory_source_count_sink is not None
            else 0
        )
    if agent_memory_source_count_sink is not None:
        agent_memory_source_count_sink.append(memory_source_count)
    if agent_memory_sources_sink is not None:
        # Keep an unmodified copy for the core Agent's separately scoped
        # memory channel. The normal author-facing bundle never exposes it.
        agent_memory_sources_sink.extend(dict(source) for source in memory_sources)
    candidates.extend(memory_sources)

    # A source can be discovered through the current chapter, a tag, and RAG
    # at the same time. Keep the highest-priority occurrence and merge the
    # reasons so the manifest explains the decision.
    merged: dict[str, dict[str, Any]] = {}
    for item in candidates:
        source_id = item["source_id"]
        existing = merged.get(source_id)
        if existing is None:
            merged[source_id] = item
        else:
            existing["priority"] = min(existing["priority"], item["priority"])
            reasons = [part for part in (existing.get("reason", ""), item.get("reason", "")) if part]
            existing["reason"] = "；".join(dict.fromkeys(reasons))
            if len(item.get("text", "")) > len(existing.get("text", "")):
                existing["text"] = item["text"]
                existing["excerpt"] = item["excerpt"]

    requested_source_ids = {str(item).strip() for item in source_ids if str(item).strip()}
    pin_report: dict[str, Any] = {"resolved": [], "refused": [], "resolved_via": {}}
    for source_id in sorted(requested_source_ids):
        kind, _, identifier = source_id.partition(":")
        selected_entity = store.get_entity(identifier) if kind == "entity" else None
        selected_entity_module = (
            story_rule_module_for_entity_kind(str(selected_entity.get("kind") or ""))
            if selected_entity
            else None
        )
        if kind == "entity" and selected_entity_module in {"entities", "world_profiles", "world"}:
            # An explicit @/pin of a structured entity carries its one current
            # canonical Markdown entry. Automatic discovery keeps the compact
            # entity summary, so ordinary context retrieval does not balloon.
            pinned = _entity_markdown_entry_source(
                store,
                identifier,
                notes_root=notes_root,
                priority=-1,
                reason="作者固定的故事资料条目",
            )
            if pinned is None:
                # 作者明确 @ 了它，但这份资料今天没有正典 Markdown 条目。
                # 2026-12-02 裁定 A：退回自动发现的那份摘要，并显式标 `summary_fallback`；
                # 静默拒掉（旧行为）等于"作者点名了却什么也没给"。只有在连摘要都没有时才拒。
                fallback = merged.get(source_id)
                if fallback is None:
                    pin_report["refused"].append({"source_id": source_id, "reason": "story_entry_missing_or_stale"})
                    continue
                fallback["priority"] = -1
                fallback["reason"] = "作者固定来源（无全文条目，已按摘要固定）；" + fallback.get("reason", "")
                pin_report["resolved"].append(source_id)
                pin_report["resolved_via"][source_id] = "summary_fallback"
                continue
            merged[source_id] = pinned
            pin_report["resolved"].append(source_id)
            pin_report["resolved_via"][source_id] = "entry"
            continue
        if source_id in merged:
            merged[source_id]["priority"] = -1
            merged[source_id]["reason"] = "作者固定来源；" + merged[source_id].get("reason", "")
            pin_report["resolved"].append(source_id)
            pin_report["resolved_via"][source_id] = "source"
            continue
        if kind == "note":
            path = identifier
            content = get_note_content(str(Path(notes_root).expanduser().resolve()), path)
            if content is None:
                pin_report["refused"].append({"source_id": source_id, "reason": "missing"})
                continue
            merged[source_id] = _source(
                source_id,
                "note",
                Path(path).stem,
                content,
                priority=-1,
                reason="作者固定来源",
                project_id=store.project_id,
                path=path,
            )
            pin_report["resolved"].append(source_id)
            continue
        # 作者点名的结构化资料也要能钉住；新加入的事件与故事线节点走同一解析和范围闸。
        pinned = _story_record_source(
            store,
            kind,
            identifier,
            priority=-1,
            reason="作者固定来源",
            notes_root=notes_root,
        )
        if pinned is None:
            pin_report["refused"].append({"source_id": source_id, "reason": "missing_or_other_project"})
            continue
        merged[source_id] = pinned
        pin_report["resolved"].append(source_id)
    return list(merged.values()), rag_context, pin_report


def _story_record_source(
    store: StoryStateStore,
    kind: str,
    record_id: str,
    *,
    priority: int,
    reason: str,
    notes_root: str | Path | None = None,
) -> dict[str, Any] | None:
    """把一条结构化记录读成候选来源；不存在或不属于本项目就返回 None（不猜）。"""
    record_id = _text(record_id)
    if not record_id:
        return None
    if kind == "blueprint":
        return _blueprint_source(store, record_id, priority=priority, reason=reason)
    if kind == "document":
        return _document_source(
            store, record_id, notes_root=notes_root, priority=priority, reason=reason
        )
    try:
        owner = store.locate_record(kind, record_id)
    except StoryStateError:
        return None
    if owner is None or owner != store.project_id:
        return None
    if kind == "entity":
        return _entity_source(store, record_id, priority=priority, reason=reason)
    if kind == "chapter":
        chapter = store.get_chapter(record_id)
        if chapter is None:
            return None
        return _source(
            f"chapter:{record_id}",
            "chapter",
            chapter.get("title", record_id),
            json.dumps(chapter.get("contract") or {}, ensure_ascii=False),
            priority=priority,
            reason=reason,
            project_id=store.project_id,
            path=chapter.get("note_path", ""),
        )
    readers = {
        "fact": lambda: next((item for item in store.list_facts() if item["id"] == record_id), None),
        "relationship": lambda: store.get_relationship(record_id),
        "event": lambda: store.get_event(record_id),
        "thread": lambda: store.get_thread(record_id),
        "thread_node": lambda: store.get_thread_node(record_id),
    }
    reader = readers.get(kind)
    if reader is None:
        return None
    record = reader()
    if record is None:
        return None
    if kind == "thread_node":
        label, body, _ = _thread_node_context(store, record)
    elif kind == "event":
        label, body, _ = _event_context(store, record)
    else:
        label = str(record.get("title") or record.get("name") or record.get("relation_type") or record.get("predicate") or record_id)
        body = json.dumps(
            {key: value for key, value in record.items() if key not in {"metadata", "evidence"}},
            ensure_ascii=False,
            sort_keys=True,
        )
    return _source(
        f"{kind}:{record_id}",
        kind,
        label,
        body,
        priority=priority,
        reason=reason,
        project_id=store.project_id,
    )


def _blueprint_source(
    store: StoryStateStore, record_id: str, *, priority: int, reason: str
) -> dict[str, Any] | None:
    """Resolve only the current adopted/legacy projection, never a draft or history row."""
    if record_id == "book":
        scope_key = "book"
        label = "本书蓝图"
        chapter = None
    elif record_id.startswith("chapter:"):
        chapter_id = record_id.removeprefix("chapter:").strip()
        if not chapter_id:
            return None
        chapter = store.get_chapter(chapter_id)
        if chapter is None:
            return None
        scope_key = f"chapter:{chapter_id}"
        label = f"{chapter.get('title') or chapter_id}蓝图"
    else:
        return None

    current = store.blueprint_service().current(scope_key)
    alignment = str(current.get("alignment") or "empty")
    if alignment == "empty":
        return None
    snapshot = {
        "alignment": alignment,
        "content_hash": str(current.get("content_hash") or ""),
        "adopted_revision_id": current.get("adopted_revision_id"),
        "chapter_revision_id": current.get("chapter_revision_id"),
        "content": current.get("content") or {},
    }
    revision_id = str(
        current.get("adopted_revision_id") or current.get("chapter_revision_id") or ""
    )
    return _source(
        f"blueprint:{record_id}",
        "blueprint",
        label,
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        priority=priority,
        reason=reason,
        project_id=store.project_id,
        path=str(chapter.get("note_path") or "") if chapter else "",
        status=alignment,
        revision_id=revision_id,
    )


def _document_source(
    store: StoryStateStore,
    document_id: str,
    *,
    notes_root: str | Path | None,
    priority: int,
    reason: str,
) -> dict[str, Any] | None:
    if notes_root is None:
        return None
    from .document_service import DocumentService

    documents = DocumentService(store=store, notes_root=notes_root)
    document = documents.get(document_id)
    if document is None or document.get("trashed_at"):
        return None
    text = documents.read_text(document_id)
    if text is None:
        return None
    fingerprint = documents.current_fingerprint(document_id) or ""
    path = str(document.get("path") or "")
    return _source(
        f"document:{document_id}",
        "document",
        Path(path).stem or document_id,
        text,
        priority=priority,
        reason=reason,
        project_id=store.project_id,
        path=path,
        status="current",
        revision_id=fingerprint,
    )


def _context_source_ids(values: Iterable[str], *, field: str) -> list[str]:
    """Bound author pin/exclude lists before discovery and fingerprinting."""

    if isinstance(values, (str, bytes)):
        raise StoryStateError(f"{field} must be a list of source identifiers")
    try:
        rows = list(values)
    except TypeError as exc:
        raise StoryStateError(f"{field} must be a list of source identifiers") from exc
    if len(rows) > 100:
        raise StoryStateError(f"{field} exceeds 100 source identifiers")
    result: list[str] = []
    for item in rows:
        if not isinstance(item, str):
            raise StoryStateError(f"{field} entries must be strings")
        clean = item.strip()
        if len(clean) > 200:
            raise StoryStateError("context source identifier exceeds 200 characters")
        if clean:
            result.append(clean)
    return list(dict.fromkeys(result))


def build_context(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    scene: str,
    chapter_id: str | None = None,
    query: str = "",
    tag_filters: Iterable[str] = (),
    source_ids: Iterable[str] = (),
    excluded_source_ids: Iterable[str] = (),
    max_chars: int = 12_000,
    max_tokens: int | None = None,
    scope: str = "pov",
    viewer_entity_id: str | None = None,
    story_position_id: str | None = None,
    reader_position_id: str | None = None,
    editor_selection: Mapping[str, Any] | None = None,
    include_agent_memory_sources: bool = False,
    include_agent_working_memory_candidates: bool = False,
    agent_memory_sources_override: list[dict[str, Any]] | None = None,
    provider_session_id: str = "",
    allow_agentic_rag: bool = True,
    allow_blank_chapter: bool = False,
) -> dict[str, Any]:
    """Build a bounded, traceable and author-reviewable ContextBundle."""

    scene = _text(scene)
    if scene not in SCENES:
        raise StoryStateError("unsupported scene")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or not 128 <= max_chars <= MAX_CONTEXT_CHARS:
        raise StoryStateError(f"max_chars must be between 128 and {MAX_CONTEXT_CHARS}")
    if max_tokens is not None and (
        isinstance(max_tokens, bool)
        or not isinstance(max_tokens, int)
        or not MIN_CONTEXT_TOKENS <= max_tokens <= MAX_CONTEXT_TOKENS
    ):
        raise StoryStateError(
            f"max_tokens must be between {MIN_CONTEXT_TOKENS} and {MAX_CONTEXT_TOKENS}"
        )
    scope = _text(scope) or "pov"
    if scope not in {"pov", "author", "project"}:
        raise StoryStateError("unsupported context scope")

    # Keep a replayable description of this visible-input selection beside its
    # fingerprint. Derived narrative results can then distinguish changed
    # context from unchanged source rows without persisting model/provider data.
    tag_filters = list(tag_filters)
    source_ids = _context_source_ids(source_ids, field="source_ids")
    excluded_source_ids = _context_source_ids(excluded_source_ids, field="excluded_source_ids")
    editor_selection = dict(editor_selection) if editor_selection is not None else None

    chapter = store.get_chapter(chapter_id) if chapter_id else None
    if chapter_id and chapter is None:
        raise StoryStateError("chapter not found")

    # 这一条 import 必须在函数里：`context_prep` 在模块级用本模块的发现通道（它拥有打包，
    # 本模块拥有发现），放到文件头会形成循环导入 —— 依赖方向是"适配层 → 服务"，不是反向。
    from .context_prep import prepare_task_context

    agent_memory_sources: list[dict[str, Any]] | None = (
        [] if include_agent_memory_sources else None
    )
    agent_memory_source_count: list[int] | None = (
        [] if include_agent_memory_sources else None
    )
    artifact = prepare_task_context(
        store,
        task_type=TASK_TYPE_BY_SCENE[scene],
        notes_root=str(notes_root),
        chapter_id=chapter["id"] if chapter else None,
        query=_text(query),
        tag_filters=tag_filters,
        purpose="pov_generation" if scope == "pov" else "author_view",
        fixed_source_ids=source_ids,
        excluded_source_ids=excluded_source_ids,
        budget={"max_chars": max_chars, "max_tokens": max_tokens},
        # K06 翻向：这一格从"只换打包"变成"换包里有什么"。
        # `include_scene_window=True` —— 生成场景要的就是章末现场（以前只端上章首）。
        # 这个兼容字段只记录 POV 投影是否适用；无论 scope 如何，全局记录资格始终经过唯一判定。
        editor_selection=editor_selection,
        viewer_entity_id=viewer_entity_id,
        story_position_id=story_position_id,
        reader_position_id=reader_position_id,
        include_scene_window=True,
        allow_blank_chapter=allow_blank_chapter,
        apply_viewer_filter=scope == "pov",
        include_agent_memory_candidates=include_agent_memory_sources,
        include_agent_working_memory_candidates=include_agent_working_memory_candidates,
        agent_memory_sources_override=agent_memory_sources_override,
        agent_memory_sources_sink=agent_memory_sources,
        agent_memory_source_count_sink=agent_memory_source_count,
        provider_session_id=provider_session_id,
        allow_agentic_rag=allow_agentic_rag,
    )
    rag_context = artifact.get("retrieval_source") or {}

    legacy_reasons = {
        "budget": "超出上下文预算",
        "token_budget": "超出上下文 Token 预算",
        "char_ceiling": "超出上下文预算（整块退让）",
        "token_ceiling": "超出上下文 Token 预算（整块退让）",
        "excluded_by_author": "作者排除来源",
        "empty": "内容为空",
        "missing": "固定来源不存在或不属于本项目",
        "missing_or_other_project": "固定来源不存在或不属于本项目",
        "cross_project": "固定来源属于另一个项目",
        # K06 翻向之后这一格会在现役包里出现：兜底文案，真正文案取判定给的 detail
        "scope": "范围判定挡下",
    }

    def _legacy_row(row: Mapping[str, Any], *, kept: bool) -> dict[str, Any]:
        reason_code = str(row.get("reason") or "") if not kept else ""
        return {
            "source_id": row["source_id"],
            "type": row.get("type", ""),
            "label": row.get("label", ""),
            "path": row.get("path", ""),
            "locator": row.get("locator", ""),
            "status": row.get("status", ""),
            "priority": row.get("priority") if row.get("priority") is not None else 99,
            "reason": row.get("reason", "") if kept else str(row.get("detail") or row.get("reason", "")),
            "project_id": row.get("project_id") or store.project_id,
            "excerpt": row.get("excerpt", "") if kept else "",
            "content_fingerprint": row.get("content_fingerprint", ""),
            "revision_id": row.get("revision_id", "") if kept else "",
            "selected": kept,
            # 机器码与给人看的那句分开给：旧字段只有中文文案，判据要么按文案比（一改文案就碎），
            # 要么把码原样端出去（作者对着 `scope` 猜）。两个字段各管一头。
            "omitted_code": "" if kept else reason_code,
            # 范围判定那一格要说判定给的理由（"没被标过知道"与"作者标过他不知道"不是一回事），
            # 只回一个机器码等于让作者对着 `scope` 猜
            "omitted_reason": ""
            if kept
            else (
                str(row.get("detail") or legacy_reasons["scope"])
                if reason_code == "scope"
                else legacy_reasons.get(reason_code, reason_code)
            ),
            "included_chars": int(row.get("included_chars") or 0),
            "included_tokens": int(row.get("included_tokens") or 0),
            "required": bool(row.get("required", False)),
            "requested_as": row.get("requested_as"),
            # 新层才有的信息，旧键之上叠加（旧消费者读不到也不影响）
            "bucket": row.get("bucket", ""),
            "relevance": int(row.get("relevance") or 0),
            "proximity": int(row.get("proximity") or 0),
            "authority": int(row.get("authority") or 0),
            "borrowed": bool(row.get("borrowed", False)),
            "partial": bool(row.get("partial", False)),
            "missing_range": row.get("missing_range"),
            "atomic": bool(row.get("atomic", False)),
            # 这一行里嵌着的、被同一判定裁掉的别条记录数：不发出去的那几块也要能从清单上看见
            "embedded_withheld": int(row.get("embedded_withheld") or 0),
            "merged_source_ids": list(row.get("merged_source_ids") or []),
            **({"summary_source": str(row["summary_source"])} if row.get("summary_source") else {}),
        }

    manifest = [_legacy_row(row, kept=True) for row in artifact["included"]] + [
        _legacy_row(row, kept=False) for row in artifact["omitted"]
    ]
    manifest.sort(key=lambda row: (int(row["priority"]), str(row["source_id"])))
    visible_sources = [
        {
            "source_id": row["source_id"],
            "type": row["type"],
            "label": row["label"],
            "path": row["path"],
            "locator": row["locator"],
            "excerpt": row["excerpt"],
            "content_fingerprint": row["content_fingerprint"],
            "revision_id": row.get("revision_id", ""),
            "project_id": row["project_id"],
        }
        for row in manifest
    ]
    model_input = str(artifact["model_input"])
    # DEC-004（`#DEV-20260927-033` 把"产出可见投影并只对投影算指纹"判给打包层）：
    # 原先这里把**整份原始 manifest**喂进哈希，被挡那些行的 `content_fingerprint` 就是
    # 被挡正文自己的 sha256（实测：只改视角读不到的那条事实，`model_input` 一字不变而 `fingerprint` 变了）。
    # 现在哈希的对象与送出去的材料是同一份投影；规则本体在 `#backend/scope_projection.py`，
    # 网关那一道幂等校验共用它，不各写一遍。
    visible_manifest = sorted(
        visible_projection(manifest),
        key=lambda row: (
            str(row.get("source_id") or ""),
            str(row.get("type") or ""),
            str(row.get("omitted_reason") or ""),
            bool(row.get("selected")),
            int(row.get("included_chars") or 0),
            int(row.get("included_tokens") or 0),
        ),
    )
    model_input_fingerprint = hashlib.sha256(model_input.encode("utf-8")).hexdigest()
    fingerprint = _fingerprint(
        {
            "project_id": store.project_id,
            "scene": scene,
            "chapter_id": chapter_id or "",
            "chapter_revision_id": (chapter or {}).get("current_revision_id", ""),
            "query": _text(query),
            "tag_filters": sorted(normalize_tag(tag) for tag in tag_filters if normalize_tag(tag)),
            "scope": scope,
            # The source manifest explains which candidates were selected, but it is not
            # itself the final payload. Bind the exact packed bytes as well so narrative
            # freshness and downstream consumers cannot stay fresh when a formatter,
            # adapter, or packer changes model_input without changing those rows.
            "model_input_fingerprint": model_input_fingerprint,
            # DEC-004：模型侧指纹不能把作者请求的原始固定/排除 ID 当输入。
            # 隐藏记录的 ID 即使只进入哈希，也会通过指纹差异形成侧信道；可见来源变化已由下面
            # 的裁后 manifest 绑定，完整作者请求则由 context_prep 的 preparation_id 记录。
            # 检索那三样是**裁之前**的产物（RAG 的 `input_fingerprint` 是对整份语料算的，
            # 含视角读不到的那些块）⇒ 按 DEC-004 不许进模型侧投影的哈希输入。
            # 可见材料变了照样会改下面的 `manifest`，K05/K07 的修订失效判据不依赖这一项。
            "manifest": [
                (
                    # 摘过身份的那几行没有 `source_id` / 指纹了 —— 这正是"投影与哈希同一份材料"的意思
                    row.get("source_id", ""),
                    row.get("type", ""),
                    row.get("content_fingerprint", ""),
                    row.get("revision_id", ""),
                    bool(row.get("selected", False)),
                    int(row.get("included_chars") or 0),
                    int(row.get("included_tokens") or 0),
                    row.get("omitted_reason", ""),
                )
                for row in visible_manifest
            ],
        }
    )
    return {
        "project_id": store.project_id,
        "scene": scene,
        "chapter_id": chapter_id or "",
        "scope": scope,
        "builder_version": CONTEXT_BUILDER_VERSION,
        "context_options": {
            **({"allow_blank_chapter": True} if allow_blank_chapter else {}),
            "scene": scene,
            "chapter_id": chapter_id or None,
            "query": _text(query),
            "tag_filters": tag_filters,
            "source_ids": source_ids,
            "excluded_source_ids": excluded_source_ids,
            "max_chars": max_chars,
            "max_tokens": max_tokens,
            "scope": scope,
            "viewer_entity_id": viewer_entity_id,
            "story_position_id": story_position_id,
            "reader_position_id": reader_position_id or story_position_id,
            "editor_selection": editor_selection,
            "include_agent_working_memory_candidates": include_agent_working_memory_candidates,
        },
        "retrieval_mode": rag_context.get("retrieval_mode", "hybrid"),
        "provider_status": rag_context.get("provider_status", "offline"),
        "retrieval": rag_context.get("trace", {}),
        "retrieval_index": rag_context.get("index", {}),
        "reranker": rag_context.get("reranker", {}),
        "graph_result_count": len(rag_context.get("graph_results", [])),
        "project_summary": _project_inventory(notes_root, store),
        "fingerprint": fingerprint,
        "model_input_fingerprint": model_input_fingerprint,
        "manifest": manifest,
        "visible_sources": visible_sources,
        "model_input": model_input,
        "budget": {
            "max_chars": max_chars,
            "used_chars": len(model_input),
            "max_tokens": max_tokens,
            "used_tokens": estimate_context_tokens(model_input),
            "candidate_count": len(manifest),
            "selected_count": sum(1 for row in manifest if row["selected"]),
            "omitted_count": sum(1 for row in manifest if row["omitted_reason"]),
            # 旧键之上新增的分桶账：作者视图与 K05 的缺口判定读这一份
            "buckets": artifact["budget"]["buckets"],
            "packable_chars": artifact["budget"]["packable_chars"],
            "reserved_chars": artifact["budget"]["reserved_chars"],
            "borrowed_rows": artifact["budget"]["borrowed_rows"],
            "unused_chars": artifact["budget"]["unused_chars"],
            "estimated": True,
        },
        "coverage_gaps": artifact["coverage_gaps"],
        "pins": artifact.get("pins", {"resolved": [], "refused": []}),
        "context_prep_version": artifact["policy_version"],
        "preparation_id": artifact["preparation_id"],
        # 适配层今天只换了"怎么打包"，没换"包里有什么"。这两格翻向排在 K06，
        # 先把没翻这件事写进产物：不然作者只能读 manifest 猜是不是又漏了一层。
        "scene_window_included": artifact["request"]["include_scene_window"],
        "viewer_filter_applied": artifact["viewer_filter_applied"],
        # 这次到底用了谁的钥匙、钥匙是从哪来的：POV 档被降级成作者范围读时，消费方要看这一格
        "purpose_applied": artifact["purpose_applied"],
        "viewer_entity_id": artifact["viewer_entity_id"],
        "viewer_entity_source": artifact["viewer_entity_source"],
        "partial_count": sum(1 for row in manifest if row["partial"]),
        **(
            {"_agent_memory_sources": agent_memory_sources}
            if agent_memory_sources is not None
            else {}
        ),
        **(
            {"_agent_memory_source_count": agent_memory_source_count[0]}
            if agent_memory_source_count
            else {}
        ),
    }
