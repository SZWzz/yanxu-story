"""Chapter settlement service: observation extraction, freshness, precedence, and batch runs.

Settlements are append-only system observations (or author corrections) derived
from written chapter prose. They never mutate canon entities, facts, threads,
chapter prose, or adopted blueprints.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Mapping

from . import story_continuity_repository as repo
from .story_blueprint_rules import BlueprintValidationError, chapter_blueprint_projection
from .story_model_call import ModelCallError, call_configured_model_text
from .story_state import StoryStateError
from .utils import get_note_content

_JSON_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL | re.IGNORECASE)
_CHAPTER_BODY_PROMPT_LIMIT = 14_000


class SettlementError(RuntimeError):
    """Explicit failure raised during chapter settlement operations."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 400,
        record: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.record = record


def compute_body_hash(body: str) -> str:
    """Return deterministic SHA-256 hex digest of UTF-8 chapter body text."""

    return hashlib.sha256(str(body or "").encode("utf-8")).hexdigest()


def _parse_settlement_json(raw_text: str) -> dict[str, Any]:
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
        raise ValueError("settlement output must be a JSON object")
    return repo.normalize_settlement_payload(parsed)


def _settlement_prompts(chapter: Mapping[str, Any], body: str) -> tuple[str, str]:
    content, _ = chapter_blueprint_projection(chapter)
    continuity = content.get("continuity") if isinstance(content.get("continuity"), Mapping) else {}
    planned_exit = continuity.get("exit_state") if isinstance(continuity.get("exit_state"), Mapping) else {}
    goals = [
        str(item.get("text") or "").strip()
        for item in (content.get("goals") or [])
        if isinstance(item, Mapping) and str(item.get("text") or "").strip()
    ]

    meta_lines = [f"章节标题：{chapter.get('title') or chapter.get('id') or ''}"]
    if chapter.get("pov_entity_id"):
        meta_lines.append(f"视角人物 ID：{chapter['pov_entity_id']}")
    if goals:
        meta_lines.append(f"章节目标：{'；'.join(goals)}")
    if planned_exit:
        meta_lines.append(
            "蓝图计划出口（仅用于比对偏差，不得当作已发生事实）："
            + json.dumps(planned_exit, ensure_ascii=False)
        )

    system_prompt = (
        "你是小说连续性结算观察员。请严格根据提供的章节正文，提取实际发生的状态结算，"
        "并仅输出一个 JSON 对象，不要包含解释文字或多余字段。\n"
        "JSON 结构：\n"
        "{\n"
        '  "actual_exit_state": {\n'
        '    "time_anchor": "章末时间锚（短语，无则空字符串）",\n'
        '    "location": "章末地点（短语，无则空字符串）",\n'
        '    "pov_knowledge": ["视角人物在本章末新掌握或确认的事实"],\n'
        '    "open_threads": ["章末仍未解决的悬念/线索"],\n'
        '    "emotional_state": "章末主要情绪或关系状态",\n'
        '    "hook": "章末钩子"\n'
        "  },\n"
        '  "deviations": ["正文实际收束与蓝图计划出口之间的偏差（没有则 []）"],\n'
        '  "new_facts": ["正文明确新确立的事实（严禁编造正文中没有的信息）"],\n'
        '  "resolved_threads": ["正文中已明确解决或揭晓的线索（没有则 []）"]\n'
        "}"
    )
    if len(body) > _CHAPTER_BODY_PROMPT_LIMIT:
        gap = "\n【中段省略，仅根据可见正文结算】\n"
        head = _CHAPTER_BODY_PROMPT_LIMIT // 4
        tail = _CHAPTER_BODY_PROMPT_LIMIT - head - len(gap)
        body = body[:head] + gap + body[-tail:]
    user_prompt = "\n".join(meta_lines) + f"\n\n正文内容：\n{body}"
    return system_prompt, user_prompt


