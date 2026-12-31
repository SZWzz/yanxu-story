"""K05 §5.1：唯一的任务上下文准备入口。

这里解决的是"两套选择策略并行"这一格：`context_builder.build_context` 今天只有一根
全局预算和一张固定优先级表，同优先级谁先入选由 `source_id` 的字典序决定（K01 的 C01/C03/C04）。
本模块按 §5.2 的八步重做选择与打包，产物就是"真正发给模型的那一版"；
旧入口往后转成调用这里的适配层，而不是与本模块各算一套。

三条不变量：
1. 过滤发生在模型接触内容之前 —— 被范围判定排除的资料**不进包、不回显正文**；
2. 必需项放不下时报缺口，不静默截断，也不把截断标成全文；
3. 指纹绑定版本、任务参数、策略版本与最终内容 —— 预览与实际执行是同一件产物。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from .agent_memory import MEMORY_SOURCE_TYPES, partition_memory_sources
from .project_text import inside_hidden_path, project_free_text_paths
from .context_builder import (
    collect_context_candidates,
    estimate_context_tokens,
    truncate_context_tokens,
)
from .story_state import COGNITION_BEARING_RECORD_TYPES, StoryStateError, StoryStateStore
from .scope_projection import belief_projection_text
from .utils import EMBEDDED_MARKER_RE, get_note_content

CONTEXT_POLICY_VERSION = "k05.3"

# 模型块之间的分隔；包内计数与最终拼接共用同一个常量，避免"算的是两份账"。
BLOCK_SEPARATOR = "\n\n"

# `prepare_task_context` 真正的入参名。产物里的 `request` 是规范化回显（多带 project_id
# 这类派生字段），所以重放预览时必须按这张表筛，否则会把回显字段当参数喂回去。
REQUEST_PARAMETERS = frozenset(
    {
        "task_type",
        "notes_root",
        "chapter_id",
        "session_chapter_id",
        "selection",
        "query",
        "tag_filters",
        "include_scene_window",
        "allow_blank_chapter",
        "apply_viewer_filter",
        "story_position_id",
        "reader_position_id",
        "viewer_entity_id",
        "purpose",
        "author_request",
        "fixed_source_ids",
        "excluded_source_ids",
        "editor_selection",
        "budget",
    }
)

# 四类任务各有一套额度（§5.2 第 5 步）。**不能一套固定优先级包办**：
# 续写要的是章末现场，检查要的是一大半证据，规划要摘要与约束。
TASK_BUDGETS: dict[str, dict[str, float]] = {
    "continue": {"current_text": 0.45, "constraints": 0.18, "evidence": 0.22, "recent_summary": 0.10, "memory": 0.05},
    "rewrite": {"current_text": 0.55, "constraints": 0.15, "evidence": 0.20, "recent_summary": 0.05, "memory": 0.05},
    "check": {"current_text": 0.25, "constraints": 0.15, "evidence": 0.45, "recent_summary": 0.10, "memory": 0.05},
    "plan": {"current_text": 0.20, "constraints": 0.25, "evidence": 0.30, "recent_summary": 0.20, "memory": 0.05},
}
TASK_TYPES = tuple(TASK_BUDGETS)
PURPOSES = ("pov_generation", "author_view")
BUCKETS = ("current_text", "constraints", "evidence", "recent_summary", "memory")
# 排序键的**声明**：`source_id` 只能站在最后一格当兜底 tie-break，不能替内容决定优先级。
# `required` 站在最前一格：作者点名的材料与章末现场必须先落地，系统召回的其余材料才按
# 桶/邻近/相关度排。这不是新发明 —— §5.2 第 6 步要求"以完整段落/事件/断言打包"，
# 而必需项排在召回材料之后就会发生"作者指定的那条断言被切成半条"（夹具实测：
# 3000 字预算下 pin 住的关系被截到 200 字），那既不是完整断言，也不是"不挤掉指定必需项"。
RANKING_KEYS = ("required", "bucket", "proximity", "relevance", "authority", "source_id")
OUTPUT_RESERVE_RATIO = 0.08
CONTINUATION_TAIL_CHARS = 1200
REWRITE_WINDOW_CHARS = 1600
MAX_CONTINUATION_TAIL_CHARS = 3200
MAX_REWRITE_WINDOW_CHARS = 3600
AUTHORITY = {
    "chapter": 4,
    "chapter_text": 3,
    # 作者在编辑器里点选的那一段：它由作者指着说话，权威性跟着正文走，
    # 而且它是一条**要登记、要占预算**的来源（见 `#_editor_selection_candidate`）。
    "editor_selection": 4,
    "fact": 3,
    "relationship": 3,
    "relationship_episode": 3,
    "entity": 3,
    "event": 2,
    "thread": 2,
    "thread_node": 2,
    "note": 2,
    "agent_short_term_memory": 1,
    "agent_memory": 1,
}


class ContextRequestError(StoryStateError):
    """请求本身不成立（目标、版本、预算、跨项目）。"""


def _text(value: Any) -> str:
    return str(value or "").strip()


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _fingerprint(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _term_hits(haystack: str, terms: Iterable[str]) -> int:
    lowered = haystack.lower()
    return sum(1 for term in terms if term and term.lower() in lowered)


def _query_terms(query: str, author_request: str) -> list[str]:
    pool = f"{_text(query)} {_text(author_request)}"
    return [term for term in pool.replace("，", " ").replace("。", " ").split() if len(term) >= 2]


def _candidate(
    *,
    source_id: str,
    type_: str,
    label: str,
    text: str,
    bucket: str,
    reason: str,
    proximity: int = 3,
    relevance: int = 0,
    required: bool = False,
    requested_as: str | None = None,
    path: str = "",
    locator: str = "",
    excerpt: str = "",
    revision_id: str = "",
    dedupe_key: str = "",
    record: tuple[str, str] | None = None,
    source_refs: list[Any] | None = None,
    priority: int | None = None,
    status: str = "",
    project_id: str = "",
    atomic: bool = False,
    document_span_text: str = "",
    record_scoped_document_entry: bool = False,
    summary_source: str = "",
) -> dict[str, Any]:
    body = str(text or "")
    row = {
        "source_id": source_id,
        "type": type_,
        "label": _text(label) or source_id,
        "text": body,
        "content_fingerprint": _sha(body),
        "bucket": bucket,
        "reason": reason,
        "proximity": proximity,
        "relevance": relevance,
        "authority": AUTHORITY.get(type_, 1),
        "required": required,
        "requested_as": requested_as,
        "path": path,
        "locator": locator or f"0-{len(body)}",
        "excerpt": (excerpt or body)[:240],
        "revision_id": revision_id,
        "dedupe_key": dedupe_key or source_id,
        "record": record,
        # Agent 记忆那类行自己不是可判记录，但它引了什么决定它能不能进包（DEV-20260926-034）
        # Agent 记忆那类行带着它引了哪些记录：判定只在这一处读它（键名与来源行保持一致）
        "source_refs": list(source_refs or []),
        # 发现通道原来的优先级/状态/项目：适配层要用它们重建旧形状，
        # 但**选择与打包不再看它们**（那正是 C04 的成因）。
        "priority": priority,
        "status": status,
        "project_id": project_id,
        "atomic": bool(atomic),
        "document_span_text": str(document_span_text or ""),
    }
    if record_scoped_document_entry:
        row["record_scoped_document_entry"] = True
    if summary_source:
        row["summary_source"] = summary_source
    return row


def _resolve_target(
    store: StoryStateStore, chapter_id: Any, session_chapter_id: Any
) -> dict[str, Any] | None:
    """服务端解析目标章节：没给就回退会话绑定章，冲突要报错，绝不猜另一个项目。"""
    wanted = _text(chapter_id) or _text(session_chapter_id)
    if not wanted:
        return None
    chapter = store.get_chapter(wanted)
    if chapter is None:
        owner = store.locate_record("chapter", wanted)
        if owner is not None and owner != store.project_id:
            raise ContextRequestError(
                f"target chapter belongs to another project: {wanted} is in {owner}"
            )
        raise ContextRequestError(f"target chapter not found in this project: {wanted}")
    return chapter


def _chapter_body(notes_root: str, chapter: Mapping[str, Any]) -> str | None:
    return get_note_content(str(notes_root), str(chapter.get("note_path") or ""))


# 发现通道只有一个所有者：`context_builder.collect_context_candidates`（当前章、故事记录、
# 笔记与标签、RAG、Agent 记忆、作者固定来源）。本模块只负责 §5.2 的分桶、过滤与打包，
# 不再自己发现第二遍 —— 那样两处会对"什么算相关"各说一套，分叉只在产物里才看得见。
SCENE_BY_TASK = {
    "continue": "chapter_generation",
    "rewrite": "chapter_generation",
    "check": "continuity_review",
    "plan": "outline_direction",
}
BUCKET_BY_TYPE = {
    "chapter": "constraints",  # 发现通道给的是章节契约，不是正文
    "chapter_text": "evidence",
    "chapter_summary": "recent_summary",
}
# 类型集合也只有一个主人：这里留一个别名，避免两处各写一份名字表
MEMORY_TYPES = MEMORY_SOURCE_TYPES


def _proximity_from_priority(priority: int) -> int:
    if priority <= 10:
        return 0
    if priority <= 25:
        return 1
    if priority <= 40:
        return 2
    return 3


def _immediate_previous_chapter_id(
    store: StoryStateStore, chapter: Mapping[str, Any] | None
) -> str | None:
    """The chapter immediately before the one being written, in manuscript order.

    "接着写" has nothing to continue from if the previous chapter is not in the pack.
    Measured 2026-12-08 on the real vault: 47 entities + 46 relationships + 12 facts +
    7 threads + 6 events consumed the whole 50k budget, so all 9 earlier chapters were
    `omitted: budget` and the model saw only the current contract and the entity table.

    Manuscript order (`chapter_sequence`), not `updated_at`: reordering chapters must
    not change which chapter counts as "the one before this".
    """

    if chapter is None:
        return None
    try:
        sequence = store.chapter_sequence()
    except Exception:  # noqa: BLE001 - a missing order must not fail the whole pack
        return None
    current_id = str(chapter.get("id") or "")
    for index, item in enumerate(sequence):
        if str(item.get("id") or "") == current_id:
            return str(sequence[index - 1].get("id") or "") if index > 0 else None
    return None


def _from_discovered(
    row: Mapping[str, Any],
    *,
    terms: list[str],
    chapter: Mapping[str, Any] | None,
    note_index: Mapping[str, str] | None = None,
    previous_chapter_id: str | None = None,
    blank_chapter_root: str | None = None,
) -> dict[str, Any]:
    source_id = str(row.get("source_id") or "")
    type_ = str(row.get("type") or "")
    priority = int(row.get("priority") or 50)
    text = str(row.get("text") or "")
    kind, _, identifier = source_id.partition(":")
    record = None
    if kind in {"entity", "fact", "relationship", "event", "thread", "thread_node"} and identifier:
        record = (kind, identifier)
    elif kind == "chapter" and type_ == "chapter_text" and identifier:
        record = ("chapter", identifier)
    if record is None and kind == "note" and note_index:
        # 笔记块读的就是那一章的正文：不补上"这是哪一章"，范围判定认不出它，
        # 同一份稿子 `read_chapter` 挡住了、进包却照样在（DEV-20260926-027 实测）。
        chapter_id = note_index.get(identifier.strip().replace("\\", "/"))
        record = ("chapter", chapter_id) if chapter_id else None
    # 紧邻的上一章是"接着写"的唯一落点。它**留在 evidence 桶**（它确实是证据，不是约束），
    # 但标 required：否则实体表会把它挤掉（2026-12-08 实测：真实 vault 的 9 章前文全部
    # `omitted: budget`，模型只看到当前章契约与实体表）。required 只影响"放不下时先报缺口
    # 再借全局空位"，不改桶额度，所以 evidence 的分配比例不受影响。
    is_previous_chapter = bool(
        previous_chapter_id
        and type_ == "chapter_text"
        and identifier.split("#", 1)[0] == previous_chapter_id
    )
    if is_previous_chapter and blank_chapter_root and priority >= 0 and not text.strip():
        # In a continuous queue, the only writing may still be in a staged
        # candidate. Keep the empty manuscript visible as such, never as canon.
        body = get_note_content(blank_chapter_root, str(row.get("path") or ""))
        if body is not None and not body.strip():
            text = "〔上一章尚无已应用正文〕"
            row = dict(row, excerpt=text, locator=f"0-{len(body)}")
    if priority < 0:
        bucket = "constraints"  # 作者点名的进约束桶：它要的是"别挤掉"，不是"多一条证据"
    elif type_ in MEMORY_TYPES:
        bucket = "memory"
    else:
        bucket = BUCKET_BY_TYPE.get(type_, "evidence")
    revision = _text(row.get("revision_id"))
    if source_id.startswith("chapter:") and chapter and source_id.split(":", 1)[1] == str(chapter.get("id")):
        # 契约行也是一份版本化正文的派生物：不记修订号就没法做失效判断（预览会永远"没漂移"）
        revision = str(chapter.get("current_revision_id") or "")
    return _candidate(
        source_id=source_id,
        type_=type_,
        revision_id=revision,
        label=str(row.get("label") or source_id),
        text=text,
        bucket=bucket,
        reason=str(row.get("reason") or ""),
        proximity=_proximity_from_priority(priority),
        relevance=_term_hits(text, terms) + (2 if priority < 0 else 0),
        required=priority < 0 or bucket == "constraints" or is_previous_chapter,
        requested_as="fixed" if priority < 0 else None,
        path=str(row.get("path") or ""),
        locator=str(row.get("locator") or ""),
        excerpt=str(row.get("excerpt") or ""),
        dedupe_key=source_id,
        record=record,
        source_refs=list(row.get("source_refs") or []),
        priority=priority,
        status=str(row.get("status") or ""),
        project_id=str(row.get("project_id") or ""),
        atomic=bool(row.get("context_window_atomic", False)),
        document_span_text=str(row.get("document_span_text") or ""),
        record_scoped_document_entry=bool(row.get("record_scoped_document_entry")),
        summary_source=str(row.get("summary_source") or ""),
    )


def _selection_offset(selection: Mapping[str, Any], name: str, *, default: int | None) -> int | None:
    """§5.2 第 1 步"校验选段"：偏移量必须是真实数字，不能被 `or 0` 悄悄替掉。

    `bool` 是 `int` 的子类，`True` 当 1 字用是假范围，所以单独拒掉。
    """
    value = selection.get(name)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContextRequestError(f"selection.{name} must be an integer character offset")
    if value < 0:
        raise ContextRequestError(f"selection.{name} must not be negative")
    return int(value)


def _editor_selection_candidate(
    chapter: Mapping[str, Any] | None, payload: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    """作者在编辑器里点选的那一段，作为**一条来源**进包。

    §5.1 要求 source manifest 描述真正发给模型的内容。这一格以前是在 bundle 外面拼上去、
    再整串截断的 —— 于是工具交出去的那串字节既不属于 manifest 描述的那一份，
    `fingerprint` 与 `used_chars` 量的也不是同一串（K06 §6 退出第一句当场不成立）。
    进包之后它和别的来源一样占预算、可被点名，也带着自己那一章的修订号可被核漂移。
    """
    data = dict(payload or {})
    text = _text(data.get("text")).strip()
    if not text:
        return None
    chapter_id = str((chapter or {}).get("id") or "no-chapter")
    return _candidate(
        source_id=f"selection:{chapter_id}#{_sha(text)[:12]}",
        type_="editor_selection",
        label="当前选中文本",
        text=text,
        bucket="current_text",
        reason="作者当前选中的正文片段",
        proximity=0,
        required=True,
        requested_as="selection",
        path=str((chapter or {}).get("note_path") or ""),
        locator=_text(data.get("locator")),
        revision_id=_text(data.get("revision_id")) or str((chapter or {}).get("current_revision_id") or ""),
        dedupe_key=f"selection:{chapter_id}@{_sha(text)[:12]}",
    )


def _effective_scene_window_chars(
    task_type: str,
    *,
    max_chars: int,
    max_tokens: int | None,
) -> int:
    base = REWRITE_WINDOW_CHARS if task_type == "rewrite" else CONTINUATION_TAIL_CHARS
    if max_chars < 20_000 or (max_tokens is not None and max_tokens < 12_000):
        return base
    if task_type == "rewrite":
        return min(MAX_REWRITE_WINDOW_CHARS, max(REWRITE_WINDOW_CHARS, int(max_chars * 0.14)))
    return min(MAX_CONTINUATION_TAIL_CHARS, max(CONTINUATION_TAIL_CHARS, int(max_chars * 0.12)))


def _current_text_candidates(
    store: StoryStateStore,
    *,
    task_type: str,
    notes_root: str,
    chapter: Mapping[str, Any] | None,
    selection: Mapping[str, Any] | None,
    terms: list[str],
    include_scene_window: bool = True,
    allow_blank_chapter: bool = False,
    max_chars: int = 0,
    max_tokens: int | None = None,
) -> list[dict[str, Any]]:
    if chapter is None or not include_scene_window:
        return []
    body = _chapter_body(notes_root, chapter)
    # 发现通道里已经有一条 `chapter:<id>`（章节契约），这一格是**正文窗口**，
    # 所以用带 `#scene` 后缀的 id 与 dedupe key：同一份文档的不同片段本来就不该互相吞掉。
    source_id = f"chapter:{chapter['id']}#scene"
    common = {
        "source_id": source_id,
        "type_": "chapter",
        "label": chapter.get("title") or "当前章节",
        "path": chapter.get("note_path") or "",
        "revision_id": str(chapter.get("current_revision_id") or ""),
        "bucket": "current_text",
        "proximity": 0,
        "required": True,
        "record": ("chapter", str(chapter["id"])),
        "dedupe_key": f"{chapter.get('note_path')}@{chapter.get('current_revision_id')}",
    }
    # A new chapter starts with a real, readable blank file. An unavailable
    # target still has a required gap and cannot be treated as a fresh chapter.
    if allow_blank_chapter and task_type == "continue" and body is not None and not body.strip():
        return [_candidate(**common, text="〔本章尚无正文〕", reason="新章起点", locator=f"0-{len(body)}")]
    if not body:
        return [
            _candidate(
                **common,
                text="",
                reason="目标章节正文不在盘上",
            )
        ]

    if task_type in {"continue", "plan"}:
        window_chars = _effective_scene_window_chars(
            task_type,
            max_chars=max_chars,
            max_tokens=max_tokens,
        )
        tail = body[-window_chars:]
        start = len(body) - len(tail)
        return [
            _candidate(
                **common,
                text=tail,
                reason="续写现场：章末窗口",
                locator=f"{start}-{len(body)}",
                relevance=_term_hits(tail, terms),
            )
        ]

    if task_type == "rewrite" and selection:
        start = _selection_offset(selection, "start", default=0)
        end = _selection_offset(selection, "end", default=None)
        if start >= len(body):
            raise ContextRequestError(
                f"selection.start is past the chapter: start={start} 本章 {len(body)} 字"
            )
        if end is None:
            end = start + _effective_scene_window_chars(
                task_type,
                max_chars=max_chars,
                max_tokens=max_tokens,
            )
        if end <= start:
            raise ContextRequestError(
                f"selection must move forwards: start={start} end={end}"
            )
        # 越过章尾的那一截夹回来，但 locator 说夹之后的真范围：作者要 60 字而章里只剩 20 字，
        # 报 0-60 就是凭空多报了 40 字。
        end = min(end, len(body))
        window = body[start:end]
        return [
            _candidate(
                **common,
                text=window,
                reason="重写选段及其相邻段",
                locator=f"{start}-{end}",
                relevance=_term_hits(window, terms),
            )
        ]

    return [
        _candidate(
            **common,
            text=body,
            reason="本章全文",
            locator=f"0-{len(body)}",
            relevance=_term_hits(body, terms),
        )
    ]


def _constraint_candidates(
    store: StoryStateStore,
    *,
    chapter: Mapping[str, Any] | None,
    author_request: str,
    terms: list[str],
) -> list[dict[str, Any]]:
    """约束桶里由本模块自己加的两行：作者本轮要求、章节契约。

    作者点名的固定来源不在这里解析 —— 它由发现通道统一处理（`priority < 0`），
    好让 preview 工具与本服务看到的是同一份"钉住了什么"。
    """
    rows: list[dict[str, Any]] = []
    if author_request:
        rows.append(
            _candidate(
                source_id="request:author",
                type_="author_request",
                label="作者本轮要求",
                text=author_request,
                bucket="constraints",
                reason="作者本轮要求",
                proximity=0,
                required=True,
                relevance=1,
            )
        )
    if chapter and (chapter.get("contract") or {}):
        contract = json.dumps(chapter["contract"], ensure_ascii=False, sort_keys=True)
        rows.append(
            _candidate(
                source_id=f"contract:{chapter['id']}",
                type_="chapter_contract",
                label=f"{chapter.get('title')} 契约",
                text=contract,
                bucket="constraints",
                reason="章节契约里的硬约束",
                proximity=0,
                required=True,
                relevance=_term_hits(contract, terms),
                dedupe_key=f"contract:{chapter['id']}",
            )
        )
    return rows


def _story_time_candidate(
    store: StoryStateStore,
    *,
    story_position_id: str | None,
    reader_position_id: str | None,
    terms: list[str],
) -> dict[str, Any] | None:
    """Add the authored time rules and explicit positions to the task context.

    Position labels are descriptive only. Chronology is read from explicit
    precedence edges and never inferred from chapter numbering or ordinal.
    """

    settings_reader = getattr(store, "get_story_time_settings", None)
    if callable(settings_reader):
        settings = dict(settings_reader())
    else:
        # Keep lightweight context-store adapters usable; the production store
        # provides the narrow settings read and the full-model fallback is for
        # older adapters that only expose the original project API.
        model_reader = getattr(store, "get_story_time_model", None)
        model = model_reader() if callable(model_reader) else {}
        settings = dict(model.get("settings") or {}) if isinstance(model, Mapping) else {}
    has_settings = bool(
        str(settings.get("calendar_name") or "").strip()
        or str(settings.get("era_name") or "").strip()
        or str(settings.get("smallest_unit") or "").strip()
        or settings.get("conventions")
    )
    if not has_settings and not story_position_id and not reader_position_id:
        return None

    parts = [
        "项目全局故事时间设定："
        + json.dumps(
            {
                "calendar_name": settings.get("calendar_name", ""),
                "era_name": settings.get("era_name", ""),
                "smallest_unit": settings.get("smallest_unit", ""),
                "conventions": settings.get("conventions") or {},
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    ]
    for label, position_id in (
        ("本轮叙事位置", story_position_id),
        ("本轮读者认知位置", reader_position_id),
    ):
        if not position_id:
            continue
        position = store.get_position(position_id)
        if position is not None:
            display = str(position.get("calendar_label") or position.get("label") or position_id)
            parts.append(f"{label}：{display}（position_id={position_id}）")
            order_reader = getattr(store, "position_order", None)
            order = order_reader(position_id) if callable(order_reader) else {}

            def position_labels(rows: list[Mapping[str, Any]]) -> str:
                labels = [
                    str(row.get("calendar_label") or row.get("label") or row.get("id") or "")
                    for row in rows[:16]
                ]
                remainder = len(rows) - len(labels)
                if remainder > 0:
                    labels.append(f"另有 {remainder} 个位置")
                return "、".join(label for label in labels if label) or "未登记"

            parts.append(f"明确早于此位置：{position_labels(order.get('before') or [])}")
            parts.append(f"明确晚于此位置：{position_labels(order.get('after') or [])}")
    parts.append("位置名称、章节号和序号不能单独证明先后；只有显式故事位置先后关系可用于推断时间顺序。")
    text = "\n".join(parts)
    return _candidate(
        source_id=f"story-time-model:{store.project_id}",
        type_="story_time_model",
        revision_id=str(settings.get("revision_id") or "0"),
        label="全局故事时间与本轮时点",
        text=text,
        bucket="constraints",
        reason="项目全局时间规则与本轮明确时点",
        proximity=0,
        required=True,
        relevance=_term_hits(text, terms),
    )


def _numeric_document_span(row: Mapping[str, Any]) -> tuple[int, int] | None:
    locator = str(row.get("locator") or "")
    left, separator, right = locator.partition("-")
    if not separator or not left.isdigit() or not right.isdigit():
        return None
    start, end = int(left), int(right)
    source_text = str(row.get("document_span_text") or row.get("text") or "")
    if start < 0 or end <= start or end - start != len(source_text):
        return None
    return start, end


def _safe_slice_for_embedded_blocks(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Do not emit a substring that starts or ends inside a structured story block."""
    marks = list(EMBEDDED_MARKER_RE.finditer(text))
    for index, mark in enumerate(marks):
        block_end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        if mark.start() < start < block_end:
            start = block_end
        if mark.start() < end < block_end:
            end = mark.start()
    return (start, end) if end > start else None


