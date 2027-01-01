"""The one writer for project documents: identity, fingerprints, conditional
saves, relocation and the trash.

Every path that can change an author's text goes through here — the documents API,
the legacy notes routes and the Agent tools — so no entry point is left with an
unconditional overwrite. Writes, moves and trashing are journalled by an
`operation_id`: the filesystem and SQLite cannot share one atomic commit, so an
interrupted operation stays queryable instead of being guessed at.
"""

from __future__ import annotations

from contextlib import nullcontext
import json
import logging
import os
import stat
import uuid
from pathlib import Path, PurePosixPath
from shutil import rmtree
from typing import Any, Callable, Mapping

from backend import share
from backend.document_store import DocumentStore
from backend.path_safety import is_link_or_junction
from backend.story_documents import content_fingerprint
from backend.story_state import StoryStateError, StoryStateStore

logger = logging.getLogger(__name__)

MARKDOWN_SUFFIXES = {".md"}
# `.storyide` holds the vault's own state; registering it would turn internal
# files into author documents.
IGNORED_DIRECTORY_NAMES = {".storyide", ".git", "__pycache__", "node_modules"}


class TrashConfirmationRequired(StoryStateError):
    """A delete was refused because its blast radius needs the author's nod.

    Carries the impact alongside the message so a route can answer 409 with the
    numbers the confirmation dialog has to show, instead of the client guessing.
    """

    def __init__(self, message: str, impact: dict[str, Any]) -> None:
        super().__init__(message)
        self.impact = impact


