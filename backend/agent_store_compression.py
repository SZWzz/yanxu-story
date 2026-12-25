"""Context compression operations, revisions, and runtime checkpoints for AgentStore."""

from __future__ import annotations

from .agent_store_util import _json
from contextlib import nullcontext
from typing import Any
from typing import Mapping
from typing import Sequence
import hashlib
import json
import sqlite3
from . import agent_store as _store_host


class AgentCompressionStoreMixin:
    """Context compression operations, revisions, and runtime checkpoints for AgentStore."""
    @staticmethod
    def _context_compression_public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)
        summary_usage = _json(value.get("summary_usage_json"), {})
        if not isinstance(summary_usage, Mapping):
            summary_usage = {}
        return {
            "project_id": str(value.get("project_id") or ""),
            "session_id": str(value.get("session_id") or ""),
            "operation_id": str(value.get("operation_id") or ""),
            "retry_of_operation_id": (
                str(value["retry_of_operation_id"])
                if value.get("retry_of_operation_id") else None
            ),
            "status": str(value.get("status") or ""),
            "source_history_fingerprint": str(value.get("source_history_fingerprint") or ""),
            "covered_history_fingerprint": str(value.get("covered_history_fingerprint") or ""),
            "scope_fingerprint": str(value.get("scope_fingerprint") or ""),
            "covered_message_count": int(value.get("covered_message_count") or 0),
            "expected_checkpoint_version": int(value.get("expected_checkpoint_version") or 0),
            "summary": str(value.get("summary_text") or ""),
            "summary_usage": dict(summary_usage),
            "error_code": str(value.get("error_code") or ""),
            "error_message": str(value.get("error_message") or ""),
            "version": int(value.get("version") or 0),
            "created_at": str(value.get("created_at") or ""),
            "updated_at": str(value.get("updated_at") or ""),
        }

    @staticmethod
    def _normalize_context_summary_usage(usage: Mapping[str, Any] | None) -> dict[str, Any]:
        if not isinstance(usage, Mapping):
            usage = {}
        result: dict[str, Any] = {}
        for name in ("requests", "reported_requests", "input_tokens", "output_tokens", "total_tokens"):
            value = usage.get(name)
            result[name] = (
                value
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0
                else None
            )
        source = str(usage.get("measurement_source") or "unreported")
        result["measurement_source"] = (
            source if source in {"provider", "partial", "unreported"} else "unreported"
        )
        if usage.get("legacy_unknown") is True:
            result["legacy_unknown"] = True
        return result

    @staticmethod
    def _normalize_context_compression_receipts(
        receipts: Sequence[Mapping[str, Any]] | None,
    ) -> list[dict[str, str]]:
        if receipts is None:
            return []
        if not isinstance(receipts, Sequence) or isinstance(receipts, (str, bytes)):
            raise ValueError("compression receipts must be a list")
        if len(receipts) > 2_000:
            raise ValueError("compression receipt count exceeds the size limit")
        allowed_fields = (
            "operation_id", "tool_call_id", "tool_name", "status", "args_hash",
            "target", "target_version", "result_version", "commit_id",
            "interaction_id", "interaction_status", "error_code",
        )
        allowed_statuses = {
            "planned", "running", "applied", "failed", "outcome_unknown", "reconciled", "stale",
        }
        normalized: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in receipts:
            if not isinstance(item, Mapping):
                raise ValueError("compression receipt is invalid")
            receipt: dict[str, str] = {}
            for name in allowed_fields:
                value = item.get(name)
                if value is None:
                    continue
                text = str(value).strip()
                if not text or len(text) > 500:
                    raise ValueError("compression receipt field is invalid")
                receipt[name] = text
            if not all(receipt.get(name) for name in ("operation_id", "tool_call_id", "tool_name", "args_hash")):
                raise ValueError("compression receipt identity is incomplete")
            if receipt.get("status") not in allowed_statuses:
                raise ValueError("compression receipt status is invalid")
            if receipt["operation_id"] in seen:
                raise ValueError("duplicate compression operation receipt")
            seen.add(receipt["operation_id"])
            normalized.append(receipt)
        normalized.sort(key=lambda item: (item["tool_call_id"], item["operation_id"]))
        return normalized

    def list_context_compression_operation_receipts(
        self,
        session_id: str,
        tool_call_ids: Sequence[str],
        *,
        _connection: sqlite3.Connection | None = None,
    ) -> list[dict[str, str]]:
        clean_ids = list(dict.fromkeys(str(value).strip() for value in tool_call_ids if str(value).strip()))
        if not clean_ids:
            return []
        receipts: list[dict[str, str]] = []
        # Stay below SQLite's variable limit while preserving every represented call.
        lock_context = self._lock if _connection is None else nullcontext()
        connection_context = self._connect() if _connection is None else nullcontext(_connection)
        with lock_context, connection_context as connection:
            for offset in range(0, len(clean_ids), 400):
                batch = clean_ids[offset:offset + 400]
                placeholders = ",".join("?" for _ in batch)
                rows = connection.execute(
                    f"""SELECT operation.operation_id, operation.tool_call_id, operation.tool_name,
                               operation.args_hash, operation.preview_json, operation.status,
                               operation.result_json, operation.error_json,
                               interaction.id AS interaction_id, interaction.status AS interaction_status
                    FROM agent_v2_operations AS operation
                    JOIN agent_v2_turns AS turn
                      ON turn.project_id = operation.project_id AND turn.id = operation.turn_id
                    LEFT JOIN agent_v2_interactions AS interaction
                      ON interaction.project_id = operation.project_id
                     AND interaction.turn_id = operation.turn_id
                     AND interaction.tool_call_id = operation.tool_call_id
                    WHERE operation.project_id = ? AND turn.session_id = ?
                      AND operation.tool_call_id IN ({placeholders})
                    ORDER BY turn.created_at, operation.created_at, operation.operation_id""",
                    (self.project_id, str(session_id), *batch),
                ).fetchall()
                for row in rows:
                    preview = _json(row["preview_json"], {})
                    preview = preview if isinstance(preview, Mapping) else {}
                    result = _json(row["result_json"], {})
                    result = result if isinstance(result, Mapping) else {}
                    error = _json(row["error_json"], {})
                    error = error if isinstance(error, Mapping) else {}
                    receipt: dict[str, str] = {
                        "operation_id": str(row["operation_id"]),
                        "tool_call_id": str(row["tool_call_id"]),
                        "tool_name": str(row["tool_name"]),
                        "status": str(row["status"]),
                        "args_hash": str(row["args_hash"]),
                    }
                    for name in ("target_id", "chapter_id", "document_id", "entity_id", "field_id"):
                        value = preview.get(name)
                        if value is not None and str(value).strip():
                            receipt["target"] = str(value).strip()
                            break
                    for name in ("target_version", "expected_version", "expected_revision", "base_version", "revision_id"):
                        value = preview.get(name)
                        if value is not None and str(value).strip():
                            receipt["target_version"] = str(value).strip()
                            break
                    for name in ("target_version", "revision_id", "new_revision_id", "chapter_revision_id", "version"):
                        value = result.get(name)
                        if value is not None and str(value).strip():
                            receipt["result_version"] = str(value).strip()
                            break
                    for name in ("commit_id", "story_commit_id"):
                        value = result.get(name)
                        if value is not None and str(value).strip():
                            receipt["commit_id"] = str(value).strip()
                            break
                    if row["interaction_id"]:
                        receipt["interaction_id"] = str(row["interaction_id"])
                        receipt["interaction_status"] = str(row["interaction_status"] or "")
                    if error.get("code"):
                        receipt["error_code"] = str(error["code"])
                    receipts.append(receipt)
        return self._normalize_context_compression_receipts(receipts)

    def create_context_compression_operation(
        self,
        session_id: str,
        *,
        operation_id: str,
        request_hash: str,
        source_history_fingerprint: str,
        covered_history_fingerprint: str,
        scope_fingerprint: str,
        covered_message_count: int,
        expected_checkpoint_version: int,
        retry_of_operation_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        operation_id = str(operation_id or "").strip()
        request_hash = str(request_hash or "").strip()
        retry_of_operation_id = str(retry_of_operation_id or "").strip() or None
        if not operation_id or len(operation_id) > 160 or not request_hash:
            raise ValueError("operation_id and request_hash are required")
        if retry_of_operation_id is not None and (
            len(retry_of_operation_id) > 160 or retry_of_operation_id == operation_id
        ):
            raise ValueError("retry_of_operation_id must identify a different operation")
        if int(covered_message_count) < 0 or int(expected_checkpoint_version) < 0:
            raise ValueError("compression message count and checkpoint version must be nonnegative")
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT id FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (session_id, self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            existing = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, operation_id),
            ).fetchone()
            if existing is not None:
                if str(existing["session_id"]) != session_id or str(existing["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("compression operation_id was reused with different request data")
                return self._context_compression_public(existing), False
            if retry_of_operation_id is not None:
                parent = connection.execute(
                    "SELECT * FROM agent_v2_context_compressions "
                    "WHERE project_id = ? AND operation_id = ?",
                    (self.project_id, retry_of_operation_id),
                ).fetchone()
                if parent is None:
                    raise _store_host.AgentConflict("compression retry source was not found in this project")
                if str(parent["session_id"]) != session_id:
                    raise _store_host.AgentConflict("compression retry source belongs to another session")
                if str(parent["status"]) != "outcome_unknown":
                    raise _store_host.AgentConflict("only an outcome-unknown compression can be retried")
                retry_scope = (
                    str(parent["source_history_fingerprint"]),
                    str(parent["covered_history_fingerprint"]),
                    str(parent["scope_fingerprint"]),
                    int(parent["covered_message_count"]),
                    int(parent["expected_checkpoint_version"]),
                )
                current_scope = (
                    str(source_history_fingerprint),
                    str(covered_history_fingerprint),
                    str(scope_fingerprint),
                    int(covered_message_count),
                    int(expected_checkpoint_version),
                )
                if retry_scope != current_scope:
                    raise _store_host.AgentConflict("compression retry source changed; refresh before retrying")
            checkpoint = connection.execute(
                "SELECT version FROM agent_v2_context_checkpoints WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            actual_checkpoint_version = int(checkpoint[0]) if checkpoint is not None else 0
            if actual_checkpoint_version != int(expected_checkpoint_version):
                raise _store_host.AgentConflict("compression checkpoint version changed; refresh before generating")
            connection.execute(
                """INSERT INTO agent_v2_context_compressions(
                    project_id, session_id, operation_id, request_hash, status,
                    source_history_fingerprint, covered_history_fingerprint, scope_fingerprint,
                    covered_message_count, expected_checkpoint_version,
                    retry_of_operation_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, session_id, operation_id, request_hash,
                    source_history_fingerprint, covered_history_fingerprint, scope_fingerprint,
                    int(covered_message_count), int(expected_checkpoint_version),
                    retry_of_operation_id, now, now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, operation_id),
            ).fetchone()
        return self._context_compression_public(row), True

    def get_context_compression_operation(self, operation_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(row) if row is not None else None

    def get_latest_recoverable_context_compression_operation(self, session_id: str) -> dict[str, Any] | None:
        """Return the newest operation that still has a useful author recovery action."""
        with self._connect() as connection:
            row = connection.execute(
                """SELECT * FROM agent_v2_context_compressions
                WHERE project_id = ? AND session_id = ?
                ORDER BY created_at DESC, rowid DESC LIMIT 1""",
                (self.project_id, session_id),
            ).fetchone()
        if row is None or str(row["status"]) not in {"running", "preview_ready", "failed", "outcome_unknown"}:
            return None
        return self._context_compression_public(row)

    def complete_context_compression(
        self,
        operation_id: str,
        *,
        summary: str,
        summary_usage: Mapping[str, Any] | None = None,
        stable_receipts: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        summary = str(summary or "").strip()
        if not summary:
            raise ValueError("compression summary is empty")
        if len(summary) > _store_host.MAX_CONTEXT_COMPRESSION_CHARS:
            raise ValueError("compression summary exceeds the size limit")
        usage_payload = self._normalize_context_summary_usage(summary_usage)
        usage_json = json.dumps(usage_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        receipts_payload = self._normalize_context_compression_receipts(stable_receipts)
        receipts_json = json.dumps(receipts_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
            if row is None:
                raise KeyError("compression operation not found")
            if (
                str(row["status"]) == "preview_ready"
                and str(row["summary_text"]) == summary
                and str(row["stable_receipts_json"] or "[]") == receipts_json
            ):
                return self._context_compression_public(row)
            if str(row["status"]) != "running":
                raise _store_host.AgentConflict("compression operation is no longer running")
            connection.execute(
                """UPDATE agent_v2_context_compressions SET status = 'preview_ready', summary_text = ?,
                    summary_usage_json = ?, stable_receipts_json = ?,
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND operation_id = ? AND status = 'running'""",
                (summary, usage_json, receipts_json, now, self.project_id, str(operation_id)),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(updated)

    def set_context_compression_status(
        self,
        operation_id: str,
        *,
        status: str,
        error_code: str = "",
        error_message: str = "",
        summary_usage: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if status not in {"failed", "canceled", "outcome_unknown"}:
            raise ValueError("invalid compression terminal status")
        now = _store_host._now()
        usage_json = (
            json.dumps(
                self._normalize_context_summary_usage(summary_usage),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            if summary_usage is not None else None
        )
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
            if row is None:
                raise KeyError("compression operation not found")
            current = str(row["status"])
            if current in {"failed", "canceled", "outcome_unknown", "confirmed"}:
                if current != status:
                    raise _store_host.AgentConflict("compression operation already has a terminal outcome")
                if usage_json is not None and current != "confirmed":
                    connection.execute(
                        """UPDATE agent_v2_context_compressions
                        SET summary_usage_json = ?, version = version + 1, updated_at = ?
                        WHERE project_id = ? AND operation_id = ? AND status = ?""",
                        (usage_json, now, self.project_id, str(operation_id), current),
                    )
                    row = connection.execute(
                        "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                        (self.project_id, str(operation_id)),
                    ).fetchone()
                return self._context_compression_public(row)
            connection.execute(
                """UPDATE agent_v2_context_compressions SET status = ?, error_code = ?, error_message = ?,
                    summary_usage_json = COALESCE(?, summary_usage_json),
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND operation_id = ? AND status IN ('running', 'preview_ready')""",
                (status, str(error_code or "")[:120], str(error_message or "")[:1000], usage_json, now,
                 self.project_id, str(operation_id)),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(updated)

    def cancel_context_compression(
        self, operation_id: str, *, summary_usage: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        return self.set_context_compression_status(
            operation_id, status="canceled", error_code="canceled",
            error_message="作者取消了压缩预览", summary_usage=summary_usage,
        )

    def confirm_context_compression(
        self,
        operation_id: str,
        *,
        expected_checkpoint_version: int,
        source_history_fingerprint: str,
        scope_fingerprint: str,
        expected_stable_receipts: Sequence[Mapping[str, Any]] | None = None,
        receipt_tool_call_ids: Sequence[str] = (),
    ) -> dict[str, Any]:
        expected_receipts = (
            self._normalize_context_compression_receipts(expected_stable_receipts)
            if expected_stable_receipts is not None else None
        )
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            operation = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
            if operation is None:
                raise KeyError("compression operation not found")
            if str(operation["status"]) == "confirmed":
                if (
                    int(operation["expected_checkpoint_version"]) != int(expected_checkpoint_version)
                    or str(operation["source_history_fingerprint"]) != str(source_history_fingerprint)
                    or str(operation["scope_fingerprint"]) != str(scope_fingerprint)
                ):
                    raise _store_host.AgentConflict("compression confirmation does not match the confirmed operation")
                return self._context_compression_public(operation)
            if str(operation["status"]) != "preview_ready":
                raise _store_host.AgentConflict("only a ready compression preview can be confirmed")
            if (
                int(operation["expected_checkpoint_version"]) != int(expected_checkpoint_version)
                or str(operation["source_history_fingerprint"]) != str(source_history_fingerprint)
                or str(operation["scope_fingerprint"]) != str(scope_fingerprint)
            ):
                raise _store_host.AgentConflict("compression source or checkpoint version changed")
            session = connection.execute(
                "SELECT message_history_json FROM agent_v2_sessions WHERE id = ? AND project_id = ?",
                (str(operation["session_id"]), self.project_id),
            ).fetchone()
            if session is None:
                raise KeyError("agent session not found")
            actual_source_fingerprint = hashlib.sha256(
                str(session["message_history_json"] or "[]").encode("utf-8")
            ).hexdigest()
            if actual_source_fingerprint != str(source_history_fingerprint):
                raise _store_host.AgentConflict("compression source history changed; generate a new preview")
            checkpoint = connection.execute(
                "SELECT version FROM agent_v2_context_checkpoints WHERE project_id = ? AND session_id = ?",
                (self.project_id, str(operation["session_id"])),
            ).fetchone()
            current_version = int(checkpoint[0]) if checkpoint is not None else 0
            if current_version != int(expected_checkpoint_version):
                raise _store_host.AgentConflict("compression checkpoint version changed; refresh before confirming")
            next_version = current_version + 1
            parent_row = connection.execute(
                """SELECT version FROM agent_v2_context_compression_revisions
                WHERE project_id = ? AND session_id = ? AND version = ?""",
                (self.project_id, str(operation["session_id"]), current_version),
            ).fetchone() if current_version > 0 else None
            parent_version = current_version if parent_row is not None else None
            summary = str(operation["summary_text"])
            summary_usage = self._normalize_context_summary_usage(
                _json(operation["summary_usage_json"], {})
            )
            stable_receipts = self._normalize_context_compression_receipts(
                _json(operation["stable_receipts_json"], [])
            )
            if expected_receipts is not None:
                if stable_receipts != expected_receipts:
                    raise _store_host.AgentConflict("compression preview operation ledger changed; generate a new preview")
                actual_receipts = self.list_context_compression_operation_receipts(
                    str(operation["session_id"]), receipt_tool_call_ids, _connection=connection
                )
                if actual_receipts != expected_receipts:
                    raise _store_host.AgentConflict("compression operation ledger changed; generate a new preview")
            connection.execute(
                """INSERT INTO agent_v2_context_compression_revisions(
                    project_id, session_id, version, operation_id, parent_version, request_hash,
                    algorithm_version, chunker_version, summary_text, summary_sha256,
                    source_history_fingerprint, covered_history_fingerprint,
                    covered_message_count, scope_fingerprint, summary_usage_json,
                    stable_receipts_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 2, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, str(operation["session_id"]), next_version,
                    str(operation["operation_id"]), parent_version, str(operation["request_hash"]),
                    summary, hashlib.sha256(summary.encode("utf-8")).hexdigest(),
                    str(operation["source_history_fingerprint"]),
                    str(operation["covered_history_fingerprint"]),
                    int(operation["covered_message_count"]), str(operation["scope_fingerprint"]),
                    json.dumps(summary_usage, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                    json.dumps(stable_receipts, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                    now,
                ),
            )
            connection.execute(
                """INSERT INTO agent_v2_context_checkpoints(
                    project_id, session_id, version, summary_text, source_history_fingerprint,
                    covered_history_fingerprint, covered_message_count, scope_fingerprint,
                    operation_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, session_id) DO UPDATE SET
                    version = excluded.version, summary_text = excluded.summary_text,
                    source_history_fingerprint = excluded.source_history_fingerprint,
                    covered_history_fingerprint = excluded.covered_history_fingerprint,
                    covered_message_count = excluded.covered_message_count,
                    scope_fingerprint = excluded.scope_fingerprint,
                    operation_id = excluded.operation_id, updated_at = excluded.updated_at""",
                (
                    self.project_id, str(operation["session_id"]), next_version,
                    str(operation["summary_text"]), str(operation["source_history_fingerprint"]),
                    str(operation["covered_history_fingerprint"]), int(operation["covered_message_count"]),
                    str(operation["scope_fingerprint"]), str(operation["operation_id"]), now,
                ),
            )
            connection.execute(
                """UPDATE agent_v2_context_compressions SET status = 'confirmed', version = version + 1,
                    updated_at = ? WHERE project_id = ? AND operation_id = ? AND status = 'preview_ready'""",
                (now, self.project_id, str(operation_id)),
            )
            updated = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, str(operation_id)),
            ).fetchone()
        return self._context_compression_public(updated)

    @staticmethod
    def _context_compression_revision_public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        value = dict(row)
        summary_usage = _json(value.get("summary_usage_json"), {})
        stable_receipts = _json(value.get("stable_receipts_json"), [])
        return {
            "project_id": str(value.get("project_id") or ""),
            "session_id": str(value.get("session_id") or ""),
            "version": int(value.get("version") or 0),
            "operation_id": str(value.get("operation_id") or ""),
            "parent_version": (
                int(value["parent_version"]) if value.get("parent_version") is not None else None
            ),
            "request_hash": str(value.get("request_hash") or ""),
            "algorithm_version": int(value.get("algorithm_version") or 0),
            "chunker_version": int(value.get("chunker_version") or 0),
            "summary": str(value.get("summary_text") or ""),
            "summary_sha256": str(value.get("summary_sha256") or ""),
            "source_history_fingerprint": str(value.get("source_history_fingerprint") or ""),
            "covered_history_fingerprint": str(value.get("covered_history_fingerprint") or ""),
            "covered_message_count": int(value.get("covered_message_count") or 0),
            "scope_fingerprint": str(value.get("scope_fingerprint") or ""),
            "summary_usage": dict(summary_usage) if isinstance(summary_usage, Mapping) else {},
            "stable_receipts": (
                _store_host.AgentStore._normalize_context_compression_receipts(stable_receipts)
                if isinstance(stable_receipts, list) else []
            ),
            "created_at": str(value.get("created_at") or ""),
        }

    def list_context_compression_revisions(
        self, session_id: str, *, after_version: int = 0, limit: int = 100
    ) -> dict[str, Any]:
        limit = int(limit)
        after_version = int(after_version)
        if limit < 1 or limit > 100:
            raise ValueError("compression revision page size must be between 1 and 100")
        if after_version < 0:
            raise ValueError("after_version must not be negative")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT * FROM agent_v2_context_compression_revisions
                WHERE project_id = ? AND session_id = ? AND version > ?
                ORDER BY version LIMIT ?""",
                (self.project_id, str(session_id), after_version, limit + 1),
            ).fetchall()
        has_more = len(rows) > limit
        selected = rows[:limit]
        items = [self._context_compression_revision_public(row) for row in selected]
        return {
            "items": items,
            "next_after_version": items[-1]["version"] if has_more and items else None,
        }

    def get_context_checkpoint(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT checkpoint.*,
                           revision.stable_receipts_json AS stable_receipts_json
                FROM agent_v2_context_checkpoints AS checkpoint
                LEFT JOIN agent_v2_context_compression_revisions AS revision
                  ON revision.project_id = checkpoint.project_id
                 AND revision.session_id = checkpoint.session_id
                 AND revision.version = checkpoint.version
                WHERE checkpoint.project_id = ? AND checkpoint.session_id = ?""",
                (self.project_id, session_id),
            ).fetchone()
        if row is None:
            return None
        value = dict(row)
        return {
            "project_id": str(value["project_id"]), "session_id": str(value["session_id"]),
            "version": int(value["version"]), "summary": str(value["summary_text"]),
            "source_history_fingerprint": str(value["source_history_fingerprint"]),
            "covered_history_fingerprint": str(value["covered_history_fingerprint"]),
            "covered_message_count": int(value["covered_message_count"]),
            "scope_fingerprint": str(value["scope_fingerprint"]),
            "operation_id": str(value["operation_id"]),
            "stable_receipts": self._normalize_context_compression_receipts(
                _json(value.get("stable_receipts_json"), [])
            ),
        }

    def publish_runtime_context_checkpoint(
        self,
        *,
        attempt_id: str,
        operation_id: str,
        request_hash: str,
        summary: str,
        source_history_fingerprint: str,
        covered_history_fingerprint: str,
        scope_fingerprint: str,
        covered_message_count: int,
        expected_checkpoint_version: int,
        expected_head_revision: int,
        worker_id: str,
        lease_token: str,
        stable_receipts: Sequence[Mapping[str, Any]] = (),
        summary_usage: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Publish an automatic runtime summary under the attempt lease and transcript CAS."""

        operation_id = str(operation_id or "").strip()
        request_hash = str(request_hash or "").strip()
        summary = str(summary or "").strip()
        if not operation_id or len(operation_id) > 160 or len(request_hash) != 64:
            raise ValueError("runtime compression operation identity is invalid")
        if not summary or len(summary) > 24_000:
            raise ValueError("runtime context summary is outside its size limit")
        if (
            isinstance(covered_message_count, bool)
            or int(covered_message_count) < 1
            or isinstance(expected_checkpoint_version, bool)
            or int(expected_checkpoint_version) < 0
            or isinstance(expected_head_revision, bool)
            or int(expected_head_revision) < 0
        ):
            raise ValueError("runtime checkpoint versions and message count are invalid")
        source_fingerprint = str(source_history_fingerprint or "").strip()
        covered_fingerprint = str(covered_history_fingerprint or "").strip()
        scope_fingerprint = str(scope_fingerprint or "").strip()
        if not all((source_fingerprint, covered_fingerprint, scope_fingerprint)):
            raise ValueError("runtime checkpoint fingerprints are required")
        receipts = self._normalize_context_compression_receipts(stable_receipts)
        usage = self._normalize_context_summary_usage(summary_usage)
        now = _store_host._now()

        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            attempt = self._lease_matches(
                connection,
                str(attempt_id),
                worker_id=str(worker_id),
                lease_token=str(lease_token),
            )
            if attempt is None or attempt["status"] != "running":
                raise _store_host.AgentConflict("agent attempt is no longer writable")
            session_id = str(attempt["session_id"])
            existing = connection.execute(
                "SELECT * FROM agent_v2_context_compressions WHERE project_id = ? AND operation_id = ?",
                (self.project_id, operation_id),
            ).fetchone()
            if existing is not None:
                if str(existing["session_id"]) != session_id or str(existing["request_hash"]) != request_hash:
                    raise _store_host.AgentConflict("runtime compression operation_id was reused with different data")
                if str(existing["status"]) == "confirmed":
                    connection.commit()
                    return self.get_context_checkpoint(session_id) or {}
                if str(existing["status"]) != "running":
                    raise _store_host.AgentConflict("runtime compression operation is no longer publishable")
                if (
                    str(existing["source_history_fingerprint"]) != source_fingerprint
                    or str(existing["covered_history_fingerprint"]) != covered_fingerprint
                    or str(existing["scope_fingerprint"]) != scope_fingerprint
                    or int(existing["covered_message_count"] or 0) != int(covered_message_count)
                    or int(existing["expected_checkpoint_version"] or 0) != int(expected_checkpoint_version)
                ):
                    raise _store_host.AgentConflict("runtime compression source changed before publication")

            head = connection.execute(
                """SELECT transcript_head_revision FROM agent_v2_sessions
                WHERE id = ? AND project_id = ?""",
                (session_id, self.project_id),
            ).fetchone()
            if head is None:
                raise KeyError("agent session not found")
            if int(head["transcript_head_revision"] or 0) != int(expected_head_revision):
                raise _store_host.AgentConflict("transcript history head changed before runtime checkpoint publication")
            checkpoint = connection.execute(
                "SELECT version FROM agent_v2_context_checkpoints WHERE project_id = ? AND session_id = ?",
                (self.project_id, session_id),
            ).fetchone()
            current_version = int(checkpoint[0]) if checkpoint is not None else 0
            if current_version != int(expected_checkpoint_version):
                raise _store_host.AgentConflict("runtime context checkpoint version changed")
            next_version = current_version + 1
            parent_row = connection.execute(
                """SELECT version FROM agent_v2_context_compression_revisions
                WHERE project_id = ? AND session_id = ? AND version = ?""",
                (self.project_id, session_id, current_version),
            ).fetchone() if current_version > 0 else None
            parent_version = current_version if parent_row is not None else None
            usage_json = json.dumps(usage, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            receipts_json = json.dumps(receipts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if existing is None:
                connection.execute(
                    """INSERT INTO agent_v2_context_compressions(
                        project_id, session_id, operation_id, request_hash, status,
                        source_history_fingerprint, covered_history_fingerprint, scope_fingerprint,
                        covered_message_count, expected_checkpoint_version, summary_text,
                        summary_usage_json, stable_receipts_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'confirmed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        self.project_id, session_id, operation_id, request_hash,
                        source_fingerprint, covered_fingerprint, scope_fingerprint,
                        int(covered_message_count), current_version, summary,
                        usage_json, receipts_json, now, now,
                    ),
                )
            else:
                cursor = connection.execute(
                    """UPDATE agent_v2_context_compressions SET status = 'confirmed',
                        summary_text = ?, summary_usage_json = ?, stable_receipts_json = ?,
                        version = version + 1, updated_at = ?
                    WHERE project_id = ? AND operation_id = ? AND status = 'running'""",
                    (summary, usage_json, receipts_json, now, self.project_id, operation_id),
                )
                if cursor.rowcount != 1:
                    raise _store_host.AgentConflict("runtime compression operation was settled before publication")
            connection.execute(
                """INSERT INTO agent_v2_context_compression_revisions(
                    project_id, session_id, version, operation_id, parent_version, request_hash,
                    algorithm_version, chunker_version, summary_text, summary_sha256,
                    source_history_fingerprint, covered_history_fingerprint,
                    covered_message_count, scope_fingerprint, summary_usage_json,
                    stable_receipts_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 2, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.project_id, session_id, next_version, operation_id, parent_version,
                    request_hash, summary, hashlib.sha256(summary.encode("utf-8")).hexdigest(),
                    source_fingerprint, covered_fingerprint, int(covered_message_count),
                    scope_fingerprint, usage_json, receipts_json, now,
                ),
            )
            connection.execute(
                """INSERT INTO agent_v2_context_checkpoints(
                    project_id, session_id, version, summary_text, source_history_fingerprint,
                    covered_history_fingerprint, covered_message_count, scope_fingerprint,
                    operation_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, session_id) DO UPDATE SET
                    version = excluded.version, summary_text = excluded.summary_text,
                    source_history_fingerprint = excluded.source_history_fingerprint,
                    covered_history_fingerprint = excluded.covered_history_fingerprint,
                    covered_message_count = excluded.covered_message_count,
                    scope_fingerprint = excluded.scope_fingerprint,
                    operation_id = excluded.operation_id, updated_at = excluded.updated_at""",
                (
                    self.project_id, session_id, next_version, summary, source_fingerprint,
                    covered_fingerprint, int(covered_message_count), scope_fingerprint,
                    operation_id, now,
                ),
            )
            connection.commit()
        return self.get_context_checkpoint(session_id) or {}

    def recover_incomplete_context_compressions(self) -> int:
        """A newly constructed service cannot know whether a prior process finished a model call."""

        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """UPDATE agent_v2_context_compressions SET status = 'outcome_unknown',
                    error_code = 'process_restarted',
                    error_message = '服务在预览生成期间重启；旧检查点仍然有效。',
                    version = version + 1, updated_at = ?
                WHERE project_id = ? AND status = 'running'""",
                (_store_host._now(), self.project_id),
            )
        return int(cursor.rowcount or 0)
