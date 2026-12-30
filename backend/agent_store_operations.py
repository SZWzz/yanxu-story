"""External mutation operation ledger and reconciliation for AgentStore."""

from __future__ import annotations

from .agent_limits import bounded_value
from .agent_limits import serialized_size
from .agent_store_util import _json
from typing import Any
from typing import Mapping
from typing import Sequence
import json
import sqlite3
import uuid
from . import agent_store as _store_host


class AgentOperationStoreMixin:
    """External mutation operation ledger and reconciliation for AgentStore."""
    def create_operation(
        self,
        *,
        operation_id: str,
        turn_id: str,
        attempt_id: str,
        tool_call_id: str,
        tool_name: str,
        args_hash: str,
        status: str = "planned",
        preview: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if status not in {"planned", "running", "applied", "failed", "outcome_unknown", "reconciled", "stale"}:
            raise ValueError("invalid Agent operation status")
        preview_json = json.dumps(
            bounded_value(dict(preview or {}), _store_host.MAX_INTERACTION_PREVIEW_CHARS),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if serialized_size(preview_json) > _store_host.MAX_INTERACTION_PREVIEW_CHARS:
            raise ValueError("operation preview exceeds the Agent payload limit")
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_v2_operations
                (operation_id, project_id, turn_id, attempt_id, tool_call_id, tool_name, args_hash,
                 preview_json, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(operation_id) DO NOTHING
                """,
                (
                    operation_id,
                    self.project_id,
                    turn_id,
                    attempt_id,
                    tool_call_id,
                    tool_name,
                    args_hash,
                    preview_json,
                    status,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            if row is not None and any(
                str(row[key]) != str(expected)
                for key, expected in (
                    ("turn_id", turn_id),
                    ("attempt_id", attempt_id),
                    ("tool_call_id", tool_call_id),
                    ("tool_name", tool_name),
                    ("args_hash", args_hash),
                )
            ):
                raise _store_host.AgentConflict("operation identity conflict")
        return self._operation_row(row)

    @staticmethod
    def _operation_row(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        item = dict(row)
        item["preview"] = _json(item.pop("preview_json", "{}"), {})
        item["result"] = _json(item.pop("result_json", None), None)
        item["error"] = _json(item.pop("error_json", None), None)
        return item

    def get_operation(self, operation_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
        return self._operation_row(row) if row is not None else None

    def list_operations(self, turn_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? ORDER BY created_at, operation_id",
                (turn_id, self.project_id),
            ).fetchall()
        return [self._operation_row(row) for row in rows]

    def find_applied_operation(
        self,
        *,
        turn_id: str,
        tool_name: str,
        args_hash: str,
    ) -> dict[str, Any] | None:
        """Find an exact applied intent without relying on provider call IDs.

        Matching requires the registered tool name and the complete argument
        fingerprint; a name or entity label alone must never merge intents.
        """

        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE project_id = ? AND turn_id = ? "
                "AND tool_name = ? AND args_hash = ? AND status IN ('applied', 'reconciled') "
                "ORDER BY updated_at DESC, operation_id DESC",
                (self.project_id, turn_id, tool_name, args_hash),
            ).fetchall()
        for row in rows:
            operation = self._operation_row(row)
            if operation.get("status") == "applied":
                return operation
            result = operation.get("result")
            if isinstance(result, Mapping) and result.get("reconciled_as") == "applied":
                return operation
        return None

    def update_operation(
        self,
        operation_id: str,
        *,
        status: str,
        result: Any = None,
        error: Any = None,
        attempt_id: str | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
        expected_statuses: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        allowed_statuses = {"planned", "running", "applied", "failed", "outcome_unknown", "reconciled", "stale"}
        if status not in allowed_statuses:
            raise ValueError("invalid Agent operation status")
        now = _store_host._now()
        with self._lock, self._connect() as connection:
            current_row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            if current_row is None:
                raise KeyError("agent operation not found")
            current_status = str(current_row["status"])
            if expected_statuses is not None and current_status not in set(expected_statuses):
                raise _store_host.AgentConflict("agent operation status changed before the update")
            if current_status == "outcome_unknown":
                if status == "outcome_unknown":
                    return self._operation_row(current_row)
                raise _store_host.AgentConflict("operation outcome is unknown and must be reconciled")
            if current_status in {"applied", "reconciled"} and status == current_status:
                return self._operation_row(current_row)
            if current_status == "stale" and status == current_status:
                return self._operation_row(current_row)
            if current_status in {"applied", "reconciled"} and status != current_status:
                raise _store_host.AgentConflict("agent operation is already terminal")
            if current_status == "stale" and status != current_status:
                if attempt_id or worker_id or lease_token:
                    raise _store_host.AgentConflict("stale operation requires a new preview")
                # Preserve compatibility for direct, non-service registry
                # tests that explicitly record their own terminal failure.
                if status != "failed":
                    raise _store_host.AgentConflict("stale operation requires a new preview")
            if current_status in {"planned", "running"} and status != current_status:
                if attempt_id or worker_id or lease_token:
                    if not attempt_id or not worker_id or not lease_token:
                        raise _store_host.AgentConflict("a complete Agent lease is required for operation updates")
                    attempt = self._lease_matches(
                        connection,
                        attempt_id,
                        worker_id=worker_id,
                        lease_token=lease_token,
                    )
                    if attempt is None or str(current_row["attempt_id"]) != attempt_id or attempt["status"] != "running":
                        raise _store_host.AgentConflict("agent operation lease is no longer active")
                # Direct registry tests can use a store journal without a
                # worker token.  Production AgentService always supplies the
                # lease below; the status CAS still protects stale recovery.
            elif attempt_id is not None or worker_id is not None or lease_token is not None:
                if not attempt_id or not worker_id or not lease_token:
                    raise _store_host.AgentConflict("a complete Agent lease is required for operation updates")
                attempt = self._lease_matches(
                    connection,
                    attempt_id,
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                if attempt is None or str(current_row["attempt_id"]) != attempt_id:
                    raise _store_host.AgentConflict("agent operation lease is no longer active")
            cursor = connection.execute(
                "UPDATE agent_v2_operations SET status = ?, result_json = ?, error_json = ?, updated_at = ? WHERE operation_id = ? AND project_id = ? AND status = ?",
                (
                    status,
                    json.dumps(bounded_value(result, 12_000), ensure_ascii=False, separators=(",", ":")) if result is not None else None,
                    json.dumps(bounded_value(error, 4_000), ensure_ascii=False, separators=(",", ":")) if error is not None else None,
                    now,
                    operation_id,
                    self.project_id,
                    current_status,
                ),
            )
            if cursor.rowcount != 1:
                raise _store_host.AgentConflict("agent operation status changed before the update")
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
        return self._operation_row(row)

    def reconcile_operation(
        self,
        operation_id: str,
        *,
        decision: str,
        current_hash: str | None,
        current_revision_id: str | None = None,
        result: Any = None,
    ) -> dict[str, Any]:
        """Reconcile a mutating operation only when durable state proves it."""

        if decision not in {"applied", "not_applied"}:
            raise ValueError("unsupported operation reconcile decision")
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            if row is None:
                raise KeyError("agent operation not found")
            if str(row["status"]) != "outcome_unknown":
                raise _store_host.AgentConflict("only unknown operations can be reconciled")
            tool_name = str(row["tool_name"])
            external_binding = _json(row["preview_json"], {}).get("mcp_binding") if isinstance(
                _json(row["preview_json"], {}), Mapping
            ) else None
            if isinstance(external_binding, Mapping):
                # 外部（MCP）operation：本地没有可读的目标文件，证据就是调用方带回来的
                # 只读业务观察。这里只做两件事：拒绝没有证据的收敛，以及在 `outcome_unknown`
                # 上做 CAS。证据与操作身份的绑定由 `mcp_reconciliation` 在调用前核对。
                if not isinstance(result, Mapping) or result.get("reconciled_as") != decision:
                    raise _store_host.AgentConflict(
                        "external reconciliation requires the bound evidence payload"
                    )
                reconciled_result = {
                    "reconciled_as": decision,
                    "verified": True,
                    "evidence": bounded_value(dict(result.get("evidence") or {}), 12_000),
                    "mcp_binding": bounded_value(dict(external_binding), 4_000),
                    "source": "mcp_read_only_verification",
                }
            elif tool_name == "apply_story_proposals" and decision == "not_applied":
                reconciled_result = self._verify_story_changeset_not_applied(
                    row,
                    operation_id=operation_id,
                    current_hash=current_hash,
                )
            elif tool_name == "apply_story_proposals":
                preview = _json(row["preview_json"], {})
                proposal_ids = preview.get("proposal_ids") if isinstance(preview, Mapping) else None
                baseline = preview.get("approval_baseline") if isinstance(preview, Mapping) else None
                versions = baseline.get("proposal_versions") if isinstance(baseline, Mapping) else None
                if (
                    not isinstance(proposal_ids, list)
                    or len(proposal_ids) != 1
                    or not isinstance(versions, Mapping)
                    or set(versions) != {str(proposal_ids[0])}
                ):
                    raise _store_host.AgentConflict("only one confirmed story changeset can be reconciled")
                proposal_id = str(proposal_ids[0])
                proposal = self.story_store.get_proposal(proposal_id)
                if (
                    proposal is None
                    or proposal.get("kind") != "story_changeset"
                    or proposal.get("status") != "committed"
                    or str(versions.get(proposal_id) or "") != str(proposal.get("payload_hash") or "")
                ):
                    raise _store_host.AgentConflict("the confirmed story changeset is not committed at its approved version")
                from .document_store import DocumentStore
                from .story_material_operations import get_operation as get_story_operation

                receipt = get_story_operation(self.story_store, f"story_changeset:{proposal_id}")
                receipt_result = receipt.get("result") if isinstance(receipt, Mapping) else None
                if (
                    not isinstance(receipt, Mapping)
                    or receipt.get("status") != "completed"
                    or not isinstance(receipt_result, Mapping)
                ):
                    raise _store_host.AgentConflict("the story changeset has no completed business receipt")
                expected_args_hash = str(row["args_hash"] or "")
                if (
                    str(current_hash or "") != expected_args_hash
                    or str(receipt_result.get("agent_operation_id") or "") != operation_id
                    or str(receipt_result.get("agent_operation_args_hash") or "") != expected_args_hash
                    or str(receipt_result.get("proposal_id") or "") != proposal_id
                ):
                    raise _store_host.AgentConflict("the story receipt does not match this Agent operation")
                commit_id = str(receipt_result.get("commit_id") or "")
                commit = self.story_store.get_commit(commit_id) if commit_id else None
                if commit is None:
                    raise _store_host.AgentConflict("the story changeset receipt has no readable Story Commit")
                batch_id = f"story_engine_documents:{proposal_id}"
                batch = DocumentStore(self.story_store).get_story_engine_batch(batch_id)
                document_sync_required = receipt_result.get("document_sync_required") is True
                if document_sync_required:
                    manifest = batch.get("manifest") if isinstance(batch, Mapping) else None
                    database_result = manifest.get("database_result") if isinstance(manifest, Mapping) else None
                    manifest_commit = (
                        database_result.get("commit")
                        if isinstance(database_result, Mapping)
                        else None
                    )
                    if (
                        batch is None
                        or batch.get("status") != "applied"
                        or not isinstance(manifest, Mapping)
                        or manifest.get("agent_operation_id") != operation_id
                        or manifest.get("agent_operation_args_hash") != expected_args_hash
                        or not isinstance(manifest_commit, Mapping)
                        or str(manifest_commit.get("id") or "") != commit_id
                    ):
                        raise _store_host.AgentConflict("story documents are not durably synchronized for this operation")
                    sync_status = "applied"
                    sync_operation_id = batch_id
                else:
                    if batch is not None:
                        raise _store_host.AgentConflict("an unexpected document batch prevents story operation reconciliation")
                    sync_status = "not_required"
                    sync_operation_id = None
                reconciled_result = {
                    "reconciled_as": "applied",
                    "verified": True,
                    "project_id": self.project_id,
                    "applied": [{
                        "proposal_id": proposal_id,
                        "kind": "story_changeset",
                        "status": "committed",
                        "commit_id": commit_id,
                    }],
                    "failed": None,
                    "requested_count": 1,
                    "committed_count": 1,
                    "already_committed_count": 0,
                    "failed_count": 0,
                    "not_attempted_proposal_ids": [],
                    "complete": True,
                    "document_sync": {
                        "operation_id": sync_operation_id,
                        "sync_status": sync_status,
                        "error_code": "",
                    },
                    "commit": commit,
                    "message": "Story Commit 与文档回执均已核实；没有重复写入。",
                }
            elif tool_name not in {"write_file", "apply_patch", "write_chapter"}:
                raise _store_host.AgentConflict("this operation type cannot be reconciled automatically")
            else:
                preview = _json(row["preview_json"], {})
                expected_hash = preview.get("after_hash") if decision == "applied" else preview.get("before_hash")
                if expected_hash is None:
                    hash_matches = current_hash is None
                else:
                    hash_matches = str(current_hash or "") == str(expected_hash)
                if not hash_matches:
                    raise _store_host.AgentConflict("current target hash does not prove the requested reconcile decision")
                if tool_name == "write_chapter":
                    expected_revision_id = str(preview.get("expected_revision_id") or "").strip()
                    actual_revision_id = str(current_revision_id or "").strip()
                    if not expected_revision_id or not actual_revision_id:
                        raise _store_host.AgentConflict("chapter revision evidence is required to reconcile write_chapter")
                    if decision == "applied" and actual_revision_id == expected_revision_id:
                        raise _store_host.AgentConflict("current chapter revision does not prove write_chapter was applied")
                    if decision == "not_applied" and actual_revision_id != expected_revision_id:
                        raise _store_host.AgentConflict("current chapter revision does not prove write_chapter was not applied")
            now = _store_host._now()
            if not isinstance(external_binding, Mapping) and tool_name != "apply_story_proposals":
                reconciled_result = {}
                if isinstance(result, Mapping):
                    reconciled_result.update(bounded_value(dict(result), 12_000))
                reconciled_result["reconciled_as"] = decision
                reconciled_result["verified"] = True
            cursor = connection.execute(
                "UPDATE agent_v2_operations SET status = 'reconciled', result_json = ?, error_json = NULL, updated_at = ? WHERE operation_id = ? AND project_id = ? AND status = 'outcome_unknown'",
                (
                    json.dumps(
                        reconciled_result,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    now,
                    operation_id,
                    self.project_id,
                ),
            )
            if cursor.rowcount != 1:
                raise _store_host.AgentConflict("operation status changed before reconcile")
            result = connection.execute(
                "SELECT * FROM agent_v2_operations WHERE operation_id = ? AND project_id = ?",
                (operation_id, self.project_id),
            ).fetchone()
            turn = connection.execute(
                "SELECT * FROM agent_v2_turns WHERE id = ? AND project_id = ?",
                (row["turn_id"], self.project_id),
            ).fetchone()
            attempt = connection.execute(
                "SELECT * FROM agent_v2_attempts WHERE id = ? AND project_id = ?",
                (row["attempt_id"], self.project_id),
            ).fetchone()
            event = self._append_event_connection(
                connection,
                str(turn["session_id"] if turn is not None else ""),
                turn_id=str(row["turn_id"]),
                run_id=str(attempt["run_id"] if attempt is not None else f"agent_run_reconcile_{uuid.uuid4().hex}"),
                attempt_id=str(row["attempt_id"]),
                event_type="operation_reconciled",
                status="reconciled",
                payload={"operation_id": operation_id, "tool_name": tool_name, "decision": decision},
                created_at=now,
            ) if turn is not None else None
        operation = self._operation_row(result)
        operation["event"] = self._event_row(event) if event is not None else None
        return operation

    def _verify_story_changeset_not_applied(
        self,
        operation: sqlite3.Row,
        *,
        operation_id: str,
        current_hash: str | None,
    ) -> dict[str, Any]:
        expected_args_hash = str(operation["args_hash"] or "")
        if not expected_args_hash or str(current_hash or "") != expected_args_hash:
            raise _store_host.AgentConflict("the Agent operation hash does not match the unknown operation")
        preview = _json(operation["preview_json"], {})
        proposal_ids = preview.get("proposal_ids") if isinstance(preview, Mapping) else None
        baseline = preview.get("approval_baseline") if isinstance(preview, Mapping) else None
        versions = baseline.get("proposal_versions") if isinstance(baseline, Mapping) else None
        if (
            not isinstance(proposal_ids, list)
            or len(proposal_ids) != 1
            or not isinstance(versions, Mapping)
            or set(versions) != {str(proposal_ids[0])}
        ):
            raise _store_host.AgentConflict("only one confirmed story changeset can be reconciled")
        proposal_id = str(proposal_ids[0])
        proposal = self.story_store.get_proposal(proposal_id)
        if (
            proposal is None
            or proposal.get("kind") != "story_changeset"
            or proposal.get("status") != "pending"
            or str(versions.get(proposal_id) or "") != str(proposal.get("payload_hash") or "")
        ):
            raise _store_host.AgentConflict("the story changeset is not pending at its approved version")

        from .document_store import DocumentStore
        from .story_material_operations import get_operation as get_story_operation

        if get_story_operation(self.story_store, f"story_changeset:{proposal_id}") is not None:
            raise _store_host.AgentConflict("a story changeset business receipt prevents not-applied reconciliation")
        batch_id = f"story_engine_documents:{proposal_id}"
        batch = DocumentStore(self.story_store).get_story_engine_batch(batch_id)
        manifest = batch.get("manifest") if isinstance(batch, Mapping) else None
        files = manifest.get("files") if isinstance(manifest, Mapping) else None
        database_result = manifest.get("database_result") if isinstance(manifest, Mapping) else None
        if (
            batch is None
            or batch.get("status") != "failed"
            or batch.get("error_code") != "database_not_committed"
            or not isinstance(manifest, Mapping)
            or manifest.get("database_committed") is not False
            or not isinstance(database_result, Mapping)
            or bool(database_result)
            or manifest.get("agent_operation_id") != operation_id
            or manifest.get("agent_operation_args_hash") != expected_args_hash
            or not isinstance(files, list)
            or not files
            or any(
                not isinstance(item, Mapping)
                or item.get("status") != "pending"
                or item.get("attempts") != 0
                for item in files
            )
        ):
            raise _store_host.AgentConflict("the story document journal does not prove a pre-commit no-op")
        return {
            "reconciled_as": "not_applied",
            "verified": True,
            "project_id": self.project_id,
            "proposal_id": proposal_id,
            "proposal_status": "pending",
            "document_sync": {
                "operation_id": batch_id,
                "sync_status": "not_committed",
                "error_code": "database_not_committed",
            },
            "message": "已核实数据库事务未提交；故事变更集仍是待审候选。",
        }

    def has_unknown_outcome_operation(self, turn_id: str) -> bool:
        """True when this turn holds an operation whose effect is explicitly unknown.

        This is the dispatch barrier used by the tool gateway: until business evidence
        settles it, no further mutation (local or external) may be dispatched on top.
        A *reconciled* row is not unknown any more and does not block.
        """

        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? "
                "AND status = 'outcome_unknown' LIMIT 1",
                (turn_id, self.project_id),
            ).fetchone()
        return row is not None

    def has_unknown_mutating_operation(self, turn_id: str) -> bool:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT status, result_json FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? AND status IN ('planned', 'running', 'outcome_unknown', 'reconciled')",
                (turn_id, self.project_id),
            ).fetchall()
        for row in rows:
            if str(row["status"]) != "reconciled":
                return True
            result = _json(row["result_json"], {})
            if isinstance(result, Mapping) and result.get("reconciled_as") == "applied":
                return True
        return False

    def has_reconciled_applied_operation(self, turn_id: str) -> bool:
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT result_json FROM agent_v2_operations WHERE turn_id = ? AND project_id = ? AND status = 'reconciled'",
                (turn_id, self.project_id),
            ).fetchall()
        return any((_json(row["result_json"], {}) or {}).get("reconciled_as") == "applied" for row in rows)
