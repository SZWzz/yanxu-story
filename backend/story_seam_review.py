"""Chapter seam review: deterministic continuity checks and LLM boundary review.

Seam review inspects ONLY the chapter boundary (~800 chars of the previous
chapter's tail, effective predecessor handoff, current chapter entry state,
and ~800 chars of the current chapter's head). It never edits chapter prose;
findings persist inside the existing ``story_audits`` / ``story_findings`` /
``story_waivers`` tables so authors can waive intentional jumps or cliffhangers.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

from .story_blueprint_rules import CONTINUITY_TRANSITION_MODE_LABELS
from .story_continuity_hints import (
    format_continuity_prompt,
    previous_chapter_in_sequence,
    resolve_predecessor_handoff,
)
from .story_model_call import ModelCallError, call_configured_model_text
from .story_review import FINDING_SEVERITIES, ReviewService
from .utils import get_note_content

SEAM_WINDOW_CHARS = 800
SEAM_LLM_RULE_IDS = (
    "seam.time_jump",
    "seam.location_jump",
    "seam.state_mismatch",
    "seam.emotion_reset",
)
SEAM_DETERMINISTIC_RULE_IDS = (
    "seam.predecessor_stale",
    "seam.entry_missing_anchors",
)

_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL | re.IGNORECASE)
_SUMMARY_MAX_CHARS = 1000
_QUOTE_MAX_CHARS = 400
_MESSAGE_MAX_CHARS = 600
_SUGGESTION_MAX_CHARS = 600


class SeamReviewError(RuntimeError):
    """Explicit failure raised during chapter seam review."""

    def __init__(self, code: str, message: str, http_status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def deterministic_seam_findings(store: Any, *, chapter_id: str) -> list[dict[str, Any]]:
    """Return zero-cost deterministic continuity drift findings for a chapter audit.

    Legacy chapters without continuity metadata return ``[]``.
    """

    try:
        current = store.blueprint_service().current(f"chapter:{chapter_id}")
    except Exception:
        return []
    if not isinstance(current, Mapping):
        return []
    continuity_status = current.get("continuity_status")
    if not isinstance(continuity_status, Mapping):
        return []
    handoff = current.get("predecessor_handoff")
    prev_chapter_id = handoff.get("chapter_id") if isinstance(handoff, Mapping) else None
    state = str(continuity_status.get("state") or "").strip()

    if state in ("predecessor_changed", "settlement_updated"):
        return [
            {
                "rule_id": "seam.predecessor_stale",
                "severity": "warning",
                "message": str(
                    continuity_status.get("reason")
                    or "上游章节蓝图或结算已更新，当前承接引用可能已过期。"
                ),
                "source": {
                    "kind": "seam_deterministic",
                    "chapter_id": str(chapter_id),
                    "prev_chapter_id": prev_chapter_id,
                    "continuity_state": state,
                },
            }
        ]
    if state == "entry_drift":
        return [
            {
                "rule_id": "seam.entry_missing_anchors",
                "severity": "warning",
                "message": str(
                    continuity_status.get("reason")
                    or "直接承接模式下，本章入场状态缺少关键锚点。"
                ),
                "source": {
                    "kind": "seam_deterministic",
                    "chapter_id": str(chapter_id),
                    "prev_chapter_id": prev_chapter_id,
                    "warnings": list(continuity_status.get("warnings") or []),
                },
            }
        ]
    return []


def _parse_seam_review_json(raw_text: str) -> dict[str, Any]:
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("empty model output")
    fenced = _JSON_FENCE_RE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid json: {exc.msg}") from exc
    if not isinstance(parsed, Mapping):
        raise ValueError("seam review output must be a JSON object")

    raw_summary = parsed.get("summary", "")
    if raw_summary is None:
        raw_summary = ""
    if not isinstance(raw_summary, str):
        raise ValueError("summary must be a string")
    summary = raw_summary.strip()[:_SUMMARY_MAX_CHARS]

    raw_findings = parsed.get("findings")
    if not isinstance(raw_findings, list):
        raise ValueError("findings must be a list")

    findings: list[dict[str, str]] = []
    for index, item in enumerate(raw_findings):
        if not isinstance(item, Mapping):
            raise ValueError(f"findings[{index}] must be an object")
        rule_id = str(item.get("rule_id") or "").strip()
        if rule_id not in SEAM_LLM_RULE_IDS:
            raise ValueError(f"unsupported rule_id: {rule_id!r}")
        severity = str(item.get("severity") or "").strip().lower()
        if severity not in FINDING_SEVERITIES:
            raise ValueError(f"unsupported severity: {severity!r}")
        message = str(item.get("message") or "").strip()[:_MESSAGE_MAX_CHARS]
        if not message:
            raise ValueError(f"findings[{index}].message is required")
        findings.append(
            {
                "rule_id": rule_id,
                "severity": severity,
                "message": message,
                "prev_quote": str(item.get("prev_quote") or "").strip()[:_QUOTE_MAX_CHARS],
                "curr_quote": str(item.get("curr_quote") or "").strip()[:_QUOTE_MAX_CHARS],
                "suggestion": str(item.get("suggestion") or "").strip()[:_SUGGESTION_MAX_CHARS],
            }
        )
    return {"summary": summary, "findings": findings}


def _seam_review_prompts(
    *,
    prev_chapter: Mapping[str, Any],
    curr_chapter: Mapping[str, Any],
    prev_tail: str,
    curr_head: str,
    bp_content: Mapping[str, Any],
    handoff: Mapping[str, Any],
) -> tuple[str, str]:
    continuity = (
        bp_content.get("continuity")
        if isinstance(bp_content.get("continuity"), Mapping)
        else {}
    )
    transition_mode = str(continuity.get("transition_mode") or "direct").strip().lower() or "direct"
    transition_label = CONTINUITY_TRANSITION_MODE_LABELS.get(transition_mode, transition_mode)
    transition_note = str(continuity.get("transition_note") or "").strip()
    continuity_block = format_continuity_prompt(bp_content, handoff, None)

    system_prompt = (
        "你是小说章界接缝审稿员。你只审查上一章结尾与当前章开头之间的衔接质量，"
        "严禁审查无关段落，也不要为了凑数量制造问题。\n"
        "仅从以下 4 个维度判断是否存在有证据的接缝问题：\n"
        "1. seam.time_jump：时间锚断裂且未交代跳跃\n"
        "2. seam.location_jump：人物空间位置突兀瞬移且无移动或切场交代\n"
        "3. seam.state_mismatch：伤势、持有物、人物认知（谁知道什么）与上一章结尾/结算矛盾\n"
        "4. seam.emotion_reset：上一章结尾的强烈情绪/关系张力在本章开头无故重置\n\n"
        "重要反误报规则：\n"
        "- 悬念式断章（章末钩子 + 下章延迟揭晓）、有意留白，**不算跳变**，不要误报！\n"
        "- 若蓝图中已显式声明时间跳跃/视角切换/插叙/支线并行（过渡方式非「直接承接」），"
        "相应的跨度**不算跳变**，不要误报！\n"
        "- 每条发现尽量附上一章结尾原文（prev_quote）和本章开头原文（curr_quote）作为双端证据；"
        "没有真实接缝问题时 findings 返回空数组 []。\n\n"
        "仅输出一个合法 JSON 对象，不要包含解释文字或多余字段：\n"
        "{\n"
        '  "summary": "简短中文总结",\n'
        '  "findings": [\n'
        "    {\n"
        '      "rule_id": "seam.time_jump|seam.location_jump|seam.state_mismatch|seam.emotion_reset",\n'
        '      "severity": "error|warning|info",\n'
        '      "message": "问题描述",\n'
        '      "prev_quote": "上一章结尾短摘录",\n'
        '      "curr_quote": "本章开头短摘录",\n'
        '      "suggestion": "最小可行修改建议"\n'
        "    }\n"
        "  ]\n"
        "}"
    )

    sections = [
        f"上一章：{prev_chapter.get('title') or prev_chapter.get('id') or ''}",
        f"当前章：{curr_chapter.get('title') or curr_chapter.get('id') or ''}",
        f"本章声明过渡方式：{transition_label}" + (f"（{transition_note}）" if transition_note else ""),
    ]
    if continuity_block:
        sections.append(continuity_block)
    sections.append(f"【上一章结尾原文（末尾约 {SEAM_WINDOW_CHARS} 字）】\n{prev_tail}")
    sections.append(f"【本章开头原文（开头约 {SEAM_WINDOW_CHARS} 字）】\n{curr_head}")
    return system_prompt, "\n\n".join(sections)


def _matching_waivers_for_revision(
    store: Any,
    *,
    chapter_id: str,
    curr_revision_id: str,
    prev_chapter_id: str,
    prev_revision_id: str,
) -> dict[str, dict[str, str]]:
    """Map rule_id -> latest matching waiver for the exact (prev, curr) chapter revisions."""

    matched: dict[str, dict[str, str]] = {}
    with store._connect() as connection:
        rows = connection.execute(
            """
            SELECT w.id AS waiver_id, w.reason, f.rule_id, f.source_json
            FROM story_waivers w
            JOIN story_findings f ON f.id = w.finding_id AND f.project_id = w.project_id
            JOIN story_audits a ON a.id = w.audit_id AND a.project_id = w.project_id
            WHERE w.project_id = ? AND a.chapter_id = ? AND a.chapter_revision_id = ?
            ORDER BY w.created_at DESC, w.id DESC
            """,
            (store.project_id, chapter_id, curr_revision_id),
        ).fetchall()
    for row in rows:
        rule_id = str(row["rule_id"] or "")
        if rule_id in matched:
            continue
        try:
            source = json.loads(row["source_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            source = {}
        if not isinstance(source, Mapping):
            continue
        if (
            str(source.get("prev_chapter_id") or "") == prev_chapter_id
            and str(source.get("prev_chapter_revision_id") or "") == prev_revision_id
        ):
            matched[rule_id] = {
                "waiver_id": str(row["waiver_id"]),
                "waiver_reason": str(row["reason"] or ""),
            }
    return matched


def _waivers_by_finding_id(store: Any, *, audit_id: str) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    with store._connect() as connection:
        rows = connection.execute(
            """
            SELECT id, finding_id, reason, scope, created_at
            FROM story_waivers
            WHERE project_id = ? AND audit_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (store.project_id, audit_id),
        ).fetchall()
    for row in rows:
        fid = str(row["finding_id"])
        result.setdefault(fid, []).append(
            {
                "id": str(row["id"]),
                "reason": str(row["reason"] or ""),
                "scope": str(row["scope"] or "chapter"),
                "created_at": str(row["created_at"] or ""),
            }
        )
    return result


