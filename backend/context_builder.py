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
from .story_rag import retrieve_story_context
from .story_state import StoryStateError, StoryStateStore
from .story_knowledge import STORY_ENTRY_DEFINITIONS, normalize_tag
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
CONTEXT_BUILDER_VERSION = "0.4.1"


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return str(value).strip()


def _short(value: Any, limit: int = 1400) -> str:
    text = _text(value).replace("\x00", "")
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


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
) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "type": source_type,
        "label": _text(label) or source_id,
        "path": path,
        "locator": locator,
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


def _story_sources(
    store: StoryStateStore,
    *,
    query: str,
    scene: str,
    chapter: Mapping[str, Any] | None,
    scope: str,
) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    entities = {item["id"]: item for item in store.list_entities(status=None)}
    if chapter:
        participant_ids = list(chapter.get("participant_entity_ids") or [])
        if chapter.get("pov_entity_id"):
            participant_ids.insert(0, chapter["pov_entity_id"])
        for entity_id in dict.fromkeys(participant_ids):
            entity_source = _entity_source(store, entity_id, priority=20, reason="当前章节视角或参与者")
            if entity_source:
                sources.append(entity_source)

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
            )
        )

    for relationship in store.list_relationships():
        if relationship.get("status") not in {"active", "confirmed", "proposed"}:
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
                reason="已记录的故事关系",
                project_id=store.project_id,
                status=relationship.get("status", ""),
            )
        )

    for thread in store.list_threads():
        if thread.get("status") not in {"open", "active", "proposed"}:
            continue
        sources.append(
            _source(
                f"thread:{thread['id']}",
                "thread",
                thread.get("title", "故事线"),
                thread.get("summary", ""),
                priority=40,
                reason="尚未关闭的故事线或伏笔",
                project_id=store.project_id,
                status=thread.get("status", ""),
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
        chapter_list = store.list_chapters()
        try:
            current_index = next(index for index, item in enumerate(chapter_list) if item["id"] == chapter["id"])
        except StopIteration:
            current_index = len(chapter_list)
        for previous in chapter_list[:current_index]:
            note_path = _text(previous.get("note_path")).replace("\\", "/")
            if note_path not in note_map:
                continue
            content = get_note_content(str(root), note_path) or ""
            sources.append(
                _source(
                    f"chapter:{previous['id']}",
                    "chapter",
                    previous.get("title", Path(note_path).stem),
                    content,
                    priority=50,
                    reason="当前章节之前的正文",
                    project_id=store.project_id,
                    path=note_path,
                    status=previous.get("status", ""),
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
            source = _source(
                f"note:{path}",
                "note",
                result.get("title", Path(path).stem),
                "\n".join(item for item in (result.get("snippet", ""), *evidence_lines) if item),
                priority=70,
                reason=f"混合 RAG 命中：{channel_label}",
                project_id=store.project_id,
                path=path,
                locator="search-snippet",
            )
            source.update(
                {
                    "channels": channels,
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


def build_context(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    scene: str,
    chapter_id: str | None = None,
    query: str = "",
    tag_filters: Iterable[str] = (),
    source_ids: Iterable[str] = (),
    max_chars: int = 12_000,
    max_tokens: int | None = None,
    scope: str = "pov",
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

    chapter = store.get_chapter(chapter_id) if chapter_id else None
    if chapter_id and chapter is None:
        raise StoryStateError("chapter not found")

    rag_context = retrieve_story_context(
        notes_root,
        store,
        _text(query),
        limit=100,
        include_story_data=False,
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
    # canon.  The outer packer applies the same provider-derived budget.
    candidates.extend(
        AgentMemoryStore(store).context_sources(
            _text(query),
            limit=8,
        )
    )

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
    for source_id in requested_source_ids:
        if source_id in merged:
            merged[source_id]["priority"] = -1
            merged[source_id]["reason"] = "作者固定来源；" + merged[source_id].get("reason", "")
        elif source_id.startswith("entity:"):
            entity_source = _entity_source(store, source_id.split(":", 1)[1], priority=-1, reason="作者固定来源")
            if entity_source:
                merged[source_id] = entity_source
        elif source_id.startswith("note:"):
            path = source_id.split(":", 1)[1]
            content = get_note_content(str(Path(notes_root).expanduser().resolve()), path)
            if content is not None:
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

    ordered = sorted(merged.values(), key=lambda item: (int(item["priority"]), item["source_id"]))
    used = 0
    used_tokens = 0
    selected: list[dict[str, Any]] = []
    for item in ordered:
        text = item.get("text", "")
        block = "\n".join(
            part
            for part in (
                f"[{item['type']}] {item['label']}",
                f"来源：{item['path']}" if item.get("path") else "",
                text,
            )
            if part
        )
        separator = "\n\n" if selected else ""
        available = max_chars - used - len(separator)
        if available <= 0:
            item["omitted_reason"] = "超出上下文预算"
            continue
        if len(block) > available:
            block = block[:available]
        separator_tokens = estimate_context_tokens(separator)
        if max_tokens is not None:
            available_tokens = max_tokens - used_tokens - separator_tokens
            if available_tokens <= 0:
                item["omitted_reason"] = "超出上下文 Token 预算"
                continue
            block = truncate_context_tokens(block, available_tokens)
            if not block:
                item["omitted_reason"] = "超出上下文 Token 预算"
                continue
        item["selected"] = True
        item["included_chars"] = len(block)
        item["included_tokens"] = estimate_context_tokens(block)
        item["_model_block"] = block
        selected.append(item)
        used += len(separator) + len(block)
        used_tokens += separator_tokens + item["included_tokens"]

    model_input = "\n\n".join(str(item.get("_model_block") or "") for item in selected)[:max_chars]
    if max_tokens is not None:
        model_input = truncate_context_tokens(model_input, max_tokens)
    # The final string is the actual provider-facing payload. Recalculate the
    # counter after both guards so the audit budget never reports the pre-cut
    # candidate total.
    used_tokens = estimate_context_tokens(model_input)

    manifest = []
    for item in ordered:
        public = {
            key: value
            for key, value in item.items()
            if key not in {"text", "_model_block"}
        }
        manifest.append(public)
    visible_sources = [
        {
            "source_id": item["source_id"],
            "type": item["type"],
            "label": item["label"],
            "path": item.get("path", ""),
            "locator": item.get("locator", ""),
            "excerpt": item.get("excerpt", ""),
            "content_fingerprint": item.get("content_fingerprint", ""),
            "project_id": store.project_id,
        }
        for item in ordered
    ]
    fingerprint = _fingerprint(
        {
            "project_id": store.project_id,
            "scene": scene,
            "chapter_id": chapter_id or "",
            "chapter_revision_id": (chapter or {}).get("current_revision_id", ""),
            "query": _text(query),
            "tag_filters": sorted(normalize_tag(tag) for tag in tag_filters if normalize_tag(tag)),
            "source_ids": sorted(requested_source_ids),
            "scope": scope,
            "retrieval": rag_context.get("trace", {}),
            "retrieval_input_fingerprint": rag_context.get("input_fingerprint", ""),
            "retrieval_index": rag_context.get("index", {}),
            "manifest": [
                (
                    item["source_id"],
                    item.get("content_fingerprint", ""),
                    item["selected"],
                    item["included_chars"],
                    item.get("included_tokens", 0),
                    item["omitted_reason"],
                )
                for item in manifest
            ],
        }
    )
    return {
        "project_id": store.project_id,
        "scene": scene,
        "chapter_id": chapter_id or "",
        "scope": scope,
        "builder_version": CONTEXT_BUILDER_VERSION,
        "retrieval_mode": rag_context.get("retrieval_mode", "hybrid"),
        "provider_status": rag_context.get("provider_status", "offline"),
        "retrieval": rag_context.get("trace", {}),
        "retrieval_index": rag_context.get("index", {}),
        "reranker": rag_context.get("reranker", {}),
        "graph_result_count": len(rag_context.get("graph_results", [])),
        "project_summary": _project_inventory(notes_root, store),
        "fingerprint": fingerprint,
        "manifest": manifest,
        "visible_sources": visible_sources,
        "model_input": model_input,
        "budget": {
            "max_chars": max_chars,
            "used_chars": len(model_input),
            "max_tokens": max_tokens,
            "used_tokens": used_tokens,
            "candidate_count": len(ordered),
            "selected_count": len(selected),
            "omitted_count": sum(1 for item in ordered if item.get("omitted_reason")),
        },
    }
