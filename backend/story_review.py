"""Author-controlled review, findings, proposals and commit gate.

This is deliberately a narrow facade over the existing StoryStateStore.  It
does not create another database or another publishing path: all rows live in
the same ``.storyide/story.sqlite3`` file, and every successful commit remains
an ordinary Story Commit history node.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Mapping, Sequence

from .story_documents import ChapterDocumentAdapter, content_fingerprint, normalize_note_path
from .story_material_candidates import apply_candidate, validate_candidate
from .story_material_profile_schema import normalize_profile_patch
from .story_write_coordinator import commit_record_change, preview_record_change
from .story_semantics import SemanticError, apply_refactor, preview_refactor
from .story_rule_documents import STORY_ENTRY_DEFINITIONS
from .story_state import CHAPTER_STATUSES, StoryStateError, StoryStateStore
from .utils import get_note_content


RULE_VERSION = "deterministic-v1"
FINDING_SEVERITIES = {"error", "warning", "info"}
CHAPTER_GOAL_LIMIT = 32
CHAPTER_GOAL_TEXT_LIMIT = 20_000
CHAPTER_GOAL_REPORT_BYTES = 512 * 1024
CHAPTER_GOAL_STATUSES = {"completed", "unmet", "unknown"}
_STYLE_HINTS = {
    "template.transition": "同一过渡语多次出现，可以看看这里能否直接转入下一幕。",
    "punctuation.mixed_quotes_or_ellipsis": "文中混用了不同的标点写法，请核对是否需要统一。",
    "degeneration.repeated_openings": "连续几段的开头相似，请看看是否符合你想要的节奏。",
    "rhythm.comma-density": "这句较长，停顿也多。试着分成两句，读一读是否更顺。",
    "surface.repeated-softeners": "这句话多次使用缓和语气的词，可以试着删去几处。",
    "surface.action-adverb-stack": "这句话里修饰动作的词较多，试着保留最能体现人物特点的词。",
}


class ReviewError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _decode(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        result = json.loads(value)
    except json.JSONDecodeError:
        return default
    return result


def _report_source_fields(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """报告要带上的「神的是什么」（B11/B12）：有显式来源就照实写，否则不带这些键。"""

    kind = str(snapshot.get("source_kind") or "")
    if not kind:
        return {}
    return {
        "source_kind": kind,
        "source_id": str(snapshot.get("source_id") or "") or None,
        "source_hash": str(snapshot.get("source_hash") or "") or None,
        "base_body_hash": str(snapshot.get("base_body_hash") or "") or None,
    }


def _review_chapter_order(store: Any) -> dict[str, float]:
    """章节顺序：优先故事位置的 ``ordinal``，没有位置的按章节稿件顺序。"""

    order: dict[str, float] = {}
    for position in store.list_positions():
        chapter_id = str(position.get("chapter_id") or "")
        if not chapter_id or chapter_id in order:
            continue
        raw = position.get("ordinal")
        try:
            order[chapter_id] = float(raw) if raw is not None else float(len(order) + 1)
        except (TypeError, ValueError):
            order[chapter_id] = float(len(order) + 1)
    sequence = store.chapter_sequence()
    for index, chapter in enumerate(sequence):
        chapter_id = str(chapter.get("id") or "")
        if chapter_id and chapter_id not in order:
            order[chapter_id] = float(index + 1)
    return order


def _deceased_onstage_findings(store: Any, chapter_id: str) -> list[dict[str, Any]]:
    """WP-02: 实体已登记死亡且死亡位次严格早于当前章，却出现在物理出场名单中。"""

    try:
        current = store.blueprint_service().current(f"chapter:{chapter_id}")
    except Exception:
        return []
    content = current.get("content") if isinstance(current, Mapping) else None
    if not isinstance(content, Mapping):
        return []
    continuity = content.get("continuity")
    if isinstance(continuity, Mapping) and str(continuity.get("transition_mode") or "") == "flashback":
        return []
    participants = [str(item) for item in (content.get("participant_entity_ids") or [])]
    if not participants:
        return []
    order = _review_chapter_order(store)
    current_order = order.get(str(chapter_id))
    if current_order is None:
        return []
    findings: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entity_id in participants:
        if entity_id in seen:
            continue
        seen.add(entity_id)
        entity = store.get_entity(entity_id)
        if entity is None:
            continue
        metadata = entity.get("metadata")
        metadata = metadata if isinstance(metadata, Mapping) else {}
        if metadata.get("life_status") != "deceased":
            continue
        death_position_id = str(metadata.get("died_at_position_id") or "")
        death_chapter_id = str(metadata.get("died_in_chapter_id") or "")
        death_order: float | None = None
        if death_position_id:
            position = store.get_position(death_position_id)
            if position is not None:
                raw_ordinal = position.get("ordinal")
                if raw_ordinal is not None:
                    try:
                        death_order = float(raw_ordinal)
                    except (TypeError, ValueError):
                        death_order = None
                death_chapter_id = str(position.get("chapter_id") or death_chapter_id)
        if death_order is None and death_chapter_id:
            death_order = order.get(death_chapter_id)
        if death_order is None:
            continue
        if not death_order < current_order:
            continue
        findings.append(
            {
                "rule_id": "continuity.deceased_onstage",
                "severity": "warning",
                "message": (
                    f"根据人物档案，「{entity.get('name') or '未命名人物'}」在本章之前已经去世，"
                    "但本章蓝图仍安排了这个人物出场。如果是回忆、幻觉或复活等有意安排，可以忽略此项。"
                ),
                "source": {
                    "entity_id": entity_id,
                    "death_order": death_order,
                    "current_order": current_order,
                    "died_in_chapter_id": death_chapter_id,
                    "died_at_position_id": death_position_id or None,
                    "chapter_id": str(chapter_id),
                },
            }
        )
    return findings


class ReviewService:
    def __init__(self, store: StoryStateStore, *, notes_root: str | Path | None = None) -> None:
        self.store = store
        self.notes_root = Path(notes_root).expanduser().resolve() if notes_root else None

    def _preflight_source_baseline(
        self, proposal: Mapping[str, Any], record_type: str, record_id: str
    ) -> None:
        payload = proposal.get("payload") or {}
        if not isinstance(payload, Mapping):
            return
        expected_source = payload.get("expected_source_fingerprint")
        expected_profiles = payload.get("expected_profile_revisions")
        if expected_source is None and expected_profiles is None:
            return
        preview = preview_record_change(
            self.store,
            self.notes_root,
            {"kind": f"{record_type}_update", "payload": {f"{record_type}_id": record_id}},
        )
        baseline = dict(preview.get("approval_baseline") or {})
        if expected_source is not None and str(expected_source or "") != str(baseline.get("source_fingerprint") or ""):
            raise ReviewError(f"proposal_stale: {proposal.get('id')}")
        if expected_profiles is not None:
            expected = dict(expected_profiles or {})
            actual = dict(baseline.get("profile_revisions") or {})
            if expected != actual:
                raise ReviewError(f"proposal_stale: {proposal.get('id')}")

    @staticmethod
    def _latest_commit_id(connection: Any, project_id: str) -> str | None:
        row = connection.execute(
            "SELECT id FROM story_commits WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        return row[0] if row else None

    def _context(self, chapter_id: str, chapter_revision_id: str) -> dict[str, Any]:
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise ReviewError("chapter_not_found")
        if chapter["current_revision_id"] != chapter_revision_id:
            raise ReviewError("revision_not_current")
        content = ""
        if self.notes_root is not None:
            content = get_note_content(str(self.notes_root), chapter["note_path"]) or ""
        context = {
            "project_id": self.store.project_id,
            "chapter_id": chapter_id,
            "chapter_revision_id": chapter_revision_id,
            "content_fingerprint": content_fingerprint(content),
            "content_hash": chapter.get("content_hash", ""),
            "contract": chapter.get("contract", {}),
            "pov_entity_id": chapter.get("pov_entity_id"),
            "participant_entity_ids": chapter.get("participant_entity_ids", []),
            "entities": self.store.list_entities(status=None),
            "facts": self.store.list_facts(),
            "relationships": self.store.list_relationships(),
            "threads": self.store.list_threads(),
            "canon_head": None,
            "rule_version": RULE_VERSION,
        }
        with self.store._connect() as connection:
            context["canon_head"] = self._latest_commit_id(connection, self.store.project_id)
        context["fingerprint"] = hashlib.sha256(_json(context).encode("utf-8")).hexdigest()
        return context

    def freeze_chapter_goal_snapshot(self, chapter_id: str) -> dict[str, Any]:
        """Freeze explicit chapter goals and the exact current Markdown source."""
        chapter = self.store.get_chapter(str(chapter_id or ""))
        if chapter is None:
            raise ReviewError("chapter_not_found")
        contract = chapter.get("contract") or {}
        if not isinstance(contract, Mapping):
            raise ReviewError("chapter contract must be an object")

        raw_goals = contract.get("goals", [])
        if not isinstance(raw_goals, list):
            raise ReviewError("chapter contract goals must be an array")
        if len(raw_goals) > CHAPTER_GOAL_LIMIT:
            raise ReviewError(f"chapter goals exceed the {CHAPTER_GOAL_LIMIT}-item limit")

        goals: list[dict[str, str]] = []
        seen_ids: set[str] = set()
        for index, raw_goal in enumerate(raw_goals):
            label = f"chapter goal[{index}]"
            if not isinstance(raw_goal, Mapping):
                raise ReviewError(f"{label} must be an object")
            if set(raw_goal) != {"id", "text"}:
                raise ReviewError(f"{label} must contain exactly id and text")
            goal_id = raw_goal.get("id")
            goal_text = raw_goal.get("text")
            if (
                not isinstance(goal_id, str)
                or not goal_id.strip()
                or goal_id != goal_id.strip()
                or len(goal_id) > 160
            ):
                raise ReviewError(f"{label}.id must be stable non-empty text of at most 160 characters")
            if goal_id in seen_ids:
                raise ReviewError(f"duplicate chapter goal id: {goal_id}")
            seen_ids.add(goal_id)
            if (
                not isinstance(goal_text, str)
                or not goal_text.strip()
                or len(goal_text) > CHAPTER_GOAL_TEXT_LIMIT
            ):
                raise ReviewError(
                    f"{label}.text must be non-empty text of at most {CHAPTER_GOAL_TEXT_LIMIT} characters"
                )
            goals.append({"id": goal_id, "text": goal_text})

        note_path = str(chapter.get("note_path") or "")
        try:
            content = get_note_content(str(self.notes_root or self.store.vault_root), note_path)
        except (OSError, UnicodeError) as exc:
            raise ReviewError("chapter body is unavailable") from exc
        if content is None:
            raise ReviewError("chapter body is unavailable")
        body_hash = content_fingerprint(content)
        if not chapter.get("content_hash") or body_hash != str(chapter.get("content_hash")):
            raise ReviewError("chapter body does not match its current content hash")

        snapshot = {
            "state": "configured" if goals else "unconfigured",
            "chapter_id": str(chapter["id"]),
            "chapter_revision_id": str(chapter["current_revision_id"]),
            "body_hash": body_hash,
            "goals_fingerprint": hashlib.sha256(_json(goals).encode("utf-8")).hexdigest(),
            "goals": goals,
        }
        if len(_json(snapshot).encode("utf-8")) > CHAPTER_GOAL_REPORT_BYTES:
            raise ReviewError("chapter goal snapshot exceeds the 512 KiB request limit")
        return snapshot

    def freeze_review_source(self, ref: Mapping[str, Any]) -> dict[str, Any]:
        """把作者选定的送审来源冻结成快照（B11）。

        与 `freeze_chapter_goal_snapshot` 的分工：那条冻的是「已保存章体 + 本章目标」，这条冻的
        是「作者明确选定的那一份候选/成果」。冻结之后送审正文取快照里的内容，而 CAS 基准仍是
        已保存章体 —— 审候选不会改动正文。
        """

        from .story_workflow_sources import freeze_workflow_source

        return freeze_workflow_source(self.store, self.notes_root or self.store.vault_root, ref)

    def current_review_source(self, snapshot: Mapping[str, Any]) -> None:
        """派发/验证前复核来源是否仍成立；不回声、不回退到最新。"""

        from .story_workflow_sources import assert_workflow_source_current

        assert_workflow_source_current(self.store, self.notes_root or self.store.vault_root, snapshot)

    def review_source_body(self, snapshot: Mapping[str, Any]) -> str:
        """本次送审的正文：有显式来源就用冻结内容，否则沿用「已保存章体」。"""

        if not isinstance(snapshot, Mapping) or not snapshot:
            raise ReviewError("review source snapshot is missing")
        if snapshot.get("source_kind"):
            self.current_review_source(snapshot)
            body = snapshot.get("source_body")
            if not isinstance(body, str):
                raise ReviewError("review source body is missing")
            return body
        return self.current_chapter_goal_body(snapshot)

    def current_chapter_goal_body(self, snapshot: Mapping[str, Any]) -> str:
        """Return the body only while the frozen goal and chapter sources remain current."""
        if not isinstance(snapshot, Mapping):
            raise ReviewError("chapter goal snapshot is missing")
        chapter_id = str(snapshot.get("chapter_id") or "")
        current = self.freeze_chapter_goal_snapshot(chapter_id)
        if _json(current) != _json(dict(snapshot)):
            raise ReviewError("chapter goals or source changed after review was queued")
        chapter = self.store.get_chapter(chapter_id)
        try:
            content = (
                get_note_content(
                    str(self.notes_root or self.store.vault_root),
                    str(chapter.get("note_path") or ""),
                )
                if chapter
                else None
            )
        except (OSError, UnicodeError) as exc:
            raise ReviewError("chapter body is unavailable") from exc
        if content is None or content_fingerprint(content) != str(snapshot.get("body_hash") or ""):
            raise ReviewError("chapter body changed after review was queued")
        return content

    def chapter_goal_report_freshness(self, report: Mapping[str, Any]) -> dict[str, str]:
        chapter_id = str(report.get("chapter_id") or "")
        try:
            current = self.freeze_chapter_goal_snapshot(chapter_id)
        except (ReviewError, OSError, UnicodeError, ValueError, TypeError, KeyError):
            return {"state": "stale", "reason": "chapter_goal_source_unavailable"}
        for field in (
            "chapter_id", "chapter_revision_id", "goals_fingerprint"
        ):
            if str(current.get(field) or "") != str(report.get(field) or ""):
                return {"state": "stale", "reason": "chapter_goal_source_changed"}
        # 显式来源（B11/B12，例如候选）的报告里 `body_hash` 是「神的那份」的 hash，
        # 它真正依赖的章体写在 `base_body_hash`；旧报告没有这一格，仍按 `body_hash` 比。
        expected_body_hash = str(report.get("base_body_hash") or report.get("body_hash") or "")
        if str(current.get("body_hash") or "") != expected_body_hash:
            return {"state": "stale", "reason": "chapter_goal_source_changed"}
        if str(current.get("state") or "") != str(report.get("goal_state") or ""):
            return {"state": "stale", "reason": "chapter_goal_source_changed"}
        return {"state": "fresh", "reason": ""}

    def validate_chapter_goal_results(
        self,
        snapshot: Mapping[str, Any],
        goal_results: Any,
        *,
        body: str,
    ) -> dict[str, Any]:
        """Validate report coverage and byte-exact, revision-bound evidence locations."""
        if not isinstance(snapshot, Mapping) or not isinstance(body, str):
            raise ReviewError("chapter goal source cannot be verified")
        if content_fingerprint(body) != str(snapshot.get("body_hash") or ""):
            raise ReviewError("chapter body does not match the frozen review hash")
        goals = snapshot.get("goals")
        if not isinstance(goals, list):
            raise ReviewError("frozen chapter goals are malformed")
        if not isinstance(goal_results, list):
            raise ReviewError("goal_results must be an array")
        if len(_json(goal_results).encode("utf-8")) > CHAPTER_GOAL_REPORT_BYTES:
            raise ReviewError("chapter goal report exceeds the 512 KiB response limit")

        if not goals:
            if goal_results:
                raise ReviewError("model cannot invent goals when the chapter has none configured")
            return {
                "protocol_version": 1,
                "state": "unconfigured",
                "goal_state": "unconfigured",
                "verification": "pending_author_review",
                "chapter_id": str(snapshot.get("chapter_id") or ""),
                "chapter_revision_id": str(snapshot.get("chapter_revision_id") or ""),
                "body_hash": str(snapshot.get("body_hash") or ""),
                "goals_fingerprint": str(snapshot.get("goals_fingerprint") or ""),
                "goals": [],
                "results": [],
                **_report_source_fields(snapshot),
            }

        goals_by_id: dict[str, Mapping[str, Any]] = {}
        for goal in goals:
            if (
                not isinstance(goal, Mapping)
                or not isinstance(goal.get("id"), str)
                or not goal["id"].strip()
                or not isinstance(goal.get("text"), str)
                or not goal["text"].strip()
            ):
                raise ReviewError("frozen chapter goals contain malformed entries")
            if goal["id"] in goals_by_id:
                raise ReviewError("frozen chapter goals contain duplicate ids")
            goals_by_id[goal["id"]] = goal
        results_by_id: dict[str, dict[str, Any]] = {}
        for index, raw_result in enumerate(goal_results):
            label = f"goal result[{index}]"
            if not isinstance(raw_result, Mapping):
                raise ReviewError(f"{label} must be an object")
            if set(raw_result) != {"goal_id", "status", "reason", "evidence"}:
                raise ReviewError(f"{label} must contain exactly goal_id, status, reason, and evidence")
            goal_id = raw_result.get("goal_id")
            if not isinstance(goal_id, str) or goal_id not in goals_by_id:
                raise ReviewError(f"{label} references an unknown chapter goal id")
            if goal_id in results_by_id:
                raise ReviewError(f"duplicate chapter goal result id: {goal_id}")
            status = raw_result.get("status")
            if not isinstance(status, str) or status not in CHAPTER_GOAL_STATUSES:
                raise ReviewError(f"{label}.status is unsupported")
            reason = raw_result.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ReviewError(f"{label}.reason must be non-empty text")
            evidence = raw_result.get("evidence")
            if not isinstance(evidence, list):
                raise ReviewError(f"{label}.evidence must be an array")
            if status in {"completed", "unmet"} and not evidence:
                raise ReviewError(f"{label} needs verbatim evidence for {status}")

            validated_evidence: list[dict[str, Any]] = []
            for evidence_index, raw_evidence in enumerate(evidence):
                evidence_label = f"{label}.evidence[{evidence_index}]"
                if not isinstance(raw_evidence, Mapping):
                    raise ReviewError(f"{evidence_label} must be an object")
                if set(raw_evidence) != {"quote", "start", "end", "revision_id"}:
                    raise ReviewError(f"{evidence_label} must contain exactly quote, start, end, and revision_id")
                quote = raw_evidence.get("quote")
                start = raw_evidence.get("start")
                end = raw_evidence.get("end")
                revision_id = raw_evidence.get("revision_id")
                if not isinstance(quote, str) or not quote:
                    raise ReviewError(f"{evidence_label}.quote must be non-empty text")
                if (
                    isinstance(start, bool)
                    or not isinstance(start, int)
                    or isinstance(end, bool)
                    or not isinstance(end, int)
                    or start < 0
                    or end <= start
                    or end > len(body)
                    or body[start:end] != quote
                ):
                    raise ReviewError(f"{evidence_label} does not exactly locate its quote in the current body")
                if revision_id != snapshot.get("chapter_revision_id"):
                    raise ReviewError(f"{evidence_label} references the wrong chapter revision")
                validated_evidence.append(
                    {"quote": quote, "start": start, "end": end, "revision_id": revision_id}
                )
            results_by_id[goal_id] = {
                "goal_id": goal_id,
                "status": status,
                "reason": reason,
                "evidence": validated_evidence,
            }

        missing = [goal["id"] for goal in goals if goal["id"] not in results_by_id]
        if missing:
            raise ReviewError("goal report is missing targets: " + ", ".join(missing))
        return {
            "protocol_version": 1,
            "state": "valid",
            "goal_state": "configured",
            "verification": "pending_author_review",
            "chapter_id": str(snapshot.get("chapter_id") or ""),
            "chapter_revision_id": str(snapshot.get("chapter_revision_id") or ""),
            "body_hash": str(snapshot.get("body_hash") or ""),
            "goals_fingerprint": str(snapshot.get("goals_fingerprint") or ""),
            "goals": list(goals),
            "results": [results_by_id[goal["id"]] for goal in goals],
            **_report_source_fields(snapshot),
        }

    def _finding(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        item["source"] = _decode(item.pop("source_json", None), {})
        return item

    def _audit(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        item["report"] = _decode(item.pop("report_json", None), {})
        return item

    def _audit_freshness(
        self,
        audit: Mapping[str, Any],
        current_fingerprints: dict[tuple[str, str], str | None] | None = None,
    ) -> dict[str, str]:
        """Derive currentness without rewriting the historical audit record."""
        chapter_id = str(audit.get("chapter_id") or "")
        revision_id = str(audit.get("chapter_revision_id") or "")
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            return {"state": "stale", "reason": "chapter_missing"}
        if str(chapter.get("current_revision_id") or "") != revision_id:
            return {"state": "stale", "reason": "chapter_revision_changed"}

        cache = current_fingerprints if current_fingerprints is not None else {}
        key = (chapter_id, revision_id)
        if key not in cache:
            try:
                cache[key] = str(self._context(chapter_id, revision_id)["fingerprint"])
            except ReviewError:
                cache[key] = None
        current = cache[key]
        if current is None:
            return {"state": "stale", "reason": "source_unavailable"}
        if current != str(audit.get("input_fingerprint") or ""):
            return {"state": "stale", "reason": "source_material_changed"}
        # The ordinary audit context only covers the target chapter. The digest,
        # finding list and individual reports must also agree about earlier prose.
        report = audit.get("report") or {}
        manual = report.get("manual_report") or {}
        if not isinstance(manual, Mapping):
            manual = {}
        if report.get("seam_fingerprint"):
            from .story_seam_review import _source_matches

            if not _source_matches(
                self.store, self.notes_root, manual.get("prev_chapter_id"), chapter_id, report["seam_fingerprint"],
            ):
                return {"state": "stale", "reason": "seam_source_changed"}
        elif manual.get("kind") == "seam_review" and manual.get("prev_chapter_id"):
            return {"state": "stale", "reason": "seam_source_unverified"}
        if report.get("blind_reader_source"):
            from .story_blind_reader import reader_window_matches

            if not reader_window_matches(self.store, self.notes_root, chapter_id, report["blind_reader_source"]):
                return {"state": "stale", "reason": "reader_window_changed"}
        elif manual.get("kind") == "blind_reader" and manual.get("window_chapter_ids") != [chapter_id]:
            return {"state": "stale", "reason": "reader_window_unverified"}
        return {"state": "fresh", "reason": ""}

    def _with_audit_freshness(
        self,
        audit: dict[str, Any],
        current_fingerprints: dict[tuple[str, str], str | None] | None = None,
    ) -> dict[str, Any]:
        audit["freshness"] = self._audit_freshness(audit, current_fingerprints)
        return audit

    def _deterministic_findings(self, context: Mapping[str, Any]) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        contract = context.get("contract")
        forbidden = contract.get("forbidden") if isinstance(contract, Mapping) else None
        if forbidden and self.notes_root is not None:
            chapter = self.store.get_chapter(str(context["chapter_id"]))
            body = get_note_content(str(self.notes_root), chapter["note_path"]) if chapter else ""
            if str(forbidden) in str(body or ""):
                findings.append(
                    {
                        "rule_id": "contract.forbidden",
                        "severity": "error",
                        "message": "正文中出现了本章要求避开的内容，请对照本章目标检查。",
                        "source": {"field": "forbidden", "chapter_revision_id": context["chapter_revision_id"]},
                    }
                )
        for diagnostic in self.store.list_diagnostics():
            if diagnostic.get("severity") == "error":
                findings.append(
                    {
                        "rule_id": str(diagnostic.get("code", "story.diagnostic")),
                        "severity": "error",
                        "message": str(diagnostic.get("message") or "故事资料检查未通过，请核对相关设定。"),
                        "source": dict(diagnostic),
                    }
                )
        payoff_report = self.store.evaluate_thread_payoff_windows(
            chapter_id=str(context["chapter_id"])
        )
        for item in payoff_report.get("items", []):
            if item.get("urgency_status") != "overdue":
                continue
            target_bound = item.get("payoff_max_chapter") or item.get("payoff_min_chapter")
            findings.append(
                {
                    "rule_id": "thread.payoff_overdue",
                    "severity": "warning",
                    "message": (
                        f"伏笔「{item['title']}」原定最迟在第 {target_bound} 章回收，"
                        f"到第 {payoff_report['current_chapter_order']} 章仍未回收，已推迟 {item['overdue_by']} 章。"
                    ),
                    "source": {
                        "thread_id": item["thread_id"],
                        "urgency_status": item["urgency_status"],
                        "payoff_max_chapter": item.get("payoff_max_chapter"),
                        "current_chapter_order": payoff_report["current_chapter_order"],
                    },
                }
            )
        from .story_thread_repository import evaluate_thread_chronology_anomalies

        findings.extend(evaluate_thread_chronology_anomalies(self.store))
        from .story_seam_review import deterministic_seam_findings

        findings.extend(
            deterministic_seam_findings(self.store, chapter_id=str(context["chapter_id"]))
        )
        findings.extend(_deceased_onstage_findings(self.store, str(context["chapter_id"])))
        if self.notes_root is not None:
            chapter = self.store.get_chapter(str(context["chapter_id"]))
            body = get_note_content(str(self.notes_root), chapter["note_path"]) if chapter else ""
            if body:
                from .story_style_compiler import check_prose_style, scan_anti_ai_phrases
                from .story_cognition_hints import (
                    compute_onstage_cognition_gaps,
                    scan_unaware_cognition_leaks,
                )

                book_current = self.store.blueprint_service().current("book")
                book_content = book_current.get("content") if isinstance(book_current, Mapping) else {}
                ch_current = self.store.blueprint_service().current(f"chapter:{context['chapter_id']}")
                ch_content = ch_current.get("content") if isinstance(ch_current, Mapping) else {}
                findings.extend(scan_anti_ai_phrases(str(body), book_content=book_content))
                if isinstance(book_content, Mapping) and (
                    isinstance(book_content.get("style_profile"), Mapping)
                    or isinstance(ch_content.get("style_override") if isinstance(ch_content, Mapping) else None, Mapping)
                ):
                    prose_check = check_prose_style(
                        str(body),
                        book_content=book_content,
                        chapter_content=ch_content if isinstance(ch_content, Mapping) else None,
                    )
                    for sig in prose_check["signals"]:
                        findings.append(
                            {
                                "rule_id": "style.signal_warning",
                                "severity": "info",
                                "message": f"{_STYLE_HINTS.get(sig['rule_id'], '请核对这段的文风。')}「{sig['excerpt']}」",
                                "source": sig,
                            }
                        )
                    for note in prose_check["alignment_notes"]:
                        findings.append(
                            {
                                "rule_id": "style.alignment_hint",
                                "severity": "info",
                                "message": note,
                                "source": {"metrics": prose_check["metrics"]},
                            }
                        )
                from .story_analysis_import import scan_reference_proper_noun_leaks

                findings.extend(scan_reference_proper_noun_leaks(str(body), book_content=book_content))
                cognition_gaps = compute_onstage_cognition_gaps(
                    self.store, chapter_id=str(context["chapter_id"])
                )
                findings.extend(scan_unaware_cognition_leaks(str(body), cognition_gaps))
                from .story_resource_repository import scan_depleted_resource_usage

                findings.extend(
                    scan_depleted_resource_usage(
                        self.store,
                        chapter_id=str(context["chapter_id"]),
                        body=str(body),
                    )
                )
        return findings

    def create_audit(
        self,
        *,
        chapter_id: str,
        chapter_revision_id: str,
        run_rules: bool = True,
        report: Mapping[str, Any] | None = None,
        seam_fingerprint: str | None = None,
        blind_reader_source: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        context = self._context(chapter_id, chapter_revision_id)
        audit_id = f"audit_{uuid.uuid4().hex}"
        findings = self._deterministic_findings(context) if run_rules else []
        status = "verified" if run_rules else "unverified"
        audit_report = {
            "mode": "server_rules" if run_rules else "manual_record",
            "status": status,
            "rule_version": RULE_VERSION,
            "context": context,
            "context_fingerprint": context["fingerprint"],
            "findings": findings,
            "manual_report": dict(report or {}),
        }
        # Only the seam runner binds an audit to both manuscripts. A generic
        # caller may supply any manual_report, including its own "kind".
        if seam_fingerprint:
            audit_report["seam_fingerprint"] = seam_fingerprint
        if blind_reader_source:
            audit_report["blind_reader_source"] = dict(blind_reader_source)
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_audits
                (id, project_id, chapter_id, chapter_revision_id, input_fingerprint,
                 rule_version, status, report_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    self.store.project_id,
                    chapter_id,
                    chapter_revision_id,
                    context["fingerprint"],
                    RULE_VERSION,
                    status,
                    _json(audit_report),
                    now,
                    now,
                ),
            )
            persisted: list[dict[str, Any]] = []
            for index, finding in enumerate(findings):
                finding_id = "finding_" + hashlib.sha256(
                    _json({"audit": audit_id, "index": index, "finding": finding}).encode("utf-8")
                ).hexdigest()[:32]
                connection.execute(
                    """
                    INSERT INTO story_findings
                    (id, project_id, audit_id, rule_id, rule_version, severity,
                     message, source_json, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                    """,
                    (
                        finding_id,
                        self.store.project_id,
                        audit_id,
                        finding["rule_id"],
                        RULE_VERSION,
                        finding["severity"],
                        finding["message"],
                        _json(finding.get("source", {})),
                        now,
                        now,
                    ),
                )
                persisted.append({"id": finding_id, "audit_id": audit_id, **finding, "status": "active"})
            audit_report["findings"] = persisted
            connection.execute(
                "UPDATE story_audits SET report_json = ? WHERE id = ? AND project_id = ?",
                (_json(audit_report), audit_id, self.store.project_id),
            )
        created = self.get_audit(audit_id)
        if created is None:
            raise ReviewError("audit_not_found")
        created["findings"] = persisted
        return created

    def get_audit(self, audit_id: str) -> dict[str, Any] | None:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_audits WHERE id = ? AND project_id = ?",
                (audit_id, self.store.project_id),
            ).fetchone()
        return self._with_audit_freshness(self._audit(row)) if row else None

    def list_audits(
        self,
        *,
        chapter_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """按创建时间倒排取审计。`offset` 供"先判范围再截断"那条链往下走：
        视角档里被挡下的审计行不占名额，只取前 N 条再过闸会把可读的那几次挤掉。"""
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ReviewError("limit must be between 1 and 200")
        if not isinstance(offset, int) or offset < 0:
            raise ReviewError("offset must be a non-negative integer")
        clauses = ["project_id = ?"]
        params: list[Any] = [self.store.project_id]
        if chapter_id:
            clauses.append("chapter_id = ?")
            params.append(str(chapter_id))
        params.extend([limit, offset])
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM story_audits WHERE {' AND '.join(clauses)} "
                "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                params,
            ).fetchall()
        current_fingerprints: dict[tuple[str, str], str | None] = {}
        return [
            self._with_audit_freshness(self._audit(row), current_fingerprints)
            for row in rows
        ]

    def latest_observation_audits(self) -> list[dict[str, Any]]:
        """Select the latest per chapter and kind before checking freshness."""
        with self.store._connect() as connection:
            rows = connection.execute(
                """WITH ranked AS (
                       SELECT id, row_number() OVER (
                           PARTITION BY chapter_id, json_extract(report_json, '$.manual_report.kind')
                           ORDER BY created_at DESC, rowid DESC
                       ) AS rank
                       FROM story_audits WHERE project_id=? AND (
                           json_extract(report_json, '$.mode')='server_rules'
                           OR json_extract(report_json, '$.manual_report.kind') IS NOT NULL
                       )
                   )
                   SELECT a.* FROM story_audits a JOIN ranked r ON r.id=a.id
                   WHERE r.rank=1 AND a.project_id=? ORDER BY a.created_at DESC, a.rowid DESC""",
                (self.store.project_id, self.store.project_id),
            ).fetchall()
        cache: dict[tuple[str, str], str | None] = {}
        return [self._with_audit_freshness(self._audit(row), cache) for row in rows]

    def list_findings(self, *, audit_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [self.store.project_id]
        if audit_id:
            clauses.append("audit_id = ?")
            params.append(audit_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        with self.store._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT f.*, a.chapter_id AS audit_chapter_id,
                       a.chapter_revision_id AS audit_chapter_revision_id,
                       a.input_fingerprint AS audit_input_fingerprint,
                       json_object(
                           'seam_fingerprint', json_extract(a.report_json, '$.seam_fingerprint'),
                           'blind_reader_source', json_extract(a.report_json, '$.blind_reader_source'),
                           'manual_report', json_object(
                               'kind', json_extract(a.report_json, '$.manual_report.kind'),
                               'prev_chapter_id', json_extract(a.report_json, '$.manual_report.prev_chapter_id'),
                               'window_chapter_ids', json_extract(a.report_json, '$.manual_report.window_chapter_ids')
                           )
                       ) AS audit_sources
                FROM story_findings f
                LEFT JOIN story_audits a ON a.id = f.audit_id AND a.project_id = f.project_id
                WHERE {' AND '.join('f.' + clause for clause in clauses)}
                ORDER BY f.created_at, f.id
                """,
                params,
            ).fetchall()
        current_fingerprints: dict[tuple[str, str], str | None] = {}
        freshness: dict[str, dict[str, str]] = {}
        result: list[dict[str, Any]] = []
        for row in rows:
            item = self._finding(row)
            audit = {
                "chapter_id": row["audit_chapter_id"],
                "chapter_revision_id": row["audit_chapter_revision_id"],
                "input_fingerprint": row["audit_input_fingerprint"],
                "report": _decode(item.pop("audit_sources"), {}),
            }
            if item["audit_id"] not in freshness:
                freshness[item["audit_id"]] = (
                    self._audit_freshness(audit, current_fingerprints)
                    if audit["chapter_id"] is not None
                    else {"state": "stale", "reason": "audit_missing"}
                )
            item["freshness"] = freshness[item["audit_id"]]
            for key in ("audit_chapter_id", "audit_chapter_revision_id", "audit_input_fingerprint"):
                item.pop(key, None)
            result.append(item)
        return result

    def add_finding(
        self,
        *,
        audit_id: str,
        rule_id: str,
        severity: str,
        message: str,
        source: Mapping[str, Any] | None = None,
        rule_version: str = RULE_VERSION,
    ) -> dict[str, Any]:
        if severity not in FINDING_SEVERITIES:
            raise ReviewError("unsupported finding severity")
        if not str(rule_id).strip() or not str(message).strip():
            raise ReviewError("rule_id and message are required")
        audit = self.get_audit(audit_id)
        if audit is None:
            raise ReviewError("audit_not_found")
        now = _now()
        finding_id = f"finding_{uuid.uuid4().hex}"
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_findings
                (id, project_id, audit_id, rule_id, rule_version, severity,
                 message, source_json, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (
                    finding_id,
                    self.store.project_id,
                    audit_id,
                    str(rule_id).strip(),
                    rule_version,
                    severity,
                    str(message).strip(),
                    _json(dict(source or {})),
                    now,
                    now,
                ),
            )
        return self._finding(
            {
                "id": finding_id,
                "project_id": self.store.project_id,
                "audit_id": audit_id,
                "rule_id": str(rule_id).strip(),
                "rule_version": rule_version,
                "severity": severity,
                "message": str(message).strip(),
                "source_json": _json(dict(source or {})),
                "status": "active",
                "created_at": now,
                "updated_at": now,
            }
        )

    def waive_finding(self, finding_id: str, *, reason: str, scope: str = "chapter") -> dict[str, Any]:
        reason = str(reason or "").strip()
        if not reason:
            raise ReviewError("reason is required")
        with self.store._connect() as connection:
            row = connection.execute(
                """
                SELECT f.*, a.chapter_id, a.chapter_revision_id, a.input_fingerprint
                FROM story_findings f JOIN story_audits a ON a.id = f.audit_id
                WHERE f.id = ? AND f.project_id = ? AND a.project_id = ?
                """,
                (finding_id, self.store.project_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise ReviewError("finding_not_found")
        current = self.store.get_chapter(row["chapter_id"])
        if current is None or current["current_revision_id"] != row["chapter_revision_id"]:
            raise ReviewError("waiver_stale")
        waiver_id = f"waiver_{uuid.uuid4().hex}"
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_waivers
                (id, project_id, finding_id, audit_id, input_fingerprint, scope, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    waiver_id,
                    self.store.project_id,
                    finding_id,
                    row["audit_id"],
                    row["input_fingerprint"],
                    scope,
                    reason,
                    _now(),
                ),
            )
        return {
            "id": waiver_id,
            "finding_id": finding_id,
            "audit_id": row["audit_id"],
            "input_fingerprint": row["input_fingerprint"],
            "scope": scope,
            "reason": reason,
        }

    def create_proposal(
        self,
        *,
        kind: str,
        payload: Mapping[str, Any],
        source_revision: str | None = None,
        task: str = "canon-proposal",
        input_fingerprint: str = "",
    ) -> dict[str, Any]:
        if not str(kind).strip() or not isinstance(payload, Mapping):
            raise ReviewError("proposal kind and payload are required")
        proposal = self.store.create_proposal(
            kind=str(kind).strip(),
            payload=dict(payload),
            source_revision=source_revision,
        )
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO story_proposal_meta
                (proposal_id, project_id, task, input_fingerprint, chapter_revision_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal["id"],
                    self.store.project_id,
                    str(task).strip() or "canon-proposal",
                    str(input_fingerprint or ""),
                    source_revision,
                    now,
                ),
            )
        proposal["task"] = str(task).strip() or "canon-proposal"
        proposal["input_fingerprint"] = str(input_fingerprint or "")
        return proposal

    def _proposal_rows(self, selected: Sequence[str], current_revision: str | None) -> list[dict[str, Any]]:
        proposals = {item["id"]: item for item in self.store.list_proposals()}
        result: list[dict[str, Any]] = []
        for proposal_id in sorted(set(selected)):
            proposal = proposals.get(proposal_id)
            if proposal is None or proposal.get("status") not in {"pending", "accepted"}:
                raise ReviewError(f"proposal_stale: {proposal_id}")
            source_revision = proposal.get("source_revision")
            kind = str(proposal.get("kind") or "").strip().lower()
            if kind == "story_changeset":
                payload = proposal.get("payload")
                expected_fingerprint = (
                    str(payload.get("source_fingerprint") or "") if isinstance(payload, Mapping) else ""
                )
                if (
                    not expected_fingerprint
                    or str(source_revision or "") != expected_fingerprint
                    or str(proposal.get("source_fingerprint") or "") != expected_fingerprint
                ):
                    raise ReviewError(f"proposal_stale: {proposal_id}")
            # Agent sessions without a bound chapter still produce valid
            # project-scoped proposals. The audit remains the author-facing
            # gate; ``agent-context`` is intentionally not a chapter revision.
            # Story ChangeSets carry their own read-set fingerprint and are
            # re-simulated by _preflight_proposals at the transaction boundary.
            if (
                kind != "story_changeset"
                and source_revision
                and source_revision not in {current_revision, "agent-context"}
            ):
                raise ReviewError(f"proposal_stale: {proposal_id}")
            result.append(proposal)
        return result

    def _preflight_entity_proposal(self, proposal: Mapping[str, Any]) -> None:
        kind = str(proposal.get("kind") or "").strip().lower()
        payload = proposal.get("payload")
        if not isinstance(payload, Mapping):
            raise ReviewError(f"proposal validation failed: {kind} payload must be an object")
        action = str(payload.get("action") or kind.removeprefix("entity_")).strip().lower()
        if action == "create":
            entity = payload.get("entity")
            if not isinstance(entity, Mapping):
                raise ReviewError("proposal validation failed: entity_create requires entity")
            entity_kind = str(entity.get("kind") or "").strip().lower()
            name = str(entity.get("name") or "").strip()
            if entity_kind not in {"world", "character", "organization", "faction", "place", "location", "term", "world_rule", "object", "item", "event", "thread", "fact"}:
                raise ReviewError(f"proposal validation failed: unsupported entity kind: {entity_kind}")
            if not name:
                raise ReviewError("proposal validation failed: entity name is required")
            if str(entity.get("status") or "active") not in {"active", "archived", "stale"}:
                raise ReviewError("proposal validation failed: unsupported entity status")
            if entity.get("profile") is not None:
                try:
                    normalize_profile_patch(entity_kind, entity.get("profile"))
                except StoryStateError as error:
                    raise ReviewError(f"proposal validation failed: {error}") from error
            return

        entity_id = str(payload.get("entity_id") or "").strip()
        current = self.store.get_entity(entity_id) if entity_id else None
        if current is None:
            raise ReviewError(f"proposal validation failed: entity not found: {entity_id}")
        expected_revision_id = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id")
        if not expected_revision_id:
            raise ReviewError("expected_revision_required")
        if expected_revision_id != current.get("revision_id"):
            raise ReviewError(f"proposal_stale: {proposal.get('id')}")
        expected_updated_at = payload.get("expected_updated_at") or (proposal.get("before") or {}).get("updated_at")
        if expected_updated_at and expected_updated_at != current.get("updated_at"):
            raise ReviewError(f"proposal_stale: {proposal.get('id')}")
        self._preflight_source_baseline(proposal, "entity", entity_id)
        if action == "delete":
            return
        changes = payload.get("changes")
        if not isinstance(changes, Mapping) or not changes:
            raise ReviewError("proposal validation failed: entity_update requires changes")
        allowed = {"kind", "name", "summary", "aliases", "status", "metadata"}
        unknown = set(changes) - allowed
        if unknown:
            raise ReviewError(f"proposal validation failed: unsupported entity fields: {', '.join(sorted(unknown))}")
        if "kind" in changes and str(changes["kind"]).strip().lower() not in {"world", "character", "organization", "faction", "place", "location", "term", "world_rule", "object", "item", "event", "thread", "fact"}:
            raise ReviewError("proposal validation failed: unsupported entity kind")
        if "name" in changes and not str(changes["name"] or "").strip():
            raise ReviewError("proposal validation failed: entity name is required")
        if "status" in changes and changes["status"] not in {"active", "archived", "stale"}:
            raise ReviewError("proposal validation failed: unsupported entity status")

    def _preflight_typed_proposal(self, proposal: Mapping[str, Any]) -> None:
        kind = str(proposal.get("kind") or "").strip().lower()
        payload = proposal.get("payload")
        if not isinstance(payload, Mapping):
            raise ReviewError(f"proposal validation failed: {kind} payload must be an object")
        if kind in {"relationship_create", "relationship_update", "relationship_delete"}:
            relationship_id = str(payload.get("relationship_id") or "").strip()
            current = self.store.get_relationship(relationship_id) if relationship_id else None
            action = str(payload.get("action") or kind.removeprefix("relationship_")).strip().lower()
            if action == "delete":
                if current is None:
                    raise ReviewError(f"proposal validation failed: relationship not found: {relationship_id}")
                expected = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id")
                if expected and expected != current.get("revision_id"):
                    raise ReviewError(f"proposal_stale: {proposal.get('id')}")
                self._preflight_source_baseline(proposal, "relationship", relationship_id)
                return
            changes = payload.get("changes")
            if not isinstance(changes, Mapping):
                raise ReviewError("proposal validation failed: relationship changes are required")
            if action == "update":
                if current is None:
                    raise ReviewError(f"proposal validation failed: relationship not found: {relationship_id}")
                expected = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id")
                if expected and expected != current.get("revision_id"):
                    raise ReviewError(f"proposal_stale: {proposal.get('id')}")
                self._preflight_source_baseline(proposal, "relationship", relationship_id)
            try:
                self.store.validate_relationship_input(**{
                    key: value for key, value in changes.items() if key != "metadata"
                })
            except (StoryStateError, ValueError, TypeError) as exc:
                raise ReviewError(f"proposal validation failed: {exc}") from exc
            return

        if kind in {"fact_create", "fact_update", "fact_delete"}:
            fact_id = str(payload.get("fact_id") or "").strip()
            current = self.store.get_fact(fact_id) if fact_id else None
            action = str(payload.get("action") or kind.removeprefix("fact_")).strip().lower()
            if action == "delete":
                if current is None:
                    raise ReviewError(f"proposal validation failed: fact not found: {fact_id}")
                expected = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id")
                if expected and expected != current.get("revision_id"):
                    raise ReviewError(f"proposal_stale: {proposal.get('id')}")
                self._preflight_source_baseline(proposal, "fact", fact_id)
                return
            changes = payload.get("changes")
            if not isinstance(changes, Mapping):
                raise ReviewError("proposal validation failed: fact changes are required")
            if action == "update":
                if current is None:
                    raise ReviewError(f"proposal validation failed: fact not found: {fact_id}")
                expected = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id")
                if expected and expected != current.get("revision_id"):
                    raise ReviewError(f"proposal_stale: {proposal.get('id')}")
                self._preflight_source_baseline(proposal, "fact", fact_id)
            try:
                self.store.validate_fact_input(**{
                    key: value for key, value in changes.items() if key != "metadata"
                })
            except (StoryStateError, ValueError, TypeError) as exc:
                raise ReviewError(f"proposal validation failed: {exc}") from exc
            return

        if kind in {"thread_create", "thread_update", "thread_delete"}:
            thread_id = str(payload.get("thread_id") or "").strip()
            current = self.store.get_thread(thread_id) if thread_id else None
            action = str(payload.get("action") or kind.removeprefix("thread_")).strip().lower()
            if action == "delete":
                if current is None:
                    raise ReviewError(f"proposal validation failed: thread not found: {thread_id}")
                expected = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id")
                if expected and expected != current.get("revision_id"):
                    raise ReviewError(f"proposal_stale: {proposal.get('id')}")
                self._preflight_source_baseline(proposal, "thread", thread_id)
                return
            changes = payload.get("changes")
            if not isinstance(changes, Mapping) or not changes.get("title"):
                raise ReviewError("proposal validation failed: thread title is required")
            if action == "update":
                if current is None:
                    raise ReviewError(f"proposal validation failed: thread not found: {thread_id}")
                expected = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id")
                if expected and expected != current.get("revision_id"):
                    raise ReviewError(f"proposal_stale: {proposal.get('id')}")
                self._preflight_source_baseline(proposal, "thread", thread_id)
            if changes.get("status") not in {"open", "resolved", "dormant", "archived"}:
                raise ReviewError("proposal validation failed: unsupported thread status")
            for entity_id in changes.get("entity_ids", []):
                if self.store.get_entity(entity_id) is None:
                    raise ReviewError(f"proposal validation failed: thread entity not found: {entity_id}")
            for chapter_id in changes.get("chapter_ids", []):
                if self.store.get_chapter(chapter_id) is None:
                    raise ReviewError(f"proposal validation failed: thread chapter not found: {chapter_id}")

    def _preflight_proposals(
        self,
        proposals: Sequence[Mapping[str, Any]],
        *,
        allow_file_backed: bool = False,
    ) -> None:
        """Validate every canonical proposal before the first one is applied.

        Proposal rows are intentionally staged as JSON, so validation has to be
        repeated at the review boundary.  Keeping this pass side-effect free
        prevents a later invalid proposal from leaving an earlier proposal
        committed while the author-facing operation reports failure.
        """
        existing_relationships = {
            (
                str(item["source_entity_id"]),
                str(item["target_entity_id"]),
                str(item["relation_type"]).strip().lower(),
            )
            for item in self.store.list_relationships()
        }
        selected_relationships: set[tuple[str, str, str]] = set()
        selected_settlement_items: set[tuple[str, str]] = set()
        for proposal in proposals:
            kind = str(proposal.get("kind") or "").strip().lower()
            if kind == "story_changeset":
                payload = proposal.get("payload")
                if not isinstance(payload, Mapping):
                    raise ReviewError("story changeset proposal payload must be an object")
                from .story_engine_apply import validate_story_changeset_proposal

                try:
                    preview = validate_story_changeset_proposal(
                        self.store,
                        proposal,
                        notes_root=self.notes_root,
                        allow_file_backed=allow_file_backed,
                    )
                    if source := preview.get("settlement_review"):
                        items = {(source["settlement_id"], action["action_id"]) for action in preview["actions"]}
                        if items & selected_settlement_items:
                            raise ReviewError("validation_expired: 所选提案中有重复的章末回顾变更。")
                        selected_settlement_items.update(items)
                except StoryStateError as error:
                    raise ReviewError(f"proposal validation failed: {error}") from error
                continue
            if kind == "story_time_model_update":
                payload = proposal.get("payload")
                if not isinstance(payload, Mapping):
                    raise ReviewError("story time model proposal payload must be an object")
                current = self.store.get_story_time_model()["settings"]
                if str(payload.get("expected_revision_id") or "") != str(current.get("revision_id") or "0"):
                    raise ReviewError(f"proposal_stale: {proposal.get('id')}")
                conventions = payload.get("conventions") or {}
                if not isinstance(conventions, Mapping):
                    raise ReviewError("story time conventions must be an object")
                if any(len(str(payload.get(key) or "")) > 160 for key in ("calendar_name", "era_name", "smallest_unit")):
                    raise ReviewError("story time setting exceeds the field limit")
                continue
            if kind == "story_position_create":
                payload = proposal.get("payload")
                if not isinstance(payload, Mapping) or not str(payload.get("label") or "").strip():
                    raise ReviewError("story position requires a label")
                chapter_id = str(payload.get("chapter_id") or "").strip()
                if chapter_id and self.store.get_chapter(chapter_id) is None:
                    raise ReviewError("story position chapter reference is not in this project")
                continue
            if kind == "story_position_precedence_create":
                payload = proposal.get("payload")
                if not isinstance(payload, Mapping):
                    raise ReviewError("story position precedence payload must be an object")
                before = str(payload.get("before_position_id") or "")
                after = str(payload.get("after_position_id") or "")
                if not before or not after or self.store.get_position(before) is None or self.store.get_position(after) is None:
                    raise ReviewError("story position precedence endpoints must exist in this project")
                with self.store.connection_scope() as connection:
                    if before == after or before in self.store._connected(
                        connection, kind="precedence", start=after, direction="out"
                    ):
                        raise ReviewError("story position precedence would create a cycle")
                continue
            if kind in {"entity_create", "entity_update", "entity_delete"}:
                self._preflight_entity_proposal(proposal)
                continue
            if kind in {
                "relationship_create", "relationship_update", "relationship_delete",
                "fact_create", "fact_update", "fact_delete",
                "thread_create", "thread_update", "thread_delete",
            }:
                self._preflight_typed_proposal(proposal)
                continue
            if kind == "material_update":
                self._preflight_material_candidate(proposal)
                continue
            if kind in {"chapter_create", "chapter_update"}:
                self._preflight_chapter_proposal(proposal)
                continue
            if kind == "semantic_refactor":
                self._preflight_semantic_refactor(proposal)
                continue
            if kind not in {"fact", "relationship", "relation"}:
                continue
            payload = proposal.get("payload")
            if not isinstance(payload, Mapping):
                raise ReviewError(f"proposal validation failed: {kind} payload must be an object")
            try:
                if kind == "fact":
                    self.store.validate_fact_input(
                        subject_entity_id=payload.get("subject_entity_id", ""),
                        predicate=payload.get("predicate", ""),
                        object_entity_id=payload.get("object_entity_id"),
                        object_value=payload.get("object_value"),
                        status=payload.get("status", "active"),
                        evidence=payload.get("evidence", []),
                        valid_from=payload.get("valid_from"),
                        valid_to=payload.get("valid_to"),
                        source="author",
                        confidence=payload.get("confidence", "confirmed"),
                        revision_id=payload.get("revision_id", "proposal"),
                        notes=payload.get("notes", ""),
                    )
                    continue

                source_entity_id = payload.get("source_entity_id", payload.get("from_entity_id", ""))
                target_entity_id = payload.get("target_entity_id", payload.get("to_entity_id", ""))
                relation_type = str(payload.get("relation_type", payload.get("type", ""))).strip().lower()
                self.store.validate_relationship_input(
                    source_entity_id=source_entity_id,
                    target_entity_id=target_entity_id,
                    relation_type=relation_type,
                    direction=payload.get("direction"),
                    evidence=payload.get("evidence", []),
                    status=payload.get("status", "active"),
                    valid_from=payload.get("valid_from"),
                    valid_to=payload.get("valid_to"),
                    visibility=payload.get("visibility", "public"),
                    source="author",
                    confidence=payload.get("confidence", "confirmed"),
                    revision_id=payload.get("revision_id", "proposal"),
                    notes=payload.get("notes", ""),
                )
                relationship_key = (str(source_entity_id).strip(), str(target_entity_id).strip(), relation_type)
                if relationship_key in existing_relationships or relationship_key in selected_relationships:
                    raise StoryStateError("relationship already exists")
                selected_relationships.add(relationship_key)
            except (StoryStateError, ValueError, TypeError) as exc:
                raise ReviewError(f"proposal validation failed: {exc}") from exc

    def _preflight_chapter_proposal(self, proposal: Mapping[str, Any]) -> None:
        payload = proposal.get("payload")
        if not isinstance(payload, Mapping):
            raise ReviewError("chapter proposal payload must be an object")
        action = str(payload.get("action") or "update").strip().lower()
        changes = payload.get("changes")
        if not isinstance(changes, Mapping):
            raise ReviewError("chapter proposal changes must be an object")
        if action == "create":
            try:
                note_path = normalize_note_path(changes.get("note_path"))
            except (StoryStateError, ValueError) as exc:
                raise ReviewError(f"proposal validation failed: {exc}") from exc
            if any(chapter.get("note_path") == note_path for chapter in self.store.list_chapters()):
                raise ReviewError("proposal validation failed: chapter note path already exists")
            if not str(changes.get("title") or "").strip():
                raise ReviewError("proposal validation failed: chapter title is required")
            status = str(changes.get("status") or "planned")
            if status not in CHAPTER_STATUSES:
                raise ReviewError(f"proposal validation failed: unsupported chapter status: {status}")
        elif action in {"update", "archive"}:
            chapter_id = str(payload.get("chapter_id") or "").strip()
            current = self.store.get_chapter(chapter_id)
            if current is None:
                raise ReviewError("proposal validation failed: chapter not found")
            expected_revision_id = payload.get("expected_revision_id") or (proposal.get("before") or {}).get("current_revision_id")
            if expected_revision_id and expected_revision_id != current.get("current_revision_id"):
                raise ReviewError(f"proposal_stale: {proposal.get('id')}")
            expected_updated_at = payload.get("expected_updated_at") or (proposal.get("before") or {}).get("updated_at")
            if expected_updated_at and expected_updated_at != current.get("updated_at"):
                raise ReviewError(f"proposal_stale: {proposal.get('id')}")
            if "note_path" in changes:
                raise ReviewError("proposal validation failed: chapter note_path cannot be changed")
            status = changes.get("status", current.get("status"))
            if status not in CHAPTER_STATUSES:
                raise ReviewError(f"proposal validation failed: unsupported chapter status: {status}")
            if action == "archive" and status != "archived":
                raise ReviewError("proposal validation failed: archive action must set archived status")
            if action == "archive" and "content" in changes:
                raise ReviewError("proposal validation failed: archive action cannot change chapter content")
        else:
            raise ReviewError(f"proposal validation failed: unsupported chapter action: {action}")

        pov_entity_id = changes.get("pov_entity_id")
        if pov_entity_id and self.store.get_entity(str(pov_entity_id)) is None:
            raise ReviewError("proposal validation failed: chapter POV entity not found")
        for entity_id in changes.get("participant_entity_ids", []) or []:
            if self.store.get_entity(str(entity_id)) is None:
                raise ReviewError(f"proposal validation failed: chapter participant entity not found: {entity_id}")
        if "content" in changes and not isinstance(changes.get("content"), str):
            raise ReviewError("proposal validation failed: chapter content must be text")
        expected_fingerprint = str(payload.get("expected_content_fingerprint") or "")
        if "content" in changes and expected_fingerprint:
            current_content = get_note_content(str(self.notes_root or self.store.vault_root), str(current.get("note_path") or ""))
            if current_content is None or content_fingerprint(current_content) != expected_fingerprint:
                raise ReviewError(f"proposal_stale: {proposal.get('id')}")

    def _preflight_semantic_refactor(self, proposal: Mapping[str, Any]) -> None:
        payload = proposal.get("payload")
        if not isinstance(payload, Mapping):
            raise ReviewError("semantic refactor payload must be an object")
        chapter_id = str(payload.get("chapter_id") or "").strip()
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise ReviewError("proposal validation failed: chapter not found")
        expected_revision_id = payload.get("expected_revision_id")
        if expected_revision_id and expected_revision_id != chapter.get("current_revision_id"):
            raise ReviewError(f"proposal_stale: {proposal.get('id')}")
        if self.notes_root is None:
            raise ReviewError("semantic refactor requires a project document root")
        content = get_note_content(str(self.notes_root), str(chapter.get("note_path") or "")) or ""
        try:
            preview = preview_refactor(
                self.store,
                chapter_id,
                content,
                entity_id=str(payload.get("entity_id") or ""),
                replacement=str(payload.get("replacement") or ""),
            )
        except (SemanticError, StoryStateError, ValueError) as exc:
            raise ReviewError(f"proposal validation failed: {exc}") from exc
        expected_fingerprint = str(payload.get("expected_input_fingerprint") or "")
        if expected_fingerprint and expected_fingerprint != preview["input_fingerprint"]:
            raise ReviewError(f"proposal_stale: {proposal.get('id')}")
        if not preview["changes"]:
            raise ReviewError("proposal validation failed: semantic refactor has no changes")

    def _chapter_note_snapshots(self, proposals: Sequence[Mapping[str, Any]]) -> dict[Path, str | None]:
        """Capture author documents that a proposal may change for rollback."""

        if self.notes_root is None:
            return {}
        adapter = ChapterDocumentAdapter(self.notes_root, self.store)
        snapshots: dict[Path, str | None] = {}
        for proposal in proposals:
            kind = str(proposal.get("kind") or "").strip().lower()
            if kind == "material_update":
                payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
                entity = self.store.get_entity(str(payload.get("entity_id") or ""))
                source = (entity.get("metadata") or {}).get("story_rule_source") if entity else None
                if isinstance(source, Mapping) and source:
                    module = str(source.get("module") or "").strip()
                    source_path = str(source.get("document_path") or "").strip()
                    definition = STORY_ENTRY_DEFINITIONS.get(module)
                    if (
                        definition is not None
                        and source_path == str(definition["path"])
                        and str(source.get("entry_key") or "") == f"entity:{entity['id']}"
                    ):
                        full_path = (self.notes_root / source_path).resolve()
                        try:
                            full_path.relative_to(self.notes_root)
                        except ValueError as error:
                            raise ReviewError("invalid linked Story document path") from error
                        try:
                            snapshots[full_path] = full_path.read_text(encoding="utf-8") if full_path.is_file() else None
                        except OSError as error:
                            raise ReviewError("failed to snapshot linked Story document") from error
                changes = payload.get("changes") if isinstance(payload.get("changes"), Mapping) else {}
                suggestions = changes.get("new_attribute_suggestions")
                extension_values = changes.get("extension_values")
                has_extension_value_suggestions = isinstance(suggestions, (list, tuple)) and any(
                    isinstance(item, Mapping) and "value" in item for item in suggestions
                )
                has_extension_value_writes = isinstance(extension_values, Mapping) and bool(extension_values)
                if has_extension_value_suggestions or has_extension_value_writes:
                    from .story_material_sync import material_document_path

                    root = Path(self.notes_root).expanduser().resolve()
                    extension_path = (root / material_document_path("material_extension")).resolve()
                    try:
                        extension_path.relative_to(root)
                    except ValueError as error:
                        raise ReviewError("invalid material extension document path") from error
                    try:
                        snapshots[extension_path] = (
                            extension_path.read_text(encoding="utf-8") if extension_path.is_file() else None
                        )
                    except OSError as error:
                        raise ReviewError("failed to snapshot material extension document") from error
                continue
            if kind not in {"chapter_create", "chapter_update", "semantic_refactor"}:
                continue
            payload = proposal.get("payload") or {}
            changes = payload.get("changes") if isinstance(payload, Mapping) else {}
            note_path = changes.get("note_path") if isinstance(changes, Mapping) else None
            if kind == "semantic_refactor" or not note_path:
                chapter = self.store.get_chapter(str((payload or {}).get("chapter_id") or ""))
                note_path = chapter.get("note_path") if chapter else None
            if not note_path:
                continue
            full_path = adapter._full_path(str(note_path))
            snapshots[full_path] = get_note_content(str(self.notes_root), str(note_path))
        return snapshots

    def _restore_chapter_notes(
        self,
        snapshots: Mapping[Path, str | None],
        applied: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        if self.notes_root is None:
            return
        adapter = ChapterDocumentAdapter(self.notes_root, self.store)
        applied_rows = list(applied) if isinstance(applied, (list, tuple)) else ([applied] if isinstance(applied, Mapping) else [])
        material_writes: dict[Path, str] = {}
        for row in applied_rows:
            for sync_key in ("document_sync", "extension_document_sync"):
                sync = row.get(sync_key) if isinstance(row.get(sync_key), Mapping) else {}
                if not sync.get("changed") or not sync.get("path") or not sync.get("content_fingerprint"):
                    continue
                target = (self.notes_root / str(sync["path"])).resolve()
                material_writes[target] = str(sync["content_fingerprint"])
        for full_path, content in snapshots.items():
            current: str | None
            try:
                current = full_path.read_text(encoding="utf-8") if full_path.is_file() else None
            except OSError as exc:
                raise ReviewError("outcome_unknown: rollback could not read a changed Story document") from exc
            if current == content:
                continue
            expected_written_fingerprint = material_writes.get(full_path)
            if full_path in material_writes and (
                current is None or content_fingerprint(current) != expected_written_fingerprint
            ):
                raise ReviewError(
                    "outcome_unknown: linked Story document changed after material candidate adoption"
                )
            try:
                adapter._restore_content(full_path, content)
                relative = full_path.relative_to(self.notes_root).as_posix()
                restored = get_note_content(str(self.notes_root), relative)
            except Exception as exc:
                raise ReviewError(
                    "outcome_unknown: chapter document rollback could not be completed"
                ) from exc
            if restored != content:
                raise ReviewError(
                    "outcome_unknown: chapter document rollback could not be verified"
                )

    def _preflight_material_candidate(self, proposal: Mapping[str, Any]) -> None:
        """资料候选在审批边界上重新校验：提案行是 JSON，暂存时的校验不能当数。"""

        try:
            validated = validate_candidate(self.store, proposal)
            entity = self.store.get_entity(validated["entity_id"])
            if entity is None or str(entity.get("revision_id") or "") != validated["expected_revision_id"]:
                raise StoryStateError("material_candidate_revision_moved: entity revision changed")
            self._preflight_source_baseline(proposal, "entity", validated["entity_id"])
            payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
            expected_definitions = payload.get("expected_field_definition_revisions")
            if expected_definitions is not None:
                from .story_material_candidates import _field_definition_revision

                expected = dict(expected_definitions or {})
                actual = {
                    str(path): _field_definition_revision(str(path), str(entity.get("kind") or ""))
                    for path in expected
                }
                if expected != actual:
                    raise StoryStateError("material_candidate_field_definition_stale")
        except StoryStateError as error:
            raise ReviewError(f"proposal validation failed: {error}") from error

    def _apply_proposal(
        self, proposal: Mapping[str, Any], *, allow_file_backed: bool = False
    ) -> dict[str, Any]:
        kind = str(proposal.get("kind") or "").lower()
        payload = proposal.get("payload") or {}
        if kind == "story_changeset":
            if not isinstance(payload, Mapping):
                raise ReviewError("story changeset proposal payload must be an object")
            from .story_engine_apply import apply_story_changeset

            return apply_story_changeset(
                self.store,
                payload,
                notes_root=self.notes_root,
                allow_file_backed=allow_file_backed,
                actor=str(proposal.get("actor") or ""),
            )
        elif kind == "story_time_model_update":
            if not isinstance(payload, Mapping):
                raise ReviewError("story time model proposal payload must be an object")
            settings = self.store.update_story_time_model(
                calendar_name=payload.get("calendar_name", ""),
                era_name=payload.get("era_name", ""),
                smallest_unit=payload.get("smallest_unit", ""),
                conventions=payload.get("conventions", {}),
                expected_revision_id=str(payload.get("expected_revision_id") or ""),
            )
            return {"settings": settings}
        elif kind == "story_position_create":
            if not isinstance(payload, Mapping):
                raise ReviewError("story position proposal payload must be an object")
            position = self.store.create_position(
                label=str(payload.get("label") or ""),
                chapter_id=payload.get("chapter_id") or None,
                calendar_label=str(payload.get("calendar_label") or ""),
                metadata=payload.get("metadata") or {},
            )
            return {"position": position}
        elif kind == "story_position_precedence_create":
            if not isinstance(payload, Mapping):
                raise ReviewError("story position precedence payload must be an object")
            edge = self.store.add_position_precedence(
                before_position_id=str(payload.get("before_position_id") or ""),
                after_position_id=str(payload.get("after_position_id") or ""),
                note=str(payload.get("note") or ""),
            )
            return {"position_edge": edge}
        elif kind == "entity_create":
            return commit_record_change(
                self.store, self.notes_root, proposal, operation_id=proposal.get("operation_id")
            )
        elif kind == "entity_update":
            return commit_record_change(
                self.store, self.notes_root, proposal, operation_id=proposal.get("operation_id")
            )
        elif kind == "entity_delete":
            if not isinstance(payload, Mapping):
                raise ReviewError("entity_delete proposal payload must be an object")
            expected_updated_at = payload.get("expected_updated_at")
            if expected_updated_at is None:
                expected_updated_at = (proposal.get("before") or {}).get("updated_at")
            deleted = self.store.delete_entity(
                str(payload.get("entity_id") or ""),
                expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id"),
                expected_updated_at=expected_updated_at,
            )
            return {"entity": deleted}
        elif kind in {"relationship_create", "relationship_update", "relationship_delete"}:
            if not isinstance(payload, Mapping):
                raise ReviewError("relationship proposal payload must be an object")
            action = str(payload.get("action") or kind.removeprefix("relationship_")).strip().lower()
            relationship_id = str(payload.get("relationship_id") or "")
            if action == "delete":
                deleted = self.store.delete_relationship(
                    relationship_id,
                    expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id"),
                )
                return {"relationship": deleted}
            elif action in {"create", "update"}:
                coordinated = {
                    **dict(proposal),
                    "kind": f"relationship_{action}",
                    "payload": {**dict(payload), "action": action},
                }
                return commit_record_change(
                    self.store, self.notes_root, coordinated, operation_id=proposal.get("operation_id")
                )
            else:
                updated = self.store.update_relationship(
                    relationship_id,
                    expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id"),
                    **dict(payload.get("changes") or {}),
                )
                return {"relationship": updated}
        elif kind in {"fact_create", "fact_update", "fact_delete"}:
            if not isinstance(payload, Mapping):
                raise ReviewError("fact proposal payload must be an object")
            action = str(payload.get("action") or kind.removeprefix("fact_")).strip().lower()
            fact_id = str(payload.get("fact_id") or "")
            if action == "delete":
                deleted = self.store.delete_fact(
                    fact_id,
                    expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id"),
                )
                return {"fact": deleted}
            elif action == "create":
                return commit_record_change(
                    self.store, self.notes_root, proposal, operation_id=proposal.get("operation_id")
                )
            else:
                updated = self.store.update_fact(
                    fact_id,
                    expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id"),
                    **dict(payload.get("changes") or {}),
                )
                return {"fact": updated}
        elif kind == "material_update":
            # 作者采用时，自定义属性的字段定义和值也由同一协调入口写入。
            return apply_candidate(self.store, proposal, notes_root=self.notes_root)
        elif kind in {"thread_create", "thread_update", "thread_delete"}:
            if not isinstance(payload, Mapping):
                raise ReviewError("thread proposal payload must be an object")
            action = str(payload.get("action") or kind.removeprefix("thread_")).strip().lower()
            thread_id = str(payload.get("thread_id") or "")
            if action == "delete":
                deleted = self.store.delete_thread(
                    thread_id,
                    expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id"),
                )
                return {"thread": deleted}
            elif action == "create":
                return commit_record_change(
                    self.store, self.notes_root, proposal, operation_id=proposal.get("operation_id")
                )
            else:
                updated = self.store.update_thread(
                    thread_id,
                    expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("revision_id"),
                    **dict(payload.get("changes") or {}),
                )
                return {"thread": updated}
        elif kind in {"chapter_create", "chapter_update"}:
            if not isinstance(payload, Mapping):
                raise ReviewError("chapter proposal payload must be an object")
            if self.notes_root is None:
                raise ReviewError("chapter proposal requires a project document root")
            adapter = ChapterDocumentAdapter(self.notes_root, self.store)
            action = str(payload.get("action") or kind.removeprefix("chapter_")).strip().lower()
            changes = dict(payload.get("changes") or {})
            content_supplied = "content" in changes
            content = changes.pop("content", None)
            changes.pop("note_path", None)
            if action == "create":
                note_path = (payload.get("changes") or {}).get("note_path")
                created = adapter.create(
                    note_path=str(note_path or ""),
                    title=changes.pop("title", None),
                    content=content if content_supplied else None,
                    status=changes.pop("status", "planned"),
                    pov_entity_id=changes.pop("pov_entity_id", None),
                    participant_entity_ids=changes.pop("participant_entity_ids", None),
                    contract=changes.pop("contract", None),
                    author="author via Agent",
                    operation_id=f"story-review:{proposal['id']}",
                )
                if changes:
                    raise ReviewError(f"unsupported chapter fields: {', '.join(sorted(changes))}")
                return {"chapter": created}
            chapter_id = str(payload.get("chapter_id") or "")
            updated = adapter.update(
                chapter_id,
                expected_revision_id=payload.get("expected_revision_id") or (proposal.get("before") or {}).get("current_revision_id"),
                expected_updated_at=payload.get("expected_updated_at") or (proposal.get("before") or {}).get("updated_at"),
                expected_content_fingerprint=payload.get("expected_content_fingerprint"),
                content=content,
                content_supplied=content_supplied,
                author="author via Agent",
                operation_id=f"story-review:{proposal['id']}",
                **changes,
            )
            return {"chapter": updated}
        elif kind == "semantic_refactor":
            if not isinstance(payload, Mapping) or self.notes_root is None:
                raise ReviewError("semantic refactor requires a project document root")
            adapter = ChapterDocumentAdapter(self.notes_root, self.store)
            try:
                return apply_refactor(
                    self.store,
                    adapter,
                    str(payload.get("chapter_id") or ""),
                    entity_id=str(payload.get("entity_id") or ""),
                    replacement=str(payload.get("replacement") or ""),
                    expected_revision_id=payload.get("expected_revision_id"),
                    expected_input_fingerprint=str(payload.get("expected_input_fingerprint") or ""),
                )
            except (SemanticError, StoryStateError, ValueError) as exc:
                raise ReviewError(str(exc)) from exc
        elif kind == "fact":
            return commit_record_change(
                self.store, self.notes_root, proposal, operation_id=proposal.get("operation_id")
            )
        elif kind in {"relationship", "relation"}:
            return commit_record_change(
                self.store, self.notes_root, proposal, operation_id=proposal.get("operation_id")
            )
        # draft/direction/outline/review proposals are intentionally staged
        # records. Only explicit canonical fact/relationship proposals mutate
        # Story state at the commit gate.
        return {}

    def _commit_story_changeset_document_batch(
        self,
        proposal_id: str,
        *,
        message: str,
        author: str,
        review_idempotency: Mapping[str, str] | None = None,
        agent_operation_id: str | None = None,
        agent_operation_args_hash: str | None = None,
    ) -> dict[str, Any]:
        """Adopt one aggregate proposal and recover its linked Markdown documents."""

        if self.notes_root is None:
            raise ReviewError("sync_pending: project document root is unavailable")
        from .story_engine_apply import prepare_story_engine_documents
        from .story_engine_recovery import StoryEngineDocumentCoordinator
        from .story_material_operations import operation_hash

        proposal = self.store.get_proposal(str(proposal_id))
        if proposal is None or str(proposal.get("kind") or "").lower() != "story_changeset":
            raise ReviewError(f"proposal_stale: {proposal_id}")
        payload = proposal.get("payload")
        if not isinstance(payload, Mapping):
            raise ReviewError("story changeset proposal payload must be an object")
        commit_message = str(message or proposal.get("commit_message") or "Agent 已确认的故事变更")
        business_hash = operation_hash(
            {
                "proposal_id": str(proposal_id),
                "payload": payload,
                "message": commit_message,
                "author": str(author),
            }
        )
        batch_id = f"story_engine_documents:{proposal_id}"
        coordinator = StoryEngineDocumentCoordinator(self.store, self.notes_root)
        existing = coordinator.journal.get_story_engine_batch(batch_id)
        if existing is not None:
            manifest = existing.get("manifest")
            recorded_business_hash = (
                str(manifest.get("caller_args_hash") or "") if isinstance(manifest, Mapping) else ""
            )
            if recorded_business_hash and recorded_business_hash != business_hash:
                raise ReviewError("operation_id_conflict")
            if existing["status"] in {"db_committed", "applied", "outcome_unknown"}:
                recovered = coordinator.reconcile(batch_id)
                database_result = recovered.get("database_result")
                if not isinstance(database_result, Mapping) or not database_result.get("commit"):
                    raise ReviewError("outcome_unknown: document journal has no committed Story result")
                return {
                    **dict(database_result),
                    "document_sync": {
                        "operation_id": batch_id,
                        "sync_status": recovered["sync_status"],
                        "error_code": recovered.get("error_code", ""),
                    },
                    "replayed": True,
                }
            if existing["status"] == "running":
                recovered = coordinator.reconcile(batch_id)
                if recovered["sync_status"] != "not_committed":
                    raise ReviewError("outcome_unknown: unfinished document batch requires reconciliation")
                proposal = self.store.get_proposal(str(proposal_id)) or proposal
                existing = coordinator.journal.get_story_engine_batch(batch_id) or existing
            if existing["status"] == "failed" and proposal.get("status") == "committed":
                changed = coordinator.journal.update_story_engine_batch(
                    batch_id,
                    args_hash=str(existing["args_hash"]),
                    expected_statuses=("failed",),
                    status="outcome_unknown",
                    manifest=existing.get("manifest") or {},
                    error_code="proposal_committed_without_document_receipt",
                )
                if changed is None:
                    latest = coordinator.journal.get_story_engine_batch(batch_id)
                    if latest is None or latest.get("status") != "outcome_unknown":
                        raise ReviewError("outcome_unknown: proposal and document batch state disagree")
                raise ReviewError("outcome_unknown: proposal committed without its document receipt")

        document_sync_required = False

        def apply_database() -> Mapping[str, Any]:
            current = self.store.get_proposal(str(proposal_id))
            if current is None:
                raise ReviewError(f"proposal_stale: {proposal_id}")
            operation_id, receipt = self._begin_story_changeset_receipt(
                current, message=commit_message, author=author
            )
            if receipt.get("kind") == "replayed":
                if current.get("status") != "committed":
                    raise ReviewError("outcome_unknown: changeset receipt and proposal status disagree")
                receipt_result = receipt.get("result") if isinstance(receipt.get("result"), Mapping) else {}
                commit_id = str(receipt_result.get("commit_id") or "")
                commit = self.store.get_commit(commit_id) if commit_id else None
                if commit is None:
                    raise ReviewError("outcome_unknown: changeset receipt commit is missing")
                stored_applied = receipt_result.get("applied")
                applied = dict(stored_applied) if isinstance(stored_applied, Mapping) else {}
                return {
                    "proposal": self.store.get_proposal(current["id"]) or current,
                    "commit": commit,
                    "applied": applied,
                    "replayed": True,
                }
            if receipt.get("kind") == "in_flight":
                raise ReviewError("outcome_unknown: changeset adoption receipt requires reconciliation")
            if current.get("status") not in {"pending", "accepted"}:
                raise ReviewError(f"proposal_stale: {proposal_id}")
            self._preflight_proposals([current], allow_file_backed=True)
            applied = self._apply_proposal(current, allow_file_backed=True)
            self.store.set_proposal_status(current["id"], "committed")
            commit = self.store.create_commit(message=commit_message, author=author)
            self._finish_story_changeset_receipt(
                operation_id=operation_id,
                commit=commit,
                proposal=current,
                applied=applied,
                agent_operation_id=agent_operation_id,
                agent_operation_args_hash=agent_operation_args_hash,
                document_sync_required=document_sync_required,
            )
            if review_idempotency is not None:
                with self.store._connect() as connection:
                    connection.execute(
                        "INSERT INTO story_review_idempotency "
                        "(project_id, idempotency_key, payload_sha256, commit_id, created_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (
                            self.store.project_id,
                            str(review_idempotency["idempotency_key"]),
                            str(review_idempotency["payload_sha256"]),
                            str(commit["id"]),
                            _now(),
                        ),
                    )
            return {
                "proposal": self.store.get_proposal(current["id"]) or current,
                "commit": commit,
                "applied": applied,
                "replayed": False,
                "agent_operation_id": str(agent_operation_id or ""),
                "agent_operation_args_hash": str(agent_operation_args_hash or ""),
                "document_sync_required": document_sync_required,
            }

        if proposal.get("status") == "committed" and existing is None:
            with self.store.transaction(immediate=True):
                database_result = dict(apply_database())
            return {
                **database_result,
                "document_sync": {
                    "operation_id": None,
                    "sync_status": "not_required",
                    "error_code": "",
                },
            }

        self._preflight_proposals([proposal], allow_file_backed=True)
        prepared = prepare_story_engine_documents(
            self.store, payload, notes_root=self.notes_root
        )
        if not prepared["files"]:
            with self.store.transaction(immediate=True):
                database_result = dict(apply_database())
            return {
                **database_result,
                "document_sync": {
                    "operation_id": None,
                    "sync_status": "not_required",
                    "error_code": "",
                },
            }

        document_sync_required = True
        coordinated = coordinator.commit(
            batch_id,
            args_hash=business_hash,
            files=prepared["files"],
            affected_records=prepared["affected_records"],
            database_apply=apply_database,
            agent_operation_id=agent_operation_id,
            agent_operation_args_hash=agent_operation_args_hash,
        )
        database_result = coordinated.get("database_result")
        if not isinstance(database_result, Mapping) or not database_result.get("commit"):
            raise ReviewError("outcome_unknown: aggregate Story Commit result is missing")
        return {
            **dict(database_result),
            "document_sync": {
                "operation_id": batch_id,
                "sync_status": coordinated["sync_status"],
                "error_code": coordinated.get("error_code", ""),
            },
            "replayed": bool(database_result.get("replayed") or coordinated.get("replayed")),
        }

    def commit_agent_proposal(
        self,
        *,
        proposal_id: str,
        message: str,
        author: str = "agent-authorized",
        agent_operation_id: str | None = None,
        agent_operation_args_hash: str | None = None,
    ) -> dict[str, Any]:
        """Apply one proposal after the Agent's author approval boundary.

        Tool approval is the author decision for bounded Agent actions. This
        path deliberately skips the Story Control audit gate, but still uses
        the same proposal validation/application code and records a normal
        Story Commit. The review UI is therefore not a second approval step
        for an already approved tool call.
        """
        snapshots: dict[Path, str | None] = {}
        proposal: Mapping[str, Any] | None = None
        applied: dict[str, Any] = {}
        commit: dict[str, Any] | None = None
        replayed = False
        proposal_hint = self.store.get_proposal(str(proposal_id))
        is_story_changeset = str((proposal_hint or {}).get("kind") or "").lower() == "story_changeset"
        if is_story_changeset and self.notes_root is not None:
            return self._commit_story_changeset_document_batch(
                str(proposal_id),
                message=message,
                author=author,
                agent_operation_id=agent_operation_id,
                agent_operation_args_hash=agent_operation_args_hash,
            )
        try:
            with self.store.transaction(immediate=is_story_changeset):
                proposal = self.store.get_proposal(str(proposal_id))
                if proposal is None:
                    raise ReviewError(f"proposal_stale: {proposal_id}")
                receipt_operation_id: str | None = None
                if is_story_changeset:
                    commit_message = str(message or proposal.get("commit_message") or "Agent 已确认的故事变更")
                    operation_id, receipt = self._begin_story_changeset_receipt(
                        proposal, message=commit_message, author=author
                    )
                    receipt_operation_id = operation_id
                    if receipt.get("kind") == "replayed":
                        if proposal.get("status") != "committed":
                            raise ReviewError("outcome_unknown: changeset receipt and proposal status disagree")
                        receipt_result = receipt.get("result") if isinstance(receipt.get("result"), Mapping) else {}
                        commit_id = str(receipt_result.get("commit_id") or "")
                        commit = self.store.get_commit(commit_id) if commit_id else None
                        if commit is None:
                            raise ReviewError("outcome_unknown: changeset receipt commit is missing")
                        stored_applied = receipt_result.get("applied")
                        applied = dict(stored_applied) if isinstance(stored_applied, Mapping) else {}
                        replayed = True
                    elif receipt.get("kind") == "in_flight":
                        raise ReviewError("outcome_unknown: changeset adoption receipt requires reconciliation")

                if not replayed:
                    if proposal.get("status") not in {"pending", "accepted"}:
                        raise ReviewError(f"proposal_stale: {proposal_id}")
                    snapshots = self._chapter_note_snapshots([proposal])
                    self._preflight_proposals([proposal])
                    applied = self._apply_proposal(proposal)
                    self.store.set_proposal_status(proposal["id"], "committed")
                    commit = self.store.create_commit(
                        message=str(message or proposal.get("commit_message") or "Agent 已确认的故事变更"),
                        author=author,
                    )
                    if receipt_operation_id is not None:
                        self._finish_story_changeset_receipt(
                            operation_id=receipt_operation_id,
                            commit=commit,
                            proposal=proposal,
                            applied=applied,
                            agent_operation_id=agent_operation_id,
                            agent_operation_args_hash=agent_operation_args_hash,
                            document_sync_required=False,
                        )
        except BaseException:
            self._restore_chapter_notes(snapshots, applied)
            raise
        if proposal is None or commit is None:
            raise ReviewError("approved proposal did not produce a commit")
        return {
            "proposal": self.store.get_proposal(proposal["id"]) or proposal,
            "commit": commit,
            "applied": applied,
            "replayed": replayed,
        }

    def _begin_story_changeset_receipt(
        self,
        proposal: Mapping[str, Any],
        *,
        message: str,
        author: str,
    ) -> tuple[str, dict[str, Any]]:
        """Start the story-owned operation receipt inside the canon transaction."""
        from .story_material_operations import begin_operation, operation_hash

        proposal_id = str(proposal.get("id") or "")
        operation_id = f"story_changeset:{proposal_id}"
        payload_hash = operation_hash(
            {
                "proposal_id": proposal_id,
                "payload": proposal.get("payload") or {},
                "message": str(message),
                "author": str(author),
            }
        )
        try:
            with self.store._connect() as connection:
                receipt = begin_operation(
                    self.store,
                    connection,
                    operation_id=operation_id,
                    kind="story_changeset",
                    payload_hash=payload_hash,
                )
        except StoryStateError as exc:
            if "operation_conflict" in str(exc):
                raise ReviewError("operation_id_conflict") from exc
            raise
        return operation_id, receipt

    def _finish_story_changeset_receipt(
        self,
        *,
        operation_id: str,
        commit: Mapping[str, Any],
        proposal: Mapping[str, Any],
        applied: Mapping[str, Any],
        agent_operation_id: str | None = None,
        agent_operation_args_hash: str | None = None,
        document_sync_required: bool = False,
    ) -> None:
        """Complete the business receipt in the same transaction as its commit."""
        from .story_material_operations import finish_operation

        with self.store._connect() as connection:
            finish_operation(
                self.store,
                connection,
                operation_id=operation_id,
                status="completed",
                result={
                    "proposal_id": str(proposal.get("id") or ""),
                    "commit_id": str(commit.get("id") or ""),
                    "applied": dict(applied),
                    "agent_operation_id": str(agent_operation_id or ""),
                    "agent_operation_args_hash": str(agent_operation_args_hash or ""),
                    "document_sync_required": bool(document_sync_required),
                },
            )

    def commit(
        self,
        *,
        audit_id: str,
        message: str,
        idempotency_key: str,
        selected_proposal_ids: Sequence[str] = (),
        author: str = "author",
    ) -> dict[str, Any]:
        message = str(message or "").strip()
        idempotency_key = str(idempotency_key or "").strip()
        if not message or not idempotency_key:
            raise ReviewError("message and idempotency_key are required")
        payload_hash = hashlib.sha256(
            _json({"audit_id": audit_id, "message": message, "selected": sorted(set(selected_proposal_ids))}).encode("utf-8")
        ).hexdigest()
        with self.store._connect() as connection:
            previous = connection.execute(
                "SELECT payload_sha256, commit_id FROM story_review_idempotency WHERE project_id = ? AND idempotency_key = ?",
                (self.store.project_id, idempotency_key),
            ).fetchone()
        if previous:
            if previous["payload_sha256"] != payload_hash:
                raise ReviewError("idempotency_conflict")
            commit = self.store.get_commit(previous["commit_id"])
            if commit is None:
                raise ReviewError("commit_not_found")
            selected = sorted(set(selected_proposal_ids))
            if self.notes_root is not None and len(selected) == 1:
                selected_proposal = self.store.get_proposal(selected[0])
                if str((selected_proposal or {}).get("kind") or "").lower() == "story_changeset":
                    recovered = self._commit_story_changeset_document_batch(
                        selected[0], message=message, author=author
                    )
                    return {
                        "commit": recovered["commit"],
                        "replayed": True,
                        "document_sync": recovered["document_sync"],
                    }
            return {"commit": commit, "replayed": True}

        audit = self.get_audit(audit_id)
        if audit is None:
            raise ReviewError("audit_not_found")
        if audit["status"] != "verified":
            raise ReviewError("audit_unverified")
        current_chapter = self.store.get_chapter(audit["chapter_id"])
        if current_chapter is None or current_chapter["current_revision_id"] != audit["chapter_revision_id"]:
            raise ReviewError("audit_stale")
        current_context = self._context(audit["chapter_id"], audit["chapter_revision_id"])
        if current_context["fingerprint"] != audit["input_fingerprint"]:
            raise ReviewError("audit_stale")

        findings = self.list_findings(audit_id=audit_id, status="active")
        with self.store._connect() as connection:
            waived = {
                row["finding_id"]
                for row in connection.execute(
                    "SELECT finding_id FROM story_waivers WHERE project_id = ? AND audit_id = ? AND input_fingerprint = ?",
                    (self.store.project_id, audit_id, audit["input_fingerprint"]),
                ).fetchall()
            }
        blocked = [
            finding
            for finding in findings
            if finding["severity"] == "error"
            and finding["id"] not in waived
            and not str(finding.get("rule_id") or "").startswith("plugin.")
        ]
        if blocked:
            raise ReviewError(f"audit_blocked: {blocked[0]['id']}")
        proposals = self._proposal_rows(selected_proposal_ids, audit["chapter_revision_id"])
        if (
            self.notes_root is not None
            and len(proposals) == 1
            and str(proposals[0].get("kind") or "").lower() == "story_changeset"
        ):
            result = self._commit_story_changeset_document_batch(
                str(proposals[0]["id"]),
                message=message,
                author=author,
                review_idempotency={
                    "idempotency_key": idempotency_key,
                    "payload_sha256": payload_hash,
                },
            )
            return {
                "commit": result["commit"],
                "replayed": bool(result.get("replayed")),
                "document_sync": result["document_sync"],
            }
        snapshots = self._chapter_note_snapshots(proposals)
        commit: dict[str, Any] | None = None
        applied_rows: list[dict[str, Any]] = []
        changeset_receipts: dict[int, str] = {}
        try:
            with self.store.transaction(immediate=any(
                str(proposal.get("kind") or "").lower() == "story_changeset"
                for proposal in proposals
            )):
                self._preflight_proposals(proposals)
                for index, proposal in enumerate(proposals):
                    if str(proposal.get("kind") or "").lower() != "story_changeset":
                        continue
                    operation_id, receipt = self._begin_story_changeset_receipt(
                        proposal, message=message, author=author
                    )
                    if receipt.get("kind") != "started":
                        raise ReviewError("outcome_unknown: changeset receipt requires reconciliation")
                    changeset_receipts[index] = operation_id
                for proposal in proposals:
                    applied_rows.append(self._apply_proposal(proposal))
                for proposal in proposals:
                    self.store.set_proposal_status(proposal["id"], "committed")
                commit = self.store.create_commit(message=message, author=author)
                for index, operation_id in changeset_receipts.items():
                    self._finish_story_changeset_receipt(
                        operation_id=operation_id,
                        commit=commit,
                        proposal=proposals[index],
                        applied=applied_rows[index],
                    )
                with self.store._connect() as connection:
                    connection.execute(
                        """
                        INSERT INTO story_review_idempotency
                        (project_id, idempotency_key, payload_sha256, commit_id, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (self.store.project_id, idempotency_key, payload_hash, commit["id"], _now()),
                    )
        except BaseException:
            self._restore_chapter_notes(snapshots, applied_rows)
            raise
        if commit is None:
            raise ReviewError("review commit did not produce a Story Commit")
        return {"commit": self.store.get_commit(commit["id"]) or commit, "replayed": False}
