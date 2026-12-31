"""On-stage character cognition asymmetry & chapter scene-beat helpers.

Reuses existing ``story_cognitions`` and ``story_disclosures`` tables (project-scoped)
without modifying canon. Produces read-only prompts and review risk checks.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .story_blueprint_rules import SCENE_BEAT_KIND_LABELS, chapter_blueprint_projection

STANCE_LABELS: dict[str, str] = {
    "knows": "知道",
    "believes": "相信",
    "misbelieves": "误解",
    "doubts": "怀疑",
    "unaware": "明确不知情",
}


def _record_label(store: Any, record_type: str, record_id: str) -> str:
    try:
        if record_type == "thread":
            row = store.get_thread(record_id)
            return str(row.get("title") or record_id) if row else record_id
        if record_type == "event":
            row = store.get_event(record_id)
            return str(row.get("title") or record_id) if row else record_id
        if record_type == "fact":
            row = store.get_fact(record_id)
            if row:
                return str(row.get("object_value") or row.get("predicate") or record_id)
        if record_type == "relationship":
            row = store.get_relationship(record_id)
            if row:
                return str(row.get("relation_type") or record_id)
        if record_type == "thread_node":
            row = store.get_thread_node(record_id)
            if row:
                return str(row.get("note") or row.get("stage") or record_id)
    except Exception:
        return record_id
    return record_id


def _onstage_ids_for_chapter(
    store: Any,
    chapter: Mapping[str, Any] | None,
    explicit_entity_ids: Iterable[str],
) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def _push(raw_id: Any) -> None:
        clean = str(raw_id or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            ordered.append(clean)

    for entity_id in explicit_entity_ids:
        _push(entity_id)
    if chapter:
        _push(chapter.get("pov_entity_id"))
        for participant in chapter.get("participant_entity_ids") or ():
            _push(participant)
        content, _ = chapter_blueprint_projection(chapter)
        for beat in content.get("scene_beats") or ():
            if isinstance(beat, Mapping):
                _push(beat.get("active_entity_id"))
    return ordered


def compute_onstage_cognition_gaps(
    store: Any,
    *,
    chapter_id: str | None = None,
    onstage_entity_ids: Iterable[str] = (),
    position_id: str | None = None,
) -> dict[str, Any]:
    """Compute read-only cognition asymmetry hints across onstage characters."""

    chapter = store.get_chapter(chapter_id) if chapter_id else None
    onstage_ids = _onstage_ids_for_chapter(store, chapter, onstage_entity_ids)
    onstage_set = set(onstage_ids)
    if not onstage_set:
        return {
            "project_id": store.project_id,
            "chapter_id": chapter_id,
            "onstage_entity_ids": [],
            "gap_count": 0,
            "items": [],
            "prompt_block": "",
        }

    resolved_position_id = str(position_id or "").strip() or None
    positions = store.list_positions()
    if resolved_position_id is None and chapter_id:
        for pos in positions:
            if pos.get("chapter_id") == chapter_id:
                resolved_position_id = pos["id"]
                break

    ordinals: dict[str, float] = {
        str(pos["id"]): float(pos["ordinal"])
        for pos in positions
        if pos.get("ordinal") is not None
    }
    at_rank = ordinals.get(resolved_position_id) if resolved_position_id else None

    entities_by_id = {row["id"]: row for row in store.list_entities(status=None)}
    disclosures = store.list_disclosures(audience="reader")
    disclosed_keys: set[tuple[str, str]] = set()
    for disc in disclosures:
        pos_id = str(disc.get("position_id") or "")
        disc_rank = ordinals.get(pos_id) if pos_id else None
        if at_rank is not None and disc_rank is not None and disc_rank > at_rank:
            continue
        disclosed_keys.add((str(disc.get("record_type") or ""), str(disc.get("record_id") or "")))

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for cog in store.list_cognitions():
        knower_id = str(cog.get("knower_entity_id") or "")
        if knower_id not in onstage_set:
            continue
        active = store._cognition_is_active(cog, at_rank, ordinals)
        if active is False:
            continue
        entity = entities_by_id.get(knower_id) or {}
        stance = str(cog.get("stance") or "knows")
        key = (str(cog.get("record_type") or ""), str(cog.get("record_id") or ""))
        grouped.setdefault(key, []).append(
            {
                "entity_id": knower_id,
                "entity_name": str(entity.get("name") or knower_id),
                "stance": stance,
                "stance_label": STANCE_LABELS.get(stance, stance),
                "content": str(cog.get("content") or "").strip(),
            }
        )

    items: list[dict[str, Any]] = []
    prompt_lines: list[str] = []
    for (rec_type, rec_id), hints in grouped.items():
        stances = {h["stance"] for h in hints}
        has_gap = len(stances) > 1 or bool(stances & {"unaware", "misbelieves", "doubts"})
        if not has_gap:
            continue
        label = _record_label(store, rec_type, rec_id)
        reader_disclosed = (rec_type, rec_id) in disclosed_keys
        items.append(
            {
                "record_type": rec_type,
                "record_id": rec_id,
                "record_label": label,
                "has_gap": has_gap,
                "reader_disclosed": reader_disclosed,
                "hints": hints,
            }
        )
        for h in hints:
            detail = f"（{h['content']}）" if h["content"] else ""
            prompt_lines.append(
                f"- {h['entity_name']} 对「{label}」：{h['stance_label']}{detail}"
                + (" [写前严禁在其对白中点破]" if h["stance"] == "unaware" else "")
            )

    prompt_block = (
        "<onstage-cognition-gaps>\n" + "\n".join(prompt_lines) + "\n</onstage-cognition-gaps>"
        if prompt_lines
        else ""
    )
    return {
        "project_id": store.project_id,
        "chapter_id": chapter_id,
        "onstage_entity_ids": onstage_ids,
        "gap_count": len(items),
        "items": items,
        "prompt_block": prompt_block,
    }


def format_scene_beats_prompt(chapter_content: Mapping[str, Any] | None) -> str:
    """Format chapter scene_beats as a compact structured guide for Agent turns."""

    if not isinstance(chapter_content, Mapping):
        return ""
    beats = chapter_content.get("scene_beats")
    if not isinstance(beats, list) or not beats:
        return ""
    lines: list[str] = []
    for idx, beat in enumerate(beats, start=1):
        if not isinstance(beat, Mapping):
            continue
        kind = str(beat.get("beat_kind") or "").strip() or "scene"
        kind_label = SCENE_BEAT_KIND_LABELS.get(kind, kind)
        title = str(beat.get("title") or f"第 {idx} 场").strip()
        lines.append(f"{idx}. {title} [{kind_label}]")
        for field, label in (
            ("action", "行动"), ("outcome", "结果"), ("emotion", "情绪"),
            ("subtext", "潜台词"), ("hook_label", "悬念"),
        ):
            value = str(beat.get(field) or "").strip()
            if value:
                lines.append(f"   {label}：{value}")
    if not lines:
        return ""
    return "<chapter-scene-beats>\n" + "\n".join(lines) + "\n</chapter-scene-beats>"


def scan_unaware_cognition_leaks(body: str, gaps: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flag paragraphs where an explicitly unaware character co-occurs with a withheld topic."""

    text = str(body or "")
    if not text.strip():
        return []
    paragraphs = text.splitlines()
    findings: list[dict[str, Any]] = []
    for item in gaps.get("items") or ():
        if item.get("reader_disclosed"):
            pass
        record_label = str(item.get("record_label") or "").strip()
        if len(record_label) < 2:
            continue
        for hint in item.get("hints") or ():
            if hint.get("stance") != "unaware":
                continue
            name = str(hint.get("entity_name") or "").strip()
            if len(name) < 1:
                continue
            for p_idx, paragraph in enumerate(paragraphs, start=1):
                stripped = paragraph.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if name in stripped and record_label in stripped:
                    findings.append(
                        {
                            "rule_id": "cognition.unaware_leak_risk",
                            "severity": "warning",
                            "message": (
                                f"第 {p_idx} 段出现信息边界风险：在场角色【{name}】对「{record_label}」处于不知情状态，"
                                "但同段同时提及两者，请核对对白或心理是否说破"
                            ),
                            "source": {
                                "paragraph_index": p_idx,
                                "entity_id": hint["entity_id"],
                                "record_type": item["record_type"],
                                "record_id": item["record_id"],
                                "excerpt": stripped[:140],
                            },
                        }
                    )
                    break
    return findings
