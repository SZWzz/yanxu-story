"""Serial chapter continuity handoff resolver, status evaluator, and prompt formatter.

Reads existing chapter sequence order, live chapter blueprints, and optional
settlement lookups without mutating immutable revisions or leaking data across
projects.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .story_blueprint_rules import (
    CONTINUITY_TRANSITION_MODE_LABELS,
    chapter_adopted_revision_id,
    chapter_blueprint_projection,
)

SettlementLookup = Callable[[str], Mapping[str, Any] | None]


def previous_chapter_in_sequence(store: Any, chapter_id: str) -> dict[str, Any] | None:
    """Return the immediate preceding non-trashed chapter in sequence order."""

    from .document_store import trashed_document_paths

    target_id = str(chapter_id or "").strip()
    if not target_id:
        return None
    trashed = trashed_document_paths(store)
    rows = store.chapter_sequence()
    for index, row in enumerate(rows):
        if str(row.get("id") or "") == target_id:
            for prev in reversed(rows[:index]):
                if prev.get("note_path") not in trashed:
                    return dict(prev)
            return None
    return None


def resolve_predecessor_handoff(
    store: Any,
    chapter_id: str,
    *,
    inherits_from: Mapping[str, Any] | None = None,
    settlement_lookup: SettlementLookup | None = None,
) -> dict[str, Any]:
    """Resolve the upstream handoff state for a chapter without loosening scope boundaries."""

    current_id = str(chapter_id or "").strip()
    raw_target = (
        str(inherits_from.get("chapter_id") or "").strip()
        if isinstance(inherits_from, Mapping)
        else ""
    )
    explicit_target = bool(raw_target and raw_target != current_id)

    if explicit_target:
        prev_chapter = store.get_chapter(raw_target)
    else:
        prev_chapter = previous_chapter_in_sequence(store, current_id)

    if not isinstance(prev_chapter, Mapping):
        return {
            "available": False,
            "source_kind": "none",
            "chapter_id": None,
            "chapter_title": "",
            "blueprint_revision_id": None,
            "settlement_id": None,
            "exit_state": None,
            "explicit_target": explicit_target,
        }

    prev_id = str(prev_chapter.get("id") or "")
    prev_title = str(prev_chapter.get("title") or "")
    blueprint_revision_id = chapter_adopted_revision_id(prev_chapter)

    settlement = None
    if settlement_lookup is not None:
        settlement = settlement_lookup(prev_id)
    else:
        try:
            from .story_continuity_service import ChapterSettlementService

            settlement = ChapterSettlementService(store).get_effective_settlement(prev_id)
        except Exception:
            settlement = None

    if isinstance(settlement, Mapping):
        payload = settlement.get("payload")
        if isinstance(payload, Mapping) and isinstance(payload.get("actual_exit_state"), Mapping):
            actual_exit = payload.get("actual_exit_state")
            deviations = [str(item).strip() for item in (payload.get("deviations") or []) if str(item).strip()]
            new_facts = [str(item).strip() for item in (payload.get("new_facts") or []) if str(item).strip()]
            resolved_threads = [
                str(item).strip() for item in (payload.get("resolved_threads") or []) if str(item).strip()
            ]
        else:
            actual_exit = settlement.get("actual_exit_state")
            deviations = [str(item).strip() for item in (settlement.get("deviations") or []) if str(item).strip()]
            new_facts = [str(item).strip() for item in (settlement.get("new_facts") or []) if str(item).strip()]
            resolved_threads = [
                str(item).strip() for item in (settlement.get("resolved_threads") or []) if str(item).strip()
            ]

        if isinstance(actual_exit, Mapping) and any(bool(v) for v in actual_exit.values()):
            status = str(settlement.get("status") or "").strip().lower()
            if status == "author_edited":
                source_kind = "author_settlement"
            elif status == "settled":
                source_kind = "auto_settlement"
            else:
                origin = str(settlement.get("origin") or "auto_settled").strip().lower()
                source_kind = origin if origin in ("author_edited", "auto_settled") else "auto_settled"
            settlement_id = str(settlement.get("id") or "").strip() or None
            freshness = settlement.get("freshness")
            freshness_dict = dict(freshness) if isinstance(freshness, Mapping) else {"state": "fresh", "reason": ""}
            settlement_stale = freshness_dict.get("state") == "stale"
            return {
                "available": True,
                "source_kind": source_kind,
                "chapter_id": prev_id,
                "chapter_title": prev_title,
                "blueprint_revision_id": blueprint_revision_id,
                "settlement_id": settlement_id,
                "settlement_freshness": freshness_dict,
                "settlement_stale": settlement_stale,
                "exit_state": dict(actual_exit),
                "deviations": deviations,
                "new_facts": new_facts,
                "resolved_threads": resolved_threads,
                "explicit_target": explicit_target,
            }

    prev_content, _ = chapter_blueprint_projection(prev_chapter)
    prev_continuity = prev_content.get("continuity")
    prev_continuity = prev_continuity if isinstance(prev_continuity, Mapping) else {}
    raw_exit = prev_continuity.get("exit_state")
    exit_state = dict(raw_exit) if isinstance(raw_exit, Mapping) and any(bool(v) for v in raw_exit.values()) else None
    return {
        "available": bool(exit_state),
        "source_kind": "blueprint_exit" if exit_state else "blueprint_empty",
        "chapter_id": prev_id,
        "chapter_title": prev_title,
        "blueprint_revision_id": blueprint_revision_id,
        "settlement_id": None,
        "exit_state": exit_state,
        "explicit_target": explicit_target,
    }


def handoff_chapter_label(handoff: Mapping[str, Any]) -> str:
    """An explicitly selected chapter need not be the immediately previous one."""

    if not handoff.get("explicit_target"):
        return "上一章"
    title = str(handoff.get("chapter_title") or "").strip()
    return f"「{title}」" if title else "指定章节"


def evaluate_continuity_status(
    chapter_content: Mapping[str, Any] | None,
    predecessor_handoff: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Compute dynamic continuity alignment status without mutating immutable revisions."""

    handoff = predecessor_handoff if isinstance(predecessor_handoff, Mapping) else {}
    if not handoff.get("chapter_id"):
        return {"state": "no_predecessor", "reason": "", "warnings": []}

    previous = handoff_chapter_label(handoff)
    content = chapter_content if isinstance(chapter_content, Mapping) else {}
    continuity = content.get("continuity")
    continuity = continuity if isinstance(continuity, Mapping) else {}
    inherits_from = continuity.get("inherits_from")
    inherits_from = inherits_from if isinstance(inherits_from, Mapping) else {}
    entry_state = continuity.get("entry_state")
    entry_state = entry_state if isinstance(entry_state, Mapping) else {}
    transition_mode = str(continuity.get("transition_mode") or "direct").strip().lower() or "direct"
    transition_note = str(continuity.get("transition_note") or "").strip()

    pred_bp_rev = handoff.get("blueprint_revision_id")
    pred_settle_id = handoff.get("settlement_id")
    pred_exit = handoff.get("exit_state") if isinstance(handoff.get("exit_state"), Mapping) else {}

    inherited_bp_rev = inherits_from.get("blueprint_revision_id")
    if inherited_bp_rev and inherited_bp_rev != pred_bp_rev:
        return {
            "state": "predecessor_changed",
            "reason": f"{previous}的蓝图已更新，请核对本章的章首情况。",
            "warnings": [f"请对照{previous}最新的章末安排，看看本章开头能否接上。"],
        }

    if continuity and pred_settle_id and inherits_from.get("settlement_id") != pred_settle_id:
        return {
            "state": "settlement_updated",
            "reason": f"{previous}的章末回顾已更新，请核对本章开头能否接上。",
            "warnings": ["请对照最新的章末回顾，核对本章的章首情况。"],
        }

    stale_warning = (
        [f"{previous}的回顾可能与当前正文不符，建议核对或重新生成章末回顾。"]
        if handoff.get("settlement_stale")
        else []
    )

    if transition_mode != "direct":
        warnings = list(stale_warning)
        if not transition_note:
            label = CONTINUITY_TRANSITION_MODE_LABELS.get(transition_mode, transition_mode)
            warnings.append(f"本章选择了「{label}」，建议在「过渡说明」里写清两章如何衔接。")
        return {
            "state": "explicit_jump",
            "reason": f"本章的过渡方式是「{CONTINUITY_TRANSITION_MODE_LABELS.get(transition_mode, transition_mode)}」。",
            "warnings": warnings,
        }

    if (not continuity or not entry_state) and pred_exit:
        return {
            "state": "unlinked",
            "reason": f"请对照{previous}的结尾，填写本章的「章首情况」。",
            "warnings": stale_warning,
        }

    if transition_mode == "direct" and pred_exit:
        missing_anchors: list[str] = []
        if str(pred_exit.get("time_anchor") or "").strip() and not str(entry_state.get("time_anchor") or "").strip():
            missing_anchors.append("时间")
        if str(pred_exit.get("location") or "").strip() and not str(entry_state.get("location") or "").strip():
            missing_anchors.append("地点")
        if pred_exit.get("open_threads") and not entry_state.get("open_threads"):
            missing_anchors.append("未决线索")
        if missing_anchors:
            joined = "、".join(missing_anchors)
            return {
                "state": "entry_drift",
                "reason": f"本章紧接{previous}，但「章首情况」中还没写明{joined}。",
                "warnings": [
                    *stale_warning,
                    f"请对照{previous}的结尾，在「章首情况」中补充{joined}。",
                ],
            }

    return {"state": "aligned", "reason": "", "warnings": stale_warning}


