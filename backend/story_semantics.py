"""Project-scoped semantic analysis for the current Markdown editor.

The semantic layer is intentionally an adapter over the existing note and
Story state stores.  It recognizes only author-authored ``[[...]]`` links;
ordinary prose is never silently converted into canon references.  Results
carry the project, chapter revision, canon head, and input fingerprint so a
caller can keep stale analysis out of a commit or refactor operation.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import unicodedata
from typing import Any, Iterable

from .story_state import StoryStateError, StoryStateStore


SEMANTIC_SERVICE_VERSION = "0.3.0-alpha.1"
SYMBOL_INDEX_VERSION = "story-symbol-index-1"
STORY_RULES_VERSION = "story-rules-1"

TYPE_ALIASES = {
    "人物": "character",
    "character": "character",
    "角色": "character",
    "势力": "faction",
    "faction": "faction",
    "组织": "organization",
    "organization": "organization",
    "地点": "place",
    "location": "place",
    "place": "place",
    "道具": "item",
    "物件": "item",
    "item": "item",
    "事件": "event",
    "event": "event",
    "伏笔": "thread",
    "故事线": "thread",
    "thread": "thread",
    "世界规则": "world_rule",
    "world_rule": "world_rule",
    "术语": "term",
    "term": "term",
}

TYPE_LABELS = {
    "character": "人物",
    "faction": "势力",
    "organization": "组织",
    "place": "地点",
    "item": "物件",
    "event": "事件",
    "thread": "伏笔",
    "world_rule": "世界规则",
    "term": "术语",
}

_LINK_PATTERN = re.compile(r"\[\[([^\]\n]+)\]\]")
_HEADING_PATTERN = re.compile(r"^(#{1,6})[ \t]+([^\n]+)$", re.MULTILINE)


class SemanticError(StoryStateError):
    """Raised when semantic analysis cannot be safely completed."""


def _normalize(value: Any) -> str:
    return unicodedata.normalize("NFC", str(value or "")).strip()


def _normalize_type(value: Any) -> str | None:
    raw = _normalize(value)
    return TYPE_ALIASES.get(raw) or TYPE_ALIASES.get(raw.casefold())


def _stable_fingerprint(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_entity(entity: dict[str, Any]) -> dict[str, Any]:
    raw_type = entity.get("kind", entity.get("type", ""))
    return {
        "id": _normalize(entity.get("id")),
        "project_id": _normalize(entity.get("project_id", entity.get("projectId"))),
        "kind": _normalize_type(raw_type) or _normalize(raw_type),
        "name": _normalize(entity.get("name", entity.get("label"))),
        "aliases": [
            _normalize(alias)
            for alias in (entity.get("aliases") or [])
            if _normalize(alias)
        ],
        "status": _normalize(entity.get("status")) or "active",
    }


def build_symbol_index(store: StoryStateStore) -> dict[str, Any]:
    """Build a deterministic index from entities in the current project."""
    entities = [
        _normalize_entity(entity)
        for entity in store.list_entities(status=None)
        if _normalize(entity.get("id")) and _normalize(entity.get("name"))
    ]
    entities.sort(key=lambda entity: (entity["id"], entity["name"]))
    return {
        "project_id": store.project_id,
        "symbol_index_version": SYMBOL_INDEX_VERSION,
        "symbols": entities,
        "input_fingerprint": _stable_fingerprint(
            [
                [
                    entity["id"],
                    entity["project_id"],
                    entity["kind"],
                    entity["name"],
                    entity["aliases"],
                    entity["status"],
                ]
                for entity in entities
            ]
        ),
    }


def _parse_link(raw_target: str) -> dict[str, str | None]:
    content = _normalize(raw_target)
    separator = content.find("|")
    target = _normalize(content if separator == -1 else content[:separator])
    label = _normalize("" if separator == -1 else content[separator + 1 :])
    slash = target.find("/")
    type_label = _normalize(target[:slash]) if slash != -1 else ""
    identifier = _normalize(target if slash == -1 else target[slash + 1 :])
    return {
        "raw": content,
        "target": target,
        "label": label or identifier,
        "type_hint": _normalize_type(type_label) if type_label else None,
        "type_label": type_label or None,
        "identifier": identifier,
    }


def _resolve_link(
    parsed: dict[str, str | None],
    entities: list[dict[str, Any]],
    project_id: str,
) -> dict[str, Any]:
    visible = [
        entity
        for entity in entities
        if not entity["project_id"] or entity["project_id"] == project_id
    ]
    identifier = str(parsed["identifier"] or "")
    type_hint = parsed["type_hint"]
    by_id = next((entity for entity in visible if entity["id"] == identifier), None)
    if by_id is not None:
        if type_hint and by_id["kind"] != type_hint:
            return {
                "state": "invalid",
                "entity": by_id,
                "diagnostic": (
                    "type_mismatch",
                    f"链接类型为{parsed['type_label'] or '未指定'}，但对象是{TYPE_LABELS.get(by_id['kind'], by_id['kind'])}。",
                    "error",
                ),
            }
        if by_id["status"] == "archived":
            return {
                "state": "stale",
                "entity": by_id,
                "diagnostic": (
                    "stale_reference",
                    f"链接目标“{by_id['name']}”已归档，当前引用需要复核。",
                    "warning",
                ),
            }
        return {"state": "confirmed", "entity": by_id}

    candidates = [
        entity
        for entity in visible
        if (not type_hint or entity["kind"] == type_hint)
        and (entity["name"] == identifier or identifier in entity["aliases"])
    ]
    if len(candidates) > 1:
        return {
            "state": "ambiguous",
            "entity": None,
            "candidates": candidates,
            "diagnostic": (
                "ambiguous_reference",
                f"“{identifier}”匹配多个{parsed['type_label'] or '故事对象'}，请选择稳定 ID。",
                "warning",
            ),
        }
    if len(candidates) == 1:
        entity = candidates[0]
        if entity["status"] == "archived":
            return {
                "state": "stale",
                "entity": entity,
                "diagnostic": (
                    "stale_reference",
                    f"链接目标“{entity['name']}”已归档，当前引用需要复核。",
                    "warning",
                ),
            }
        return {"state": "confirmed", "entity": entity}
    return {
        "state": "unresolved",
        "entity": None,
        "diagnostic": (
            "unresolved_reference",
            f"找不到当前项目中的对象“{identifier}”，链接仍保持待确认。",
            "warning",
        ),
    }


def _reference(match: re.Match[str], parsed: dict[str, str | None], resolution: dict[str, Any]) -> dict[str, Any]:
    raw = match.group(0)
    label = str(parsed["label"] or "")
    label_offset = raw.find(label)
    label_start = match.start() + max(2, label_offset)
    entity = resolution.get("entity") or {}
    return {
        "id": f"reference:{match.start()}:{match.end()}",
        "start": match.start(),
        "end": match.end(),
        "label_start": label_start,
        "label_end": label_start + len(label),
        "raw": raw,
        "target": parsed["target"],
        "label": label,
        "type_hint": parsed["type_hint"],
        "type_label": parsed["type_label"],
        "entity_id": entity.get("id"),
        "entity_kind": entity.get("kind") or parsed["type_hint"],
        "state": resolution["state"],
        "candidate_entity_ids": [item["id"] for item in resolution.get("candidates", [])],
    }


def _heading_symbols(text: str) -> list[dict[str, Any]]:
    symbols: list[dict[str, Any]] = []
    for match in _HEADING_PATTERN.finditer(text):
        label = _normalize(match.group(2))
        label_start = match.start() + match.group(0).find(match.group(2))
        symbols.append(
            {
                "id": f"heading:{match.start()}",
                "kind": "heading",
                "level": len(match.group(1)),
                "label": label,
                "start": match.start(),
                "end": match.end(),
                "label_start": label_start,
                "label_end": label_start + len(match.group(2)),
            }
        )
    return symbols


def _document_text(
    store: StoryStateStore,
    chapter: dict[str, Any],
    notes_root: str | Path | None = None,
) -> str:
    root = Path(notes_root).expanduser().resolve() if notes_root is not None else store.vault_root
    relative = PurePosixPath(str(chapter["note_path"]).replace("\\", "/"))
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise SemanticError("chapter note path is unsafe")
    path = root.joinpath(*relative.parts).resolve()
    if root.resolve() not in path.parents:
        raise SemanticError("chapter note path escapes project root")
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except OSError as exc:
        raise SemanticError("could not read chapter note") from exc


def analyze_story_document(
    store: StoryStateStore,
    chapter_id: str,
    text: str | None = None,
    *,
    document_revision: str | None = None,
    canon_commit_id: str = "",
    rules_version: str = STORY_RULES_VERSION,
    symbol_index_version: str = SYMBOL_INDEX_VERSION,
    notes_root: str | Path | None = None,
) -> dict[str, Any]:
    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        raise SemanticError("chapter not found")
    normalized_text = _document_text(store, chapter, notes_root) if text is None else str(text)
    index = build_symbol_index(store)
    entities = index["symbols"]
    references: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    for match in _LINK_PATTERN.finditer(normalized_text):
        parsed = _parse_link(match.group(1))
        if not parsed["identifier"]:
            continue
        resolution = _resolve_link(parsed, entities, store.project_id)
        reference = _reference(match, parsed, resolution)
        references.append(reference)
        if resolution.get("diagnostic"):
            code, message, severity = resolution["diagnostic"]
            diagnostics.append(
                {
                    "id": f"{code}:{reference['start']}:{reference['end']}",
                    "code": code,
                    "severity": severity,
                    "message": message,
                    "start": reference["start"],
                    "end": reference["end"],
                    "reference_id": reference["id"],
                }
            )

    input_fingerprint = _stable_fingerprint(
        {
            "service_version": SEMANTIC_SERVICE_VERSION,
            "project_id": store.project_id,
            "chapter_id": chapter_id,
            "document_revision": document_revision or chapter["current_revision_id"],
            "canon_commit_id": canon_commit_id,
            "text": normalized_text,
            "symbol_index": index["input_fingerprint"],
        }
    )
    snapshot = {
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "chapter_revision_id": document_revision or chapter["current_revision_id"],
        "canon_commit_id": _normalize(canon_commit_id),
        "symbol_index_version": symbol_index_version,
        "rules_version": rules_version,
        "input_fingerprint": input_fingerprint,
    }
    tokens = [
        {
            "id": f"token:{reference['id']}",
            "type": reference["entity_kind"] or "reference",
            "state": reference["state"],
            "start": reference["label_start"],
            "end": reference["label_end"],
            "reference_id": reference["id"],
        }
        for reference in references
    ]
    return {
        "service_version": SEMANTIC_SERVICE_VERSION,
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "snapshot": snapshot,
        "symbol_index": index,
        "symbols": _heading_symbols(normalized_text),
        "references": references,
        "tokens": tokens,
        "diagnostics": diagnostics,
    }


def find_story_references(
    store: StoryStateStore,
    entity_id: str,
    *,
    limit: int = 200,
    offset: int = 0,
    notes_root: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Find explicit references to one entity across current project chapters.

    `offset` 供"先判范围再截断"那条链往下走：指认按 `store.list_chapters()` 的顺序（`updated_at, id`）
    逐章抽出，同一趟里是确定顺序，翻页不重不漏。
    """
    entity_id = _normalize(entity_id)
    if store.get_entity(entity_id) is None:
        raise SemanticError("entity not found")
    if not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise SemanticError("limit must be between 1 and 1000")
    if not isinstance(offset, int) or offset < 0:
        raise SemanticError("offset must be a non-negative integer")
    results: list[dict[str, Any]] = []
    skipped = 0
    for chapter in store.list_chapters():
        analysis = analyze_story_document(store, chapter["id"], notes_root=notes_root)
        for reference in analysis["references"]:
            if reference["entity_id"] != entity_id:
                continue
            if skipped < offset:
                skipped += 1
                continue
            results.append(
                {
                    "project_id": store.project_id,
                    "chapter_id": chapter["id"],
                    "chapter_title": chapter["title"],
                    "note_path": chapter["note_path"],
                    **reference,
                }
            )
            if len(results) >= limit:
                return results
    return results


