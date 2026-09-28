"""Author-controlled narrative director state and delivery artifacts.

The existing durable job queue is intentionally generic.  This module adds
the story-specific state around it: a deterministic, reviewable card set,
revision-bound narrative runs, staged draft candidates, and a small delivery
boundary.  Nothing in this module changes a chapter until the author applies
an explicitly staged candidate.
"""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape as html_escape
import hashlib
import json
from pathlib import Path, PurePosixPath
import random
import re
import uuid
from typing import Any, Iterable, Mapping

from .story_jobs import DurableJobService, JobError
from .story_documents import content_fingerprint
from .story_knowledge import sync_story_record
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
SETTING_CANDIDATE_STATUSES = {"staged", "applied", "rejected", "stale"}
NARRATIVE_KINDS = {"setting", "direction", "outline", "draft", "review"}
NARRATIVE_STATUSES = {"queued", "running", "succeeded", "failed", "canceled", "outcome_unknown", "stale"}
DRAFT_STATUSES = {"staged", "applied", "rejected", "stale"}
DELIVERY_FORMATS = {"markdown", "html"}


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


class NarrativeError(StoryStateError):
    """Raised when a narrative workflow crosses an author or revision gate."""

    def __init__(self, message: str, code: str | None = None) -> None:
        self.code = code or self._code_for(message)
        super().__init__(message)

    @staticmethod
    def _code_for(message: str) -> str:
        text = str(message).lower()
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
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        with self.store._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS card_sets (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    chapter_id TEXT NOT NULL,
                    chapter_revision_id TEXT NOT NULL,
                    contract_revision_id TEXT NOT NULL,
                    story_commit_id TEXT,
                    context_fingerprint TEXT NOT NULL,
                    input_fingerprint TEXT NOT NULL,
                    idempotency_key TEXT,
                    context_manifest_json TEXT NOT NULL DEFAULT '{}',
                    seed INTEGER NOT NULL,
                    count INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    selected_card_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS story_cards (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    card_set_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    premise TEXT NOT NULL,
                    instruction TEXT NOT NULL,
                    beats_json TEXT NOT NULL DEFAULT '[]',
                    entity_impacts_json TEXT NOT NULL DEFAULT '[]',
                    thread_impacts_json TEXT NOT NULL DEFAULT '[]',
                    continuity_risks_json TEXT NOT NULL DEFAULT '[]',
                    position INTEGER NOT NULL,
                    locked INTEGER NOT NULL DEFAULT 0,
                    author_notes TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS narrative_runs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    chapter_id TEXT NOT NULL,
                    card_set_id TEXT,
                    selected_card_id TEXT,
                    kind TEXT NOT NULL,
                    job_id TEXT,
                    idempotency_key TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    context_manifest_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT,
                    error_json TEXT,
                    input_fingerprint TEXT NOT NULL,
                    context_fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS draft_candidates (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    chapter_id TEXT NOT NULL,
                    narrative_run_id TEXT NOT NULL,
                    base_revision_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    risks_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL,
                    applied_revision_id TEXT,
                    author_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS delivery_artifacts (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    source_story_commit_id TEXT,
                    chapter_order_json TEXT NOT NULL,
                    included_chapter_ids_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    format TEXT NOT NULL,
                    preflight_json TEXT NOT NULL,
                    manifest_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    artifact_path TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS setting_candidates (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    narrative_run_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    risks_json TEXT NOT NULL DEFAULT '[]',
                    context_fingerprint TEXT NOT NULL,
                    input_fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    applied_entity_id TEXT,
                    applied_relationship_id TEXT,
                    applied_fact_id TEXT,
                    applied_thread_id TEXT,
                    author_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_card_sets_project_chapter
                    ON card_sets(project_id, chapter_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_story_cards_project_set_position
                    ON story_cards(project_id, card_set_id, position, created_at);
                CREATE INDEX IF NOT EXISTS idx_narrative_runs_project_chapter
                    ON narrative_runs(project_id, chapter_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_draft_candidates_project_chapter
                    ON draft_candidates(project_id, chapter_id, status, created_at);
                CREATE INDEX IF NOT EXISTS idx_delivery_artifacts_project_created
                    ON delivery_artifacts(project_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_setting_candidates_project_run
                    ON setting_candidates(project_id, narrative_run_id, created_at);
                """
            )
            candidate_columns = {row[1] for row in connection.execute("PRAGMA table_info(draft_candidates)")}
            if "author_message" not in candidate_columns:
                connection.execute(
                    "ALTER TABLE draft_candidates ADD COLUMN author_message TEXT NOT NULL DEFAULT ''"
                )
            setting_candidate_columns = {row[1] for row in connection.execute("PRAGMA table_info(setting_candidates)")}
            if "applied_thread_id" not in setting_candidate_columns:
                connection.execute("ALTER TABLE setting_candidates ADD COLUMN applied_thread_id TEXT")
            card_set_columns = {row[1] for row in connection.execute("PRAGMA table_info(card_sets)")}
            if "idempotency_key" not in card_set_columns:
                connection.execute("ALTER TABLE card_sets ADD COLUMN idempotency_key TEXT")
            if "context_manifest_json" not in card_set_columns:
                connection.execute("ALTER TABLE card_sets ADD COLUMN context_manifest_json TEXT NOT NULL DEFAULT '{}'")
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_card_sets_project_idempotency
                ON card_sets(project_id, idempotency_key)
                WHERE idempotency_key IS NOT NULL AND idempotency_key <> ''
                """
            )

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
    ) -> dict[str, Any]:
        kind = str(kind or "").strip().lower().removeprefix("story.")
        if kind not in NARRATIVE_KINDS:
            raise NarrativeError(f"unsupported narrative kind: {kind}")
        normalized_chapter_id = str(chapter_id or "")
        chapter = self._chapter(normalized_chapter_id) if normalized_chapter_id else None
        if kind != "setting" and chapter is None:
            raise NarrativeError("chapter is required for this narrative step")
        card_set, card = self._card_for_run(card_set_id, selected_card_id)
        if kind == "setting" and (card_set_id or selected_card_id):
            raise NarrativeError("setting generation does not accept chapter cards")
        manifest = dict(context_manifest or {})
        previous_run: dict[str, Any] | None = None
        previous_kind = {"outline": "direction", "draft": "outline", "review": "draft"}.get(kind)
        if chapter is not None and previous_kind:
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
        }
        input_fp = _fingerprint(input_data)
        context_fp = str(manifest.get("fingerprint") or _fingerprint(manifest))
        stable_idempotency = str(idempotency_key or f"narrative:{kind}:{input_fp}").strip()
        with self.store._connect() as connection:
            previous = connection.execute(
                "SELECT * FROM narrative_runs WHERE project_id = ? AND idempotency_key = ?",
                (self.store.project_id, stable_idempotency),
            ).fetchone()
        if previous is not None:
            result = self._decode_run(previous)
            if result.get("job_id"):
                result["job"] = DurableJobService(self.store).get(result["job_id"])
            return result

        prompt = json.dumps(
            {
                "task": kind,
                "chapter": {
                    "id": normalized_chapter_id,
                    "title": chapter["title"] if chapter else "项目设定",
                    "revision_id": chapter["current_revision_id"] if chapter else "",
                },
                "selected_card": card,
                "chapter_contract": (chapter.get("contract") or {}) if chapter else {},
                "author_instruction": input_data["author_instruction"],
                "previous_step": {
                    "kind": previous_kind,
                    "run_id": previous_run["id"] if previous_run else None,
                    "result": previous_run.get("result") if previous_run else None,
                },
                "context_manifest": manifest,
                "context_input": manifest.get("model_input", ""),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        job_input = {
            "prompt": prompt,
            "output_mode": "text" if kind == "draft" else "json",
            "metadata": {"narrative_run": True, "kind": kind, "input_fingerprint": input_fp},
        }
        if max_tokens is not None:
            job_input["max_tokens"] = max_tokens
        run_id = f"narrative_{uuid.uuid4().hex}"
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

    def sync_run(self, run_id: str, *, job: Mapping[str, Any] | None = None) -> dict[str, Any]:
        current = self.get_run(run_id, sync_job=False)
        job = dict(job or DurableJobService(self.store).get(current["job_id"])) if current.get("job_id") else None
        if job is None:
            raise NarrativeError("narrative run job not found")
        status = str(job.get("status") or "queued")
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
        candidate = self.get_setting_candidate(candidate_id)
        if candidate["status"] != "staged":
            raise NarrativeError("setting candidate is already resolved")
        run = self.get_run(candidate["narrative_run_id"])
        if run["status"] != "succeeded":
            raise NarrativeError("setting candidate requires a successful run")
        payload = candidate["payload"]
        metadata = dict(payload.get("metadata") or {}) if isinstance(payload, Mapping) else {}
        metadata.update({"origin": "ai-setting-candidate", "candidate_id": candidate_id})
        source_stamp = f"setting:{candidate['context_fingerprint']}"
        created: dict[str, Any]
        applied_field: str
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
        document_sync = sync_story_record(
            self.notes_root,
            self.store,
            candidate["kind"],
            created,
        )
        with self.store._connect() as connection:
            connection.execute(
                f"UPDATE setting_candidates SET status = 'applied', {applied_field} = ?, author_message = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (created["id"], str(author_message or "").strip(), _now(), candidate_id, self.store.project_id),
            )
        commit = self.store.create_commit(
            message=str(author_message or "确认 AI 设定候选").strip() or "确认 AI 设定候选",
            author=author,
        )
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
        candidate_id = f"draft_{uuid.uuid4().hex}"
        now = _now()
        with self.store._connect() as connection:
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
                    str(title or chapter["title"]).strip(),
                    content,
                    _json(list(risks or [])),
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
        candidate["freshness"] = self._candidate_freshness(candidate)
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

    def apply_draft(
        self,
        candidate_id: str,
        *,
        adapter: Any,
        author: str = "author",
        expected_revision_id: str | None = None,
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
        self, connection: Any, candidate_id: str, applied_revision_id: str, author_message: str
    ) -> None:
        applied = connection.execute(
            "UPDATE draft_candidates SET status = 'applied', applied_revision_id = ?, author_message = ?,"
            " updated_at = ? WHERE id = ? AND project_id = ? AND status = 'staged'",
            (applied_revision_id, author_message, _now(), candidate_id, self.store.project_id),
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

    def _delivery_workflow_issues(self) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        blocking_rows: list[Any] = []
        staged_candidate_ids: list[str] = []
        pending = self.store.list_proposals(status="pending")
        if pending:
            issues.append({"code": "pending_proposals", "count": len(pending)})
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

    def preview_delivery(self, *, format: str = "markdown") -> dict[str, Any]:
        format = str(format or "").strip().lower()
        if format not in DELIVERY_FORMATS:
            raise NarrativeError(f"unsupported delivery format: {format}")
        chapters = self._ordered_delivery_chapters()
        issues: list[dict[str, Any]] = self._delivery_workflow_issues()
        for chapter in chapters:
            if chapter["status"] != "completed":
                issues.append({"code": "chapter_not_completed", "chapter_id": chapter["id"], "status": chapter["status"]})
            if self._chapter_content(chapter) is None:
                issues.append({"code": "chapter_content_missing", "chapter_id": chapter["id"], "note_path": chapter["note_path"]})
        if not chapters:
            issues.append({"code": "no_chapters", "message": "至少需要一章才能交付"})
        return {
            "status": "ready" if not issues else "blocked",
            "format": format,
            "chapters": chapters,
            "issues": issues,
            "chapter_count": len(chapters),
            "preflight": {"blocking": issues, "warnings": []},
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

    def _render_delivery(
        self,
        preview: Mapping[str, Any],
        *,
        title: str,
        chapter_contents: Mapping[str, str] | None = None,
    ) -> tuple[str, str]:
        parts: list[str] = []
        for chapter in preview["chapters"]:
            if chapter_contents is None:
                content = self._chapter_content(chapter) or ""
            else:
                content = chapter_contents.get(str(chapter["id"]), "")
            if preview["format"] == "markdown":
                parts.append(f"## {chapter['title']}\n\n{content.rstrip()}\n")
            else:
                escaped = html_escape(content).replace("\n", "<br>\n")
                parts.append(f"<article><h2>{html_escape(chapter['title'])}</h2><p>{escaped}</p></article>")
        if preview["format"] == "markdown":
            return f"# {title}\n\n" + "\n".join(parts), "text/markdown; charset=utf-8"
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
    ) -> dict[str, Any]:
        preview = self.preview_delivery(format=format)
        if preview["status"] != "ready":
            raise NarrativeError("delivery preflight blocked")
        chapters = list(preview["chapters"])
        current_chapters = self._ordered_delivery_chapters()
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
        resolved_title = str(title or project.get("name") or "未命名小说").strip()
        content, mime = self._render_delivery(
            preview,
            title=resolved_title,
            chapter_contents=chapter_contents,
        )
        extension = "md" if preview["format"] == "markdown" else "html"
        destination_root = (self.store.vault_root / ".storyide" / "deliveries" / self.store.project_id).resolve()
        destination_root.mkdir(parents=True, exist_ok=True)
        artifact_id = f"delivery_{uuid.uuid4().hex}"
        destination = destination_root / f"{artifact_id}.{extension}"
        destination.write_text(content, encoding="utf-8", newline="")
        manifest = {
            "project_id": self.store.project_id,
            "title": resolved_title,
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
                    _json({"title": resolved_title}),
                    preview["format"],
                    _json(preview),
                    _json(manifest),
                    str(destination),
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
            raise NarrativeError("delivery artifact not found")
        artifact = self._decode_delivery(row)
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
            artifact["freshness"] = self._delivery_freshness(artifact, current_snapshot)
        return artifacts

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
