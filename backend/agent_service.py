"""Conversation control plane for the PydanticAI-backed StoryIDE agent."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import os
import sqlite3
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Sequence

from pydantic_ai import CancellationToken
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError, RunCancelled, UnexpectedModelBehavior, UserError
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelResponse
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved, ToolDenied

from .agent_harness import (
    AgentHarness,
    HarnessEvent,
    ModelFactory,
    context_budget_details,
    context_input_char_budget,
)
from .agent_authorization import decide_tool_authorization, normalize_authorization_mode
from .agent_memory import AgentMemoryStore
from .agent_store import AgentConflict, AgentExpired, AgentStore
from .agent_tools import (
    AgentLoopCircuitOpen,
    AgentPlanBudgetExceeded,
    AgentPlanPhaseViolation,
    AgentToolContext,
    AgentToolRegistry,
    ToolLoopGuard,
    _read_utf8_file,
    _workspace_path,
    build_story_tool_registry,
)
from .agent_contracts import public_operation
from .ai import (
    ProviderError,
    ProviderUnavailable,
    ProviderTimeout,
    get_model_settings_snapshot,
    normalize_reasoning_effort,
)
from .agent_limits import bounded_value, serialized_size
from pydantic_ai.exceptions import UsageLimitExceeded
from .story_state import StoryStateError, StoryStateStore
from .story_documents import ChapterDocumentAdapter


logger = logging.getLogger("storyide.agent")

StoreProvider = Callable[[str], StoryStateStore]
NotesRootProvider = Callable[[str], str | Path]
WorkspaceRootProvider = Callable[[str], str | Path]

MAX_SESSION_HISTORY_MESSAGES = 80
MAX_SESSION_HISTORY_CHARS = 120_000
MAX_AGENT_PROMPT_CHARS = 20_000
MAX_AGENT_CONTEXT_CHARS = 32_000
MAX_EVENT_PAYLOAD_CHARS = 12_000
MAX_ASSISTANT_OUTPUT_CHARS = 80_000

# Today the model's deliverable is its answer, so that is the kind it gets. The
# workflow kinds (`outline`, `draft`, `audit`) belong to the plans that actually produce
# those shapes (T16/T17) — inventing them here would let the UI label an ordinary
# answer as something it is not.
ARTIFACT_KIND_ANSWER = "assistant_answer"


ARTIFACT_KIND_CONTINUATION = "chapter_continuation"
ARTIFACT_KIND_PASSAGE = "passage_rewrite"
ARTIFACT_KIND_REPORT = "continuity_report"

#: The three novel tasks this version delivers (main plan §「本版交付三类真实任务」).
#: A workflow is the author saying what the text is *for*, and it decides three things at
#: once: the artifact's kind, what it is bound to, and therefore where an apply may write.
ARTIFACT_WORKFLOWS: dict[str, str] = {
    "continue_chapter": ARTIFACT_KIND_CONTINUATION,
    "rewrite_selection": ARTIFACT_KIND_PASSAGE,
    "continuity_check": ARTIFACT_KIND_REPORT,
}


def _artifact_spec(
    turn: Mapping[str, Any] | None,
    *,
    kind: str | None = None,
    target: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Bind a staged artifact to the version of the workspace it was written against.

    The binding is read off the turn the author actually sent — a quoted selection carries
    the document and the fingerprint they were looking at, a continuation resolves to the
    chapter's own file — so the apply step has a precondition to check instead of a guess
    to re-derive. A continuity report gets **no** binding: it is something to read and to
    turn into a follow-up rewrite, not text to pour into a file.
    """
    context = (turn or {}).get("context")
    context = context if isinstance(context, Mapping) else {}
    selection = context.get("selection")
    workflow = str(context.get("workflow") or "").strip()
    chapter_id = str((turn or {}).get("chapter_id") or "").strip()
    spec: dict[str, Any] = {"kind": kind or ARTIFACT_WORKFLOWS.get(workflow, ARTIFACT_KIND_ANSWER)}

    if spec["kind"] == ARTIFACT_KIND_REPORT:
        manifest: dict[str, Any] = {"source": "report"}
        if chapter_id:
            manifest["chapter_id"] = chapter_id
        spec["source_manifest"] = manifest
        return spec

    if spec["kind"] == ARTIFACT_KIND_PASSAGE and not isinstance(selection, Mapping):
        # 没有引用就没有可替换的区间。这份成果不绑任何目标，落点也认不出来：让它
        # 「可应用」会变成把整篇覆盖当成一次局部重写。
        spec["source_manifest"] = {"source": "unquoted_rewrite"}
        return spec

    if isinstance(selection, Mapping):
        document_id = str(selection.get("document_id") or "").strip()
        fingerprint = str(selection.get("fingerprint") or "").strip()
        if document_id:
            spec["target_document_id"] = document_id
        if fingerprint:
            spec["base_fingerprint"] = fingerprint
        if chapter_id:
            spec["target_chapter_id"] = chapter_id
        spec["source_manifest"] = {
            "source": "selection",
            "path": str(selection.get("path") or "")[:512],
            "start": selection.get("start"),
            "end": selection.get("end"),
        }
        return spec

    if target:
        spec.update({key: value for key, value in target.items() if value})
    if chapter_id:
        spec.setdefault("target_chapter_id", chapter_id)
    spec["source_manifest"] = {"source": "chapter" if chapter_id else "conversation"}
    return spec


def _write_placement(manifest: Any) -> tuple[str, int | None, int | None]:
    """Where an artifact's text belongs in its target, read off its own provenance.

    The three novel workflows write three different shapes, and the difference has to be
    durable before anyone clicks 应用: a quoted passage replaces the range it was taken
    from, a continuation is added after what is already there, and an answer written
    against a whole document replaces it. Anything that cannot be placed is refused —
    guessing a location is how a rewrite silently becomes a truncation.
    """
    source = str(manifest.get("source") or "") if isinstance(manifest, Mapping) else ""
    if source == "selection":
        start = manifest.get("start")
        end = manifest.get("end")
        if isinstance(start, int) and isinstance(end, int) and start >= 0 and end >= start:
            return "splice", start, end
        return "unknown", None, None
    if source == "chapter":
        return "append", None, None
    if source in ("", "document", "conversation"):
        # No provenance at all is the pre-workflow shape: an answer the author bound to a
        # document themselves, which they are asking to become that document.
        return "replace", None, None
    # Anything else (a continuity report, a source this build does not know) has no
    # defensible location, and guessing one is how a rewrite becomes an append.
    return "unknown", None, None


@dataclass(frozen=True)
class Submission:
    session: dict[str, Any]
    turn: dict[str, Any]
    created: bool