class DocumentService:
    """Resolve, register and fingerprint project documents."""

    def __init__(self, store: StoryStateStore, notes_root: str | Path) -> None:
        self.store = store
        self.notes_root = Path(notes_root).expanduser().resolve()
        self.documents = DocumentStore(store)

    # ── path handling ──────────────────────────────────────────────────────
    def normalize_path(self, relative_path: str) -> str:
        """Return a project-relative path, rejecting anything that escapes."""
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise StoryStateError("invalid document path")
        candidate = Path(relative_path)
        if candidate.is_absolute():
            raise StoryStateError("invalid document path: absolute paths are not allowed")
        if not self.notes_root.is_dir():
            raise StoryStateError("project document root is not available")

        target = (self.notes_root / candidate).resolve()
        try:
            relative = target.relative_to(self.notes_root)
        except ValueError as exc:
            raise StoryStateError("invalid document path: outside the project") from exc
        if any(part.lower() == ".storyide" for part in relative.parts):
            raise StoryStateError("invalid document path: reserved state directory")
        normalized = relative.as_posix()
        if not normalized or normalized == ".":
            raise StoryStateError("invalid document path")
        return normalized

    def target_for(self, relative_path: str) -> Path:
        return self.notes_root / self.normalize_path(relative_path)

    # ── reads ──────────────────────────────────────────────────────────────
    def list_documents(self) -> list[dict[str, Any]]:
        return self.documents.list_documents()

    def search_documents(self, query: str, *, limit: int = 50) -> list[dict[str, Any]]:
        return self.documents.search_documents(query, limit=limit)

    def get(self, document_id: str) -> dict[str, Any] | None:
        return self.documents.get(document_id)

    def resolve_path(self, relative_path: str) -> dict[str, Any] | None:
        normalized = self.normalize_path(relative_path)
        found = self.documents.find_by_path(normalized)
        if found is not None:
            return found
        # A file that exists on disk but was never registered has no identity yet.
        target = self.notes_root / normalized
        if target.is_file() and not target.is_symlink():
            return self.documents.register(normalized)
        return None

    def read_text(self, document_id: str) -> str | None:
        """The document's current text, or None when there is nothing readable to write on.

        This is the read that pairs with `save`: a caller that wants to change part of a
        file has to compose against the exact bytes whose fingerprint it will present.
        """
        document = self.documents.get(document_id)
        if document is None:
            return None
        if self.documents.has_pending_story_engine_batch(path=str(document["path"])):
            raise StoryStateError("sync_pending: document is being reconciled")
        return self._read_text_or_none(self.target_for(document["path"]))

    def current_fingerprint(self, document_id: str) -> str | None:
        """sha256 of the document's exact text, or None when it is not on disk.

        Uses the same helper as the tag-write guard (`story_knowledge`), so the
        two never disagree about what "unchanged" means.
        """
        document = self.documents.get(document_id)
        if document is None:
            return None
        if self.documents.has_pending_story_engine_batch(path=str(document["path"])):
            raise StoryStateError("sync_pending: document is being reconciled")
        target = self.notes_root / document["path"]
        if target.is_symlink() or not target.is_file():
            return None
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise StoryStateError(f"could not read document: {exc}") from exc
        return content_fingerprint(content)

    # ── registration ───────────────────────────────────────────────────────
    def register_document(self, relative_path: str, *, kind: str = "note") -> dict[str, Any]:
        normalized = self.normalize_path(relative_path)
        return self.documents.register(normalized, kind=kind)

    def register_existing(self) -> dict[str, int]:
        """Register every markdown file currently under the project root.

        Incremental and idempotent: it only adds missing identities and never
        touches, moves or rewrites a file.
        """
        summary = {"registered": 0, "already_registered": 0, "skipped_links": 0}
        if not self.notes_root.is_dir():
            return summary

        for relative in self._walk_markdown(summary):
            if self.documents.find_by_path(relative) is not None:
                summary["already_registered"] += 1
                continue
            self.documents.register(relative)
            summary["registered"] += 1
        return summary

    def _walk_markdown(self, summary: dict[str, int]) -> list[str]:
        found: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.notes_root, followlinks=False):
            children = []
            for name in sorted(dirnames):
                if name in IGNORED_DIRECTORY_NAMES:
                    continue
                if is_link_or_junction(Path(dirpath) / name):
                    summary["skipped_links"] += 1
                    continue
                children.append(name)
            dirnames[:] = children
            for filename in sorted(filenames):
                full = Path(dirpath) / filename
                if Path(full).suffix.lower() not in MARKDOWN_SUFFIXES:
                    continue
                # A symlink is not an author document: registering it would let a
                # link into the identity table and later into a backup or write.
                if is_link_or_junction(full):
                    summary["skipped_links"] += 1
                    continue
                if not full.is_file():
                    continue
                try:
                    relative = full.resolve().relative_to(self.notes_root).as_posix()
                except ValueError:
                    continue
                found.append(relative)
        return found

    # ── conditional writes (T07) ───────────────────────────────────────────
    def save(
        self,
        document_id: str,
        content: str,
        *,
        expected_fingerprint: str | None,
        operation_id: str,
        expected_revision_id: str | None = None,
        author: str = "author",
        operation_result_extra: Mapping[str, Any] | None = None,
        before_finalize: Callable[[dict[str, Any]], Any] | None = None,
    ) -> dict[str, Any]:
        document = self.documents.get(document_id)
        if document is None:
            raise StoryStateError("document not found")
        return self._conditional_write(
            document["path"],
            content,
            expected_fingerprint=expected_fingerprint,
            if_absent=False,
            operation_id=operation_id,
            document_id=document_id,
            expected_revision_id=expected_revision_id,
            author=author,
            operation_result_extra=operation_result_extra,
            before_finalize=before_finalize,
        )

    def save_path(
        self,
        relative_path: str,
        content: str,
        *,
        expected_fingerprint: str | None,
        if_absent: bool = False,
        operation_id: str,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        author: str = "author",
        operation_args_hash: str | None = None,
        chapter_changes: Mapping[str, Any] | None = None,
        chapter_create: Mapping[str, Any] | None = None,
        pre_write_check: Callable[[], Any] | None = None,
        after_update: Callable[[dict[str, Any]], Any] | None = None,
        before_finalize: Callable[[dict[str, Any]], Any] | None = None,
        operation_result_extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._conditional_write(
            relative_path,
            content,
            expected_fingerprint=expected_fingerprint,
            if_absent=if_absent,
            operation_id=operation_id,
            document_id=None,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            author=author,
            operation_args_hash=operation_args_hash,
            chapter_changes=chapter_changes,
            chapter_create=chapter_create,
            pre_write_check=pre_write_check,
            after_update=after_update,
            before_finalize=before_finalize,
            operation_result_extra=operation_result_extra,
        )

    def operation_status(self, operation_id: str) -> dict[str, Any] | None:
        return self.documents.get_operation(operation_id)

    def operation_result(self, operation_id: str) -> dict[str, Any] | None:
        """Read the internal result recorded atomically with a document operation.

        Operation status is safe to expose as public metadata; the result can include
        caller-owned recovery bindings and should remain inside the service layer.
        """
        return self.documents.operation_result(operation_id)

    def replay_operation(
        self,
        operation_id: str,
        *,
        kind: str,
        path: str | None,
        args_hash: str,
    ) -> dict[str, Any] | None:
        """Validate a stable operation ID before a caller reads mutable state."""
        return self._replayable(
            operation_id,
            kind=kind,
            path=path,
            args_hash=args_hash,
        )

    def begin_journaled_operation(
        self,
        operation_id: str,
        *,
        document_id: str | None,
        path: str,
        kind: str,
        args_hash: str,
        intent: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        begun = self._begin_operation(
            operation_id,
            document_id=document_id,
            path=path,
            kind=kind,
            args_hash=args_hash,
        )
        if not begun["replayed"] and intent is not None:
            self.documents.finish_operation(
                operation_id,
                "running",
                result_json=json.dumps({"intent": dict(intent)}, ensure_ascii=False),
            )
        return begun

    def finish_journaled_operation(
        self,
        operation_id: str,
        status: str,
        *,
        result: Mapping[str, Any] | None = None,
        error_code: str = "",
    ) -> dict[str, Any] | None:
        return self.documents.finish_operation(
            operation_id,
            status,
            result_json=json.dumps(dict(result), ensure_ascii=False) if result is not None else "",
            error_code=error_code,
        )

    def _conditional_write(
        self,
        relative_path: str,
        content: str,
        *,
        expected_fingerprint: str | None,
        if_absent: bool,
        operation_id: str,
        document_id: str | None,
        expected_revision_id: str | None = None,
        expected_updated_at: str | None = None,
        author: str = "author",
        operation_args_hash: str | None = None,
        chapter_changes: Mapping[str, Any] | None = None,
        chapter_create: Mapping[str, Any] | None = None,
        pre_write_check: Callable[[], Any] | None = None,
        after_update: Callable[[dict[str, Any]], Any] | None = None,
        before_finalize: Callable[[dict[str, Any]], Any] | None = None,
        operation_result_extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compare-and-swap a document, journalled by a stable operation id.

        Every write needs a precondition: either the fingerprint the author last
        saw, or an explicit `if_absent` for a new file. There is deliberately no
        "just overwrite" mode, which is the hole the old autosave route left open.
        A path a chapter owns carries a second precondition (its revision), because a
        chapter body without a `chapter_revisions` row is a version that never happened.
        """
        # Reads (including the editor's version probe) use universal newlines.
        # Normalise before journalling and writing so a pasted CRLF document
        # verifies against the same text and the revision records that text too.
        content = content.replace("\r\n", "\n").replace("\r", "\n")
        normalized = self.normalize_path(relative_path)
        target = self.notes_root / normalized
        args_payload = {
            "path": normalized,
            "document_id": document_id,
            "content": content,
            "expected_fingerprint": expected_fingerprint,
            "if_absent": if_absent,
            "expected_revision_id": expected_revision_id,
            "expected_updated_at": expected_updated_at,
            "author": author,
            "chapter_changes": dict(chapter_changes or {}),
            "chapter_create": dict(chapter_create or {}),
        }
        args_hash = operation_args_hash or content_fingerprint(
            json.dumps(
                args_payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            )
        )
        # Keep reads compatible with journal entries produced before the
        # structured args hash was introduced. Legacy hashes can only authorize
        # a replay when the recorded path and document identity also match; all
        # new writes persist the complete structured hash above.
        legacy_args_hash = content_fingerprint(
            f"{normalized}|{operation_id}|{expected_fingerprint or 'absent'}|{content}"
        )

        begun = self.documents.begin_operation(
            operation_id,
            document_id=document_id,
            path=normalized,
            kind="save",
            args_hash=args_hash,
        )
        recorded = begun["operation"]
        if recorded is not None:
            if recorded["kind"] != "save":
                raise StoryStateError(
                    f"operation id already used by a {recorded['kind']} operation: {operation_id}"
                )
            args_match = recorded["args_hash"] == args_hash or (
                operation_args_hash is None
                and recorded["args_hash"] == legacy_args_hash
                and recorded.get("document_id") == document_id
            )
            if recorded["path"] != normalized or not args_match:
                raise StoryStateError(
                    f"operation id already used for different save arguments: {operation_id}"
                )
            if recorded["status"] == "failed":
                raise StoryStateError(
                    f"operation id already has a failed outcome; use a new operation id: {operation_id}"
                )
            if recorded["status"] in {"running", "outcome_unknown"}:
                # A previous attempt may already have replaced the file. Never
                # turn an incomplete cross-resource operation into a blind retry.
                raise StoryStateError("operation outcome unknown: a matching operation is still running")
        if begun["replayed"]:
            recorded_result = self.documents.operation_result(operation_id) or {}
            return {
                **recorded_result,
                "status": "applied",
                "replayed": True,
                "operation_id": operation_id,
                "path": normalized,
                # A replay has to answer with the same identity fields as the first
                # write, or a client that retried because its answer was lost gets a
                # 500 instead of the confirmation it came for. The journal row may
                # predate the document row (a create), so fall back to the path index.
                "document_id": (recorded or {}).get("document_id")
                or recorded_result.get("document_id")
                or (self.documents.find_by_path(normalized) or {}).get("document_id"),
                "content_fingerprint": recorded_result.get("content_fingerprint")
                or self.current_fingerprint_by_path(normalized),
                "error_code": recorded.get("error_code", "") if recorded else "",
            }
        if begun["in_doubt"]:
            # A previous attempt with this id never finished: applying again could
            # duplicate an external effect, so the caller must reconcile first.
            raise StoryStateError("operation outcome unknown: a matching operation is still running")

        previous_text: str | None = None
        write_attempted = False
        written: str | None = None
        failure_code: str | None = None
        registered: dict[str, Any] | None = None
        chapter: dict[str, Any] | None = None
        chapter_created: dict[str, Any] | None = None
        chapter_updated: dict[str, Any] | None = None
        callback_result: Any = None

        try:
            # The operation intent is committed above. This transaction serializes
            # the final CAS against other project writers and keeps document identity,
            # chapter revision/metadata, and any caller callback in one SQL unit.
            # The filesystem replace is compensated below if that SQL unit fails;
            # it is never represented as an atomic SQLite effect.
            with self.store.transaction(immediate=True):
                current = self._read_fingerprint(target)
                if if_absent:
                    if current is not None:
                        failure_code = "already_exists"
                        raise StoryStateError(f"document already exists: {normalized}")
                else:
                    if current is None:
                        failure_code = "not_found"
                        raise StoryStateError("document not found on disk")
                    if not expected_fingerprint or expected_fingerprint != current:
                        failure_code = "conflict_fingerprint"
                        raise StoryStateError("content fingerprint conflict")

                chapter = self.store.find_chapter_by_note_path(normalized)
                if chapter_create is not None and chapter is not None:
                    failure_code = "chapter_exists"
                    raise StoryStateError("chapter already exists for this note path")
                if chapter_changes and chapter is None:
                    failure_code = "chapter_not_found"
                    raise StoryStateError("chapter not found")
                if chapter is not None:
                    if expected_revision_id is not None and expected_revision_id != chapter["current_revision_id"]:
                        failure_code = "conflict_revision"
                        raise StoryStateError(
                            f"revision conflict: expected {expected_revision_id}, "
                            f"current {chapter['current_revision_id']}"
                        )
                    if expected_updated_at is not None and expected_updated_at != chapter["updated_at"]:
                        failure_code = "conflict_revision"
                        raise StoryStateError("revision conflict: chapter row is stale")
                if (pre_write_check is not None or after_update is not None) and chapter is None:
                    failure_code = "chapter_not_found"
                    raise StoryStateError("chapter not found")
                if chapter_create is not None and chapter_changes:
                    failure_code = "invalid_chapter_write"
                    raise StoryStateError("chapter creation cannot include chapter update fields")

                if pre_write_check is not None:
                    pre_write_check()
                previous_text = self._read_text_or_none(target)
                try:
                    with (share.changing_note_path(self.notes_root, None, target) if if_absent else nullcontext()):
                        write_attempted = True
                        self._atomic_write(target, content)
                except share.ShareIndexError as exc:
                    failure_code = "share_update_failed"
                    raise StoryStateError("无法核对分享记录，未新建文稿") from exc
                except OSError:
                    # The rename may or may not have landed; preserve the bytes and
                    # report unknown so the author can inspect before using a new ID.
                    failure_code = "write_interrupted"
                    raise

                written = self._read_fingerprint(target)
                if written is None or written != content_fingerprint(content):
                    failure_code = "verify_failed"
                    raise StoryStateError("written content did not verify")

                registered = self.documents.find_by_path(normalized)
                if registered is None:
                    registered = self.documents.register(normalized)
                if registered.get("needs_reassociation"):
                    self.documents.set_needs_reassociation(registered["document_id"], False)

                if chapter_create is not None:
                    chapter_created = self.store.create_chapter(
                        note_path=normalized,
                        content_hash=written,
                        content_length=len(content),
                        # 2026-11-28：修订要存正文快照。
                        content=content,
                        author=author,
                        **dict(chapter_create),
                    )
                elif chapter is not None:
                    chapter_updated = self.store.update_chapter(
                        chapter["id"],
                        expected_revision_id=chapter["current_revision_id"],
                        expected_updated_at=expected_updated_at,
                        content_hash=written,
                        content_length=len(content),
                        # 2026-11-28：修订要存正文快照。
                        content=content,
                        author=author,
                        **dict(chapter_changes or {}),
                    )
                    if after_update is not None:
                        callback_result = after_update(chapter_updated)

                chapter_result = chapter_created or chapter_updated
                result = {
                    "status": "applied",
                    "replayed": False,
                    "operation_id": operation_id,
                    "document_id": registered["document_id"],
                    "path": normalized,
                    "content_fingerprint": written,
                    "chapter_id": chapter_result["id"] if chapter_result is not None else None,
                    "chapter_revision_id": (
                        chapter_result.get("current_revision_id") if chapter_result is not None else None
                    ),
                }
                result.update(dict(operation_result_extra or {}))
                if callback_result is not None:
                    result["callback_result"] = callback_result
                if before_finalize is not None:
                    before_finalize(result)
                # The success record commits with registration, chapter revision,
                # and any Story Commit callback. There is no post-commit window in
                # which the file and SQL state are applied but the journal is blank.
                self.documents.finish_operation(
                    operation_id,
                    "applied",
                    result_json=json.dumps(result, ensure_ascii=False),
                )
        except Exception as exc:
            if write_attempted and failure_code != "write_interrupted":
                rolled_back = self._restore_write_if_untouched(
                    target, written=content, previous=previous_text
                )
            else:
                rolled_back = not write_attempted
            if not failure_code:
                failure_code = getattr(exc, "code", None) or (
                    "database_finalize_failed" if write_attempted else "write_rejected"
                )
            if write_attempted and (not rolled_back or failure_code in {"write_interrupted", "verify_failed"}):
                status = "outcome_unknown"
                journal_error = failure_code
            else:
                status = "failed"
                journal_error = failure_code
            try:
                self.documents.finish_operation(
                    operation_id, status, error_code=str(journal_error or "write_rejected")
                )
            except Exception:
                logger.exception("could not finalize failed document operation %s", operation_id)
            if status == "outcome_unknown" and before_finalize is not None:
                raise StoryStateError(
                    f"operation outcome unknown: {operation_id} ({journal_error or 'write_rejected'})"
                ) from exc
            raise

        assert registered is not None and written is not None
        # `GET /api/notes` is a cached directory scan and the legacy routes cleared
        # that cache inline. Refresh only after the coordinated SQLite changes commit.
        self._refresh_path_caches(target, content)
        return result

    def version_probe(self, document_id: str) -> dict[str, Any] | None:
        """What is on disk for one document right now, without shipping its text.

        Autosave and the external-change check need a version they can compare to
        `expected_fingerprint`. The listing cannot give it — the `documents` table
        stores identity and path only — so this reads and hashes exactly one file.
        Missing, trashed and symlinked targets are answers, not errors: the caller
        has to be able to tell "gone" from "unknown".
        """
        document = self.documents.get(document_id)
        if document is None:
            return None
        result: dict[str, Any] = {
            "document_id": document_id,
            "project_id": self.store.project_id,
            "path": document["path"],
            "exists": False,
            "trashed": bool(document.get("trashed_at")),
            "content_fingerprint": None,
            "size": None,
            # The row's path resolves outside the project (a symlink an external
            # tool left behind). That is a state the author should see, not a 404.
            "escaped": False,
        }
        if result["trashed"]:
            return result
        try:
            target = self.notes_root / self.normalize_path(document["path"])
        except StoryStateError:
            result["escaped"] = True
            return result
        fingerprint = self._read_fingerprint(target)
        if fingerprint is None:
            return result
        result["exists"] = True
        result["content_fingerprint"] = fingerprint
        try:
            result["size"] = target.stat().st_size
        except OSError:  # pragma: no cover - raced with an external delete
            result["exists"] = False
            result["content_fingerprint"] = None
        return result

    def current_fingerprint_by_path(self, relative_path: str) -> str | None:
        return self._read_fingerprint(self.notes_root / self.normalize_path(relative_path))

    @staticmethod
    def _read_fingerprint(target: Path) -> str | None:
        if target.is_symlink() or not target.is_file():
            return None
        try:
            return content_fingerprint(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return None

    @staticmethod
    def _read_text_or_none(target: Path) -> str | None:
        if target.is_symlink() or not target.is_file():
            return None
        try:
            return target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):  # pragma: no cover - unreadable is not ours to fix
            return None

    @staticmethod
    def _operation_args_fingerprint(payload: Mapping[str, Any]) -> str:
        return content_fingerprint(
            json.dumps(
                dict(payload),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            )
        )

    @staticmethod
    def _validate_operation_identity(
        operation: Mapping[str, Any],
        *,
        operation_id: str,
        kind: str,
        path: str | None,
        args_hash: str,
        legacy_args_hashes: tuple[str, ...] = (),
    ) -> None:
        if operation["kind"] != kind:
            raise StoryStateError(
                f"operation id already used by a {operation['kind']} operation: {operation_id}"
            )
        arguments_match = not (
            (path is not None and operation["path"] != path)
            or operation["args_hash"] not in {
            args_hash,
            *legacy_args_hashes,
            }
        )
        if operation["status"] in {"running", "outcome_unknown"}:
            raise StoryStateError("operation outcome unknown: a matching operation is still running")
        if operation["status"] == "failed":
            raise StoryStateError(
                f"operation id already has a failed outcome; use a new operation id: {operation_id}"
            )
        if not arguments_match:
            raise StoryStateError(
                f"operation id already used for different {kind.replace('_', ' ')} arguments: {operation_id}"
            )

    def _replayable(
        self,
        operation_id: str,
        *,
        kind: str,
        path: str | None,
        args_hash: str,
        legacy_args_hashes: tuple[str, ...] = (),
    ) -> dict[str, Any] | None:
        """Validate an earlier operation before a caller checks mutable state.

        Applied calls replay their recorded result. Failed IDs are terminal, and
        running/unknown IDs require reconciliation; neither state may be converted
        into a new write by changing a path or waiting for a precondition to change.
        """
        prior = self.documents.get_operation(operation_id)
        if prior is None:
            return None
        self._validate_operation_identity(
            prior,
            operation_id=operation_id,
            kind=kind,
            path=path,
            args_hash=args_hash,
            legacy_args_hashes=legacy_args_hashes,
        )
        status = prior["status"]
        if status == "applied":
            recorded: dict[str, Any] = {
                "status": "applied",
                "replayed": True,
                "operation_id": operation_id,
                "document_id": prior["document_id"],
            }
            recorded.update(self.documents.operation_result(operation_id) or {})
            recorded["replayed"] = True
            return recorded
        if status == "failed":
            raise StoryStateError(
                f"operation id already has a failed outcome; use a new operation id: {operation_id}"
            )
        raise StoryStateError("operation outcome unknown: a matching operation is still running")

    def _begin_operation(
        self,
        operation_id: str,
        *,
        document_id: str | None,
        path: str,
        kind: str,
        args_hash: str,
        legacy_args_hashes: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """Insert intent or validate a racing caller that inserted the same id."""
        begun = self.documents.begin_operation(
            operation_id,
            document_id=document_id,
            path=path,
            kind=kind,
            args_hash=args_hash,
        )
        prior = begun.get("operation")
        if prior is None:
            return begun
        self._validate_operation_identity(
            prior,
            operation_id=operation_id,
            kind=kind,
            path=path,
            args_hash=args_hash,
            legacy_args_hashes=legacy_args_hashes,
        )
        if prior["status"] == "failed":
            raise StoryStateError(
                f"operation id already has a failed outcome; use a new operation id: {operation_id}"
            )
        if prior["status"] in {"running", "outcome_unknown"}:
            raise StoryStateError("operation outcome unknown: a matching operation is still running")
        return {**begun, "replayed": prior["status"] == "applied", "in_doubt": False}

    def _operation_result(self, operation_id: str, prior: Mapping[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {
            "status": "applied",
            "replayed": True,
            "operation_id": operation_id,
            "document_id": prior.get("document_id"),
        }
        result.update(self.documents.operation_result(operation_id) or {})
        result["replayed"] = True
        return result

    @staticmethod
    def _filesystem_token(path: Path) -> tuple[tuple[Any, ...], ...] | None:
        """Capture a moved file/tree identity without following symlinks."""
        if path.is_symlink() or not path.exists():
            return None
        records: list[tuple[Any, ...]] = []

        def record(candidate: Path, relative: str) -> None:
            info = candidate.lstat()
            records.append(
                (
                    relative,
                    info.st_dev,
                    info.st_ino,
                    stat.S_IFMT(info.st_mode),
                    info.st_size,
                    info.st_mtime_ns,
                )
            )

        try:
            record(path, "")
            if path.is_dir():
                for directory, dirnames, filenames in os.walk(path, followlinks=False):
                    base = Path(directory)
                    for name in sorted([*dirnames, *filenames]):
                        candidate = base / name
                        record(candidate, candidate.relative_to(path).as_posix())
        except OSError:
            return None
        return tuple(sorted(records))

    def _move_with_shares(self, source: Path, destination: Path, operation_id: str) -> None:
        try:
            with share.changing_note_path(self.notes_root, source, destination):
                os.replace(source, destination)
        except share.ShareIndexError as exc:
            self.documents.finish_operation(operation_id, "failed", error_code="share_update_failed")
            raise StoryStateError("无法更新分享记录，未移动文稿") from exc

    def _move_path_back_if_untouched(
        self, destination: Path, source: Path, *, expected_token: tuple[tuple[Any, ...], ...] | None
    ) -> bool:
        """Compensate a failed relocation only while both paths still match intent."""
        if expected_token is None or self._filesystem_token(destination) != expected_token:
            return False
        if source.exists() or source.is_symlink():
            return False
        try:
            source.parent.mkdir(parents=True, exist_ok=True)
            with share.changing_note_path(self.notes_root, destination, source):
                os.replace(destination, source)
        except OSError:
            logger.exception("document move compensation failed: %s -> %s", destination, source)
            return False
        return self._filesystem_token(source) == expected_token and not destination.exists()

    def _restore_write_if_untouched(
        self, target: Path, *, written: str, previous: str | None
    ) -> bool:
        """Undo our write only while the file still holds exactly what we put there.

        Same rule the chapter adapter learned from audit F05: a rollback that restores
        the bytes we *read* can eat a commit that landed in between, so if the disk no
        longer matches our write we leave it alone and let the failure be reported.
        """
        current = self._read_text_or_none(target)
        if current == previous:
            return True
        if current != written:
            logger.warning("document rollback skipped: %s no longer holds the rejected write", target)
            return False
        try:
            if previous is None:
                target.unlink(missing_ok=True)
            else:
                self._atomic_write(target, previous)
        except OSError:
            logger.exception("document rollback failed: %s", target)
            return False
        return self._read_text_or_none(target) == previous

    @staticmethod
    def _atomic_write(target: Path, content: str) -> None:
        """Write through a sibling temp file, then rename.

        A sibling (not a shared tmp dir) keeps the rename on one filesystem, so it
        is atomic; a crash leaves the original bytes intact rather than half-written.
        """
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.storyide-tmp")
        try:
            with open(temporary, "w", encoding="utf-8", newline="") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink(missing_ok=True)

    # ── relocation (T08) ───────────────────────────────────────────────────
    def move(self, from_relative: str, to_relative: str, *, operation_id: str) -> dict[str, Any]:
        """Move or rename one document, keeping its identity and chapter mapping.

        The filesystem move and the two record updates (document path, chapter
        note_path) are journalled under one operation id: a crash between them
        leaves a queryable `outcome_unknown` carrying the intended mapping rather
        than a silently stranded chapter.
        """
        source = self.normalize_path(from_relative)
        target = self.normalize_path(to_relative)
        src_path = self.notes_root / source
        dst_path = self.notes_root / target
        args_hash = self._operation_args_fingerprint(
            {"kind": "move", "source": source, "target": target}
        )
        legacy_hash = content_fingerprint(f"move|{source}|{target}|{operation_id}")

        # Checked before any filesystem precondition: a client retrying a move that
        # already succeeded must get the recorded result, not "source not found".
        replay = self._replayable(
            operation_id,
            kind="move",
            path=target,
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if replay is not None:
            return replay

        if src_path.is_symlink() or not src_path.is_file():
            raise StoryStateError(f"source document not found: {source}")
        if dst_path.exists():
            raise StoryStateError(f"target already exists: {target}")
        source_token = self._filesystem_token(src_path)

        begun = self._begin_operation(
            operation_id,
            document_id=(self.documents.find_by_path(source) or {}).get("document_id"),
            path=target,
            kind="move",
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if begun["replayed"]:
            return self._operation_result(operation_id, begun["operation"] or {})

        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            self._move_with_shares(src_path, dst_path, operation_id)
        except OSError:
            self.documents.finish_operation(
                operation_id, "outcome_unknown", error_code="move_interrupted"
            )
            raise
        self._invalidate_path_caches(src_path, dst_path)

        try:
            with self.store.transaction(immediate=True):
                document = self.documents.find_by_path(source)
                if document is None:
                    document = self.documents.register(target)
                else:
                    document = self.documents.relocate(document["document_id"], target)

                moved_chapters = self._repoint_chapters({source: target})
                result = {
                    "status": "applied",
                    "replayed": False,
                    "operation_id": operation_id,
                    "document_id": document["document_id"],
                    "path": target,
                    "previous_path": source,
                    "moved_chapters": moved_chapters,
                }
                self.documents.finish_operation(
                    operation_id, "applied", result_json=json.dumps(result, ensure_ascii=False)
                )
        except Exception:
            prior = self.documents.get_operation(operation_id)
            if prior is not None and prior["status"] == "applied":
                return self._operation_result(operation_id, prior)
            rolled_back = self._move_path_back_if_untouched(
                dst_path, src_path, expected_token=source_token
            )
            try:
                self.documents.finish_operation(
                    operation_id,
                    "failed" if rolled_back else "outcome_unknown",
                    error_code="database_finalize_failed" if rolled_back else "move_recovery_required",
                )
            except Exception:
                logger.exception("could not finalize failed document move %s", operation_id)
            raise
        return result

    def move_folder(self, from_relative: str, to_relative: str, *, operation_id: str) -> dict[str, Any]:
        """Rename or move a whole directory, rewriting every path beneath it."""
        source = self.normalize_path(from_relative)
        target = self.normalize_path(to_relative)
        src_path = self.notes_root / source
        dst_path = self.notes_root / target
        args_hash = self._operation_args_fingerprint(
            {"kind": "move_folder", "source": source, "target": target}
        )
        legacy_hash = content_fingerprint(f"move_folder|{source}|{target}|{operation_id}")

        replay = self._replayable(
            operation_id,
            kind="move_folder",
            path=target,
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if replay is not None:
            return replay

        if src_path.is_symlink() or not src_path.is_dir():
            raise StoryStateError(f"source folder not found: {source}")
        if dst_path.exists():
            raise StoryStateError(f"target already exists: {target}")
        # Moving a folder into its own descendant would orphan the subtree.
        if dst_path == src_path or src_path in dst_path.parents:
            raise StoryStateError(f"target is a descendant of the source folder: {target}")

        children = self.documents.paths_under(source)
        mapping = {doc["path"]: f"{target}/{doc['path'][len(source) + 1:]}" for doc in children}
        for relative in mapping.values():
            if (self.notes_root / relative).exists():
                raise StoryStateError(f"target already exists: {relative}")
        source_token = self._filesystem_token(src_path)

        begun = self._begin_operation(
            operation_id,
            document_id=(children[0]["document_id"] if children else None),
            path=target,
            kind="move_folder",
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if begun["replayed"]:
            return self._operation_result(operation_id, begun["operation"] or {})

        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            self._move_with_shares(src_path, dst_path, operation_id)
        except OSError:
            self.documents.finish_operation(
                operation_id, "outcome_unknown", error_code="move_interrupted"
            )
            raise
        try:
            with self.store.transaction(immediate=True):
                for old_relative, new_relative in mapping.items():
                    document = self.documents.find_by_path(old_relative)
                    if document is not None:
                        self.documents.relocate(document["document_id"], new_relative)

                moved_chapters = self._repoint_chapters(mapping)
                result = {
                    "status": "applied",
                    "replayed": False,
                    "operation_id": operation_id,
                    "path": target,
                    "previous_path": source,
                    "moved_documents": len(mapping),
                    "moved_chapters": moved_chapters,
                }
                self.documents.finish_operation(
                    operation_id, "applied", result_json=json.dumps(result, ensure_ascii=False)
                )
        except Exception:
            prior = self.documents.get_operation(operation_id)
            if prior is not None and prior["status"] == "applied":
                return self._operation_result(operation_id, prior)
            rolled_back = self._move_path_back_if_untouched(
                dst_path, src_path, expected_token=source_token
            )
            try:
                self.documents.finish_operation(
                    operation_id,
                    "failed" if rolled_back else "outcome_unknown",
                    error_code="database_finalize_failed" if rolled_back else "move_recovery_required",
                )
            except Exception:
                logger.exception("could not finalize failed folder move %s", operation_id)
            raise
        self._invalidate_path_caches(src_path, dst_path)
        return result

    def _repoint_chapters(self, path_mapping: dict[str, str]) -> int:
        """Keep `chapters.note_path` pointing at the moved file.

        Without this the chapter adapter opens a stale path and reports
        `content_available: false` for text that is perfectly intact (audit F04).
        """
        if not path_mapping:
            return 0
        updated = 0
        for chapter in self.store.list_chapters():
            current = chapter.get("note_path")
            if current in path_mapping:
                self.store.update_chapter_note_path(chapter["id"], path_mapping[current])
                updated += 1
        return updated

    def _mark_index_dirty(self, target: Path, *, is_folder: bool = False) -> None:
        """Best-effort: tell the retrieval index this path changed.

        A failure here must not turn a successful author write into an error.  The index
        also reconciles file metadata on the next retrieval, so this is an optimisation
        (it makes the next query cheap), never the correctness boundary.
        """
        try:
            from backend.story_rag import rag_index_service

            service = rag_index_service(self.store)
            if is_folder:
                service.invalidate_prefix(self.notes_root, target)
            else:
                service.invalidate_paths(self.notes_root, [target])
        except Exception:  # pragma: no cover - derived index is best-effort here
            pass

    def _refresh_path_caches(self, target: Path, content: str | None) -> None:
        """Re-read the written note into the derived caches.

        The legacy save route did this itself; with the service as the single writer
        it has to happen here, or every caller inherits a stale listing.
        """
        try:
            from backend import utils

            utils._drop_path_caches(target)
            if content is None:
                utils.note_index.on_note_deleted(str(self.notes_root), target)
            else:
                utils.note_index.on_note_saved(str(self.notes_root), target, content)
            utils._scan_cache_invalidate()
            self._mark_index_dirty(target)
        except Exception:  # pragma: no cover - caches are best-effort
            pass

    @staticmethod
    def _invalidate_path_caches(old: Path, new: Path) -> None:
        """Refresh the tag/link/scan caches that assume the previous path.

        This bypasses `utils.move_note` on purpose: that helper cannot see the
        identity or chapter rows, and calling it here would mean two owners of one
        move. The cache invalidation it did do still has to happen.
        """
        try:
            from backend import utils

            utils._drop_path_caches(old)
            utils.note_index.on_note_renamed(str(utils.Path(old).parent), old, new)
            utils._scan_cache_invalidate()
        except Exception:  # pragma: no cover - caches are best-effort
            pass

    # ── trash and restore (T09) ────────────────────────────────────────────
    IMPORT_MAX_ITEMS = 500
    IMPORT_MAX_ITEM_BYTES = 2_000_000
    EXPORT_MAX_TOTAL_BYTES = 20_000_000
    IMPORT_CONFLICT_POLICIES = ("error", "skip", "rename", "overwrite")

    @property
    def trash_root(self) -> Path:
        """Where trashed bytes wait, outside the author's document tree.

        Under the vault's own state directory and split by project, so a scan can
        never re-register deleted text as a live document and one project cannot
        list or restore another project's drafts.
        """
        return Path(self.store.state_dir) / "trash" / self.store.project_id

    def _trash_target(self, relative_within_trash: str) -> Path:
        candidate = (self.trash_root / relative_within_trash).resolve()
        if candidate != self.trash_root.resolve() and self.trash_root.resolve() not in candidate.parents:
            raise StoryStateError("invalid document path: trash location outside the project")
        return candidate

    def _affected_chapters(self, normalized_path: str) -> list[str]:
        """Chapters whose text sits at this path or inside this folder."""
        prefix = normalized_path.rstrip("/") + "/"
        return [
            chapter["id"]
            for chapter in self.store.list_chapters()
            if chapter.get("note_path") == normalized_path
            or str(chapter.get("note_path") or "").startswith(prefix)
        ]

    def trash_impact(self, relative_path: str) -> dict[str, Any]:
        """What deleting this path would cover, for the confirmation dialog.

        The UI asks before it deletes, so the server has to be able to say how much
        a folder holds without moving anything.
        """
        normalized, is_folder, members, affected = self._trash_plan(relative_path)
        return {
            "path": normalized,
            "kind": "folder" if is_folder else "document",
            "documents": len(members),
            "chapters": len(affected),
            "chapter_ids": affected,
            "entries": self._entry_count(normalized, is_folder),
        }

    def _entry_count(self, normalized: str, is_folder: bool) -> int:
        source = self.notes_root / normalized
        if is_folder:
            return sum(1 for path in source.rglob("*") if path.is_file() or path.is_dir())
        return 1 if source.is_file() else 0

    def _trash_plan(self, relative_path: str) -> tuple[str, bool, list[dict[str, Any]], list[str]]:
        normalized = self.normalize_path(relative_path)
        source = self.notes_root / normalized
        if source.is_symlink():
            raise StoryStateError(f"invalid document path: {normalized} is a symlink")
        is_folder = source.is_dir()
        if not is_folder and not source.is_file():
            raise StoryStateError(f"document not found: {normalized}")
        members = (
            self.documents.paths_under(normalized)
            if is_folder
            else [d for d in [self.documents.find_by_path(normalized)] if d is not None]
        )
        return normalized, is_folder, members, self._affected_chapters(normalized)

    def trash(self, relative_path: str, *, operation_id: str, confirm_children: bool = False) -> dict[str, Any]:
        """Move a document or folder into the project trash, keeping its identity.

        Deleting is reversible here on purpose: the author's text is the one thing
        this app may not discard on a single click. Chapter rows, their revisions
        and Story Commits are left completely untouched, so restoring brings back
        a chapter that still has its whole history.
        """
        # A retry must not report "already gone": check the journal before the
        # filesystem, then answer from the trash rows the first attempt wrote.
        normalized = self.normalize_path(relative_path)
        args_hash = self._operation_args_fingerprint(
            {"kind": "trash", "path": normalized, "confirm_children": bool(confirm_children)}
        )
        legacy_hash = content_fingerprint(f"trash|{normalized}|{operation_id}")
        replay = self._replayable(
            operation_id,
            kind="trash",
            path=normalized,
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if replay is not None:
            batch = self.documents.trash_batch(operation_id)
            if batch:
                return self._trash_result(operation_id, normalized, batch, replayed=True)
            return replay

        normalized, is_folder, members, affected = self._trash_plan(normalized)
        if is_folder and not confirm_children:
            children = self._entry_count(normalized, is_folder)
            if children:
                raise TrashConfirmationRequired(
                    f"confirmation required: {normalized} is not empty, it holds "
                    f"{len(members)} documents and {len(affected)} chapters",
                    {
                        "path": normalized,
                        "kind": "folder",
                        "documents": len(members),
                        "chapters": len(affected),
                        "chapter_ids": affected,
                        "entries": children,
                    },
                )

        begun = self._begin_operation(
            operation_id,
            document_id=(members[0]["document_id"] if members else None),
            path=normalized,
            kind="trash",
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if begun["replayed"]:
            batch = self.documents.trash_batch(operation_id)
            return self._trash_result(operation_id, normalized, batch, replayed=True)

        # Each operation owns a directory of its own, so trashing the same path
        # twice (delete, recreate, delete again) can never collide in the trash.
        source = self.notes_root / normalized
        trash_path = f"{operation_id}/{normalized}"
        destination = self._trash_target(trash_path)
        source_token = self._filesystem_token(source)
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            self._move_with_shares(source, destination, operation_id)
        except OSError:
            self.documents.finish_operation(
                operation_id, "outcome_unknown", error_code="trash_interrupted"
            )
            raise

        try:
            with self.store.transaction(immediate=True):
                if is_folder:
                    self.documents.record_trashed_folder(
                        normalized, trash_id=operation_id, trash_path=trash_path
                    )
                    for member in members:
                        self.documents.mark_trashed(
                            member["document_id"],
                            trash_id=operation_id,
                            trash_path=f"{operation_id}/{member['path']}",
                        )
                else:
                    document = self.documents.find_by_path(normalized) or self.documents.register(normalized)
                    self.documents.mark_trashed(
                        document["document_id"], trash_id=operation_id, trash_path=trash_path
                    )

                batch = self.documents.trash_batch(operation_id)
                result = self._trash_result(operation_id, normalized, batch, replayed=False)
                result["affected_chapters"] = affected
                self.documents.finish_operation(
                    operation_id, "applied", result_json=json.dumps(result, ensure_ascii=False)
                )
        except Exception:
            prior = self.documents.get_operation(operation_id)
            if prior is not None and prior["status"] == "applied":
                return self._operation_result(operation_id, prior)
            rolled_back = self._move_path_back_if_untouched(
                destination, source, expected_token=source_token
            )
            try:
                self.documents.finish_operation(
                    operation_id,
                    "failed" if rolled_back else "outcome_unknown",
                    error_code="database_finalize_failed" if rolled_back else "trash_recovery_required",
                )
            except Exception:
                logger.exception("could not finalize failed trash operation %s", operation_id)
            raise

        self._forget_from_caches(source, is_folder=is_folder)
        return result

    def _trash_result(self, operation_id, normalized, batch, *, replayed) -> dict[str, Any]:
        folder = next((row for row in batch if row["kind"] == "folder"), None)
        documents = [row for row in batch if row["kind"] != "folder"]
        head = folder or (documents[0] if documents else None)
        return {
            "status": "trashed",
            "replayed": replayed,
            "operation_id": operation_id,
            "trash_id": operation_id,
            "kind": "folder" if folder else "document",
            "path": head["path"] if head else normalized,
            "trash_path": head["trash_path"] if head else None,
            "trashed_documents": len(documents),
            "document_ids": [row["document_id"] for row in documents],
        }

    def list_trash(self) -> list[dict[str, Any]]:
        """One entry per trash operation, oldest first, with its recoverability."""
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in self.documents.trash_entries():
            grouped.setdefault(row["trash_id"], []).append(row)
        entries = []
        for trash_id, batch in grouped.items():
            summary = self._trash_result(trash_id, batch[0]["path"], batch, replayed=False)
            stored = self._trash_target(summary["trash_path"]) if summary["trash_path"] else None
            summary["available"] = bool(
                stored and (stored.is_dir() if summary["kind"] == "folder" else stored.is_file())
            )
            summary["trashed_at"] = batch[0]["trashed_at"]
            summary.pop("operation_id", None)
            entries.append(summary)
        return sorted(entries, key=lambda entry: entry["trashed_at"] or "")

    def get_by_trash(self, trash_id: str) -> dict[str, Any]:
        batch = self.documents.trash_batch(trash_id)
        if not batch:
            raise StoryStateError(f"trash entry not found: {trash_id}")
        document = next((row for row in batch if row["kind"] != "folder"), batch[0])
        return document

    def find_live_by_path(self, relative_path: str) -> dict[str, Any] | None:
        return self.documents.find_by_path(self.normalize_path(relative_path))

    def restore(self, trash_id: str, *, operation_id: str) -> dict[str, Any]:
        """Move a trashed document or folder back to the path it came from.

        Refuses to overwrite whatever occupies that path today: the author may have
        written a new document under the same name since deleting, and silently
        replacing it would turn a reversible delete into a real loss.
        """
        args_hash = self._operation_args_fingerprint(
            {"kind": "restore", "trash_id": trash_id}
        )
        legacy_hash = content_fingerprint(f"restore|{trash_id}|{operation_id}")
        replay = self._replayable(
            operation_id,
            kind="restore",
            path=None,
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if replay is not None:
            return {**replay, "trash_id": trash_id}

        batch = self.documents.trash_batch(trash_id)
        if not batch:
            raise StoryStateError(f"trash entry not found: {trash_id}")
        folder = next((row for row in batch if row["kind"] == "folder"), None)
        documents = [row for row in batch if row["kind"] != "folder"]

        if folder is not None:
            restorable = [(folder["trash_path"], self.notes_root / folder["path"])]
        else:
            restorable = [(row["trash_path"], self.notes_root / row["path"]) for row in documents]
        for _, destination in restorable:
            if destination.exists():
                raise StoryStateError(f"restore target exists: {destination.relative_to(self.notes_root)}")

        begun = self._begin_operation(
            operation_id,
            document_id=(documents[0]["document_id"] if documents else None),
            path=folder["path"] if folder else documents[0]["path"],
            kind="restore",
            args_hash=args_hash,
            legacy_args_hashes=(legacy_hash,),
        )
        if begun["replayed"]:
            return {**self._operation_result(operation_id, begun["operation"] or {}), "trash_id": trash_id}

        moved_paths: list[
            tuple[Path, Path, tuple[tuple[Any, ...], ...] | None]
        ] = []
        try:
            for stored, destination in restorable:
                source = self._trash_target(stored)
                source_token = self._filesystem_token(source)
                destination.parent.mkdir(parents=True, exist_ok=True)
                self._move_with_shares(source, destination, operation_id)
                moved_paths.append((destination, source, source_token))
        except OSError:
            self.documents.finish_operation(
                operation_id, "outcome_unknown", error_code="restore_interrupted"
            )
            raise

        try:
            with self.store.transaction(immediate=True):
                self.documents.clear_trash_batch(trash_id)
                result = {
                    "status": "applied",
                    "replayed": False,
                    "operation_id": operation_id,
                    "trash_id": trash_id,
                    "restored_documents": len(documents),
                    "paths": [str(path.relative_to(self.notes_root)) for _, path in restorable],
                }
                self.documents.finish_operation(
                    operation_id, "applied", result_json=json.dumps(result, ensure_ascii=False)
                )
        except Exception:
            prior = self.documents.get_operation(operation_id)
            if prior is not None and prior["status"] == "applied":
                return {**self._operation_result(operation_id, prior), "trash_id": trash_id}
            rolled_back = True
            for destination, source, source_token in reversed(moved_paths):
                if not self._move_path_back_if_untouched(
                    destination, source, expected_token=source_token
                ):
                    rolled_back = False
            try:
                self.documents.finish_operation(
                    operation_id,
                    "failed" if rolled_back else "outcome_unknown",
                    error_code="database_finalize_failed" if rolled_back else "restore_recovery_required",
                )
            except Exception:
                logger.exception("could not finalize failed restore operation %s", operation_id)
            raise

        self._prune_trash_batch(trash_id)
        for _, destination in restorable:
            self._restore_in_caches(destination)
        return result

    def _prune_trash_batch(self, trash_id: str) -> None:
        leftover = self._trash_target(trash_id)
        if leftover.is_dir() and not any(leftover.iterdir()):
            rmtree(leftover, ignore_errors=True)

    def _forget_from_caches(self, path: Path, *, is_folder: bool) -> None:
        """Tell the derived-data index this note is no longer in the tree.

        Trashing is a delete as far as backlinks and tags are concerned: leaving the
        entry indexed would keep showing a note the author cannot open.
        """
        try:
            from backend import utils

            if is_folder:
                utils._drop_prefix_caches(path)
                utils.note_index.on_folder_deleted(str(self.notes_root), path)
            else:
                utils._drop_path_caches(path)
                utils.note_index.on_note_deleted(str(self.notes_root), path)
            utils._scan_cache_invalidate()
            self._mark_index_dirty(path, is_folder=is_folder)
        except Exception:  # pragma: no cover - caches are best-effort
            pass

    def _restore_in_caches(self, path: Path) -> None:
        try:
            from backend import utils

            if path.is_file():
                utils.note_index.on_note_saved(str(self.notes_root), path, path.read_text(encoding="utf-8"))
            utils._scan_cache_invalidate()
            self._mark_index_dirty(path, is_folder=path.is_dir())
        except Exception:  # pragma: no cover - caches are best-effort
            pass

    # ── batch import / export (T09) ────────────────────────────────────────
    def import_batch(
        self,
        items: list[dict[str, Any]],
        *,
        batch_id: str,
        conflict: str = "error",
        target_dir: str | None = None,
    ) -> dict[str, Any]:
        """Write a set of markdown documents, reporting the outcome of each one.

        One bad path must not abort the rest, and no item may overwrite existing
        text without saying which policy allowed it. Each item gets its own
        operation id derived from `batch_id`, so retrying the same batch replays
        instead of writing a second copy.
        """
        if not isinstance(items, list) or not items:
            raise StoryStateError("import batch is empty")
        if len(items) > self.IMPORT_MAX_ITEMS:
            raise StoryStateError(
                f"too many documents in one import: {len(items)} exceeds the limit of {self.IMPORT_MAX_ITEMS}"
            )
        if conflict not in self.IMPORT_CONFLICT_POLICIES:
            raise StoryStateError(f"unknown conflict policy: {conflict}")

        batch_args_hash = self._operation_args_fingerprint(
            {"items": items, "conflict": conflict, "target_dir": target_dir}
        )
        results = [
            self._import_one(
                item,
                operation_id=f"{batch_id}:{index}",
                conflict=conflict,
                target_dir=target_dir,
                index=index,
                batch_args_hash=batch_args_hash,
            )
            for index, item in enumerate(items)
        ]
        return {
            "batch_id": batch_id,
            "conflict": conflict,
            "imported": sum(1 for row in results if row["status"] == "imported"),
            "skipped": sum(1 for row in results if row["status"] == "skipped"),
            "conflicts": sum(1 for row in results if row["status"] == "conflict"),
            "rejected": sum(1 for row in results if row["status"] == "rejected"),
            "items": results,
        }

    def _import_one(
        self,
        item: dict[str, Any],
        *,
        operation_id: str,
        conflict: str,
        target_dir: str | None,
        index: int,
        batch_args_hash: str,
    ) -> dict[str, Any]:
        raw_path = item.get("path") if isinstance(item, dict) else None
        if not isinstance(raw_path, str) or not raw_path.strip():
            return {"path": raw_path, "status": "rejected", "error_code": "invalid_path", "replayed": False}
        try:
            normalized = self.normalize_path(raw_path)
        except StoryStateError as exc:
            return {"path": raw_path, "status": "rejected", "error_code": "invalid_path",
                    "message": str(exc), "replayed": False}
        if target_dir:
            try:
                normalized = self.normalize_path(f"{target_dir.strip('/')}/{normalized}")
            except StoryStateError as exc:
                return {"path": raw_path, "status": "rejected", "error_code": "invalid_path",
                        "message": str(exc), "replayed": False}

        content = item.get("content")
        if not isinstance(content, str):
            return {"path": normalized, "status": "rejected", "error_code": "invalid_content", "replayed": False}
        if PurePosixPath(normalized).suffix.lower() not in MARKDOWN_SUFFIXES:
            return {"path": normalized, "status": "rejected", "error_code": "unsupported_type", "replayed": False}
        if len(content.encode("utf-8")) > self.IMPORT_MAX_ITEM_BYTES:
            return {"path": normalized, "status": "rejected", "error_code": "too_large", "replayed": False}

        operation_args_hash = self._operation_args_fingerprint(
            {"kind": "import", "batch_args_hash": batch_args_hash, "index": index}
        )
        prior = self.documents.get_operation(operation_id)
        if prior is not None:
            replay_path = prior["path"]
            try:
                written = self.save_path(
                    replay_path,
                    content,
                    expected_fingerprint=item.get("expected_fingerprint"),
                    operation_id=operation_id,
                    operation_args_hash=operation_args_hash,
                )
            except StoryStateError as exc:
                return {
                    "path": replay_path,
                    "status": "conflict",
                    "error_code": self._error_code(str(exc)),
                    "message": str(exc),
                    "replayed": False,
                }
            return {
                "path": written["path"],
                "status": "imported",
                "document_id": written.get("document_id"),
                "content_fingerprint": written.get("content_fingerprint"),
                "replayed": bool(written.get("replayed")),
            }

        exists = self.current_fingerprint_by_path(normalized) is not None
        if exists:
            if conflict == "error":
                return {"path": normalized, "status": "conflict", "error_code": "already_exists",
                        "replayed": False}
            if conflict == "skip":
                return {"path": normalized, "status": "skipped", "replayed": False}
            if conflict == "rename":
                normalized = self._free_name(normalized)
                exists = False

        try:
            written = self.save_path(
                normalized,
                content,
                expected_fingerprint=item.get("expected_fingerprint") if exists else None,
                if_absent=not exists,
                operation_id=operation_id,
                operation_args_hash=operation_args_hash,
            )
        except StoryStateError as exc:
            return {"path": normalized, "status": "conflict",
                    "error_code": self._error_code(str(exc)), "message": str(exc), "replayed": False}
        return {
            "path": written["path"],
            "status": "imported",
            "document_id": written.get("document_id"),
            "content_fingerprint": written.get("content_fingerprint"),
            "replayed": bool(written.get("replayed")),
        }

    def _free_name(self, normalized: str) -> str:
        stem = PurePosixPath(normalized)
        for suffix in range(2, 1000):
            candidate = f"{stem.parent.as_posix().rstrip('/')}/{stem.stem} ({suffix}).md".lstrip("/")
            if self.current_fingerprint_by_path(candidate) is None:
                return candidate
        raise StoryStateError(f"could not find a free name for {normalized}")

    def replace_all(
        self,
        *,
        find: str,
        replace: str,
        dry_run: bool = True,
        paths: list[str] | None = None,
        case_sensitive: bool = False,
        use_regex: bool = False,
        include_paths: list[str] | None = None,
    ) -> dict[str, Any]:
        """跨全书替换（2026-11-24 创作者缺失功能 3；2026-12 增强正则/大小写/勾选排除）。

        `dry_run=True` 只报命中与上下文，不写盘、不动 revision。
        真写时逐篇走 `save`（带 CAS 指纹），**任一篇失败就停**并如实报告
        「已替换 N 篇、第 N+1 篇失败」—— 不能报「全部成功」也不能报「全部失败」。
        """
        import re

        needle = str(find or "")
        replacement = str(replace or "")
        if not needle:
            raise ValueError("find must not be empty")
        if not use_regex and needle == replacement:
            raise ValueError("find and replace are identical")

        flags = 0 if case_sensitive else re.IGNORECASE
        pattern_text = needle if use_regex else re.escape(needle)
        try:
            compiled = re.compile(pattern_text, flags)
        except re.error as exc:
            raise ValueError(f"invalid regex: {exc}") from exc

        candidates = self.list_documents()
        if paths is not None:
            allowed = {self.normalize_path(path) for path in paths}
            candidates = [row for row in candidates if str(row["path"]) in allowed]
        if include_paths is not None:
            included = {self.normalize_path(path) for path in include_paths}
            candidates = [row for row in candidates if str(row["path"]) in included]

        files: list[dict[str, Any]] = []
        total_hits = 0
        for document in candidates:
            document_id = str(document["document_id"])
            content = self.read_text(document_id)
            if content is None:
                continue
            hits: list[dict[str, Any]] = []
            for match in compiled.finditer(content):
                start, end = match.start(), match.end()
                hits.append(
                    {
                        "offset": start,
                        "line": content.count("\n", 0, start) + 1,
                        "context": content[max(0, start - 40): end + 40],
                    }
                )
            if not hits:
                continue
            total_hits += len(hits)
            files.append(
                {
                    "path": str(document["path"]),
                    "document_id": document_id,
                    "hits": hits,
                    "hit_count": len(hits),
                }
            )

        if dry_run:
            return {
                "dry_run": True,
                "find": needle,
                "replace": replacement,
                "case_sensitive": bool(case_sensitive),
                "use_regex": bool(use_regex),
                "total_hits": total_hits,
                "files": files,
                "replaced_files": 0,
                "failed_files": 0,
                "status": "preview",
            }

        replaced = 0
        failed = 0
        failure: dict[str, Any] | None = None
        for row in files:
            document_id = str(row["document_id"])
            content = self.read_text(document_id)
            if content is None:
                failed += 1
                failure = {"path": row["path"], "detail": "document became unreadable"}
                break
            try:
                updated = (
                    compiled.sub(replacement, content)
                    if use_regex
                    else compiled.sub(lambda _match: replacement, content)
                )
            except re.error as exc:
                raise ValueError(f"invalid replacement: {exc}") from exc
            try:
                self.save(
                    document_id,
                    updated,
                    expected_fingerprint=self.current_fingerprint(document_id),
                    operation_id=f"replace-{uuid.uuid4().hex}",
                )
            except Exception as exc:  # noqa: BLE001 - 逐篇失败要如实报告，不能吞
                failed += 1
                failure = {"path": row["path"], "detail": str(exc)}
                break
            replaced += 1

        return {
            "dry_run": False,
            "find": needle,
            "replace": replacement,
            "case_sensitive": bool(case_sensitive),
            "use_regex": bool(use_regex),
            "total_hits": total_hits,
            "files": files,
            "replaced_files": replaced,
            "failed_files": failed,
            "failure": failure,
            "status": "ok" if failed == 0 else "partial",
        }

    def export_batch(
        self,
        *,
        document_ids: list[str] | None = None,
        paths: list[str] | None = None,
        total_limit_bytes: int | None = None,
    ) -> dict[str, Any]:
        """Read documents back out as text, one reported result per request.

        A trashed document is exported from the trash rather than reported missing:
        the author asking for their own text should get it, in any state it is in.
        """
        limit = total_limit_bytes or self.EXPORT_MAX_TOTAL_BYTES
        items: list[dict[str, Any]] = []
        total = 0
        truncated = False

        wanted: list[tuple[str | None, str | None]] = [(None, doc_id) for doc_id in (document_ids or [])]
        wanted += [(path, None) for path in (paths or [])]
        for raw_path, document_id in wanted:
            document = self.documents.get(document_id) if document_id else self.resolve_path(raw_path)
            if document is None:
                items.append({"path": document["path"] if document else raw_path,
                              "document_id": document_id, "status": "not_found",
                              "error_code": "not_found"})
                continue
            text = self._read_for_export(document)
            if text is None:
                items.append({"path": document["path"], "document_id": document["document_id"],
                              "status": "not_found", "error_code": "not_found"})
                continue
            size = len(text.encode("utf-8"))
            if total + size > limit:
                truncated = True
                items.append({"path": document["path"], "document_id": document["document_id"],
                              "status": "too_large", "error_code": "too_large"})
                continue
            total += size
            items.append({
                "path": document["path"],
                "document_id": document["document_id"],
                "status": "exported",
                "trashed": bool(document["trashed_at"]),
                "content": text,
                "content_fingerprint": content_fingerprint(text),
                "bytes": size,
            })
        return {"items": items, "total_bytes": total, "truncated": truncated}

    def _read_for_export(self, document: dict[str, Any]) -> str | None:
        if document["trashed_at"]:
            target = self._trash_target(document["trash_path"])
        else:
            target = self.notes_root / document["path"]
        if target.is_symlink() or not target.is_file():
            return None
        try:
            return target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    @staticmethod
    def _error_code(message: str) -> str:
        if "operation id already used" in message or "failed outcome" in message:
            return "operation_id_conflict"
        if "fingerprint conflict" in message:
            return "conflict_fingerprint"
        if "outcome unknown" in message:
            return "outcome_unknown"
        if "already exists" in message:
            return "already_exists"
        if "not found" in message:
            return "not_found"
        if "invalid document path" in message:
            return "invalid_path"
        return "document_error"

    # ── reconciliation ──────────────────────────────────────────────────────
    def reconcile(self) -> dict[str, list[str]]:
        """Flag registered documents whose path is gone, and clear those back.

        An external rename is *not* merged into the old identity, even when the
        bytes are identical: the author has to reassociate deliberately, because
        guessing from content would silently graft one document's history onto
        another.
        """
        report = {"missing": [], "restored": [], "unchanged": []}
        for document in self.documents.list_documents():
            target = self.notes_root / document["path"]
            exists = target.is_file() and not target.is_symlink()
            if not exists and not document["needs_reassociation"]:
                self.documents.set_needs_reassociation(document["document_id"], True)
                report["missing"].append(document["document_id"])
            elif exists and document["needs_reassociation"]:
                self.documents.set_needs_reassociation(document["document_id"], False)
                report["restored"].append(document["document_id"])
            else:
                report["unchanged"].append(document["document_id"])
        return report
