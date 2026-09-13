"""Author-controlled proposal previews and durable canon apply Sagas.

The Agent Runtime may prepare a proposal, but this service is the only new
boundary allowed to apply one.  It journals the operation before domain or
Markdown side effects and creates a Story Commit only after all steps finish.
"""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Any, Mapping
from pydantic_ai import RunContext

from .agent_policy import AgentPolicyError, normalized_arguments_hash
from .agent_runtime_store import AgentRuntimeStore, RuntimeStoreError
from .story_knowledge import _remove_story_rule_block, sync_story_record, sync_story_rule_documents
from .story_state import (
    CHAPTER_STATUSES,
    ENTITY_KINDS,
    ENTITY_STATUSES,
    RELATION_TYPES,
    RELATION_STATUSES,
    RELATION_VISIBILITIES,
    StoryStateError,
    StoryStateStore,
)
from .utils import get_note_content, save_note, validate_path_security


ALLOWED_RULE_DOCUMENTS = frozenset({"人物.md", "世界.md", "关系.md", "故事线.md"})
SUPPORTED_PROPOSAL_KINDS = frozenset(
    {
        "entity_create",
        "entity_update",
        "entity_merge",
        "relationship_batch",
        "fact_create",
        "thread_create",
        "chapter_update",
        "rule_document_patch",
    }
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _hash(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _bounded(value: Any, limit: int = 20_000) -> Any:
    encoded = _json(value)
    if len(encoded) <= limit:
        return value
    return {"truncated": True, "original_length": len(encoded)}


class CanonProposalError(StoryStateError):
    """Safe proposal/application error with an HTTP-friendly code."""

    def __init__(self, message: str, code: str = "canon_proposal_error", status: int = 400) -> None:
        self.code = code
        self.status = status
        super().__init__(message)


class AgentCanonService:
    def __init__(
        self,
        *,
        store: StoryStateStore,
        runtime_store: AgentRuntimeStore,
        notes_root: str | Path,
    ) -> None:
        self.store = store
        self.runtime_store = runtime_store
        self.notes_root = Path(notes_root).expanduser().resolve()

    def _latest_revision(self) -> str:
        commits = self.store.list_commits(limit=1)
        return str(commits[0]["id"]) if commits else "initial"

    def _current_fingerprint(self) -> str:
        return _hash(
            {
                "project_id": self.store.project_id,
                "latest_revision": self._latest_revision(),
                "entities": self.store.list_entities(status=None),
                "relationships": self.store.list_relationships(),
                "facts": self.store.list_facts(),
                "threads": self.store.list_threads(),
                "chapters": self.store.list_chapters(),
            }
        )

    @staticmethod
    def _required_text(value: Any, field: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise CanonProposalError(f"{field} is required", "invalid_payload")
        return text

    def _chapter(self, chapter_id: str) -> dict[str, Any]:
        chapter = self.store.get_chapter(str(chapter_id))
        if chapter is None:
            raise CanonProposalError("chapter not found", "chapter_not_found", 404)
        return chapter

    def _rule_path(self, raw_path: Any) -> str:
        path = str(raw_path or "").replace("\\", "/").strip("/")
        pure = PurePosixPath(path)
        if path not in ALLOWED_RULE_DOCUMENTS or pure.is_absolute() or ".." in pure.parts:
            raise CanonProposalError("rule document path is not allowed", "invalid_document_path")
        target = (self.notes_root / path).resolve()
        if not validate_path_security(str(self.notes_root), target):
            raise CanonProposalError("rule document path is not allowed", "invalid_document_path")
        return path

    def _preview_entity_create(self, payload: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        kind = self._required_text(payload.get("kind"), "kind").lower()
        if kind not in ENTITY_KINDS:
            raise CanonProposalError("unsupported entity kind", "invalid_payload")
        name = self._required_text(payload.get("name"), "name")
        existing = [item for item in self.store.list_entities(kind=kind, status=None) if item["name"] == name]
        if existing:
            raise CanonProposalError("entity already exists", "proposal_conflict", 409)
        normalized = {
            "kind": kind,
            "name": name,
            "summary": str(payload.get("summary") or "").strip(),
            "aliases": [str(item).strip() for item in payload.get("aliases", []) if str(item).strip()],
            "status": str(payload.get("status") or "active"),
            "metadata": dict(payload.get("metadata") or {}),
        }
        if normalized["status"] not in ENTITY_STATUSES:
            raise CanonProposalError("unsupported entity status", "invalid_payload")
        after = {**normalized, "id": None, "project_id": self.store.project_id}
        return normalized, {}, after, [{"resource_type": "entity", "id": None, "action": "create"}]

    def _preview_relationship_batch(self, payload: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        raw_items = payload.get("items")
        if not isinstance(raw_items, list) or not raw_items or len(raw_items) > 100:
            raise CanonProposalError("relationship batch must contain 1 to 100 items", "invalid_payload")
        normalized: list[dict[str, Any]] = []
        keys: set[tuple[str, str, str]] = set()
        def relationship_key(item: Mapping[str, Any]) -> tuple[str, str, str]:
            relation_type = str(item.get("relation_type") or "").lower()
            endpoints = (str(item.get("source_entity_id")), str(item.get("target_entity_id")))
            if (item.get("direction") or RELATION_TYPES.get(relation_type, {}).get("direction")) == "symmetric":
                endpoints = tuple(sorted(endpoints))  # type: ignore[assignment]
            return (*endpoints, relation_type)

        existing = {relationship_key(item) for item in self.store.list_relationships()}
        for index, raw in enumerate(raw_items):
            if not isinstance(raw, Mapping):
                raise CanonProposalError(f"preflight item {index} must be an object", "preflight_failed")
            item = {
                "source_entity_id": raw.get("source_entity_id", raw.get("from_entity_id")),
                "target_entity_id": raw.get("target_entity_id", raw.get("to_entity_id")),
                "relation_type": raw.get("relation_type", raw.get("type")),
                "direction": raw.get("direction"),
                "evidence": raw.get("evidence", []),
                "status": raw.get("status", "active"),
                "valid_from": raw.get("valid_from"),
                "valid_to": raw.get("valid_to"),
                "visibility": raw.get("visibility", "public"),
                "source": "author",
                "confidence": raw.get("confidence", "confirmed"),
                "revision_id": raw.get("revision_id", "proposal"),
                "notes": raw.get("notes", ""),
            }
            try:
                self.store.validate_relationship_input(**item)
            except (StoryStateError, ValueError, TypeError) as exc:
                raise CanonProposalError(f"preflight item {index}: {exc}", "preflight_failed") from exc
            item["relation_type"] = str(item["relation_type"]).lower()
            item["direction"] = item.get("direction") or RELATION_TYPES[item["relation_type"]]["direction"]
            key = relationship_key(item)
            if key in existing or key in keys:
                raise CanonProposalError(f"preflight item {index}: relationship already exists", "preflight_failed")
            keys.add(key)
            normalized.append(item)
        affected = [{"resource_type": "relationship", "id": None, "action": "create"} for _ in normalized]
        return {"items": normalized}, {}, {"items": normalized}, affected

    def _preview(self, kind: str, payload: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]], str]:
        kind = self._required_text(kind, "kind").lower()
        if kind not in SUPPORTED_PROPOSAL_KINDS:
            raise CanonProposalError(f"unsupported proposal kind: {kind}", "unsupported_proposal_kind")
        normalized: dict[str, Any]
        before: dict[str, Any]
        after: dict[str, Any]
        affected: list[dict[str, Any]]
        source_revision = str(payload.get("source_revision") or self._latest_revision())

        if kind == "entity_create":
            normalized, before, after, affected = self._preview_entity_create(payload)
        elif kind == "relationship_batch":
            normalized, before, after, affected = self._preview_relationship_batch(payload)
        elif kind == "fact_create":
            normalized = dict(payload)
            normalized.pop("source_revision", None)
            normalized["source"] = "author"
            try:
                self.store.validate_fact_input(
                    subject_entity_id=normalized.get("subject_entity_id", ""),
                    predicate=normalized.get("predicate", ""),
                    object_entity_id=normalized.get("object_entity_id"),
                    object_value=normalized.get("object_value"),
                    status=normalized.get("status", "active"),
                    evidence=normalized.get("evidence", []),
                    valid_from=normalized.get("valid_from"),
                    valid_to=normalized.get("valid_to"),
                    source="author",
                    confidence=normalized.get("confidence", "confirmed"),
                    revision_id=normalized.get("revision_id", "proposal"),
                    notes=normalized.get("notes", ""),
                )
            except (StoryStateError, ValueError, TypeError) as exc:
                raise CanonProposalError(f"preflight: {exc}", "preflight_failed") from exc
            before, after, affected = {}, dict(normalized), [{"resource_type": "fact", "id": None, "action": "create"}]
        elif kind == "thread_create":
            normalized = dict(payload)
            normalized.pop("source_revision", None)
            normalized["title"] = self._required_text(normalized.get("title"), "title")
            normalized["status"] = str(normalized.get("status") or "open")
            if normalized["status"] not in {"open", "resolved", "dormant", "archived"}:
                raise CanonProposalError("unsupported thread status", "invalid_payload")
            for entity_id in normalized.get("entity_ids", []) or []:
                if self.store.get_entity(str(entity_id)) is None:
                    raise CanonProposalError("thread entity reference is outside the project", "project_scope_mismatch", 409)
            for chapter_id in normalized.get("chapter_ids", []) or []:
                self._chapter(str(chapter_id))
            before, after, affected = {}, dict(normalized), [{"resource_type": "thread", "id": None, "action": "create"}]
        elif kind == "entity_update":
            entity_id = self._required_text(payload.get("entity_id"), "entity_id")
            current = self.store.get_entity(entity_id)
            if current is None:
                raise CanonProposalError("entity not found", "entity_not_found", 404)
            changes = {key: value for key, value in payload.items() if key in {"kind", "name", "summary", "aliases", "status", "metadata"}}
            if not changes:
                raise CanonProposalError("entity update has no changes", "invalid_payload")
            after = dict(current)
            after.update(changes)
            if after.get("kind") not in ENTITY_KINDS or after.get("status") not in ENTITY_STATUSES:
                raise CanonProposalError("entity update is invalid", "preflight_failed")
            normalized = {"entity_id": entity_id, "expected_updated_at": payload.get("expected_updated_at"), **changes}
            before, affected = current, [{"resource_type": "entity", "id": entity_id, "action": "update"}]
            source_revision = str(payload.get("source_revision") or current.get("updated_at") or source_revision)
        elif kind == "chapter_update":
            chapter_id = self._required_text(payload.get("chapter_id"), "chapter_id")
            current = self._chapter(chapter_id)
            changes = {key: value for key, value in payload.items() if key in {"title", "status", "pov_entity_id", "participant_entity_ids", "contract"}}
            if not changes:
                raise CanonProposalError("chapter update has no changes", "invalid_payload")
            if changes.get("status", current["status"]) not in CHAPTER_STATUSES:
                raise CanonProposalError("unsupported chapter status", "preflight_failed")
            revisions = self.store.list_chapter_revisions(chapter_id)
            latest_revision = revisions[-1] if revisions else {}
            content_hash = payload.get("content_hash", latest_revision.get("content_hash", current.get("content_hash", "")))
            content_length = payload.get("content_length", latest_revision.get("content_length", 0))
            if not isinstance(content_length, int) or content_length < 0:
                raise CanonProposalError("content_length must be a non-negative integer", "invalid_payload")
            normalized = {
                "chapter_id": chapter_id,
                "expected_revision_id": payload.get("expected_revision_id", current["current_revision_id"]),
                "expected_updated_at": payload.get("expected_updated_at"),
                "content_hash": str(content_hash or ""),
                "content_length": content_length,
                "author": str(payload.get("author") or "author").strip() or "author",
                **changes,
            }
            before = current
            after = {**current, **changes, "content_hash": normalized["content_hash"], "content_length": content_length}
            affected = [{"resource_type": "chapter", "id": chapter_id, "action": "update"}]
            source_revision = str(payload.get("source_revision") or current["current_revision_id"])
        elif kind == "rule_document_patch":
            path = self._rule_path(payload.get("path"))
            current_content = get_note_content(str(self.notes_root), path) or ""
            normalized = {"path": path, "content": str(payload.get("content") or "")[:200_000], "expected_fingerprint": payload.get("expected_fingerprint") or _hash(current_content)}
            before = {"path": path, "fingerprint": _hash(current_content), "length": len(current_content)}
            after = {"path": path, "fingerprint": _hash(normalized["content"]), "length": len(normalized["content"])}
            affected = [{"resource_type": "rule_document", "path": path, "action": "patch"}]
            source_revision = str(payload.get("source_revision") or self._latest_revision())
        elif kind == "entity_merge":
            source_id = self._required_text(payload.get("source_entity_id"), "source_entity_id")
            target_id = self._required_text(payload.get("target_entity_id"), "target_entity_id")
            source_entity = self.store.get_entity(source_id)
            target_entity = self.store.get_entity(target_id)
            if source_entity is None or target_entity is None:
                raise CanonProposalError("merge entities must belong to this project", "project_scope_mismatch", 409)
            if source_id == target_id:
                raise CanonProposalError("cannot merge an entity into itself", "preflight_failed")
            normalized = {"source_entity_id": source_id, "target_entity_id": target_id, "archive_source": bool(payload.get("archive_source", True))}
            before = {"source": source_entity, "target": target_entity}
            after = {"target": target_entity, "source_status": "archived" if normalized["archive_source"] else source_entity["status"]}
            affected = [{"resource_type": "entity", "id": source_id, "action": "merge"}, {"resource_type": "entity", "id": target_id, "action": "receive_references"}]
            source_revision = str(payload.get("source_revision") or source_entity.get("updated_at") or source_revision)
        else:  # pragma: no cover - guarded by SUPPORTED_PROPOSAL_KINDS
            raise CanonProposalError("unsupported proposal kind", "unsupported_proposal_kind")
        return normalized, _bounded(before), _bounded(after), affected, source_revision

    def preview(
        self,
        *,
        kind: str,
        payload: Mapping[str, Any],
        idempotency_key: str = "",
        commit_message: str = "",
        actor: str = "author",
    ) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise CanonProposalError("proposal payload must be an object", "invalid_payload")
        if str(kind or "").strip().lower() == "canon_reconciliation":
            return self.preview_reconciliation(
                proposal_id=payload.get("proposal_id"),
                resolution=payload.get("resolution") or {},
                idempotency_key=idempotency_key,
                commit_message=commit_message,
                actor=actor,
            )
        normalized, before, after, affected, source_revision = self._preview(kind, payload)
        source_fingerprint = self._current_fingerprint()
        risks: list[dict[str, Any]] = []
        if str(kind) == "entity_merge":
            risks.append({"code": "reference_migration", "message": "关系、事实、故事线和章节引用将迁移到目标实体"})
        return self.store.create_proposal(
            kind=str(kind).strip().lower(),
            payload=normalized,
            source_revision=source_revision,
            before=before,
            after=after,
            affected={"resources": affected, "resource_type": affected[0].get("resource_type") if affected else ""},
            conflicts=[],
            risks=risks,
            source_fingerprint=source_fingerprint,
            idempotency_key=idempotency_key,
            commit_message=commit_message or f"Apply {kind}",
            actor=actor,
        )

    def preview_reconciliation(
        self,
        *,
        proposal_id: Any,
        resolution: Mapping[str, Any],
        idempotency_key: str = "",
        commit_message: str = "",
        actor: str = "author",
    ) -> dict[str, Any]:
        """Create an explicit reconciliation proposal for an existing conflict."""

        original = self._proposal(self._required_text(proposal_id, "proposal_id"))
        if original.get("status") not in {"stale", "pending"}:
            raise CanonProposalError("only a pending or stale proposal can be reconciled", "proposal_stale", 409)
        if original.get("status") != "stale" and not original.get("conflicts"):
            raise CanonProposalError("proposal has no recorded conflict", "proposal_conflict", 409)
        if not isinstance(resolution, Mapping) or not resolution:
            raise CanonProposalError("reconciliation resolution is required", "invalid_payload")
        original_payload = original.get("payload") if isinstance(original.get("payload"), Mapping) else {}
        unknown = sorted(set(resolution) - set(original_payload))
        if unknown:
            raise CanonProposalError(
                f"reconciliation cannot introduce fields: {', '.join(str(item) for item in unknown)}",
                "invalid_payload",
            )
        revised_payload = {**dict(original_payload), **dict(resolution)}
        target_kind = self._required_text(original.get("kind"), "proposal.kind")
        normalized, before, after, affected, source_revision = self._preview(target_kind, revised_payload)
        return self.store.create_proposal(
            kind="canon_reconciliation",
            payload={
                "original_proposal_id": original["id"],
                "target_kind": target_kind,
                "target_payload": normalized,
            },
            source_revision=source_revision,
            before={"original_proposal": original, "target_before": before},
            after=after,
            affected={"resources": affected, "resource_type": affected[0].get("resource_type") if affected else ""},
            conflicts=[],
            risks=[{"code": "explicit_reconciliation", "message": "仅按作者/模型提供的冲突解决字段生成新提案"}],
            source_fingerprint=self._current_fingerprint(),
            idempotency_key=idempotency_key,
            commit_message=commit_message or f"Reconcile {target_kind}",
            actor=actor,
        )

    def _proposal(self, proposal_id: str) -> dict[str, Any]:
        proposal = self.store.get_proposal(proposal_id)
        if proposal is None:
            raise CanonProposalError("proposal not found", "proposal_not_found", 404)
        return proposal

    def _set_operation_id(self, proposal_id: str, operation_id: str) -> None:
        with self.store._connect() as connection:
            connection.execute(
                "UPDATE proposals SET operation_id = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (operation_id, _now(), proposal_id, self.store.project_id),
            )

    def _markdown_snapshots(self) -> dict[Path, str]:
        if not self.notes_root.exists():
            return {}
        snapshots: dict[Path, str] = {}
        for path in self.notes_root.rglob("*.md"):
            if not path.is_file():
                continue
            try:
                snapshots[path] = path.read_text(encoding="utf-8")
            except OSError as exc:
                raise CanonProposalError("failed to read Markdown before merge", "document_read_failed") from exc
        return snapshots

    @staticmethod
    def _restore_markdown_snapshots(snapshots: Mapping[Path, str]) -> None:
        for path, content in snapshots.items():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            except OSError:
                # The operation is already reported as unknown by the caller;
                # do not hide the original failure behind best-effort rollback.
                continue

    def _replace_markdown_entity_references(
        self,
        *,
        source_id: str,
        target_id: str,
        source_name: str,
        target_name: str,
    ) -> dict[str, Any]:
        changed_files = 0
        replacements = 0
        if not self.notes_root.exists():
            return {"changed_files": 0, "replacements": 0}
        source_link = f"[[{source_name}]]"
        target_link = f"[[{target_name}]]"
        source_reference = f"entity:{source_id}"
        target_reference = f"entity:{target_id}"
        marker = f"<!-- storyide:entity:{source_id} -->"
        for path in self.notes_root.rglob("*.md"):
            if not path.is_file():
                continue
            original = path.read_text(encoding="utf-8")
            updated_lines: list[str] = []
            file_replacements = 0
            for line in original.splitlines(keepends=True):
                updated = line.replace(source_link, target_link)
                if marker not in line:
                    updated = updated.replace(source_reference, target_reference)
                if updated != line:
                    # Count each semantic reference rather than relying on
                    # byte-length differences (names may have different width).
                    file_replacements += line.count(source_link)
                    if marker not in line:
                        file_replacements += line.count(source_reference)
                updated_lines.append(updated)
            updated_content = "".join(updated_lines)
            if updated_content == original:
                continue
            try:
                path.write_text(updated_content, encoding="utf-8")
            except OSError as exc:
                raise CanonProposalError("failed to update Markdown entity references", "document_write_failed") from exc
            changed_files += 1
            replacements += file_replacements
        return {"changed_files": changed_files, "replacements": replacements}

    def _merge_progress(self, operation_id: str, progress: Mapping[str, Any]) -> None:
        self.runtime_store.update_operation(
            operation_id,
            project_id=self.store.project_id,
            status="planned",
            progress=dict(progress),
        )

    def _apply_entity_merge(self, payload: Mapping[str, Any], operation_id: str) -> list[str]:
        source_id = str(payload["source_entity_id"])
        target_id = str(payload["target_entity_id"])
        source = self.store.get_entity(source_id)
        target = self.store.get_entity(target_id)
        if source is None or target is None:
            raise CanonProposalError("merge entities must belong to this project", "project_scope_mismatch", 409)
        snapshots = self._markdown_snapshots()
        relationship_ids: list[str] = []
        try:
            target_aliases = list(target.get("aliases") or [])
            for alias in [source.get("name"), *(source.get("aliases") or [])]:
                normalized_alias = str(alias or "").strip()
                if normalized_alias and normalized_alias.casefold() != str(target.get("name") or "").casefold() and normalized_alias.casefold() not in {item.casefold() for item in target_aliases}:
                    target_aliases.append(normalized_alias)
            target = self.store.update_entity(
                target_id,
                expected_updated_at=target["updated_at"],
                aliases=target_aliases,
            )
            sync_story_record(self.notes_root, self.store, "entity", target)
            self._merge_progress(operation_id, {"target_aliases": target_aliases, "aliases_migrated": True})

            relationships = self.store.list_relationships()
            for relationship in relationships:
                changes: dict[str, Any] = {}
                if relationship["source_entity_id"] == source_id:
                    changes["source_entity_id"] = target_id
                if relationship["target_entity_id"] == source_id:
                    changes["target_entity_id"] = target_id
                if not changes:
                    continue
                if changes.get("source_entity_id") == changes.get("target_entity_id"):
                    _remove_story_rule_block(self.notes_root, "relationship", relationship)
                    self.store.delete_relationship(relationship["id"], expected_revision_id=relationship["revision_id"])
                else:
                    next_source = changes.get("source_entity_id", relationship["source_entity_id"])
                    next_target = changes.get("target_entity_id", relationship["target_entity_id"])
                    relation_type = relationship["relation_type"]
                    duplicate = any(
                        other["id"] != relationship["id"]
                        and other["relation_type"] == relation_type
                        and {
                            other["source_entity_id"], other["target_entity_id"]
                        } == {next_source, next_target}
                        if relationship.get("direction") == "symmetric"
                        else other["source_entity_id"] == next_source
                        and other["target_entity_id"] == next_target
                        for other in relationships
                    )
                    if duplicate:
                        _remove_story_rule_block(self.notes_root, "relationship", relationship)
                        self.store.delete_relationship(relationship["id"], expected_revision_id=relationship["revision_id"])
                    else:
                        updated_relationship = self.store.update_relationship(
                            relationship["id"], expected_revision_id=relationship["revision_id"], **changes
                        )
                        sync_story_record(self.notes_root, self.store, "relationship", updated_relationship)
                relationship_ids.append(relationship["id"])
            self._merge_progress(operation_id, {"relationships_migrated": len(relationship_ids), "relationship_ids": relationship_ids})

            fact_count = 0
            for fact in self.store.list_facts():
                changes = {}
                if fact["subject_entity_id"] == source_id:
                    changes["subject_entity_id"] = target_id
                if fact.get("object_entity_id") == source_id:
                    changes["object_entity_id"] = target_id
                if not changes:
                    continue
                updated_fact = self.store.update_fact(
                    fact["id"], expected_revision_id=fact["revision_id"], **changes
                )
                sync_story_record(self.notes_root, self.store, "fact", updated_fact)
                fact_count += 1
            self._merge_progress(operation_id, {"facts_migrated": fact_count})

            thread_count = 0
            for thread in self.store.list_threads():
                if source_id not in thread.get("entity_ids", []):
                    continue
                ids = [target_id if item == source_id else item for item in thread.get("entity_ids", [])]
                updated_thread = self.store.update_thread(
                    thread["id"], expected_revision_id=thread["revision_id"], entity_ids=ids
                )
                sync_story_record(self.notes_root, self.store, "thread", updated_thread)
                thread_count += 1
            self._merge_progress(operation_id, {"threads_migrated": thread_count})

            chapter_count = 0
            for chapter in self.store.list_chapters():
                if chapter.get("pov_entity_id") != source_id and source_id not in chapter.get("participant_entity_ids", []):
                    continue
                participants = [target_id if item == source_id else item for item in chapter.get("participant_entity_ids", [])]
                revisions = self.store.list_chapter_revisions(chapter["id"])
                latest = revisions[-1] if revisions else {}
                self.store.update_chapter(
                    chapter["id"],
                    expected_revision_id=chapter["current_revision_id"],
                    content_hash=str(latest.get("content_hash") or chapter.get("content_hash") or ""),
                    content_length=int(latest.get("content_length") or 0),
                    pov_entity_id=target_id if chapter.get("pov_entity_id") == source_id else chapter.get("pov_entity_id"),
                    participant_entity_ids=participants,
                )
                chapter_count += 1
            self._merge_progress(operation_id, {"chapters_migrated": chapter_count})

            if payload.get("archive_source", True):
                archived_source = self.store.update_entity(
                    source_id, expected_updated_at=source["updated_at"], status="archived"
                )
                sync_story_record(self.notes_root, self.store, "entity", archived_source)

            markdown = self._replace_markdown_entity_references(
                source_id=source_id,
                target_id=target_id,
                source_name=str(source.get("name") or ""),
                target_name=str(target.get("name") or ""),
            )
            self._merge_progress(operation_id, {"markdown": markdown, "completed": True})
            return relationship_ids
        except Exception:
            self._restore_markdown_snapshots(snapshots)
            raise

    def _apply_domain(self, proposal: Mapping[str, Any], operation_id: str) -> dict[str, Any]:
        kind = str(proposal["kind"])
        payload = proposal.get("payload") or {}
        if kind == "entity_create":
            entity = self.store.create_entity(**payload)
            document_sync = sync_story_record(self.notes_root, self.store, "entity", entity)
            return {"entity_ids": [entity["id"]], "document_sync": document_sync}
        if kind == "entity_update":
            values = dict(payload)
            entity_id = values.pop("entity_id")
            expected = values.pop("expected_updated_at", None)
            entity = self.store.update_entity(entity_id, expected_updated_at=expected, **values)
            document_sync = sync_story_record(self.notes_root, self.store, "entity", entity)
            return {"entity_ids": [entity["id"]], "document_sync": document_sync}
        if kind == "relationship_batch":
            ids: list[str] = []
            document_syncs: list[dict[str, Any]] = []
            for item in payload.get("items", []):
                relationship = self.store.create_relationship(**item)
                ids.append(relationship["id"])
                document_syncs.append(
                    sync_story_record(self.notes_root, self.store, "relationship", relationship)
                )
                self.runtime_store.update_operation(
                    operation_id,
                    project_id=self.store.project_id,
                    status="db_applied",
                    progress={"relationship_ids": ids, "document_syncs": document_syncs},
                )
            return {"relationship_ids": ids, "document_syncs": document_syncs}
        if kind == "fact_create":
            fact = self.store.create_fact(**payload)
            document_sync = sync_story_record(self.notes_root, self.store, "fact", fact)
            return {"fact_ids": [fact["id"]], "document_sync": document_sync}
        if kind == "thread_create":
            thread = self.store.create_thread(**payload)
            document_sync = sync_story_record(self.notes_root, self.store, "thread", thread)
            return {"thread_ids": [thread["id"]], "document_sync": document_sync}
        if kind == "chapter_update":
            values = dict(payload)
            chapter_id = values.pop("chapter_id")
            expected_revision = values.pop("expected_revision_id", None)
            expected_updated = values.pop("expected_updated_at", None)
            chapter = self.store.update_chapter(
                chapter_id,
                expected_revision_id=expected_revision,
                expected_updated_at=expected_updated,
                **values,
            )
            return {"chapter_ids": [chapter["id"]], "revision_id": chapter["current_revision_id"]}
        if kind == "entity_merge":
            return {"merged": self._apply_entity_merge(payload, operation_id)}
        if kind == "rule_document_patch":
            path = self._rule_path(payload.get("path"))
            current = get_note_content(str(self.notes_root), path) or ""
            expected = str(proposal.get("before", {}).get("fingerprint") or payload.get("expected_fingerprint") or "")
            if expected and _hash(current) != expected:
                raise CanonProposalError("rule document changed before apply", "stale_result", 409)
            if not save_note(str(self.notes_root), path, str(payload.get("content") or "")):
                raise CanonProposalError("rule document could not be saved", "document_write_failed")
            synced = sync_story_rule_documents(str(self.notes_root), self.store)
            if synced.get("errors"):
                raise CanonProposalError("rule document sync has errors", "document_sync_failed")
            return {"path": path, "document_sync": synced}
        if kind == "canon_reconciliation":
            target_kind = str(payload.get("target_kind") or "").strip()
            target_payload = payload.get("target_payload")
            if target_kind not in SUPPORTED_PROPOSAL_KINDS or target_kind == "canon_reconciliation" or not isinstance(target_payload, Mapping):
                raise CanonProposalError("reconciliation target is invalid", "invalid_payload")
            return self._apply_domain(
                {"kind": target_kind, "payload": dict(target_payload)},
                operation_id,
            )
        raise CanonProposalError("unsupported proposal kind", "unsupported_proposal_kind")

    @staticmethod
    def _operation_json(operation: Mapping[str, Any], name: str) -> dict[str, Any]:
        value = operation.get(name)
        if isinstance(value, Mapping):
            return dict(value)
        raw = operation.get(f"{name}_json")
        if not isinstance(raw, (str, bytes, bytearray)):
            return {}
        try:
            parsed = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}

    @staticmethod
    def _matches_expected(actual: Any, expected: Any) -> bool:
        """Match proposal fields while allowing source metadata to be enriched."""

        if isinstance(expected, Mapping):
            if not isinstance(actual, Mapping):
                return False
            return all(
                key in actual and AgentCanonService._matches_expected(actual[key], value)
                for key, value in expected.items()
            )
        return actual == expected

    def _domain_already_applied(
        self,
        proposal: Mapping[str, Any],
        operation: Mapping[str, Any],
    ) -> bool:
        """Prove that the domain side of an interrupted Saga is already present."""

        kind = str(proposal.get("kind") or "")
        payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
        after = self._operation_json(operation, "after")

        if kind == "canon_reconciliation":
            target_kind = str(payload.get("target_kind") or "")
            target_payload = payload.get("target_payload")
            if not target_kind or not isinstance(target_payload, Mapping):
                return False
            return self._domain_already_applied(
                {"kind": target_kind, "payload": target_payload}, operation
            )

        if kind in {"entity_create", "entity_update"}:
            ids = after.get("entity_ids")
            if not isinstance(ids, list) or len(ids) != 1:
                return False
            entity = self.store.get_entity(str(ids[0]))
            if entity is None:
                return False
            fields = ("kind", "name", "summary", "aliases", "status", "metadata")
            return all(
                key not in payload or self._matches_expected(entity.get(key), payload[key])
                for key in fields
            )

        if kind == "relationship_batch":
            ids = after.get("relationship_ids")
            items = payload.get("items")
            if not isinstance(ids, list) or not isinstance(items, list) or len(ids) != len(items):
                return False
            fields = (
                "source_entity_id",
                "target_entity_id",
                "relation_type",
                "direction",
                "status",
                "visibility",
                "evidence",
                "valid_from",
                "valid_to",
                "source",
                "confidence",
                "revision_id",
                "notes",
            )
            for record_id, item in zip(ids, items, strict=True):
                if not isinstance(item, Mapping):
                    return False
                relationship = self.store.get_relationship(str(record_id))
                if relationship is None:
                    return False
                if any(
                    key in item
                    and item[key] is not None
                    and not self._matches_expected(relationship.get(key), item[key])
                    for key in fields
                ):
                    return False
            return True

        if kind == "fact_create":
            ids = after.get("fact_ids")
            if not isinstance(ids, list) or len(ids) != 1:
                return False
            fact = self.store.get_fact(str(ids[0]))
            if fact is None:
                return False
            fields = (
                "subject_entity_id",
                "predicate",
                "object_entity_id",
                "object_value",
                "status",
                "evidence",
                "valid_from",
                "valid_to",
                "source",
                "confidence",
                "revision_id",
                "notes",
            )
            return all(
                key not in payload
                or payload[key] is None
                or self._matches_expected(fact.get(key), payload[key])
                for key in fields
            )

        if kind == "thread_create":
            ids = after.get("thread_ids")
            if not isinstance(ids, list) or len(ids) != 1:
                return False
            thread = self.store.get_thread(str(ids[0]))
            if thread is None:
                return False
            fields = ("title", "summary", "status", "entity_ids", "chapter_ids", "metadata")
            return all(
                key not in payload or self._matches_expected(thread.get(key), payload[key])
                for key in fields
            )

        if kind == "chapter_update":
            ids = after.get("chapter_ids")
            chapter_id = payload.get("chapter_id")
            if not isinstance(ids, list) or len(ids) != 1 or str(ids[0]) != str(chapter_id):
                return False
            chapter = self.store.get_chapter(str(chapter_id))
            if chapter is None:
                return False
            if after.get("revision_id") and chapter.get("current_revision_id") != after["revision_id"]:
                return False
            expected_fields = (
                "title",
                "status",
                "pov_entity_id",
                "participant_entity_ids",
                "contract",
                "content_hash",
                "content_length",
            )
            return all(
                key not in payload or self._matches_expected(chapter.get(key), payload[key])
                for key in expected_fields
            )

        if kind == "rule_document_patch":
            path = self._rule_path(payload.get("path"))
            if str(after.get("path") or path) != path:
                return False
            current = get_note_content(str(self.notes_root), path)
            return current is not None and current == str(payload.get("content") or "")

        if kind == "entity_merge":
            source_id = str(payload.get("source_entity_id") or "")
            target_id = str(payload.get("target_entity_id") or "")
            source = self.store.get_entity(source_id)
            target = self.store.get_entity(target_id)
            if source is None or target is None:
                return False
            if bool(payload.get("archive_source", True)) and source.get("status") != "archived":
                return False
            expected_aliases = {
                str(value).casefold()
                for value in [source.get("name"), *(source.get("aliases") or [])]
                if str(value or "").strip()
                and str(value).casefold() != str(target.get("name") or "").casefold()
            }
            actual_aliases = {str(value).casefold() for value in target.get("aliases") or []}
            if not expected_aliases.issubset(actual_aliases):
                return False
            if any(
                source_id in {item.get("source_entity_id"), item.get("target_entity_id")}
                for item in self.store.list_relationships()
            ):
                return False
            if any(
                item.get("subject_entity_id") == source_id or item.get("object_entity_id") == source_id
                for item in self.store.list_facts()
            ):
                return False
            if any(source_id in (item.get("entity_ids") or []) for item in self.store.list_threads()):
                return False
            if any(
                item.get("pov_entity_id") == source_id
                or source_id in (item.get("participant_entity_ids") or [])
                for item in self.store.list_chapters()
            ):
                return False
            return True

        return False

    def _repair_author_documents(
        self,
        proposal: Mapping[str, Any],
        operation: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Repair only the generated blocks belonging to an already-applied operation."""

        kind = str(proposal.get("kind") or "")
        payload = proposal.get("payload") if isinstance(proposal.get("payload"), Mapping) else {}
        after = self._operation_json(operation, "after")

        if kind == "canon_reconciliation":
            target_kind = str(payload.get("target_kind") or "")
            target_payload = payload.get("target_payload")
            if not isinstance(target_payload, Mapping):
                raise CanonProposalError("reconciliation target is invalid", "invalid_payload")
            return self._repair_author_documents(
                {"kind": target_kind, "payload": target_payload}, operation
            )

        if kind in {"entity_create", "entity_update"}:
            entity = self.store.get_entity(str((after.get("entity_ids") or [""])[0]))
            if entity is None:
                raise CanonProposalError("entity is missing during reconciliation", "outcome_unknown", 409)
            return {"entity": sync_story_record(self.notes_root, self.store, "entity", entity)}

        if kind == "relationship_batch":
            results = []
            for record_id in after.get("relationship_ids") or []:
                relationship = self.store.get_relationship(str(record_id))
                if relationship is None:
                    raise CanonProposalError("relationship is missing during reconciliation", "outcome_unknown", 409)
                results.append(sync_story_record(self.notes_root, self.store, "relationship", relationship))
            return {"relationships": results}

        if kind == "fact_create":
            fact = self.store.get_fact(str((after.get("fact_ids") or [""])[0]))
            if fact is None:
                raise CanonProposalError("fact is missing during reconciliation", "outcome_unknown", 409)
            return {"fact": sync_story_record(self.notes_root, self.store, "fact", fact)}

        if kind == "thread_create":
            thread = self.store.get_thread(str((after.get("thread_ids") or [""])[0]))
            if thread is None:
                raise CanonProposalError("thread is missing during reconciliation", "outcome_unknown", 409)
            return {"thread": sync_story_record(self.notes_root, self.store, "thread", thread)}

        if kind == "rule_document_patch":
            synced = sync_story_rule_documents(str(self.notes_root), self.store)
            if synced.get("errors"):
                raise CanonProposalError("rule document sync has errors", "document_sync_failed")
            return {"rule_documents": synced}

        if kind == "entity_merge":
            payload = dict(payload)
            source = self.store.get_entity(str(payload.get("source_entity_id") or ""))
            target = self.store.get_entity(str(payload.get("target_entity_id") or ""))
            if source is None or target is None:
                raise CanonProposalError("merge entities are missing during reconciliation", "outcome_unknown", 409)
            sync_story_record(self.notes_root, self.store, "entity", target)
            sync_story_record(self.notes_root, self.store, "entity", source)
            markdown = self._replace_markdown_entity_references(
                source_id=str(payload["source_entity_id"]),
                target_id=str(payload["target_entity_id"]),
                source_name=str(source.get("name") or ""),
                target_name=str(target.get("name") or ""),
            )
            return {"merge_documents": markdown}

        # Chapters do not have a generated author-rule block.
        return {}

    def _finish_reconciled_operation(
        self,
        proposal: Mapping[str, Any],
        operation: Mapping[str, Any],
        *,
        actor: str,
    ) -> dict[str, Any]:
        after = self._operation_json(operation, "after")
        progress = self._operation_json(operation, "progress")
        try:
            documents = self._repair_author_documents(proposal, operation)
            progress = {
                **progress,
                "documents_reconciled": True,
                "document_result": _bounded(documents),
            }
            operation = self.runtime_store.update_operation(
                str(operation["id"]),
                project_id=self.store.project_id,
                status="document_applied",
                progress=progress,
                after=after,
            )
            commit = self.store.create_commit(
                message=str(proposal.get("commit_message") or f"Apply {proposal['kind']}"),
                author=str(actor or proposal.get("actor") or "author"),
            )
            operation = self.runtime_store.update_operation(
                str(operation["id"]),
                project_id=self.store.project_id,
                status="committed",
                progress={**progress, "completed": True, "reconciled": True},
                after={**after, "commit_id": commit["id"]},
            )
            accepted = self.store.set_proposal_status(str(proposal["id"]), "accepted")
            return {
                "proposal": accepted,
                "operation": operation,
                "commit": commit,
                "replayed": False,
                "reconciled": True,
            }
        except Exception as exc:  # noqa: BLE001 - preserve unknown cross-medium outcomes
            with suppress(Exception):
                self.runtime_store.update_operation(
                    str(operation["id"]),
                    project_id=self.store.project_id,
                    status="outcome_unknown",
                    progress=progress,
                    after=after,
                    error={"code": "outcome_unknown", "message": str(exc)[:1_000]},
                )
            if isinstance(exc, CanonProposalError):
                raise
            raise CanonProposalError(
                "proposal reconciliation outcome is unknown; retry reconciliation after inspection",
                "outcome_unknown",
                409,
            ) from exc

    def apply(self, proposal_id: str, *, idempotency_key: str, actor: str = "author") -> dict[str, Any]:
        proposal = self._proposal(proposal_id)
        if proposal["status"] == "accepted":
            operation = self.runtime_store.get_operation(str(proposal.get("operation_id") or ""), project_id=self.store.project_id) if proposal.get("operation_id") else None
            return {"proposal": proposal, "operation": operation or {}, "replayed": True}
        if proposal["status"] != "pending":
            raise CanonProposalError("proposal is no longer pending", "proposal_stale", 409)
        if not str(idempotency_key or "").strip():
            raise CanonProposalError("idempotency_key is required", "invalid_payload")
        linked_operation = None
        if proposal.get("operation_id"):
            linked_operation = self.runtime_store.get_operation(
                str(proposal["operation_id"]), project_id=self.store.project_id
            )
            if linked_operation is not None:
                if linked_operation.get("status") == "committed":
                    accepted = self.store.set_proposal_status(proposal_id, "accepted")
                    return {"proposal": accepted, "operation": linked_operation, "replayed": True}
                if linked_operation.get("status") in {"db_applied", "document_applied", "outcome_unknown"}:
                    raise CanonProposalError(
                        "operation outcome is unknown; reconciliation is required",
                        "outcome_unknown",
                        409,
                    )
                if str(linked_operation.get("idempotency_key") or "") != str(idempotency_key):
                    raise CanonProposalError(
                        "proposal is already bound to another apply operation",
                        "idempotency_conflict",
                        409,
                    )
        if proposal.get("source_fingerprint") and proposal["source_fingerprint"] != self._current_fingerprint():
            self.store.set_proposal_status(proposal_id, "stale")
            raise CanonProposalError("proposal source changed", "stale_result", 409)
        args_hash = str(proposal.get("payload_hash") or _hash(proposal.get("payload") or {}))
        operation = self.runtime_store.create_operation(
            project_id=self.store.project_id,
            kind=str(proposal["kind"]),
            args_hash=args_hash,
            idempotency_key=str(idempotency_key),
            proposal_id=proposal_id,
            before=proposal.get("before") or {},
        )
        self._set_operation_id(proposal_id, operation["id"])
        if operation.get("status") in {"db_applied", "document_applied"}:
            raise CanonProposalError("operation outcome requires reconciliation", "outcome_unknown", 409)
        if operation.get("status") == "committed":
            return {"proposal": proposal, "operation": operation, "replayed": True}
        applied_after: dict[str, Any] | None = None
        try:
            after = self._apply_domain(proposal, operation["id"])
            applied_after = dict(after)
            self.runtime_store.update_operation(operation["id"], project_id=self.store.project_id, status="db_applied", progress=after, after=after)
            commit = self.store.create_commit(message=str(proposal.get("commit_message") or f"Apply {proposal['kind']}"), author=str(actor or proposal.get("actor") or "author"))
            operation = self.runtime_store.update_operation(
                operation["id"],
                project_id=self.store.project_id,
                status="committed",
                progress={"completed": True},
                after={**after, "commit_id": commit["id"]},
            )
            proposal = self.store.set_proposal_status(proposal_id, "accepted")
            return {"proposal": proposal, "operation": operation, "commit": commit, "replayed": False}
        except CanonProposalError as exc:
            if exc.code == "stale_result":
                with suppress(Exception):
                    self.store.set_proposal_status(proposal_id, "stale")
            with suppress(Exception):
                self.runtime_store.update_operation(operation["id"], project_id=self.store.project_id, status="failed", error={"code": "canon_proposal_error", "message": "proposal apply failed"})
            raise
        except Exception as exc:  # noqa: BLE001 - journal unknown cross-medium outcomes
            with suppress(Exception):
                self.runtime_store.update_operation(
                    operation["id"],
                    project_id=self.store.project_id,
                    status="outcome_unknown",
                    after=applied_after,
                    error={"code": "outcome_unknown", "message": str(exc)[:1_000]},
                )
            raise CanonProposalError("proposal apply outcome is unknown; reconcile is required", "outcome_unknown", 409) from exc

    def reconcile(self, proposal_id: str, *, actor: str = "author") -> dict[str, Any]:
        proposal = self._proposal(proposal_id)
        operation_id = str(proposal.get("operation_id") or "")
        if not operation_id:
            raise CanonProposalError("proposal has no operation", "operation_not_found", 404)
        operation = self.runtime_store.get_operation(operation_id, project_id=self.store.project_id)
        if operation is None:
            raise CanonProposalError("operation not found", "operation_not_found", 404)
        if operation["status"] == "committed":
            if proposal.get("status") == "pending":
                proposal = self.store.set_proposal_status(proposal_id, "accepted")
            return {"proposal": proposal, "operation": operation, "replayed": True}
        if operation["status"] not in {"db_applied", "document_applied", "outcome_unknown", "planned", "failed"}:
            raise CanonProposalError("operation cannot be reconciled", "operation_conflict", 409)
        if proposal.get("status") == "accepted":
            raise CanonProposalError("proposal and operation statuses conflict", "operation_conflict", 409)

        # A durable journal may say that a cross-medium write is unknown.  Do
        # not blindly replay it: first prove the domain write is present, then
        # only finish the missing document/commit tail.
        if operation["status"] in {"db_applied", "document_applied", "outcome_unknown"}:
            if self._domain_already_applied(proposal, operation):
                return self._finish_reconciled_operation(proposal, operation, actor=actor)
            raise CanonProposalError(
                "operation outcome is unknown; inspect and create an explicit reconciliation proposal",
                "outcome_unknown",
                409,
            )

        # Planned/failed operations are safe to retry only when the domain
        # phase never recorded an applied result.  The original idempotency key
        # keeps this retry tied to the same journal row.
        operation = self.runtime_store.update_operation(
            operation_id,
            project_id=self.store.project_id,
            status="planned",
            progress={**self._operation_json(operation, "progress"), "reconcile": True},
        )
        return self.apply(proposal_id, idempotency_key=str(operation["idempotency_key"]), actor=actor)

    def reject(self, proposal_id: str, *, author_message: str = "") -> dict[str, Any]:
        proposal = self._proposal(proposal_id)
        if proposal["status"] != "pending":
            raise CanonProposalError("proposal is no longer pending", "proposal_stale", 409)
        result = self.store.set_proposal_status(proposal_id, "rejected")
        result["author_message"] = str(author_message or "")[:2_000]
        return result


    def _narrative(self) -> Any:
        from .story_narrative import NarrativeStore

        return NarrativeStore(self.store, notes_root=self.notes_root)

    def candidate_preview(self, tool_name: str, candidate_id: str) -> dict[str, Any]:
        narrative = self._narrative()
        try:
            if tool_name == "apply_setting_candidate":
                candidate = narrative.get_setting_candidate(candidate_id)
            else:
                candidate = narrative.get_candidate(candidate_id)
        except StoryStateError as exc:
            raise CanonProposalError(str(exc), "candidate_not_found", 404) from exc
        if candidate.get("status") != "staged":
            raise CanonProposalError("candidate is no longer staged", "candidate_stale", 409)
        return {
            "candidate": _bounded(candidate),
            "action": tool_name,
            "project_id": self.store.project_id,
        }

    def apply_candidate(
        self,
        *,
        tool_name: str,
        candidate_id: str,
        actor: str = "author",
        expected_revision_id: str | None = None,
    ) -> dict[str, Any]:
        narrative = self._narrative()
        try:
            if tool_name == "apply_setting_candidate":
                return narrative.apply_setting_candidate(candidate_id, author=actor)
            from .story_documents import ChapterDocumentAdapter

            result = narrative.apply_draft(
                candidate_id,
                adapter=ChapterDocumentAdapter(self.notes_root, self.store),
                author=actor,
                expected_revision_id=expected_revision_id,
            )
            if tool_name == "promote_draft_to_chapter":
                result["promoted"] = True
            # Draft application uses the existing adapter but has no legacy
            # Story Commit of its own; the runtime boundary supplies it here.
            result["commit"] = self.store.create_commit(
                message="确认 AI 草稿" if tool_name == "apply_draft" else "确认 AI 草稿转章节",
                author=actor,
            )
            return result
        except StoryStateError as exc:
            code = getattr(exc, "code", None) or ("stale_result" if "stale" in str(exc).lower() else "candidate_apply_failed")
            raise CanonProposalError(str(exc), code, 409 if code == "stale_result" else 400) from exc


def register_canon_proposal_tool(agent: Any, *, service: Any, runtime_store: AgentRuntimeStore) -> None:
    """Register explicit preview/apply tools with server-bound approvals."""

    def components(ctx: RunContext[Any]) -> tuple[Any, AgentPolicyError, StoryStateStore, AgentCanonService]:
        deps = getattr(ctx, "deps", None)
        policy = getattr(deps, "policy", None)
        project_store = getattr(service, "project_store", None)
        if project_store is None or policy is None:
            raise CanonProposalError("story project is not available", "project_not_open")
        return deps, policy, project_store, AgentCanonService(
            store=project_store,
            runtime_store=runtime_store,
            notes_root=getattr(service, "notes_root", project_store.vault_root),
        )

    def args_without_none(**values: Any) -> dict[str, Any]:
        return {key: value for key, value in values.items() if value is not None}

    def preview_call(ctx: RunContext[Any], tool_name: str, kind: str, payload: Mapping[str, Any], commit_message: str = "") -> dict[str, Any]:
        _deps, policy, _store, canon = components(ctx)
        arguments = dict(payload)
        if commit_message:
            arguments["commit_message"] = commit_message
        policy.before_tool(tool_name, arguments)
        idempotency_key = policy.derive_idempotency_key(
            tool_name=tool_name,
            tool_call_id=str(ctx.tool_call_id or tool_name),
            arguments=arguments,
        )
        result = canon.preview(
            kind=kind,
            payload=payload,
            idempotency_key=idempotency_key,
            commit_message=commit_message,
            actor="author",
        )
        policy.after_tool(tool_name, arguments, result)
        return result

    def approved_call(ctx: RunContext[Any], tool_name: str, arguments: Mapping[str, Any]) -> tuple[Any, Any, AgentCanonService]:
        _deps, policy, _store, canon = components(ctx)
        normalized = {key: value for key, value in dict(arguments).items() if value is not None}
        policy.before_tool(tool_name, normalized)
        if not bool(getattr(ctx, "tool_call_approved", False)):
            raise CanonProposalError("tool call requires author approval", "approval_required", 409)
        approval = runtime_store.find_approval_for_tool(
            project_id=policy.project_id,
            run_id=policy.run_id,
            tool_call_id=str(ctx.tool_call_id or ""),
            tool_name=tool_name,
        )
        if not approval or approval.get("status") != "approved":
            raise CanonProposalError("server approval binding is missing or unresolved", "approval_conflict", 409)
        if str(approval.get("args_hash") or "") != normalized_arguments_hash(normalized):
            raise CanonProposalError("approved tool arguments changed", "approval_conflict", 409)
        return approval, policy, canon

    @agent.tool(sequential=True)
    def preview_entity_merge(
        ctx: RunContext[Any], source_entity_id: str, target_entity_id: str, archive_source: bool = True
    ) -> dict[str, Any]:
        payload = {"source_entity_id": source_entity_id, "target_entity_id": target_entity_id, "archive_source": archive_source}
        return preview_call(ctx, "preview_entity_merge", "entity_merge", payload)

    @agent.tool(sequential=True)
    def preview_relationship_batch(ctx: RunContext[Any], items: list[dict[str, Any]]) -> dict[str, Any]:
        return preview_call(ctx, "preview_relationship_batch", "relationship_batch", {"items": items})

    @agent.tool(sequential=True)
    def preview_chapter_update(
        ctx: RunContext[Any],
        chapter_id: str,
        pov_entity_id: str | None = None,
        participant_entity_ids: list[str] | None = None,
        contract: dict[str, Any] | None = None,
        status: str | None = None,
        title: str | None = None,
        content_hash: str | None = None,
        content_length: int | None = None,
    ) -> dict[str, Any]:
        payload = args_without_none(
            chapter_id=chapter_id,
            pov_entity_id=pov_entity_id,
            participant_entity_ids=participant_entity_ids,
            contract=contract,
            status=status,
            title=title,
            content_hash=content_hash,
            content_length=content_length,
        )
        return preview_call(ctx, "preview_chapter_update", "chapter_update", payload)

    @agent.tool(sequential=True)
    def preview_rule_document_patch(
        ctx: RunContext[Any], path: str, content: str, expected_fingerprint: str | None = None
    ) -> dict[str, Any]:
        payload = args_without_none(path=path, content=content, expected_fingerprint=expected_fingerprint)
        return preview_call(ctx, "preview_rule_document_patch", "rule_document_patch", payload)

    @agent.tool(sequential=True)
    def preview_canon_reconciliation(
        ctx: RunContext[Any], proposal_id: str, resolution: dict[str, Any]
    ) -> dict[str, Any]:
        payload = {"proposal_id": proposal_id, "resolution": resolution}
        return preview_call(ctx, "preview_canon_reconciliation", "canon_reconciliation", payload)

    @agent.tool(sequential=True, requires_approval=True)
    def apply_canon_proposal(ctx: RunContext[Any], proposal_id: str) -> dict[str, Any]:
        arguments = {"proposal_id": proposal_id}
        approval, policy, canon = approved_call(ctx, "apply_canon_proposal", arguments)
        result = canon.apply(
            proposal_id,
            idempotency_key=policy.derive_idempotency_key(
                tool_name="apply_canon_proposal",
                tool_call_id=str(ctx.tool_call_id or ""),
                arguments=arguments,
            ),
            actor="author",
        )
        policy.after_tool("apply_canon_proposal", arguments, result)
        return {**result, "approval_id": approval.get("id")}

    def apply_candidate_call(ctx: RunContext[Any], tool_name: str, candidate_id: str, expected_revision_id: str | None = None) -> dict[str, Any]:
        arguments = args_without_none(candidate_id=candidate_id, expected_revision_id=expected_revision_id)
        approval, policy, canon = approved_call(ctx, tool_name, arguments)
        operation_key = policy.derive_idempotency_key(
            tool_name=tool_name,
            tool_call_id=str(ctx.tool_call_id or ""),
            arguments=arguments,
        )
        preview = canon.candidate_preview(tool_name, candidate_id)
        operation = runtime_store.create_operation(
            project_id=policy.project_id,
            run_id=policy.run_id,
            approval_id=str(approval.get("id") or ""),
            tool_call_id=str(ctx.tool_call_id or ""),
            kind=tool_name,
            args_hash=normalized_arguments_hash(arguments),
            idempotency_key=operation_key,
            before=preview,
        )
        if operation.get("status") == "committed":
            return {"operation": operation, "replayed": True, "approval_id": approval.get("id")}
        if operation.get("status") in {"db_applied", "document_applied", "outcome_unknown"}:
            raise CanonProposalError(
                "candidate operation outcome is unknown; reconciliation is required",
                "outcome_unknown",
                409,
            )
        try:
            result = canon.apply_candidate(
                tool_name=tool_name,
                candidate_id=candidate_id,
                actor="author",
                expected_revision_id=expected_revision_id,
            )
            operation = runtime_store.update_operation(
                operation["id"],
                project_id=policy.project_id,
                status="committed",
                progress={"completed": True},
                after=_bounded(result),
            )
        except Exception as exc:  # noqa: BLE001 - a cross-store candidate apply is explicitly journaled
            runtime_store.update_operation(
                operation["id"],
                project_id=policy.project_id,
                status="outcome_unknown",
                error={"code": "outcome_unknown", "message": str(exc)[:1_000]},
            )
            raise
        policy.after_tool(tool_name, arguments, result)
        return {**result, "operation": operation, "approval_id": approval.get("id")}

    @agent.tool(sequential=True, requires_approval=True)
    def apply_setting_candidate(ctx: RunContext[Any], candidate_id: str) -> dict[str, Any]:
        return apply_candidate_call(ctx, "apply_setting_candidate", candidate_id)

    @agent.tool(sequential=True, requires_approval=True)
    def apply_draft(ctx: RunContext[Any], candidate_id: str, expected_revision_id: str | None = None) -> dict[str, Any]:
        return apply_candidate_call(ctx, "apply_draft", candidate_id, expected_revision_id)

    @agent.tool(sequential=True, requires_approval=True)
    def promote_draft_to_chapter(ctx: RunContext[Any], candidate_id: str) -> dict[str, Any]:
        return apply_candidate_call(ctx, "promote_draft_to_chapter", candidate_id)


register_canon_tools = register_canon_proposal_tool


__all__ = [
    "AgentCanonService",
    "CanonProposalError",
    "SUPPORTED_PROPOSAL_KINDS",
    "register_canon_tools",
    "register_canon_proposal_tool",
]
