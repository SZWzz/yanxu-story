"""Immutable session transcripts, legacy migration and snapshot access for AgentStore."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

from .agent_store_compaction import decode_transcript_inline_payload
from .agent_store_util import AgentConflict, _json, _now

TRANSCRIPT_INLINE_BYTES = 64 * 1024
TRANSCRIPT_CHUNK_BYTES = 64 * 1024
MAX_TRANSCRIPT_PAGE_SIZE = 500


UNANSWERED_TOOL_RESULT_TEXT = "作者未回答（该交互已过期或被取消），这一笔没有执行。"


def _set_tool_result(entry: dict[str, Any], text: str, *, is_error: bool) -> None:
    """Preserve the original message's string or text-block representation."""
    content = entry.get("content")
    entry["content"] = text if isinstance(content, str) or content is None else [{"type": "text", "text": text}]
    entry["is_error"] = is_error


def _mark_unanswered_tool_results(history: Any, unanswered: set[str]) -> Any:
    """把「作者从没回答过的那一笔」在重放历史里改写成事实。

    挂起时写进历史的占位（「等待作者回答后继续。」）是给批准续跑当锚点用的；那张卡如果
    根本没被回答就过期了，占位还留在历史里，重试那一跑就认为那一笔已经有结果 ——
    于是既不重新问作者、也不执行任何东西，把回合直接报成成功（专项进度 §46 缺陷 ②）。

    只改内容，不删这一条：删掉会让那次工具调用悬空，真 provider 的请求体就不合法了。
    """
    if not isinstance(history, list) or not unanswered:
        return history
    rewritten: list[Any] = []
    for item in history:
        if isinstance(item, Mapping) and str(item.get("tool_call_id") or "") in unanswered:
            entry = dict(item)
            _set_tool_result(entry, UNANSWERED_TOOL_RESULT_TEXT, is_error=True)
            rewritten.append(entry)
            continue
        rewritten.append(item)
    return rewritten


def _strip_suspend_detail(details: Any) -> Any:
    if not isinstance(details, Mapping) or "storyide_suspend" not in details:
        return details
    cleaned = dict(details)
    cleaned.pop("storyide_suspend", None)
    return cleaned