def _format_state_lines(state: Mapping[str, Any], *, include_hook: bool = False) -> list[str]:
    lines: list[str] = []
    time_anchor = str(state.get("time_anchor") or "").strip()
    location = str(state.get("location") or "").strip()
    pov_knowledge = [str(item).strip() for item in (state.get("pov_knowledge") or []) if str(item).strip()]
    open_threads = [str(item).strip() for item in (state.get("open_threads") or []) if str(item).strip()]
    emotional_state = str(state.get("emotional_state") or "").strip()
    hook = str(state.get("hook") or "").strip() if include_hook else ""
    if time_anchor:
        lines.append(f"  - 时间锚：{time_anchor}")
    if location:
        lines.append(f"  - 地点：{location}")
    if pov_knowledge:
        lines.append(f"  - 视角已知：{'；'.join(pov_knowledge)}")
    if open_threads:
        lines.append(f"  - 未决线索：{'；'.join(open_threads)}")
    if emotional_state:
        lines.append(f"  - 情绪/关系：{emotional_state}")
    if hook:
        lines.append(f"  - 章末钩子：{hook}")
    return lines


_SOURCE_KIND_LABELS = {
    "author_settlement": "作者修正结算",
    "auto_settlement": "自动结算（系统观察）",
    "author_edited": "作者修订结算",
    "auto_settled": "自动结算",
    "blueprint_exit": "上一章蓝图出口",
}


