"""Crash recovery for Story Engine aggregate Markdown synchronization.

The durable operation lives in ``document_operations``. The Story Commit, business
receipt, proposal transition, and journal transition to ``db_committed`` share one
SQLite transaction. Markdown files are then compare-and-swapped through
``DocumentService`` and can be resumed from the persisted target contents.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from .document_service import DocumentService
from .document_store import STORY_ENGINE_BATCH_KIND
from .story_documents import content_fingerprint
from .story_state import StoryStateError, StoryStateStore


MAX_STORY_ENGINE_DOCUMENTS = 16
MAX_STORY_ENGINE_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_STORY_ENGINE_MANIFEST_BYTES = 8 * 1024 * 1024


class StoryEngineRecoveryError(StoryStateError):
    """A durable aggregate document operation cannot be safely advanced."""


class StoryEngineDocumentCoordinator:
    """Coordinate one SQLite commit with a bounded, recoverable set of documents.

    All document contents and their before/after fingerprints are persisted before
    the DB callback can commit. Files are only written after ``db_committed`` has
    been recorded in the same transaction as the Story Commit and business receipt.
    """

    def __init__(self, store: StoryStateStore, notes_root: str) -> None:
        self.store = store
        self.documents = DocumentService(store, notes_root)
        self.journal = self.documents.documents

    def commit(
        self,
        operation_id: str,
        *,
        args_hash: str,
        files: Sequence[Mapping[str, Any]],
        database_apply: Callable[[], Mapping[str, Any]],
        affected_records: Sequence[str] = (),
        agent_operation_id: str | None = None,
        agent_operation_args_hash: str | None = None,
    ) -> dict[str, Any]:
        manifest, bound_hash = self._prepare_manifest(
            args_hash=args_hash,
            files=files,
            affected_records=affected_records,
            agent_operation_id=agent_operation_id,
            agent_operation_args_hash=agent_operation_args_hash,
        )
        batch = self.journal.begin_story_engine_batch(
            operation_id,
            args_hash=bound_hash,
            manifest=manifest,
        )
        status = str(batch.get("status") or "")
        if status == "applied":
            return self._result(batch, "applied", replayed=True)
        if status == "outcome_unknown":
            return self._result(batch, "outcome_unknown", replayed=True)
        if status == "db_committed":
            return self._sync(operation_id, replayed=True)
        if status not in {"running", "failed"}:
            raise StoryEngineRecoveryError("outcome_unknown: unsupported aggregate journal state")

        database_replayed = True
        try:
            with self.store.transaction(immediate=True) as connection:
                current = self.journal.get_story_engine_batch(operation_id)
                if current is None or current.get("args_hash") != bound_hash:
                    raise StoryEngineRecoveryError("operation_id_conflict: aggregate journal changed")
                current_status = str(current.get("status") or "")
                if current_status == "running":
                    current_manifest = current["manifest"]
                    self._verify_before_images(current_manifest)
                    result = database_apply()
                    if not isinstance(result, Mapping):
                        raise StoryEngineRecoveryError("invalid database commit result")
                    updated_manifest = dict(current_manifest)
                    updated_manifest["database_result"] = dict(result)
                    updated_manifest["database_committed"] = True
                    updated = self.journal.update_story_engine_batch(
                        operation_id,
                        args_hash=bound_hash,
                        expected_statuses=("running",),
                        status="db_committed",
                        manifest=updated_manifest,
                        connection=connection,
                    )
                    if updated is None:
                        raise StoryEngineRecoveryError(
                            "outcome_unknown: aggregate journal commit transition lost its CAS"
                        )
                    database_replayed = False
                elif current_status not in {"db_committed", "applied"}:
                    raise StoryEngineRecoveryError(
                        "outcome_unknown: aggregate journal is not claimable"
                    )
        except Exception as exc:
            current = self.journal.get_story_engine_batch(operation_id)
            if current is not None and current.get("status") == "running":
                try:
                    self.journal.update_story_engine_batch(
                        operation_id,
                        args_hash=bound_hash,
                        expected_statuses=("running",),
                        status="failed",
                        manifest=current["manifest"],
                        error_code=self._error_code(exc),
                    )
                except Exception:
                    # Preserve the original, already rolled-back transaction error.
                    pass
            raise

        return self._sync(operation_id, replayed=database_replayed)

    def reconcile(self, operation_id: str) -> dict[str, Any]:
        batch = self.journal.get_story_engine_batch(operation_id)
        if batch is None:
            raise StoryEngineRecoveryError("not_found: story engine document batch")
        status = str(batch.get("status") or "")
        if status == "db_committed":
            return self._sync(operation_id, replayed=True)
        if status == "applied":
            return self._result(batch, "applied", replayed=True)
        if status == "outcome_unknown":
            return self._result(batch, "outcome_unknown", replayed=True)
        if status == "running":
            # The DB callback and transition to db_committed are one SQLite commit.
            # A surviving running row therefore proves that no canonical DB write
            # committed and no file write was allowed to start.
            failed = self.journal.update_story_engine_batch(
                operation_id,
                args_hash=str(batch["args_hash"]),
                expected_statuses=("running",),
                status="failed",
                manifest=batch["manifest"],
                error_code="database_not_committed",
            )
            return self._result(failed or batch, "not_committed", replayed=True)
        return self._result(batch, "failed", replayed=True)

    def recover_pending(self) -> list[dict[str, Any]]:
        """Advance every durable active batch for this project after a restart.

        Each row is reconciled independently so one corrupt or unwriteable batch
        does not prevent later batches from recovering. A committed batch that
        cannot be verified is made permanently unknown and continues to block its
        affected read scope.
        """

        outcomes: list[dict[str, Any]] = []
        for batch in self.journal.list_story_engine_batches(active_only=True):
            operation_id = str(batch.get("operation_id") or "")
            if not operation_id:
                continue
            try:
                outcomes.append(self.reconcile(operation_id))
            except Exception as exc:
                current = self.journal.get_story_engine_batch(operation_id)
                if current is None:
                    outcomes.append({
                        "operation_id": operation_id,
                        "sync_status": "recovery_failed",
                        "database_result": {},
                        "replayed": True,
                        "error_code": "journal_unavailable",
                    })
                    continue
                error_code = self._error_code(exc)
                if current.get("status") == "db_committed":
                    try:
                        outcomes.append(
                            self._mark_unknown(
                                operation_id,
                                str(current["args_hash"]),
                                current["manifest"],
                                f"recovery_failed:{error_code}",
                                replayed=True,
                            )
                        )
                        continue
                    except Exception:
                        current = self.journal.get_story_engine_batch(operation_id) or current
                outcomes.append(
                    self._result(
                        current,
                        "recovery_failed",
                        replayed=True,
                        error_code=error_code,
                    )
                )
        return outcomes

    def _prepare_manifest(
        self,
        *,
        args_hash: str,
        files: Sequence[Mapping[str, Any]],
        affected_records: Sequence[str],
        agent_operation_id: str | None = None,
        agent_operation_args_hash: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        if not str(args_hash or "").strip():
            raise StoryEngineRecoveryError("invalid_request: aggregate args hash is required")
        if not isinstance(files, Sequence) or isinstance(files, (str, bytes)):
            raise StoryEngineRecoveryError("invalid_request: document files must be an array")
        if len(files) > MAX_STORY_ENGINE_DOCUMENTS:
            raise StoryEngineRecoveryError("capacity_exceeded: too many aggregate documents")

        keys = [str(item).strip() for item in affected_records]
        if any(not key for key in keys):
            raise StoryEngineRecoveryError("invalid_request: affected record key is empty")
        clean_affected = sorted(set(keys))
        clean_files: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        total_bytes = 0
        for source in files:
            if not isinstance(source, Mapping) or set(source) != {"path", "before", "after"}:
                raise StoryEngineRecoveryError("invalid_request: malformed aggregate document")
            path = self.documents.normalize_path(str(source["path"]))
            if path in seen_paths:
                raise StoryEngineRecoveryError("invalid_request: duplicate aggregate document path")
            seen_paths.add(path)
            before = source["before"]
            after = source["after"]
            if before is not None and not isinstance(before, str):
                raise StoryEngineRecoveryError("invalid_request: document before image must be text or null")
            if not isinstance(after, str):
                raise StoryEngineRecoveryError("invalid_request: document target must be text")
            before_fingerprint = content_fingerprint(before) if before is not None else None
            after_fingerprint = content_fingerprint(after)
            total_bytes += len(after.encode("utf-8"))
            if total_bytes > MAX_STORY_ENGINE_DOCUMENT_BYTES:
                raise StoryEngineRecoveryError("capacity_exceeded: aggregate documents exceed byte limit")
            if before_fingerprint == after_fingerprint:
                continue
            clean_files.append(
                {
                    "path": path,
                    "before_fingerprint": before_fingerprint,
                    "after_fingerprint": after_fingerprint,
                    "after_content": after,
                    "status": "pending",
                    "attempts": 0,
                }
            )
        if not clean_files:
            raise StoryEngineRecoveryError("invalid_request: aggregate document batch has no changes")
        clean_agent_operation_id = str(agent_operation_id or "").strip()
        clean_agent_args_hash = str(agent_operation_args_hash or "").strip()
        if bool(clean_agent_operation_id) != bool(clean_agent_args_hash):
            raise StoryEngineRecoveryError(
                "invalid_request: Agent operation id and arguments hash must be supplied together"
            )
        if len(clean_agent_operation_id) > 240 or len(clean_agent_args_hash) > 128:
            raise StoryEngineRecoveryError("invalid_request: Agent operation binding exceeds its limit")
        manifest = {
            "schema_version": 1,
            "caller_args_hash": str(args_hash),
            "agent_operation_id": clean_agent_operation_id,
            "agent_operation_args_hash": clean_agent_args_hash,
            "database_committed": False,
            "database_result": {},
            "affected_records": clean_affected,
            "files": clean_files,
        }
        serialized = json.dumps(
            manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if len(serialized) > MAX_STORY_ENGINE_MANIFEST_BYTES:
            raise StoryEngineRecoveryError("capacity_exceeded: aggregate recovery manifest is too large")
        binding = {
            "caller_args_hash": str(args_hash),
            "agent_operation_id": clean_agent_operation_id,
            "agent_operation_args_hash": clean_agent_args_hash,
            "project_id": self.store.project_id,
            "affected_records": clean_affected,
            "files": [
                {
                    "path": item["path"],
                    "before_fingerprint": item["before_fingerprint"],
                    "after_fingerprint": item["after_fingerprint"],
                }
                for item in clean_files
            ],
        }
        bound_hash = hashlib.sha256(
            json.dumps(
                binding, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        return manifest, bound_hash

    def _verify_before_images(self, manifest: Mapping[str, Any]) -> None:
        for item in manifest.get("files", []):
            if not isinstance(item, Mapping):
                raise StoryEngineRecoveryError("outcome_unknown: malformed document manifest")
            path = str(item.get("path") or "")
            expected = item.get("before_fingerprint")
            target = self.documents.target_for(path)
            if expected is None and (target.exists() or target.is_symlink()):
                raise StoryEngineRecoveryError("document_stale: document appeared before DB commit")
            if expected is not None and self.documents.current_fingerprint_by_path(path) != expected:
                raise StoryEngineRecoveryError("document_stale: document changed before DB commit")

    def _sync(self, operation_id: str, *, replayed: bool) -> dict[str, Any]:
        batch = self.journal.get_story_engine_batch(operation_id)
        if batch is None:
            raise StoryEngineRecoveryError("outcome_unknown: aggregate document journal disappeared")
        if batch["status"] == "applied":
            return self._result(batch, "applied", replayed=replayed)
        if batch["status"] == "outcome_unknown":
            return self._result(batch, "outcome_unknown", replayed=replayed)
        if batch["status"] != "db_committed":
            return self._result(batch, "not_committed", replayed=replayed)

        args_hash = str(batch["args_hash"])
        for index in range(len(batch["manifest"].get("files", []))):
            batch = self.journal.get_story_engine_batch(operation_id)
            if batch is None:
                raise StoryEngineRecoveryError("outcome_unknown: aggregate document journal disappeared")
            if batch["status"] == "outcome_unknown":
                return self._result(batch, "outcome_unknown", replayed=replayed)
            if batch["status"] == "applied":
                return self._result(batch, "applied", replayed=replayed)
            if batch["status"] != "db_committed":
                return self._result(batch, "not_committed", replayed=replayed)
            manifest = dict(batch["manifest"])
            entries = list(manifest.get("files") or [])
            entry = dict(entries[index])
            if entry.get("status") == "applied":
                continue
            path = str(entry["path"])
            current = self.documents.current_fingerprint_by_path(path)
            after_fingerprint = str(entry["after_fingerprint"])
            before_fingerprint = entry.get("before_fingerprint")
            if current == after_fingerprint:
                entry["status"] = "applied"
                entries[index] = entry
                manifest["files"] = entries
                changed = self._update_manifest(
                    operation_id, args_hash, manifest, expected=("db_committed",)
                )
                if changed is None:
                    return self._read_current_result(operation_id, replayed)
                continue
            if current != before_fingerprint:
                return self._mark_unknown(
                    operation_id,
                    args_hash,
                    manifest,
                    f"document_fingerprint_unexpected:{path}",
                    replayed=replayed,
                )

            entry["attempts"] = int(entry.get("attempts") or 0) + 1
            attempt = entry["attempts"]
            entries[index] = entry
            manifest["files"] = entries
            claimed = self._update_manifest(
                operation_id, args_hash, manifest, expected=("db_committed",)
            )
            if claimed is None:
                return self._read_current_result(operation_id, replayed)

            child_id = self._child_operation_id(operation_id, index, attempt)
            child_hash = hashlib.sha256(
                f"{path}\0{after_fingerprint}\0{attempt}".encode("utf-8")
            ).hexdigest()
            try:
                self.documents.save_path(
                    path,
                    str(entry["after_content"]),
                    expected_fingerprint=before_fingerprint,
                    if_absent=before_fingerprint is None,
                    operation_id=child_id,
                    operation_args_hash=child_hash,
                    author="story-engine",
                )
            except Exception as exc:
                current = self.documents.current_fingerprint_by_path(path)
                if current == after_fingerprint:
                    pass  # The write landed before its child journal/result returned.
                elif current == before_fingerprint:
                    return self._result(
                        self.journal.get_story_engine_batch(operation_id) or claimed,
                        "sync_pending",
                        replayed=replayed,
                        error_code=self._error_code(exc),
                    )
                else:
                    return self._mark_unknown(
                        operation_id,
                        args_hash,
                        manifest,
                        f"document_fingerprint_unexpected:{path}",
                        replayed=replayed,
                    )

            current = self.documents.current_fingerprint_by_path(path)
            if current != after_fingerprint:
                return self._mark_unknown(
                    operation_id,
                    args_hash,
                    manifest,
                    f"document_write_unverified:{path}",
                    replayed=replayed,
                )
            latest = self.journal.get_story_engine_batch(operation_id)
            if latest is None or latest["status"] != "db_committed":
                return self._read_current_result(operation_id, replayed)
            manifest = dict(latest["manifest"])
            entries = list(manifest.get("files") or [])
            entry = dict(entries[index])
            entry["status"] = "applied"
            entries[index] = entry
            manifest["files"] = entries
            changed = self._update_manifest(
                operation_id, args_hash, manifest, expected=("db_committed",)
            )
            if changed is None:
                return self._read_current_result(operation_id, replayed)

        batch = self.journal.get_story_engine_batch(operation_id)
        if batch is None:
            raise StoryEngineRecoveryError("outcome_unknown: aggregate document journal disappeared")
        manifest = dict(batch["manifest"])
        if any(
            not isinstance(item, Mapping) or item.get("status") != "applied"
            for item in manifest.get("files", [])
        ):
            return self._result(batch, "sync_pending", replayed=replayed)
        applied = self.journal.update_story_engine_batch(
            operation_id,
            args_hash=args_hash,
            expected_statuses=("db_committed",),
            status="applied",
            manifest=manifest,
        )
        return self._result(
            applied or self.journal.get_story_engine_batch(operation_id) or batch,
            "applied" if applied is not None or (self.journal.get_story_engine_batch(operation_id) or {}).get("status") == "applied" else "sync_pending",
            replayed=replayed,
        )

    def _update_manifest(
        self,
        operation_id: str,
        args_hash: str,
        manifest: Mapping[str, Any],
        *,
        expected: tuple[str, ...],
    ) -> dict[str, Any] | None:
        return self.journal.update_story_engine_batch(
            operation_id,
            args_hash=args_hash,
            expected_statuses=expected,
            status="db_committed",
            manifest=manifest,
        )

    def _mark_unknown(
        self,
        operation_id: str,
        args_hash: str,
        manifest: Mapping[str, Any],
        error_code: str,
        *,
        replayed: bool,
    ) -> dict[str, Any]:
        changed = self.journal.update_story_engine_batch(
            operation_id,
            args_hash=args_hash,
            expected_statuses=("db_committed",),
            status="outcome_unknown",
            manifest=manifest,
            error_code=error_code,
        )
        current = changed or self.journal.get_story_engine_batch(operation_id)
        if current is None:
            raise StoryEngineRecoveryError("outcome_unknown: aggregate document journal disappeared")
        return self._result(current, "outcome_unknown", replayed=replayed, error_code=error_code)

    def _read_current_result(self, operation_id: str, replayed: bool) -> dict[str, Any]:
        current = self.journal.get_story_engine_batch(operation_id)
        if current is None:
            raise StoryEngineRecoveryError("outcome_unknown: aggregate document journal disappeared")
        status = {
            "applied": "applied",
            "outcome_unknown": "outcome_unknown",
            "db_committed": "sync_pending",
        }.get(str(current.get("status") or ""), "not_committed")
        return self._result(current, status, replayed=replayed)

    @staticmethod
    def _child_operation_id(operation_id: str, file_index: int, attempt: int) -> str:
        digest = hashlib.sha256(
            f"{operation_id}\0{file_index}\0{attempt}".encode("utf-8")
        ).hexdigest()[:40]
        return f"story-engine-doc:{digest}"

    @staticmethod
    def _error_code(error: Exception) -> str:
        text = str(error).lower()
        if "outcome_unknown" in text:
            return "outcome_unknown"
        if "database_not_committed" in text:
            return "database_not_committed"
        if "document_stale" in text or "fingerprint" in text:
            return "document_stale"
        if "capacity_exceeded" in text:
            return "capacity_exceeded"
        return "document_sync_failed"

    @staticmethod
    def _result(
        batch: Mapping[str, Any],
        sync_status: str,
        *,
        replayed: bool,
        error_code: str = "",
    ) -> dict[str, Any]:
        manifest = batch.get("manifest")
        manifest = manifest if isinstance(manifest, Mapping) else {}
        database_result = manifest.get("database_result")
        return {
            "operation_id": str(batch.get("operation_id") or ""),
            "sync_status": sync_status,
            "database_result": dict(database_result) if isinstance(database_result, Mapping) else {},
            "replayed": replayed,
            "error_code": error_code or str(batch.get("error_code") or ""),
        }


def recover_story_engine_batches(
    store: StoryStateStore,
    notes_root: str,
) -> list[dict[str, Any]]:
    """Shared startup recovery entry point for one project's document batches."""

    return StoryEngineDocumentCoordinator(store, notes_root).recover_pending()