def _decorate_seam_review(
    store: Any,
    audit: Mapping[str, Any],
    findings: list[dict[str, Any]],
) -> dict[str, Any]:
    manual_report = (audit.get("report") or {}).get("manual_report") or {}
    if not isinstance(manual_report, Mapping):
        manual_report = {}
    waivers_map = _waivers_by_finding_id(store, audit_id=str(audit["id"]))
    annotated_findings = []
    for item in findings:
        waivers = waivers_map.get(str(item["id"]), [])
        annotated_findings.append({**item, "waivers": waivers, "waived": bool(waivers)})
    return {
        "audit_id": audit["id"],
        "chapter_id": audit["chapter_id"],
        "chapter_revision_id": audit["chapter_revision_id"],
        "prev_chapter_id": manual_report.get("prev_chapter_id"),
        "prev_chapter_title": str(manual_report.get("prev_chapter_title") or ""),
        "prev_chapter_revision_id": manual_report.get("prev_chapter_revision_id"),
        "curr_chapter_revision_id": manual_report.get("curr_chapter_revision_id")
        or audit["chapter_revision_id"],
        "transition_mode": str(manual_report.get("transition_mode") or "direct"),
        "summary": str(manual_report.get("summary") or ""),
        "model": str(manual_report.get("model") or ""),
        "provider": str(manual_report.get("provider") or ""),
        "findings": annotated_findings,
        "suppressed_findings": list(manual_report.get("suppressed_findings") or []),
        "freshness": audit.get("freshness"),
        "created_at": audit.get("created_at"),
    }