def _dedupe(candidates: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """按"文档身份 + 修订 + 片段范围 / 结构化断言身份"去重。

    同一来源被三条通道各发现一次时，保留**排在前面那个桶**的那一份并合并理由，
    预算只付一次；合并次数记进 `dedupe`，让 manifest 说得出"这里合过"。
    """
    bucket_order = {name: index for index, name in enumerate(BUCKETS)}
    ordered = sorted(
        candidates,
        key=lambda row: (bucket_order.get(row["bucket"], len(BUCKETS)), -int(row["relevance"]), row["source_id"]),
    )
    kept: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    document_rows: dict[str, list[tuple[int, int, dict[str, Any]]]] = {}
    for row in ordered:
        key = str(row["dedupe_key"])
        counts[key] = counts.get(key, 0) + 1
        existing = kept.get(key)
        if existing is None:
            kept[key] = row
            existing = row
        else:
            reasons = [part for part in (existing["reason"], row["reason"]) if part]
            existing["reason"] = "；".join(dict.fromkeys(reasons))
            existing["relevance"] = max(int(existing["relevance"]), int(row["relevance"]))
            existing["proximity"] = min(int(existing["proximity"]), int(row["proximity"]))
            existing["required"] = bool(existing["required"] or row["required"])
            existing["requested_as"] = existing["requested_as"] or row["requested_as"]
            continue

        document = str(row.get("document_identity") or "")
        span = _numeric_document_span(row) if document else None
        if not document or span is None:
            continue
        coverage = document_rows.setdefault(document, [])
        start, end = span
        overlaps = [(left, right, owner) for left, right, owner in coverage if left < end and start < right]
        if not overlaps:
            coverage.append((start, end, row))
            continue

        # Verify overlapping bytes before cutting. A path/revision collision or a
        # stale index must never cause us to merge text that does not actually match.
        text = str(row.get("text") or "")
        matching: list[tuple[int, int, dict[str, Any]]] = []
        for left, right, owner in overlaps:
            owner_span = _numeric_document_span(owner)
            if owner_span is None:
                continue
            owner_text = str(owner.get("text") or "")
            overlap_start, overlap_end = max(start, left), min(end, right)
            if text[overlap_start - start : overlap_end - start] == owner_text[
                overlap_start - owner_span[0] : overlap_end - owner_span[0]
            ]:
                matching.append((left, right, owner))
        if not matching:
            coverage.append((start, end, row))
            continue

        kept.pop(key, None)
        reasons = [part for part in (owner["reason"], row["reason"]) if part]
        for _left, _right, owner in matching:
            owner["reason"] = "；".join(dict.fromkeys(reasons))
            owner.setdefault("merged_source_ids", []).append(str(row.get("source_id") or ""))
        uncovered = [(start, end)]
        for left, right, _owner in matching:
            next_uncovered: list[tuple[int, int]] = []
            for begin, finish in uncovered:
                if right <= begin or left >= finish:
                    next_uncovered.append((begin, finish))
                else:
                    if begin < left:
                        next_uncovered.append((begin, left))
                    if right < finish:
                        next_uncovered.append((right, finish))
            uncovered = next_uncovered
        for begin, finish in uncovered:
            safe = _safe_slice_for_embedded_blocks(text, begin - start, finish - start)
            if safe is None:
                continue
            slice_start, slice_end = safe
            segment = dict(row)
            segment["text"] = text[slice_start:slice_end]
            absolute_start, absolute_end = start + slice_start, start + slice_end
            segment["locator"] = f"{absolute_start}-{absolute_end}"
            segment["source_id"] = f"{row['source_id']}#range-{absolute_start}-{absolute_end}"
            segment["dedupe_key"] = f"{document}#{absolute_start}-{absolute_end}"
            segment["excerpt"] = segment["text"][:240]
            segment["content_fingerprint"] = _sha(segment["text"])
            segment.pop("document_span", None)
            segment["document_identity"] = document
            segment["deduped_overlap"] = True
            kept[segment["dedupe_key"]] = segment
            coverage.append((absolute_start, absolute_end, segment))
    return list(kept.values()), counts


def resolve_reader(
    store: StoryStateStore,
    *,
    chapter: Mapping[str, Any] | None,
    scope: str,
    viewer_entity_id: str | None = None,
) -> tuple[str, str | None, str]:
    """这一趟用**谁的钥匙**：唯一一处规则，生成入口与工具补查都问它。

    返回 `(真正用得上的那一档, 视角人物, 这个视角人物从哪来)`。三件值得写下来的事：

    * 只有 POV 那一档需要视角人物；作者/项目档直接回 `author_view`。
    * 调用方给的 id 不在本项目就不接受（回退到本章的 `pov_entity_id` 并留下来源标记），
      不然一条别项目的 id 就能把这一趟变成"筛得动但筛错了"。
    * 认不出视角人物时返回 `pov_missing`：上下文准备只留现场正文；工具补查必须补齐
      视角人物，不能把缺值解释成作者/全知范围。
    """
    clean_scope = _text(scope) or "pov"
    if clean_scope != "pov":
        return "author_view", None, ""
    wanted = _text(viewer_entity_id) or None
    if wanted and store.get_entity(wanted) is None:
        wanted = None
        source = "caller_not_in_project"
    else:
        source = "caller" if wanted else ""
    if not wanted and chapter is not None:
        wanted = _text(chapter.get("pov_entity_id")) or None
        source = "chapter_pov" if wanted else source
    if wanted:
        return "pov_generation", wanted, source
    return "pov_missing", None, source


def _clip_embedded_records(
    store: StoryStateStore,
    rows: list[dict[str, Any]],
    *,
    viewer_entity_id: str | None,
    story_position_id: str | None,
    reader_position_id: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """把"这一行里嵌着的别条记录"按同一判定裁掉 —— 判了一行不等于判住了那一行里嵌的东西。

    实测量出来的形状：POV 档已经把 `fact:<id>` 那一行挡下，
    但同一条事实被结构化笔记以 `<!-- storyide:fact:<id -->` 块嵌在一份 `note:` 里，
    于是秘密原样进了模型输入 —— 而 `note:` 行没有 record 身份，第一轮过滤根本不看它。
    裁完还剩内容就改指纹、标 `embedded_withheld`（发出去的是裁过的，指纹就得是裁过的那份）；
    整行都是被挡的块就连行一起挡下。
    """

    markers_per_row = [list(EMBEDDED_MARKER_RE.finditer(str(row.get("text") or ""))) for row in rows]
    universe = sorted({(m.group(1), m.group(2)) for marks in markers_per_row for m in marks})
    if not universe:
        return rows, [], []
    verdicts = store.filter_records_for_scope(
        universe,
        viewer_entity_id=viewer_entity_id,
        at_position_id=story_position_id,
        reader_position_id=reader_position_id,
    )
    blocked = {(str(row["record_type"]), str(row["record_id"])): row for row in verdicts["excluded"]}
    allowed = {(str(row["record_type"]), str(row["record_id"])): row for row in verdicts["allowed"]}
    if not blocked and not any(kind in COGNITION_BEARING_RECORD_TYPES for kind, _ in allowed):
        return rows, [], []
    kept: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    clipped: list[str] = []
    for row, marks in zip(rows, markers_per_row):
        blocked_hits = [mark for mark in marks if (mark.group(1), mark.group(2)) in blocked]
        # An author can use the original canon. Belief projection is a POV-only
        # boundary and must not erase author prose or receive author epistemics.
        projected = {
            mark.start(): (mark, allowed[(mark.group(1), mark.group(2))])
            for mark in marks
            if (mark.group(1), mark.group(2)) in allowed
            and mark.group(1) in COGNITION_BEARING_RECORD_TYPES
            and viewer_entity_id is not None
        }
        if not blocked_hits and not projected:
            kept.append(row)
            continue
        text = str(row.get("text") or "")
        starts = sorted({mark.start() for mark in marks})
        blocked_starts = {mark.start() for mark in blocked_hits}
        # 第一个标记之前那段是笔记自己的话，永远留着；标记起的块只留判得过的那些
        first = starts[0] if starts else len(text)
        segments: list[str] = [text[:first]]
        for position, start in enumerate(starts):
            end = starts[position + 1] if position + 1 < len(starts) else len(text)
            if start in blocked_starts:
                continue
            projection = projected.get(start)
            if projection is not None:
                mark, verdict = projection
                safe = belief_projection_text(
                    text[mark.end():end], verdict, record_type=mark.group(1)
                )
                if safe is None:
                    continue
                segments.append(f"[{safe[0]}]\n{safe[1]}")
            else:
                segments.append(text[start:end])
        remainder = "".join(segments).strip()
        if not remainder:
            entry = _omitted(row, "scope")
            entry["detail"] = "整行都是被挡记录或没有可用人物信念投影的嵌入块"
            entry["coverage_gap"] = False
            omitted.append(entry)
            continue
        row = dict(row)
        row["text"] = remainder
        row["excerpt"] = remainder[:240]
        row["content_fingerprint"] = _sha(remainder)
        row["embedded_withheld"] = len(blocked_hits)
        row["embedded_projected"] = len(projected)
        kept.append(row)
        clipped.append(str(row["source_id"]))
    return kept, omitted, clipped


def _apply_scope(
    store: StoryStateStore,
    *,
    rows: list[dict[str, Any]],
    purpose: str,
    viewer_entity_id: str | None,
    story_position_id: str | None,
    reader_position_id: str | None,
    notes_root: str | Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, int, int, int]:
    """§5.2 第 3 步：过滤发生在打包之前，也就是模型接触内容之前。

    回六样：留下的行、被挡的行、缺标注的条数、被裁过嵌入块的行数、判不动的记忆条数、
    判不动的项目自由文本行数（作者规则文档与项目自带技能，DEC-005）——
    这几个数要分开报，混成一个数就等于说"缺标注"、"笔记里嵌着秘密"与"这是一份自由文本"是同一件事。

    `notes_root` 用的是发现那一层同一个根（`#collect_context_candidates`）：按路径挡就得按
    行里那个相对路径被解释成绝对路径的那一挡来比，另起一个根会挡错方向。
    """
    if purpose == "pov_missing":
        # A missing POV is not an author-view request. Retain only the current
        # on-scene text, the author's own instruction, and an explicit selection;
        # discovered canon, notes, summaries, and memory have no safe reader.
        safe = [
            row
            for row in rows
            if row.get("type") in {"author_request", "editor_selection"}
            or (row.get("bucket") == "current_text" and str(row.get("source_id") or "").endswith("#scene"))
        ]
        return safe, [], 0, 0, 0, 0
    # 两档都要问判定，只是问的东西不一样：`private` 那一类记录连作者档也不进模型（DEC-007），
    # 而 DEC-005 那些"判定给不出答案"的自由文本（记忆正文、作者规则文档、项目自带技能）只在按视角
    # 读的那一趟裁 —— 那句裁定本身就写着"作者界面保留原文"。调用方不能关闭记录资格判定。
    # 没有视角人物时判定走的就是作者那一支，它只会挡 `visibility`，所以产物不会假装"按视角筛过"。
    pov_pass = purpose == "pov_generation" and bool(viewer_entity_id)
    judge_viewer = viewer_entity_id if pov_pass else None
    record_rows = [row for row in rows if row.get("record")]
    blocked_memory: dict[str, Mapping[str, Any]] = {}
    unjudged_memory: set[str] = set()
    unjudged_memories = 0
    hidden_project_text: set[Path] = set()
    if pov_pass:
        # Agent 记忆那类行自己不是可判记录，能判的只有"它引了什么" ——
        # 那条规则只有一处（`#partition_memory_sources`），工具面、打包层与运行时记忆段都问它。
        _, memory_blocked, unjudged_memories, memory_unjudged_rows = partition_memory_sources(
            store,
            rows,
            viewer_entity_id=viewer_entity_id,
            story_position_id=story_position_id,
            reader_position_id=reader_position_id,
        )
        blocked_memory = {str(row.get("source_id") or ""): verdict for row, verdict in memory_blocked}
        # DEC-005：这类文本连可判挂点都没有 ⇒ 判不动就不进这一趟的包。仍记成 omitted 行（与"判过且挡下"
        # 同一个形状），且 `omitted_code` 复用 `scope` —— 网关那道"模型面不许点名被挡材料"的规则认的
        # 就是这个码，新造一个码等于悄悄绕开那道闸（DEV-20260927-027 的②）。
        unjudged_memory = {str(row.get("source_id") or "") for row in memory_unjudged_rows}
        # DEC-005 在打包面的那一格（片 33）：四份规则文档与项目自带技能没有可判挂点，
        # 而发现那一层是把它们整份端进来的（`_note_sources` 里 `scope in {"author","project"}` 说的是
        # 发现口径，不是放行口径）⇒ 只能在这里、进模型之前挡。
        hidden_project_text = project_free_text_paths(notes_root)
    dropped: dict[tuple[str, str], dict[str, Any]] = {}
    gaps = 0
    if record_rows:
        verdicts = store.filter_records_for_scope(
            [tuple(row["record"]) for row in record_rows],
            viewer_entity_id=judge_viewer,
            at_position_id=story_position_id,
            reader_position_id=reader_position_id,
        )
        dropped = {
            (item["record_type"], item["record_id"]): item for item in verdicts["excluded"]
        }
        allowed = {
            (item["record_type"], item["record_id"]): item for item in verdicts["allowed"]
        }
        gaps = int(verdicts["coverage_gaps"])
    kept: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    project_text_rows = 0
    for row in rows:
        record = row.get("record")
        if record and tuple(record) in dropped:
            verdict = dropped[tuple(record)]
            # 只带元数据与理由：被排除的资料不该因为"被排除"而把正文再回显一次
            entry = _omitted(row, "scope")
            entry.update(
                {
                    "detail": verdict["reason"],
                    "epistemic": verdict["epistemic"],
                    "coverage_gap": verdict["coverage_gap"],
                }
            )
            omitted.append(entry)
            continue
        if record and tuple(record) in allowed and pov_pass and str(record[0]) in COGNITION_BEARING_RECORD_TYPES:
            verdict = allowed[tuple(record)]
            projection = belief_projection_text(
                str(row.get("text") or ""), verdict, record_type=str(record[0])
            )
            if projection is None:
                entry = _omitted(row, "scope")
                entry["detail"] = "允许该视角读取，但没有可发送的人物信念投影"
                entry["epistemic"] = str(verdict.get("epistemic") or "unknown")
                entry["coverage_gap"] = False
                omitted.append(entry)
                continue
            row = dict(row)
            row["label"], row["text"] = projection
            row["excerpt"] = projection[1][:240]
            row["content_fingerprint"] = _sha(projection[1])
            row["belief_projection"] = str(verdict.get("epistemic") or "")
        if str(row.get("source_id") or "") in blocked_memory:
            verdict = blocked_memory[str(row.get("source_id") or "")]
            entry = _omitted(row, "scope")
            entry.update(
                {
                    # 只说它引的资料在本回合不可用：不把记忆正文、也不把那条记录的名字带出来
                    "detail": verdict["reason"],
                    "epistemic": verdict["epistemic"],
                    "coverage_gap": verdict["coverage_gap"],
                }
            )
            omitted.append(entry)
            continue
        if str(row.get("source_id") or "") in unjudged_memory:
            entry = _omitted(row, "scope")
            entry.update(
                {
                    # DEC-005：这类文本连可判挂点都没有 ⇒ 判不动就不进这一趟的包。
                    # 话要说准：它不是"被判为范围外"，是"判定对它没有答案"——
                    # 模型读到"不可用"会去推断"这段材料不该存在"，读到"判不了"才知道要问作者。
                    "detail": "这条记忆没有任何可判引用（工作记忆是自由文本），本回合无法按视角判它",
                    "epistemic": "unknown",
                    "coverage_gap": False,
                }
            )
            omitted.append(entry)
            continue
        row_path = str(row.get("path") or "")
        record_scoped_document_entry = (
            bool(row.get("record_scoped_document_entry"))
            and bool(record)
            and str(record[0]) == "entity"
        )
        if (
            row_path
            and inside_hidden_path(Path(notes_root) / row_path, hidden_project_text)
            and not record_scoped_document_entry
        ):
            entry = _omitted(row, "scope")
            entry.update(
                {
                    # 与"判过且挡下"分开：这一族是判定对它没有答案（DEC-005 默认排除）
                    "detail": "这是判不动的项目自由文本（作者规则文档或项目自带技能），按 DEC-005 默认不进这一趟的包",
                    "epistemic": "unknown",
                    "coverage_gap": False,
                }
            )
            omitted.append(entry)
            project_text_rows += 1
            continue
        if row.get("record_scoped_document_entry"):
            row = dict(row)
            row.pop("record_scoped_document_entry", None)
        kept.append(row)
    # 第二轮：note / 正文那一类没有 record 身份的行，把它们**嵌着**的别条记录也按同一判定裁掉
    clipped_rows, clip_omitted, clipped = _clip_embedded_records(
        store,
        kept,
        viewer_entity_id=judge_viewer,
        story_position_id=story_position_id,
        reader_position_id=reader_position_id,
    )
    omitted.extend(clip_omitted)
    return clipped_rows, omitted, gaps, len(clipped), unjudged_memories, project_text_rows


def _omitted(row: Mapping[str, Any], reason: str) -> dict[str, Any]:
    """省略项：只带**元数据 + 机器可读理由**，永不带正文（§4.3 不携带秘密正文）。"""
    return {
        "source_id": row["source_id"],
        "type": row.get("type", ""),
        "label": row.get("label", ""),
        "bucket": row["bucket"],
        "reason": reason,
        "relevance": int(row.get("relevance") or 0),
        "proximity": int(row.get("proximity") or 0),
        "authority": int(row.get("authority") or 0),
        "requested_as": row.get("requested_as"),
        "priority": row.get("priority"),
        "status": str(row.get("status") or ""),
        "project_id": str(row.get("project_id") or ""),
        "required": bool(row.get("required")),
        "requested_as": row.get("requested_as"),
        "atomic": bool(row.get("atomic")),
        "path": row.get("path", ""),
        "locator": row.get("locator", ""),
        "content_fingerprint": row.get("content_fingerprint", ""),
        "selected": False,
        "omitted_reason": reason,
        "included_chars": 0,
        "included_tokens": 0,
    }


def _render(row: Mapping[str, Any]) -> str:
    text = str(row.get("text") or "")
    if not text:
        return ""
    parts = [f"[{row['type']}] {row['label']}"]
    if row.get("path"):
        parts.append(f"来源：{row['path']}")
    parts.append(text)
    return "\n".join(parts)


def _fitting_block_count(blocks: list[str], *, max_chars: int, max_tokens: int | None) -> int:
    """二分出"前多少块拼起来仍在两道上限之内"。追加只会让字数与估算变大，所以能二分。"""

    def fits(count: int) -> bool:
        joined = BLOCK_SEPARATOR.join(blocks[:count])
        if len(joined) > max_chars:
            return False
        return max_tokens is None or estimate_context_tokens(joined) <= max_tokens

    if fits(len(blocks)):
        return len(blocks)
    low, high = 0, len(blocks) - 1
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return low


def _pack(
    rows: list[dict[str, Any]],
    *,
    max_chars: int,
    max_tokens: int | None,
    profile: Mapping[str, float],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]], str, dict[str, Any]]:
    """按 §5.2 第 5/6 步打包：必需项先落位，再按任务额度分桶，最后用**显式借调**消化空余。

    先排必需项（作者点名的来源、章末现场、关键约束）：它们排在系统召回的材料之后时，
    小条必需项会被截成半条断言 —— 那既违背"以完整断言打包"，也违背"无关资料不挤掉指定必需项"。
    两遍是必要的：只按桶额度硬切，会出现"某个桶额度满了、整包却还剩一大半"，
    于是十几条资料被报成'超出上下文预算'而窗口其实空着 —— 那比旧的一根预算更糟。
    借调在第二遍按同一套排序键发生，并在每行上标 `borrowed`：
    额度是**优先级保护**（必需项与约束先落位），不是把容量切碎锁死。
    """
    packable = max(64, int(max_chars * (1.0 - OUTPUT_RESERVE_RATIO)))
    # 额度要分到**两个币种**上。只按字符分桶时，中文正文里一个桶就能把整份 Token 预算花完：
    # 实测过 1100 字 / 460 Token 的续写请求 —— 章末窗口按 45% 拿走 455 字（约等于 455 Token），
    # evidence 与 constraints 一格都进不去，产物同时报着 `unused_chars 530`。
    # 那是 C03（"窗口没用满却少了资料"）换了个币种重演，所以两个维度各设一份桶额度。
    packable_tokens = (
        max(32, int(max_tokens * (1.0 - OUTPUT_RESERVE_RATIO))) if max_tokens is not None else None
    )
    quotas = {bucket: int(packable * profile[bucket]) for bucket in BUCKETS}
    token_quotas = {
        bucket: (int(packable_tokens * profile[bucket]) if packable_tokens is not None else 0)
        for bucket in BUCKETS
    }
    left = dict(quotas)
    left_tokens = dict(token_quotas)
    used_chars = 0
    used_tokens = 0
    included: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    gaps: list[dict[str, str]] = []
    blocks: list[str] = []
    pending: list[tuple[dict[str, Any], str]] = []

    bucket_order = {name: index for index, name in enumerate(BUCKETS)}

    def _tier(row: Mapping[str, Any]) -> str:
        return "required" if row["required"] else "recalled"

    ordered = sorted(
        rows,
        key=lambda row: (
            0 if row["required"] else 1,
            bucket_order.get(row["bucket"], len(BUCKETS)),
            int(row["proximity"]),
            -int(row["relevance"]),
            -int(row["authority"]),
            str(row["source_id"]),
        ),
    )

    def _public(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "source_id": row["source_id"],
            "type": row.get("type", ""),
            "label": row.get("label", ""),
            "bucket": row["bucket"],
            "path": row.get("path", ""),
            "locator": row.get("locator", ""),
            "excerpt": row.get("excerpt", ""),
            "content_fingerprint": row.get("content_fingerprint", ""),
            "revision_id": row.get("revision_id", ""),
            "reason": row.get("reason", ""),
            "proximity": int(row["proximity"]),
            "relevance": int(row["relevance"]),
            "authority": int(row["authority"]),
            "rank": len(included),
            "sort_key": [
                _tier(row),
                row["bucket"],
                int(row["proximity"]),
                -int(row["relevance"]),
                -int(row["authority"]),
                str(row["source_id"]),
            ],
            "required": bool(row["required"]),
            "requested_as": row.get("requested_as"),
            "partial": False,
            "missing_range": None,
            "borrowed": False,
            # 这一行里嵌着的、被同一判定裁掉的别条记录数（裁过的字节与指纹要自证）
            "embedded_withheld": int(row.get("embedded_withheld") or 0),
            "merged_source_ids": sorted(set(str(item) for item in row.get("merged_source_ids") or [] if item)),
            **({"summary_source": str(row["summary_source"])} if row.get("summary_source") else {}),
            # 适配层重建旧 manifest 要用的溯源（不参与本次选择）
            "priority": row.get("priority"),
        "status": str(row.get("status") or ""),
        "project_id": str(row.get("project_id") or ""),
        "required": bool(row.get("required", False)),
        "requested_as": row.get("requested_as"),
        "atomic": bool(row.get("atomic")),
            "selected": True,
            "omitted_reason": "",
        }

    def separator_tokens_used(separator: int) -> int:
        return estimate_context_tokens(BLOCK_SEPARATOR) if separator else 0

    def _place(row: dict[str, Any], block: str, *, room: int, token_room: int | None, borrowed: bool) -> str:
        """把一行放进包里；返回 "" 表示已放入，否则返回**为什么没放进去**。

        理由必须分得清是字符窗口不够还是 Token 上限不够 —— 两者都写"超出上下文预算"
        的话，作者只会看到窗口没用满却少了资料。
        `token_room` 是这一行被允许花的 Token（全局剩余与本桶剩余取小；借调那一遍不受本桶限）。
        """
        nonlocal used_chars, used_tokens
        full_block = block
        separator = 2 if included else 0
        sep_tokens = separator_tokens_used(separator)
        if room <= separator:
            return "budget"
        if token_room is not None and token_room <= sep_tokens:
            return "token_budget"
        available = room - separator
        global_tokens = None if token_room is None else token_room - sep_tokens
        # 借调那一遍借的就是别的桶的空位，所以不再受本桶额度管（与字符那一维同一套规则）
        bucket_tokens = None if borrowed else (None if left_tokens is None else left_tokens[row["bucket"]] - sep_tokens)
        if len(block) > available:
            if row.get("atomic"):
                return "budget"
            if not row["required"] and not borrowed:
                return "budget"
            block = block[:available]
        if max_tokens is not None:
            block_tokens = estimate_context_tokens(block)
            over = (global_tokens is not None and block_tokens > global_tokens) or (
                bucket_tokens is not None and block_tokens > bucket_tokens
            )
            if over:
                if row.get("atomic"):
                    return "token_budget"
                if not row["required"]:
                    return "token_budget"
                allowed = block_tokens if global_tokens is None else min(block_tokens, global_tokens)
                if bucket_tokens is not None:
                    allowed = min(allowed, bucket_tokens)
                block = truncate_context_tokens(block, max(1, allowed))
        public = _public(row)
        if len(block) < len(full_block):
            public["partial"] = True
            public["missing_range"] = {"from": len(block), "to": len(full_block)}
            if row["required"]:
                gaps.append(
                    {
                        "kind": "required_bucket_short" if not borrowed else "required_budget_short",
                        "source_id": row["source_id"],
                        "detail": (
                            f"{row['bucket']} 只进 {len(block)} 字 / {estimate_context_tokens(block)} Token，"
                            f"缺 {len(full_block) - len(block)} 字"
                        ),
                    }
                )
        public["borrowed"] = borrowed
        public["included_chars"] = len(block)
        public["included_tokens"] = estimate_context_tokens(block)
        public["included_preview"] = block[:32]
        included.append(public)
        blocks.append(block)
        used_chars += separator + len(block)
        used_tokens += sep_tokens + public["included_tokens"]
        if not borrowed:
            left[row["bucket"]] = max(0, left.get(row["bucket"], 0) - len(block))
            left_tokens[row["bucket"]] = max(0, left_tokens[row["bucket"]] - public["included_tokens"])
        return ""

    for row in ordered:
        block = _render(row)
        if not block:
            omitted.append(_omitted(row, "empty"))
            if row["required"]:
                gaps.append(
                    {
                        "kind": "required_empty",
                        "source_id": row["source_id"],
                        "detail": f"必需项没有可发送的内容（{row['bucket']}）",
                    }
                )
            continue
        room = min(packable - used_chars, left.get(row["bucket"], 0))
        token_room = (
            min(max_tokens - used_tokens, left_tokens.get(row["bucket"], 0))
            if max_tokens is not None
            else None
        )
        refusal = _place(row, block, room=room, token_room=token_room, borrowed=False)
        if not refusal:
            continue
        if row["required"]:
            # 必需项连自己的桶都放不下：不整条丢，先用全局空位试一次，再报缺口。
            refusal = _place(
                row,
                block,
                room=packable - used_chars,
                token_room=(max_tokens - used_tokens) if max_tokens is not None else None,
                borrowed=True,
            )
            if not refusal:
                continue
            omitted.append(_omitted(row, refusal))
            gaps.append(
                {
                    "kind": "required_dropped",
                    "source_id": row["source_id"],
                    "detail": f"必需项整条放不下（{row['bucket']} 桶额度已用尽）",
                }
            )
            continue
        pending.append((row, block, refusal))

    # 第二遍：借别的桶没用完的空位，仍按同一套排序键，不引入新的优先规则
    borrowed_in = 0
    for row, block, refusal in pending:
        room = packable - used_chars
        token_room = (max_tokens - used_tokens) if max_tokens is not None else None
        final_refusal = _place(row, block, room=room, token_room=token_room, borrowed=True)
        if not final_refusal:
            borrowed_in += 1
            continue
        # 报**最后真正拒掉它的那一格**。第一遍按本桶字符额度拒、第二遍借调时被 Token 拦住，
        # 却仍写"超出上下文预算"，作者就会盯着没用满的字符窗口找不到原因 —— 分币种记账的
        # 全部意义就在这句理由要说对。
        entry = _omitted(row, final_refusal)
        if refusal != final_refusal:
            entry["first_pass_reason"] = refusal
        omitted.append(entry)

    # 最后一道上限**按整块退让**，绝不切进某一行里。
    # 打包时的增量账与拼好之后的重估是两本账：每条块的 Token 各自向上取整、分隔符按条计，
    # 整串重估时却只按实际字符进位 —— 于是增量账允许的序列，重估后可能已经越过 `max_tokens`。
    # 旧写法在这里直接 `truncate_context_tokens(model_input, ...)`，实测量出过
    # "manifest 说这一条进了 46 字、模型只看到 20 字"（夹具第 9 章那条 fact）。
    # §5.1 要的是"manifest 描述真正发给模型的那一份"，所以宁可整条退回省略并写明理由，
    # 也不能谎报被留下的那一行的字数。
    snapshot = list(included)
    keep = _fitting_block_count(blocks, max_chars=max_chars, max_tokens=max_tokens)
    reconciled: list[dict[str, Any]] = []
    if keep < len(blocks):
        char_prefix: list[int] = []
        running = 0
        for index, block in enumerate(blocks):
            running += (len(BLOCK_SEPARATOR) if index else 0) + len(block)
            char_prefix.append(running)
        for index in range(keep, len(blocks)):
            public = snapshot[index]
            reason = "char_ceiling" if char_prefix[index] > max_chars else "token_ceiling"
            omitted.append(_omitted(public, reason))
            reconciled.append({"source_id": public["source_id"], "reason": reason})
            if public["required"]:
                gaps.append(
                    {
                        "kind": "required_dropped",
                        "source_id": public["source_id"],
                        "detail": f"最后一道上限整块退让（{reason}）",
                    }
                )
        del blocks[keep:]
        del included[keep:]
    model_input = BLOCK_SEPARATOR.join(blocks)

    consumed = {bucket: 0 for bucket in BUCKETS}
    consumed_tokens = {bucket: 0 for bucket in BUCKETS}
    borrowed_chars = {bucket: 0 for bucket in BUCKETS}
    borrowed_token_use = {bucket: 0 for bucket in BUCKETS}
    for public in included:
        bucket = public["bucket"]
        if public["borrowed"]:
            borrowed_chars[bucket] += public["included_chars"]
            borrowed_token_use[bucket] += public["included_tokens"]
        else:
            consumed[bucket] += public["included_chars"]
            consumed_tokens[bucket] += public["included_tokens"]
    sent_tokens = estimate_context_tokens(model_input)
    accounting = {
        "packable_chars": packable,
        "packable_tokens": packable_tokens,
        "quotas": quotas,
        "token_quotas": token_quotas,
        # 桶余额按**留下的人**重算：被上限整块退回的那条不能继续占着额度
        "left": {bucket: max(0, quotas[bucket] - consumed[bucket]) for bucket in BUCKETS},
        "left_tokens": {
            bucket: (max(0, token_quotas[bucket] - consumed_tokens[bucket]) if packable_tokens is not None else 0)
            for bucket in BUCKETS
        },
        "used": consumed,
        "used_tokens_by_bucket": consumed_tokens,
        "borrowed_chars": borrowed_chars,
        "borrowed_tokens": borrowed_token_use,
        "borrowed_in": borrowed_in,
        "borrowed_rows": sum(1 for public in included if public["borrowed"]),
        "unused_chars": max(0, packable - len(model_input)),
        "unused_tokens": (max(0, max_tokens - sent_tokens) if max_tokens is not None else 0),
        "packer_used_tokens": used_tokens,
        "sent_used_tokens": sent_tokens,
        "reconciled_rows": reconciled,
    }
    return included, omitted, gaps, model_input, accounting


