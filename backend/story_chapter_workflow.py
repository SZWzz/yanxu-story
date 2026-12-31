"""Chapter work projection — a bounded, read-only view of everything staged for one chapter.

Why a projection instead of "list the runs": the author's question in the blueprint is
"what do I have for this chapter, and which of it is still usable?" — that spans four
owners (narrative runs, draft candidates, Agent artifacts, and the recovery fragments
recorded as candidates). Answering it by iterating every session and pulling bodies is
how a chapter with 50 runs turns into an unbounded query.

Rules this module keeps:

* **Every query is filtered by ``project_id`` and ``chapter_id`` before the ``LIMIT``.**
  Another project's row is unreadable, not "hidden by paging".
* **No manuscript text in the list.** Artifacts are read without ``content_text``; runs and
  candidates expose ids/hashes/status only. The bodies stay with their owners.
* **``latest_attempt`` is returned separately.** The newest attempt is shown next to the
  older successes rather than replacing them — a failed retry must not erase the fact that
  an earlier outline succeeded.
* **Ownership is not inferred.** An artifact whose target is unknown, or whose kind this
  module does not recognise, is skipped instead of being merged by title similarity.
* Reads never mutate: the module only issues ``SELECT``s, and the API test proves the
  database file and Markdown bytes are unchanged.
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Mapping, Sequence

from .story_blueprint_rules import (
    BlueprintCursorStale,
    BlueprintValidationError,
    assert_cursor_list,
    decode_cursor,
    encode_cursor,
    list_fingerprint,
)
from .story_documents import content_fingerprint
from .story_workflow_sources import workflow_result_hash

BUDGET_BYTES = 64 * 1024
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
TITLE_MAX = 160
SOURCE_ROWS_PER_OWNER = 60

# 运行 kind → 成果 kind。不认识的 kind 不猜：直接跳过（宁缺勿并）。
RUN_KIND_TO_ITEM = {
    "direction": "direction",
    "outline": "outline",
    "draft": "draft",
    "review": "review",
}

# 候选状态 → 成果 kind。恢复残片与普通修稿候选分开，作者才知道哪个是「失败后的残片」。
CANDIDATE_STATUS_TO_ITEM = {
    "staged": "revision",
    "applied": "revision",
    "rejected": "revision",
    "recovery": "recovery",
}

# Agent artifact kind → 成果 kind。只有明确属于本章规划的 kind 才进来。
ARTIFACT_KIND_TO_ITEM = {
    "chapter_continuation": "draft",
    "outline": "outline",
    "direction": "direction",
    "draft_candidate": "draft",
    "draft": "draft",
    "review": "review",
}

FRESH = "fresh"
STALE = "stale"
UNVERIFIABLE = "unverifiable"


def _clamp(limit: Any) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return min(value, MAX_LIMIT) if value > 0 else DEFAULT_LIMIT


def _title(value: Any) -> str:
    text = str(value or "").strip()
    return text[:TITLE_MAX]


def _decode(value: Any) -> Any:
    if not value or not isinstance(value, str):
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _freshness(base_revision_id: str | None, current_revision_id: str | None) -> dict[str, str]:
    """Freshness is a comparison of the base the item was built on with the live chapter.

    A run/candidate that never recorded a base is ``unverifiable`` — not fresh. Saying
    "fresh" there would let the author keep a result whose relationship to the current
    chapter nobody can prove.
    """

    if not base_revision_id:
        return {"state": UNVERIFIABLE, "reason": "该成果没有记录基础正文版本。"}
    if not current_revision_id:
        return {"state": UNVERIFIABLE, "reason": "章节当前正文版本不可读。"}
    if base_revision_id != current_revision_id:
        return {"state": STALE, "reason": "章节正文在该成果之后有更新。"}
    return {"state": FRESH, "reason": ""}


def _run_item(
    row: Mapping[str, Any],
    current_revision_id: str | None,
    chapter_id: str,
) -> dict[str, Any] | None:
    kind = RUN_KIND_TO_ITEM.get(str(row.get("kind") or ""))
    if kind is None:
        return None
    result = _decode(row.get("result_json"))
    base_revision_id = None
    run_input = _decode(row.get("input_json"))
    if isinstance(run_input, Mapping):
        base_revision_id = str(run_input.get("chapter_revision_id") or "") or None
    # Older rows may predate input revision binding but still carry a result-level base.
    if isinstance(result, Mapping):
        base_revision_id = base_revision_id or str(result.get("base_revision_id") or "") or None
    error = _decode(row.get("error_json"))
    freshness = _freshness(base_revision_id, current_revision_id)
    status = str(row.get("status") or "")
    # 服务端给出**可直接使用的**来源引用：浏览器不能自己算 result hash。
    selection_source = None
    item_source_kind: str | None = "outline_result" if kind == "outline" else None
    item_source_id: str | None = str(row.get("id") or "") if kind == "outline" else None
    item_source_hash: str | None = None
    if kind == "outline" and status == "succeeded" and freshness["state"] == FRESH:
        item_source_hash = workflow_result_hash(result or {})
        selection_source = {
            "kind": "outline_draft",
            "chapter_id": chapter_id,
            "run_id": str(row.get("id") or ""),
            "result_hash": item_source_hash,
            "base_revision_id": str(base_revision_id or ""),
        }
    if kind == "review":
        # B11：审稿报告也要说清「审的是什么」：有冻结来源就是候选，否则是已保存章体。
        run_input = _decode(row.get("input_json"))
        review_source = run_input.get("review_source") if isinstance(run_input, Mapping) else None
        if isinstance(review_source, Mapping) and review_source.get("source_kind"):
            item_source_kind = str(review_source.get("source_kind"))
            item_source_id = str(review_source.get("source_id") or "") or None
            item_source_hash = str(review_source.get("source_hash") or "") or None
        else:
            item_source_kind = "chapter_body"
    return {
        "key": f"run:{row.get('id')}",
        "kind": kind,
        "title": _title((result or {}).get("title") if isinstance(result, Mapping) else "") or f"{kind} 运行",
        "status": status,
        "updated_at": str(row.get("updated_at") or ""),
        "freshness": freshness,
        "base_revision_id": base_revision_id,
        "source_hash": item_source_hash,
        "source_kind": item_source_kind,
        "source_id": item_source_id,
        "selection_source": selection_source,
        "locator": {"kind": "narrative_run", "run_id": str(row.get("id") or "")},
        "error_code": (error or {}).get("code") if isinstance(error, Mapping) else None,
    }


def _candidate_item(
    row: Mapping[str, Any],
    current_revision_id: str | None,
    chapter_id: str,
) -> dict[str, Any] | None:
    kind = CANDIDATE_STATUS_TO_ITEM.get(str(row.get("status") or ""))
    if kind is None:
        return None
    base_revision_id = str(row.get("base_revision_id") or "") or None
    freshness = _freshness(base_revision_id, current_revision_id)
    # 只有「还在待审、且仍基于当前正文」的候选才能直接当送审来源；hash 由服务端算，
    # 正文本身不进投影。
    selection_source = None
    candidate_hash = None
    if kind == "revision" and str(row.get("status") or "") == "staged" and freshness["state"] == FRESH:
        candidate_hash = content_fingerprint(str(row.get("content") or ""))
        selection_source = {
            "kind": "candidate_review",
            "chapter_id": chapter_id,
            "candidate_id": str(row.get("id") or ""),
            "candidate_hash": candidate_hash,
            "base_revision_id": str(base_revision_id or ""),
        }
    return {
        "key": f"candidate:{row.get('id')}",
        "kind": kind,
        "title": _title(row.get("title")) or "修稿候选",
        "status": str(row.get("status") or ""),
        "updated_at": str(row.get("updated_at") or ""),
        "freshness": freshness,
        "base_revision_id": base_revision_id,
        "source_hash": candidate_hash,
        "source_kind": "draft_candidate",
        "source_id": str(row.get("id") or ""),
        "selection_source": selection_source,
        "locator": {
            "kind": "draft_candidate",
            "candidate_id": str(row.get("id") or ""),
            "run_id": str(row.get("narrative_run_id") or ""),
        },
        "error_code": None,
    }


def _artifact_item(row: Mapping[str, Any], current_revision_id: str | None) -> dict[str, Any] | None:
    kind = ARTIFACT_KIND_TO_ITEM.get(str(row.get("kind") or ""))
    if kind is None:
        return None
    status = str(row.get("status") or "")
    manifest = _decode(row.get("source_manifest_json")) or {}
    base = manifest.get("plot_base_revision_id", row.get("base_fingerprint")) if isinstance(manifest, dict) else None
    return {
        "key": f"artifact:{row.get('session_id')}:{row.get('turn_id')}:{row.get('artifact_id')}",
        "kind": kind,
        "title": _title(row.get("title")) or "Agent 成果",
        "status": status,
        "updated_at": str(row.get("updated_at") or "") or str(row.get("created_at") or ""),
        "freshness": _freshness(str(base or "") or None, current_revision_id),
        "base_revision_id": str(base or "") or None,
        "source_hash": str(row.get("content_sha256") or "") or None,
        "source_kind": None,
        "source_id": None,
        "selection_source": None,
        "locator": {
            "kind": "agent_artifact",
            "session_id": str(row.get("session_id") or ""),
            "turn_id": str(row.get("turn_id") or ""),
            "artifact_id": str(row.get("artifact_id") or ""),
        },
        "error_code": None,
    }


class ChapterWorkflowService:
    """One chapter's staged work, bounded and read-only."""

    def __init__(self, store: Any) -> None:
        self.store = store

    # --- queries ------------------------------------------------------------------

    def _rows(self, table: str, columns: str, chapter_id: str, order: str) -> list[dict[str, Any]]:
        with self.store._connect() as connection:
            rows = connection.execute(
                f"SELECT {columns} FROM {table} "
                f"WHERE project_id = ? AND chapter_id = ? "
                f"ORDER BY {order} LIMIT ?",
                (self.store.project_id, chapter_id, SOURCE_ROWS_PER_OWNER),
            ).fetchall()
        # sqlite3.Row 没有 .get()：投影层一律当普通 dict 用。
        return [dict(row) for row in rows]

    def _artifact_rows(self, chapter_id: str) -> list[dict[str, Any]]:
        # Agent artifacts belong to agent.sqlite3. Avoid creating that database
        # from this read-only projection when a project has never used Agent.
        if not self.store.agent_db_path.is_file():
            return []
        from .agent_store import AgentStore

        agent_store = AgentStore(self.store)
        with agent_store._connect() as connection:
            # Agent 表是懒建的：这个库可能从来没有过会话。缺表时就是「没有 Agent 成果」，
            # 不是错误，也不该把一个只读投影变成 500。
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'agent_v2_artifacts'"
            ).fetchone()
            if exists is None:
                return []
            rows = connection.execute(
                "SELECT artifact_id, session_id, turn_id, kind, title, target_chapter_id, "
                "base_fingerprint, content_sha256, source_manifest_json, status, created_at, updated_at "
                "FROM agent_v2_artifacts "
                "WHERE project_id = ? AND target_chapter_id = ? "
                "ORDER BY updated_at DESC, artifact_id DESC LIMIT ?",
                (self.store.project_id, chapter_id, SOURCE_ROWS_PER_OWNER),
            ).fetchall()
        return [dict(row) for row in rows]

    def _collect(self, chapter_id: str, current_revision_id: str | None) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for row in self._rows(
            "narrative_runs",
            "id, kind, status, result_json, error_json, input_json, updated_at",
            chapter_id,
            "updated_at DESC, id DESC",
        ):
            item = _run_item(row, current_revision_id, chapter_id)
            if item is not None:
                items.append(item)
        for row in self._rows(
            "draft_candidates",
            "id, narrative_run_id, base_revision_id, title, content, status, updated_at",
            chapter_id,
            "updated_at DESC, id DESC",
        ):
            item = _candidate_item(row, current_revision_id, chapter_id)
            if item is not None:
                items.append(item)
        for row in self._artifact_rows(chapter_id):
            item = _artifact_item(row, current_revision_id)
            if item is not None:
                items.append(item)
        # 稳定排序：更新时间倒序，key 升序（同一毫秒内不靠插入顺序）。
        items.sort(key=lambda item: (item["updated_at"], item["key"]), reverse=True)
        return items

    # --- projection ----------------------------------------------------------------

    def page(self, chapter_id: str, *, limit: int = DEFAULT_LIMIT, cursor: str | None = None) -> dict[str, Any]:
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise _NotFound()
        current_revision_id = chapter.get("current_revision_id")
        all_items = self._collect(chapter_id, current_revision_id)

        fingerprint = list_fingerprint([
            {"key": item["key"], "status": item["status"], "updated_at": item["updated_at"]}
            for item in all_items
        ])
        start = 0
        if cursor:
            payload = decode_cursor(cursor)
            assert_cursor_list(
                payload,
                project_id=self.store.project_id,
                scope_key=f"chapter-workflow:{chapter_id}",
                fingerprint=fingerprint,
            )
            after_key = str(payload.get("after_key") or "")
            for index, item in enumerate(all_items):
                if item["key"] == after_key:
                    start = index + 1
                    break
            else:
                start = len(all_items)

        size = _clamp(limit)
        page_items = list(all_items[start : start + size])
        page_items, truncated = self._fit_budget(page_items)
        has_more = truncated or start + len(page_items) < len(all_items)
        next_cursor = None
        if has_more and page_items:
            next_cursor = encode_cursor({
                "p": self.store.project_id,
                "s": f"chapter-workflow:{chapter_id}",
                "fp": fingerprint,
                "after_key": page_items[-1]["key"],
            })

        # The next action follows the same visible order as plot handoff.
        from .story_plot_continuity import visible_chapters

        sequence = iter(visible_chapters(self.store))
        following = None
        for row in sequence:
            if row["id"] == chapter_id:
                following = next(sequence, None)
                break
        latest_attempt = all_items[0] if all_items else None
        page = {
            "project_id": self.store.project_id,
            "chapter_id": chapter_id,
            "chapter_revision_id": current_revision_id,
            "chapter_content_hash": chapter.get("content_hash") or None,
            "projection_fingerprint": fingerprint,
            "items": page_items,
            "latest_attempt": latest_attempt,
            "next_chapter": {"id": following["id"], "title": following["title"]} if following else None,
            "next_cursor": next_cursor,
            "has_more": has_more,
        }
        return page

    def _fit_budget(self, items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        """Drop trailing items until the page fits. Returns ``(items, truncated)``."""

        while items:
            page: list[dict[str, Any]] = list(items)
            blob = json.dumps(page, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if len(blob.encode("utf-8")) <= BUDGET_BYTES:
                return page, False
            items = items[:-1]
        return [], False


class _NotFound(Exception):
    """Chapter id not readable inside this project."""

    code = "chapter_not_found"

    def __init__(self, message: str = "章节不存在或不可见。") -> None:
        super().__init__(message)
        self.message = message


ChapterWorkflowNotFound = _NotFound


def for_store(store: Any) -> ChapterWorkflowService:
    return ChapterWorkflowService(store)


__all__ = [
    "ChapterWorkflowService",
    "ChapterWorkflowNotFound",
    "for_store",
    "BUDGET_BYTES",
    "MAX_LIMIT",
    "BlueprintCursorStale",
    "BlueprintValidationError",
]