def run_seam_review(
    store: Any,
    notes_root: str | Path,
    *,
    chapter_id: str,
    prev_chapter_id: str | None = None,
) -> dict[str, Any]:
    """Run an LLM chapter seam review and persist findings inside story_audits/story_findings."""

    curr_chapter = store.get_chapter(chapter_id)
    if curr_chapter is None:
        raise SeamReviewError("chapter_not_found", "章节不存在或不可见。", http_status=404)

    try:
        bp_current = store.blueprint_service().current(f"chapter:{chapter_id}")
        bp_content = bp_current.get("content") if isinstance(bp_current, Mapping) else {}
    except Exception:
        bp_content = {}
    if not isinstance(bp_content, Mapping):
        bp_content = {}
    continuity = (
        bp_content.get("continuity")
        if isinstance(bp_content.get("continuity"), Mapping)
        else {}
    )

    explicit_prev = str(prev_chapter_id or "").strip()
    if explicit_prev:
        if explicit_prev == chapter_id:
            raise SeamReviewError("invalid_predecessor_chapter", "上一章不能与当前章相同。", http_status=400)
        prev_chapter = store.get_chapter(explicit_prev)
        if prev_chapter is None:
            raise SeamReviewError("prev_chapter_not_found", "指定的上一章不存在或不可见。", http_status=404)
    else:
        inherits_from = continuity.get("inherits_from")
        inherited_id = (
            str(inherits_from.get("chapter_id") or "").strip()
            if isinstance(inherits_from, Mapping)
            else ""
        )
        prev_chapter = (
            store.get_chapter(inherited_id)
            if inherited_id and inherited_id != chapter_id
            else None
        )
        if prev_chapter is None:
            prev_chapter = previous_chapter_in_sequence(store, chapter_id)

    if prev_chapter is None:
        raise SeamReviewError(
            "no_predecessor_chapter",
            "当前章节没有可对比的上一章。",
            http_status=400,
        )

    notes_dir = str(notes_root)
    prev_body = (get_note_content(notes_dir, prev_chapter["note_path"]) or "").strip()
    curr_body = (get_note_content(notes_dir, curr_chapter["note_path"]) or "").strip()
    if not prev_body or not curr_body:
        raise SeamReviewError(
            "chapter_content_empty",
            "上一章或当前章正文为空，无法执行章界接缝审稿。",
            http_status=400,
        )

    prev_tail = prev_body[-SEAM_WINDOW_CHARS:]
    curr_head = curr_body[:SEAM_WINDOW_CHARS]
    handoff = resolve_predecessor_handoff(
        store,
        chapter_id,
        inherits_from={"chapter_id": prev_chapter["id"]},
    )
    system_prompt, user_prompt = _seam_review_prompts(
        prev_chapter=prev_chapter,
        curr_chapter=curr_chapter,
        prev_tail=prev_tail,
        curr_head=curr_head,
        bp_content=bp_content,
        handoff=handoff,
    )

    try:
        response = call_configured_model_text(
            store,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.1,
            max_tokens=1400,
            json_mode=True,
        )
    except ModelCallError as exc:
        raise SeamReviewError(exc.code, exc.message, http_status=exc.http_status) from exc

    model_name = str(response.get("model") or "")
    provider_name = str(response.get("provider") or "")
    try:
        parsed = _parse_seam_review_json(str(response.get("text") or ""))
    except ValueError as exc:
        raise SeamReviewError(
            "seam_review_invalid_output",
            f"模型返回的接缝审稿结果无效：{exc}",
            http_status=502,
        ) from exc

    curr_revision_id = str(curr_chapter.get("current_revision_id") or "")
    prev_revision_id = str(prev_chapter.get("current_revision_id") or "")
    prev_id = str(prev_chapter["id"])
    prev_title = str(prev_chapter.get("title") or "")
    transition_mode = str(continuity.get("transition_mode") or "direct").strip().lower() or "direct"

    waiver_by_rule = _matching_waivers_for_revision(
        store,
        chapter_id=chapter_id,
        curr_revision_id=curr_revision_id,
        prev_chapter_id=prev_id,
        prev_revision_id=prev_revision_id,
    )
    active_items: list[dict[str, str]] = []
    suppressed_findings: list[dict[str, str]] = []
    for item in parsed["findings"]:
        waiver = waiver_by_rule.get(item["rule_id"])
        if waiver is not None:
            suppressed_findings.append({**item, **waiver})
        else:
            active_items.append(item)

    review = ReviewService(store, notes_root=notes_root)
    audit = review.create_audit(
        chapter_id=chapter_id,
        chapter_revision_id=curr_revision_id,
        run_rules=False,
        report={
            "kind": "seam_review",
            "prev_chapter_id": prev_id,
            "prev_chapter_title": prev_title,
            "prev_chapter_revision_id": prev_revision_id,
            "curr_chapter_revision_id": curr_revision_id,
            "transition_mode": transition_mode,
            "summary": parsed["summary"],
            "model": model_name,
            "provider": provider_name,
            "suppressed_findings": suppressed_findings,
        },
    )

    persisted_findings: list[dict[str, Any]] = []
    for item in active_items:
        created = review.add_finding(
            audit_id=audit["id"],
            rule_id=item["rule_id"],
            severity=item["severity"],
            message=item["message"],
            source={
                "kind": "seam_review",
                "prev_chapter_id": prev_id,
                "prev_chapter_title": prev_title,
                "prev_chapter_revision_id": prev_revision_id,
                "curr_chapter_id": chapter_id,
                "curr_chapter_revision_id": curr_revision_id,
                "prev_quote": item["prev_quote"],
                "curr_quote": item["curr_quote"],
                "suggestion": item["suggestion"],
            },
        )
        persisted_findings.append(created)

    return _decorate_seam_review(store, audit, persisted_findings)


def get_latest_seam_review(
    store: Any,
    notes_root: str | Path,
    *,
    chapter_id: str,
) -> dict[str, Any] | None:
    """Return the newest persisted seam review for a chapter, annotated with active waivers."""

    review = ReviewService(store, notes_root=notes_root)
    for audit in review.list_audits(chapter_id=chapter_id, limit=30):
        manual_report = (audit.get("report") or {}).get("manual_report") or {}
        if isinstance(manual_report, Mapping) and manual_report.get("kind") == "seam_review":
            findings = review.list_findings(audit_id=audit["id"])
            return _decorate_seam_review(store, audit, findings)
    return None