def preview_refactor(
    store: StoryStateStore,
    chapter_id: str,
    text: str | None,
    *,
    entity_id: str,
    replacement: str,
) -> dict[str, Any]:
    entity_id = _normalize(entity_id)
    replacement = _normalize(replacement)
    if not entity_id:
        raise SemanticError("entity_id is required")
    if not replacement:
        raise SemanticError("replacement is required")
    if "[[" in replacement or "]]" in replacement or "\n" in replacement:
        raise SemanticError("replacement must be a single link label")
    if store.get_entity(entity_id) is None:
        raise SemanticError("entity not found")
    analysis = analyze_story_document(store, chapter_id, text)
    changes: list[dict[str, Any]] = []
    for reference in analysis["references"]:
        if reference["entity_id"] != entity_id:
            continue
        target = reference["target"]
        next_raw = f"[[{target}|{replacement}]]"
        changes.append(
            {
                "reference_id": reference["id"],
                "start": reference["start"],
                "end": reference["end"],
                "original": reference["raw"],
                "replacement": next_raw,
            }
        )
    return {
        "status": "preview",
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "entity_id": entity_id,
        "replacement": replacement,
        "input_fingerprint": analysis["snapshot"]["input_fingerprint"],
        "changes": changes,
        "text": _document_text(store, store.get_chapter(chapter_id)) if text is None else str(text),
    }