class AgentService:
    """Durable session API plus in-process stream fan-out."""

    def __init__(
        self,
        store_provider: StoreProvider,
        notes_root_provider: NotesRootProvider,
        *,
        workspace_root_provider: WorkspaceRootProvider | None = None,
        model_factory: ModelFactory | None = None,
        registry_factory: Callable[[], AgentToolRegistry] = build_story_tool_registry,
        heartbeat_interval: float = 15.0,
        document_service_factory: Callable[[str, Any, Any], Any] | None = None,
    ) -> None:
        self.store_provider = store_provider
        self.notes_root_provider = notes_root_provider
        self.workspace_root_provider = workspace_root_provider or notes_root_provider
        self.model_factory = model_factory
        self.registry_factory = registry_factory
        # Apply reuses the conditional-write service rather than writing files itself:
        # `document_operations` is the one idempotency boundary in this repo, and a
        # second write path would be a second journal nobody reconciles.
        self.document_service_factory = document_service_factory
        self.heartbeat_interval = max(0.01, float(heartbeat_interval))
        self._stores: dict[str, AgentStore] = {}
        self._recovered_projects: set[str] = set()
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._tokens: dict[str, CancellationToken] = {}
        self._conditions: dict[tuple[str, str], asyncio.Condition] = {}
        self._subscribers: dict[tuple[str, str], set[asyncio.Queue[dict[str, Any]]]] = {}
        self.worker_id = f"agent_worker_{uuid.uuid4().hex}"

    def _store(self, project_id: str) -> AgentStore:
        if project_id not in self._stores:
            store = AgentStore(self.store_provider(project_id))
            self._stores[project_id] = store
        store = self._stores[project_id]
        if project_id not in self._recovered_projects:
            self._recovered_projects.add(project_id)
            for turn in store.recover_incomplete_turns():
                self._append(
                    project_id,
                    turn["session_id"],
                    turn_id=turn["id"],
                    run_id=f"agent_run_recovery_{uuid.uuid4().hex}",
                    attempt_id=f"agent_attempt_recovery_{uuid.uuid4().hex}",
                    event_type="run_unknown",
                    status="outcome_unknown",
                    payload={"code": "service_restarted", "retryable": True},
                )
        for expired in store.expire_due_interactions():
            event = expired.get("event")
            if isinstance(event, Mapping):
                self._publish(project_id, str((expired.get("turn") or {}).get("session_id") or ""), event)
        return store

    def _condition(self, project_id: str, session_id: str) -> asyncio.Condition:
        key = (project_id, session_id)
        condition = self._conditions.get(key)
        if condition is None:
            condition = asyncio.Condition()
            self._conditions[key] = condition
        return condition

    def create_session(
        self,
        project_id: str,
        *,
        chapter_id: str | None = None,
        context: Mapping[str, Any] | None = None,
        title: str = "",
        authorization_mode: str = "ask",
    ) -> dict[str, Any]:
        normalized_context = self._validate_context(context)
        session = self._store(project_id).create_session(
            chapter_id=chapter_id,
            context=normalized_context,
            title=title,
            authorization_mode=normalize_authorization_mode(authorization_mode),
        )
        return self._store(project_id).public_session(session) or {}

    def update_authorization_mode(self, project_id: str, session_id: str, mode: str) -> dict[str, Any]:
        store = self._store(project_id)
        session = store.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        return store.public_session(
            store.update_session_authorization_mode(session_id, normalize_authorization_mode(mode))
        ) or {}

    def list_sessions(
        self,
        project_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        search: str | None = None,
        archive: str = "active",
    ) -> dict[str, Any]:
        return self._store(project_id).list_sessions(
            limit=limit, cursor=cursor, search=search, archive=archive
        )

    def update_session(
        self,
        project_id: str,
        session_id: str,
        *,
        title: str | None = None,
        archived: bool | None = None,
        expected_updated_at: str | None,
    ) -> dict[str, Any]:
        return self._store(project_id).update_session_metadata(
            session_id,
            title=title,
            archived=archived,
            expected_updated_at=str(expected_updated_at or ""),
        )

    def timeline(self, project_id: str, session_id: str, *, after: int = 0, limit: int = 200) -> dict[str, Any]:
        self._schedule_queued_attempts(project_id, session_id=session_id)
        return self._store(project_id).get_timeline(session_id, after=after, limit=limit)

    def list_operations(self, project_id: str, session_id: str, turn_id: str) -> list[dict[str, Any]]:
        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn.get("session_id") != session_id:
            raise KeyError("agent turn not found")
        return [public_operation(operation) for operation in store.list_operations(turn_id)]

    # ── 成果（artifact）：T15 的查询与修订 ──────────────────────────────────

    def _require_session(self, project_id: str, session_id: str) -> Any:
        store = self._store(project_id)
        if store.get_session(session_id) is None:
            raise KeyError("agent session not found")
        return store

    def list_artifacts(
        self,
        project_id: str,
        session_id: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
        kind: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        return self._require_session(project_id, session_id).list_artifacts(
            session_id, limit=limit, cursor=cursor, kind=kind, status=status
        )

    def get_artifact(self, project_id: str, session_id: str, artifact_id: str) -> dict[str, Any] | None:
        store = self._require_session(project_id, session_id)
        # One read for "this session has no such artifact" and "no session has it":
        # the caller may not learn that the id exists somewhere else.
        return store.get_artifact(artifact_id, session_id=session_id)

    def _documents(self, project_id: str) -> Any:
        if self.document_service_factory is not None:
            return self.document_service_factory(project_id, self.store_provider(project_id), self.notes_root_provider(project_id))
        from .document_service import DocumentService

        return DocumentService(
            store=self.store_provider(project_id),
            notes_root=self.notes_root_provider(project_id),
        )

    def preview_artifact_apply(
        self,
        project_id: str,
        session_id: str,
        artifact_id: str,
        *,
        artifact_version: int,
        target_version: str | None = None,
    ) -> dict[str, Any]:
        """The text an apply *would* produce, computed by the code that will write it.

        Reviewing a rewrite means seeing the result inside the target: a spliced passage
        and an appended continuation both leave the rest of the chapter alone, so diffing
        the artifact text against the file would show the author something that is never
        going to be written. A second, client-side implementation of the placement rules is
        how a review and a write start to disagree, so there is exactly one of them here.
        """
        plan = self._plan_artifact_write(
            project_id,
            session_id,
            artifact_id,
            artifact_version=artifact_version,
            target_version=target_version,
        )
        plan = self._plan_artifact_write(
            project_id,
            session_id,
            artifact_id,
            artifact_version=artifact_version,
            target_version=target_version,
        )
        if plan["status"] != "ready":
            return {key: value for key, value in plan.items()}
        return {
            "status": "ready",
            "placement": plan["placement"],
            "written_text": plan["written_text"],
            "target_version": plan["expected"],
            "artifact": plan["artifact"],
        }

    def _plan_artifact_write(
        self,
        project_id: str,
        session_id: str,
        artifact_id: str,
        *,
        artifact_version: int,
        target_version: str | None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Everything an apply can settle without touching the disk."""
        store = self._require_session(project_id, session_id)
        row = store.get_artifact(artifact_id, session_id=session_id)
        if row is None:
            raise KeyError("artifact not found")

        if row["status"] == "applied":
            # The same operation id means a retry of an apply that already landed:
            # answer `applied` again, honestly marked as a replay, and write nothing. A
            # preview never sends an id, so it can only ever report the row's state.
            replayed = request_id is not None and row["applied_operation_id"] == request_id
            return {
                "status": "applied" if replayed else "already_applied",
                "replayed": replayed,
                "operation_id": row["applied_operation_id"],
                "artifact": row,
                **({} if replayed else {"detail": "这份成果已经应用过了；如需再写一次，请先精修出新的版本。"}),
            }
        if row["status"] != "staged":
            return {"status": "not_staged", "artifact": row, "detail": f"成果当前是 {row['status']}"}
        if int(artifact_version) != int(row["artifact_version"]):
            # 精修之后旧版本作废：作者审阅的已经不是这一份文本。
            return {
                "status": "stale_version",
                "artifact": row,
                "detail": f"成果已修订到第 {row['artifact_version']} 版",
            }
        if row["incomplete"]:
            return {"status": "incomplete", "artifact": row, "detail": "未完成的流式内容不能应用"}
        if not row["target_document_id"]:
            return {
                "status": "awaiting_target",
                "artifact": row,
                "detail": "这份成果还没有绑定目标文档；请先修订并选定要写入的文档",
            }
        body = str(row["content"])
        if hashlib.sha256(body.encode("utf-8")).hexdigest() != row["content_sha256"]:
            return {
                "status": "integrity",
                "artifact": {key: value for key, value in row.items() if key != "content"},
                "detail": "成果正文与记录的指纹不符，拒绝写入",
            }
        expected = target_version or row["base_fingerprint"]
        if not expected:
            return {
                "status": "stale",
                "artifact": row,
                "detail": "不知道目标的当前版本，先读一次目标文档再应用",
            }

        documents = self._documents(project_id)
        current_text = documents.read_text(row["target_document_id"])
        if current_text is None:
            return {"status": "target_missing", "artifact": row, "detail": "读不到目标文档，未写入"}
        placement, start, end = _write_placement(row.get("source_manifest"))
        if placement == "unknown":
            return {
                "status": "bad_placement",
                "artifact": row,
                "detail": "成果没有可用的引用区间，无法确定写回哪里；请重新引用选段再出一版",
            }
        if placement == "splice":
            # 偏移是「作者看到的那一版」上的坐标：只有文件仍是那一版时才允许照坐标下刀。
            if not row["base_fingerprint"] or hashlib.sha256(current_text.encode("utf-8")).hexdigest() != row[
                "base_fingerprint"
            ]:
                return {
                    "status": "stale",
                    "artifact": row,
                    "detail": "目标已经不是引用时的那一版，请重新引用选段后再应用",
                }
            if end > len(current_text):
                return {
                    "status": "bad_placement",
                    "artifact": row,
                    "detail": "成果引用的区间已经不在目标文档里，请重新引用选段再出一版",
                }
            written_text = current_text[:start] + body + current_text[end:]
        elif placement == "append":
            head = current_text.rstrip("\n")
            written_text = f"{head}\n\n{body}" if head.strip() else body
        else:
            written_text = body
        return {
            "status": "ready",
            "artifact": row,
            "placement": placement,
            "written_text": written_text,
            "expected": expected,
        }

    def _chapter_target(self, project_id: str, turn: Mapping[str, Any] | None) -> dict[str, Any]:
        """Resolve a turn's chapter to the file that holds its body.

        A continuation has to be bound to something appliable to be worth reviewing, and
        `chapters.note_path` is the only record of where that body lives. The version comes
        from the file itself, so apply still checks the author's own precondition rather
        than a fingerprint the model could have made up.
        """
        chapter_id = str((turn or {}).get("chapter_id") or "").strip()
        if not chapter_id:
            return {}
        binding: dict[str, Any] = {"target_chapter_id": chapter_id}
        chapter = self.store_provider(project_id).get_chapter(chapter_id)
        if chapter is None:
            return binding
        documents = self._documents(project_id)
        resolved = documents.resolve_path(str(chapter.get("note_path") or ""))
        if resolved is None:
            return binding
        binding["target_document_id"] = resolved.get("document_id")
        binding["base_fingerprint"] = documents.current_fingerprint(str(resolved.get("document_id") or ""))
        return binding

    def apply_artifact(
        self,
        project_id: str,
        session_id: str,
        artifact_id: str,
        *,
        artifact_version: int,
        request_id: str,
        target_version: str | None = None,
    ) -> dict[str, Any]:
        """Write the reviewed bytes to the target this artifact is bound to (C-AR-11).

        The caller sends no content: the text comes from the durable artifact, so the
        model never re-transmits an answer and cannot smuggle a different one past the
        review. Everything the answer can be — applied, refused, or unverifiable — is
        reported as one of the controlled statuses, and only `applied` moves the row.
        """
        plan = self._plan_artifact_write(
            project_id,
            session_id,
            artifact_id,
            artifact_version=artifact_version,
            target_version=target_version,
            request_id=request_id,
        )
        if plan["status"] != "ready":
            return {key: value for key, value in plan.items() if key not in {"written_text", "expected", "placement"}}

        documents = self._documents(project_id)
        written_text = str(plan["written_text"])
        expected = str(plan["expected"])
        artifact = plan["artifact"]
        try:
            result = documents.save(
                artifact["target_document_id"],
                written_text,
                expected_fingerprint=expected,
                operation_id=request_id,
                # The chapter chain is the write service's to keep; the author of the
                # revision is the one piece of provenance only the caller knows.
                author="agent",
            )
        except StoryStateError as exc:
            message = str(exc)
            if "outcome unknown" in message:
                # A previous attempt with this id never finished: asking again would
                # be a guess, so the artifact stays staged and the caller reconciles.
                return {"status": "outcome_unknown", "artifact": artifact, "detail": message}
            if "fingerprint conflict" in message or "revision conflict" in message:
                return {"status": "stale", "artifact": artifact, "detail": "目标文档已被改过"}
            return {"status": "target_missing", "artifact": artifact, "detail": message}

        applied = self._require_session(project_id, session_id).mark_artifact_applied(
            artifact_id,
            operation_id=request_id,
            expected_artifact_version=artifact["artifact_version"],
            result=result,
        )
        for persisted_event in applied.get("events") or []:
            self._publish(project_id, session_id, persisted_event)
        return {
            "status": "applied",
            "placement": plan["placement"],
            "replayed": bool(result.get("replayed")),
            "operation_id": request_id,
            "path": result.get("path"),
            "document_id": result.get("document_id"),
            "content_fingerprint": result.get("content_fingerprint"),
            "chapter_revision_id": result.get("chapter_revision_id"),
            "artifact": {key: value for key, value in applied.items() if key != "events"},
        }

    def revise_artifact(
        self,
        project_id: str,
        session_id: str,
        artifact_id: str,
        *,
        expected_artifact_version: int,
        patch: Mapping[str, Any],
    ) -> dict[str, Any]:
        store = self._require_session(project_id, session_id)
        existing = store.get_artifact(artifact_id, session_id=session_id)
        if existing is None:
            raise KeyError("artifact not found")
        revised = store.revise_artifact(
            artifact_id, expected_artifact_version=expected_artifact_version, patch=patch
        )
        for persisted_event in revised.get("events") or []:
            # The revision wrote its durable event inside the same transaction; this
            # only wakes the open streams, so a published frame can never precede the row.
            self._publish(project_id, session_id, persisted_event)
        return revised

    async def reconcile_operation(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        operation_id: str,
        *,
        decision: str,
    ) -> dict[str, Any]:
        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn.get("session_id") != session_id:
            raise KeyError("agent turn not found")
        operation = store.get_operation(operation_id)
        if operation is None or operation.get("turn_id") != turn_id:
            raise KeyError("agent operation not found")
        if operation.get("status") == "reconciled":
            return {
                "operation": public_operation(operation),
                "turn": store.public_turn(store.get_turn(turn_id) or turn),
            }
        if operation.get("tool_name") not in {"write_file", "apply_patch", "write_chapter"}:
            raise AgentConflict("this operation type cannot be reconciled automatically")
        preview = operation.get("preview") if isinstance(operation.get("preview"), Mapping) else {}
        target = str(preview.get("target") or "").strip()
        if not target:
            raise AgentConflict("operation preview has no safe file target")
        context = AgentToolContext(
            project_id=project_id,
            session_id=session_id,
            turn_id=turn_id,
            run_id="reconcile",
            attempt_id=str(operation.get("attempt_id") or ""),
            store=store.story_store,
            notes_root=Path(self.notes_root_provider(project_id)).resolve(),
            workspace_root=Path(self.workspace_root_provider(project_id)).resolve(),
        )
        path, _display = _workspace_path(context, target)
        current_hash: str | None = None
        if path.exists():
            if not path.is_file():
                raise AgentConflict("operation target is not a text file")
            current_hash = hashlib.sha256(_read_utf8_file(path).encode("utf-8")).hexdigest()
        current_revision_id: str | None = None
        reconcile_result: Mapping[str, Any] | None = None
        if operation.get("tool_name") == "write_chapter":
            chapter_id = str(preview.get("chapter_id") or "").strip()
            if not chapter_id:
                raise AgentConflict("write_chapter operation has no chapter target")
            chapter = ChapterDocumentAdapter(context.notes_root, store.story_store).get(
                chapter_id,
                include_content=True,
            )
            if chapter is None:
                raise AgentConflict("chapter target no longer exists")
            current_revision_id = str(chapter.get("current_revision_id") or "")
            if decision == "applied":
                marker = f"[agent-operation:{operation_id}]"
                existing_commit = None
                for summary in store.story_store.list_commits(limit=200):
                    if marker in str(summary.get("message") or ""):
                        existing_commit = summary
                        break
                    full = store.story_store.get_commit(str(summary.get("id") or ""))
                    snapshot = full.get("snapshot") if isinstance(full, Mapping) else None
                    chapters = snapshot.get("chapters") if isinstance(snapshot, Mapping) else []
                    if any(
                        isinstance(item, Mapping)
                        and str(item.get("id") or "") == chapter_id
                        and str(item.get("current_revision_id") or "") == current_revision_id
                        for item in chapters or []
                    ):
                        existing_commit = summary
                        break
                commit = existing_commit or store.story_store.create_commit(
                    message=f"恢复 Agent write_chapter [{marker}]",
                    author="author via Agent",
                )
                reconcile_result = {
                    "status": "committed",
                    "chapter": chapter,
                    "commit": commit,
                    "recovered": True,
                }
            else:
                reconcile_result = {
                    "status": "not_applied",
                    "chapter_id": chapter_id,
                    "current_revision_id": current_revision_id,
                }
        reconciled = store.reconcile_operation(
            operation_id,
            decision=decision,
            current_hash=current_hash,
            current_revision_id=current_revision_id,
            result=reconcile_result,
        )
        if reconciled.get("event"):
            self._publish(project_id, session_id, reconciled["event"])
        await self._notify_session(project_id, session_id)
        return {
            "operation": public_operation(reconciled),
            "turn": store.public_turn(store.get_turn(turn_id) or turn),
        }

    def _schedule_queued_attempts(self, project_id: str, *, session_id: str | None = None) -> None:
        """Wake durable queued work when a live event loop is available.

        SQLite is the source of truth.  The in-process task map is only a
        de-duplication optimization, so a fresh service instance can discover
        work on its first timeline read without relying on the old process's
        asyncio condition.
        """

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        store = self._store(project_id)
        for attempt in store.list_queued_attempts(session_id=session_id):
            turn_id = str(attempt.get("turn_id") or "")
            if not turn_id:
                continue
            existing_task = self._tasks.get(turn_id)
            if existing_task is not None and not existing_task.done():
                continue
            turn = store.get_turn(turn_id)
            if turn is None:
                continue
            self._schedule_turn(
                project_id,
                str(attempt.get("session_id") or session_id or ""),
                turn,
                attempt_id=str(attempt["id"]),
                run_id=str(attempt.get("run_id") or ""),
            )

    def _append(
        self,
        project_id: str,
        session_id: str,
        *,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        event_type: str,
        status: str,
        payload: Mapping[str, Any] | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
    ) -> dict[str, Any]:
        event = self._store(project_id).append_event(
            session_id,
            turn_id=turn_id,
            run_id=run_id,
            attempt_id=attempt_id,
            event_type=event_type,
            status=status,
            payload=payload,
            worker_id=worker_id,
            lease_token=lease_token,
        )
        self._publish(project_id, session_id, event)
        return event

    def _publish(self, project_id: str, session_id: str, event: dict[str, Any]) -> None:
        from .agent_contracts import public_event

        event = public_event(event) or event
        for queue in tuple(self._subscribers.get((project_id, session_id), ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # Durable replay remains authoritative; a slow client can
                # reconnect with its last sequence instead of blocking a run.
                continue

    def _schedule_turn(
        self,
        project_id: str,
        session_id: str,
        turn: Mapping[str, Any],
        *,
        attempt_id: str | None = None,
        run_id: str | None = None,
        deferred_tool_results: DeferredToolResults | None = None,
    ) -> None:
        turn_id = str(turn["id"])
        existing_task = self._tasks.get(turn_id)
        if existing_task is not None and not existing_task.done():
            return
        token = CancellationToken()
        self._tokens[turn_id] = token
        task = asyncio.create_task(
            self._run_turn(
                project_id,
                session_id,
                turn_id,
                attempt_id=attempt_id or str(turn.get("current_attempt_id") or ""),
                run_id=run_id or "",
                token=token,
                provider=str(turn.get("provider") or ""),
                model=str(turn.get("model") or ""),
                reasoning_effort=str(turn.get("reasoning_effort") or "none"),
                deferred_tool_results=deferred_tool_results,
            )
        )
        self._tasks[turn_id] = task

        def forget(completed: asyncio.Task[Any]) -> None:
            if self._tasks.get(turn_id) is completed:
                self._tasks.pop(turn_id, None)
            if self._tokens.get(turn_id) is token:
                self._tokens.pop(turn_id, None)

        task.add_done_callback(forget)

    def _provider_snapshot(self, project_id: str) -> dict[str, Any]:
        """Read one server-owned provider/model/reasoning snapshot.

        The values are persisted as non-secret run metadata so a queued turn
        does not change meaning merely because the author edits settings while
        it waits.  The key itself is resolved only inside the model factory.
        """

        settings = get_model_settings_snapshot(self._store(project_id).story_store)
        provider = str(settings.get("provider") or "offline").strip().lower()
        model = str(settings.get("model") or "").strip()
        requested_reasoning_effort = str(
            settings.get("reasoning_effort")
            or os.getenv("STORYIDE_AGENT_REASONING_EFFORT", "none")
        ).strip().lower()
        reasoning_effort, reasoning_effort_fallback = normalize_reasoning_effort(
            provider,
            model,
            requested_reasoning_effort,
        )
        # A test-injected factory may use an offline/fake fixture, but the
        # authority still comes from the server settings, never HTTP input.
        return {
            "provider": provider,
            "base_url": str(settings.get("base_url") or "").strip(),
            "model": model,
            "reasoning_effort": reasoning_effort,
            "requested_reasoning_effort": requested_reasoning_effort,
            "reasoning_effort_fallback": reasoning_effort_fallback,
            "timeout_seconds": float(settings.get("timeout_seconds") or 30.0),
            "context_window": int(settings.get("context_window") or 0) or None,
            "max_output_tokens": int(settings.get("max_output_tokens") or 0) or None,
            "context_window_source": str(settings.get("context_window_source") or "unknown"),
            "secret_source": str(settings.get("secret_storage") or "none"),
            "settings_updated_at": str(settings.get("settings_updated_at") or ""),
            "secret_version": int(settings.get("secret_version") or 0),
        }

    async def submit_message(
        self,
        project_id: str,
        session_id: str,
        *,
        request_id: str,
        content: str,
        chapter_id: str | None = None,
        context: Mapping[str, Any] | None = None,
        provider: str = "",
        model: str = "",
        reasoning_effort: str = "none",
    ) -> Submission:
        prompt = str(content or "").strip()
        if not prompt:
            raise ValueError("content is required")
        if len(prompt) > MAX_AGENT_PROMPT_CHARS:
            raise ValueError(f"content exceeds {MAX_AGENT_PROMPT_CHARS} characters")
        workflow = str((context or {}).get("workflow") or "").strip()
        # A name this build does not know must not quietly become "just answer": the
        # author picked a task, and the artifact's shape depends on which one.
        if workflow and workflow not in ARTIFACT_WORKFLOWS:
            raise ValueError(f"unknown agent workflow: {workflow}")
        request_id = str(request_id or "").strip()
        if not request_id:
            raise ValueError("request_id is required")
        store = self._store(project_id)
        session = store.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        existing = store.find_turn_by_request(session_id, request_id)
        if existing is not None:
            if str(existing.get("prompt") or "") != prompt:
                raise AgentConflict("request_id was already used with different content")
            if existing.get("status") == "queued" and existing.get("current_attempt_id"):
                self._schedule_turn(project_id, session_id, existing, attempt_id=str(existing["current_attempt_id"]))
            return Submission(
                session=store.public_session(session) or {},
                turn=store.public_turn(existing) or {},
                created=False,
            )
        del provider, model, reasoning_effort
        provider_snapshot = self._provider_snapshot(project_id)
        authorization_mode = normalize_authorization_mode(session.get("authorization_mode"))
        provider_snapshot["authorization_mode"] = authorization_mode
        if not str(session.get("title") or "").strip():
            session = store.update_session_title(session_id, prompt[:160])
        try:
            turn = store.create_turn(
                session_id,
                request_id=request_id,
                prompt=prompt,
                chapter_id=chapter_id,
                context=self._validate_context(context),
                provider=str(provider_snapshot["provider"]),
                model=str(provider_snapshot["model"]),
                reasoning_effort=str(provider_snapshot["reasoning_effort"]),
                config=provider_snapshot,
            )
        except sqlite3.IntegrityError:
            # Two service processes can pass the read-before-insert check at
            # the same time.  The unique request key is authoritative; turn
            # the loser into the same idempotent response instead of a 500.
            existing = store.find_turn_by_request(session_id, request_id)
            if existing is None:
                raise
            if str(existing.get("prompt") or "") != prompt:
                raise AgentConflict("request_id was already used with different content")
            if existing.get("status") == "queued" and existing.get("current_attempt_id"):
                self._schedule_turn(project_id, session_id, existing, attempt_id=str(existing["current_attempt_id"]))
            return Submission(
                session=store.public_session(session) or {},
                turn=store.public_turn(existing) or {},
                created=False,
            )
        attempt_id = str(turn.get("current_attempt_id") or "")
        attempt = store.get_attempt(attempt_id) if attempt_id else None
        run_id = str((attempt or {}).get("run_id") or f"agent_run_{uuid.uuid4().hex}")
        self._append(
            project_id,
            session_id,
            turn_id=turn["id"],
            run_id=run_id,
            attempt_id=attempt_id,
            event_type="run_queued",
            status="queued",
            payload={"request_id": request_id},
        )
        self._schedule_turn(project_id, session_id, turn, attempt_id=attempt_id, run_id=run_id)
        return Submission(
            session=store.public_session(session) or {},
            turn=store.public_turn(turn) or {},
            created=True,
        )

    async def start(self, project_ids: Iterable[str] | None = None) -> None:
        """Claim queued attempts left by an earlier service process."""

        projects = list(project_ids) if project_ids is not None else list(self._stores)
        for project_id in projects:
            self._store(str(project_id))
            self._schedule_queued_attempts(str(project_id))

    async def _wait_for_turn_order(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        token: CancellationToken,
    ) -> bool:
        condition = self._condition(project_id, session_id)
        async with condition:
            while True:
                if token.cancelled:
                    return False
                turns = self._store(project_id).list_turns(session_id)
                index = next((i for i, item in enumerate(turns) if item["id"] == turn_id), None)
                if index is None:
                    return False
                prior_active = any(
                    item["status"] in {"queued", "running", "waiting_user"}
                    for item in turns[:index]
                )
                if not prior_active:
                    return True
                try:
                    await asyncio.wait_for(condition.wait(), timeout=0.25)
                except asyncio.TimeoutError:
                    # A different service process may have finalized the
                    # preceding turn without being able to notify this
                    # process's condition.
                    continue

    async def _notify_session(self, project_id: str, session_id: str) -> None:
        condition = self._condition(project_id, session_id)
        async with condition:
            condition.notify_all()

    async def _record_harness_event(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        run_id: str,
        attempt_id: str,
        event: HarnessEvent,
        assistant_text: list[str],
        deferred_events: list[HarnessEvent] | None = None,
        assistant_delta_buffer: list[str] | None = None,
        worker_id: str | None = None,
        lease_token: str | None = None,
    ) -> None:
        payload = dict(event.payload)
        if event.type == "assistant_message_delta":
            delta = str(payload.get("text_delta") or "")
            assistant_text.append(delta)
            if len("".join(assistant_text)) > MAX_ASSISTANT_OUTPUT_CHARS:
                raise ValueError("assistant output exceeds the Agent response limit")
            if assistant_delta_buffer is not None:
                assistant_delta_buffer.append(delta)
                if sum(len(item) for item in assistant_delta_buffer) < 1_024:
                    return
                delta = "".join(assistant_delta_buffer)
                assistant_delta_buffer.clear()
            payload = {"text_delta": delta}
            self._store(project_id).update_turn(
                turn_id,
                assistant_text="".join(assistant_text),
                attempt_id=attempt_id,
                worker_id=worker_id,
                lease_token=lease_token,
            )
        elif event.type == "assistant_message_completed":
            text = str(payload.get("text") or "")
            if len(text) > MAX_ASSISTANT_OUTPUT_CHARS:
                raise ValueError("assistant output exceeds the Agent response limit")
            assistant_text[:] = [text]
            if assistant_delta_buffer:
                self._append(
                    project_id,
                    session_id,
                    turn_id=turn_id,
                    run_id=run_id,
                    attempt_id=attempt_id,
                    event_type="assistant_message_delta",
                    status="running",
                    payload={"text_delta": "".join(assistant_delta_buffer)},
                    worker_id=worker_id,
                    lease_token=lease_token,
                )
                assistant_delta_buffer.clear()
            # The final assistant event is emitted by finalize_success inside
            # the same SQLite transaction as the succeeded turn/history fact.
            return
        elif event.type in {"approval_required", "user_question_required"}:
            # The durable interaction and its public request event are
            # committed together below, so a crash cannot leave an approval
            # event without a recoverable waiting state.
            if deferred_events is not None:
                deferred_events.append(event)
            return
        payload = bounded_value(payload, MAX_EVENT_PAYLOAD_CHARS)
        self._append(
            project_id,
            session_id,
            turn_id=turn_id,
            run_id=run_id,
            attempt_id=attempt_id,
            event_type=event.type,
            status=event.status,
            payload=payload,
            worker_id=worker_id,
            lease_token=lease_token,
        )

    @staticmethod
    def _history_json(history: list[Any]) -> list[Any]:
        return json.loads(ModelMessagesTypeAdapter.dump_json(history).decode("utf-8"))

    @staticmethod
    def _validate_context(context: Mapping[str, Any] | None) -> dict[str, Any]:
        value = dict(context or {})
        try:
            serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise ValueError("agent context must be JSON serializable") from exc
        if len(serialized) > MAX_AGENT_CONTEXT_CHARS:
            raise ValueError(f"agent context exceeds {MAX_AGENT_CONTEXT_CHARS} characters")
        return value

    @classmethod
    def _bounded_history(
        cls,
        history: Sequence[Any],
        *,
        max_chars: int | None = None,
    ) -> list[Any]:
        """Keep complete recent model messages within the session budget."""

        raw = cls._history_json(list(history))
        history_char_limit = max(1, int(max_chars or MAX_SESSION_HISTORY_CHARS))
        while raw and (
            len(raw) > MAX_SESSION_HISTORY_MESSAGES
            or len(json.dumps(raw, ensure_ascii=False, separators=(",", ":"))) > history_char_limit
        ):
            # A PydanticAI conversation round may contain several response /
            # tool-return messages.  A new user-prompt part is the only safe
            # cut point; trimming at every ``kind=request`` would leave a
            # tool-return request whose matching call was discarded.
            group_starts = []
            for index, item in enumerate(raw):
                if not isinstance(item, Mapping) or item.get("kind") != "request":
                    continue
                parts = item.get("parts") if isinstance(item.get("parts"), list) else []
                if any(isinstance(part, Mapping) and part.get("part_kind") == "user-prompt" for part in parts):
                    group_starts.append(index)
            if not group_starts:
                raw.clear()
                continue
            if group_starts[0] > 0:
                del raw[: group_starts[0]]
                continue
            if len(group_starts) > 1:
                del raw[: group_starts[1]]
            else:
                # One oversized group cannot be made valid by dropping a
                # message from its middle; discard the whole group instead.
                raw.clear()
        return list(ModelMessagesTypeAdapter.validate_python(raw))

    def _pending_from_deferred(
        self,
        deferred: DeferredToolRequests,
        *,
        registry: AgentToolRegistry,
        context: AgentToolContext,
    ) -> dict[str, Any] | None:
        items: list[dict[str, Any]] = []
        for call in deferred.approvals:
            items.append(
                {
                    "kind": "approval",
                    "tool_name": call.tool_name,
                    "tool_call_id": call.tool_call_id,
                    "args": call.args,
                    "preview": self._tool_preview(registry, context, call.tool_name, call.args, call.tool_call_id),
                }
            )
        for call in deferred.calls:
            items.append(
                {
                    "kind": "question",
                    "tool_name": call.tool_name,
                    "tool_call_id": call.tool_call_id,
                    "args": call.args,
                    "metadata": deferred.metadata.get(call.tool_call_id, {}),
                }
            )
        if not items:
            return None
        kinds = {str(item["kind"]) for item in items}
        return {"kind": next(iter(kinds)) if len(kinds) == 1 else "mixed", "items": items}

    @staticmethod
    def _deferred_results_from_attempt(
        attempt: Mapping[str, Any] | None,
        interactions: Sequence[Mapping[str, Any]],
    ) -> DeferredToolResults | None:
        if not attempt:
            return None
        decisions = dict(attempt.get("deferred_results") or {})
        if not decisions:
            decisions = {
                str(item.get("tool_call_id")): dict(item.get("decision") or {})
                for item in interactions
                if item.get("status") == "resolved"
            }
        if not decisions:
            return None
        approvals: dict[str, Any] = {}
        calls: dict[str, Any] = {}
        for item in interactions:
            call_id = str(item.get("tool_call_id") or "")
            decision = decisions.get(call_id) or {}
            kind = str(item.get("kind") or "")
            if kind == "approval":
                approvals[call_id] = (
                    ToolApproved()
                    if bool(decision.get("approved"))
                    else ToolDenied(str(decision.get("reason") or "作者拒绝了这项操作。"))
                )
            elif kind == "question":
                calls[call_id] = str(decision.get("answer") or "")
        if not approvals and not calls:
            return None
        # PydanticAI's DeferredToolResults fields are mappings and its resume
        # path iterates both of them.  Passing ``None`` works poorly after a
        # restart (the provider loop raises while calling ``.items``), so keep
        # the empty side as an explicit empty mapping.
        return DeferredToolResults(approvals=approvals, calls=calls)

    @staticmethod
    def _history_supports_deferred_results(
        history: Sequence[Any],
        deferred_tool_results: DeferredToolResults,
    ) -> bool:
        """Check that the persisted history contains the response being resumed."""

        call_ids = {
            str(tool_call_id)
            for tool_call_id in (
                *deferred_tool_results.calls.keys(),
                *deferred_tool_results.approvals.keys(),
            )
            if str(tool_call_id).strip()
        }
        if not call_ids:
            return False
        for message in reversed(history):
            if not isinstance(message, ModelResponse):
                continue
            response_call_ids = {
                str(part.tool_call_id)
                for part in message.tool_calls
                if str(part.tool_call_id or "").strip()
            }
            return call_ids.issubset(response_call_ids)
        return False

    @staticmethod
    def _question_resume_prompt(
        original_prompt: str,
        interactions: Sequence[Mapping[str, Any]],
        decisions: Mapping[str, Any],
    ) -> str | None:
        """Build a fresh continuation when a question checkpoint was lost."""

        question_items = [
            item
            for item in interactions
            if str(item.get("status") or "") == "resolved"
            and str(item.get("kind") or "") == "question"
            and str(item.get("tool_call_id") or "") in decisions
        ]
        if not question_items or len(question_items) != len(decisions):
            return None

        answers: list[str] = []
        for item in question_items:
            call_id = str(item.get("tool_call_id") or "")
            decision = decisions.get(call_id)
            decision = decision if isinstance(decision, Mapping) else {}
            answer = str(decision.get("answer") or "").strip() or "（作者未补充内容）"
            args = item.get("args")
            question = ""
            if isinstance(args, Mapping):
                question = str(args.get("question") or "").strip()
            label = f"问题：{question}\n" if question else ""
            answers.append(f"{label}作者回答：{answer}")

        prompt = (
            "继续执行原任务。上一轮 Agent 提问的暂停点没有被 provider 完整保存，"
            "因此这次使用作者答案恢复，而不是重新提交同一个提问工具。\n"
            "请把下面的作者回答视为本轮已经确认的输入：\n"
            + "\n\n".join(answers)
            + "\n\n原任务："
            + str(original_prompt or "").strip()
            + "\n请直接从当前故事上下文继续执行，不要再次询问同一个问题。"
        )
        return prompt[:MAX_AGENT_PROMPT_CHARS]

    @staticmethod
    def _tool_preview(
        registry: AgentToolRegistry,
        context: AgentToolContext,
        tool_name: str,
        args: Mapping[str, Any] | str | None,
        tool_call_id: str,
    ) -> dict[str, Any]:
        operation_id = f"{context.session_id}:{context.turn_id}:{tool_call_id}"
        try:
            return registry.preview_call(
                tool_name,
                context,
                args,
                operation_id=operation_id,
            )
        except Exception as exc:
            return {
                "operation_id": operation_id,
                "tool_name": tool_name,
                "risk": "high",
                "valid": False,
                "summary": "审批预览无法生成，执行前需要重新检查参数。",
                "error": str(exc) or "preview failed",
            }

    async def _run_turn(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        *,
        attempt_id: str,
        run_id: str,
        token: CancellationToken,
        provider: str,
        model: str,
        reasoning_effort: str,
        deferred_tool_results: DeferredToolResults | None = None,
    ) -> None:
        if not await self._wait_for_turn_order(project_id, session_id, turn_id, token):
            store = self._store(project_id)
            try:
                outcome = store.finalize_terminal(
                    attempt_id=attempt_id,
                    status="canceled",
                    error_code="canceled",
                    error_message="已取消",
                    event_type="run_canceled",
                    payload={"message": "已取消"},
                    run_id=run_id or None,
                )
                self._publish(project_id, session_id, outcome["event"])
            except (AgentConflict, KeyError):
                pass
            if store.get_turn(turn_id):
                await self._notify_session(project_id, session_id)
            return

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None:
            return
        claimed = None
        while not token.cancelled:
            claimed = store.claim_attempt(attempt_id, worker_id=self.worker_id)
            if claimed is not None:
                break
            current_attempt = store.get_attempt(attempt_id)
            if current_attempt is None or str(current_attempt.get("status")) != "queued":
                # Another process may have won the durable claim, or an
                # author may have canceled the attempt.  Do not spin forever
                # on a row that this task can no longer own.
                return
            await asyncio.sleep(min(0.25, max(0.02, self.heartbeat_interval)))
        if claimed is None:
            return
        run_id = str(claimed.get("run_id") or run_id or f"agent_run_{uuid.uuid4().hex}")
        attempt_count = int(claimed.get("attempt_no") or turn.get("attempt_count") or 1)
        lease_token = str(claimed.get("lease_token") or "")
        resume_prompt: str | None = None

        def prepare_claimed_run() -> tuple[
            dict[str, Any],
            dict[str, Any],
            list[Any],
            AgentToolContext,
            AgentToolRegistry,
            AgentHarness,
        ]:
            nonlocal deferred_tool_results, resume_prompt
            self._append(
                project_id,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="run_started",
                status="running",
                payload={"attempt": attempt_count},
                worker_id=self.worker_id,
                lease_token=lease_token,
            )
            self._append(
                project_id,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type="model_started",
                status="running",
                payload={"attempt": attempt_count},
                worker_id=self.worker_id,
                lease_token=lease_token,
            )
            session = store.get_session(session_id)
            if session is None:
                raise KeyError("agent session not found")
            attempt = store.get_attempt(attempt_id) or claimed
            interactions = store.list_interactions(turn_id)
            resolved_tool_results = deferred_tool_results
            if resolved_tool_results is None:
                resolved_tool_results = self._deferred_results_from_attempt(attempt, interactions)
            deferred_tool_results = resolved_tool_results
            history_payload = (
                attempt.get("base_history")
                if resolved_tool_results is None
                else attempt.get("result_history") or turn.get("message_history") or []
            ) or session.get("message_history") or []
            config = attempt.get("config") or {}
            context_window = int(config.get("context_window") or 0) or None
            max_output_tokens = int(config.get("max_output_tokens") or 0) or None
            context_budget = context_budget_details(
                context_window,
                max_output_tokens=max_output_tokens,
            )
            history = self._bounded_history(
                ModelMessagesTypeAdapter.validate_python(history_payload),
                max_chars=context_input_char_budget(
                    context_window,
                    max_output_tokens=max_output_tokens,
                ),
            )
            if (
                resolved_tool_results is not None
                and not self._history_supports_deferred_results(history, resolved_tool_results)
                and not resolved_tool_results.approvals
            ):
                decisions = dict(attempt.get("deferred_results") or {})
                if not decisions:
                    decisions = {
                        str(item.get("tool_call_id")): dict(item.get("decision") or {})
                        for item in interactions
                        if item.get("status") == "resolved"
                    }
                resume_prompt = self._question_resume_prompt(
                    str(turn.get("prompt") or ""),
                    interactions,
                    decisions,
                )
                if resume_prompt is not None:
                    # A question has no side effect. Re-injecting the author's
                    # answer as a fresh prompt is safe and makes old/provider
                    # checkpoints recoverable without pretending a missing
                    # ModelResponse exists. Approval resumes never enter this
                    # branch and therefore cannot bypass authorization.
                    deferred_tool_results = None
                    history = []
            memory_snapshot: dict[str, Any]
            try:
                agent_memory = AgentMemoryStore(store.story_store)
                memory_sources = sorted(
                    agent_memory.context_sources(
                        str(turn.get("prompt") or ""),
                        limit=8,
                    ),
                    key=lambda source: (int(source.get("priority") or 0), str(source.get("source_id") or "")),
                )
                memory_char_budget = max(
                    2_000,
                    min(
                        12_000,
                        context_input_char_budget(
                            context_window,
                            max_output_tokens=max_output_tokens,
                        )
                        // 4,
                    ),
                )
                memory_blocks = [
                    "\n".join(
                        item
                        for item in (
                            f"[{source.get('type', 'agent_memory')}] {source.get('label', 'Agent memory')}",
                            str(source.get("text") or "").strip(),
                        )
                        if item
                    )
                    for source in memory_sources
                    if str(source.get("text") or "").strip()
                ]
                memory_prompt = "\n\n".join(memory_blocks)[:memory_char_budget]
                memory_snapshot = {
                    "agent_id": agent_memory.agent_id,
                    "agent_memory_revision": int(agent_memory.profile().get("memory_revision") or 0),
                    "agent_memory_status": "available",
                    "agent_memory_prompt": memory_prompt,
                    "agent_memory_source_count": len(memory_sources),
                }
            except Exception as exc:
                # Agent memory is an enhancement around the core story Agent.
                # Keep the failure explicit in the private run snapshot while
                # allowing the turn to continue with canon/context tools.
                logger.warning(
                    "Agent memory unavailable for project=%s exception_type=%s",
                    project_id,
                    type(exc).__name__,
                )
                memory_snapshot = {
                    "agent_memory_status": "unavailable",
                    "agent_memory_prompt": "",
                    "agent_memory_source_count": 0,
                }
            context = AgentToolContext(
                project_id=project_id,
                session_id=session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                store=store.story_store,
                notes_root=Path(self.notes_root_provider(project_id)).resolve(),
                workspace_root=Path(self.workspace_root_provider(project_id)).resolve(),
                context_snapshot={
                    **dict(turn.get("context") or {}),
                    "chapter_id": turn.get("chapter_id") or (turn.get("context") or {}).get("chapter_id"),
                    "context_window": context_window,
                    "context_window_source": str(config.get("context_window_source") or "unknown"),
                    "max_output_tokens": max_output_tokens,
                    "context_char_budget": context_input_char_budget(
                        context_window,
                        max_output_tokens=max_output_tokens,
                    ),
                    **context_budget,
                    **memory_snapshot,
                    "completed_mutations": sum(
                        1
                        for operation in store.list_operations(turn_id)
                        if str(operation.get("status") or "") in {"applied", "reconciled"}
                    ),
                    "resume_recovery_mode": "question_answer" if resume_prompt else "",
                },
                authorization_mode=normalize_authorization_mode(
                    (attempt.get("config") or {}).get("authorization_mode")
                    or session.get("authorization_mode")
                ),
                is_cancelled=lambda: token.cancelled,
                worker_id=self.worker_id,
                lease_token=lease_token,
                lease_is_valid=lambda: store.is_attempt_lease_valid(
                    attempt_id,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                ),
                approved_interactions={
                    str(item.get("tool_call_id")): item
                    for item in interactions
                    if item.get("status") == "resolved"
                    and isinstance(item.get("decision"), Mapping)
                    and bool(item["decision"].get("approved"))
                },
                operation_journal=store,
                loop_guard=ToolLoopGuard(),
            )
            registry = self.registry_factory()
            visible_tool_names = frozenset(
                definition.name
                for definition in registry.definitions()
                if definition.model_visible
                or (
                    definition.name == "run_bash"
                    and decide_tool_authorization(definition, context.authorization_mode).allowed
                    and normalize_authorization_mode(context.authorization_mode) == "full"
                )
            )
            context = replace(
                context,
                available_tool_names=visible_tool_names,
            )
            harness = AgentHarness(registry, model_factory=self.model_factory)
            return session, attempt, history, context, registry, harness

        try:
            session, attempt, history, context, registry, harness = prepare_claimed_run()
        except AgentConflict:
            return
        except Exception as exc:
            code, message = self._safe_failure_with_context(
                exc,
                provider=provider,
                model=model,
            )
            logger.exception(
                "StoryIDE agent preparation failed code=%s exception_type=%s",
                code,
                type(exc).__name__,
            )
            try:
                finalized = store.finalize_terminal(
                    attempt_id=attempt_id,
                    status="failed",
                    error_code=code,
                    error_message=message,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    run_id=run_id,
                    event_type="run_failed",
                    payload={"code": code, "message": message, "retryable": True},
                )
                self._publish(project_id, session_id, finalized["event"])
            except AgentConflict:
                pass
            await self._notify_session(project_id, session_id)
            return

        assistant_text: list[str] = []
        usage: dict[str, Any] = {}
        completion_payload: dict[str, Any] = {}
        deferred_events: list[HarnessEvent] = []
        assistant_delta_buffer: list[str] = []
        heartbeat_task: asyncio.Task[Any] | None = None

        async def on_event(event: HarnessEvent) -> None:
            if event.type == "run_usage":
                usage.update(dict(event.payload))
            if event.type == "assistant_message_completed":
                completion_payload.update(dict(event.payload))
            await self._record_harness_event(
                project_id,
                session_id,
                turn_id,
                run_id,
                attempt_id,
                event,
                assistant_text,
                deferred_events,
                assistant_delta_buffer,
                self.worker_id,
                lease_token,
            )

        try:
            heartbeat_task = asyncio.create_task(
                self._heartbeat_attempt(
                    store,
                    attempt_id,
                    lease_token,
                    token,
                )
            )
            result = await harness.run(
                prompt=(
                    resume_prompt
                    if resume_prompt is not None
                    else (None if deferred_tool_results is not None else turn["prompt"])
                ),
                context=context,
                on_event=on_event,
                planning_prompt=resume_prompt or turn["prompt"],
                message_history=None if resume_prompt is not None else (history or None),
                deferred_tool_results=deferred_tool_results,
                provider=provider,
                model=model,
                reasoning_effort=reasoning_effort,
                settings_snapshot=dict(attempt.get("config") or {}),
                cancellation_token=token,
            )
            result_history = self._bounded_history(result.message_history or history)
            result_history_json = self._history_json(result_history)
            pending = (
                self._pending_from_deferred(result.deferred, registry=registry, context=context)
                if result.deferred
                else None
            )
            if pending is not None:
                persisted = store.persist_deferred_interaction(
                    turn_id=turn_id,
                    attempt_id=attempt_id,
                    pending=pending,
                    result_history=result_history_json,
                    required_events=[
                        {"type": item.type, "payload": item.payload}
                        for item in deferred_events
                    ],
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                )
                for persisted_event in persisted.get("events") or []:
                    self._publish(project_id, session_id, persisted_event)
            else:
                # The harness emits the completed stream text before the
                # service finalizes the durable turn.  Some PydanticAI
                # result variants expose that text only through the stream
                # event, leaving ``result.output`` empty even though the
                # model produced a final answer.  Keep one source of truth
                # for the turn, event, and memory projection.
                final_text = str(
                    result.output
                    or completion_payload.get("text")
                    or "".join(assistant_text)
                    or ""
                )
                if not final_text.strip():
                    # A tool-heavy run can otherwise fall through to a
                    # successful terminal state without any author-facing
                    # answer. Keep that outcome explicit and retryable
                    # instead of rendering a blank completed turn.
                    raise ValueError("assistant output is empty")
                finalized = store.finalize_success(
                    attempt_id=attempt_id,
                    assistant_text=final_text,
                    result_history=result_history_json,
                    usage=usage,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    run_id=run_id,
                    event_payload={"has_answer": bool(final_text)},
                    assistant_event_payload={"text": final_text},
                    # The answer the author reads is the same bytes T16 may apply, so it
                    # is staged in this transaction rather than derived later.
                    artifact=_artifact_spec(turn, target=self._chapter_target(project_id, turn)),
                )
                for staged in (finalized.get("assistant_event"), finalized.get("artifact_event")):
                    if staged:
                        self._publish(project_id, session_id, staged)
                try:
                    AgentMemoryStore(store.story_store).record_turn_summary(
                        prompt=str(turn.get("prompt") or ""),
                        assistant_text=final_text,
                        source_session_id=session_id,
                        source_turn_id=turn_id,
                    )
                except Exception as exc:
                    logger.warning(
                        "Agent turn summary could not be persisted project=%s turn=%s exception_type=%s",
                        project_id,
                        turn_id,
                        type(exc).__name__,
                    )
                # Publish the terminal event after the best-effort memory
                # projection.  Consumers that refresh the project Agent
                # memory on ``run_finished`` then observe the completed turn
                # summary instead of racing the filesystem write.
                self._publish(project_id, session_id, finalized["event"])
        except RunCancelled:
            try:
                finalized = store.finalize_terminal(
                    attempt_id=attempt_id,
                    status="canceled",
                    error_code="canceled",
                    error_message="已取消",
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    run_id=run_id,
                    event_type="run_canceled",
                    payload={"message": "已取消"},
                )
                self._publish(project_id, session_id, finalized["event"])
            except AgentConflict:
                pass
        except Exception as exc:  # provider and model failures are explicit product states
            code, message = self._safe_failure_with_context(
                exc,
                provider=provider,
                model=model,
            )
            if code == "agent_failed":
                try:
                    failed_tool_events = [
                        event
                        for event in store.list_events(session_id, limit=500)
                        if event.get("turn_id") == turn_id
                        and event.get("event_type") == "tool_finished"
                        and event.get("status") == "failed"
                    ]
                except Exception:
                    failed_tool_events = []
                if failed_tool_events:
                    code, message = self._safe_failure_with_tool_event(exc, failed_tool_events[-1])
            partial_text = "".join(assistant_text).strip()
            degraded_codes = {
                "usage_limit_exceeded",
                "agent_loop_circuit_open",
                "agent_plan_budget_exhausted",
                "agent_plan_phase_violation",
            }
            if code in degraded_codes and partial_text:
                message = f"{message} 已保留当前已生成内容，可从当前进度继续。"
                try:
                    store.update_turn(
                        turn_id,
                        assistant_text=partial_text[:MAX_ASSISTANT_OUTPUT_CHARS],
                        attempt_id=attempt_id,
                        worker_id=self.worker_id,
                        lease_token=lease_token,
                    )
                except AgentConflict:
                    partial_text = ""
            logger.exception(
                "StoryIDE agent run failed code=%s exception_type=%s",
                code,
                type(exc).__name__,
            )
            try:
                finalized = store.finalize_terminal(
                    attempt_id=attempt_id,
                    status="failed",
                    error_code=code,
                    error_message=message,
                    worker_id=self.worker_id,
                    lease_token=lease_token,
                    run_id=run_id,
                    event_type="run_failed",
                    payload={
                        "code": code,
                        "message": message,
                        "retryable": code not in {"invalid_model_output"},
                        "partial_text": partial_text[:MAX_ASSISTANT_OUTPUT_CHARS] if partial_text else None,
                        "degraded": code in degraded_codes,
                    },
                    # Only a degraded run that actually kept text stages anything, and it
                    # is marked incomplete: unfinished prose is material to read, not to
                    # write into the author's chapter.
                    incomplete_artifact=(
                        {
                            **_artifact_spec(turn, target=self._chapter_target(project_id, turn)),
                            "content": partial_text[:MAX_ASSISTANT_OUTPUT_CHARS],
                        }
                        if partial_text and code in degraded_codes
                        else None
                    ),
                )
                self._publish(project_id, session_id, finalized["event"])
                if finalized.get("artifact_event"):
                    self._publish(project_id, session_id, finalized["artifact_event"])
            except AgentConflict:
                pass
        finally:
            if heartbeat_task is not None:
                heartbeat_task.cancel()
                await asyncio.gather(heartbeat_task, return_exceptions=True)
            await self._notify_session(project_id, session_id)

    async def _heartbeat_attempt(
        self,
        store: AgentStore,
        attempt_id: str,
        lease_token: str,
        token: CancellationToken,
    ) -> None:
        """Keep a running attempt lease alive while the model is streaming."""

        interval = min(2.0, max(0.1, self.heartbeat_interval))
        while True:
            await asyncio.sleep(interval)
            if store.is_cancel_requested(
                attempt_id,
                worker_id=self.worker_id,
                lease_token=lease_token,
            ):
                token.cancel()
                return
            if not store.heartbeat_attempt(
                attempt_id,
                worker_id=self.worker_id,
                lease_token=lease_token,
                lease_seconds=max(1.0, interval * 4),
            ):
                return

    @staticmethod
    def _safe_failure(exc: Exception) -> tuple[str, str]:
        if isinstance(exc, AgentLoopCircuitOpen):
            return exc.code, exc.message
        if isinstance(exc, (AgentPlanBudgetExceeded, AgentPlanPhaseViolation)):
            return exc.code, exc.message
        if isinstance(exc, UsageLimitExceeded):
            return "usage_limit_exceeded", "Agent 达到本次运行上限，请缩小任务后重试。"
        if isinstance(exc, ModelHTTPError):
            body = exc.body
            body_text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, sort_keys=True)
            body_lower = body_text.lower()
            if "creditserror" in body_lower or "insufficient balance" in body_lower or "insufficient credits" in body_lower:
                return "provider_credits_exhausted", "模型服务已识别当前 Key，但账户额度不足，请补充额度或更换 provider。"
            if exc.status_code == 429:
                return "provider_rate_limited", "模型服务请求过于频繁，请稍后重试。"
            if exc.status_code in {401, 403}:
                return (
                    "provider_auth_failed",
                    f"模型服务认证失败（HTTP {exc.status_code}），请检查当前 provider 的 API key、接口地址和请求头。",
                )
            if exc.status_code == 404:
                return (
                    "provider_model_or_endpoint_not_found",
                    "模型或 provider 接口不存在（HTTP 404），请检查模型名称和接口地址。",
                )
            if exc.status_code == 400:
                return (
                    "provider_bad_request",
                    "provider 拒绝了请求（HTTP 400），请检查模型、推理设置和请求格式。",
                )
            return "provider_failed", "模型服务返回错误，请稍后重试。"
        if isinstance(exc, ModelAPIError):
            return "provider_unavailable", "模型服务连接失败，请检查 provider 配置。"
        if isinstance(exc, UnexpectedModelBehavior):
            return "invalid_model_output", "模型返回格式无效，未生成可确认的回答。"
        if isinstance(exc, UserError):
            text = str(exc).lower()
            if "tool call results" in text or "message history" in text or "unprocessed tool calls" in text:
                return "agent_resume_invalid", "Agent 恢复上下文无效，当前任务未执行，请重新开始。"
            return "agent_runtime_error", "Agent 运行时契约无效，当前任务未执行，请重试。"
        if isinstance(exc, ProviderTimeout):
            return "provider_timeout", "模型服务超时，请稍后重试。"
        if isinstance(exc, ProviderUnavailable):
            return "provider_unavailable", str(exc) or "模型服务不可用。"
        if isinstance(exc, ProviderError):
            return exc.code, str(exc) or "模型服务失败。"
        if "approval_stale" in str(exc).lower() or "reapproval" in str(exc).lower() or "approved preview is stale" in str(exc).lower():
            return "approval_stale", "审批预览已过期，目标内容发生变化，请重新审批。"
        if isinstance(exc, ValueError) and "output" in str(exc).lower():
            return "invalid_model_output", "模型返回格式无效，未生成可确认的回答。"
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return "provider_unavailable", "模型服务连接失败，请检查模型配置。"
        return "agent_failed", "Agent 运行失败，未生成可确认的回答。"

    @staticmethod
    def _safe_failure_with_context(
        exc: Exception,
        *,
        provider: str = "",
        model: str = "",
    ) -> tuple[str, str]:
        """Add bounded provider diagnostics without echoing provider payloads.

        Provider SDK exceptions may contain the request body, response body, or
        authorization headers.  The public Agent error needs enough identity
        for the author to diagnose a bad model/key, but it must never render
        those raw values in the timeline or browser.
        """

        code, message = AgentService._safe_failure(exc)
        safe_parts: list[str] = []

        def safe_identifier(value: Any) -> str:
            text = str(value or "").strip()
            if not text or len(text) > 160 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]*", text):
                return ""
            return text

        provider_value = safe_identifier(provider)
        model_value = safe_identifier(model or getattr(exc, "model_name", ""))
        if provider_value:
            safe_parts.append(f"provider={provider_value}")
        if model_value:
            safe_parts.append(f"model={model_value}")

        status_code = getattr(exc, "status_code", None)
        if isinstance(status_code, int) and 100 <= status_code <= 599:
            safe_parts.append(f"HTTP {status_code}")

        request_id = safe_identifier(getattr(exc, "request_id", ""))
        headers = getattr(exc, "headers", None)
        if not request_id and isinstance(headers, Mapping):
            for header_name in (
                "x-request-id",
                "request-id",
                "openai-request-id",
                "cf-ray",
                "trace-id",
            ):
                request_id = safe_identifier(
                    next(
                        (
                            value
                            for key, value in headers.items()
                            if str(key).strip().lower() == header_name
                        ),
                        "",
                    )
                )
                if request_id:
                    break
        if request_id:
            safe_parts.append(f"request_id={request_id}")

        if not safe_parts:
            return code, message
        return code, f"{message}（诊断：{'；'.join(safe_parts)}）"

    @staticmethod
    def _safe_failure_with_tool_event(
        exc: Exception,
        event: Mapping[str, Any] | None,
    ) -> tuple[str, str]:
        """Preserve the last bounded tool diagnosis when the model loop ends generically.

        PydanticAI can finish a run with ``UnexpectedModelBehavior`` after a
        terminal tool failure has already been emitted. The generic exception
        then hides the actionable domain error. Only the server-projected
        ``tool_finished`` event is considered here; provider response bodies,
        request headers, and raw model payloads are never copied into the
        public failure.
        """

        code, message = AgentService._safe_failure(exc)
        if code not in {"agent_failed", "invalid_model_output"} or not isinstance(event, Mapping):
            return code, message
        if str(event.get("event_type") or "") != "tool_finished" or str(event.get("status") or "") != "failed":
            return code, message
        payload = event.get("payload")
        if not isinstance(payload, Mapping):
            return code, message
        tool_name = str(payload.get("tool_name") or "").strip()
        if not tool_name or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", tool_name):
            return code, message
        error = payload.get("error")
        if isinstance(error, Mapping):
            error = error.get("message") or error.get("code")
        safe_error = re.sub(r"\s+", " ", str(error or "").strip())
        safe_error = re.sub(
            r"(?i)(api[_ -]?key|authorization|token|secret)\s*[:=]\s*\S+",
            r"\1=[redacted]",
            safe_error,
        )[:320]
        if not safe_error:
            return code, message
        return "agent_tool_failed", f"Agent 工具 {tool_name} 执行失败：{safe_error}"

    async def resolve_interaction(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        *,
        approved: bool | None = None,
        answer: str | None = None,
        reason: str = "",
        interaction_id: str | None = None,
        tool_call_id: str | None = None,
        version: int | None = None,
    ) -> dict[str, Any]:
        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn["session_id"] != session_id:
            raise KeyError("agent turn not found")
        pending = turn.get("pending_interaction")
        if turn["status"] != "waiting_user" or not pending:
            candidate = store.get_interaction(interaction_id) if interaction_id else None
            if candidate is None and tool_call_id:
                candidate = next(
                    (item for item in store.list_interactions(turn_id) if item.get("tool_call_id") == tool_call_id),
                    None,
                )
            if candidate is not None and candidate.get("status") == "expired":
                raise AgentExpired("agent interaction has expired")
            if candidate is not None and candidate.get("status") == "stale":
                raise AgentConflict("agent interaction is stale and requires a new preview")
            if candidate is not None and candidate.get("status") == "resolved":
                saved = candidate.get("decision") if isinstance(candidate.get("decision"), Mapping) else {}
                same = (
                    bool(approved) == bool(saved.get("approved"))
                    if candidate.get("kind") == "approval" and approved is not None
                    else str(answer or "") == str(saved.get("answer") or "")
                    if candidate.get("kind") == "question" and answer is not None
                    else False
                )
                if same:
                    return store.public_turn(turn) or {}
                raise AgentConflict("agent interaction already has a conflicting decision")
            raise ValueError("agent turn is not waiting for user input")
        items = list(pending.get("items") or [])
        if not items:
            raise ValueError("agent interaction has no pending call")
        selected = None
        if interaction_id:
            selected = next((item for item in items if item.get("interaction_id") == interaction_id), None)
        if selected is None and tool_call_id:
            selected = next((item for item in items if item.get("tool_call_id") == tool_call_id), None)
        if selected is None:
            if len(items) != 1:
                raise ValueError("interaction_id or tool_call_id is required for multiple pending items")
            selected = items[0]
        selected_call_id = str(selected.get("tool_call_id") or "")
        selected_kind = str(selected.get("kind") or pending.get("kind") or "")
        if selected_kind == "approval":
            if approved is None:
                raise ValueError("approved is required")
            event_type = "approval_resolved"
            payload = {"approved": bool(approved), "reason": reason}
        else:
            if answer is None:
                raise ValueError("answer is required")
            event_type = "user_question_answered"
            payload = {"answered": True}
        decision = (
            {"approved": bool(approved), "reason": reason}
            if selected_kind == "approval"
            else {"answer": str(answer)}
        )
        resolved = store.resolve_interaction(
            turn_id=turn_id,
            interaction_id=interaction_id or selected.get("interaction_id"),
            tool_call_id=tool_call_id or selected_call_id,
            version=version or selected.get("version"),
            decision=decision,
        )
        if resolved.get("idempotent"):
            resume_attempt = resolved.get("resume_attempt")
            if resume_attempt:
                turn = store.get_turn(turn_id) or turn
                self._schedule_turn(
                    project_id,
                    session_id,
                    turn,
                    attempt_id=str(resume_attempt["id"]),
                    run_id=str(resume_attempt.get("run_id") or ""),
                    deferred_tool_results=None,
                )
                await self._notify_session(project_id, session_id)
            return store.public_turn(store.get_turn(turn_id) or turn) or {}
        attempt = store.get_attempt(str(turn.get("current_attempt_id") or ""))
        run_id = str((attempt or {}).get("run_id") or f"agent_run_{uuid.uuid4().hex}")
        attempt_id = str((attempt or {}).get("id") or turn.get("current_attempt_id") or "")
        self._append(
            project_id,
            session_id,
            turn_id=turn_id,
            run_id=run_id,
            attempt_id=attempt_id,
            event_type=event_type,
            status="queued" if resolved.get("resume_attempt") else "waiting_user",
            payload=payload,
        )
        resume_attempt = resolved.get("resume_attempt")
        if resume_attempt:
            turn = store.get_turn(turn_id) or turn
            self._schedule_turn(
                project_id,
                session_id,
                turn,
                attempt_id=str(resume_attempt["id"]),
                run_id=str(resume_attempt.get("run_id") or ""),
                deferred_tool_results=None,
            )
        await self._notify_session(project_id, session_id)
        return store.public_turn(store.get_turn(turn_id) or turn) or {}

    async def retry(self, project_id: str, session_id: str, turn_id: str) -> dict[str, Any]:
        """Queue an explicit retry without creating a second user message."""

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn["session_id"] != session_id:
            raise KeyError("agent turn not found")
        if turn["status"] not in {"failed", "canceled", "expired", "outcome_unknown"}:
            raise ValueError("only failed, canceled, expired, or unknown turns can be retried")
        if turn["status"] == "outcome_unknown" and store.has_unknown_mutating_operation(turn_id):
            if store.has_reconciled_applied_operation(turn_id):
                raise AgentConflict("a mutating operation was proven applied; start a new request instead of replaying it")
            raise AgentConflict("mutating Agent operation outcome is unknown; reconcile before retry")
        previous_task = self._tasks.get(turn_id)
        if previous_task is not None and not previous_task.done() and previous_task is not asyncio.current_task():
            previous_token = self._tokens.get(turn_id)
            if previous_token is not None:
                previous_token.cancel()
            await self._notify_session(project_id, session_id)
            await asyncio.gather(previous_task, return_exceptions=True)
        turn = store.get_turn(turn_id) or turn
        retry_attempt = store.create_retry_attempt(turn_id)
        retry = store.get_turn(turn_id) or turn
        self._append(
            project_id,
            session_id,
            turn_id=turn_id,
            run_id=str(retry_attempt.get("run_id") or f"agent_run_{uuid.uuid4().hex}"),
            attempt_id=str(retry_attempt["id"]),
            event_type="run_retry",
            status="queued",
            payload={"previous_status": turn["status"]},
        )
        self._schedule_turn(
            project_id,
            session_id,
            retry,
            attempt_id=str(retry_attempt["id"]),
            run_id=str(retry_attempt.get("run_id") or ""),
        )
        await self._notify_session(project_id, session_id)
        return store.public_turn(retry) or {}

    async def cancel(self, project_id: str, session_id: str, turn_id: str) -> dict[str, Any]:
        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn["session_id"] != session_id:
            raise KeyError("agent turn not found")
        token = self._tokens.get(turn_id)
        if token is not None:
            token.cancel()
        if turn.get("current_attempt_id") and turn.get("status") in {"queued", "running", "waiting_user"}:
            try:
                canceled = store.cancel_attempt(str(turn["current_attempt_id"]), reason="已取消")
                if canceled.get("event"):
                    self._publish(project_id, session_id, canceled["event"])
            except AgentConflict:
                pass
            await self._notify_session(project_id, session_id)
        return store.public_turn(store.get_turn(turn_id) or turn) or {}

    async def events_stream(self, project_id: str, session_id: str, *, after: int = 0) -> AsyncIterator[dict[str, Any]]:
        store = self._store(project_id)
        if store.get_session(session_id) is None:
            raise KeyError("agent session not found")
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1000)
        key = (project_id, session_id)
        self._subscribers.setdefault(key, set()).add(queue)
        last = max(0, int(after))
        batch = 500
        first_frame = True
        try:
            while True:
                # The durable log is authoritative and ordered by sequence, so it is
                # read to the head before anything else is believed. Reading a single
                # page and then trusting the queue let a live event jump over an
                # unread page (audit F06: with 600 stored rows, 501-600 were never
                # delivered, because `last` had already been pushed past them).
                while True:
                    page = store.list_events(session_id, after=last, limit=batch, public=True)
                    if not page:
                        break
                    # `list_events(after=…)` returns rows strictly after that
                    # sequence in ascending order, so the page needs no re-filter.
                    for durable_event in page:
                        last = int(durable_event["sequence"])
                        yield durable_event
                    if len(page) < batch:
                        break

                timeout = 0.0 if first_frame else self.heartbeat_interval
                first_frame = False
                try:
                    # The first wait is not a full interval: the client's connection
                    # state, and the bytes that let it report "connected", both arrive
                    # with the first frame.
                    await asyncio.wait_for(queue.get(), timeout=timeout)
                except asyncio.TimeoutError:
                    for expired in store.expire_due_interactions():
                        expired_event = expired.get("event")
                        if isinstance(expired_event, Mapping):
                            self._publish(project_id, session_id, expired_event)
                    yield {
                        "sequence": last,
                        "type": "heartbeat",
                        "status": "connected",
                        "turn_id": "",
                        "run_id": "",
                        "attempt_id": "",
                        "payload": {},
                    }
                    continue
                # A queue item is a wake-up, never the payload of record: the loop
                # re-reads the log above. Losing a notification costs at most one
                # heartbeat of latency; honouring one out of order cost the client a
                # hole it could not tell apart from a session that never finished.
                while not queue.empty():
                    queue.get_nowait()
                # The stream is session-scoped. A later queued turn, an approval
                # continuation, or a retry stays observable on this connection.
        finally:
            subscribers = self._subscribers.get(key)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(key, None)