def format_continuity_prompt(
    chapter_content: Mapping[str, Any] | None,
    predecessor_handoff: Mapping[str, Any] | None = None,
    continuity_status: Mapping[str, Any] | None = None,
) -> str:
    """Format a compact high-signal Chinese continuity constraint block for pre-write injection."""

    content = chapter_content if isinstance(chapter_content, Mapping) else {}
    continuity = content.get("continuity")
    continuity = continuity if isinstance(continuity, Mapping) else {}
    handoff = predecessor_handoff if isinstance(predecessor_handoff, Mapping) else {}
    handoff_available = bool(handoff.get("available") and isinstance(handoff.get("exit_state"), Mapping))
    if not continuity and not handoff_available:
        return ""

    lines: list[str] = ["【跨章承接约束】"]

    if handoff_available:
        pred_title = str(handoff.get("chapter_title") or handoff.get("chapter_id") or "上一章")
        source_label = _SOURCE_KIND_LABELS.get(str(handoff.get("source_kind") or ""), "上一章蓝图出口")
        stale_tag = "，已过期需核对" if handoff.get("settlement_stale") else ""
        lines.append(f"- 上游来源：{pred_title}（{source_label}{stale_tag}）")
        lines.extend(_format_state_lines(handoff["exit_state"], include_hook=True))
        new_facts = [str(item).strip() for item in (handoff.get("new_facts") or []) if str(item).strip()][:5]
        if new_facts:
            lines.append(f"  - 上章新确立事实：{'；'.join(new_facts)}")
        deviations = [str(item).strip() for item in (handoff.get("deviations") or []) if str(item).strip()][:3]
        if deviations:
            lines.append(f"  - 上章与原规划偏差：{'；'.join(deviations)}")

    if continuity:
        mode = str(continuity.get("transition_mode") or "direct").strip().lower()
        mode_label = CONTINUITY_TRANSITION_MODE_LABELS.get(mode, mode)
        note = str(continuity.get("transition_note") or "").strip()
        lines.append(f"- 本章过渡方式：{mode_label}" + (f"（{note}）" if note else ""))

        entry_state = continuity.get("entry_state")
        if isinstance(entry_state, Mapping) and entry_state:
            lines.append("- 本章入场状态（开篇硬约束，正文开头不得无故违背）：")
            lines.extend(_format_state_lines(entry_state, include_hook=False))

        exit_state = continuity.get("exit_state")
        if isinstance(exit_state, Mapping) and exit_state:
            lines.append("- 本章计划出口与钩子：")
            lines.extend(_format_state_lines(exit_state, include_hook=True))

    status = continuity_status if isinstance(continuity_status, Mapping) else {}
    state = str(status.get("state") or "")
    if state in {"predecessor_changed", "settlement_updated", "entry_drift"}:
        reason = str(status.get("reason") or "").strip()
        if reason:
            lines.append(f"- 承接提醒：{reason}")

    return "\n".join(lines) if len(lines) > 1 else ""