class ChapterSettlementService:
    """Project-scoped append-only settlement observation service."""

    def __init__(self, store: Any, notes_root: str | Path | None = None) -> None:
        self.store = store
        self.notes_root = str(notes_root) if notes_root is not None else None

    def _read_body(self, chapter: Mapping[str, Any]) -> str | None:
        note_path = str(chapter.get("note_path") or "").strip()
        if self.notes_root and note_path:
            content = get_note_content(self.notes_root, note_path)
            if content is not None:
                return content
        if "content" in chapter and isinstance(chapter.get("content"), str):
            return chapter["content"]
        return None

    def _current_body_hash(self, chapter: Mapping[str, Any] | None) -> str | None:
        if chapter is None:
            return None
        body = self._read_body(chapter)
        if body is not None:
            return compute_body_hash(body)
        return None

    def _with_freshness(
        self,
        row: Mapping[str, Any],
        *,
        chapter: Mapping[str, Any] | None,
        current_body_hash: str | None,
    ) -> dict[str, Any]:
        result = dict(row)
        if chapter is None:
            result["freshness"] = {"state": "stale", "reason": "chapter_missing"}
            return result

        row_rev = str(row.get("chapter_revision_id") or "").strip()
        cur_rev = str(chapter.get("current_revision_id") or "").strip()
        if row_rev and cur_rev and row_rev != cur_rev:
            result["freshness"] = {"state": "stale", "reason": "chapter_revision_changed"}
            return result

        row_hash = str(row.get("based_on_content_hash") or "").strip()
        if row_hash and current_body_hash is not None and row_hash != current_body_hash:
            result["freshness"] = {"state": "stale", "reason": "content_hash_changed"}
            return result

        result["freshness"] = {"state": "fresh", "reason": ""}
        return result

    def record_pending_settlement(
        self,
        chapter_id: str,
        *,
        chapter_revision_id: str = "",
        content_hash: str = "",
    ) -> dict[str, Any]:
        """Append a pending auto-settlement marker after a chapter prose commit."""

        chapter = self.store.get_chapter(chapter_id)
        rev_id = str(chapter_revision_id or (chapter or {}).get("current_revision_id") or "")
        body_hash = str(content_hash or "")
        if not body_hash and chapter is not None:
            computed = self._current_body_hash(chapter)
            body_hash = computed or ""
        row = repo.insert_settlement(
            self.store,
            chapter_id=chapter_id,
            chapter_revision_id=rev_id,
            based_on_content_hash=body_hash,
            origin="auto",
            status="pending",
            payload={},
        )
        current_hash = self._current_body_hash(chapter) if chapter is not None else None
        return self._with_freshness(row, chapter=chapter, current_body_hash=current_hash)

    def record_prose_application(self, receipt: Mapping[str, Any]) -> None:
        """Register the committed prose revision, including an append's existing text.

        The document callback shares the writer's transaction. A replay can repair
        a missing marker, but never supersede a later observation or a newer edit.
        """
        chapter_id = receipt.get("chapter_id")
        revision = receipt.get("chapter_revision_id")
        digest = receipt.get("content_fingerprint")
        if not chapter_id or not revision or not digest:
            return
        try:
            with self.store.transaction(immediate=True) as db:
                chapter = self.store.get_chapter(chapter_id)
                if not chapter or chapter["current_revision_id"] != revision or chapter["content_hash"] != digest:
                    return
                if db.execute(
                    """SELECT 1 FROM story_chapter_settlements
                       WHERE project_id=? AND chapter_id=? AND chapter_revision_id=?
                       AND based_on_content_hash=? LIMIT 1""",
                    (self.store.project_id, chapter_id, revision, digest),
                ).fetchone():
                    return
                self.record_pending_settlement(chapter_id, chapter_revision_id=revision, content_hash=digest)
        except Exception:
            # Settlement is optional. Never reissue a prose write to repair it.
            logging.getLogger(__name__).warning("Chapter draft pending settlement unavailable", exc_info=True)

    def list_settlements(self, chapter_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """Return newest-first project-scoped settlements annotated with dynamic freshness."""

        chapter = self.store.get_chapter(chapter_id)
        body_hash = self._current_body_hash(chapter)
        rows = repo.list_settlements(self.store, chapter_id, limit=limit)
        return [
            self._with_freshness(row, chapter=chapter, current_body_hash=body_hash)
            for row in rows
        ]

    def get_latest_settlement(self, chapter_id: str) -> dict[str, Any] | None:
        chapter = self.store.get_chapter(chapter_id)
        row = repo.get_latest_settlement(self.store, chapter_id)
        if row is None:
            return None
        body_hash = self._current_body_hash(chapter)
        return self._with_freshness(row, chapter=chapter, current_body_hash=body_hash)

    def get_effective_settlement(self, chapter_id: str) -> dict[str, Any] | None:
        """Select the active handoff settlement using strict freshness & origin priority.

        Priority:
          1. Latest fresh ``author_edited``
          2. Latest fresh ``settled`` (auto)
          3. Latest stale ``author_edited``
          4. Latest stale ``settled`` (auto)
          5. ``None``
        """

        chapter = self.store.get_chapter(chapter_id)
        candidates = repo.list_effective_candidates(self.store, chapter_id, limit=100)
        if not candidates:
            return None
        return self._select_effective(candidates, chapter, self._current_body_hash(chapter))

    def _select_effective(
        self, candidates: list[dict[str, Any]], chapter: Mapping[str, Any] | None, body_hash: str | None,
    ) -> dict[str, Any] | None:
        decorated = [
            self._with_freshness(row, chapter=chapter, current_body_hash=body_hash)
            for row in candidates
        ]
        tiers = (
            lambda r: r["freshness"]["state"] == "fresh" and r.get("status") == "author_edited",
            lambda r: r["freshness"]["state"] == "fresh" and r.get("status") == "settled",
            lambda r: r["freshness"]["state"] != "fresh" and r.get("status") == "author_edited",
            lambda r: r["freshness"]["state"] != "fresh" and r.get("status") == "settled",
        )
        for matcher in tiers:
            for item in decorated:
                if matcher(item):
                    return item
        return None

    def save_author_settlement(
        self,
        chapter_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Append an author-edited settlement row for an existing chapter."""

        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise SettlementError("chapter_not_found", "章节不存在或不可见。", http_status=404)
        normalized = repo.normalize_settlement_payload(payload)
        rev_id = str(chapter.get("current_revision_id") or "")
        body_hash = self._current_body_hash(chapter) or ""
        row = repo.insert_settlement(
            self.store,
            chapter_id=chapter_id,
            chapter_revision_id=rev_id,
            based_on_content_hash=body_hash,
            origin="author",
            status="author_edited",
            payload=normalized,
        )
        return self._with_freshness(row, chapter=chapter, current_body_hash=body_hash or None)

    def _record_failed(
        self,
        *,
        chapter_id: str,
        chapter: Mapping[str, Any] | None,
        rev_id: str,
        body_hash: str,
        code: str,
        message: str,
        model: str = "",
        provider: str = "",
    ) -> dict[str, Any]:
        row = repo.insert_settlement(
            self.store,
            chapter_id=chapter_id,
            chapter_revision_id=rev_id,
            based_on_content_hash=body_hash,
            origin="auto",
            status="failed",
            payload={},
            error_code=code,
            error_message=message,
            model=model,
            provider=provider,
        )
        return self._with_freshness(row, chapter=chapter, current_body_hash=body_hash or None)

    def run_chapter_settlement(self, chapter_id: str) -> dict[str, Any]:
        """Extract a chapter continuity settlement from prose using the configured model.

        Never fabricates model success: provider or parse failures append an explicit
        ``failed`` row and raise ``SettlementError``.
        """

        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise SettlementError("chapter_not_found", "章节不存在或不可见。", http_status=404)

        body = self._read_body(chapter) or ""
        if not body.strip():
            raise SettlementError(
                "chapter_content_empty",
                "请先写本章正文，再生成章末回顾。",
                http_status=400,
            )

        rev_id = str(chapter.get("current_revision_id") or "")
        body_hash = compute_body_hash(body)
        system_prompt, user_prompt = _settlement_prompts(chapter, body.strip())

        try:
            response = call_configured_model_text(
                self.store,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.1,
                max_tokens=4096,
                json_mode=True,
            )
        except ModelCallError as exc:
            failed = self._record_failed(
                chapter_id=chapter_id,
                chapter=chapter,
                rev_id=rev_id,
                body_hash=body_hash,
                code=exc.code,
                message=exc.message,
            )
            raise SettlementError(
                exc.code,
                exc.message,
                http_status=exc.http_status,
                record=failed,
            ) from exc

        model_name = str(response.get("model") or "")
        provider_name = str(response.get("provider") or "")
        try:
            normalized = _parse_settlement_json(str(response.get("text") or ""))
        except (ValueError, BlueprintValidationError) as exc:
            message = "无法读取模型生成的章末回顾，请重新生成。"
            failed = self._record_failed(
                chapter_id=chapter_id,
                chapter=chapter,
                rev_id=rev_id,
                body_hash=body_hash,
                code="settlement_invalid_output",
                message=message,
                model=model_name,
                provider=provider_name,
            )
            raise SettlementError(
                "settlement_invalid_output",
                message,
                http_status=502,
                record=failed,
            ) from exc

        row = repo.insert_settlement(
            self.store,
            chapter_id=chapter_id,
            chapter_revision_id=rev_id,
            based_on_content_hash=body_hash,
            origin="auto",
            status="settled",
            payload=normalized,
            model=model_name,
            provider=provider_name,
        )
        current = self.store.get_chapter(chapter_id)
        return self._with_freshness(row, chapter=current, current_body_hash=self._current_body_hash(current))

    def run_settlements_batch(
        self,
        *,
        chapter_ids: list[str] | None = None,
        only_missing: bool = True,
        limit: int = 6,
    ) -> dict[str, Any]:
        """Run chapter settlements sequentially over non-trashed chapters in sequence order."""

        from .document_store import trashed_document_paths

        try:
            clamped_limit = max(1, min(12, int(limit)))
        except (TypeError, ValueError):
            clamped_limit = 6

        target_set = (
            {str(cid).strip() for cid in chapter_ids if str(cid).strip()}
            if isinstance(chapter_ids, list) and chapter_ids
            else None
        )
        trashed = trashed_document_paths(self.store)
        chapters = [
            row
            for row in self.store.chapter_sequence()
            if row.get("note_path") not in trashed
            and (target_set is None or str(row.get("id") or "") in target_set)
        ]

        items: list[dict[str, Any]] = []
        total_settled = 0
        total_skipped = 0
        total_failed = 0
        attempted = 0
        blocked_code: str | None = None

        for chapter in chapters:
            cid = str(chapter.get("id") or "")
            if not cid:
                continue
            title = str(chapter.get("title") or cid)
            rev_id = chapter.get("current_revision_id")

            if only_missing:
                effective = self.get_effective_settlement(cid)
                if effective is not None and effective["freshness"]["state"] == "fresh":
                    total_skipped += 1
                    items.append({
                        "chapter_id": cid,
                        "title": title,
                        "revision_id": rev_id,
                        "status": "skipped",
                        "reason": "already_settled",
                        "settlement": effective,
                    })
                    continue

            body = (self._read_body(chapter) or "").strip()
            if not body:
                total_skipped += 1
                items.append({
                    "chapter_id": cid,
                    "title": title,
                    "revision_id": rev_id,
                    "status": "skipped",
                    "reason": "chapter_content_empty",
                })
                continue

            if attempted >= clamped_limit:
                total_skipped += 1
                items.append({
                    "chapter_id": cid,
                    "title": title,
                    "revision_id": rev_id,
                    "status": "skipped",
                    "reason": "batch_limit_reached",
                })
                continue

            if blocked_code:
                total_failed += 1
                items.append({
                    "chapter_id": cid,
                    "title": title,
                    "revision_id": rev_id,
                    "status": "failed",
                    "code": blocked_code,
                    "message": (
                        "模型请求超时，已停止本批后续章节。"
                        if blocked_code == "provider_timeout"
                        else "模型服务不可用，已停止本批后续章节。"
                    ),
                })
                continue

            attempted += 1
            try:
                settlement = self.run_chapter_settlement(cid)
                total_settled += 1
                items.append({
                    "chapter_id": cid,
                    "title": title,
                    "revision_id": rev_id,
                    "status": "settled",
                    "settlement": settlement,
                })
            except SettlementError as exc:
                total_failed += 1
                if exc.code in {"provider_unavailable", "provider_timeout"}:
                    blocked_code = exc.code
                entry: dict[str, Any] = {
                    "chapter_id": cid,
                    "title": title,
                    "revision_id": rev_id,
                    "status": "failed",
                    "code": exc.code,
                    "message": exc.message,
                }
                if exc.record is not None:
                    entry["settlement"] = exc.record
                items.append(entry)

        return {
            "items": items,
            "total_settled": total_settled,
            "total_skipped": total_skipped,
            "total_failed": total_failed,
            "limit": clamped_limit,
        }

    def require_canon_source(
        self, chapter: Mapping[str, Any], settlement_id: str | None
    ) -> dict[str, Any]:
        """Writing canon requires a verifiable live source, even for legacy proposals."""
        try:
            body = self._read_body(chapter)
        except (OSError, UnicodeError) as exc:
            raise SettlementError(
                "settlement_stale", "无法读取正文，请检查本章文件后再核对回顾。", http_status=409,
            ) from exc
        candidates = repo.list_effective_candidates(self.store, chapter["id"], limit=100)
        digest = compute_body_hash(body) if body and body.strip() else None
        settlement = self._select_effective(candidates, chapter, digest)
        if not settlement:
            raise SettlementError("settlement_not_found", "请先生成或保存一份章末回顾。", http_status=404)
        if (
            (settlement_id and settlement["id"] != settlement_id)
            or not chapter.get("current_revision_id")
            or settlement.get("chapter_revision_id") != chapter["current_revision_id"]
            or not digest or settlement.get("based_on_content_hash") != digest
            or settlement["freshness"]["state"] != "fresh"
        ):
            raise SettlementError(
                "settlement_stale",
                "正文或回顾已更新，或来源无法核实。请查看最新回顾，必要时重新生成章末回顾。",
                http_status=409,
            )
        return settlement

    def canon_proposal_status(self, settlement: Mapping[str, Any]) -> dict[str, Any] | None:
        """Resume the exact review from a chapter without staging or validating anything."""
        if settlement["project_id"] != self.store.project_id or settlement["freshness"]["state"] != "fresh":
            return None
        payload = settlement["payload"]
        total = len(payload.get("new_facts", ())) + len(set(payload.get("resolved_threads", ())))
        if not total:
            return None
        base = f"continuity:settlement_resync:{settlement['chapter_id']}:{settlement['id']}"
        with self.store._connect() as conn:
            row = conn.execute(
                """SELECT id, status FROM proposals
                   WHERE project_id=? AND kind='story_changeset' AND actor='continuity:settlement_resync'
                     AND status IN ('pending','committed','rejected')
                     AND (operation_id=? OR instr(operation_id, ?) = 1)
                   ORDER BY (status='pending') DESC, created_at DESC, id DESC LIMIT 1""",
                (self.store.project_id, base, base + ":"),
            ).fetchone()
        if not row:
            return None
        adopted = self.adopted_settlement_actions(settlement["chapter_id"], settlement["id"])
        return {
            "proposal_id": row["id"], "status": row["status"], "remaining_count": max(0, total - len(adopted)),
        }

    def adopted_settlement_actions(self, chapter_id: str, settlement_id: str) -> set[str]:
        """An action ID is the item's original position in this immutable review."""
        base = f"continuity:settlement_resync:{chapter_id}:{settlement_id}"
        with self.store._connect() as conn:
            rows = conn.execute(
                """SELECT payload_json FROM proposals
                   WHERE project_id=? AND status='committed' AND actor='continuity:settlement_resync'
                   AND (operation_id=? OR instr(operation_id, ?) = 1)""",
                (self.store.project_id, base, base + ":"),
            ).fetchall()
        return {
            action["action_id"] for row in rows
            for action in json.loads(row["payload_json"])["actions"]
        }

    def propose_canon_updates_from_settlement(
        self,
        chapter_id: str,
        *,
        settlement_id: str | None = None,
        allowed_entity_ids: set[str] | frozenset[str] | None = None,
        allowed_thread_ids: set[str] | frozenset[str] | None = None,
        scope: Any = None,
    ) -> dict[str, Any]:
        """Turn a fresh settlement's facts/resolved threads into a staged canon proposal.

        Never commits canon: only ``StoryEngineChangeService.stage`` with
        ``intent_category="candidate"``. Items that cannot be mapped to an
        existing entity/thread are returned honestly in ``unmatched_items``.
        """

        from .story_engine_changes import (
            MAX_CHANGESET_ACTIONS,
            SCHEMA_VERSION,
            StoryEngineChangeError,
            StoryEngineChangeService,
        )
        from .story_engine_queries import StoryQueryScope

        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise SettlementError("chapter_not_found", "章节不存在或不可见。", http_status=404)

        if settlement_id:
            with self.store._connect() as connection:
                if not repo._table_exists(self.store, connection):
                    db_row = None
                else:
                    db_row = connection.execute(
                        """
                        SELECT * FROM story_chapter_settlements
                        WHERE id = ? AND project_id = ? AND chapter_id = ?
                        """,
                        (str(settlement_id), self.store.project_id, str(chapter_id)),
                    ).fetchone()
            row = repo._decode_row(db_row) if db_row is not None else None
            if row is None:
                raise SettlementError(
                    "settlement_not_found", "找不到这份章末回顾，或你没有查看权限。", http_status=404
                )
            if str(row.get("status") or "") in {"pending", "failed"}:
                raise SettlementError(
                    "settlement_not_ready",
                    "这份章末回顾尚未生成成功，请先完成回顾再生成设定提案。",
                    http_status=409,
                )
        settlement = self.require_canon_source(chapter, settlement_id)

        payload = settlement.get("payload") if isinstance(settlement.get("payload"), Mapping) else {}
        new_facts = [
            str(item).strip() for item in (payload.get("new_facts") or []) if str(item).strip()
        ]
        resolved_threads = [
            str(item).strip()
            for item in (payload.get("resolved_threads") or [])
            if str(item).strip()
        ]

        entities = self.store.list_entities()
        entity_names: list[tuple[str, str]] = []
        for entity in entities:
            entity_id = str(entity.get("id") or "")
            if not entity_id:
                continue
            if allowed_entity_ids is not None and entity_id not in allowed_entity_ids:
                continue
            for label in [str(entity.get("name") or "")] + [
                str(alias or "") for alias in (entity.get("aliases") or [])
            ]:
                label = label.strip()
                if label:
                    entity_names.append((label, entity_id))

        open_threads = {
            str(thread.get("title") or "").strip(): str(thread.get("id") or "")
            for thread in self.store.list_threads()
            if str(thread.get("status") or "open") == "open"
            and str(thread.get("title") or "").strip()
            and str(thread.get("id") or "")
            and (allowed_thread_ids is None or str(thread.get("id") or "") in allowed_thread_ids)
        }

        actions: list[dict[str, Any]] = []
        unmatched: list[dict[str, Any]] = []
        adopted = self.adopted_settlement_actions(chapter_id, settlement["id"])
        for index, fact_text in enumerate(new_facts):
            action_id = f"resync_fact_{index + 1}"
            if action_id in adopted:
                continue
            matches = sorted(
                ((label, entity_id) for label, entity_id in entity_names if label in fact_text),
                key=lambda pair: len(pair[0]),
                reverse=True,
            )
            if not matches:
                unmatched.append(
                    {
                        "kind": "new_fact",
                        "text": fact_text,
                        "reason": "no_matching_entity",
                        "message": "找不到对应资料，请指定这条事实涉及的人物或事物。",
                    }
                )
                continue
            subject_label, subject_id = matches[0]
            actions.append(
                {
                    "action_id": action_id,
                    "type": "record_fact",
                    "subject_entity_id": subject_id,
                    "predicate": "settlement_fact",
                    "object_value": fact_text,
                }
            )

        seen_thread_ids: set[str] = set()
        for index, thread_title in enumerate(resolved_threads):
            action_id = f"resync_thread_{index + 1}"
            if action_id in adopted:
                continue
            thread_id = open_threads.get(thread_title)
            if not thread_id:
                unmatched.append(
                    {
                        "kind": "resolved_thread",
                        "text": thread_title,
                        "reason": "no_matching_open_thread",
                        "message": "未匹配到标题一致的进行中故事线，请手工核对。",
                    }
                )
                continue
            if thread_id in seen_thread_ids:
                continue
            seen_thread_ids.add(thread_id)
            actions.append(
                {
                    "action_id": action_id,
                    "type": "update_thread_status",
                    "thread_id": thread_id,
                    "status": "resolved",
                }
            )

        if len(actions) > MAX_CHANGESET_ACTIONS:
            for overflow in actions[MAX_CHANGESET_ACTIONS:]:
                unmatched.append(
                    {
                        "kind": "new_fact" if overflow["type"] == "record_fact" else "resolved_thread",
                        "text": overflow.get("object_value") or overflow.get("thread_id") or "",
                        "reason": "changeset_action_limit",
                        "message": f"超出单次提案 {MAX_CHANGESET_ACTIONS} 条动作上限，请分批处理。",
                    }
                )
            actions = actions[:MAX_CHANGESET_ACTIONS]

        if not actions:
            return {
                "proposal": None,
                "unmatched_items": unmatched,
                "settlement_id": settlement["id"],
                "message": "本次回顾的设定变更已采用。" if adopted and not unmatched
                else "暂时无法判断该更新哪些设定，请核对未匹配的内容。",
            }

        record = settlement
        base_operation_id = f"continuity:settlement_resync:{chapter_id}:{record['id']}"
        change_service = StoryEngineChangeService(self.store, notes_root=self.notes_root)
        active_scope = scope or StoryQueryScope(project_id=self.store.project_id, mode="author")
        request_payload = {"schema_version": SCHEMA_VERSION, "actions": actions}
        try:
            preview = change_service.simulate(request_payload, scope=active_scope)
            if preview.get("status") != "valid":
                code = "needs_position" if preview.get("status") == "needs_position" else "validation_blocked"
                raise StoryEngineChangeError(code, "the changeset must pass validation before staging")
            source_fp = str(preview.get("source_fingerprint") or "")
            request_hash = str(preview.get("request_hash") or "")
            with self.store._connect() as connection:
                existing_rows = connection.execute(
                    """
                    SELECT id, idempotency_key, status, source_fingerprint, payload_json
                    FROM proposals
                    WHERE project_id = ? AND (idempotency_key = ? OR idempotency_key LIKE ?)
                    ORDER BY created_at DESC, id DESC
                    """,
                    (self.store.project_id, base_operation_id, f"{base_operation_id}:%"),
                ).fetchall()
            operation_id = base_operation_id
            existing_keys: set[str] = set()
            matched_pending_key: str | None = None
            for existing_row in existing_rows:
                key = str(existing_row["idempotency_key"] or "")
                existing_keys.add(key)
                if matched_pending_key is None and str(existing_row["status"] or "") == "pending":
                    try:
                        existing_payload = json.loads(existing_row["payload_json"] or "{}")
                    except (TypeError, json.JSONDecodeError):
                        existing_payload = {}
                    if (
                        str(existing_row["source_fingerprint"] or "") == source_fp
                        and str(existing_payload.get("request_hash") or "") == request_hash
                    ):
                        matched_pending_key = key
            if matched_pending_key is not None:
                operation_id = matched_pending_key
            elif existing_keys:
                fp_suffix = hashlib.sha256(
                    f"{source_fp}:{request_hash}".encode("utf-8")
                ).hexdigest()[:8]
                candidate = f"{base_operation_id}:{fp_suffix}"
                if candidate not in existing_keys:
                    operation_id = candidate
                else:
                    revision = 2
                    while f"{candidate}:r{revision}" in existing_keys:
                        revision += 1
                    operation_id = f"{candidate}:r{revision}"
            staged = change_service.stage(
                request_payload,
                idempotency_key=operation_id,
                operation_id=operation_id,
                scope=active_scope,
                intent_category="candidate",
                actor="continuity:settlement_resync",
            )
        except StoryEngineChangeError as exc:
            raise SettlementError(
                exc.code or "settlement_proposal_failed",
                str(exc),
                http_status=409 if exc.code == "operation_id_conflict" else 400,
            ) from exc
        return {
            "proposal": staged,
            "unmatched_items": unmatched,
            "settlement_id": settlement["id"],
        }
