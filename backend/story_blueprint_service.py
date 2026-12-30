"""Blueprint product service — the read surface a workspace and an Agent tool use.

What this module owns:

* Composing ``BlueprintCurrent`` for either scope. For a **book** blueprint the
  content is the latest adopted revision, or a virtual, empty, read-only projection
  when the project never wrote one — reading is never a write, so an empty book
  blueprint does not create a head row. For a **chapter** blueprint the content is
  composed from the *live* chapter (``contract.goals`` + ``contract.blueprint``),
  and the ledger is only consulted to check that the adopted revision still matches
  what the chapter currently says.
* The chapter directory: the existing ``chapter_sequence`` order (note_path natural
  order), paged with a versioned cursor, with the blueprint alignment of each row.
* Draft/history reads, and bound paged projections.

What it deliberately does not own:正文 (Markdown), canon, chapter status, the
adoption transaction (B04), Agent tools (B09) and HTTP (B04). Every read here is
side-effect free — ``test_book_read_is_virtual_and_never_mutates`` is the guard.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from . import story_blueprint_repository as repo
from .story_blueprint_rules import (
    BOOK_SCOPE,
    BlueprintValidationError,
    assert_cursor_list,
    assert_proposal_budget,
    blueprint_content_hash,
    chapter_adopted_revision_id,
    chapter_blueprint_projection,
    chapter_metadata_fields,
    decode_cursor,
    empty_book_content,
    encode_cursor,
    list_fingerprint,
    normalize_book_content,
    normalize_chapter_content,
    normalize_content,
    parse_scope_key,
    with_adopted_revision_id,
)
from .story_canonical import canonical_hash
from .story_continuity_hints import evaluate_continuity_status, resolve_predecessor_handoff

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50

ALIGNMENT_EMPTY = "empty"
ALIGNMENT_ADOPTED = "adopted"
ALIGNMENT_EXTERNAL_CHANGE = "external-change"
ALIGNMENT_LEGACY = "legacy"


class BlueprintNotFound(Exception):
    code = "blueprint_not_found"

    def __init__(self, message: str = "蓝图目标不存在或不可见。") -> None:
        super().__init__(message)
        self.message = message


class BlueprintConflict(Exception):
    """CAS/幂等/状态冲突：作者必须刷新或换操作号，而不是重试同一次写入。"""

    status = 409

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clamp(limit: Any, *, default: int = DEFAULT_PAGE_SIZE) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return default
    if value <= 0:
        return default
    return min(value, MAX_PAGE_SIZE)


class BlueprintService:
    """Read/write facade over one project's blueprint tables (writes land in B04)."""

    def __init__(
        self,
        store: Any,
        *,
        artifact_reader: Callable[[str], Mapping[str, Any] | None] | None = None,
    ) -> None:
        self.store = store
        # Agent 成果归 Agent 库所有：这里只收一个**按 id 读**的回调，不自己去另一个库里翻。
        self._artifact_reader = artifact_reader

    # --- helpers -----------------------------------------------------------------

    def _book_dependency(self) -> tuple[str | None, str | None]:
        """The adopted full-book version a chapter action depends on, if any."""

        head = repo.get_head(self.store, BOOK_SCOPE)
        if not head or not head.get("current_revision_id"):
            return None, None
        revision = repo.get_revision(self.store, str(head["current_revision_id"]))
        if revision is None:
            return str(head["current_revision_id"]), None
        return str(revision["id"]), str(revision.get("content_hash") or "")

    def _revision_alignment(self, expected_revision_id: str | None, computed_hash: str) -> str:
        if not expected_revision_id:
            return ALIGNMENT_EMPTY
        revision = repo.get_revision(self.store, expected_revision_id)
        if revision is None:
            return ALIGNMENT_EXTERNAL_CHANGE
        stored_hash = str(revision.get("content_hash") or "")
        return ALIGNMENT_ADOPTED if stored_hash == computed_hash else ALIGNMENT_EXTERNAL_CHANGE

    def _target_ref(self, scope_key: str, content_hash: str, adopted_revision_id: str | None) -> dict[str, Any]:
        book_revision_id, book_hash = self._book_dependency()
        return {
            "scope_key": scope_key,
            "current_content_hash": content_hash,
            "adopted_revision_id": adopted_revision_id,
            "book_revision_id": book_revision_id,
            "book_hash": book_hash,
        }

    # --- current -----------------------------------------------------------------

    def current(self, scope_key: str) -> dict[str, Any]:
        scope = parse_scope_key(scope_key)
        if scope["kind"] == "book":
            return self._current_book()
        return self._current_chapter(str(scope["chapter_id"]))

    def _current_book(self) -> dict[str, Any]:
        head = repo.get_head(self.store, BOOK_SCOPE)
        revision_id = str(head["current_revision_id"]) if head and head.get("current_revision_id") else None
        diagnostics: list[dict[str, Any]] = []
        if revision_id is None:
            content = empty_book_content()
            alignment = ALIGNMENT_EMPTY
            adopted_revision_id = None
        else:
            revision = repo.get_revision(self.store, revision_id)
            if revision is None:
                # 指针指向不存在的版本：不拿空内容冒充，也不清指针。
                content = empty_book_content()
                alignment = ALIGNMENT_EXTERNAL_CHANGE
                adopted_revision_id = revision_id
                diagnostics.append({
                    "code": "adopted_revision_missing",
                    "detail": "全书蓝图当前指针指向的采用版本不存在；已按空态显示，原指针保留。",
                })
            else:
                try:
                    content = normalize_book_content(revision.get("content") or {})
                except BlueprintValidationError as exc:
                    # 存储里的旧内容读不出来：如实报 external-change，不拿空内容冒充已采用。
                    content = empty_book_content()
                    diagnostics.append({
                        "code": "adopted_revision_invalid",
                        "detail": exc.message,
                    })
                adopted_revision_id = revision_id
                computed = blueprint_content_hash(content)
                stored = str(revision.get("content_hash") or "")
                alignment = ALIGNMENT_ADOPTED if stored == computed else ALIGNMENT_EXTERNAL_CHANGE
        content_hash = blueprint_content_hash(content)
        return {
            "project_id": self.store.project_id,
            "scope": {"kind": "book"},
            "content": content,
            "adopted_revision_id": adopted_revision_id,
            "content_hash": content_hash,
            "alignment": alignment,
            "chapter_revision_id": None,
            "chapter_updated_at": None,
            "target_ref": self._target_ref(BOOK_SCOPE, content_hash, adopted_revision_id),
            "draft_source": None,
            "diagnostics": diagnostics,
        }

    def _current_chapter(self, chapter_id: str) -> dict[str, Any]:
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise BlueprintNotFound()
        content, diagnostics = chapter_blueprint_projection(chapter)
        content_hash = blueprint_content_hash(content)
        adopted_revision_id = chapter_adopted_revision_id(chapter)
        alignment = self._revision_alignment(adopted_revision_id, content_hash)
        if alignment == ALIGNMENT_EMPTY:
            head = repo.get_head(self.store, f"chapter:{chapter_id}")
            if head and head.get("current_revision_id"):
                # 台账里还有采用版本，但章节 contract 里的指针不见了：这是别的入口改过 live
                # 字段（Story Commit 恢复也会这样）。不能报 legacy，那会把「采用被改掉」说成
                # 「从来没采用过」。
                alignment = ALIGNMENT_EXTERNAL_CHANGE
                diagnostics.append({
                    "code": "adopted_pointer_missing",
                    "detail": "章节 contract 里已没有采用的蓝图指针，但蓝图历史仍指向一个版本；请重新比较后再采用。",
                })
            elif content["goals"] or content["purpose"] or content["direction"]:
                # 蓝图之前的旧章：保留旧 goals 与 ID，但不宣称这是作者采用过的版本。
                alignment = ALIGNMENT_LEGACY
        scope_key = f"chapter:{chapter_id}"
        continuity = content.get("continuity")
        inherits_from = (
            continuity.get("inherits_from")
            if isinstance(continuity, Mapping) and isinstance(continuity.get("inherits_from"), Mapping)
            else None
        )
        predecessor_handoff = resolve_predecessor_handoff(
            self.store, chapter_id, inherits_from=inherits_from
        )
        continuity_status = evaluate_continuity_status(content, predecessor_handoff)
        if continuity_status["state"] in {"predecessor_changed", "settlement_updated"}:
            diagnostics.append({
                "code": f"continuity_{continuity_status['state']}",
                "detail": continuity_status["reason"],
            })
        return {
            "project_id": self.store.project_id,
            "scope": {"kind": "chapter", "chapter_id": chapter_id},
            "content": content,
            "adopted_revision_id": adopted_revision_id,
            "content_hash": content_hash,
            "alignment": alignment,
            "chapter_revision_id": chapter.get("current_revision_id"),
            "chapter_updated_at": chapter.get("updated_at"),
            "target_ref": self._target_ref(scope_key, content_hash, adopted_revision_id),
            "predecessor_handoff": predecessor_handoff,
            "continuity_status": continuity_status,
            "draft_source": None,
            "diagnostics": diagnostics,
        }

    # --- chapters ----------------------------------------------------------------

    def _chapter_page(
        self, *, limit: int, cursor: str | None
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        # DocumentStore imports StoryStateStore; resolve this read helper only once
        # the store is initialized, keeping the standalone backend import acyclic.
        from .document_store import trashed_document_paths

        trashed = trashed_document_paths(self.store)
        rows = [row for row in self.store.chapter_sequence() if row.get("note_path") not in trashed]
        anchors = [
            {
                "id": str(row.get("id") or ""),
                "note_path": str(row.get("note_path") or ""),
                "current_revision_id": row.get("current_revision_id"),
                "updated_at": row.get("updated_at") or "",
                "title": row.get("title") or "",
            }
            for row in rows
        ]
        fingerprint = list_fingerprint(anchors)
        start = 0
        if cursor:
            payload = decode_cursor(cursor)
            assert_cursor_list(payload, project_id=self.store.project_id, scope_key="chapters", fingerprint=fingerprint)
            after = str(payload.get("after") or "")
            for index, anchor in enumerate(anchors):
                if anchor["note_path"] == after:
                    start = index + 1
                    break
            else:
                start = len(anchors)

        size = _clamp(limit)
        page = anchors[start : start + size]
        page_rows = rows[start : start + size]
        has_more = start + len(page) < len(anchors)
        next_cursor = None
        if has_more and page:
            next_cursor = encode_cursor({
                "p": self.store.project_id,
                "s": "chapters",
                "fp": fingerprint,
                "after": page[-1]["note_path"],
            })
        return page_rows, has_more, next_cursor

    def _chapter_alignment(
        self,
        row: Mapping[str, Any],
        content: Mapping[str, Any],
        revisions: Mapping[str, Mapping[str, Any]],
    ) -> str:
        adopted = chapter_adopted_revision_id(row)
        if adopted:
            revision = revisions.get(adopted)
            return (
                ALIGNMENT_ADOPTED
                if revision is not None and str(revision.get("content_hash") or "") == blueprint_content_hash(content)
                else ALIGNMENT_EXTERNAL_CHANGE
            )
        if content["goals"] or content["purpose"] or content["direction"]:
            return ALIGNMENT_LEGACY
        return ALIGNMENT_EMPTY

    def chapters(self, *, limit: int = DEFAULT_PAGE_SIZE, cursor: str | None = None) -> dict[str, Any]:
        page_rows, has_more, next_cursor = self._chapter_page(limit=limit, cursor=cursor)
        adopted_ids = [
            adopted
            for adopted in (
                chapter_adopted_revision_id(row) for row in page_rows
            )
            if adopted
        ]
        revisions = repo.get_revisions(self.store, adopted_ids)
        items: list[dict[str, Any]] = []
        for row in page_rows:
            content, diagnostics = chapter_blueprint_projection(row)
            content_hash = blueprint_content_hash(content)
            adopted = chapter_adopted_revision_id(row)
            alignment = self._chapter_alignment(row, content, revisions)
            items.append({
                "chapter_id": str(row.get("id") or ""),
                "title": row.get("title") or "",
                "note_path": row.get("note_path") or "",
                "status": row.get("status") or "",
                "current_revision_id": row.get("current_revision_id"),
                "updated_at": row.get("updated_at") or "",
                "scope_key": f"chapter:{row.get('id')}",
                "alignment": alignment,
                "adopted_revision_id": adopted,
                "content_hash": content_hash,
                "diagnostics": diagnostics,
            })
        return {"items": items, "next_cursor": next_cursor, "has_more": has_more}

    def outline(self, *, limit: int = DEFAULT_PAGE_SIZE, cursor: str | None = None) -> dict[str, Any]:
        """Book-level outline: each chapter's purpose and outline beats.

        This is a read-only projection over the existing chapter blueprints; it
        never creates a second outline store. ``alignment`` tells the caller
        whether the chapter blueprint is adopted, legacy, or out of sync.
        """

        page_rows, has_more, next_cursor = self._chapter_page(limit=limit, cursor=cursor)
        adopted_ids = [
            adopted
            for adopted in (
                chapter_adopted_revision_id(row) for row in page_rows
            )
            if adopted
        ]
        revisions = repo.get_revisions(self.store, adopted_ids)
        items: list[dict[str, Any]] = []
        for row in page_rows:
            content, diagnostics = chapter_blueprint_projection(row)
            content_hash = blueprint_content_hash(content)
            adopted = chapter_adopted_revision_id(row)
            alignment = self._chapter_alignment(row, content, revisions)
            items.append({
                "chapter_id": str(row.get("id") or ""),
                "title": row.get("title") or "",
                "note_path": row.get("note_path") or "",
                "status": row.get("status") or "",
                "scope_key": f"chapter:{row.get('id')}",
                "alignment": alignment,
                "adopted_revision_id": adopted,
                "content_hash": content_hash,
                "purpose": content.get("purpose") or "",
                "outline": [dict(beat) for beat in content.get("outline") or []],
                "scene_beats": [dict(beat) for beat in content.get("scene_beats") or []],
                "diagnostics": diagnostics,
            })
        return {"items": items, "next_cursor": next_cursor, "has_more": has_more}

    # --- drafts / history --------------------------------------------------------

    def drafts(self, scope_key: str, *, limit: int = DEFAULT_PAGE_SIZE, cursor: str | None = None) -> dict[str, Any]:
        parse_scope_key(scope_key)
        after = None
        if cursor:
            payload = decode_cursor(cursor)
            fingerprint = self._drafts_fingerprint(scope_key)
            assert_cursor_list(payload, project_id=self.store.project_id, scope_key=scope_key, fingerprint=fingerprint)
            after = (str(payload.get("after_updated_at") or ""), str(payload.get("after_id") or ""))
        size = _clamp(limit)
        rows = repo.list_drafts(self.store, scope_key, limit=size + 1, after=after)
        has_more = len(rows) > size
        page = rows[:size]
        next_cursor = None
        if has_more and page:
            next_cursor = encode_cursor({
                "p": self.store.project_id,
                "s": scope_key,
                "fp": self._drafts_fingerprint(scope_key),
                "after_updated_at": page[-1]["updated_at"],
                "after_id": page[-1]["id"],
            })
        return {
            "project_id": self.store.project_id,
            "scope_key": scope_key,
            "items": [self._draft_summary(row) for row in page],
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def pending_proposals(self, *, limit: int = 50) -> dict[str, Any]:
        """跨 scope 的待处理提案收件箱。

        每条带上作者看得懂的范围名（全书蓝图 / 章节标题），因为收件箱里没有
        "当前 scope" 这个上下文可以依赖。
        """

        size = max(1, min(int(limit), MAX_PAGE_SIZE))
        rows = repo.list_pending_drafts(self.store, limit=size)
        titles = {
            str(chapter.get("id")): str(chapter.get("title") or "")
            for chapter in self.store.list_chapters()
        }
        items: list[dict[str, Any]] = []
        for row in rows:
            summary = self._draft_summary(row)
            scope_key = str(row.get("scope_key") or "")
            if scope_key == BOOK_SCOPE:
                summary["scope_kind"] = "book"
                summary["scope_label"] = "全书蓝图"
                summary["chapter_id"] = None
            else:
                chapter_id = scope_key.split(":", 1)[1] if ":" in scope_key else ""
                summary["scope_kind"] = "chapter"
                summary["scope_label"] = titles.get(chapter_id) or chapter_id
                summary["chapter_id"] = chapter_id
            items.append(summary)
        return {
            "project_id": self.store.project_id,
            "items": items,
            "count": len(items),
        }

    def _drafts_fingerprint(self, scope_key: str) -> str:
        rows = repo.list_drafts(self.store, scope_key, limit=MAX_PAGE_SIZE * 4)
        return list_fingerprint([
            {"id": row["id"], "revision": row["revision"], "status": row["status"], "updated_at": row["updated_at"]}
            for row in rows
        ])

    def _draft_freshness(self, row: Mapping[str, Any]) -> dict[str, str]:
        freshness = row.get("freshness") or {"state": "fresh", "reason": ""}
        if row.get("status") != "proposed" or row.get("origin") != "ai":
            return dict(freshness)
        if freshness.get("state") != "fresh":
            return dict(freshness)

        if not row.get("base_content_hash") or "base_adopted_revision_id" not in row:
            return {"state": "unverifiable", "reason": "提案缺少生成时的蓝图版本指纹，无法核对基础版本。"}

        scope_key = str(row.get("scope_key") or "")
        try:
            current = self.current(scope_key)
        except BlueprintNotFound:
            return {"state": "stale", "reason": "提案对应的蓝图目标已不存在。"}
        except BlueprintValidationError:
            return {"state": "unverifiable", "reason": "当前蓝图无法读取，提案基础版本无法核验。"}

        if row.get("base_content_hash") != current.get("content_hash"):
            return {"state": "stale", "reason": "基础蓝图内容已变化。"}
        if row.get("base_adopted_revision_id") != current.get("adopted_revision_id"):
            return {"state": "stale", "reason": "当前采用版本已变化。"}

        scope = parse_scope_key(scope_key)
        if scope["kind"] == "chapter":
            if "base_book_revision_id" not in row:
                return {"state": "unverifiable", "reason": "提案缺少生成时的全书版本指纹，无法核验章节依赖。"}
            target_ref = current.get("target_ref")
            if not isinstance(target_ref, Mapping):
                return {"state": "unverifiable", "reason": "当前全书版本无法读取，章节提案依赖无法核验。"}
            if row.get("base_book_revision_id") != target_ref.get("book_revision_id"):
                return {"state": "stale", "reason": "基础全书版本已变化。"}
            row_content = row.get("content")
            continuity = row_content.get("continuity") if isinstance(row_content, Mapping) else None
            inherits_from = (
                continuity.get("inherits_from")
                if isinstance(continuity, Mapping) and isinstance(continuity.get("inherits_from"), Mapping)
                else None
            )
            if inherits_from and inherits_from.get("chapter_id") and (
                inherits_from.get("blueprint_revision_id") or inherits_from.get("settlement_id")
            ):
                handoff = resolve_predecessor_handoff(
                    self.store, str(scope["chapter_id"]), inherits_from=inherits_from
                )
                expected_bp_rev = inherits_from.get("blueprint_revision_id")
                if expected_bp_rev and handoff.get("blueprint_revision_id") != expected_bp_rev:
                    return {"state": "stale", "reason": "上游章节蓝图已改版，本提案的承接状态已过期。"}
                expected_settle_id = inherits_from.get("settlement_id")
                if expected_settle_id and handoff.get("settlement_id") != expected_settle_id:
                    return {"state": "stale", "reason": "上游章节结算状态已更新，本提案的承接状态已过期。"}

        return dict(freshness)

    def _draft_summary(self, row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "scope_key": row["scope_key"],
            "revision": row["revision"],
            "origin": row.get("origin"),
            "status": row.get("status"),
            "content_hash": row.get("content_hash"),
            "base_content_hash": row.get("base_content_hash"),
            "base_adopted_revision_id": row.get("base_adopted_revision_id"),
            "base_book_revision_id": row.get("base_book_revision_id"),
            "source": row.get("source"),
            "freshness": self._draft_freshness(row),
            "created_at": row.get("created_at") or "",
            "updated_at": row.get("updated_at") or "",
        }

    def draft(self, draft_id: str) -> dict[str, Any]:
        row = repo.get_draft(self.store, draft_id)
        if row is None:
            raise BlueprintNotFound("蓝图草稿不存在或不可见。")
        summary = self._draft_summary(row)
        summary["content"] = row.get("content") or {}
        summary["dependency"] = row.get("dependency") or {}
        return summary

    def history(self, scope_key: str, *, limit: int = DEFAULT_PAGE_SIZE, cursor: str | None = None) -> dict[str, Any]:
        parse_scope_key(scope_key)
        fingerprint = self._history_fingerprint(scope_key)
        after = None
        if cursor:
            payload = decode_cursor(cursor)
            assert_cursor_list(payload, project_id=self.store.project_id, scope_key=scope_key, fingerprint=fingerprint)
            after = (str(payload.get("after_adopted_at") or ""), str(payload.get("after_id") or ""))
        size = _clamp(limit)
        rows = repo.list_revisions(self.store, scope_key, limit=size + 1, after=after)
        has_more = len(rows) > size
        page = rows[:size]
        next_cursor = None
        if has_more and page:
            next_cursor = encode_cursor({
                "p": self.store.project_id,
                "s": scope_key,
                "fp": fingerprint,
                "after_adopted_at": page[-1].get("adopted_at") or "",
                "after_id": page[-1]["id"],
            })
        return {
            "project_id": self.store.project_id,
            "scope_key": scope_key,
            "items": [self._revision_summary(row) for row in page],
            "next_cursor": next_cursor,
            "has_more": has_more,
        }

    def _history_fingerprint(self, scope_key: str) -> str:
        rows = repo.list_revisions(self.store, scope_key, limit=MAX_PAGE_SIZE * 4)
        return list_fingerprint([{"id": row["id"], "adopted_at": row.get("adopted_at") or ""} for row in rows])

    def _revision_summary(self, row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "scope_key": row["scope_key"],
            "content_hash": row.get("content_hash"),
            "parent_revision_id": row.get("parent_revision_id"),
            "draft_id": row.get("draft_id"),
            "source": row.get("source") or {},
            "adopted_at": row.get("adopted_at") or "",
            "created_at": row.get("created_at") or "",
        }

    def revision(self, revision_id: str) -> dict[str, Any]:
        row = repo.get_revision(self.store, revision_id)
        if row is None:
            raise BlueprintNotFound("蓝图版本不存在或不可见。")
        summary = self._revision_summary(row)
        summary["content"] = row.get("content") or {}
        return summary

    # --- writes (B04) --------------------------------------------------------------

    def _fingerprint(self, kind: str, payload: Mapping[str, Any]) -> str:
        return canonical_hash({"kind": kind, "project_id": self.store.project_id, **payload})

    def _replay(self, *, operation_id: str, kind: str, input_fingerprint: str) -> dict[str, Any] | None:
        """Same operation + same input ⇒ the original receipt; same id + different input ⇒ 409."""

        if not operation_id or not str(operation_id).strip():
            raise BlueprintValidationError("operation_required", "缺少操作号；无法保证幂等。")
        existing = repo.get_operation(self.store, operation_id)
        if existing is None:
            return None
        if existing["kind"] != kind or existing["input_fingerprint"] != input_fingerprint:
            raise BlueprintConflict(
                "operation_conflict",
                "同一操作号被用于不同的输入；请换一个操作号重试。",
            )
        receipt = dict(existing["receipt"] or {})
        return receipt

    def save_draft(
        self,
        *,
        scope_key: str,
        content: Mapping[str, Any],
        base_content_hash: str | None,
        base_adopted_revision_id: str | None,
        base_book_revision_id: str | None,
        operation_id: str,
        draft_id: str | None = None,
        expected_draft_revision: int | None = None,
    ) -> dict[str, Any]:
        """保存工作副本。保存**不是**采用：current/正文/正典都不变。"""

        scope = parse_scope_key(scope_key)
        if scope["kind"] == "chapter" and not repo.chapter_exists(self.store, str(scope["chapter_id"])):
            raise BlueprintNotFound()
        normalized = normalize_content(content, scope)
        content_hash = blueprint_content_hash(normalized)
        fingerprint = self._fingerprint("save_draft", {
            "scope_key": scope_key,
            "content_hash": content_hash,
            "base_content_hash": base_content_hash or "",
            "base_adopted_revision_id": base_adopted_revision_id,
            "base_book_revision_id": base_book_revision_id,
            "draft_id": draft_id,
            "expected_draft_revision": expected_draft_revision,
        })

        with self.store.transaction(immediate=True):
            replay = self._replay(operation_id=operation_id, kind="save_draft", input_fingerprint=fingerprint)
            if replay is not None:
                return replay
            current = self.current(scope_key)
            if draft_id is None:
                if base_content_hash and base_content_hash != current["content_hash"]:
                    raise BlueprintConflict("blueprint_stale", "蓝图已经变化；请刷新后再保存副本。")
                new_id = self.store._new_id("blueprint_draft")
                repo.insert_draft(
                    self.store,
                    draft_id=new_id,
                    scope_key=scope_key,
                    revision=1,
                    origin="manual",
                    status="editing",
                    content=normalized,
                    content_hash=content_hash,
                    base_content_hash=current["content_hash"],
                    base_adopted_revision_id=current["adopted_revision_id"],
                    base_book_revision_id=current["target_ref"]["book_revision_id"],
                )
                saved = repo.get_draft(self.store, new_id)
            else:
                existing = repo.get_draft(self.store, draft_id)
                if existing is None or existing["scope_key"] != scope_key:
                    raise BlueprintNotFound("蓝图草稿不存在或不属于该作用域。")
                if existing["status"] != "editing":
                    raise BlueprintConflict("draft_not_editable", "只有编辑中的手工副本可以保存。")
                if expected_draft_revision is None:
                    raise BlueprintValidationError("revision_required", "保存已有副本必须带 expected_draft_revision。")
                if not repo.update_draft(
                    self.store,
                    draft_id,
                    expected_revision=int(expected_draft_revision),
                    status="editing",
                    content=normalized,
                    content_hash=content_hash,
                ):
                    raise BlueprintConflict("draft_conflict", "草稿已被其他改动更新；请刷新后重试。")
                saved = repo.get_draft(self.store, draft_id)
            assert saved is not None  # noqa: S101 - written in this transaction
            receipt = {
                "project_id": self.store.project_id,
                "operation_id": operation_id,
                "scope_key": scope_key,
                "draft_id": saved["id"],
                "revision": saved["revision"],
                "status": saved["status"],
                "content_hash": saved["content_hash"],
                "base_content_hash": saved["base_content_hash"],
                "updated_at": saved["updated_at"],
            }
            repo.insert_operation(
                self.store,
                operation_id=operation_id,
                kind="save_draft",
                input_fingerprint=fingerprint,
                status="applied",
                receipt=receipt,
            )
        return receipt

    def _apply_adoption(
        self,
        *,
        scope_key: str,
        content: Mapping[str, Any],
        content_hash: str,
        draft_id: str | None,
        parent_revision_id: str | None,
        source: Mapping[str, Any],
    ) -> str:
        """Write the immutable revision and move the pointer. Caller owns the transaction.

        Chapter scope updates the live chapter's contract/metadata (never its status,
        note_path, content hash or content revision) and the ledger is written **in the
        same transaction**, so there is no window where the pointer moved and the target
        did not.
        """

        scope = parse_scope_key(scope_key)
        revision_id = self.store._new_id("blueprint_rev")
        if scope["kind"] == "book":
            repo.insert_revision(
                self.store,
                revision_id=revision_id,
                scope_key=scope_key,
                content=content,
                content_hash=content_hash,
                parent_revision_id=parent_revision_id,
                draft_id=draft_id,
                source=source,
            )
            repo.upsert_head(
                self.store, scope_key=scope_key, chapter_id=None, current_revision_id=revision_id
            )
            return revision_id

        chapter_id = str(scope["chapter_id"])
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            raise BlueprintNotFound()
        patch = with_adopted_revision_id(content, revision_id)
        existing_contract = chapter.get("contract")
        existing_contract = dict(existing_contract) if isinstance(existing_contract, Mapping) else {}
        old_blueprint = existing_contract.get("blueprint")
        merged_contract = dict(existing_contract)
        merged_contract["goals"] = patch["goals"]
        merged_contract["blueprint"] = {
            **(dict(old_blueprint) if isinstance(old_blueprint, Mapping) else {}),
            **patch["blueprint"],
        }
        self.store.update_chapter(
            chapter_id,
            contract=merged_contract,
            expected_updated_at=chapter.get("updated_at"),
            **chapter_metadata_fields(content),
        )
        repo.insert_revision(
            self.store,
            revision_id=revision_id,
            scope_key=scope_key,
            content=content,
            content_hash=content_hash,
            parent_revision_id=parent_revision_id,
            draft_id=draft_id,
            source=source,
        )
        repo.upsert_head(
            self.store, scope_key=scope_key, chapter_id=chapter_id, current_revision_id=revision_id
        )
        return revision_id

    def adopt(
        self,
        *,
        draft_id: str,
        expected_draft_revision: int,
        expected_current_hash: str,
        expected_adopted_revision_id: str | None,
        operation_id: str,
    ) -> dict[str, Any]:
        """作者明确采用一份草稿：CAS 校验 + 不可变版本 + 指针 + 草稿结算，全在一次事务。"""

        fingerprint = self._fingerprint("adopt", {
            "draft_id": draft_id,
            "expected_draft_revision": expected_draft_revision,
            "expected_current_hash": expected_current_hash,
            "expected_adopted_revision_id": expected_adopted_revision_id,
        })
        with self.store.transaction(immediate=True):
            replay = self._replay(operation_id=operation_id, kind="adopt", input_fingerprint=fingerprint)
            if replay is not None:
                return replay
            draft = repo.get_draft(self.store, draft_id)
            if draft is None:
                raise BlueprintNotFound("蓝图草稿不存在或不可见。")
            scope_key = str(draft["scope_key"])
            if draft["revision"] != int(expected_draft_revision):
                raise BlueprintConflict("draft_conflict", "草稿已变化；请刷新后重新比较再采用。")
            if draft["status"] not in ("editing", "proposed"):
                raise BlueprintConflict("draft_not_editable", "该草稿已经结算过，不能再次采用。")
            current = self.current(scope_key)
            if current["content_hash"] != expected_current_hash:
                raise BlueprintConflict("blueprint_stale", "当前蓝图已变化；请刷新后重新比较再采用。")
            if current["adopted_revision_id"] != expected_adopted_revision_id:
                raise BlueprintConflict("blueprint_stale", "当前采用版本已变化；请刷新后重新比较再采用。")
            revision_id = self._apply_adoption(
                scope_key=scope_key,
                content=draft["content"],
                content_hash=str(draft["content_hash"]),
                draft_id=draft["id"],
                parent_revision_id=current["adopted_revision_id"],
                source={"kind": "draft_adoption", "draft_id": draft["id"]},
            )
            if not repo.update_draft(
                self.store, draft_id, expected_revision=int(expected_draft_revision), status="adopted"
            ):
                raise BlueprintConflict("draft_conflict", "草稿在采用过程中变化；本次未采用。")
            receipt = {
                "project_id": self.store.project_id,
                "operation_id": operation_id,
                "scope_key": scope_key,
                "revision_id": revision_id,
                "content_hash": draft["content_hash"],
                "adopted_from_draft_id": draft["id"],
            }
            repo.insert_operation(
                self.store,
                operation_id=operation_id,
                kind="adopt",
                input_fingerprint=fingerprint,
                status="applied",
                receipt=receipt,
            )
        return receipt

    def stage_proposal(
        self,
        *,
        target_snapshot: Mapping[str, Any],
        content: Mapping[str, Any],
        source: Mapping[str, Any],
        operation_id: str,
    ) -> dict[str, Any]:
        """AI 只能**暂存**提案：不采用、不改 current、不写正文、不碰正典。

        `target_snapshot` 是服务端在生成前冻结的目标指纹（scope + 当前内容 hash + 采用指针 +
        全书依赖）。任何一项在生成期间变化，提案就作废 —— 宁可让作者重新生成，也不要拿一份
        基于旧规划的提案出现在作者面前。

        幂等按工具调用（operation_id）算：同一个 tool call 只会暂存一份提案。
        """

        scope_key = str(target_snapshot.get("scope_key") or "")
        scope = parse_scope_key(scope_key)
        if scope["kind"] == "chapter" and not repo.chapter_exists(self.store, str(scope["chapter_id"])):
            raise BlueprintNotFound()
        normalized = normalize_content(content, scope)
        assert_proposal_budget(normalized)
        content_hash = blueprint_content_hash(normalized)
        source = dict(source or {})
        fingerprint = self._fingerprint("stage_proposal", {
            "scope_key": scope_key,
            "content_hash": content_hash,
            "expected_current_hash": target_snapshot.get("current_content_hash"),
            "expected_adopted_revision_id": target_snapshot.get("adopted_revision_id"),
            "expected_book_revision_id": target_snapshot.get("book_revision_id"),
            "source_id": source.get("id"),
            "source_hash": source.get("hash"),
        })

        with self.store.transaction(immediate=True):
            replay = self._replay(operation_id=operation_id, kind="stage_proposal", input_fingerprint=fingerprint)
            if replay is not None:
                return replay
            current = self.current(scope_key)
            if current["content_hash"] != target_snapshot.get("current_content_hash"):
                raise BlueprintConflict("blueprint_stale", "目标蓝图已变化；提案已作废，请重新生成。")
            if current["adopted_revision_id"] != target_snapshot.get("adopted_revision_id"):
                if current["adopted_revision_id"] and not target_snapshot.get("adopted_revision_id"):
                    raise BlueprintConflict(
                        "blueprint_stale",
                        "缺少 expected_adopted_revision_id（目标蓝图存在已采用版本）；请从 read_blueprint 返回的 target.adopted_revision_id 原样回传后重试，提案已作废。",
                    )
                raise BlueprintConflict("blueprint_stale", "目标蓝图的采用版本已变化；提案已作废。")
            book_revision_id, book_hash = self._book_dependency()
            if str(target_snapshot.get("book_revision_id") or "") != str(book_revision_id or ""):
                if book_revision_id and not str(target_snapshot.get("book_revision_id") or ""):
                    raise BlueprintConflict(
                        "blueprint_stale",
                        "缺少 expected_book_revision_id（全书蓝图存在已采用版本）；请从 read_blueprint 返回的 target.book_revision_id 原样回传后重试，提案已作废。",
                    )
                raise BlueprintConflict("blueprint_stale", "全书蓝图已变化；本章提案已作废。")
            draft_id = self.store._new_id("blueprint_draft")
            repo.insert_draft(
                self.store,
                draft_id=draft_id,
                scope_key=scope_key,
                revision=1,
                origin="ai",
                status="proposed",
                content=normalized,
                content_hash=content_hash,
                base_content_hash=str(target_snapshot.get("current_content_hash") or ""),
                base_adopted_revision_id=target_snapshot.get("adopted_revision_id"),
                base_book_revision_id=book_revision_id,
                source=source,
                dependency={
                    "current_content_hash": target_snapshot.get("current_content_hash"),
                    "adopted_revision_id": target_snapshot.get("adopted_revision_id"),
                    "book_revision_id": book_revision_id,
                    "book_hash": book_hash,
                },
                freshness={"state": "fresh", "reason": ""},
            )
            stored = repo.get_draft(self.store, draft_id)
            assert stored is not None  # noqa: S101 - written in this transaction
            proposal = self._draft_summary(stored)
            receipt = {
                "project_id": self.store.project_id,
                "operation_id": operation_id,
                "scope_key": scope_key,
                "proposal": proposal,
            }
            repo.insert_operation(
                self.store,
                operation_id=operation_id,
                kind="stage_proposal",
                input_fingerprint=fingerprint,
                status="applied",
                receipt=receipt,
            )
        return receipt

    # --- 从服务端成果转提案（B09） -------------------------------------------------

    @staticmethod
    def _not_convertible() -> BlueprintValidationError:
        return BlueprintValidationError(
            "blueprint_source_not_convertible",
            "这份成果不能无损转成蓝图提案；请手工复制你要的部分。",
        )

    def proposal_from_source(
        self,
        *,
        target_ref: Mapping[str, Any],
        source_kind: str,
        source_id: str,
        source_hash: str,
        operation_id: str,
    ) -> dict[str, Any]:
        """把作者选定的一份**服务端成果**转成提案，仍然只是 `proposed`。

        顺序是硬性的：先按 `target_ref` 核对**当前**蓝图（冻结目标），再去服务端读来源。
        目标在这中间变了就整个作废 —— 宁可让作者重新选一次，也不把一份基于旧规划的
        提案摆到他面前。转换只往草稿表写一条 `proposed`：采用或另存手工副本仍由作者点。

        能无损转的只有协议里写明的字段：成功的 `direction` 成果→本章 `direction`，
        成功的 `outline` 成果→按行成为 `outline` 节拍，结构化 Agent 成果→manifest 里那份
        合格 BlueprintContent；其他字段一律保留当前规划。转不了就明确拒绝并让作者手工复制，
        不做「大体上像」的猜测。
        """

        target = dict(target_ref or {})
        scope_key = str(target.get("scope_key") or "")
        if not scope_key:
            raise BlueprintValidationError("blueprint_target_invalid", "缺少目标作用域。")
        current = self.current(scope_key)
        if str(target.get("current_content_hash") or "") != str(current["content_hash"]):
            raise BlueprintConflict("blueprint_stale", "目标蓝图已变化；请重新选择来源再转换。")
        if target.get("adopted_revision_id") != current["adopted_revision_id"]:
            raise BlueprintConflict("blueprint_stale", "目标蓝图的采用版本已变化；请重新选择来源。")
        book_revision_id, _book_hash = self._book_dependency()
        if str(target.get("book_revision_id") or "") != str(book_revision_id or ""):
            raise BlueprintConflict("blueprint_stale", "全书蓝图依赖已变化；请重新选择来源。")

        content, source = self._content_from_source(
            scope=parse_scope_key(scope_key),
            source_kind=str(source_kind),
            source_id=str(source_id),
            source_hash=str(source_hash),
            current_content=current["content"],
        )
        return self.stage_proposal(
            target_snapshot={
                "scope_key": scope_key,
                "current_content_hash": current["content_hash"],
                "adopted_revision_id": current["adopted_revision_id"],
                "book_revision_id": book_revision_id,
            },
            content=content,
            source=source,
            operation_id=operation_id,
        )

    def _content_from_source(
        self,
        *,
        scope: Mapping[str, Any],
        source_kind: str,
        source_id: str,
        source_hash: str,
        current_content: Any,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """读出来源并映射成提案内容；读不到/对不上/转不了各自有明确的码。"""

        if source_kind in {"direction_result", "outline_result"}:
            # 惰性导入：story_workflow_sources 会拖进 story_documents，而 story_state 又在导入本模块。
            from .story_workflow_sources import workflow_result_hash

            expected_kind = "direction" if source_kind == "direction_result" else "outline"
            chapter_id = str(scope.get("chapter_id") or "")
            if scope.get("kind") != "chapter" or not chapter_id:
                raise BlueprintValidationError(
                    "blueprint_source_unavailable", "这条成果只能转成本章蓝图。"
                )
            run = self._narrative_run(source_id)
            if str(run.get("chapter_id") or "") != chapter_id:
                raise BlueprintValidationError("blueprint_source_unavailable", "这条成果不属于本章。")
            if str(run.get("kind") or "") != expected_kind or str(run.get("status") or "") != "succeeded":
                raise BlueprintValidationError(
                    "blueprint_source_unavailable",
                    "只有成功的 direction/outline 成果能转成提案。",
                )
            result = run.get("result") if isinstance(run.get("result"), Mapping) else {}
            actual_hash = workflow_result_hash(result)
            if actual_hash != source_hash:
                raise BlueprintConflict("blueprint_source_stale", "这条成果的内容已变化；请重新选择来源。")
            base = dict(current_content) if isinstance(current_content, Mapping) else {}
            if expected_kind == "direction":
                text = str(result.get("direction") or "").strip()
                if not text:
                    raise self._not_convertible()
                base["direction"] = text
            else:
                beats = [
                    line.strip()
                    for line in str(result.get("outline") or "").splitlines()
                    if line.strip()
                ]
                if not beats:
                    raise self._not_convertible()
                base["outline"] = [
                    {"id": f"beat_{index + 1}", "text": line} for index, line in enumerate(beats)
                ]
            return normalize_content(base, scope), {
                "kind": "proposal_from_source",
                "id": source_id,
                "hash": actual_hash,
                "converted_from": source_kind,
            }

        if source_kind == "artifact":
            artifact = self._artifact_reader(source_id) if self._artifact_reader is not None else None
            if not isinstance(artifact, Mapping):
                raise BlueprintNotFound("找不到这份 Agent 成果。")
            if scope.get("kind") != "chapter" or str(artifact.get("target_chapter_id") or "") != str(
                scope.get("chapter_id") or ""
            ):
                # 结构化成果必须与目标同一个 project/scope，否则不是「这一章的规划」。
                raise self._not_convertible()
            if str(artifact.get("content_sha256") or "") != source_hash:
                raise BlueprintConflict("blueprint_source_stale", "这份 Agent 成果的内容已变化；请重新选择。")
            manifest = artifact.get("source_manifest")
            manifest = manifest if isinstance(manifest, Mapping) else {}
            if str(manifest.get("project_id") or "") != str(self.store.project_id):
                raise self._not_convertible()
            blueprint_content = manifest.get("blueprint_content")
            if not isinstance(blueprint_content, Mapping):
                # 普通正文/无关成果没有蓝图内容：明确拒绝，让作者手工复制。
                raise self._not_convertible()
            try:
                normalized = normalize_content(blueprint_content, scope)
            except BlueprintValidationError as exc:
                raise self._not_convertible() from exc
            return normalized, {
                "kind": "proposal_from_source",
                "id": source_id,
                "hash": source_hash,
                "converted_from": "artifact",
            }

        raise BlueprintValidationError("blueprint_source_invalid", "不支持的来源类型。")

    def _narrative_run(self, run_id: str) -> Mapping[str, Any]:
        from .story_narrative import NarrativeError, NarrativeStore

        try:
            return NarrativeStore(self.store).get_run(run_id, sync_job=False)
        except NarrativeError as exc:
            raise BlueprintValidationError("blueprint_source_unavailable", "找不到这条成果。") from exc

    def reject(
        self,
        *,
        draft_id: str,
        expected_draft_revision: int,
        operation_id: str,
    ) -> dict[str, Any]:
        """拒绝一份 AI 提案；手工副本不属于这条路径。"""

        fingerprint = self._fingerprint("reject", {
            "draft_id": draft_id,
            "expected_draft_revision": expected_draft_revision,
        })
        with self.store.transaction(immediate=True):
            replay = self._replay(operation_id=operation_id, kind="reject", input_fingerprint=fingerprint)
            if replay is not None:
                return replay
            draft = repo.get_draft(self.store, draft_id)
            if draft is None:
                raise BlueprintNotFound("蓝图草稿不存在或不可见。")
            if draft["status"] != "proposed":
                raise BlueprintConflict(
                    "draft_not_proposed",
                    "只有 AI 提案可以拒绝；手工副本请继续编辑或丢弃。",
                )
            if not repo.update_draft(
                self.store, draft_id, expected_revision=int(expected_draft_revision), status="rejected"
            ):
                raise BlueprintConflict("draft_conflict", "提案已变化；请刷新后重试。")
            updated = repo.get_draft(self.store, draft_id)
            assert updated is not None  # noqa: S101 - written in this transaction
            receipt = {
                "project_id": self.store.project_id,
                "operation_id": operation_id,
                "scope_key": updated["scope_key"],
                "draft_id": draft_id,
                "status": "rejected",
                "revision": updated["revision"],
            }
            repo.insert_operation(
                self.store,
                operation_id=operation_id,
                kind="reject",
                input_fingerprint=fingerprint,
                status="applied",
                receipt=receipt,
            )
        return receipt

    def restore(
        self,
        *,
        revision_id: str,
        expected_current_hash: str,
        expected_adopted_revision_id: str | None,
        operation_id: str,
    ) -> dict[str, Any]:
        """恢复历史版本：**新增**一个采用版本，历史行不被原地修改。"""

        fingerprint = self._fingerprint("restore", {
            "revision_id": revision_id,
            "expected_current_hash": expected_current_hash,
            "expected_adopted_revision_id": expected_adopted_revision_id,
        })
        with self.store.transaction(immediate=True):
            replay = self._replay(operation_id=operation_id, kind="restore", input_fingerprint=fingerprint)
            if replay is not None:
                return replay
            revision = repo.get_revision(self.store, revision_id)
            if revision is None:
                raise BlueprintNotFound("蓝图版本不存在或不可见。")
            scope_key = str(revision["scope_key"])
            scope = parse_scope_key(scope_key)
            content = normalize_content(revision.get("content") or {}, scope)
            content_hash = blueprint_content_hash(content)
            current = self.current(scope_key)
            if current["content_hash"] != expected_current_hash:
                raise BlueprintConflict("blueprint_stale", "当前蓝图已变化；请刷新后重新比较再恢复。")
            if current["adopted_revision_id"] != expected_adopted_revision_id:
                raise BlueprintConflict("blueprint_stale", "当前采用版本已变化；请刷新后重新比较再恢复。")
            new_revision_id = self._apply_adoption(
                scope_key=scope_key,
                content=content,
                content_hash=content_hash,
                draft_id=revision.get("draft_id"),
                parent_revision_id=current["adopted_revision_id"],
                source={"kind": "restore", "from_revision_id": revision_id},
            )
            receipt = {
                "project_id": self.store.project_id,
                "operation_id": operation_id,
                "scope_key": scope_key,
                "revision_id": new_revision_id,
                "content_hash": content_hash,
                "restored_from_revision_id": revision_id,
            }
            repo.insert_operation(
                self.store,
                operation_id=operation_id,
                kind="restore",
                input_fingerprint=fingerprint,
                status="applied",
                receipt=receipt,
            )
        return receipt

    def operation(self, operation_id: str) -> dict[str, Any]:
        """只读核对一个操作号：absent 或已应用的 kind/指纹/回执。绝不自动重发。"""

        row = repo.get_operation(self.store, operation_id)
        if row is None:
            return {
                "project_id": self.store.project_id,
                "operation_id": operation_id,
                "status": "absent",
            }
        return {
            "project_id": self.store.project_id,
            "operation_id": operation_id,
            "status": row["status"],
            "kind": row["kind"],
            "input_fingerprint": row["input_fingerprint"],
            "receipt": row["receipt"],
        }


def for_store(store: Any) -> BlueprintService:
    """Wiring entry point used by the ``StoryStateStore`` facade."""

    return BlueprintService(store)


__all__ = [
    "BlueprintService",
    "BlueprintNotFound",
    "BlueprintConflict",
    "for_store",
    "blueprint_content_hash",
    "canonical_hash",
    "BlueprintValidationError",
]