def _normalise_budget(budget: Mapping[str, Any] | None) -> tuple[int, int | None]:
    payload = dict(budget or {})
    max_chars = payload.get("max_chars", 12_000)
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or not 128 <= max_chars <= 200_000:
        raise ContextRequestError("budget.max_chars must be an integer between 128 and 200000")
    max_tokens = payload.get("max_tokens")
    if max_tokens is not None and (
        isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 64 <= max_tokens <= 200_000
    ):
        raise ContextRequestError("budget.max_tokens must be null or an integer between 64 and 200000")
    return max_chars, max_tokens


def prepare_task_context(
    store: StoryStateStore,
    *,
    task_type: str,
    notes_root: str,
    chapter_id: str | None = None,
    session_chapter_id: str | None = None,
    selection: Mapping[str, Any] | None = None,
    query: str = "",
    tag_filters: Iterable[str] = (),
    story_position_id: str | None = None,
    reader_position_id: str | None = None,
    viewer_entity_id: str | None = None,
    purpose: str = "pov_generation",
    author_request: str = "",
    fixed_source_ids: Iterable[str] = (),
    excluded_source_ids: Iterable[str] = (),
    editor_selection: Mapping[str, Any] | None = None,
    budget: Mapping[str, Any] | None = None,
    include_scene_window: bool = True,
    allow_blank_chapter: bool = False,
    apply_viewer_filter: bool = True,
    agent_memory_sources_sink: list[dict[str, Any]] | None = None,
    agent_memory_source_count_sink: list[int] | None = None,
    include_agent_memory_candidates: bool = False,
    include_agent_working_memory_candidates: bool = False,
    agent_memory_sources_override: list[dict[str, Any]] | None = None,
    provider_session_id: str = "",
    allow_agentic_rag: bool = True,
) -> dict[str, Any]:
    """§5.1 的唯一入口：把一次任务请求准备成"真正发给模型的那一版"产物。

    ``apply_viewer_filter`` remains in the request shape for compatibility and
    provenance. It is not an escape hatch for model eligibility: global record
    visibility is always checked, while ``purpose`` decides whether POV-specific
    restrictions and belief projection apply.
    """
    clean_task = _text(task_type)
    if clean_task not in TASK_TYPES:
        raise ContextRequestError(
            f"unsupported task_type: {task_type} (expected one of {', '.join(TASK_TYPES)})"
        )
    clean_purpose = _text(purpose) or "pov_generation"
    if clean_purpose not in PURPOSES:
        raise ContextRequestError(f"unsupported purpose: {purpose} (expected one of {', '.join(PURPOSES)})")
    max_chars, max_tokens = _normalise_budget(budget)

    chapter = _resolve_target(store, chapter_id, session_chapter_id)
    clean_selection = dict(selection or {})
    if clean_selection:
        if chapter is None:
            raise ContextRequestError("selection requires a target chapter")
        if not include_scene_window:
            # 关着窗口却收着选段：这一格会被静默吞掉，作者以为模型看到了他选的那 60 字。
            raise ContextRequestError("selection requires include_scene_window=True")
        expected = _text(clean_selection.get("revision_id"))
        current = _text(chapter.get("current_revision_id"))
        if expected and expected != current:
            raise ContextRequestError(
                f"selection revision is stale: preview was built on {expected}, current is {current}"
            )

    # 这一趟用谁的钥匙：解析只有一处规则（`#resolve_reader`），工具补查问的是同一个函数
    effective_purpose, clean_viewer, viewer_source = resolve_reader(
        store,
        chapter=chapter,
        scope="pov" if clean_purpose == "pov_generation" else "author",
        viewer_entity_id=viewer_entity_id,
    )
    clean_position = _text(story_position_id) or None
    clean_reader_position = _text(reader_position_id) or clean_position
    for position_id in dict.fromkeys(item for item in (clean_position, clean_reader_position) if item):
        position = store.get_position(position_id)
        if position is None:
            owner = store.locate_record("event", position_id)
            raise ContextRequestError(
                "story position is not in this project"
                if owner == store.project_id
                else f"story position not found: {position_id}"
            )
    terms = _query_terms(_text(query), author_request)

    constraints = _constraint_candidates(
        store,
        chapter=chapter,
        author_request=_text(author_request),
        terms=terms,
    )
    story_time = _story_time_candidate(
        store,
        story_position_id=clean_position,
        reader_position_id=clean_reader_position,
        terms=terms,
    )
    if story_time is not None:
        constraints.append(story_time)
    discovered, rag_trace, pin_report = collect_context_candidates(
        str(notes_root),
        store,
        scene=SCENE_BY_TASK[clean_task],
        chapter=chapter,
        query=_text(query),
        tag_filters=tag_filters,
        source_ids=fixed_source_ids,
        scope="author",  # 发现取全，判定只在本模块做一处；两处置于两处会各说一套
        # K03 片 4：所读那一幕要跟着发现走 —— 关系按**那一幕的阶段**决定算不算现场材料。
        # 只在这里不传，`_story_sources` 那个参数就是死配置（生产上永远不生效的那种）。
        story_position_id=clean_position,
        agent_memory_sources_sink=agent_memory_sources_sink,
        agent_memory_source_count_sink=agent_memory_source_count_sink,
        include_agent_memory_candidates=(
            include_agent_memory_candidates and effective_purpose != "pov_missing"
        ),
        include_agent_working_memory_candidates=include_agent_working_memory_candidates,
        agent_memory_sources_override=agent_memory_sources_override,
        provider_session_id=provider_session_id,
        allow_agentic_rag=allow_agentic_rag,
    )
    rows: list[dict[str, Any]] = []
    rows += _current_text_candidates(
        store,
        task_type=clean_task,
        notes_root=str(notes_root),
        chapter=chapter,
        selection=clean_selection or None,
        terms=terms,
        include_scene_window=include_scene_window,
        allow_blank_chapter=allow_blank_chapter,
        max_chars=max_chars,
        max_tokens=max_tokens,
    )
    # 作者的选段是一条来源，不是一段贴在包外的裸文本（见 `#_editor_selection_candidate`）
    selected_row = _editor_selection_candidate(chapter, editor_selection)
    if selected_row is not None:
        rows.append(selected_row)
    rows += constraints
    note_index = (
        store.chapter_id_by_note_path()
        # 只有真的带回了笔记块才查这一次章节表（多数包里没有）
        if any(str(row.get("source_id") or "").startswith("note:") for row in discovered)
        else None
    )
    previous_chapter_id = _immediate_previous_chapter_id(store, chapter)
    rows += [
        _from_discovered(
            row,
            terms=terms,
            chapter=chapter,
            note_index=note_index,
            previous_chapter_id=previous_chapter_id,
            blank_chapter_root=str(notes_root) if allow_blank_chapter and clean_task == "continue" else None,
        )
        for row in discovered
    ]

    # Document chunks share one normalized identity so the current-scene window,
    # full-note channel, and ranged snippets cannot spend budget on the same bytes.
    for row in rows:
        source_id = str(row.get("source_id") or "")
        is_body = source_id.endswith("#scene") or row.get("type") in {"note", "chapter_text"}
        path = _text(row.get("path")).replace("\\", "/").strip("/")
        if not is_body or not path:
            continue
        chapter_record_id = ""
        if source_id.endswith("#scene") and chapter:
            chapter_record_id = str(chapter.get("id") or "")
        elif row.get("type") == "note" and note_index:
            chapter_record_id = str(note_index.get(path) or "")
        elif row.get("type") == "chapter_text":
            chapter_record_id = source_id.partition(":")[2].split("#", 1)[0]
        related = chapter if chapter and str(chapter.get("id") or "") == chapter_record_id else None
        if chapter_record_id and related is None:
            related = store.get_chapter(chapter_record_id)
        revision = _text(row.get("revision_id") or (related or {}).get("current_revision_id"))
        row["revision_id"] = revision
        row["document_identity"] = f"{path}@{revision}" if revision else path

    pin_problems = [
        {"source_id": item["source_id"], "reason": item["reason"], "requested_as": "fixed"}
        for item in pin_report["refused"]
    ]

    rows, dedupe_counts = _dedupe(rows)
    scope_omitted: list[dict[str, Any]] = []
    (
        rows,
        scope_omitted,
        coverage_gaps,
        clip_count,
        unjudged_memories,
        project_text_rows,
    ) = _apply_scope(
        store,
        rows=rows,
        purpose=effective_purpose,
        viewer_entity_id=clean_viewer,
        story_position_id=clean_position,
        reader_position_id=clean_reader_position,
        notes_root=notes_root,
    )

    excluded = {_text(item) for item in excluded_source_ids if _text(item)}
    author_excluded = [
        _omitted(row, "excluded_by_author")
        for row in rows
        if row["source_id"] in excluded
    ]
    for entry in author_excluded:
        entry["was_candidate"] = True
    rows = [row for row in rows if row["source_id"] not in excluded]
    # 作者点名排除、但这一轮根本没被发现的来源也要回话。只报"进过候选又被拿掉的"，
    # 作者看到的就是"我的排除没生效"，而实际是"它本来不在候选里"（例如另一个项目的记录、
    # 或这次检索没召回的东西）—— 两件事必须分开说，否则排除名单没法复核。
    accounted = {row["source_id"] for row in rows} | {entry["source_id"] for entry in author_excluded}
    for source_id in sorted(excluded - accounted):
        kind, _, rest = source_id.partition(":")
        entry = _omitted(
            {
                "source_id": source_id,
                "type": kind,
                "label": rest[:40],
                "bucket": "",
                "relevance": 0,
                "proximity": 0,
                "authority": 0,
                "requested_as": "excluded",
                "priority": None,
                "status": "",
                "project_id": "",
                "path": rest if kind == "note" else "",
                "locator": "",
                "content_fingerprint": "",
            },
            "excluded_by_author",
        )
        entry["was_candidate"] = False
        entry["detail"] = "该来源不在本次候选里，排除名单被如实接受"
        author_excluded.append(entry)

    profile = TASK_BUDGETS[clean_task]
    included, budget_omitted, gaps, model_input, pack_accounting = _pack(
        rows, max_chars=max_chars, max_tokens=max_tokens, profile=profile
    )
    omitted = scope_omitted + author_excluded + budget_omitted + pin_problems
    for problem in pin_problems:
        gaps.append(
            {"kind": "fixed_source_refused", "source_id": problem["source_id"], "detail": problem["reason"]}
        )
    if clip_count:
        gaps.append(
            {
                "kind": "scope_embedded_withheld",
                "source_id": "",
                "detail": f"{clip_count} 行里嵌着的记录被同一判定裁掉（笔记与正文那类行没有自己的 record 身份）",
            }
        )
    if coverage_gaps:
        gaps.append(
            {
                "kind": "scope_unannotated",
                "source_id": "",
                "detail": f"{coverage_gaps} 条候选缺认知/披露标注，按未知降级而不是当已知",
            }
        )
    if unjudged_memories:
        gaps.append(
            {
                "kind": "scope_memory_free_prose",
                "source_id": "",
                # 2026-09-27 DEC-005（OPEN-022 的裁定）：这些**不再进包**。
                # 缺口仍然要报，而且要报得准：模型要把"没带"读成"这一趟没核过"，
                # 而不是读成"项目里没有这份材料"（片 16 那条老理由）。
                "detail": (
                    f"{unjudged_memories} 条 Agent 记忆没有任何可判引用（工作记忆是自由文本）："
                    "本回合无法按视角判它 ⇒ 按 DEC-005 默认不进这一趟的包"
                ),
            }
        )
    if project_text_rows:
        gaps.append(
            {
                "kind": "scope_project_free_text",
                "source_id": "",
                # 只报数不报名（DEC-003①）：这一族的正文与身份都不许从缺口清单里绕回来
                "detail": (
                    f"{project_text_rows} 行是判不动的项目自由文本（作者规则文档与项目自带技能）"
                    "：按视角判它没有答案 ⇒ 按 DEC-005 默认不进这一趟的包"
                ),
            }
        )
    if clean_position is None and clean_purpose == "pov_generation":
        gaps.append(
            {"kind": "story_position_unknown", "source_id": "", "detail": "本次没给故事时点，历史阶段过滤未启用"}
        )
    if effective_purpose == "pov_missing":
        gaps.append(
            {
                "kind": "pov_viewer_unknown",
                "source_id": "",
                "detail": (
                    "POV 请求缺少视角人物（本章未设置，调用方也未提供）；本次上下文只包含当前现场、"
                    "作者指令与选段。请求人物范围资料前必须补齐视角，不会扩大到作者正典范围。"
                ),
            }
        )

    request = {
        "task_type": clean_task,
        "purpose": clean_purpose,
        "project_id": store.project_id,
        "chapter_id": (chapter or {}).get("id"),
        "session_chapter_id": _text(session_chapter_id) or None,
        "include_scene_window": include_scene_window,
        **({"allow_blank_chapter": True} if allow_blank_chapter else {}),
        "selection": clean_selection or None,
        "query": _text(query),
        "story_position_id": clean_position,
        "reader_position_id": clean_reader_position,
        "viewer_entity_id": clean_viewer,
        "author_request": _text(author_request),
        "fixed_source_ids": sorted(_text(item) for item in fixed_source_ids if _text(item)),
        "excluded_source_ids": sorted(excluded),
        "editor_selection": dict(editor_selection or {}) or None,
        "budget": {"max_chars": max_chars, "max_tokens": max_tokens},
        "tag_filters": sorted(_text(item) for item in tag_filters if _text(item)),
        "apply_viewer_filter": apply_viewer_filter,
        "notes_root": str(notes_root),
    }
    fingerprint_payload = {
        "policy_version": CONTEXT_POLICY_VERSION,
        "request": request,
        "ranking_keys": list(RANKING_KEYS),
        # Bind the complete discovered candidate pool as well as the selected bytes.
        # An update to a source that could change ranking or become selected must
        # invalidate the review even if today's budget omitted it.
        "candidate_dependencies": [
            {
                "source_id": row["source_id"],
                "label": row.get("label", ""),
                "path": row.get("path", ""),
                "locator": row.get("locator", ""),
                "revision_id": row.get("revision_id", ""),
                "content_fingerprint": row.get("content_fingerprint", ""),
                "scope": row.get("belief_projection", ""),
            }
            for row in rows
        ],
        "scope_omitted": [
            {
                "source_id": row.get("source_id", ""),
                "reason": row.get("reason", ""),
                "epistemic": row.get("epistemic", ""),
            }
            for row in scope_omitted
        ],
        "included": [
            {
                "source_id": item["source_id"],
                "bucket": item["bucket"],
                "content_fingerprint": item["content_fingerprint"],
                "included_chars": item["included_chars"],
                "partial": item["partial"],
            }
            for item in included
        ],
        "model_input_fingerprint": _sha(model_input),
    }

    selected_ids = {item["source_id"] for item in included}
    artifact: dict[str, Any] = {
        "preparation_id": f"prep_{_sha(json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True))[:20]}",
        "policy_version": CONTEXT_POLICY_VERSION,
        "project_id": store.project_id,
        "task_type": clean_task,
        "purpose": clean_purpose,
        # 要的那一档与真正用上那一档：POV 请求被降级成作者范围读时，这里就是证据
        "purpose_applied": effective_purpose,
        "viewer_entity_source": viewer_source,
        "request": request,
        "chapter": chapter,
        "viewer_entity_id": clean_viewer,
            "story_position_id": clean_position,
            "reader_position_id": clean_reader_position,
        "story_position_known": bool(clean_position and (store.get_position(clean_position) or {}).get("ordinal") is not None),
        "ranking_keys": list(RANKING_KEYS),
        "dependency_fingerprints": [
            {
                "source_id": row["source_id"],
                "revision_id": row.get("revision_id", ""),
                "content_fingerprint": row.get("content_fingerprint", ""),
                "belief_projection": row.get("belief_projection", ""),
            }
            for row in rows
        ],
        "budget": {
            "max_chars": max_chars,
            "max_tokens": max_tokens,
            "packable_chars": pack_accounting["packable_chars"],
            "packable_tokens": pack_accounting["packable_tokens"],
            "unused_tokens": pack_accounting["unused_tokens"],
            "borrowed_rows": pack_accounting["borrowed_rows"],
            "unused_chars": pack_accounting["unused_chars"],
            "used_chars": len(model_input),
            "used_tokens": estimate_context_tokens(model_input),
            # 两本账都摊开：打包时的增量估算 vs 拼好之后对真正发出那一串的重估。
            # 只报一份就等于把"谁先红"藏起来 —— 增量账偏保守（每条各自进位），
            # 所以它允许过的序列重估后可能已经越线，那一部分由整块退让处理并记在这里。
            "packer_token_estimate": pack_accounting["packer_used_tokens"],
            "reconciled_rows": pack_accounting["reconciled_rows"],
            "reserved_chars": max_chars - pack_accounting["packable_chars"],
            "estimated": True,
            "note": "字符与 Token 都是估算值（provider 派生），不冒充精确 Token 计数",
            "buckets": {
                bucket: {
                    "share": profile[bucket],
                    "quota_chars": pack_accounting["quotas"][bucket],
                    "left_chars": pack_accounting["left"][bucket],
                    "borrowed_chars": pack_accounting["borrowed_chars"][bucket],
                    # 同一份比例也分到 Token 那一格：只管字符时，一个中文桶就能花完整份 Token 预算
                    "quota_tokens": pack_accounting["token_quotas"][bucket],
                    "left_tokens": pack_accounting["left_tokens"][bucket],
                    "borrowed_tokens": pack_accounting["borrowed_tokens"][bucket],
                    "used_chars": sum(
                        item["included_chars"] for item in included if item["bucket"] == bucket
                    ),
                    "used_tokens": sum(
                        item["included_tokens"] for item in included if item["bucket"] == bucket
                    ),
                }
                for bucket in BUCKETS
            },
        },
        "included": included,
        "omitted": omitted,
        "coverage_gaps": gaps,
        "dedupe": {key: count for key, count in dedupe_counts.items() if count > 1},
        # 只有真的按视角筛过才说"已过滤"：适配层关掉这一格、或降级成作者范围读时，产物自己承认
        "viewer_filter_applied": effective_purpose == "pov_generation",
        "retrieval_source": rag_trace,
        # 作者点名的来源钉住了哪几格、哪几格被拒（不存在/别的项目）—— §8-3 要的就是这个可见性
        "pins": {
            "resolved": list(pin_report["resolved"]),
            "resolved_via": dict(pin_report.get("resolved_via") or {}),
            "refused": list(pin_report["refused"]),
        },
        "manifest": sorted(
            [
                {
                    "source_id": row["source_id"],
                    "bucket": row["bucket"],
                    "rank": row["rank"],
                    "sort_key": row["sort_key"],
                    "relevance": row["relevance"],
                    "proximity": row["proximity"],
                    "authority": row["authority"],
                    "selected": True,
                }
                for row in included
            ]
            + [
                {
                    "source_id": row["source_id"],
                    "bucket": row["bucket"],
                    "rank": -1,
                    "sort_key": [
                        "required" if row["required"] else "recalled",
                        row["bucket"],
                        int(row["proximity"]),
                        -int(row["relevance"]),
                        -int(row["authority"]),
                        row["source_id"],
                    ],
                    "relevance": int(row["relevance"]),
                    "proximity": int(row["proximity"]),
                    "authority": int(row["authority"]),
                    "selected": False,
                }
                for row in rows
                if row["source_id"] not in selected_ids
            ],
            key=lambda item: (0 if item["selected"] else 1, item["rank"], item["source_id"]),
        ),
        "model_input": model_input,
        "preview": {"drifted": False, "changes": [], "action": "use"},
    }
    artifact["fingerprint"] = _fingerprint(fingerprint_payload)
    return artifact