def _sanitize_failed_turn_history(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    turn_id: str,
    history: Any,
) -> list[Any]:
    """Prepare a failed/unknown turn's durable history for a subsequent submit turn.

    - Reconciles any suspended ``toolResult`` placeholders against ``agent_v2_interactions``
      so answered questions carry the author's real answer and unanswered/unexecuted calls
      are explicitly marked as not executed (without ``storyide_suspend``).
    - Strips trailing provider ``error``/``aborted`` assistant frames so the next turn
      starts cleanly from the last valid tool/message boundary.
    """
    if not isinstance(history, list):
        return []
    interactions = connection.execute(
        "SELECT tool_call_id, kind, status, decision_json FROM agent_v2_interactions"
        " WHERE turn_id = ? AND project_id = ?",
        (turn_id, project_id),
    ).fetchall()
    interaction_by_call: dict[str, sqlite3.Row] = {
        str(row["tool_call_id"] or ""): row
        for row in interactions
        if str(row["tool_call_id"] or "")
    }
    rewritten: list[Any] = []
    for item in history:
        if isinstance(item, Mapping) and str(item.get("role") or "") == "toolResult":
            call_id = str(item.get("tool_call_id") or "")
            details = item.get("details")
            is_suspended = isinstance(details, Mapping) and bool(details.get("storyide_suspend"))
            row = interaction_by_call.get(call_id)
            if row is not None and (is_suspended or str(row["status"]) in {"expired", "canceled", "pending"}):
                status = str(row["status"] or "")
                kind = str(row["kind"] or "")
                decision = _json(row["decision_json"], {})
                if not isinstance(decision, Mapping):
                    decision = {}
                entry = dict(item)
                cleaned_details = _strip_suspend_detail(details)
                if cleaned_details is not None:
                    entry["details"] = cleaned_details
                if status == "resolved" and kind == "question" and "answer" in decision:
                    answer_payload = json.dumps(
                        {"status": "answered", "answer": decision["answer"]},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    _set_tool_result(entry, answer_payload, is_error=False)
                elif status == "resolved" and is_suspended:
                    interrupted_text = "作者已处理确认，但该回合随后中断，此工具未执行。"
                    _set_tool_result(entry, interrupted_text, is_error=True)
                else:
                    _set_tool_result(entry, UNANSWERED_TOOL_RESULT_TEXT, is_error=True)
                rewritten.append(entry)
                continue
        rewritten.append(item)
    while rewritten:
        tail = rewritten[-1]
        if (
            isinstance(tail, Mapping)
            and str(tail.get("role") or "") == "assistant"
            and str(tail.get("stop_reason") or "").lower() in {"error", "aborted"}
        ):
            rewritten.pop()
            continue
        if isinstance(tail, Mapping) and str(tail.get("role") or "") == "user":
            rewritten.pop()
            continue
        break
    return rewritten


def _runtime_tool_entry_id(attempt_id: str, call_id: str, payload_sha256: str) -> str:
    """Preserve existing archive keys and bound the key for long provider call IDs."""
    key = f"attempt:{attempt_id}:tool-result:{call_id}:{payload_sha256[:16]}"
    if len(key) <= 256:
        return key
    return f"attempt:{attempt_id}:tool-result-sha256:{hashlib.sha256(key.encode('utf-8')).hexdigest()}"


def _check_transcript_identity(
    existing: sqlite3.Row | Mapping[str, Any], incoming: Mapping[str, Any],
) -> None:
    fields = (
        "source_locator", "turn_id", "attempt_id", "role", "tool_call_id",
        "operation_id", "visibility_json", "payload_sha256",
    )
    if any(existing[key] != incoming[key] for key in fields):
        raise AgentConflict("原始记录 ID 已被不同内容使用")


class AgentTranscriptStoreMixin:
    """Archive methods on the existing store, using its connection, lock and project."""

    @staticmethod
    def _normalize_transcript_entry(entry: Mapping[str, Any]) -> dict[str, Any]:
        entry_id = str(entry.get("entry_id") or "").strip()
        if not entry_id or len(entry_id) > 256:
            raise ValueError("transcript entry_id must contain 1 to 256 characters")
        message = entry.get("message")
        if not isinstance(message, Mapping):
            raise ValueError("transcript message must be an object")
        message_value = dict(message)
        payload_json = json.dumps(message_value, ensure_ascii=False, separators=(",", ":"))
        payload = payload_json.encode("utf-8")
        visibility = entry.get("visibility", "model_history")
        visibility_json = json.dumps(visibility, ensure_ascii=False, separators=(",", ":"))
        role = str(message_value.get("role") or message_value.get("kind") or "")
        return {
            "entry_id": entry_id,
            "source_locator": str(entry.get("source_locator") or ""),
            "turn_id": str(entry.get("turn_id") or "") or None,
            "attempt_id": str(entry.get("attempt_id") or "") or None,
            "role": role,
            "tool_call_id": str(
                entry.get("tool_call_id") or message_value.get("tool_call_id") or ""
            ) or None,
            "operation_id": str(entry.get("operation_id") or "") or None,
            "visibility_json": visibility_json,
            "payload_json": payload_json if len(payload) <= TRANSCRIPT_INLINE_BYTES else "",
            "payload": payload,
            "payload_bytes": len(payload),
            "payload_sha256": hashlib.sha256(payload).hexdigest(),
            "chunk_count": (
                0 if len(payload) <= TRANSCRIPT_INLINE_BYTES
                else (len(payload) + TRANSCRIPT_CHUNK_BYTES - 1) // TRANSCRIPT_CHUNK_BYTES
            ),
        }

    @staticmethod
    def _transcript_history_overlap(base_history: Sequence[Any], result_history: Sequence[Any]) -> int:
        """Return the longest base suffix matching the result prefix in linear time."""
        pattern = [
            json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            for item in result_history
        ]
        if not pattern:
            return 0
        prefix = [0] * len(pattern)
        matched = 0
        for index in range(1, len(pattern)):
            while matched and pattern[index] != pattern[matched]:
                matched = prefix[matched - 1]
            if pattern[index] == pattern[matched]:
                matched += 1
                prefix[index] = matched
        matched = 0
        base = (
            json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            for item in base_history
        )
        for index, value in enumerate(base):
            while matched and value != pattern[matched]:
                matched = prefix[matched - 1]
            if value == pattern[matched]:
                matched += 1
                if matched == len(pattern):
                    if index == len(base_history) - 1:
                        return matched
                    matched = prefix[matched - 1]
        return matched

    def _snapshot_attempt_history_connection(
        self,
        connection: sqlite3.Connection,
        attempt: sqlite3.Row,
        result_history: Sequence[Any],
        *,
        created_at: str,
    ) -> str:
        """Append just this attempt's delta and pin the resulting head in the caller's transaction."""
        session_id = str(attempt["session_id"])
        self._ensure_legacy_transcript_connection(connection, session_id, created_at=created_at)
        entries = self._attempt_transcript_delta_connection(connection, attempt, result_history)
        self._append_transcript_entries_connection(connection, session_id, entries, created_at=created_at)
        return self._create_transcript_snapshot_connection(
            connection,
            session_id,
            source_turn_id=str(attempt["turn_id"]),
            source_attempt_id=str(attempt["id"]),
            created_at=created_at,
        )

    def _attempt_transcript_delta_connection(
        self,
        connection: sqlite3.Connection,
        attempt: sqlite3.Row,
        result_history: Sequence[Any],
    ) -> list[dict[str, Any]]:
        """Build new transcript entries, excluding an author entry archived at enqueue."""
        attempt_id = str(attempt["id"])
        turn_id = str(attempt["turn_id"])
        session_id = str(attempt["session_id"])
        base_history = _json(attempt["base_history_json"], [])
        if not isinstance(base_history, list):
            base_history = []
        overlap = self._transcript_history_overlap(base_history, result_history)

        turn = connection.execute(
            "SELECT prompt FROM agent_v2_turns WHERE id = ? AND project_id = ?",
            (turn_id, self.project_id),
        ).fetchone()
        author_prompt = str(turn["prompt"] or "") if turn is not None else ""
        author_entry_pending = bool(author_prompt) and connection.execute(
            """SELECT 1 FROM agent_v2_transcript_entries
            WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
            (self.project_id, session_id, f"turn:{turn_id}:author"),
        ).fetchone() is not None

        entries: list[dict[str, Any]] = []
        for index in range(overlap, len(result_history)):
            message = result_history[index]
            if not isinstance(message, Mapping):
                message = {"unclassified_raw_value": message}
            if (
                author_entry_pending
                and str(message.get("role") or "") == "user"
                and message.get("content") == author_prompt
            ):
                # The same author input was committed with the durable turn.
                # Runtime UserMessage adds a timestamp, so compare role/content only.
                author_entry_pending = False
                continue
            payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_sha256 = hashlib.sha256(payload).hexdigest()
            role = str(message.get("role") or "")
            tool_call_id = str(message.get("tool_call_id") or "")
            call_blocks = message.get("content")
            call_ids = [
                str(block.get("id") or block.get("tool_call_id") or "")
                for block in call_blocks
                if isinstance(block, Mapping)
                and str(block.get("type") or "") in {"toolCall", "tool_call"}
                and str(block.get("id") or block.get("tool_call_id") or "")
            ] if isinstance(call_blocks, list) else []
            runtime_batch_signature = (
                hashlib.sha256("\0".join(call_ids).encode("utf-8")).hexdigest()[:20]
                if role == "assistant" and call_ids
                else ""
            )
            runtime_assistant_entry_id = (
                f"attempt:{attempt_id}:tool-batch:{runtime_batch_signature}:assistant"
                if runtime_batch_signature
                else ""
            )
            runtime_assistant_entry = (
                connection.execute(
                    """SELECT 1 FROM agent_v2_transcript_entries
                    WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                    (self.project_id, session_id, runtime_assistant_entry_id),
                ).fetchone()
                if runtime_assistant_entry_id
                else None
            )
            if runtime_assistant_entry is not None:
                # The complete assistant call and its result batch were already
                # committed under the active lease before the next dispatch.
                # Final history adds host provenance, so retain the earlier raw
                # model message instead of inserting a second copy.
                continue
            runtime_tool_entry_id = (
                _runtime_tool_entry_id(attempt_id, tool_call_id, payload_sha256)
                if role in {"tool", "toolResult"} and tool_call_id
                else ""
            )
            runtime_tool_entry = (
                connection.execute(
                    """SELECT 1 FROM agent_v2_transcript_entries
                    WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                    (self.project_id, session_id, runtime_tool_entry_id),
                ).fetchone()
                if runtime_tool_entry_id
                else None
            )
            entries.append(
                {
                    "entry_id": (
                        runtime_tool_entry_id
                        if runtime_tool_entry is not None
                        else f"attempt:{attempt_id}:message:{index}:{payload_sha256[:16]}"
                    ),
                    "source_locator": (
                        f"agent_v2_attempts.runtime_tool_results[{tool_call_id}]"
                        if runtime_tool_entry is not None
                        else f"agent_v2_attempts.result_history_json[{index}]"
                    ),
                    "turn_id": turn_id,
                    "attempt_id": attempt_id,
                    "message": dict(message),
                    "tool_call_id": tool_call_id or None,
                    "visibility": "model_history",
                }
            )
        return entries

    def _normalize_transcript_batch(
        self, entries: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        unique: dict[str, dict[str, Any]] = {}
        for entry in entries:
            item = self._normalize_transcript_entry(entry)
            previous = unique.setdefault(item["entry_id"], item)
            if previous is not item:
                _check_transcript_identity(previous, item)
        return list(unique.values())

    def _append_transcript_entries_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        entries: Sequence[Mapping[str, Any]],
        *,
        created_at: str,
    ) -> dict[str, Any]:
        return self._append_normalized_transcript(
            connection, session_id, self._normalize_transcript_batch(entries), created_at=created_at,
        )

    def _append_normalized_transcript(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        entries: Sequence[Mapping[str, Any]],
        *,
        created_at: str,
        expected_head_revision: int | None = None,
    ) -> dict[str, Any]:
        """Use the caller's transaction for chunks, entry metadata and the new head."""
        session = connection.execute(
            """SELECT transcript_head_revision, transcript_committed_sequence,
                      transcript_head_sha256
            FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
            (session_id, self.project_id),
        ).fetchone()
        if session is None:
            raise KeyError("agent session not found")
        revision = int(session["transcript_head_revision"] or 0)
        sequence = int(session["transcript_committed_sequence"] or 0)
        head_sha256 = str(session["transcript_head_sha256"] or "")
        pending = []
        for item in entries:
            existing = connection.execute(
                """SELECT source_locator, turn_id, attempt_id, role, tool_call_id,
                          operation_id, visibility_json, payload_sha256
                FROM agent_v2_transcript_entries
                WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                (self.project_id, session_id, item["entry_id"]),
            ).fetchone()
            if existing is None:
                pending.append(item)
            else:
                _check_transcript_identity(existing, item)

        # An exact replay remains valid even if a later append advanced the head.
        if pending and expected_head_revision is not None and revision != int(expected_head_revision):
            raise AgentConflict("历史版本已变化")
        chunked_entry_count = 0
        for item in pending:
            sequence += 1
            connection.execute(
                """INSERT INTO agent_v2_transcript_entries
                (project_id, session_id, entry_id, sequence, source_locator, turn_id, attempt_id,
                 role, tool_call_id, operation_id, visibility_json, payload_json,
                 payload_bytes, payload_sha256, chunk_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, session_id, item["entry_id"], sequence,
                    item["source_locator"], item["turn_id"], item["attempt_id"], item["role"],
                    item["tool_call_id"], item["operation_id"], item["visibility_json"],
                    item["payload_json"], item["payload_bytes"], item["payload_sha256"],
                    item["chunk_count"], created_at,
                ),
            )
            if item["chunk_count"]:
                chunked_entry_count += 1
                for chunk_index in range(item["chunk_count"]):
                    start = chunk_index * TRANSCRIPT_CHUNK_BYTES
                    chunk = item["payload"][start : start + TRANSCRIPT_CHUNK_BYTES]
                    connection.execute(
                        """INSERT INTO agent_v2_transcript_chunks
                        (project_id, session_id, entry_id, chunk_index, payload,
                         payload_bytes, payload_sha256)
                        VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            self.project_id, session_id, item["entry_id"], chunk_index,
                            sqlite3.Binary(chunk), len(chunk), hashlib.sha256(chunk).hexdigest(),
                        ),
                    )
            head_sha256 = hashlib.sha256(
                f"{head_sha256}\n{sequence}\n{item['entry_id']}\n{item['payload_sha256']}".encode("utf-8")
            ).hexdigest()
        if pending:
            cursor = connection.execute(
                """UPDATE agent_v2_sessions SET transcript_head_revision = ?,
                    transcript_committed_sequence = ?, transcript_head_sha256 = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND transcript_head_revision = ?""",
                (revision + 1, sequence, head_sha256, created_at, session_id, self.project_id, revision),
            )
            if cursor.rowcount != 1:
                raise AgentConflict("历史版本已变化")
            revision += 1
        return {
            "appended_count": len(pending),
            "chunked_entry_count": chunked_entry_count,
            "head_revision": revision,
            "committed_sequence": sequence,
            "head_sha256": head_sha256,
        }

    def _ensure_legacy_transcript_connection(
        self, connection: sqlite3.Connection, session_id: str, *, created_at: str
    ) -> int:
        session = connection.execute(
            """SELECT message_history_json, transcript_legacy_migrated
            FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
            (session_id, self.project_id),
        ).fetchone()
        if session is None:
            raise KeyError("agent session not found")
        if int(session["transcript_legacy_migrated"] or 0):
            return 0
        raw_json = str(session["message_history_json"] or "[]")
        incomplete = False
        try:
            history = json.loads(raw_json)
        except json.JSONDecodeError:
            history = []
            incomplete = True
        if not isinstance(history, list):
            history = []
            incomplete = True
        entries: list[dict[str, Any]] = []
        for index, value in enumerate(history):
            if isinstance(value, Mapping):
                message = dict(value)
            else:
                message = {"legacy_raw_value": value}
                incomplete = True
            payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_hash = hashlib.sha256(payload).hexdigest()
            entries.append({
                "entry_id": f"legacy:{index}:{payload_hash[:20]}",
                "source_locator": f"agent_v2_sessions.message_history_json[{index}]",
                "message": message,
                "visibility": "legacy_session_history",
            })
        # Old history may have been clipped without any provenance marker.
        if history:
            incomplete = True
        appended = self._append_transcript_entries_connection(
            connection, session_id, entries, created_at=created_at
        )
        connection.execute(
            """UPDATE agent_v2_sessions SET transcript_legacy_migrated = 1,
                transcript_legacy_incomplete = MAX(transcript_legacy_incomplete, ?)
            WHERE id = ? AND project_id = ?""",
            (int(incomplete), session_id, self.project_id),
        )
        return appended["appended_count"]

    def _create_transcript_snapshot_connection(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        *,
        source_turn_id: str | None,
        source_attempt_id: str | None,
        created_at: str,
        expected_head_revision: int | None = None,
    ) -> str:
        head = connection.execute(
            """SELECT transcript_head_revision, transcript_committed_sequence,
                      transcript_head_sha256
            FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
            (session_id, self.project_id),
        ).fetchone()
        if head is None:
            raise KeyError("agent session not found")
        if expected_head_revision is not None and int(head["transcript_head_revision"] or 0) != expected_head_revision:
            raise AgentConflict("历史版本已变化")
        snapshot_id = self._id("agent_transcript_snapshot")
        connection.execute(
            """INSERT INTO agent_v2_transcript_snapshots
            (project_id, session_id, snapshot_id, head_revision, committed_sequence,
             head_sha256, source_turn_id, source_attempt_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                self.project_id, session_id, snapshot_id,
                int(head["transcript_head_revision"] or 0),
                int(head["transcript_committed_sequence"] or 0),
                str(head["transcript_head_sha256"] or ""), source_turn_id,
                source_attempt_id, created_at,
            ),
        )
        return snapshot_id

    def migrate_legacy_transcript(self, session_id: str) -> dict[str, Any]:
        """Commit the original entries and migration marker as one project-scoped change."""
        query = """SELECT transcript_head_revision, transcript_committed_sequence,
                          transcript_head_sha256, transcript_legacy_incomplete, transcript_legacy_migrated
                   FROM agent_v2_sessions WHERE id = ? AND project_id = ?"""
        with self._lock, self._connect() as connection:
            state = connection.execute(query, (session_id, self.project_id)).fetchone()
            if state is None:
                raise KeyError("agent session not found")
            migrated = 0
            if not state["transcript_legacy_migrated"]:
                # Avoid a write lock for normal reads. Recheck the marker under the
                # lock before reading the actual history in case another writer won.
                connection.execute("BEGIN IMMEDIATE")
                migrated = self._ensure_legacy_transcript_connection(connection, session_id, created_at=_now())
                state = connection.execute(query, (session_id, self.project_id)).fetchone()
        return {
            "migrated_count": migrated,
            "legacy_history_incomplete": bool(state["transcript_legacy_incomplete"]),
            "head_revision": int(state["transcript_head_revision"] or 0),
            "committed_sequence": int(state["transcript_committed_sequence"] or 0),
            "head_sha256": str(state["transcript_head_sha256"] or ""),
        }

    def append_transcript_entries(
        self,
        session_id: str,
        entries: Sequence[Mapping[str, Any]],
        *,
        expected_head_revision: int | None = None,
    ) -> dict[str, Any]:
        """Append immutable, project-scoped source messages under a session-head CAS."""
        normalized = self._normalize_transcript_batch(entries)
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._append_normalized_transcript(
                connection, session_id, normalized, created_at=_now(),
                expected_head_revision=expected_head_revision,
            )

    def append_runtime_tool_batch(
        self,
        attempt_id: str,
        messages: Sequence[Mapping[str, Any]],
        *,
        worker_id: str,
        lease_token: str,
    ) -> dict[str, Any]:
        """Durably append one raw assistant call and its results under the active lease."""
        if not messages or not isinstance(messages[0], Mapping):
            raise ValueError("runtime tool batch must start with an assistant call")
        assistant_message = dict(messages[0])
        call_blocks = assistant_message.get("content")
        call_ids = [
            str(block.get("id") or block.get("tool_call_id") or "")
            for block in call_blocks
            if isinstance(block, Mapping)
            and str(block.get("type") or "") in {"toolCall", "tool_call"}
            and str(block.get("id") or block.get("tool_call_id") or "")
        ] if isinstance(call_blocks, list) else []
        if str(assistant_message.get("role") or "") != "assistant" or not call_ids:
            raise ValueError("runtime tool batch requires an assistant tool call")
        if len(call_ids) != len(set(call_ids)):
            raise ValueError("runtime tool batch contains duplicate call ids")
        signature = hashlib.sha256("\0".join(call_ids).encode("utf-8")).hexdigest()[:20]
        assistant_payload = json.dumps(
            assistant_message, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        entries: list[dict[str, Any]] = []
        entries.append(
            {
                "entry_id": f"attempt:{attempt_id}:tool-batch:{signature}:assistant",
                "source_locator": f"agent_v2_attempts.runtime_tool_batches[{signature}].assistant",
                "attempt_id": str(attempt_id),
                "message": assistant_message,
                "visibility": "model_history",
            }
        )
        for message in messages[1:]:
            if not isinstance(message, Mapping):
                raise ValueError("runtime tool result must be an object")
            role = str(message.get("role") or "")
            call_id = str(message.get("tool_call_id") or "").strip()
            if role not in {"tool", "toolResult"} or not call_id or call_id not in call_ids:
                raise ValueError("runtime tool result requires a tool role and call id")
            normalized_message = dict(message)
            payload = json.dumps(normalized_message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            payload_sha256 = hashlib.sha256(payload).hexdigest()
            entries.append(
                {
                    "entry_id": _runtime_tool_entry_id(attempt_id, call_id, payload_sha256),
                    "source_locator": f"agent_v2_attempts.runtime_tool_results[{call_id}]",
                    "attempt_id": str(attempt_id),
                    "tool_call_id": call_id,
                    "message": normalized_message,
                    "visibility": "model_history",
                }
            )

        now = _now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(
                connection,
                str(attempt_id),
                worker_id=str(worker_id),
                lease_token=str(lease_token),
            )
            if attempt is None or attempt["status"] != "running":
                raise AgentConflict("agent attempt is no longer writable")
            session_id = str(attempt["session_id"])
            for entry in entries:
                entry["turn_id"] = str(attempt["turn_id"])
            self._ensure_legacy_transcript_connection(connection, session_id, created_at=now)
            return self._append_transcript_entries_connection(
                connection, session_id, entries, created_at=now
            )

    @staticmethod
    def _transcript_snapshot_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "snapshot_id": str(row["snapshot_id"]),
            "head_revision": int(row["head_revision"]),
            "committed_sequence": int(row["committed_sequence"]),
            "head_sha256": str(row["head_sha256"]),
            "source_turn_id": row["source_turn_id"],
            "source_attempt_id": row["source_attempt_id"],
            "created_at": str(row["created_at"]),
        }

    def create_transcript_snapshot(
        self,
        session_id: str,
        *,
        expected_head_revision: int,
        source_turn_id: str | None = None,
        source_attempt_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            snapshot_id = self._create_transcript_snapshot_connection(
                connection, session_id,
                source_turn_id=source_turn_id, source_attempt_id=source_attempt_id,
                created_at=_now(), expected_head_revision=int(expected_head_revision),
            )
            row = connection.execute(
                """SELECT snapshot_id, head_revision, committed_sequence, head_sha256,
                          source_turn_id, source_attempt_id, created_at
                FROM agent_v2_transcript_snapshots
                WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
                (self.project_id, session_id, snapshot_id),
            ).fetchone()
        return self._transcript_snapshot_row(row)  # type: ignore[return-value]

    def get_transcript_snapshot(self, session_id: str, snapshot_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                """SELECT snapshot_id, head_revision, committed_sequence, head_sha256,
                          source_turn_id, source_attempt_id, created_at
                FROM agent_v2_transcript_snapshots
                WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
                (self.project_id, session_id, snapshot_id),
            ).fetchone()
        return self._transcript_snapshot_row(row)

    @staticmethod
    def _read_transcript_payload(connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        if int(row["chunk_count"] or 0):
            chunks = connection.execute(
                """SELECT chunk_index, payload, payload_bytes, payload_sha256
                FROM agent_v2_transcript_chunks
                WHERE project_id = ? AND session_id = ? AND entry_id = ?
                ORDER BY chunk_index""",
                (row["project_id"], row["session_id"], row["entry_id"]),
            ).fetchall()
            if len(chunks) != int(row["chunk_count"]):
                raise AgentConflict("原始记录分块不完整")
            payload_parts: list[bytes] = []
            for expected_index, chunk in enumerate(chunks):
                part = bytes(chunk["payload"])
                if (
                    int(chunk["chunk_index"]) != expected_index
                    or int(chunk["payload_bytes"]) != len(part)
                    or hashlib.sha256(part).hexdigest() != str(chunk["payload_sha256"])
                ):
                    raise AgentConflict("原始记录分块校验失败")
                payload_parts.append(part)
            payload = b"".join(payload_parts)
        else:
            try:
                payload = decode_transcript_inline_payload(str(row["payload_json"]))
            except ValueError as exc:
                raise AgentConflict("原始记录无法解压") from exc
        if (
            len(payload) != int(row["payload_bytes"])
            or hashlib.sha256(payload).hexdigest() != str(row["payload_sha256"])
        ):
            raise AgentConflict("原始记录校验失败")
        try:
            message = json.loads(payload.decode("utf-8"))
            visibility = json.loads(str(row["visibility_json"]))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgentConflict("原始记录无法解码") from exc
        return {
            "entry_id": str(row["entry_id"]),
            "sequence": int(row["sequence"]),
            "source_locator": str(row["source_locator"] or ""),
            "turn_id": row["turn_id"],
            "attempt_id": row["attempt_id"],
            "role": str(row["role"] or ""),
            "tool_call_id": row["tool_call_id"],
            "operation_id": row["operation_id"],
            "visibility": visibility,
            "message": message,
            "payload_bytes": len(payload),
            "payload_sha256": str(row["payload_sha256"]),
        }

    def list_transcript_entries(
        self,
        session_id: str,
        *,
        after_sequence: int = 0,
        limit: int = 100,
        snapshot_id: str | None = None,
        _skip_legacy_migration: bool = False,
    ) -> dict[str, Any]:
        limit = int(limit)
        after_sequence = int(after_sequence)
        if limit < 1 or limit > MAX_TRANSCRIPT_PAGE_SIZE:
            raise ValueError(f"transcript page size must be between 1 and {MAX_TRANSCRIPT_PAGE_SIZE}")
        if after_sequence < 0:
            raise ValueError("after_sequence must not be negative")
        if not _skip_legacy_migration:
            self.migrate_legacy_transcript(session_id)
        with self._lock, self._connect() as connection:
            if snapshot_id:
                head = connection.execute(
                    """SELECT head_revision, committed_sequence, head_sha256
                    FROM agent_v2_transcript_snapshots
                    WHERE project_id = ? AND session_id = ? AND snapshot_id = ?""",
                    (self.project_id, session_id, snapshot_id),
                ).fetchone()
            else:
                head = connection.execute(
                    """SELECT transcript_head_revision AS head_revision,
                              transcript_committed_sequence AS committed_sequence,
                              transcript_head_sha256 AS head_sha256
                    FROM agent_v2_sessions WHERE id = ? AND project_id = ?""",
                    (session_id, self.project_id),
                ).fetchone()
            if head is None:
                if self.get_session(session_id) is None:
                    raise KeyError("agent session not found")
                if snapshot_id:
                    raise KeyError("agent transcript snapshot not found")
                raise KeyError("agent session not found")
            rows = connection.execute(
                """SELECT * FROM agent_v2_transcript_entries
                WHERE project_id = ? AND session_id = ? AND sequence > ? AND sequence <= ?
                ORDER BY sequence LIMIT ?""",
                (
                    self.project_id,
                    session_id,
                    after_sequence,
                    int(head["committed_sequence"]),
                    limit + 1,
                ),
            ).fetchall()
            has_more = len(rows) > limit
            selected = rows[:limit]
            result_entries = [self._read_transcript_payload(connection, row) for row in selected]
        return {
            "entries": result_entries,
            "has_more": has_more,
            "next_after_sequence": result_entries[-1]["sequence"] if has_more and result_entries else None,
            "head_revision": int(head["head_revision"]),
            "committed_sequence": int(head["committed_sequence"]),
            "head_sha256": str(head["head_sha256"] or ""),
            "snapshot_id": snapshot_id,
            "legacy_history_incomplete": bool(
                (self.get_session(session_id) or {}).get("transcript_legacy_incomplete", False)
            ),
        }

    def session_history_fingerprint(self, session_id: str) -> str:
        """Hash the exact durable transcript snapshot used by a compression preview."""

        with self._connect() as connection:
            row = connection.execute(
                "SELECT message_history_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
        if row is None:
            raise KeyError("agent session not found")
        return hashlib.sha256(str(row[0] or "[]").encode("utf-8")).hexdigest()
