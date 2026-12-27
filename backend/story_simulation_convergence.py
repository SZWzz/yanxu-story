"""Convergence distiller: turn a multi-agent simulation into reviewable blueprint beats & prose prompt.

Never mutates canon or prose directly; outputs a staged draft dict ready for author
review, blueprint working-draft adoption, or prefilling the main Agent Composer.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .story_simulation_rules import normalize_convergence_beats
from .story_style_compiler import compile_style_rules, infer_scene_type_from_text


def _distill_beat_title(public_text: str, *, max_chars: int = 48) -> str:
    """Prefer a complete opening sentence/clause instead of a crude 28-char chop."""
    clean = " ".join(public_text.split())
    if len(clean) <= max_chars:
        return clean
    # Look for a natural sentence boundary within max_chars (or slightly before).
    for sep in ("。", "！", "？", "；", "!", "?", ";"):
        idx = clean.find(sep)
        if 4 <= idx < max_chars:
            return clean[: idx + 1]
    for sep in ("，", ",", "："):
        idx = clean.rfind(sep, 12, max_chars)
        if idx >= 12:
            return clean[:idx].rstrip() + "…"
    return clean[: max_chars - 1].rstrip() + "…"


def build_convergence_draft(
    *,
    binding: Mapping[str, Any],
    stage_entries: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    cast_by_id = {
        str(member.get("actor_id") or ""): member
        for member in (binding.get("cast") or ())
        if isinstance(member, Mapping)
    }

    raw_beats: list[dict[str, Any]] = []
    resource_warnings: list[str] = []
    cognition_hints: list[str] = []
    summary_lines: list[str] = []

    visible_entries = [
        entry for entry in stage_entries
        if isinstance(entry, Mapping) and str(entry.get("public_text") or "").strip()
    ]
    total = len(visible_entries)
    for idx, entry in enumerate(visible_entries):
        actor_id = str(entry.get("actor_id") or "")
        member = cast_by_id.get(actor_id) or {}
        role_kind = str(entry.get("role_kind") or member.get("role_kind") or "character")
        name = str(member.get("name") or actor_id or "参与者")
        public_text = str(entry.get("public_text") or "").strip()
        summary_lines.append(f"- {name}（{role_kind}）：{public_text[:180]}")

        for warning in entry.get("resource_warnings") or ():
            text = str(warning).strip()
            if text and text not in resource_warnings:
                resource_warnings.append(text)
        for hint in entry.get("cognition_hints") or ():
            text = str(hint).strip()
            if text and text not in cognition_hints:
                cognition_hints.append(text)

        if idx == 0:
            beat_kind = "opening"
        elif idx == total - 1:
            beat_kind = "hook"
        elif role_kind in {"analyst", "critic"}:
            beat_kind = "reveal"
        else:
            beat_kind = "conflict"

        title_snippet = _distill_beat_title(public_text, max_chars=48)
        raw_beats.append(
            {
                "beat_kind": beat_kind,
                "title": f"{name}：{title_snippet}",
                "active_entity_id": str(member.get("entity_id") or ""),
                "subtext": str(entry.get("private_monologue") or _distill_beat_title(public_text, max_chars=120)).strip(),
            }
        )

    room_mode = str(binding.get("room_mode") or "simulation").strip().lower()
    scene_beats = normalize_convergence_beats(raw_beats) if room_mode != "collaboration" else []
    action_items: list[dict[str, str]] = []
    if room_mode == "collaboration":
        for idx, entry in enumerate(visible_entries[:12], start=1):
            actor_id = str(entry.get("actor_id") or "")
            member = cast_by_id.get(actor_id) or {}
            name = str(member.get("name") or actor_id or "成员")
            public_text = str(entry.get("public_text") or "").strip()
            action_items.append(
                {
                    "item_id": f"act_{idx}",
                    "owner": name,
                    "summary": public_text.replace("\n", " ")[:140],
                }
            )
    return {
        "status": "staged_draft",
        "mode": room_mode,
        "project_id": str(binding.get("project_id") or ""),
        "group_id": str(binding.get("group_id") or ""),
        "chapter_id": str(binding.get("chapter_id") or ""),
        "title": str(binding.get("title") or ("协作结论摘要" if room_mode == "collaboration" else "推演收敛草案")),
        "scene_goal": str(binding.get("scene_goal") or ""),
        "summary": "\n".join(summary_lines[:16]) if summary_lines else (
            "尚无已完成的协作发言。" if room_mode == "collaboration" else "尚无已完成的推演发言。"
        ),
        "scene_beats": scene_beats,
        "action_items": action_items,
        "resource_warnings": resource_warnings,
        "cognition_hints": cognition_hints,
    }


def build_prose_writing_prompt(
    draft: Mapping[str, Any],
    *,
    book_blueprint: Mapping[str, Any] | None = None,
    viewer_name: str = "",
) -> str:
    """Build a main-Agent handoff prompt for either collaboration synthesis or fictional drafting."""
    room_mode = str(draft.get("mode") or "simulation").strip().lower()
    scene_goal = str(draft.get("scene_goal") or "").strip()
    title = str(draft.get("title") or "当前主题").strip()
    summary = str(draft.get("summary") or "").strip()
    beats = list(draft.get("scene_beats") or ())
    action_items = list(draft.get("action_items") or ())
    warnings = list(draft.get("resource_warnings") or ())

    if room_mode == "collaboration":
        lines = [
            f"请基于以下多智能体协作讨论《{title}》的汇总结论继续执行或整理最终交付：",
        ]
        if scene_goal:
            lines.append(f"协作目标：{scene_goal}")
        if summary:
            lines.append("各成员观点摘要：\n" + summary)
        if action_items:
            item_lines = [
                f"{idx}. [{item.get('owner', '成员')}] {item.get('summary', '')}"
                for idx, item in enumerate(action_items, start=1)
            ]
            lines.append("建议行动清单：\n" + "\n".join(item_lines))
        if warnings:
            lines.append("风险提醒：\n- " + "\n- ".join(warnings))
        return "\n\n".join(lines)

    scene_type = infer_scene_type_from_text(f"{title} {scene_goal}", default_scene="confrontation")
    compiled_style = compile_style_rules(
        book_blueprint or {},
        scene_type=scene_type,
        viewer_name=viewer_name,
    )

    lines = [
        f"请基于以下多角色沙盒推演结果，对场次《{title}》进行**文学化重构**并起草正文：",
        "要求：保留推演产生的因果转折、信息差与人物潜台词，**不要逐句照抄**推演对话脚本；请以小说叙事节奏、动作细节与留白呈现。",
    ]
    if scene_goal:
        lines.append(f"场景目标：{scene_goal}")
    if summary:
        lines.append("推演脉络摘要：\n" + summary)
    if beats:
        beat_lines = []
        for idx, beat in enumerate(beats, start=1):
            sub = str(beat.get("subtext") or "").strip()
            beat_lines.append(
                f"{idx}. [{beat.get('beat_kind', 'conflict')}] {beat.get('title', '')}"
                + (f"（潜台词：{sub}）" if sub else "")
            )
        lines.append("微节拍草案：\n" + "\n".join(beat_lines))
    if warnings:
        lines.append("连续性与资源风险提醒（写作时请规避或交代代价）：\n- " + "\n- ".join(warnings))
    style_block = str(compiled_style.get("compiled_text") or "").strip()
    if style_block:
        lines.append("文风约束：\n" + style_block)
    return "\n\n".join(lines)