def check_preview(store: StoryStateStore, artifact: Mapping[str, Any]) -> dict[str, Any]:
    """预览与实际执行复用同一产物；版本一变就失效并说清哪一格变了。

    返回 `action='rebuild'` 时，调用方**不能**拿旧预览去执行新正文。
    """
    request = dict(artifact.get("request") or {})
    rebuilt = prepare_task_context(
        store,
        # `request` 是规范化后的回显（含 project_id 这类派生字段），重放只喂真正的入参
        **{key: value for key, value in request.items() if key in REQUEST_PARAMETERS},
    )
    previous_dependencies = {
        str(row.get("source_id") or ""): row
        for row in artifact.get("dependency_fingerprints") or []
        if isinstance(row, Mapping)
    }
    current_dependencies = {
        str(row.get("source_id") or ""): row
        for row in rebuilt.get("dependency_fingerprints") or []
        if isinstance(row, Mapping)
    }
    changes = [
        {
            "source_id": source_id,
            "recorded_revision": str(previous_dependencies.get(source_id, {}).get("revision_id") or ""),
            "current_revision": str(current_dependencies.get(source_id, {}).get("revision_id") or ""),
            "recorded_fingerprint": str(previous_dependencies.get(source_id, {}).get("content_fingerprint") or ""),
            "current_fingerprint": str(current_dependencies.get(source_id, {}).get("content_fingerprint") or ""),
        }
        for source_id in sorted(set(previous_dependencies) | set(current_dependencies))
        if previous_dependencies.get(source_id) != current_dependencies.get(source_id)
    ]
    drifted = bool(changes) or rebuilt.get("fingerprint") != artifact.get("fingerprint")
    if not drifted:
        return {
            "drifted": False,
            "changes": [],
            "action": "use",
            "current_fingerprint": rebuilt["fingerprint"],
            "preparation_id": rebuilt["preparation_id"],
        }
    return {
        "drifted": True,
        "changes": changes,
        "action": "rebuild",
        "current_fingerprint": rebuilt["fingerprint"],
        "previous_fingerprint": artifact.get("fingerprint"),
        "preparation_id": rebuilt["preparation_id"],
    }
