"""Chapter settlement service: observation extraction, freshness, precedence, and batch runs.

Settlements are append-only system observations (or author corrections) derived
from written chapter prose. They never mutate canon entities, facts, threads,
chapter prose, or adopted blueprints.
"""

from __future__ import annotations

import hashlib
import json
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
    user_prompt = "\n".join(meta_lines) + f"\n\n正文内容：\n{body[:_CHAPTER_BODY_PROMPT_LIMIT]}"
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
        body_hash = self._current_body_hash(chapter)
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

        body = (self._read_body(chapter) or "").strip()
        if not body:
            raise SettlementError(
                "chapter_content_empty",
                "本章正文为空，无法生成连续性结算。",
                http_status=400,
            )

        rev_id = str(chapter.get("current_revision_id") or "")
        body_hash = compute_body_hash(self._read_body(chapter) or body)
        system_prompt, user_prompt = _settlement_prompts(chapter, body)

        try:
            response = call_configured_model_text(
                self.store,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.1,
                max_tokens=1200,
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
            message = f"模型返回的结算结构无效：{exc}"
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
        return self._with_freshness(row, chapter=chapter, current_body_hash=body_hash)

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
        provider_blocked = False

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

            if provider_blocked:
                total_failed += 1
                items.append({
                    "chapter_id": cid,
                    "title": title,
                    "revision_id": rev_id,
                    "status": "failed",
                    "code": "provider_unavailable",
                    "message": "模型服务不可用，已停止本批后续章节。",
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
                if exc.code == "provider_unavailable":
                    provider_blocked = True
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
