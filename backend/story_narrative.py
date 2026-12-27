"""Author-controlled narrative director state and delivery artifacts.

The existing durable job queue is intentionally generic.  This module adds
the story-specific state around it: a deterministic, reviewable card set,
revision-bound narrative runs, staged draft candidates, and a small delivery
boundary.  Nothing in this module changes a chapter until the author applies
an explicitly staged candidate.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import escape as html_escape
import hashlib
import json
from pathlib import Path, PurePosixPath
import random
import re
import io
import uuid
import zipfile
from typing import Any, Iterable, Mapping

from .ai import get_model_settings_snapshot, story_task_output_protocol
from .delivery_paths import (
    DELIVERY_EXTENSIONS,
    delivery_root,
    relative_delivery_path,
    resolve_delivery_path,
)
from .document_service import DocumentService
from .execution_admission import execution_admission_lock
from .story_jobs import DurableJobService, JobError
from .story_documents import content_fingerprint
from .story_knowledge import story_record_document_path, sync_story_record
from .story_review import CHAPTER_GOAL_REPORT_BYTES, ReviewError, ReviewService
from .story_workflow_sources import WorkflowSourceError
from .story_state import StoryStateError


CARD_TYPES = ("event", "conflict", "reveal", "cost", "image")
CARD_SET_STATUSES = {"ready", "selected", "discarded", "stale"}
CARD_STATUSES = {"active", "selected", "replaced", "discarded"}

# The card payload owns its presentation contract so clients can render a
# card set without baking the available fields or author actions into a
# particular surface.  The action ids are intentionally stable API ids; the
# client still decides whether it has a handler for an action before showing
# it.
NARRATIVE_CARD_SCHEMA = {
    "version": 1,
    "kind": "narrative_card",
    "layout": {
        "mode": "responsive-actions",
        "min_action_width": "5rem",
    },
    "fields": [
        {"id": "title", "role": "title", "source": "title"},
        {
            "id": "type",
            "role": "meta",
            "source": "type",
            "translation_prefix": "story.card_type_",
        },
        {"id": "premise", "role": "body", "source": "premise"},
    ],
    "actions": [
        {
            "id": "select_card",
            "label_key": "story.select_card",
            "selected_label_key": "story.card_selected",
            "variant": "outline",
        },
        {
            "id": "lock_card",
            "label_key": "story.lock_card",
            "locked_label_key": "story.unlock_card",
            "variant": "outline",
        },
        {
            "id": "replace_card",
            "label_key": "story.replace_card",
            "variant": "secondary",
            "disabled_when": ["locked"],
        },
    ],
}
SETTING_CANDIDATE_KINDS = {"entity", "relationship", "fact", "thread"}
SETTING_CANDIDATE_STATUSES = {"staged", "applied", "rejected", "stale", "outcome_unknown"}
NARRATIVE_KINDS = {"setting", "direction", "outline", "draft", "review"}
NARRATIVE_STATUSES = {"queued", "running", "succeeded", "failed", "canceled", "outcome_unknown", "stale"}
DRAFT_STATUSES = {"staged", "applied", "rejected", "stale"}
#: 交付格式（2026-11-24 创作者缺失功能 1）。`epub` / `docx` 是二进制 ZIP，
#: 所以 `create_delivery` 的落盘要按格式分文本/字节两条路。
#: 后缀表不在这里 —— 它在 `delivery_paths.DELIVERY_EXTENSIONS`，只有那一份。
DELIVERY_FORMATS = set(DELIVERY_EXTENSIONS)
BINARY_DELIVERY_FORMATS = {"epub", "docx"}
MAX_DRAFT_CANDIDATE_REVIEW_BYTES = 512 * 1024


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _parse(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


PROSE_SKILL_NAME = "humanized-chinese-prose"
PROSE_SKILL_REFERENCES = ("references/anti-ai-patterns-zh.md",)
DRAFT_PROSE_GUIDANCE_INSTRUCTION = (
    "Use the built-in Chinese prose skill and the reference below together while writing this "
    "chapter, from the first sentence rather than as a later cleanup. They are reference guidance "
    "only: the author_instruction, confirmed story facts, POV limits, output protocol, and active "
    "authorization mode still decide what you may write. Do not claim to have applied guidance "
    "that is absent."
)


def _draft_prose_guidance() -> dict[str, Any] | None:
    """Read the bundled prose skill for non-Agent draft runs.

    Narrative worker prompts do not pass through the Agent harness, and a direct
    worker call has no ``view_skill`` tool. Load only the application's built-in
    Skill here: a project Skill is not within this prompt's author-selected
    scope and must never be pulled in implicitly.
    """

    from .agent_skills import SkillError, SkillRuntime
    from .resource_paths import resource_root

    skills_root = resource_root() / "skills"
    try:
        runtime = SkillRuntime(skills_root, skill_roots=[], builtin_roots=[skills_root])
        main = runtime.view_skill(PROSE_SKILL_NAME)
        references: list[dict[str, str]] = []
        for path in PROSE_SKILL_REFERENCES:
            try:
                viewed = runtime.view_skill(PROSE_SKILL_NAME, path)
            except (SkillError, OSError, ValueError):
                continue
            content = str(viewed.get("content") or "")
            if content:
                references.append(
                    {
                        "path": path,
                        "fingerprint": str(viewed.get("fingerprint") or ""),
                        "content": content,
                    }
                )
    except (SkillError, OSError, ValueError):
        return None
    content = str(main.get("content") or "")
    if not content:
        return None
    return {
        "instruction": DRAFT_PROSE_GUIDANCE_INSTRUCTION,
        "skill": {
            "name": PROSE_SKILL_NAME,
            "fingerprint": str(main.get("fingerprint") or ""),
            "content": content,
        },
        "references": references,
    }


def _review_report_fingerprint(run: Mapping[str, Any], output: Mapping[str, Any]) -> str:
    raw_goal_report = output.get("goal_report")
    goal_report = (
        {key: value for key, value in raw_goal_report.items() if key != "freshness"}
        if isinstance(raw_goal_report, Mapping)
        else None
    )
    findings = output.get("findings") if isinstance(output.get("findings"), list) else []
    return _fingerprint(
        {
            "run_id": str(run.get("id") or ""),
            "input_fingerprint": str(run.get("input_fingerprint") or ""),
            "goal_report": goal_report,
            "findings": findings,
        }
    )


class NarrativeError(StoryStateError):
    """Raised when a narrative workflow crosses an author or revision gate."""

    def __init__(self, message: str, code: str | None = None) -> None:
        self.code = code or self._code_for(message)
        super().__init__(message)

    @staticmethod
    def _code_for(message: str) -> str:
        text = str(message).lower()
        # P0-2：交付产物的两种"不在"各有自己的码。新代码一律显式给码，
        # 这两条只是老调用点没给码时的兜底。
        if "delivery artifact" in text and "unavailable" in text:
            return "delivery_file_missing"
        if "delivery artifact" in text and "not found" in text:
            return "delivery_artifact_not_found"
        if "selected card is invalid" in text or "selected_card_id requires" in text:
            return "narrative_card_invalid"
        if "card" in text and "must be selected" in text:
            return "narrative_card_required"
        if "delivery" in text and "blocked" in text:
            return "delivery_blocked"
        if "setting candidate" in text and "not found" in text:
            return "artifact_not_found"
        if "setting candidate" in text and "stale" in text:
            return "setting_candidate_stale"
        if "stale" in text:
            return "card_stale" if "card set" in text else "stale_result"
        if "locked" in text:
            return "card_locked"
        if "card set" in text and "not found" in text:
            return "artifact_not_found"
        if "chapter" in text and "not found" in text:
            return "chapter_not_found"
        if "provider" in text:
            return "provider_unavailable"
        return "invalid_payload"


class NarrativeStore:
    """Project-scoped storage for the narrative director and final delivery."""

    def __init__(self, store: Any, *, notes_root: str | Path | None = None) -> None:
        self.store = store
        self.notes_root = Path(notes_root or store.vault_root).expanduser().resolve()

    @staticmethod
    def _decode_card(row: Any) -> dict[str, Any]:
        item = dict(row)
        for field in ("beats", "entity_impacts", "thread_impacts", "continuity_risks"):
            item[field] = _parse(item.pop(f"{field}_json"), [])
        item["locked"] = bool(item["locked"])
        return item

    @staticmethod
    def _decode_card_set(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["context_manifest"] = _parse(item.get("context_manifest_json"), {})
        return item

    @staticmethod
    def _card_schema() -> dict[str, Any]:
        # Return a detached payload so an API consumer cannot mutate the
        # module-level contract for later responses in this process.
        return json.loads(_json(NARRATIVE_CARD_SCHEMA))

    @staticmethod
    def _decode_run(row: Any) -> dict[str, Any]:
        item = dict(row)
        for field in ("input", "context_manifest", "result", "error"):
            item[field] = _parse(item.pop(f"{field}_json"), None if field in {"result", "error"} else {})
        return item

    @staticmethod
    def _decode_candidate(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["risks"] = _parse(item.pop("risks_json"), [])
        return item

    def _run_context_freshness(
        self,
        run_id: str,
        current_fingerprints: dict[str, dict[str, str]] | None = None,
        run_row: Any | None = None,
    ) -> dict[str, str]:
        cache = current_fingerprints if current_fingerprints is not None else {}
        if run_id in cache:
            return dict(cache[run_id])
        if run_row is None:
            with self.store._connect() as connection:
                run_row = connection.execute(
                    """
                    SELECT context_manifest_json, context_fingerprint
                    FROM narrative_runs WHERE id = ? AND project_id = ?
                    """,
                    (run_id, self.store.project_id),
                ).fetchone()
        if run_row is None:
            result = {"state": "stale", "reason": "narrative_run_missing"}
            cache[run_id] = result
            return dict(result)
        manifest = _parse(run_row["context_manifest_json"], {})
        if not isinstance(manifest, Mapping):
            result = {"state": "unverifiable", "reason": "context_manifest_invalid"}
            cache[run_id] = result
            return dict(result)
        if not manifest:
            # Direct legacy runs with no context bundle had no project sources
            # to invalidate; their chapter bindings are checked separately.
            result = {"state": "fresh", "reason": ""}
            cache[run_id] = result
            return dict(result)
        options = manifest.get("context_options")
        if not isinstance(options, Mapping):
            result = {"state": "unverifiable", "reason": "context_options_missing"}
            cache[run_id] = result
            return dict(result)
        try:
            from .context_builder import build_context

            current = build_context(self.notes_root, self.store, **dict(options))
        except (StoryStateError, OSError, UnicodeError, ValueError, TypeError, KeyError):
            result = {"state": "unverifiable", "reason": "source_context_unavailable"}
            cache[run_id] = result
            return dict(result)
        if str(current.get("fingerprint") or "") != str(run_row["context_fingerprint"] or ""):
            result = {"state": "stale", "reason": "source_context_changed"}
        else:
            result = {"state": "fresh", "reason": ""}
        cache[run_id] = result
        return dict(result)

    def _candidate_freshness(
        self,
        candidate: Mapping[str, Any],
        current_fingerprints: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, str]:
        if str(candidate.get("status") or "") == "stale":
            return {"state": "stale", "reason": "candidate_stale"}
        chapter_id = str(candidate.get("chapter_id") or "")
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            return {"state": "stale", "reason": "chapter_missing"}
        if str(chapter.get("current_revision_id") or "") != str(candidate.get("base_revision_id") or ""):
            return {"state": "stale", "reason": "chapter_revision_changed"}
        run_id = str(candidate.get("narrative_run_id") or "")
        with self.store._connect() as connection:
            run_row = connection.execute(
                "SELECT input_json, context_manifest_json, context_fingerprint FROM narrative_runs WHERE id = ? AND project_id = ?",
                (run_id, self.store.project_id),
            ).fetchone()
        if run_row is None:
            return {"state": "stale", "reason": "narrative_run_missing"}
        run_input = _parse(run_row["input_json"], {})
        if not isinstance(run_input, Mapping) or "chapter_title" not in run_input:
            return {"state": "unverifiable", "reason": "chapter_title_snapshot_missing"}
        if str(run_input.get("chapter_title") or "") != str(chapter.get("title") or ""):
            return {"state": "stale", "reason": "chapter_metadata_changed"}
        if "chapter_contract" not in run_input:
            return {"state": "unverifiable", "reason": "chapter_contract_snapshot_missing"}
        if _json(run_input.get("chapter_contract") or {}) != _json(chapter.get("contract") or {}):
            return {"state": "stale", "reason": "chapter_contract_changed"}
        expected_content_fingerprint = str(chapter.get("content_hash") or "")
        if not expected_content_fingerprint:
            return {"state": "unverifiable", "reason": "chapter_content_fingerprint_missing"}
        content = self._chapter_content(chapter)
        if content is None:
            return {"state": "stale", "reason": "chapter_content_unavailable"}
        if content_fingerprint(content) != expected_content_fingerprint:
            return {"state": "stale", "reason": "chapter_content_changed"}
        return self._run_context_freshness(run_id, current_fingerprints, run_row)

    @staticmethod
    def _decode_setting_candidate(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["payload"] = _parse(item.pop("payload_json"), {})
        item["risks"] = _parse(item.pop("risks_json"), [])
        return item

    @staticmethod
    def _decode_delivery(row: Any) -> dict[str, Any]:
        item = dict(row)
        item["chapter_order"] = _parse(item.pop("chapter_order_json"), [])
        item["included_chapter_ids"] = _parse(item.pop("included_chapter_ids_json"), [])
        item["metadata"] = _parse(item.pop("metadata_json"), {})
        item["preflight"] = _parse(item.pop("preflight_json"), {})
        item["manifest"] = _parse(item.pop("manifest_json"), {})
        return item

    def _chapter(self, chapter_id: str) -> dict[str, Any]:
        chapter = self.store.get_chapter(str(chapter_id or ""))
        if chapter is None:
            raise NarrativeError("chapter not found")
        return chapter

    def _card_set_row(self, card_set_id: str) -> Any:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM card_sets WHERE id = ? AND project_id = ?",
                (card_set_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise NarrativeError("card set not found in this project")
        return row

    def _assert_fresh(self, card_set: Mapping[str, Any]) -> dict[str, Any]:
        chapter = self._chapter(str(card_set["chapter_id"]))
        if chapter["current_revision_id"] != card_set["chapter_revision_id"]:
            with self.store._connect() as connection:
                connection.execute(
                    "UPDATE card_sets SET status = 'stale', updated_at = ? WHERE id = ? AND project_id = ?",
                    (_now(), card_set["id"], self.store.project_id),
                )
            raise NarrativeError("card set is stale for the current chapter revision")
        return chapter

    @staticmethod
    def _card_content(chapter: Mapping[str, Any], card_type: str, *, seed: int) -> dict[str, Any]:
        labels = {
            "event": ("事件推进", "让一个不可逆事件打破当前节奏"),
            "conflict": ("冲突升级", "把目标与阻力推到必须选择的位置"),
            "reveal": ("揭示真相", "让一个既有事实露出新的解释"),
            "cost": ("付出代价", "让行动带来具体且无法轻易撤回的代价"),
            "image": ("意象回响", "用一个可感知的意象折射人物内心变化"),
        }
        title, instruction = labels[card_type]
        chapter_title = str(chapter.get("title") or "本章")
        beats = {
            "event": ["平静被打断", "角色被迫回应", "留下新的行动方向"],
            "conflict": ["双方诉求显形", "压力逐步升级", "选择暂时无法解决"],
            "reveal": ["线索被重新看见", "旧判断出现裂缝", "真相只揭开一层"],
            "cost": ["行动获得短期收益", "关系或资源受损", "代价进入下一章"],
            "image": ["意象自然出现", "与场景动作互相映照", "情绪产生余波"],
        }[card_type]
        # The seed changes phrasing deterministically without changing the
        # contract, so a locked card remains stable across reloads.
        variants = {
            "event": ["一封迟到的信", "门外的脚步", "突然熄灭的灯"],
            "conflict": ["隐瞒被追问", "盟友提出条件", "时间开始倒计时"],
            "reveal": ["证词与物证不一致", "熟悉的名字出现在禁档", "记忆缺失了一小段"],
            "cost": ["承诺必须兑现", "安全路线被放弃", "重要物件被留下"],
            "image": ["潮水退去后的盐痕", "玻璃上未干的雨线", "火光里摇晃的影子"],
        }[card_type]
        variant = variants[seed % len(variants)]
        return {
            "type": card_type,
            "title": f"{title} · {chapter_title}",
            "premise": f"在{chapter_title}中，以“{variant}”让叙事发生可追踪的变化。",
            "instruction": instruction,
            "beats": beats,
            "entity_impacts": [],
            "thread_impacts": [],
            "continuity_risks": [],
        }

    def create_card_set(
        self,
        *,
        chapter_id: str | None,
        expected_revision_id: str | None = None,
        count: int = 3,
        seed: int | None = None,
        context_manifest: Mapping[str, Any] | None = None,
        card_contents: Iterable[Mapping[str, Any]] | None = None,
        story_commit_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        chapter = self._chapter(chapter_id)
        if expected_revision_id is not None and str(expected_revision_id) != chapter["current_revision_id"]:
            raise NarrativeError("card set request is stale for the current chapter revision", code="card_stale")
        if not isinstance(count, int) or not 1 <= count <= len(CARD_TYPES):
            raise NarrativeError(f"card count must be between 1 and {len(CARD_TYPES)}")
        manifest = dict(context_manifest or {})
        supplied_cards = [dict(item) for item in (card_contents or [])]
        if supplied_cards and len(supplied_cards) != count:
            raise NarrativeError("model card output count does not match the requested count", code="invalid_model_output")
        if seed is None:
            seed = int(hashlib.sha256(
                f"{self.store.project_id}:{chapter_id}:{chapter['current_revision_id']}".encode("utf-8")
            ).hexdigest()[:12], 16)
        seed = int(seed)
        rng = random.Random(seed)
        selected_types = [str(item.get("type") or "") for item in supplied_cards] if supplied_cards else rng.sample(list(CARD_TYPES), count)
        input_data = {
            "chapter_id": chapter_id,
            "chapter_revision_id": chapter["current_revision_id"],
            "contract": chapter.get("contract") or {},
            "context_manifest": manifest,
            "card_contents": supplied_cards,
            "seed": seed,
            "count": count,
            "story_commit_id": story_commit_id,
        }
        now = _now()
        card_set_id = f"cardset_{uuid.uuid4().hex}"
        context_fp = str(manifest.get("fingerprint") or _fingerprint(manifest))
        input_fp = _fingerprint(input_data)
        normalized_idempotency = str(idempotency_key or "").strip() or None
        if normalized_idempotency:
            with self.store._connect() as connection:
                previous = connection.execute(
                    "SELECT * FROM card_sets WHERE project_id = ? AND idempotency_key = ?",
                    (self.store.project_id, normalized_idempotency),
                ).fetchone()
            if previous is not None:
                if str(previous["input_fingerprint"] or "") != input_fp:
                    raise NarrativeError("card generation idempotency conflict", code="idempotency_conflict")
                return self.get_card_set(previous["id"])
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO card_sets
                (id, project_id, chapter_id, chapter_revision_id, contract_revision_id,
                 story_commit_id, context_fingerprint, input_fingerprint, idempotency_key, context_manifest_json, seed, count,
                 status, selected_card_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', NULL, ?, ?)
                """,
                (
                    card_set_id,
                    self.store.project_id,
                    chapter_id,
                    chapter["current_revision_id"],
                    str((chapter.get("contract") or {}).get("revision_id") or chapter["current_revision_id"]),
                    story_commit_id,
                    context_fp,
                    input_fp,
                    normalized_idempotency,
                    _json(manifest),
                    seed,
                    count,
                    now,
                    now,
                ),
            )
            for position, card_type in enumerate(selected_types, start=1):
                card_id = f"card_{uuid.uuid4().hex}"
                content = supplied_cards[position - 1] if supplied_cards else self._card_content(chapter, card_type, seed=seed + position)
                connection.execute(
                    """
                    INSERT INTO story_cards
                    (id, project_id, card_set_id, type, title, premise, instruction,
                     beats_json, entity_impacts_json, thread_impacts_json,
                     continuity_risks_json, position, locked, author_notes, status,
                     created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', 'active', ?, ?)
                    """,
                    (
                        card_id,
                        self.store.project_id,
                        card_set_id,
                        content["type"],
                        content["title"],
                        content["premise"],
                        content["instruction"],
                        _json(content["beats"]),
                        _json(content["entity_impacts"]),
                        _json(content["thread_impacts"]),
                        _json(content["continuity_risks"]),
                        position,
                        now,
                        now,
                    ),
                )
        return self.get_card_set(card_set_id)

    def get_card_set(self, card_set_id: str) -> dict[str, Any]:
        row = self._card_set_row(card_set_id)
        with self.store._connect() as connection:
            cards = connection.execute(
                "SELECT * FROM story_cards WHERE card_set_id = ? AND project_id = ? ORDER BY position, created_at, id",
                (card_set_id, self.store.project_id),
            ).fetchall()
        return {
            "card_set": self._decode_card_set(row),
            "cards": [self._decode_card(card) for card in cards],
            "card_schema": self._card_schema(),
        }

    def list_card_sets(self, *, chapter_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise NarrativeError("limit must be between 1 and 200")
        query = "SELECT * FROM card_sets WHERE project_id = ?"
        params: list[Any] = [self.store.project_id]
        if chapter_id:
            query += " AND chapter_id = ?"
            params.append(chapter_id)
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(limit)
        with self.store._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self.get_card_set(row["id"]) for row in rows]

    def get_card(self, card_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_cards WHERE id = ? AND project_id = ?",
                (card_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise NarrativeError("card not found")
        return self._decode_card(row)

    def update_card(
        self,
        card_set_id: str,
        card_id: str,
        *,
        locked: bool | None = None,
        author_notes: str | None = None,
    ) -> dict[str, Any]:
        card_set = self._card_set_row(card_set_id)
        self._assert_fresh(card_set)
        card = self.get_card(card_id)
        if card["card_set_id"] != card_set_id:
            raise NarrativeError("card does not belong to this card set")
        if card["status"] != "active":
            raise NarrativeError("only active cards can be edited")
        if locked is None and author_notes is None:
            return card
        values: list[Any] = []
        assignments: list[str] = []
        if locked is not None:
            assignments.append("locked = ?")
            values.append(1 if bool(locked) else 0)
        if author_notes is not None:
            assignments.append("author_notes = ?")
            values.append(str(author_notes).strip())
        assignments.append("updated_at = ?")
        values.extend([_now(), card_id, self.store.project_id, card_set_id])
        with self.store._connect() as connection:
            connection.execute(
                f"UPDATE story_cards SET {', '.join(assignments)} WHERE id = ? AND project_id = ? AND card_set_id = ?",
                values,
            )
        return self.get_card(card_id)

    def replace_card(self, card_set_id: str, card_id: str, *, seed: int | None = None) -> dict[str, Any]:
        card_set = self._card_set_row(card_set_id)
        chapter = self._assert_fresh(card_set)
        card = self.get_card(card_id)
        if card["card_set_id"] != card_set_id:
            raise NarrativeError("card does not belong to this card set")
        if card["status"] != "active":
            raise NarrativeError("only active cards can be replaced")
        if card["locked"]:
            raise NarrativeError("locked cards cannot be replaced")
        if seed is None:
            seed = int(hashlib.sha256(f"{card_set_id}:{card_id}".encode("utf-8")).hexdigest()[:12], 16)
        content = self._card_content(chapter, card["type"], seed=int(seed))
        now = _now()
        replacement_id = f"card_{uuid.uuid4().hex}"
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE story_cards SET status = 'replaced', updated_at = ? WHERE id = ? AND project_id = ?",
                (now, card_id, self.store.project_id),
            )
            connection.execute(
                """
                INSERT INTO story_cards
                (id, project_id, card_set_id, type, title, premise, instruction,
                 beats_json, entity_impacts_json, thread_impacts_json,
                 continuity_risks_json, position, locked, author_notes, status,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', 'active', ?, ?)
                """,
                (
                    replacement_id,
                    self.store.project_id,
                    card_set_id,
                    content["type"],
                    content["title"],
                    content["premise"],
                    content["instruction"],
                    _json(content["beats"]),
                    _json(content["entity_impacts"]),
                    _json(content["thread_impacts"]),
                    _json(content["continuity_risks"]),
                    card["position"],
                    now,
                    now,
                ),
            )
        return self.get_card(replacement_id)

    def select_card(self, card_set_id: str, card_id: str) -> dict[str, Any]:
        card_set = self._card_set_row(card_set_id)
        self._assert_fresh(card_set)
        card = self.get_card(card_id)
        if card["card_set_id"] != card_set_id:
            raise NarrativeError("card does not belong to this card set")
        if card["status"] not in {"active", "selected"}:
            raise NarrativeError("card is no longer selectable")
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE story_cards SET status = 'active', updated_at = ? WHERE card_set_id = ? AND project_id = ? AND status = 'selected'",
                (now, card_set_id, self.store.project_id),
            )
            connection.execute(
                "UPDATE story_cards SET status = 'selected', updated_at = ? WHERE id = ? AND project_id = ?",
                (now, card_id, self.store.project_id),
            )
            connection.execute(
                "UPDATE card_sets SET status = 'selected', selected_card_id = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (card_id, now, card_set_id, self.store.project_id),
            )
        return self.get_card_set(card_set_id)

    def discard_card_set(self, card_set_id: str) -> dict[str, Any]:
        card_set = self._card_set_row(card_set_id)
        self._assert_fresh(card_set)
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE card_sets SET status = 'discarded', updated_at = ? WHERE id = ? AND project_id = ?",
                (now, card_set_id, self.store.project_id),
            )
            connection.execute(
                "UPDATE story_cards SET status = 'discarded', updated_at = ? WHERE card_set_id = ? AND project_id = ? AND status IN ('active', 'selected')",
                (now, card_set_id, self.store.project_id),
            )
        return self.get_card_set(card_set_id)

    def _card_for_run(self, card_set_id: str | None, selected_card_id: str | None) -> tuple[Any, dict[str, Any] | None]:
        if not card_set_id:
            if selected_card_id:
                raise NarrativeError("selected_card_id requires card_set_id")
            return None, None
        card_set = self._card_set_row(card_set_id)
        self._assert_fresh(card_set)
        card_id = selected_card_id or card_set["selected_card_id"]
        if not card_id:
            return card_set, None
        try:
            card = self.get_card(card_id)
        except NarrativeError as exc:
            raise NarrativeError("selected card is invalid", code="narrative_card_invalid") from exc
        if card["card_set_id"] != card_set_id or card["status"] not in {"selected", "active"}:
            raise NarrativeError("selected card is invalid", code="narrative_card_invalid")
        return card_set, card

    def create_run(
        self,
        *,
        chapter_id: str,
        kind: str,
        card_set_id: str | None = None,
        selected_card_id: str | None = None,
        author_instruction: str = "",
        context_manifest: Mapping[str, Any] | None = None,
        story_commit_id: str | None = None,
        idempotency_key: str | None = None,
        max_tokens: int | None = None,
        workflow_source: Mapping[str, Any] | None = None,
        review_source_ref: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        kind = str(kind or "").strip().lower().removeprefix("story.")
        if kind not in NARRATIVE_KINDS:
            raise NarrativeError(f"unsupported narrative kind: {kind}")
        # 请求身份（**不含**当前章节/上下文状态）：同一把 key 只有同一条请求才允许 replay。
        request_fingerprint = _fingerprint(
            {
                "kind": kind,
                "chapter_id": str(chapter_id or ""),
                "card_set_id": card_set_id,
                "selected_card_id": selected_card_id,
                "author_instruction": str(author_instruction or "").strip(),
                "story_commit_id": story_commit_id,
                "max_tokens": max_tokens,
                "workflow_source": dict(workflow_source) if isinstance(workflow_source, Mapping) else None,
                "review_source": dict(review_source_ref) if isinstance(review_source_ref, Mapping) else None,
                "context_fingerprint": (
                    str(context_manifest.get("fingerprint") or "")
                    if isinstance(context_manifest, Mapping)
                    else ""
                ),
            }
        )
        explicit_key = str(idempotency_key or "").strip()
        if explicit_key:
            # 先按**原始 request 指纹** replay：源/章节后来变了，也不能拿变化后的来源另造一个 run。
            with self.store._connect() as connection:
                previous = connection.execute(
                    "SELECT id, input_json FROM narrative_runs WHERE project_id = ? AND idempotency_key = ?",
                    (self.store.project_id, explicit_key),
                ).fetchone()
            if previous is not None:
                previous_input = _parse(previous["input_json"], {})
                stored_request = (
                    previous_input.get("request_fingerprint")
                    if isinstance(previous_input, Mapping)
                    else None
                )
                if stored_request is not None:
                    if str(stored_request) != request_fingerprint:
                        raise NarrativeError(
                            "idempotency key was already used with a different request",
                            code="narrative_idempotency_conflict",
                        )
                    return self.get_run(str(previous["id"]))
        output_protocol = story_task_output_protocol(kind)
        model_settings = get_model_settings_snapshot(self.store)
        provider_settings_snapshot = {
            "provider": str(model_settings.get("provider") or "offline"),
            "base_url": str(model_settings.get("base_url") or ""),
            "model": str(model_settings.get("model") or ""),
            "reasoning_effort": str(model_settings.get("reasoning_effort") or "none"),
            "timeout_seconds": float(model_settings.get("timeout_seconds") or 30.0),
            "context_window": model_settings.get("context_window"),
            "max_output_tokens": model_settings.get("max_output_tokens"),
            "context_window_source": str(model_settings.get("context_window_source") or ""),
            "context_limits_persisted": bool(model_settings.get("context_limits_persisted")),
            "settings_updated_at": str(model_settings.get("settings_updated_at") or ""),
            "secret_source": str(model_settings.get("secret_storage") or "none"),
            "secret_version": int(model_settings.get("secret_version") or 0),
            "secret_fingerprint": str(model_settings.get("secret_fingerprint") or ""),
            "durable_context_window": model_settings.get("durable_context_window"),
            "durable_max_output_tokens": model_settings.get("durable_max_output_tokens"),
        }
        normalized_chapter_id = str(chapter_id or "")
        chapter = self._chapter(normalized_chapter_id) if normalized_chapter_id else None
        if kind != "setting" and chapter is None:
            raise NarrativeError("chapter is required for this narrative step")
        card_set, card = self._card_for_run(card_set_id, selected_card_id)
        if kind == "setting" and (card_set_id or selected_card_id):
            raise NarrativeError("setting generation does not accept chapter cards")
        chapter_goal_snapshot = None
        review_source_snapshot: dict[str, Any] | None = None
        if kind == "review":
            review_service = ReviewService(self.store, notes_root=self.notes_root)
            try:
                chapter_goal_snapshot = review_service.freeze_chapter_goal_snapshot(
                    normalized_chapter_id
                )
                review_service.current_chapter_goal_body(chapter_goal_snapshot)
                current_contract = chapter.get("contract") or {}
                if (
                    chapter_goal_snapshot["chapter_revision_id"]
                    != chapter["current_revision_id"]
                    or chapter_goal_snapshot["body_hash"] != str(chapter.get("content_hash") or "")
                    or chapter_goal_snapshot["goals"] != current_contract.get("goals", [])
                ):
                    raise ReviewError("chapter goals or source changed after the chapter was loaded")
                # B11：作者可以指定送审来源（当前只支持候选）。冻结它：送审正文取候选，
                # 章体只当 CAS 基准 —— 审候选不改正文。
                if review_source_ref:
                    review_source_snapshot = review_service.freeze_review_source(review_source_ref)
                    if str(review_source_snapshot.get("chapter_id") or "") != normalized_chapter_id:
                        raise ReviewError("review source belongs to another chapter")
            except ReviewError as exc:
                message = str(exc)
                code = (
                    "context_preview_stale"
                    if "chapter body" in message or "chapter_not_found" in message or "changed" in message
                    else "invalid_chapter_goals"
                )
                raise NarrativeError(message, code=code) from exc
        manifest = dict(context_manifest or {})
        context_options = manifest.get("context_options")
        if isinstance(context_options, Mapping):
            from .context_builder import build_context

            try:
                current_manifest = build_context(
                    str(self.notes_root), self.store, **dict(context_options)
                )
            except (StoryStateError, OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
                raise NarrativeError(
                    "context preview could not be revalidated; refresh the context before sending",
                    code="context_preview_stale",
                ) from exc
            if (
                str(current_manifest.get("fingerprint") or "") != str(manifest.get("fingerprint") or "")
                or str(current_manifest.get("model_input_fingerprint") or "")
                != str(manifest.get("model_input_fingerprint") or "")
                or str(current_manifest.get("model_input") or "") != str(manifest.get("model_input") or "")
            ):
                raise NarrativeError(
                    "context preview is stale; refresh the context before sending",
                    code="context_preview_stale",
                )
            manifest = current_manifest
        required_gaps = [
            gap
            for gap in manifest.get("coverage_gaps", [])
            if isinstance(gap, Mapping) and str(gap.get("kind") or "").startswith("required_")
        ]
        if required_gaps:
            raise NarrativeError(
                "required context exceeds the current budget; narrow the required source or increase the available context",
                code="context_required_budget",
            )
        previous_run: dict[str, Any] | None = None
        previous_kind = {"outline": "direction", "draft": "outline", "review": "draft"}.get(kind)
        source_snapshot: dict[str, Any] | None = dict(workflow_source) if workflow_source else None
        if source_snapshot is not None:
            # 来源必须属于本单，而且必须是本模块认识的冻结快照。
            source_chapter = str(source_snapshot.get("chapter_id") or "")
            if source_chapter and source_chapter != normalized_chapter_id:
                raise NarrativeError(
                    "workflow source belongs to another chapter",
                    code="workflow_source_mismatch",
                )
            if int(source_snapshot.get("schema_version") or 0) != 1:
                raise NarrativeError("unsupported workflow source schema", code="workflow_source_invalid")
            if str(source_snapshot.get("source_kind") or "") == "outline_draft":
                # 作者选定的是哪一份提纲就用哪一份：**取代**自动的「同 revision 最新成功」。
                previous_kind = "outline"
                previous_run = {
                    "id": str(source_snapshot.get("source_id") or ""),
                    "result": {"outline": str(source_snapshot.get("source_outline") or "")},
                }
            if kind == "review" and str(source_snapshot.get("source_kind") or "") == "candidate_review":
                if review_source_snapshot is not None:
                    binding_fields = ("source_kind", "source_id", "source_hash", "base_revision_id")
                    if any(
                        str(review_source_snapshot.get(field) or "")
                        != str(source_snapshot.get(field) or "")
                        for field in binding_fields
                    ):
                        raise NarrativeError(
                            "review source conflicts with the selected workflow source",
                            code="workflow_source_mismatch",
                        )
                # The workflow source selected in the composer is also the review worker's
                # authoritative body snapshot; never let review fall back to the saved chapter.
                review_source_snapshot = source_snapshot
        if previous_run is None and chapter is not None and previous_kind:
            with self.store._connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM narrative_runs WHERE project_id = ? AND chapter_id = ? AND kind = ? AND status = 'succeeded' ORDER BY created_at DESC, id DESC",
                    (self.store.project_id, normalized_chapter_id, previous_kind),
                ).fetchall()
            for row in rows:
                candidate_run = self._decode_run(row)
                if candidate_run.get("input", {}).get("chapter_revision_id") == chapter["current_revision_id"]:
                    previous_run = candidate_run
                    break
        input_data = {
            "chapter_id": normalized_chapter_id,
            "request_fingerprint": request_fingerprint,
            "chapter_revision_id": chapter["current_revision_id"] if chapter else "",
            "chapter_title": chapter["title"] if chapter else "项目设定",
            "chapter_contract": (chapter.get("contract") or {}) if chapter else {},
            "card_set_id": card_set["id"] if card_set else None,
            "card_id": card["id"] if card else None,
            "card": card,
            "author_instruction": str(author_instruction or "").strip(),
            "context_manifest": manifest,
            "story_commit_id": story_commit_id,
            "max_tokens": max_tokens,
            "previous_run_id": previous_run["id"] if previous_run else None,
            "previous_kind": previous_kind,
            "previous_result": previous_run.get("result") if previous_run else None,
            "output_protocol": output_protocol,
            "provider_settings_snapshot": provider_settings_snapshot,
        }
        if chapter_goal_snapshot is not None:
            input_data["chapter_goal_snapshot"] = chapter_goal_snapshot
        if review_source_snapshot is not None:
            input_data["review_source"] = review_source_snapshot
        if source_snapshot is not None:
            # 冻结的全文只进私有 run/job JSON（worker 输入），不进面向作者的汇总 DTO。
            input_data["workflow_source"] = source_snapshot
        if kind == "draft":
            prose_guidance = _draft_prose_guidance()
            if prose_guidance is not None:
                input_data["prose_guidance"] = prose_guidance
        input_fp = _fingerprint(input_data)
        context_fp = str(manifest.get("fingerprint") or _fingerprint(manifest))
        stable_idempotency = explicit_key or f"narrative:{kind}:{input_fp}"
        with self.store._connect() as connection:
            previous = connection.execute(
                "SELECT * FROM narrative_runs WHERE project_id = ? AND idempotency_key = ?",
                (self.store.project_id, stable_idempotency),
            ).fetchone()
        if previous is not None:
            previous_input = _parse(previous["input_json"], {})
            stored_request = (
                previous_input.get("request_fingerprint")
                if isinstance(previous_input, Mapping)
                else None
            )
            if stored_request is not None and str(stored_request) != request_fingerprint:
                # 不能只因为「找到了同 key 的旧行」就返回：换了参数必须拒绝。
                raise NarrativeError(
                    "idempotency key was already used with a different request",
                    code="narrative_idempotency_conflict",
                )
            result = self._decode_run(previous)
            if result.get("job_id"):
                result["job"] = DurableJobService(self.store).get(result["job_id"])
            return result

        provider_manifest = {
            key: manifest[key]
            for key in (
                "project_id", "scene", "chapter_id", "scope", "builder_version",
                "fingerprint", "model_input_fingerprint", "manifest", "budget",
                "coverage_gaps",
            )
            if key in manifest
        }
        # The source picker may contain ids the current POV cannot inspect; run
        # the same canonical provider projection used at the Agent tool boundary.
        from .agent_tool_scope_filters import withheld_for_model

        provider_manifest, _scope_audit = withheld_for_model(provider_manifest)
        prompt_chapter_contract = (chapter.get("contract") or {}) if chapter else {}
        if kind == "review" and isinstance(prompt_chapter_contract, Mapping):
            prompt_chapter_contract = {
                key: value for key, value in prompt_chapter_contract.items() if key != "goals"
            }
        prompt_payload = {
            "task": kind,
            "chapter": {
                "id": normalized_chapter_id,
                "title": chapter["title"] if chapter else "项目设定",
                "revision_id": chapter["current_revision_id"] if chapter else "",
            },
            "selected_card": card,
            "chapter_contract": prompt_chapter_contract,
            "author_instruction": input_data["author_instruction"],
            "output_protocol": output_protocol,
            "previous_step": {
                "kind": previous_kind,
                "run_id": previous_run["id"] if previous_run else None,
                "result": previous_run.get("result") if previous_run else None,
            },
            "context_manifest": provider_manifest,
            "context_input": manifest.get("model_input", ""),
        }
        if "prose_guidance" in input_data:
            prompt_payload["prose_guidance"] = input_data["prose_guidance"]
        if chapter_goal_snapshot is not None:
            prompt_payload["chapter_goal_review"] = chapter_goal_snapshot
        if review_source_snapshot is not None:
            # 送审正文就是候选内容；章体仍是 CAS 基准，两者不强行相等。
            prompt_payload["review_source"] = {
                "kind": str(review_source_snapshot.get("source_kind") or ""),
                "id": str(review_source_snapshot.get("source_id") or ""),
                "hash": str(review_source_snapshot.get("source_hash") or ""),
                "base_revision_id": str(review_source_snapshot.get("base_revision_id") or ""),
                "body": str(review_source_snapshot.get("source_body") or ""),
            }
        if source_snapshot is not None:
            # 分层明写：作者指示 > 本章采用约束 > 全书计划参考。全书计划**不是**事实层。
            prompt_payload["workflow_source"] = {
                "kind": str(source_snapshot.get("source_kind") or ""),
                "id": str(source_snapshot.get("source_id") or ""),
                "hash": str(source_snapshot.get("source_hash") or ""),
                "chapter_constraints": {
                    "goals": ((chapter.get("contract") or {}) if chapter else {}).get("goals") or [],
                },
                "plan_layers": {
                    "chapter_adopted_blueprint": source_snapshot.get("source_blueprint"),
                    "book_plan": source_snapshot.get("source_book_plan"),
                },
                "review_subject": (
                    {
                        "body": source_snapshot.get("source_body"),
                        "hash": source_snapshot.get("source_hash"),
                    }
                    if str(source_snapshot.get("source_kind") or "") == "candidate_review"
                    else None
                ),
                "precedence": [
                    "author_instruction",
                    "chapter_adopted_constraints",
                    "book_plan_reference",
                    "saved_materials",
                ],
                "note": "全书蓝图是计划参考，不是已发生的事实；与作者指示或本章采用约束冲突时以作者为准。",
            }
        prompt = json.dumps(prompt_payload, ensure_ascii=False, sort_keys=True)
        if kind == "review" and len(prompt.encode("utf-8")) > CHAPTER_GOAL_REPORT_BYTES:
            raise NarrativeError(
                "review request exceeds the 512 KiB limit; narrow the context or goals",
                code="review_request_too_large",
            )
        run_id = f"narrative_{uuid.uuid4().hex}"
        job_input = {
            "prompt": prompt,
            "output_mode": "text" if output_protocol["format"] == "markdown_text" else "json",
            "metadata": {
                "narrative_run": True,
                "kind": kind,
                "input_fingerprint": input_fp,
                "output_protocol_version": output_protocol["version"],
                "provider_settings_snapshot": provider_settings_snapshot,
                "provider_session_id": run_id,
            },
        }
        if max_tokens is not None:
            job_input["max_tokens"] = max_tokens
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO narrative_runs
                (id, project_id, chapter_id, card_set_id, selected_card_id, kind, job_id,
                 idempotency_key, input_json, context_manifest_json, result_json, error_json,
                 input_fingerprint, context_fingerprint, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL, NULL, ?, ?, 'queued', ?, ?)
                """,
                (
                    run_id,
                    self.store.project_id,
                    normalized_chapter_id,
                    card_set["id"] if card_set else None,
                    card["id"] if card else None,
                    kind,
                    stable_idempotency,
                    _json(input_data),
                    _json(manifest),
                    input_fp,
                    context_fp,
                    now,
                    now,
                ),
            )
        try:
            job = DurableJobService(self.store).enqueue(
                task=f"story.{kind}",
                input=job_input,
                idempotency_key=f"{stable_idempotency}:job",
                input_fingerprint=input_fp,
                chapter_id=normalized_chapter_id or None,
                chapter_revision_id=chapter["current_revision_id"] if chapter else None,
                story_commit_id=story_commit_id,
            )
        except (JobError, ValueError) as exc:
            with self.store._connect() as connection:
                connection.execute(
                    "UPDATE narrative_runs SET status = 'failed', error_json = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                    (_json({"code": "job_enqueue_failed", "message": str(exc)}), _now(), run_id, self.store.project_id),
                )
            raise NarrativeError(str(exc)) from exc
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE narrative_runs SET job_id = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (job["id"], _now(), run_id, self.store.project_id),
            )
        return self.get_run(run_id)

    def get_run(self, run_id: str, *, sync_job: bool = True) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM narrative_runs WHERE id = ? AND project_id = ?",
                (run_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise NarrativeError("narrative run not found")
        result = self._decode_run(row)
        job = DurableJobService(self.store).get(result["job_id"]) if result.get("job_id") else None
        if sync_job and job is not None and job["status"] != result["status"]:
            self.sync_run(run_id, job=job)
            return self.get_run(run_id, sync_job=False)
        if result.get("kind") == "review" and isinstance(result.get("result"), Mapping):
            review_output = result["result"].get("output")
            goal_report = review_output.get("goal_report") if isinstance(review_output, Mapping) else None
            if isinstance(goal_report, Mapping):
                review_output["goal_report"] = {
                    **dict(goal_report),
                    "freshness": ReviewService(
                        self.store, notes_root=self.notes_root
                    ).chapter_goal_report_freshness(goal_report),
                }
        result["job"] = job
        return result

    def list_runs(self, *, chapter_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        query = "SELECT id FROM narrative_runs WHERE project_id = ?"
        params: list[Any] = [self.store.project_id]
        if chapter_id:
            query += " AND chapter_id = ?"
            params.append(chapter_id)
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))) if isinstance(limit, int) else 50)
        with self.store._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self.get_run(row["id"]) for row in rows]

    def latest_review_report(self, chapter_id: str) -> dict[str, Any]:
        """Return one bounded author-facing report projection for a project chapter."""
        chapter_id = str(chapter_id or "").strip()
        chapter = self.store.get_chapter(chapter_id) if chapter_id else None
        if chapter is None:
            raise NarrativeError("chapter not found")

        with self.store._connect() as connection:
            row = connection.execute(
                """
                SELECT id FROM narrative_runs
                WHERE project_id = ? AND chapter_id = ? AND kind = 'review'
                ORDER BY created_at DESC, id DESC LIMIT 1
                """,
                (self.store.project_id, chapter_id),
            ).fetchone()
        if row is None:
            return {
                "run": None,
                "chapter": {"id": chapter_id, "title": str(chapter.get("title") or "")},
                "source_path": None,
                "source_kind": None,
                "source_id": None,
                "source_hash": None,
                "base_revision_id": None,
                "goal_report": None,
                "findings": [],
                "report_fingerprint": None,
            }

        run = self.get_run(str(row["id"]))
        run_result = run.get("result") if isinstance(run.get("result"), Mapping) else {}
        output = run_result.get("output") if isinstance(run_result, Mapping) else {}
        output = output if isinstance(output, Mapping) else {}
        raw_report = output.get("goal_report")
        goal_report = dict(raw_report) if isinstance(raw_report, Mapping) else None
        succeeded = str(run.get("status") or "") == "succeeded"
        if not succeeded:
            goal_report = None
        freshness = goal_report.get("freshness") if isinstance(goal_report, Mapping) else None
        fresh = isinstance(freshness, Mapping) and freshness.get("state") == "fresh"
        source_path = str(chapter.get("note_path") or "") if fresh else None
        input_data = run.get("input") if isinstance(run.get("input"), Mapping) else {}
        chapter_title = str(input_data.get("chapter_title") or chapter.get("title") or "")
        # B11：报告必须说清「审的是什么」。有显式来源就用它；旧报告没有来源元数据，
        # 显式归一为「已保存章体」——而不是空着，也不是让整份报告变不新鲜。
        review_source = input_data.get("review_source")
        review_source = review_source if isinstance(review_source, Mapping) else None
        goal_snapshot = input_data.get("chapter_goal_snapshot")
        goal_snapshot = goal_snapshot if isinstance(goal_snapshot, Mapping) else {}
        source_kind = str((review_source or {}).get("source_kind") or "chapter_body")
        source_id = str((review_source or {}).get("source_id") or "") or None
        source_hash = str((review_source or {}).get("source_hash") or "") or None
        base_revision_id = str(
            (review_source or {}).get("base_revision_id")
            or goal_snapshot.get("chapter_revision_id")
            or ""
        ) or None
        findings = output.get("findings") if succeeded and isinstance(output.get("findings"), list) else []
        error = run.get("error") if isinstance(run.get("error"), Mapping) else {}
        report_fingerprint = _review_report_fingerprint(run, output)
        projection = {
            "run": {
                "id": str(run.get("id") or ""),
                "status": str(run.get("status") or "unknown"),
                "created_at": str(run.get("created_at") or ""),
                "error_code": str(error.get("code") or "") or None,
            },
            "chapter": {"id": chapter_id, "title": chapter_title},
            "source_path": source_path,
            "source_kind": source_kind,
            "source_id": source_id,
            "source_hash": source_hash,
            "base_revision_id": base_revision_id,
            "goal_report": goal_report,
            "findings": findings,
            "report_fingerprint": report_fingerprint,
        }
        try:
            serialized_size = len(_json(projection).encode("utf-8"))
        except (UnicodeError, TypeError, ValueError) as exc:
            raise NarrativeError(
                "review report projection is not valid UTF-8 JSON",
                code="review_report_invalid",
            ) from exc
        if serialized_size > CHAPTER_GOAL_REPORT_BYTES:
            raise NarrativeError(
                "review report projection exceeds the 512 KiB response limit",
                code="review_report_too_large",
            )
        return projection

    def review_revision_state(self, review_run_id: str) -> dict[str, Any]:
        """Return the newest confirmed revision and bounded candidate summary for a report."""
        review_run_id = str(review_run_id or "").strip()
        with self.store._connect() as connection:
            report = connection.execute(
                "SELECT id, chapter_id FROM narrative_runs"
                " WHERE id = ? AND project_id = ? AND kind = 'review'",
                (review_run_id, self.store.project_id),
            ).fetchone()
            if report is None:
                raise NarrativeError("review report not found in this project", code="narrative_run_not_found")

            rows = connection.execute(
                "SELECT id, input_json FROM narrative_runs"
                " WHERE project_id = ? AND chapter_id = ? AND kind = 'draft'"
                " ORDER BY created_at DESC, id DESC",
                (self.store.project_id, str(report["chapter_id"] or "")),
            ).fetchall()

        revision_run_id = None
        revision_snapshot: Mapping[str, Any] | None = None
        for row in rows:
            input_data = _parse(row["input_json"], {})
            snapshot = input_data.get("chapter_review_snapshot") if isinstance(input_data, Mapping) else None
            if isinstance(snapshot, Mapping) and str(snapshot.get("report_run_id") or "") == review_run_id:
                revision_run_id = str(row["id"])
                revision_snapshot = snapshot
                break

        revision_run = self.get_run(revision_run_id) if revision_run_id else None
        if revision_run is None:
            return {"report_run_id": review_run_id, "revision_run": None, "candidate": None}

        run_projection = self._chapter_review_revision_run_projection(revision_run)

        with self.store._connect() as connection:
            candidate_row = connection.execute(
                "SELECT id, title, status, created_at, updated_at FROM draft_candidates"
                " WHERE project_id = ? AND narrative_run_id = ? ORDER BY created_at, id LIMIT 1",
                (self.store.project_id, str(revision_run["id"])),
            ).fetchone()
        candidate = None
        if candidate_row is not None and revision_snapshot is not None:
            candidate = {
                "id": str(candidate_row["id"]),
                "title": str(candidate_row["title"] or ""),
                "status": str(candidate_row["status"] or ""),
                "created_at": str(candidate_row["created_at"] or ""),
                "updated_at": str(candidate_row["updated_at"] or ""),
                "source_review": {
                    "run_id": str(revision_snapshot.get("report_run_id") or ""),
                    "report_fingerprint": str(revision_snapshot.get("report_fingerprint") or ""),
                    "chapter_revision_id": str(revision_snapshot.get("chapter_revision_id") or ""),
                    "body_hash": str(revision_snapshot.get("body_hash") or ""),
                    # B12：两处投影必须同一个形状 —— 这次修稿的底稿是哪一份。
                    "source_kind": str(revision_snapshot.get("source_kind") or "chapter_body"),
                    "source_id": str(revision_snapshot.get("source_id") or "") or None,
                    "source_hash": str(revision_snapshot.get("source_hash") or "") or None,
                    "base_body_hash": str(
                        revision_snapshot.get("base_body_hash")
                        or revision_snapshot.get("body_hash")
                        or ""
                    ),
                },
            }
        return {
            "report_run_id": review_run_id,
            "revision_run": run_projection,
            "candidate": candidate,
        }

    @staticmethod
    def _chapter_review_revision_run_projection(run: Mapping[str, Any]) -> dict[str, Any]:
        error = run.get("error") if isinstance(run.get("error"), Mapping) else {}
        return {
            "id": str(run.get("id") or ""),
            "status": str(run.get("status") or "unknown"),
            "created_at": str(run.get("created_at") or ""),
            "updated_at": str(run.get("updated_at") or ""),
            "error_code": str(error.get("code") or "") or None,
        }

    def confirm_chapter_review_revision(
        self,
        review_run_id: str,
        *,
        report_fingerprint: str,
        selections: Iterable[Mapping[str, Any]],
        author_instruction: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Freeze an author-confirmed review revision and its durable draft job."""
        review_run_id = str(review_run_id or "").strip()
        report_fingerprint = str(report_fingerprint or "").strip()
        idempotency_key = str(idempotency_key or "").strip()
        if not review_run_id or not re.fullmatch(r"[0-9a-f]{64}", report_fingerprint):
            raise NarrativeError("review report identity is invalid", code="invalid_payload")
        if not idempotency_key or len(idempotency_key) > 200:
            raise NarrativeError("idempotency_key is required and must be at most 200 characters")
        if not isinstance(author_instruction, str) or len(author_instruction) > 20_000:
            raise NarrativeError("author_instruction must be text of at most 20,000 characters")
        if not isinstance(selections, (list, tuple)):
            raise NarrativeError("selections must be an array")

        normalized_selections: list[dict[str, str]] = []
        seen_keys: set[str] = set()
        for raw in selections:
            if not isinstance(raw, Mapping) or set(raw) - {"key", "note"}:
                raise NarrativeError("each review selection must contain only key and note")
            key = raw.get("key")
            note = raw.get("note", "")
            if not isinstance(key, str) or not key or key != key.strip():
                raise NarrativeError("review selection key is required")
            if key in seen_keys:
                raise NarrativeError("review selection keys must be unique")
            if not isinstance(note, str) or len(note) > 20_000:
                raise NarrativeError("review selection note must be text of at most 20,000 characters")
            seen_keys.add(key)
            normalized_selections.append({"key": key, "note": note})
        if not normalized_selections:
            raise NarrativeError("select at least one review item before generating a revision", code="review_selection_required")
        if len(normalized_selections) > 32:
            raise NarrativeError("a review revision can include at most 32 selected items", code="payload_too_large")

        request_fingerprint = _fingerprint(
            {
                "review_run_id": review_run_id,
                "report_fingerprint": report_fingerprint,
                "selections": normalized_selections,
                "author_instruction": author_instruction,
            }
        )
        stable_idempotency = f"chapter-review-revision:{idempotency_key}"
        # Each newly confirmed revision is its own non-chat generation run.
        proposed_run_id = f"narrative_{uuid.uuid4().hex}"
        run_id: str | None = None
        now = _now()

        # AgentStore may need to migrate legacy rows out of story.sqlite3 on
        # first use. Do that before the Story transaction below: enqueueing the
        # durable Agent job from inside that transaction cannot reacquire a
        # write reservation on the same Story database.
        with self.store._agent_connect():
            pass

        with self.store._connect() as connection:
            previous = connection.execute(
                "SELECT id, input_json FROM narrative_runs WHERE project_id = ? AND idempotency_key = ?",
                (self.store.project_id, stable_idempotency),
            ).fetchone()
        if previous is not None:
            previous_input = _parse(previous["input_json"], {})
            previous_snapshot = previous_input.get("chapter_review_snapshot") if isinstance(previous_input, Mapping) else None
            if not isinstance(previous_snapshot, Mapping) or str(previous_snapshot.get("request_fingerprint") or "") != request_fingerprint:
                raise NarrativeError(
                    "idempotency key was already used with different review choices",
                    code="narrative_idempotency_conflict",
                )
            return self.get_run(str(previous["id"]))

        # Bring a completed durable review job into the narrative projection before
        # validation. The write transaction below repeats all mutable checks.
        self.get_run(review_run_id)

        with execution_admission_lock(self.store.state_dir), self.store.transaction(immediate=True) as connection:
            previous = connection.execute(
                "SELECT id, input_json FROM narrative_runs WHERE project_id = ? AND idempotency_key = ?",
                (self.store.project_id, stable_idempotency),
            ).fetchone()
            if previous is not None:
                previous_input = _parse(previous["input_json"], {})
                previous_snapshot = previous_input.get("chapter_review_snapshot") if isinstance(previous_input, Mapping) else None
                if not isinstance(previous_snapshot, Mapping) or str(previous_snapshot.get("request_fingerprint") or "") != request_fingerprint:
                    raise NarrativeError(
                        "idempotency key was already used with different review choices",
                        code="narrative_idempotency_conflict",
                    )
                run_id = str(previous["id"])
            else:
                report_row = connection.execute(
                    "SELECT * FROM narrative_runs WHERE id = ? AND project_id = ? AND kind = 'review'",
                    (review_run_id, self.store.project_id),
                ).fetchone()
                if report_row is None:
                    raise NarrativeError("review report not found in this project", code="context_preview_stale")
                latest = connection.execute(
                    """
                    SELECT id FROM narrative_runs
                    WHERE project_id = ? AND chapter_id = ? AND kind = 'review'
                    ORDER BY created_at DESC, id DESC LIMIT 1
                    """,
                    (self.store.project_id, str(report_row["chapter_id"] or "")),
                ).fetchone()
                if latest is None or str(latest["id"]) != review_run_id:
                    raise NarrativeError("latest review report changed; refresh it before confirming", code="context_preview_stale")
                review_run = self._decode_run(report_row)
                if str(review_run.get("status") or "") != "succeeded":
                    raise NarrativeError("only a successful review report can be confirmed", code="context_preview_stale")
                review_input = review_run.get("input") if isinstance(review_run.get("input"), Mapping) else {}
                goal_snapshot = review_input.get("chapter_goal_snapshot")
                result = review_run.get("result") if isinstance(review_run.get("result"), Mapping) else {}
                output = result.get("output") if isinstance(result.get("output"), Mapping) else {}
                goal_report = output.get("goal_report") if isinstance(output.get("goal_report"), Mapping) else None
                findings = output.get("findings") if isinstance(output.get("findings"), list) else []
                if not isinstance(goal_snapshot, Mapping) or not isinstance(goal_report, Mapping):
                    raise NarrativeError("review report does not contain a verifiable goal snapshot", code="context_preview_stale")
                current_report_fingerprint = _review_report_fingerprint(review_run, output)
                if current_report_fingerprint != report_fingerprint:
                    raise NarrativeError("review report changed; refresh it before confirming", code="context_preview_stale")
                freshness = ReviewService(self.store, notes_root=self.notes_root).chapter_goal_report_freshness(
                    {**dict(goal_report), "chapter_id": str(review_run.get("chapter_id") or "")}
                )
                if freshness.get("state") != "fresh":
                    raise NarrativeError("chapter or review sources changed; refresh the review before confirming", code="context_preview_stale")
                try:
                    saved_body = ReviewService(self.store, notes_root=self.notes_root).current_chapter_goal_body(goal_snapshot)
                except ReviewError as exc:
                    raise NarrativeError("chapter or review sources changed; refresh the review before confirming", code="context_preview_stale") from exc
                # B12：报告审的是候选时，修稿的**底稿就是那份候选**（而不是碰巧同名的已保存章体）；
                # 上面的 saved_body 仍要过（它是对章体的 CAS 检查），但它不作为修稿底稿。
                review_source = review_input.get("review_source")
                review_source = review_source if isinstance(review_source, Mapping) else None
                reviewed_source: dict[str, Any] = {
                    "source_kind": "chapter_body",
                    "source_id": None,
                    "source_hash": None,
                    "base_body_hash": str(goal_snapshot.get("body_hash") or ""),
                }
                source_body = saved_body
                if review_source and review_source.get("source_kind"):
                    try:
                        source_body = ReviewService(
                            self.store, notes_root=self.notes_root
                        ).review_source_body(review_source)
                    except ReviewError as exc:
                        raise NarrativeError(
                            "reviewed source changed; refresh the review before confirming",
                            code="context_preview_stale",
                        ) from exc
                    except WorkflowSourceError as exc:
                        # 来源精确地说已经不成立（候选被改/被换）。对外仍用既有的 409
                        # `context_preview_stale` 口径，原因写进消息。
                        raise NarrativeError(
                            f"reviewed source changed ({exc.code}); refresh the review before confirming",
                            code="context_preview_stale",
                        ) from exc
                    reviewed_source = {
                        "source_kind": str(review_source.get("source_kind") or "chapter_body"),
                        "source_id": str(review_source.get("source_id") or "") or None,
                        "source_hash": str(review_source.get("source_hash") or "") or None,
                        "base_body_hash": str(review_source.get("base_body_hash") or goal_snapshot.get("body_hash") or ""),
                    }

                selected_items = self._selected_review_items(
                    goal_report=goal_report,
                    findings=findings,
                    selections=normalized_selections,
                )
                chapter = self._chapter(str(review_run.get("chapter_id") or ""))
                report_context = review_run.get("context_manifest")
                manifest = dict(report_context) if isinstance(report_context, Mapping) else {}
                chapter_contract = review_input.get("chapter_contract")
                chapter_contract = dict(chapter_contract) if isinstance(chapter_contract, Mapping) else {}
                model_settings = get_model_settings_snapshot(self.store)
                provider_settings_snapshot = {
                    "provider": str(model_settings.get("provider") or "offline"),
                    "base_url": str(model_settings.get("base_url") or ""),
                    "model": str(model_settings.get("model") or ""),
                    "reasoning_effort": str(model_settings.get("reasoning_effort") or "none"),
                    "timeout_seconds": float(model_settings.get("timeout_seconds") or 30.0),
                    "context_window": model_settings.get("context_window"),
                    "max_output_tokens": model_settings.get("max_output_tokens"),
                    "context_window_source": str(model_settings.get("context_window_source") or ""),
                    "context_limits_persisted": bool(model_settings.get("context_limits_persisted")),
                    "settings_updated_at": str(model_settings.get("settings_updated_at") or ""),
                    "secret_source": str(model_settings.get("secret_storage") or "none"),
                    "secret_version": int(model_settings.get("secret_version") or 0),
                    "secret_fingerprint": str(model_settings.get("secret_fingerprint") or ""),
                    "durable_context_window": model_settings.get("durable_context_window"),
                    "durable_max_output_tokens": model_settings.get("durable_max_output_tokens"),
                }
                snapshot = {
                    "version": 1,
                    "report_run_id": review_run_id,
                    "report_fingerprint": report_fingerprint,
                    "chapter_id": str(chapter["id"]),
                    "chapter_revision_id": str(goal_snapshot.get("chapter_revision_id") or ""),
                    "body_hash": str(goal_snapshot.get("body_hash") or ""),
                    "goals_fingerprint": str(goal_snapshot.get("goals_fingerprint") or ""),
                    "source_goal_snapshot": dict(goal_snapshot),
                    "source_body": source_body,
                    "source_kind": reviewed_source["source_kind"],
                    "source_id": reviewed_source["source_id"],
                    "source_hash": reviewed_source["source_hash"],
                    "base_body_hash": reviewed_source["base_body_hash"],
                    "selected_items": selected_items,
                    "author_instruction": author_instruction,
                    "request_fingerprint": request_fingerprint,
                    "idempotency_key": idempotency_key,
                    "confirmed_at": now,
                }
                input_data = {
                    "chapter_id": str(chapter["id"]),
                    "chapter_revision_id": str(goal_snapshot.get("chapter_revision_id") or ""),
                    "chapter_title": str(review_input.get("chapter_title") or chapter.get("title") or ""),
                    "chapter_contract": chapter_contract,
                    "card_set_id": None,
                    "card_id": None,
                    "card": None,
                    "author_instruction": author_instruction,
                    "context_manifest": manifest,
                    "story_commit_id": None,
                    "max_tokens": None,
                    "previous_run_id": None,
                    "previous_kind": None,
                    "previous_result": None,
                    "output_protocol": story_task_output_protocol("draft"),
                    "provider_settings_snapshot": provider_settings_snapshot,
                    "chapter_review_snapshot": snapshot,
                }
                prompt_snapshot = {
                    key: snapshot[key]
                    for key in (
                        "version", "report_run_id", "report_fingerprint", "chapter_id",
                        "chapter_revision_id", "body_hash", "goals_fingerprint", "source_body",
                        "selected_items", "author_instruction",
                    )
                }
                prose_guidance = _draft_prose_guidance()
                if prose_guidance is not None:
                    input_data["prose_guidance"] = prose_guidance
                provider_manifest = {
                    key: manifest[key]
                    for key in (
                        "project_id", "scene", "chapter_id", "scope", "builder_version",
                        "fingerprint", "model_input_fingerprint", "manifest", "budget", "coverage_gaps",
                    )
                    if key in manifest
                }
                from .agent_tool_scope_filters import withheld_for_model

                provider_manifest, _scope_audit = withheld_for_model(provider_manifest)
                revision_prompt = {
                    "task": "draft",
                    "chapter": {
                        "id": str(chapter["id"]),
                        "title": input_data["chapter_title"],
                        "revision_id": input_data["chapter_revision_id"],
                    },
                    "author_instruction": author_instruction,
                    "chapter_review_revision": prompt_snapshot,
                    "output_protocol": input_data["output_protocol"],
                    "context_manifest": provider_manifest,
                    "context_input": manifest.get("model_input", ""),
                }
                if prose_guidance is not None:
                    revision_prompt["prose_guidance"] = prose_guidance
                prompt = json.dumps(revision_prompt, ensure_ascii=False, sort_keys=True)
                input_bytes = len(_json(input_data).encode("utf-8"))
                prompt_bytes = len(prompt.encode("utf-8"))
                if input_bytes > CHAPTER_GOAL_REPORT_BYTES or prompt_bytes > CHAPTER_GOAL_REPORT_BYTES:
                    raise NarrativeError("confirmed review revision exceeds the 512 KiB limit", code="payload_too_large")

                input_fingerprint = _fingerprint(input_data)
                context_fingerprint = str(manifest.get("fingerprint") or _fingerprint(manifest))
                job_input = {
                    "prompt": prompt,
                    "output_mode": "text",
                    "metadata": {
                        "narrative_run": True,
                        "kind": "draft",
                        "chapter_review_revision": True,
                        "input_fingerprint": input_fingerprint,
                        "output_protocol_version": input_data["output_protocol"]["version"],
                        "provider_settings_snapshot": provider_settings_snapshot,
                        "provider_session_id": proposed_run_id,
                    },
                }
                run_id = proposed_run_id
                connection.execute(
                    """
                    INSERT INTO narrative_runs
                    (id, project_id, chapter_id, card_set_id, selected_card_id, kind, job_id,
                     idempotency_key, input_json, context_manifest_json, result_json, error_json,
                     input_fingerprint, context_fingerprint, status, created_at, updated_at)
                    VALUES (?, ?, ?, NULL, NULL, 'draft', NULL, ?, ?, ?, NULL, NULL, ?, ?, 'queued', ?, ?)
                    """,
                    (
                        run_id, self.store.project_id, str(chapter["id"]), stable_idempotency,
                        _json(input_data), _json(manifest), input_fingerprint, context_fingerprint, now, now,
                    ),
                )
                job = DurableJobService(self.store).enqueue_in_transaction(
                    connection,
                    task="story.draft",
                    input=job_input,
                    idempotency_key=f"{stable_idempotency}:job",
                    input_fingerprint=input_fingerprint,
                    chapter_id=str(chapter["id"]),
                    chapter_revision_id=str(goal_snapshot.get("chapter_revision_id") or ""),
                )
                connection.execute(
                    "UPDATE narrative_runs SET job_id = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                    (job["id"], _now(), run_id, self.store.project_id),
                )

        if run_id is None:
            raise NarrativeError("confirmed review revision could not be stored", code="invalid_payload")
        return self._chapter_review_revision_run_projection(self.get_run(run_id))

    @staticmethod
    def _selected_review_items(
        *,
        goal_report: Mapping[str, Any],
        findings: list[Any],
        selections: list[Mapping[str, str]],
    ) -> list[dict[str, Any]]:
        goals = goal_report.get("goals") if isinstance(goal_report.get("goals"), list) else []
        results = goal_report.get("results") if isinstance(goal_report.get("results"), list) else []
        results_by_id = {
            str(item.get("goal_id") or ""): item
            for item in results
            if isinstance(item, Mapping)
        }
        selected_items: list[dict[str, Any]] = []
        for selection in selections:
            key = selection["key"]
            note = selection["note"]
            selected = None
            if key.startswith("goal:"):
                goal_id = key[len("goal:"):]
                for goal in goals:
                    if isinstance(goal, Mapping) and str(goal.get("id") or "") == goal_id:
                        result = results_by_id.get(goal_id)
                        if result is not None:
                            selected = {
                                "key": key,
                                "type": "goal",
                                "goal": dict(goal),
                                "result": dict(result),
                                "note": note,
                            }
                        break
            elif key.startswith("finding:"):
                _, raw_index, rule_id = key.split(":", 2) if key.count(":") >= 2 else ("finding", "", "")
                if raw_index.isdigit() and int(raw_index) < len(findings):
                    finding = findings[int(raw_index)]
                    if isinstance(finding, Mapping) and str(finding.get("rule_id") or "") == rule_id:
                        selected = {"key": key, "type": "finding", "finding": dict(finding), "note": note}
            if selected is None:
                raise NarrativeError("a selected review item is not in the confirmed report", code="context_preview_stale")
            selected_items.append(selected)
        return selected_items

    def assert_chapter_review_revision_current(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        """Refuse a confirmed revision when its report or chapter source cannot be reproduced."""
        if not isinstance(snapshot, Mapping):
            raise NarrativeError("confirmed review snapshot is missing", code="context_preview_stale")
        source_goals = snapshot.get("source_goal_snapshot")
        if not isinstance(source_goals, Mapping):
            raise NarrativeError("confirmed chapter goal snapshot is missing", code="context_preview_stale")
        chapter_id = str(snapshot.get("chapter_id") or "")
        if (
            chapter_id != str(source_goals.get("chapter_id") or "")
            or str(snapshot.get("chapter_revision_id") or "") != str(source_goals.get("chapter_revision_id") or "")
            or str(snapshot.get("body_hash") or "") != str(source_goals.get("body_hash") or "")
            or str(snapshot.get("goals_fingerprint") or "") != str(source_goals.get("goals_fingerprint") or "")
        ):
            raise NarrativeError("confirmed review snapshot source fields do not match", code="context_preview_stale")
        try:
            current_body = ReviewService(self.store, notes_root=self.notes_root).current_chapter_goal_body(source_goals)
        except ReviewError as exc:
            raise NarrativeError("chapter or goal sources changed after confirmation", code="context_preview_stale") from exc
        chapter = self._chapter(chapter_id)
        if (
            str(chapter.get("current_revision_id") or "") != str(snapshot.get("chapter_revision_id") or "")
            or str(chapter.get("content_hash") or "") != str(snapshot.get("body_hash") or "")
        ):
            raise NarrativeError("chapter revision changed after confirmation", code="context_preview_stale")
        report_id = str(snapshot.get("report_run_id") or "")
        with self.store._connect() as connection:
            report_row = connection.execute(
                "SELECT * FROM narrative_runs WHERE id = ? AND project_id = ? AND kind = 'review'",
                (report_id, self.store.project_id),
            ).fetchone()
        if report_row is None:
            raise NarrativeError("confirmed review report is no longer available", code="context_preview_stale")
        report_run = self.get_run(report_id)
        report_input = report_run.get("input") if isinstance(report_run.get("input"), Mapping) else {}
        report_goal_snapshot = report_input.get("chapter_goal_snapshot")
        result = report_run.get("result") if isinstance(report_run.get("result"), Mapping) else {}
        output = result.get("output") if isinstance(result.get("output"), Mapping) else {}
        if (
            str(report_run.get("status") or "") != "succeeded"
            or not isinstance(report_goal_snapshot, Mapping)
            or _json(report_goal_snapshot) != _json(dict(source_goals))
            or _review_report_fingerprint(report_run, output) != str(snapshot.get("report_fingerprint") or "")
        ):
            raise NarrativeError("confirmed review report changed after confirmation", code="context_preview_stale")

        review_service = ReviewService(self.store, notes_root=self.notes_root)
        review_source = report_input.get("review_source")
        if isinstance(review_source, Mapping) and review_source.get("source_kind"):
            # A review can use an author-selected candidate as its body while the
            # chapter snapshot remains the saved body used for compare-and-swap.
            # Revalidate both sources independently instead of comparing the
            # candidate body to the saved chapter body.
            from .story_workflow_sources import WorkflowSourceError

            try:
                current_source_body = review_service.review_source_body(review_source)
            except (ReviewError, WorkflowSourceError) as exc:
                raise NarrativeError("reviewed source changed after confirmation", code="context_preview_stale") from exc
            for field in ("source_kind", "source_id", "source_hash", "base_body_hash"):
                if str(review_source.get(field) or "") != str(snapshot.get(field) or ""):
                    raise NarrativeError("confirmed review source fields do not match", code="context_preview_stale")
        else:
            if (
                str(snapshot.get("source_kind") or "chapter_body") != "chapter_body"
                or snapshot.get("source_id") is not None
                or snapshot.get("source_hash") is not None
            ):
                raise NarrativeError("confirmed review source is missing", code="context_preview_stale")
            current_source_body = current_body
        if current_source_body != str(snapshot.get("source_body") or ""):
            raise NarrativeError("reviewed source changed after confirmation", code="context_preview_stale")
        return chapter

    def sync_run(self, run_id: str, *, job: Mapping[str, Any] | None = None) -> dict[str, Any]:
        current = self.get_run(run_id, sync_job=False)
        job = dict(job or DurableJobService(self.store).get(current["job_id"])) if current.get("job_id") else None
        if job is None:
            raise NarrativeError("narrative run job not found")
        status = str(job.get("status") or "queued")
        error = job.get("error") if isinstance(job.get("error"), Mapping) else {}
        if status == "failed" and str(error.get("code") or "") == "context_preview_stale":
            status = "stale"
        if status not in NARRATIVE_STATUSES:
            status = "failed"
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE narrative_runs SET status = ?, result_json = ?, error_json = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (
                    status,
                    _json(job.get("result")) if job.get("result") is not None else None,
                    _json(job.get("error")) if job.get("error") is not None else None,
                    _now(),
                    run_id,
                    self.store.project_id,
                ),
            )
        return self.get_run(run_id, sync_job=False)

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run.get("job") is None:
            raise NarrativeError("narrative run job not found")
        job = DurableJobService(self.store).cancel(run["job"]["id"])
        return self.sync_run(run_id, job=job)

    def retry_run(self, run_id: str, *, idempotency_key: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if not run.get("job"):
            raise NarrativeError("narrative run job not found")
        job = DurableJobService(self.store).retry(run["job"]["id"], idempotency_key=idempotency_key)
        with self.store._connect() as connection:
            connection.execute(
                """
                UPDATE narrative_runs
                SET job_id = ?, idempotency_key = ?, status = 'queued',
                    result_json = NULL, error_json = NULL, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (job["id"], f"{idempotency_key}:run", _now(), run_id, self.store.project_id),
            )
        return self.get_run(run_id)

    def _setting_candidate_row(self, candidate_id: str) -> Any:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM setting_candidates WHERE id = ? AND project_id = ?",
                (candidate_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise NarrativeError("setting candidate not found")
        return row

    def get_setting_candidate(self, candidate_id: str) -> dict[str, Any]:
        candidate = self._decode_setting_candidate(self._setting_candidate_row(candidate_id))
        candidate["freshness"] = self._setting_candidate_freshness(candidate)
        return candidate

    def _setting_candidate_freshness(
        self,
        candidate: Mapping[str, Any],
        current_fingerprints: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, str]:
        if str(candidate.get("status") or "") == "stale":
            return {"state": "stale", "reason": "candidate_stale"}
        run_id = str(candidate.get("narrative_run_id") or "")
        with self.store._connect() as connection:
            run_row = connection.execute(
                """
                SELECT context_manifest_json, context_fingerprint
                FROM narrative_runs WHERE id = ? AND project_id = ?
                """,
                (run_id, self.store.project_id),
            ).fetchone()
        if run_row is None:
            return {"state": "stale", "reason": "narrative_run_missing"}
        if str(candidate.get("context_fingerprint") or "") != str(run_row["context_fingerprint"] or ""):
            return {"state": "stale", "reason": "candidate_context_changed"}
        return self._run_context_freshness(run_id, current_fingerprints, run_row)

    def list_setting_candidates(
        self,
        *,
        run_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM setting_candidates WHERE project_id = ?"
        params: list[Any] = [self.store.project_id]
        if run_id:
            query += " AND narrative_run_id = ?"
            params.append(run_id)
        if status:
            if status not in SETTING_CANDIDATE_STATUSES:
                raise NarrativeError(f"unsupported setting candidate status: {status}")
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(max(1, min(200, int(limit))) if isinstance(limit, int) else 50)
        with self.store._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        candidates = [self._decode_setting_candidate(row) for row in rows]
        current_fingerprints: dict[str, dict[str, str]] = {}
        for candidate in candidates:
            candidate["freshness"] = self._setting_candidate_freshness(candidate, current_fingerprints)
        return candidates

    def stage_setting_candidates(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run["kind"] != "setting":
            raise NarrativeError("only a setting run can create setting candidates")
        if run["status"] != "succeeded":
            raise NarrativeError("setting candidates require a successful run")
        existing = self.list_setting_candidates(run_id=run_id, limit=200)
        if existing:
            return {"run": run, "candidates": list(reversed(existing))}
        result = run.get("result") or {}
        output = result.get("output") if isinstance(result, Mapping) else None
        raw_candidates = output.get("candidates") if isinstance(output, Mapping) else None
        if not isinstance(raw_candidates, list) or not raw_candidates:
            raise NarrativeError("setting run returned no candidates")
        now = _now()
        staged_ids: list[str] = []
        with self.store._connect() as connection:
            for raw in raw_candidates:
                if not isinstance(raw, Mapping):
                    raise NarrativeError("setting candidate must be an object")
                kind = str(raw.get("kind") or raw.get("type") or "").strip().lower()
                payload = raw.get("payload")
                if kind not in SETTING_CANDIDATE_KINDS or not isinstance(payload, Mapping):
                    raise NarrativeError("setting candidate kind and payload are required")
                candidate_id = f"setting_{uuid.uuid4().hex}"
                connection.execute(
                    """
                    INSERT INTO setting_candidates
                    (id, project_id, narrative_run_id, kind, payload_json, risks_json,
                     context_fingerprint, input_fingerprint, status, applied_entity_id,
                     applied_relationship_id, applied_fact_id, applied_thread_id,
                     author_message, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'staged', NULL, NULL, NULL, NULL, '', ?, ?)
                    """,
                    (
                        candidate_id,
                        self.store.project_id,
                        run_id,
                        kind,
                        _json(dict(payload)),
                        _json(raw.get("risks") if isinstance(raw.get("risks"), list) else []),
                        run["context_fingerprint"],
                        run["input_fingerprint"],
                        now,
                        now,
                    ),
                )
                staged_ids.append(candidate_id)
        current_fingerprints: dict[str, dict[str, str]] = {}
        candidates: list[dict[str, Any]] = []
        for candidate_id in staged_ids:
            candidate = self._decode_setting_candidate(self._setting_candidate_row(candidate_id))
            candidate["freshness"] = self._setting_candidate_freshness(candidate, current_fingerprints)
            candidates.append(candidate)
        return {"run": run, "candidates": candidates}

    def reject_setting_candidate(self, candidate_id: str) -> dict[str, Any]:
        candidate = self.get_setting_candidate(candidate_id)
        if candidate["status"] != "staged":
            raise NarrativeError("only staged setting candidates can be rejected")
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE setting_candidates SET status = 'rejected', updated_at = ? WHERE id = ? AND project_id = ?",
                (_now(), candidate_id, self.store.project_id),
            )
        return self.get_setting_candidate(candidate_id)

    def _resolve_setting_entity(self, value: Any, *, label: str) -> str:
        candidate = str(value or "").strip()
        if not candidate:
            raise NarrativeError(f"setting relationship {label} is required")
        if self.store.get_entity(candidate) is not None:
            return candidate
        matches = [item for item in self.store.list_entities() if item["name"] == candidate]
        if len(matches) != 1:
            raise NarrativeError(f"setting relationship {label} must reference one existing entity")
        return matches[0]["id"]

    def _resolve_setting_entities(self, values: Any) -> list[str]:
        if values is None:
            return []
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, (list, tuple, set)):
            raise NarrativeError("setting thread entity_ids must be a list")
        return [
            self._resolve_setting_entity(value, label="thread entity")
            for value in values
            if str(value or "").strip()
        ]

    def apply_setting_candidate(
        self,
        candidate_id: str,
        *,
        author: str = "author",
        author_message: str = "",
    ) -> dict[str, Any]:
        document_service = DocumentService(store=self.store, notes_root=self.notes_root)
        document_target = None
        previous_document: str | None = None
        document_sync: dict[str, Any] | None = None
        created: dict[str, Any] | None = None
        commit: dict[str, Any] | None = None
        finalized = False
        applied_field = ""
        applied_author_message = str(author_message or "").strip()

        try:
            # Serialize candidate resolution with other project writers. The canon
            # row, candidate status and Story Commit share this transaction; the
            # DocumentService callback lets a failed finalization compensate its file.
            with self.store.transaction(immediate=True):
                candidate = self.get_setting_candidate(candidate_id)
                if candidate["status"] == "outcome_unknown":
                    raise NarrativeError(
                        "outcome_unknown: setting candidate requires author reconciliation",
                        code="outcome_unknown",
                    )
                if candidate["status"] != "staged":
                    raise NarrativeError("setting candidate is already resolved")
                run = self.get_run(candidate["narrative_run_id"])
                if run["status"] != "succeeded":
                    raise NarrativeError("setting candidate requires a successful run")
                payload = candidate["payload"]
                metadata = dict(payload.get("metadata") or {}) if isinstance(payload, Mapping) else {}
                metadata.update({"origin": "ai-setting-candidate", "candidate_id": candidate_id})
                source_stamp = f"setting:{candidate['context_fingerprint']}"

                if candidate["kind"] == "entity":
                    created = self.store.create_entity(
                        kind=payload.get("kind", payload.get("entity_kind", "")),
                        name=payload.get("name", ""),
                        summary=payload.get("summary", ""),
                        aliases=payload.get("aliases", []),
                        status=payload.get("status", "active"),
                        metadata=metadata,
                        source_stamp=source_stamp,
                    )
                    applied_field = "applied_entity_id"
                elif candidate["kind"] == "relationship":
                    created = self.store.create_relationship(
                        source_entity_id=self._resolve_setting_entity(
                            payload.get("source_entity_id", payload.get("source_name")), label="source"
                        ),
                        target_entity_id=self._resolve_setting_entity(
                            payload.get("target_entity_id", payload.get("target_name")), label="target"
                        ),
                        relation_type=payload.get("relation_type", payload.get("type", "")),
                        direction=payload.get("direction"),
                        evidence=payload.get("evidence", []),
                        status=payload.get("status", "active"),
                        valid_from=payload.get("valid_from"),
                        valid_to=payload.get("valid_to"),
                        visibility=payload.get("visibility", "public"),
                        source="ai-proposal",
                        confidence=payload.get("confidence", "uncertain"),
                        source_stamp=source_stamp,
                        notes=payload.get("notes", ""),
                        metadata=metadata,
                    )
                    applied_field = "applied_relationship_id"
                elif candidate["kind"] == "fact":
                    created = self.store.create_fact(
                        subject_entity_id=self._resolve_setting_entity(
                            payload.get("subject_entity_id", payload.get("subject_name")), label="subject"
                        ),
                        predicate=payload.get("predicate", ""),
                        object_entity_id=payload.get("object_entity_id"),
                        object_value=payload.get("object_value"),
                        status=payload.get("status", "active"),
                        evidence=payload.get("evidence", []),
                        valid_from=payload.get("valid_from"),
                        valid_to=payload.get("valid_to"),
                        source="ai-proposal",
                        confidence=payload.get("confidence", "uncertain"),
                        source_stamp=source_stamp,
                        notes=payload.get("notes", ""),
                        metadata=metadata,
                    )
                    applied_field = "applied_fact_id"
                elif candidate["kind"] == "thread":
                    created = self.store.create_thread(
                        title=payload.get("title", payload.get("name", "")),
                        summary=payload.get("summary", ""),
                        status=payload.get("status", "open"),
                        entity_ids=self._resolve_setting_entities(payload.get("entity_ids")),
                        chapter_ids=payload.get("chapter_ids", []),
                        source_stamp=source_stamp,
                        metadata=metadata,
                    )
                    applied_field = "applied_thread_id"
                else:
                    raise NarrativeError(f"unsupported setting candidate kind: {candidate['kind']}")

                relative_path = story_record_document_path(candidate["kind"], created)
                document_target = document_service.notes_root / document_service.normalize_path(relative_path)
                previous_document = document_service._read_text_or_none(document_target)

                def finalize_write(_write_result: dict[str, Any]) -> None:
                    nonlocal commit, document_sync, finalized
                    document_sync = {
                        **_write_result,
                        "changed": bool(_write_result.get("changed", True)),
                    }
                    with self.store._connect() as connection:
                        update = connection.execute(
                            f"UPDATE setting_candidates SET status = 'applied', {applied_field} = ?, author_message = ?, updated_at = ? "
                            "WHERE id = ? AND project_id = ? AND status = 'staged'",
                            (
                                created["id"],
                                applied_author_message,
                                _now(),
                                candidate_id,
                                self.store.project_id,
                            ),
                        )
                    if update.rowcount != 1:
                        raise NarrativeError("setting candidate is stale or already resolved")
                    commit = self.store.create_commit(
                        message=applied_author_message or "确认 AI 设定候选",
                        author=author,
                    )
                    finalized = True

                document_sync = sync_story_record(
                    self.notes_root,
                    self.store,
                    candidate["kind"],
                    created,
                    before_finalize=finalize_write,
                )
                # New canon IDs make a pre-existing marker unexpected, but retain a
                # safe no-write path for repaired or imported data.
                if not finalized:
                    finalize_write(document_sync)
        except BaseException as exc:
            compensation_verified = True
            current_document = (
                document_service._read_text_or_none(document_target)
                if document_target is not None
                else None
            )
            if document_sync and document_sync.get("changed") and document_target is not None:
                expected = str(document_sync.get("content_fingerprint") or "")
                if current_document == previous_document:
                    compensation_verified = True
                elif (
                    current_document is not None
                    and expected
                    and content_fingerprint(current_document) == expected
                ):
                    compensation_verified = document_service._restore_write_if_untouched(
                        document_target,
                        written=current_document,
                        previous=previous_document,
                    )
                else:
                    compensation_verified = False
                document_service._refresh_path_caches(
                    document_target,
                    previous_document if compensation_verified else current_document,
                )

            unknown = not compensation_verified or "operation outcome unknown" in str(exc).lower()
            if unknown and document_target is not None and not (document_sync and document_sync.get("changed")):
                document_service._refresh_path_caches(document_target, current_document)
            if unknown:
                try:
                    with self.store.transaction(immediate=True):
                        with self.store._connect() as connection:
                            connection.execute(
                                "UPDATE setting_candidates SET status = 'outcome_unknown', author_message = ?, updated_at = ? "
                                "WHERE id = ? AND project_id = ? AND status = 'staged'",
                                (
                                    f"outcome_unknown: {exc}",
                                    _now(),
                                    candidate_id,
                                    self.store.project_id,
                                ),
                            )
                except Exception:
                    raise NarrativeError(
                        "outcome_unknown: setting candidate state could not be recorded",
                        code="outcome_unknown",
                    ) from exc
                raise NarrativeError(
                    "outcome_unknown: setting candidate document and canon need author reconciliation",
                    code="outcome_unknown",
                ) from exc
            raise

        if created is None or commit is None:
            raise NarrativeError("setting candidate apply did not produce a canonical commit")
        return {
            "candidate": self.get_setting_candidate(candidate_id),
            "created": created,
            candidate["kind"]: created,
            "commit": commit,
            "document_sync": document_sync,
        }

    def stage_draft_candidate(
        self,
        run_id: str,
        *,
        title: str = "",
        content: str,
        risks: Iterable[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run["kind"] != "draft":
            raise NarrativeError("only a draft run can create a draft candidate")
        if run["status"] in {"failed", "canceled", "outcome_unknown", "stale"}:
            raise NarrativeError("cannot stage a candidate from an unsuccessful run")
        if not isinstance(content, str) or not content.strip():
            raise NarrativeError("draft candidate content is required")
        chapter = self._chapter(run["chapter_id"])
        if chapter["current_revision_id"] != run["input"]["chapter_revision_id"]:
            raise NarrativeError("draft run is stale for the current chapter revision")
        review_snapshot = run["input"].get("chapter_review_snapshot")
        if isinstance(review_snapshot, Mapping):
            if run["status"] != "succeeded":
                raise NarrativeError("review revision must succeed before staging a candidate")
            result = run.get("result") if isinstance(run.get("result"), Mapping) else {}
            output = result.get("output") if isinstance(result, Mapping) else None
            generated_content = output if isinstance(output, str) else ""
            if not generated_content and isinstance(result.get("text"), str):
                generated_content = str(result["text"])
            if not generated_content.strip() or content != generated_content:
                raise NarrativeError(
                    "review revision candidate must use the generated run output",
                    code="review_revision_output_mismatch",
                )
            self.assert_chapter_review_revision_current(review_snapshot)
        now = _now()
        candidate_title = str(title or chapter["title"]).strip()
        candidate_risks = list(risks or [])
        with self.store.transaction(immediate=True) as connection:
            previous = connection.execute(
                """
                SELECT id, title, content, risks_json FROM draft_candidates
                WHERE project_id = ? AND narrative_run_id = ?
                ORDER BY created_at, id LIMIT 1
                """,
                (self.store.project_id, run_id),
            ).fetchone()
            if previous is not None:
                if (
                    str(previous["title"] or "") != candidate_title
                    or str(previous["content"] or "") != content
                    or str(previous["risks_json"] or "[]") != _json(candidate_risks)
                ):
                    raise NarrativeError("draft candidate already exists with different content", code="stale_result")
                candidate_id = str(previous["id"])
            else:
                candidate_id = f"draft_{uuid.uuid4().hex}"
                connection.execute(
                    """
                    INSERT INTO draft_candidates
                    (id, project_id, chapter_id, narrative_run_id, base_revision_id, title,
                     content, risks_json, status, applied_revision_id, author_message, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'staged', NULL, '', ?, ?)
                    """,
                    (
                        candidate_id,
                        self.store.project_id,
                        run["chapter_id"],
                        run_id,
                        run["input"]["chapter_revision_id"],
                        candidate_title,
                        content,
                        _json(candidate_risks),
                        now,
                        now,
                    ),
                )
        return self.get_candidate(candidate_id)

    def get_candidate(self, candidate_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM draft_candidates WHERE id = ? AND project_id = ?",
                (candidate_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise NarrativeError("draft candidate not found")
        candidate = self._decode_candidate(row)
        candidate["content_hash"] = content_fingerprint(str(candidate.get("content") or ""))
        candidate["has_working_copy"] = (
            candidate.get("status") == "staged"
            and str(candidate.get("updated_at") or "") != str(candidate.get("created_at") or "")
        )
        candidate["freshness"] = self._candidate_freshness(candidate)
        run = self.get_run(str(candidate.get("narrative_run_id") or ""))
        result = run.get("result") if isinstance(run.get("result"), Mapping) else {}
        generated = result.get("output") if isinstance(result, Mapping) else None
        if not isinstance(generated, str) and isinstance(result, Mapping):
            generated = result.get("text")
        if isinstance(generated, str) and generated:
            candidate["original_content_hash"] = content_fingerprint(generated)
        snapshot = (run.get("input") or {}).get("chapter_review_snapshot") if isinstance(run.get("input"), Mapping) else None
        if isinstance(snapshot, Mapping):
            candidate["source_review"] = {
                "run_id": str(snapshot.get("report_run_id") or ""),
                "report_fingerprint": str(snapshot.get("report_fingerprint") or ""),
                "chapter_revision_id": str(snapshot.get("chapter_revision_id") or ""),
                "body_hash": str(snapshot.get("body_hash") or ""),
                # B12：这次修稿的底稿是哪一份（候选就是候选，旧报告归一为已保存章体）。
                "source_kind": str(snapshot.get("source_kind") or "chapter_body"),
                "source_id": str(snapshot.get("source_id") or "") or None,
                "source_hash": str(snapshot.get("source_hash") or "") or None,
                "base_body_hash": str(snapshot.get("base_body_hash") or snapshot.get("body_hash") or ""),
            }
        return candidate

    def list_candidates(self, *, chapter_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM draft_candidates WHERE project_id = ?"
        params: list[Any] = [self.store.project_id]
        if chapter_id:
            query += " AND chapter_id = ?"
            params.append(chapter_id)
        if status:
            if status not in DRAFT_STATUSES:
                raise NarrativeError(f"unsupported draft status: {status}")
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC, id DESC"
        with self.store._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        candidates = [self._decode_candidate(row) for row in rows]
        current_fingerprints: dict[str, dict[str, str]] = {}
        for candidate in candidates:
            candidate["freshness"] = self._candidate_freshness(candidate, current_fingerprints)
        return candidates

    def reject_candidate(self, candidate_id: str) -> dict[str, Any]:
        candidate = self.get_candidate(candidate_id)
        if candidate["status"] != "staged":
            raise NarrativeError("only staged candidates can be rejected")
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE draft_candidates SET status = 'rejected', updated_at = ? WHERE id = ? AND project_id = ?",
                (_now(), candidate_id, self.store.project_id),
            )
        return self.get_candidate(candidate_id)

    def update_candidate_content(
        self,
        candidate_id: str,
        *,
        content: str,
        expected_content_hash: str,
        expected_revision_id: str,
    ) -> dict[str, Any]:
        if not isinstance(content, str):
            raise NarrativeError("draft candidate content must be a string")
        if not isinstance(expected_content_hash, str) or not expected_content_hash.strip():
            raise NarrativeError("expected candidate content hash is required")
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise NarrativeError("expected chapter revision is required")
        payload = {
            "content": content,
            "expected_content_hash": expected_content_hash,
            "expected_revision_id": expected_revision_id,
        }
        if len(_json(payload).encode("utf-8")) > MAX_DRAFT_CANDIDATE_REVIEW_BYTES:
            raise NarrativeError(
                "draft candidate update exceeds the 512 KiB request limit",
                code="request_too_large",
            )

        with self.store.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM draft_candidates WHERE id = ? AND project_id = ?",
                (candidate_id, self.store.project_id),
            ).fetchone()
            if row is None:
                raise NarrativeError("draft candidate not found")
            candidate = dict(row)
            if candidate["status"] != "staged":
                raise NarrativeError("only staged candidates can be edited")
            current_hash = content_fingerprint(str(candidate.get("content") or ""))
            if expected_content_hash != current_hash:
                raise NarrativeError(
                    "draft candidate changed since it was opened",
                    code="stale_result",
                )
            if expected_revision_id != str(candidate.get("base_revision_id") or ""):
                raise NarrativeError(
                    "draft candidate revision does not match the expected revision",
                    code="stale_result",
                )
            chapter = self.store.get_chapter(str(candidate.get("chapter_id") or ""))
            if chapter is None or str(chapter.get("current_revision_id") or "") != expected_revision_id:
                raise NarrativeError("draft candidate is stale for the current chapter revision", code="stale_result")
            freshness = self._candidate_freshness(candidate)
            if freshness.get("state") != "fresh":
                raise NarrativeError(
                    f"draft candidate is stale or cannot be verified: {freshness.get('reason', 'unknown')}",
                    code="stale_result",
                )
            updated = connection.execute(
                "UPDATE draft_candidates SET content = ?, updated_at = ?"
                " WHERE id = ? AND project_id = ? AND status = 'staged' AND base_revision_id = ? AND content = ?",
                (
                    content,
                    self._candidate_working_copy_timestamp(candidate),
                    candidate_id,
                    self.store.project_id,
                    expected_revision_id,
                    str(candidate.get("content") or ""),
                ),
            )
            if int(updated.rowcount or 0) != 1:
                raise NarrativeError("draft candidate changed while it was being edited", code="stale_result")
        return self.get_candidate(candidate_id)

    @staticmethod
    def _candidate_working_copy_timestamp(candidate: Mapping[str, Any]) -> str:
        created_at = str(candidate.get("created_at") or "")
        now = datetime.now(timezone.utc)
        try:
            created = datetime.fromisoformat(created_at)
        except ValueError:
            return now.isoformat(timespec="microseconds")
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if now <= created:
            now = created + timedelta(microseconds=1)
        return now.isoformat(timespec="microseconds")

    def apply_draft(
        self,
        candidate_id: str,
        *,
        adapter: Any,
        author: str = "author",
        expected_revision_id: str | None = None,
        expected_candidate_hash: str | None = None,
        author_message: str = "",
    ) -> dict[str, Any]:
        candidate = self.get_candidate(candidate_id)
        if candidate["status"] != "staged":
            raise NarrativeError("draft candidate is already resolved")
        freshness = candidate.get("freshness") or {"state": "unverifiable", "reason": "missing_freshness"}
        if freshness.get("state") != "fresh":
            if freshness.get("state") == "stale":
                with self.store._connect() as connection:
                    self._mark_candidate_stale(connection, candidate_id)
            raise NarrativeError(
                f"draft candidate is stale or cannot be verified: {freshness.get('reason', 'unknown')}",
                code="stale_result",
            )
        chapter = self._chapter(candidate["chapter_id"])
        candidate_content_hash = str(candidate.get("content_hash") or content_fingerprint(candidate["content"]))
        if expected_candidate_hash is not None and str(expected_candidate_hash) != candidate_content_hash:
            raise NarrativeError("draft candidate changed since preview", code="stale_result")
        if expected_revision_id is not None and str(expected_revision_id) != candidate["base_revision_id"]:
            raise NarrativeError("draft candidate revision does not match the expected revision", code="stale_result")
        if chapter["current_revision_id"] != candidate["base_revision_id"]:
            with self.store._connect() as connection:
                self._mark_candidate_stale(connection, candidate_id)
            raise NarrativeError("draft candidate is stale for the current chapter revision")

        def verify_context_before_write() -> None:
            latest = self.get_candidate(candidate_id)
            if latest["status"] != "staged":
                raise NarrativeError("draft candidate is already resolved")
            if str(latest.get("content_hash") or "") != candidate_content_hash:
                raise NarrativeError("draft candidate changed before writing", code="stale_result")
            latest_freshness = latest.get("freshness") or {
                "state": "unverifiable",
                "reason": "missing_freshness",
            }
            if latest_freshness.get("state") == "stale":
                raise NarrativeError(
                    f"draft candidate became stale before writing: {latest_freshness.get('reason', 'unknown')}",
                    code="stale_result",
                )
            if latest_freshness.get("state") != "fresh":
                raise NarrativeError(
                    "draft candidate became unverifiable before writing: "
                    f"{latest_freshness.get('reason', 'unknown')}",
                    code="stale_result",
                )

        def mark_candidate_applied(updated_chapter: Mapping[str, Any]) -> None:
            with self.store._connect() as connection:
                self._mark_candidate_applied(
                    connection,
                    candidate_id,
                    str(updated_chapter["current_revision_id"]),
                    str(author_message or "").strip(),
                    str(candidate.get("content") or ""),
                )

        try:
            updated = adapter.update(
                candidate["chapter_id"],
                expected_revision_id=candidate["base_revision_id"],
                expected_content_fingerprint=str(chapter.get("content_hash") or ""),
                pre_write_check=verify_context_before_write,
                after_update=mark_candidate_applied,
                content=candidate["content"],
                content_supplied=True,
                author=author,
                operation_id=f"draft-candidate:{candidate_id}",
            )
        except NarrativeError as exc:
            if exc.code == "stale_result" and "became stale before writing" in str(exc):
                with self.store._connect() as connection:
                    self._mark_candidate_stale(connection, candidate_id)
            raise
        except (StoryStateError, OSError, ValueError) as exc:
            if "revision conflict" in str(exc) or "content fingerprint conflict" in str(exc):
                with self.store._connect() as connection:
                    self._mark_candidate_stale(connection, candidate_id)
                raise NarrativeError("draft candidate is stale for the current chapter revision") from exc
            raise
        if updated is None:
            with self.store._connect() as connection:
                self._mark_candidate_stale(connection, candidate_id)
            raise NarrativeError("draft candidate chapter is no longer available", code="stale_result")
        return {"draft": self.get_candidate(candidate_id), "chapter": updated}

    # 预检（`get_candidate` 看 `status == 'staged'`）挡不住"预检之后、落笔之前"那一段：
    # 并发的另一个写者若已经落了终态，不带条件的写法就会把赢家的 `applied` 改回 `stale`，
    # 行里却还留着赢家的 `applied_revision_id` —— 一处自相矛盾的终态（实测两判据皆红）。
    # 所以两条落笔都只允许从 `staged` 走一次，改到 0 行就报"已经定过了"，不静默回写。
    def _mark_candidate_stale(self, connection: Any, candidate_id: str) -> None:
        stale = connection.execute(
            "UPDATE draft_candidates SET status = 'stale', updated_at = ?"
            " WHERE id = ? AND project_id = ? AND status = 'staged'",
            (_now(), candidate_id, self.store.project_id),
        )
        if int(stale.rowcount or 0) == 0:
            raise NarrativeError("draft candidate is already resolved")

    def _mark_candidate_applied(
        self,
        connection: Any,
        candidate_id: str,
        applied_revision_id: str,
        author_message: str,
        expected_content: str,
    ) -> None:
        applied = connection.execute(
            "UPDATE draft_candidates SET status = 'applied', applied_revision_id = ?, author_message = ?,"
            " updated_at = ? WHERE id = ? AND project_id = ? AND status = 'staged' AND content = ?",
            (applied_revision_id, author_message, _now(), candidate_id, self.store.project_id, expected_content),
        )
        if int(applied.rowcount or 0) == 0:
            raise NarrativeError("draft candidate is already resolved")

    def _chapter_content(self, chapter: Mapping[str, Any]) -> str | None:
        raw = str(chapter.get("note_path") or "").replace("\\", "/")
        path = PurePosixPath(raw)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            return None
        full = (self.notes_root / path.as_posix()).resolve()
        if self.notes_root not in full.parents:
            return None
        try:
            return full.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None

    def _ordered_delivery_chapters(self) -> list[dict[str, Any]]:
        # 顺序归一处管：`StoryStateStore.chapter_sequence`（note_path 的自然序）。
        # 这里以前自己排一遍 —— 两处口径迟早分叉，而分叉的方向是"投递交付的顺序"与
        # "送给模型的前文顺序"不是同一个顺序。
        return self.store.chapter_sequence()

    def _delivery_chapters(self, chapter_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
        """全部章节，或作者点名的那几章（保持稿件顺序）。

        投稿/给编辑常常只要一卷或一章。选章导出必须**拒绝**不属于本项目的 id，
        而不是静默导出别的 —— 那会让作者以为交出去的是自己选的那几章。
        """

        ordered = self._ordered_delivery_chapters()
        if chapter_ids is None:
            return ordered
        wanted = [str(item).strip() for item in chapter_ids if str(item).strip()]
        if not wanted:
            return ordered
        by_id = {str(row["id"]): row for row in ordered}
        missing = [chapter_id for chapter_id in wanted if chapter_id not in by_id]
        if missing:
            raise NarrativeError(
                "delivery chapter is not in this project: " + ", ".join(sorted(missing)),
                code="chapter_not_found",
            )
        keep = set(wanted)
        return [row for row in ordered if str(row["id"]) in keep]

    def _delivery_workflow_issues(self) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        blocking_rows: list[Any] = []
        staged_candidate_ids: list[str] = []
        with self.store._connect() as connection:
            if self.store._table_exists(connection, "story_findings"):
                finding_query = """
                    SELECT f.id, f.audit_id, f.message, f.severity
                    FROM story_findings f
                    LEFT JOIN story_audits a ON a.id = f.audit_id AND a.project_id = f.project_id
                    WHERE f.project_id = ? AND f.status = 'active' AND f.severity = 'error'
                """
                if self.store._table_exists(connection, "story_waivers"):
                    finding_query += """
                      AND NOT EXISTS (
                          SELECT 1 FROM story_waivers w
                          WHERE w.project_id = f.project_id AND w.finding_id = f.id
                            AND (a.input_fingerprint IS NULL OR w.input_fingerprint = a.input_fingerprint)
                      )
                """
                finding_query += " ORDER BY f.id"
                blocking_rows = connection.execute(finding_query, (self.store.project_id,)).fetchall()
            if self.store._table_exists(connection, "narrative_runs"):
                rows = connection.execute(
                    "SELECT id, status FROM narrative_runs WHERE project_id = ? AND status IN ('outcome_unknown', 'stale')",
                    (self.store.project_id,),
                ).fetchall()
                for row in rows:
                    issues.append({"code": "stale_result", "run_id": row["id"], "status": row["status"]})
            if self.store._table_exists(connection, "draft_candidates"):
                rows = connection.execute(
                    "SELECT id FROM draft_candidates WHERE project_id = ? AND status = 'staged'",
                    (self.store.project_id,),
                ).fetchall()
                for row in rows:
                    staged_candidate_ids.append(str(row["id"]))
        if blocking_rows:
            from .story_review import ReviewService

            review = ReviewService(self.store, notes_root=self.notes_root)
            audit_freshness: dict[str, bool] = {}
            for row in blocking_rows:
                audit_id = str(row["audit_id"] or "")
                if audit_id not in audit_freshness:
                    audit = review.get_audit(audit_id) if audit_id else None
                    audit_freshness[audit_id] = bool(
                        audit and audit.get("freshness", {}).get("state") == "fresh"
                    )
                if not audit_freshness[audit_id]:
                    continue
                issues.append({"code": "blocking_finding", "finding_id": row["id"], "message": row["message"]})
        for candidate_id in staged_candidate_ids:
            candidate = self.get_candidate(candidate_id)
            freshness = candidate.get("freshness") or {"state": "unverifiable", "reason": "missing_freshness"}
            if freshness.get("state") != "fresh":
                issues.append(
                    {
                        "code": "stale_result",
                        "candidate_id": candidate_id,
                        "chapter_id": candidate.get("chapter_id"),
                        "freshness": freshness,
                    }
                )
        return issues

    def preview_delivery(
        self,
        *,
        format: str = "markdown",
        chapter_ids: Iterable[str] | None = None,
        allow_drafts: bool = False,
    ) -> dict[str, Any]:
        format = str(format or "").strip().lower()
        if format not in DELIVERY_FORMATS:
            raise NarrativeError(f"unsupported delivery format: {format}")
        chapters = self._delivery_chapters(chapter_ids)
        issues: list[dict[str, Any]] = self._delivery_workflow_issues()
        pending_proposals = self.store.list_proposals(status="pending")
        warnings: list[dict[str, Any]] = (
            [{"code": "pending_proposals", "count": len(pending_proposals)}]
            if pending_proposals
            else []
        )
        for chapter in chapters:
            if chapter["status"] != "completed":
                issue = {"code": "chapter_not_completed", "chapter_id": chapter["id"], "status": chapter["status"]}
                if allow_drafts:
                    warnings.append(issue)
                else:
                    issues.append(issue)
            if self._chapter_content(chapter) is None:
                issues.append({"code": "chapter_content_missing", "chapter_id": chapter["id"], "note_path": chapter["note_path"]})
        if not chapters:
            issues.append({"code": "no_chapters", "message": "至少需要一章才能交付"})
        return {
            "status": "ready" if not issues else "blocked",
            "format": format,
            "allow_drafts": bool(allow_drafts),
            "chapters": chapters,
            "issues": issues,
            "chapter_count": len(chapters),
            "preflight": {"blocking": issues, "warnings": warnings},
            "chapter_order": [chapter["note_path"] for chapter in chapters],
            "manifest": {
                "project_id": self.store.project_id,
                "chapters": [
                    {
                        "id": chapter["id"],
                        "note_path": chapter["note_path"],
                        "revision_id": chapter["current_revision_id"],
                        "status": chapter["status"],
                    }
                    for chapter in chapters
                ],
            },
            "artifact_id": None,
        }

    @staticmethod
    def _load_validated_cover(notes_root: Path | None, cover_path: str | None) -> tuple[bytes, str, str] | None:
        raw = str(cover_path or "").strip()
        if not raw:
            return None
        if notes_root is None:
            raise NarrativeError("无法定位项目目录以读取封面图。")
        if "\x00" in raw or raw.startswith("/") or raw.startswith("\\") or (len(raw) >= 2 and raw[1] == ":"):
            raise NarrativeError("封面路径必须是项目内的相对路径。", code="invalid_cover_path")
        normalized = raw.replace("\\", "/")
        parts = [p for p in normalized.split("/") if p]
        if any(p == ".." for p in parts):
            raise NarrativeError("封面路径不允许包含上级目录跳转。", code="invalid_cover_path")
        root_resolved = Path(notes_root).expanduser().resolve()
        candidate = root_resolved.joinpath(*parts)
        # Refuse symlinks anywhere along the relative cover path.
        cursor = root_resolved
        for part in parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise NarrativeError("封面路径不允许使用符号链接。", code="invalid_cover_path")
        resolved = candidate.resolve()
        if root_resolved not in resolved.parents or not resolved.is_file():
            raise NarrativeError("封面图片不存在或越界。", code="invalid_cover_path")
        size = resolved.stat().st_size
        if size > 5 * 1024 * 1024:
            raise NarrativeError("封面图片不能超过 5 MiB。", code="cover_too_large")
        data = resolved.read_bytes()
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return data, "png", "image/png"
        if data.startswith(b"\xff\xd8\xff"):
            return data, "jpg", "image/jpeg"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return data, "webp", "image/webp"
        raise NarrativeError("封面图片仅支持有效的 PNG、JPEG 或 WebP 文件。", code="invalid_cover_format")

    @staticmethod
    def _render_epub(
        title: str,
        chapters: list[tuple[str, str]],
        *,
        author: str = "",
        description: str = "",
        language: str = "zh-CN",
        cover: tuple[bytes, str, str] | None = None,
    ) -> bytes:
        """最小 EPUB 3（含出版元数据、CSS、导航与可选封面图）。

        **`mimetype` 必须是第一个条目且不压缩** —— 这是 EPUB 规范的硬要求，
        写错则所有阅读器拒收。所以它单独 `writestr` 且 `ZIP_STORED`。
        """
        from datetime import datetime, timezone

        modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lang = (language or "zh-CN").strip() or "zh-CN"
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                zipfile.ZipInfo("mimetype"),
                "application/epub+zip",
                compress_type=zipfile.ZIP_STORED,
            )
            archive.writestr(
                "META-INF/container.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                '<rootfiles><rootfile full-path="OEBPS/content.opf" '
                'media-type="application/oebps-package+xml"/></rootfiles></container>',
            )
            archive.writestr(
                "OEBPS/style.css",
                "body { font-family: serif; line-height: 1.8; margin: 1.2em; }\n"
                "h1, h2 { text-align: center; margin: 1.4em 0 1em; }\n"
                "p { text-indent: 2em; margin: 0.45em 0; }\n"
                ".cover { text-align: center; margin: 0; padding: 0; }\n"
                ".cover img { max-width: 100%; height: auto; }\n",
            )
            items: list[str] = [
                '<item id="style" href="style.css" media-type="text/css"/>',
            ]
            spine: list[str] = []
            nav_entries: list[str] = []

            if cover is not None:
                cover_bytes, cover_ext, cover_mime = cover
                cover_name = f"cover.{cover_ext}"
                archive.writestr(f"OEBPS/{cover_name}", cover_bytes)
                archive.writestr(
                    "OEBPS/cover.xhtml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    f'<html xmlns="http://www.w3.org/1999/xhtml" lang="{html_escape(lang)}">'
                    f'<head><title>{html_escape(title)}</title>'
                    '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
                    f'<body class="cover"><img src="{cover_name}" alt="{html_escape(title)}"/></body></html>',
                )
                items.append(
                    f'<item id="cover-image" href="{cover_name}" media-type="{cover_mime}" properties="cover-image"/>'
                )
                items.append(
                    '<item id="cover-page" href="cover.xhtml" media-type="application/xhtml+xml"/>'
                )
                spine.append('<itemref idref="cover-page"/>')

            for index, (chapter_title, content) in enumerate(chapters, start=1):
                name = f"chapter-{index}.xhtml"
                body = "".join(
                    f"<p>{html_escape(paragraph)}</p>"
                    for paragraph in content.split("\n")
                    if paragraph.strip()
                )
                archive.writestr(
                    f"OEBPS/{name}",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    f'<html xmlns="http://www.w3.org/1999/xhtml" lang="{html_escape(lang)}">'
                    f"<head><title>{html_escape(chapter_title)}</title>"
                    '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
                    f"<body><h2>{html_escape(chapter_title)}</h2>{body}</body></html>",
                )
                items.append(
                    f'<item id="chapter{index}" href="{name}" media-type="application/xhtml+xml"/>'
                )
                spine.append(f'<itemref idref="chapter{index}"/>')
                nav_entries.append(
                    f'<li><a href="{name}">{html_escape(chapter_title)}</a></li>'
                )
            archive.writestr(
                "OEBPS/nav.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<html xmlns="http://www.w3.org/1999/xhtml" '
                f'xmlns:epub="http://www.idpf.org/2007/ops" lang="{html_escape(lang)}">'
                f"<head><title>{html_escape(title)}</title></head>"
                '<body><nav epub:type="toc" id="toc">'
                f"<h1>{html_escape(title)}</h1><ol>{''.join(nav_entries)}</ol>"
                "</nav></body></html>",
            )
            items.append(
                '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
            )
            meta_extras = ""
            if author.strip():
                meta_extras += f"<dc:creator>{html_escape(author.strip())}</dc:creator>"
            if description.strip():
                meta_extras += f"<dc:description>{html_escape(description.strip())}</dc:description>"
            archive.writestr(
                "OEBPS/content.opf",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
                '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                f'<dc:identifier id="bookid">urn:uuid:{uuid.uuid4()}</dc:identifier>'
                f"<dc:title>{html_escape(title)}</dc:title>"
                f"<dc:language>{html_escape(lang)}</dc:language>"
                f"{meta_extras}"
                f'<meta property="dcterms:modified">{modified}</meta>'
                "</metadata>"
                f'<manifest>{"".join(items)}</manifest>'
                f'<spine>{"".join(spine)}</spine></package>',
            )
        return buffer.getvalue()

    @staticmethod
    def _render_docx(
        title: str,
        chapters: list[tuple[str, str]],
        *,
        author: str = "",
        description: str = "",
        language: str = "zh-CN",
        cover: tuple[bytes, str, str] | None = None,
    ) -> bytes:
        """最小 OOXML（含 core.xml、扉页、Heading1、分页与可选封面图）。"""
        from datetime import datetime, timezone

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def paragraph(
            text: str,
            *,
            bold: bool = False,
            size: int = 24,
            style: str = "",
            page_break_before: bool = False,
        ) -> str:
            run_props = f'<w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr>' if bold else f'<w:rPr><w:sz w:val="{size}"/></w:rPr>'
            ppr = ""
            if style or page_break_before:
                ppr = "<w:pPr>"
                if style:
                    ppr += f'<w:pStyle w:val="{style}"/>'
                if page_break_before:
                    ppr += "<w:pageBreakBefore/>"
                ppr += "</w:pPr>"
            return (
                "<w:p>" + ppr + "<w:r>" + run_props
                + f'<w:t xml:space="preserve">{html_escape(text)}</w:t></w:r></w:p>'
            )

        body: list[str] = []
        extra_doc_rels = ""
        extra_content_types = ""
        if cover is not None:
            _cover_bytes, cover_ext, cover_mime = cover
            cover_file = f"cover.{cover_ext}"
            extra_content_types += f'<Default Extension="{cover_ext}" ContentType="{cover_mime}"/>'
            extra_doc_rels += (
                '<Relationship Id="rId2" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                f'Target="media/{cover_file}"/>'
            )
            body.append(
                "<w:p><w:r><w:drawing>"
                '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
                'distT="0" distB="0" distL="0" distR="0">'
                '<wp:extent cx="4572000" cy="6096000"/>'
                '<wp:docPr id="1" name="Cover"/>'
                '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                '<pic:nvPicPr><pic:cNvPr id="0" name="cover"/><pic:cNvPicPr/></pic:nvPicPr>'
                '<pic:blipFill>'
                '<a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="rId2"/>'
                '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="4572000" cy="6096000"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                "</pic:pic></a:graphicData></a:graphic></wp:inline>"
                "</w:drawing></w:r></w:p>"
            )

        # 扉页：书名 + 可选作者 + 可选简介
        body.append(paragraph(title, bold=True, size=36, style="Title"))
        if author.strip():
            body.append(paragraph(f"作者：{author.strip()}", size=24))
        if description.strip():
            body.append(paragraph(description.strip(), size=22))

        for index, (chapter_title, content) in enumerate(chapters):
            body.append(
                paragraph(
                    chapter_title,
                    bold=True,
                    size=28,
                    style="Heading1",
                    page_break_before=True if (index > 0 or author.strip() or description.strip() or cover is not None) else False,
                )
            )
            for line in content.split("\n"):
                if line.strip():
                    body.append(paragraph(line))

        document = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body>{"".join(body)}</w:body></w:document>'
        )
        styles = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
            '<w:name w:val="Normal"/></w:style>'
            '<w:style w:type="paragraph" w:styleId="Title">'
            '<w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
            '<w:pPr><w:spacing w:before="240" w:after="240"/></w:pPr>'
            '<w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:styleId="Heading1">'
            '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
            '<w:pPr><w:outlineLvl w:val="0"/><w:spacing w:before="240" w:after="120"/></w:pPr>'
            '<w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>'
            "</w:styles>"
        )
        core_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{html_escape(title)}</dc:title>"
            f"<dc:creator>{html_escape(author.strip())}</dc:creator>"
            f"<dc:description>{html_escape(description.strip())}</dc:description>"
            f"<dc:language>{html_escape((language or 'zh-CN').strip() or 'zh-CN')}</dc:language>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:modified>'
            "</cp:coreProperties>"
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f"{extra_content_types}"
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            "</Types>"
        )
        rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            "</Relationships>"
        )
        document_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            f"{extra_doc_rels}"
            "</Relationships>"
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", content_types)
            archive.writestr("_rels/.rels", rels)
            archive.writestr("docProps/core.xml", core_xml)
            archive.writestr("word/document.xml", document)
            archive.writestr("word/styles.xml", styles)
            archive.writestr("word/_rels/document.xml.rels", document_rels)
            if cover is not None:
                archive.writestr(f"word/media/cover.{cover[1]}", cover[0])
        return buffer.getvalue()

    def _render_delivery(
        self,
        preview: Mapping[str, Any],
        *,
        title: str,
        chapter_contents: Mapping[str, str] | None = None,
        author: str = "",
        description: str = "",
        language: str = "zh-CN",
        cover: tuple[bytes, str, str] | None = None,
    ) -> tuple[str | bytes, str]:
        """渲染交付产物。文本格式返回 `str`，二进制格式（epub/docx）返回 `bytes`。"""
        resolved: list[tuple[str, str]] = []
        for chapter in preview["chapters"]:
            if chapter_contents is None:
                content = self._chapter_content(chapter) or ""
            else:
                content = chapter_contents.get(str(chapter["id"]), "")
            resolved.append((str(chapter["title"]), content))

        if preview["format"] == "epub":
            return (
                self._render_epub(
                    title,
                    resolved,
                    author=author,
                    description=description,
                    language=language,
                    cover=cover,
                ),
                "application/epub+zip",
            )
        if preview["format"] == "docx":
            return (
                self._render_docx(
                    title,
                    resolved,
                    author=author,
                    description=description,
                    language=language,
                    cover=cover,
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )

        parts: list[str] = []
        for chapter_title, content in resolved:
            if preview["format"] == "markdown":
                parts.append(f"## {chapter_title}\n\n{content.rstrip()}\n")
            elif preview["format"] == "txt":
                parts.append(f"{chapter_title}\n\n{content.rstrip()}\n")
            else:
                escaped = html_escape(content).replace("\n", "<br>\n")
                parts.append(f"<article><h2>{html_escape(chapter_title)}</h2><p>{escaped}</p></article>")
        if preview["format"] == "markdown":
            return f"# {title}\n\n" + "\n".join(parts), "text/markdown; charset=utf-8"
        if preview["format"] == "txt":
            header = f"{title}\n"
            if author.strip():
                header += f"作者：{author.strip()}\n"
            if description.strip():
                header += f"\n{description.strip()}\n"
            return header + "\n" + "\n".join(parts), "text/plain; charset=utf-8"
        body = "\n".join(parts)
        return (
            "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            f"<title>{html_escape(title)}</title><style>body{{max-width:760px;margin:40px auto;padding:0 20px;line-height:1.8;font-family:system-ui,sans-serif}}article{{margin:0 0 3rem}}</style>"
            f"</head><body><h1>{html_escape(title)}</h1>{body}</body></html>",
            "text/html; charset=utf-8",
        )

    def create_delivery(
        self,
        *,
        format: str = "markdown",
        title: str | None = None,
        source_story_commit_id: str | None = None,
        chapter_ids: Iterable[str] | None = None,
        author: str = "",
        description: str = "",
        language: str = "zh-CN",
        cover_path: str | None = None,
        allow_drafts: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        meta = dict(metadata or {})
        resolved_author = str(author or meta.get("author") or "").strip()[:200]
        resolved_description = str(description or meta.get("description") or "").strip()[:2000]
        resolved_language = str(language or meta.get("language") or "zh-CN").strip()[:32] or "zh-CN"
        resolved_cover_path = str(cover_path if cover_path is not None else (meta.get("cover_path") or "")).strip() or None
        cover = self._load_validated_cover(self.notes_root, resolved_cover_path)

        preview = self.preview_delivery(
            format=format,
            chapter_ids=chapter_ids,
            allow_drafts=allow_drafts,
        )
        if preview["status"] != "ready":
            raise NarrativeError("delivery preflight blocked")
        chapters = list(preview["chapters"])
        current_chapters = self._delivery_chapters(chapter_ids)
        snapshot_shape = lambda rows: [
            (
                str(row["id"]),
                str(row["note_path"]),
                str(row["current_revision_id"]),
                str(row.get("title") or ""),
                str(row.get("status") or ""),
            )
            for row in rows
        ]
        if snapshot_shape(chapters) != snapshot_shape(current_chapters):
            raise NarrativeError("delivery sources changed during generation", code="stale_result")
        chapter_contents: dict[str, str] = {}
        content_fingerprints: dict[str, str] = {}
        for chapter in chapters:
            content = self._chapter_content(chapter)
            if content is None:
                raise NarrativeError("delivery source content became unavailable", code="stale_result")
            chapter_id = str(chapter["id"])
            chapter_contents[chapter_id] = content
            content_fingerprints[chapter_id] = content_fingerprint(content)
        project = self.store.get_project()
        resolved_title = str(title or meta.get("title") or project.get("name") or "未命名小说").strip()
        content, mime = self._render_delivery(
            preview,
            title=resolved_title,
            chapter_contents=chapter_contents,
            author=resolved_author,
            description=resolved_description,
            language=resolved_language,
            cover=cover,
        )
        extension = DELIVERY_EXTENSIONS[preview["format"]]
        destination_root = delivery_root(self.store.vault_root, self.store.project_id)
        destination_root.mkdir(parents=True, exist_ok=True)
        artifact_id = f"delivery_{uuid.uuid4().hex}"
        destination = destination_root / f"{artifact_id}{extension}"
        # epub/docx 是二进制 ZIP：`write_text` 会把它们写坏（2026-11-24 创作者缺失功能 1）。
        if isinstance(content, bytes):
            destination.write_bytes(content)
        else:
            destination.write_text(content, encoding="utf-8", newline="")
        manifest = {
            "project_id": self.store.project_id,
            "title": resolved_title,
            "author": resolved_author,
            "description": resolved_description,
            "language": resolved_language,
            "cover_path": resolved_cover_path,
            "format": preview["format"],
            "mime": mime,
            "chapters": [chapter["id"] for chapter in preview["chapters"]],
            "chapter_order": preview["chapter_order"],
            "revisions": {chapter["id"]: chapter["current_revision_id"] for chapter in preview["chapters"]},
            "chapter_metadata": {
                str(chapter["id"]): {
                    "title": str(chapter.get("title") or ""),
                    "status": str(chapter.get("status") or ""),
                }
                for chapter in preview["chapters"]
            },
            "content_fingerprints": content_fingerprints,
            "source_story_commit_id": source_story_commit_id,
        }
        now = _now()
        with self.store._connect() as connection:
            connection.execute(
                """
                INSERT INTO delivery_artifacts
                (id, project_id, source_story_commit_id, chapter_order_json,
                 included_chapter_ids_json, metadata_json, format, preflight_json,
                 manifest_json, status, artifact_path, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'generated', ?, ?, ?)
                """,
                (
                    artifact_id,
                    self.store.project_id,
                    source_story_commit_id,
                    _json([chapter["note_path"] for chapter in preview["chapters"]]),
                    _json([chapter["id"] for chapter in preview["chapters"]]),
                    _json({
                        "title": resolved_title,
                        "author": resolved_author,
                        "description": resolved_description,
                        "language": resolved_language,
                        "cover_path": resolved_cover_path,
                    }),
                    preview["format"],
                    _json(preview),
                    _json(manifest),
                    # 存相对 vault 根的路径：绝对路径会随 vault 搬家而失效，
                    # 而文件其实好好躺在新的交付目录里（P0-2）。
                    relative_delivery_path(self.store.project_id, destination.name),
                    now,
                    now,
                ),
            )
        artifact = self.get_delivery(artifact_id)
        artifact["artifact_id"] = artifact_id
        artifact["preflight"] = preview["preflight"]
        artifact["chapter_order"] = preview["chapter_order"]
        return artifact

    def get_delivery(self, artifact_id: str) -> dict[str, Any]:
        with self.store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM delivery_artifacts WHERE id = ? AND project_id = ?",
                (artifact_id, self.store.project_id),
            ).fetchone()
        if row is None:
            raise NarrativeError("delivery artifact not found", code="delivery_artifact_not_found")
        artifact = self._decode_delivery(row)
        self._resolve_delivery_artifact(artifact)
        artifact["freshness"] = self._delivery_freshness(artifact)
        return artifact

    def list_deliveries(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM delivery_artifacts WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                (self.store.project_id, max(1, min(200, int(limit)))),
            ).fetchall()
        current_snapshot = self._current_delivery_snapshot()
        artifacts = [self._decode_delivery(row) for row in rows]
        for artifact in artifacts:
            # P1（2026-11-25）：列表不端 `preflight` —— 界面不读它，而它占单行 80%
            # （真实 vault：单行 10,511B，其中 preflight 8,395B）。详情接口仍保留它，
            # 那是「这份交付当时为什么能生成」的证据。
            artifact.pop("preflight", None)
            self._resolve_delivery_artifact(artifact)
            artifact["freshness"] = self._delivery_freshness(artifact, current_snapshot)
            # 作者看得懂的两格（Figma 205：`决裂之后.md` / `41 KB`）：文件名与字节数。
            # 路径本身仍不出接口 —— 下载走 `/download`，界面不需要也不该拿到磁盘位置。
            path = Path(str(artifact.get("artifact_path") or ""))
            artifact["file_name"] = path.name
            try:
                artifact["byte_size"] = path.stat().st_size if path.is_file() else None
            except OSError:
                artifact["byte_size"] = None
        return artifacts

    def _resolve_delivery_artifact(self, artifact: dict[str, Any]) -> None:
        """把库里存的相对路径换成绝对路径，并说明文件到底在不在。

        解析不到时**原样留着存的值** —— 让下载路由去报"文件不在"，
        而不是在这里编一个不存在的路径。`has_file` 是界面唯一该读的那一格。
        """

        stored = artifact.get("artifact_path")
        resolved = resolve_delivery_path(self.store.vault_root, self.store.project_id, stored)
        artifact["has_file"] = resolved is not None
        if resolved is not None:
            artifact["artifact_path"] = str(resolved)

    def _current_delivery_snapshot(self) -> tuple[list[dict[str, Any]], dict[str, str | None]]:
        chapters = self._ordered_delivery_chapters()
        fingerprints: dict[str, str | None] = {}
        for chapter in chapters:
            content = self._chapter_content(chapter)
            fingerprints[str(chapter["id"])] = content_fingerprint(content) if content is not None else None
        return chapters, fingerprints

    def _delivery_freshness(
        self,
        artifact: Mapping[str, Any],
        current_snapshot: tuple[list[dict[str, Any]], dict[str, str | None]] | None = None,
    ) -> dict[str, str]:
        # 文件不在磁盘上时，"与当前稿件一致"这句话没有意义 —— 以前这里从不看文件，
        # 于是删掉产物之后 freshness 仍报 fresh（P0-2 实测）。
        if artifact.get("has_file") is False:
            return {"state": "unverifiable", "reason": "artifact_file_missing"}
        manifest = artifact.get("manifest") if isinstance(artifact.get("manifest"), Mapping) else {}
        chapters, current_fingerprints = current_snapshot or self._current_delivery_snapshot()
        current_ids = [str(chapter["id"]) for chapter in chapters]
        recorded_ids = manifest.get("chapters")
        if not isinstance(recorded_ids, list):
            return {"state": "unverifiable", "reason": "legacy_manifest_missing_chapters"}
        if [str(item) for item in recorded_ids] != current_ids:
            return {"state": "stale", "reason": "chapter_set_changed"}

        current_order = [str(chapter["note_path"]) for chapter in chapters]
        if list(artifact.get("chapter_order") or []) != current_order:
            return {"state": "stale", "reason": "chapter_order_changed"}

        recorded_revisions = manifest.get("revisions")
        if not isinstance(recorded_revisions, Mapping):
            return {"state": "unverifiable", "reason": "legacy_manifest_missing_revisions"}
        current_revisions = {str(chapter["id"]): str(chapter["current_revision_id"]) for chapter in chapters}
        if {str(key): str(value) for key, value in recorded_revisions.items()} != current_revisions:
            return {"state": "stale", "reason": "chapter_revision_changed"}

        recorded_metadata = manifest.get("chapter_metadata")
        if not isinstance(recorded_metadata, Mapping):
            return {"state": "unverifiable", "reason": "legacy_manifest_missing_chapter_metadata"}
        current_metadata = {
            str(chapter["id"]): {
                "title": str(chapter.get("title") or ""),
                "status": str(chapter.get("status") or ""),
            }
            for chapter in chapters
        }
        normalized_metadata = {
            str(key): {
                "title": str(value.get("title") or ""),
                "status": str(value.get("status") or ""),
            }
            for key, value in recorded_metadata.items()
            if isinstance(value, Mapping)
        }
        if normalized_metadata != current_metadata:
            return {"state": "stale", "reason": "chapter_metadata_changed"}

        recorded_fingerprints = manifest.get("content_fingerprints")
        if not isinstance(recorded_fingerprints, Mapping):
            return {"state": "unverifiable", "reason": "legacy_manifest_missing_content_fingerprints"}
        for chapter_id in current_ids:
            current = current_fingerprints.get(chapter_id)
            if current is None:
                return {"state": "stale", "reason": "chapter_content_unavailable"}
            if str(recorded_fingerprints.get(chapter_id) or "") != current:
                return {"state": "stale", "reason": "content_changed"}
        return {"state": "fresh", "reason": ""}

    def snapshot(self) -> dict[str, list[dict[str, Any]]]:
        """Return narrative rows for Story Commit and backup integrations."""
        tables = ("card_sets", "story_cards", "narrative_runs", "draft_candidates", "setting_candidates", "delivery_artifacts")
        snapshot: dict[str, list[dict[str, Any]]] = {}
        with self.store._connect() as connection:
            for table in tables:
                exists = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
                ).fetchone()
                if exists is None:
                    snapshot[table] = []
                    continue
                rows = connection.execute(f"SELECT * FROM {table} WHERE project_id = ?", (self.store.project_id,)).fetchall()
                snapshot[table] = [dict(row) for row in rows]
        return snapshot

    def restore_snapshot(self, connection: Any, snapshot: Mapping[str, Any] | None) -> None:
        """Restore narrative rows inside an existing Story Commit transaction."""
        tables = ("narrative_runs", "draft_candidates", "setting_candidates", "story_cards", "card_sets", "delivery_artifacts")
        for table in tables:
            if self.store._table_exists(connection, table):
                connection.execute(f"DELETE FROM {table} WHERE project_id = ?", (self.store.project_id,))
        snapshot = snapshot or {}
        rows_by_table = {table: snapshot.get(table, []) or [] for table in tables}
        for table in ("card_sets", "story_cards", "narrative_runs", "draft_candidates", "setting_candidates", "delivery_artifacts"):
            if not rows_by_table[table] or not self.store._table_exists(connection, table):
                continue
            for row in rows_by_table[table]:
                if row.get("project_id") != self.store.project_id:
                    raise NarrativeError("commit contains a cross-project narrative row")
                columns = [
                    column[1]
                    for column in connection.execute(f"PRAGMA table_info({table})").fetchall()
                    if column[1] in row
                ]
                if not columns:
                    continue
                placeholders = ", ".join("?" for _ in columns)
                connection.execute(
                    f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                    [row[column] for column in columns],
                )
