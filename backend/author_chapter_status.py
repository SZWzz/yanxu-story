"""Explicit author chapter status changes; no document write or model call."""
from __future__ import annotations

from typing import Any

from .story_material_operations import operation_hash, run_with_receipt
from .story_state import StoryStateError
from .story_state_base import StoryRevisionError


def change_author_chapter_status(adapter: Any, chapter_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    fields = {"status", "operation_id", "expected_revision_id", "expected_updated_at", "expected_content_hash"}
    if set(payload) != fields or any(not isinstance(payload.get(key), str) or not payload[key].strip() for key in fields):
        raise StoryStateError("status, operation_id and saved chapter version are required")
    if payload["status"] not in {"completed", "drafting"} or len(payload["operation_id"]) > 200:
        raise StoryStateError("unsupported author status or operation id")
    store = adapter.store

    def apply() -> dict[str, Any]:
        chapter = store.get_chapter(chapter_id)
        if chapter is None:
            raise StoryRevisionError("chapter_not_found", "章节不存在。", status=404)
        if chapter["status"] == "archived":
            raise StoryRevisionError("chapter_archived", "归档章节不能直接恢复或确认完成。", status=409)
        if any(chapter[key] != payload[expected] for key, expected in (
            ("current_revision_id", "expected_revision_id"),
            ("updated_at", "expected_updated_at"),
            ("content_hash", "expected_content_hash"),
        )):
            raise StoryRevisionError("revision_conflict", "章节已变化，请重新查看当前保存版本。", status=409)
        try:
            updated = adapter.update(
                chapter_id, status=payload["status"],
                expected_revision_id=payload["expected_revision_id"],
                expected_updated_at=payload["expected_updated_at"],
                expected_content_fingerprint=payload["expected_content_hash"],
            )
        except StoryStateError as exc:
            raise StoryRevisionError("revision_conflict", "正文已变化或无法读取，请先打开正文核对。", status=409) from exc
        commit = store.create_commit(message=f"作者确认章节状态：{chapter['title']} → {payload['status']}", author="author")
        return {"chapter_id": chapter_id, "status": updated["status"],
                "current_revision_id": updated["current_revision_id"], "updated_at": updated["updated_at"],
                "commit_id": commit["id"], "operation_id": payload["operation_id"]}

    # Status, snapshot and receipt share the existing project transaction. A failed
    # snapshot rolls all three back; a lost HTTP response can read the same receipt.
    with store.transaction(immediate=True):
        receipt = run_with_receipt(store, operation_id=payload["operation_id"], kind="author_chapter_status",
                                   payload_hash=operation_hash({"chapter_id": chapter_id, **payload}), action=apply)
        return receipt["result"]