def apply_refactor(
    store: StoryStateStore,
    adapter: Any,
    chapter_id: str,
    *,
    entity_id: str,
    replacement: str,
    expected_revision_id: str | None,
    expected_input_fingerprint: str,
) -> dict[str, Any]:
    """Apply an already previewed ChangeSet as one new chapter revision."""
    chapter = adapter.get(chapter_id)
    if chapter is None:
        raise SemanticError("chapter not found")
    current_text = str(chapter.get("content") or "")
    preview = preview_refactor(
        store,
        chapter_id,
        current_text,
        entity_id=entity_id,
        replacement=replacement,
    )
    if not expected_input_fingerprint or expected_input_fingerprint != preview["input_fingerprint"]:
        raise SemanticError("stale semantic preview")
    if expected_revision_id and expected_revision_id != chapter["current_revision_id"]:
        raise SemanticError(
            f"revision conflict: expected {expected_revision_id}, current {chapter['current_revision_id']}"
        )
    if not preview["changes"]:
        raise SemanticError("no semantic changes")

    next_text = current_text
    for change in reversed(preview["changes"]):
        next_text = next_text[: change["start"]] + change["replacement"] + next_text[change["end"] :]
    updated = adapter.update(
        chapter_id,
        expected_revision_id=expected_revision_id or chapter["current_revision_id"],
        content=next_text,
        content_supplied=True,
        operation_id=f"semantic-refactor:{chapter_id}:{expected_input_fingerprint}",
    )
    return {
        "status": "applied",
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "entity_id": entity_id,
        "changes": preview["changes"],
        "input_fingerprint": preview["input_fingerprint"],
        "chapter": updated,
    }
