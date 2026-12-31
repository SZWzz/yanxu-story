"""Artifact listing, preview, planning, application, revision, and reconciliation for AgentService."""

from __future__ import annotations

from .agent_contracts import public_operation
from .agent_plot_prose import is_stream_error_reply, plot_artifact_prose
from .agent_store import AgentConflict
from .agent_store import AgentStore
from .agent_store_artifacts import reviewed_plot_title
from .agent_tools import AgentToolContext
from .agent_tools import _read_utf8_file
from .agent_tools import _workspace_path
from .story_continuity_service import ChapterSettlementService
from .story_documents import ChapterDocumentAdapter
from .story_state import StoryStateError
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import hashlib
import json
from . import agent_service as _service_host
from . import agent_plot_flow as plot_flow


class AgentArtifactServiceMixin:
    """Artifact listing, preview, planning, application, revision, and reconciliation for AgentService."""
    def _require_session(self, project_id: str, session_id: str) -> Any:
        store = self._store(project_id)
        if store.get_session(session_id) is None:
            raise KeyError("agent session not found")
        return store

    @staticmethod
    def _with_artifact_revision_history(store: AgentStore, artifact: Mapping[str, Any]) -> dict[str, Any]:
        return {
            **dict(artifact),
            **store.list_artifact_revision_history(str(artifact["artifact_id"])),
        }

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
        artifact = store.get_artifact(artifact_id, session_id=session_id)
        return self._with_artifact_revision_history(store, artifact) if artifact is not None else None

    def list_project_artifacts(
        self, project_id: str, *, limit: int = 100, cursor: str | None = None
    ) -> dict[str, Any]:
        return self._store(project_id).list_project_artifacts(limit=limit, cursor=cursor)

    def get_project_artifact(self, project_id: str, artifact_id: str) -> dict[str, Any] | None:
        store = self._store(project_id)
        artifact = store.get_artifact(artifact_id)
        return self._with_artifact_revision_history(store, artifact) if artifact is not None else None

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
        if plan["status"] != "ready":
            return {key: value for key, value in plan.items()}
        return {
            "status": "ready",
            "placement": plan["placement"],
            "written_text": plan["written_text"],
            "target_version": plan["expected"],
            "artifact": plan["artifact"],
            **{key: plan[key] for key in ("replacement_hash", "review_content") if key in plan},
        }

    def stage_artifact_draft(
        self,
        project_id: str,
        session_id: str,
        artifact_id: str,
        *,
        artifact_version: int,
    ) -> dict[str, Any]:
        """Import an approved preview as a draft candidate without sending a second model request."""
        from .story_narrative import NarrativeError, NarrativeStore

        plan = self._plan_artifact_write(
            project_id, session_id, artifact_id, artifact_version=artifact_version, target_version=None
        )
        if plan["status"] != "ready":
            raise AgentConflict(plan.get("detail") or "这份成果已不可转为候选。")
        row = plan["artifact"]
        manifest = row.get("source_manifest") or {}
        graph = plot_flow.validate_plot_artifact(self, project_id, session_id, manifest)
        if not graph or row["kind"] != _service_host.ARTIFACT_KIND_CONTINUATION:
            raise AgentConflict("只能转存已确认剧情图生成的章节成果。")
        store = self._require_session(project_id, session_id)
        turn = store.get_turn(row["turn_id"])
        if (
            not turn
            or turn["status"] != "succeeded"
            or turn["session_id"] != session_id
            or row["project_id"] != project_id
            or row["target_chapter_id"] != graph["chapter_id"]
            or plan["expected"] != graph["source"]["fingerprint"]
            or plan["placement"] != ("replace" if graph["mode"] == "rewrite" or "replacement_hash" in plan else "append")
        ):
            raise AgentConflict("章节成果来源已变化，请重新核对。")
        snapshot = None
        if graph.get("origin_turn_id"):
            origin = store.get_turn(graph["origin_turn_id"])
            if not origin or origin["session_id"] != session_id:
                raise AgentConflict("原编排任务已不可用。")
            ref = (origin.get("context") or {}).get("author_workflow_source")
            if ref:
                binding, snapshot = plot_flow._author_source(self, project_id, graph["chapter_id"], ref)
                if binding != manifest.get("plot_workflow_source"):
                    raise AgentConflict("选定的编排来源已变化，请重新核对。")
        provenance = {
            key: row[key]
            for key in (
                "session_id",
                "turn_id",
                "artifact_id",
                "artifact_version",
                "content_sha256",
                "created_at",
                "updated_at",
            )
        }
        provenance.update(
            {
                key: manifest.get(key)
                for key in (
                    "plot_graph_id",
                    "plot_revision",
                    "plot_confirmation_id",
                    "plot_route_id",
                )
            }
        )
        narrative = NarrativeStore(self.store_provider(project_id), notes_root=self.notes_root_provider(project_id))
        try:
            return narrative.import_plot_draft(
                graph["chapter_id"],
                provenance=provenance,
                workflow_source=snapshot,
                title=reviewed_plot_title(row, plan["review_content"]) if "review_content" in plan else row["title"],
                content=plan["written_text"],
            )
        except NarrativeError as exc:
            raise AgentConflict(str(exc)) from exc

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
        if row["incomplete"]:
            return {"status": "incomplete", "artifact": row, "detail": "未完成的流式内容不能应用"}
        try:
            graph = plot_flow.validate_plot_artifact(self, project_id, session_id, row.get("source_manifest"))
            if graph and self._chapter_target(project_id, {"chapter_id": graph["chapter_id"]}).get(
                "target_document_id"
            ) != row["target_document_id"]:
                return {"status": "stale", "artifact": row, "detail": "起草与应用的章节不一致。"}
        except (ValueError, AgentConflict) as exc:
            return {"status": "stale", "artifact": row, "detail": str(exc)}
        if int(artifact_version) != int(row["artifact_version"]):
            # 精修之后旧版本作废：作者审阅的已经不是这一份文本。
            return {
                "status": "stale_version",
                "artifact": row,
                "detail": f"成果已修订到第 {row['artifact_version']} 版",
            }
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
        plot_full_chapter = False
        if graph:
            body, plot_full_chapter = plot_artifact_prose(row)
            if not body.strip() or is_stream_error_reply(body):
                return {"status": "incomplete", "artifact": row, "detail": "未生成可用正文，请回到剧情图重新起草。"}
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
        placement, start, end = _service_host._write_placement(row.get("source_manifest"))
        if placement == "unknown":
            return {
                "status": "bad_placement",
                "artifact": row,
                "detail": "成果没有可用的引用区间，无法确定写回哪里；请重新引用选段再出一版",
            }
        review = {}
        if body != row["content"]:
            review["review_content"] = body
        if graph and plot_full_chapter and graph["mode"] == "continue" and placement == "append" and current_text.strip():
            # A model can contradict the requested scope. Offer an alternative
            # preview, never append it or infer permission to overwrite from prose.
            if (
                graph["artifact_id"] != artifact_id
                or graph["turn_id"] != row["turn_id"]
                or graph["chapter_id"] != row["target_chapter_id"]
                or graph["source"]["fingerprint"] != expected
                or hashlib.sha256(current_text.encode("utf-8")).hexdigest() != expected
            ):
                return {"status": "stale", "artifact": row, "detail": "章节或草稿已变化，请重新核对整章。"}
            placement = "replace"
            binding = [project_id, session_id, artifact_id, artifact_version, row["target_document_id"], expected, placement, body]
            review["replacement_hash"] = hashlib.sha256(json.dumps(binding, ensure_ascii=False).encode("utf-8")).hexdigest()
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
            **review,
        }

    def _chapter_target(self, project_id: str, turn: Mapping[str, Any] | None) -> dict[str, Any]:
        """Resolve a turn's chapter to the file that holds its body.

        A continuation has to be bound to something appliable to be worth reviewing, and
        `chapters.note_path` is the only record of where that body lives. The version comes
        from the file itself, so apply still checks the author's own precondition rather
        than a fingerprint the model could have made up.
        """
        turn_context = (turn or {}).get("context")
        turn_context = turn_context if isinstance(turn_context, Mapping) else {}
        target_selection = turn_context.get("target_selection")
        if isinstance(target_selection, Mapping):
            return self._resolve_target_selection(project_id, target_selection)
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

    @staticmethod
    def _normalize_target_selection(value: Any) -> dict[str, str] | None:
        if value is None:
            return None
        if not isinstance(value, Mapping) or set(value) != {"kind", "id"}:
            raise ValueError("target_selection must contain only kind and id")
        kind = str(value.get("kind") or "").strip()
        target_id = str(value.get("id") or "").strip()
        if kind not in {"chapter", "document"} or not target_id or len(target_id) > 200:
            raise ValueError("invalid artifact target selection")
        return {"kind": kind, "id": target_id}

    def _resolve_target_selection(
        self, project_id: str, selection: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """Resolve a stable UI target to project-owned chapter/document identities."""
        normalized = self._normalize_target_selection(selection)
        if normalized is None:
            return {}
        target_id = normalized["id"]
        if normalized["kind"] == "chapter":
            chapter = self.store_provider(project_id).get_chapter(target_id)
            if chapter is None:
                raise KeyError("selected chapter target not found")
            binding: dict[str, Any] = {"target_chapter_id": target_id}
            document_service = self._documents(project_id)
            note_path = str(chapter.get("note_path") or "").strip()
            resolved = document_service.resolve_path(note_path) if note_path else None
            if resolved is not None:
                document_id = str(resolved.get("document_id") or "")
                fingerprint = document_service.current_fingerprint(document_id)
                if document_id and fingerprint:
                    binding["target_document_id"] = document_id
                    binding["base_fingerprint"] = fingerprint
            return binding

        document_service = self._documents(project_id)
        document = document_service.get(target_id)
        if document is None or document.get("trashed_at"):
            raise KeyError("selected document target not found")
        fingerprint = document_service.current_fingerprint(target_id)
        if fingerprint is None:
            raise AgentConflict("所选文档目标当前不可写入，请重新选择目标")
        binding = {"target_document_id": target_id, "base_fingerprint": fingerprint}
        note_path = str(document.get("path") or "").replace("\\", "/").strip()
        chapter_id = self.store_provider(project_id).chapter_id_by_note_path().get(note_path)
        if chapter_id:
            binding["target_chapter_id"] = str(chapter_id)
        return binding

    def _recovery_source_snapshot(
        self,
        store: AgentStore,
        turn: Mapping[str, Any],
        context: AgentToolContext,
        artifact_spec: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Persist compact version bindings, never the prepared prose or model input."""
        turn_context = turn.get("context")
        turn_context = turn_context if isinstance(turn_context, Mapping) else {}
        artifact_spec = artifact_spec if isinstance(artifact_spec, Mapping) else {}
        chapter_id = str(turn.get("chapter_id") or turn_context.get("chapter_id") or "").strip()
        chapter = store.story_store.get_chapter(chapter_id) if chapter_id else None
        prepared = context.context_snapshot.get("prepared_context_bundle")
        prepared = prepared if isinstance(prepared, Mapping) else {}
        dependency_rows = prepared.get("dependency_fingerprints")
        if not isinstance(dependency_rows, list):
            dependency_rows = prepared.get("included")
        versions: list[dict[str, str]] = []
        for item in dependency_rows if isinstance(dependency_rows, list) else []:
            if not isinstance(item, Mapping):
                continue
            versions.append(
                {
                    "source_id": str(item.get("source_id") or "")[:256],
                    "revision_id": str(item.get("revision_id") or "")[:256],
                    "content_fingerprint": str(item.get("content_fingerprint") or "")[:256],
                    "belief_projection": str(item.get("belief_projection") or "")[:80],
                }
            )
        versions.sort(key=lambda item: (item["source_id"], item["revision_id"], item["content_fingerprint"]))
        versions_json = json.dumps(versions, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        preparation_id = str(
            turn_context.get("context_preparation_id")
            or prepared.get("agent_preparation_id")
            or prepared.get("preparation_id")
            or ""
        )
        preparation_fingerprint = str(
            turn_context.get("context_fingerprint") or prepared.get("fingerprint") or ""
        )
        return {
            "schema_version": 1,
            "availability": "captured",
            "chapter_id": chapter_id or None,
            "chapter_revision_id": str((chapter or {}).get("current_revision_id") or "") or None,
            "chapter_content_hash": str((chapter or {}).get("content_hash") or "") or None,
            "target_chapter_id": str(artifact_spec.get("target_chapter_id") or "") or None,
            "target_document_id": str(artifact_spec.get("target_document_id") or "") or None,
            "base_fingerprint": str(artifact_spec.get("base_fingerprint") or "") or None,
            "context_preparation_id": preparation_id or None,
            "context_fingerprint": preparation_fingerprint or None,
            "source_version_count": len(versions),
            "source_versions_fingerprint": hashlib.sha256(versions_json.encode("utf-8")).hexdigest(),
        }

    def _current_recovery_source_snapshot(
        self,
        project_id: str,
        session_id: str,
        *,
        source_turn: Mapping[str, Any],
        source_prompt: str,
        source_context: Mapping[str, Any],
        config: Mapping[str, Any],
        store: Any | None = None,
    ) -> dict[str, Any]:
        store = store or self._store(project_id)
        session = store.get_session(session_id)
        if session is None:
            raise KeyError("agent session not found")
        turn = dict(source_turn)
        turn["prompt"] = source_prompt
        turn["context"] = dict(source_context)
        context_window = int(config.get("context_window") or 0) or None
        max_output_tokens = int(config.get("max_output_tokens") or 0) or None
        bundle = self._context_bundle_for(
            project_id,
            self.notes_root_provider(project_id),
            store.story_store,
            session,
            source_context,
            context_window=context_window,
            max_output_tokens=max_output_tokens,
            prompt=source_prompt,
            include_agent_memory_sources=True,
        )
        spec = _service_host._artifact_spec(turn, target=self._chapter_target(project_id, turn))
        return self._recovery_source_snapshot(
            store,
            turn,
            SimpleNamespace(context_snapshot={"prepared_context_bundle": bundle}),
            spec,
        )

    def _require_recovery_sources_unchanged(
        self,
        project_id: str,
        session_id: str,
        *,
        source_turn: Mapping[str, Any],
        source_prompt: str,
        source_context: Mapping[str, Any],
        config: Mapping[str, Any],
        expected: Mapping[str, Any],
        store: Any | None = None,
    ) -> None:
        if str(expected.get("availability") or "") != "captured":
            raise _service_host.AgentContextPreviewConflict(
                "recovery_source_unavailable",
                "the original source versions were not captured; read or copy the recovery text instead",
            )
        try:
            current = self._current_recovery_source_snapshot(
                project_id,
                session_id,
                source_turn=source_turn,
                source_prompt=source_prompt,
                source_context=source_context,
                config=config,
                store=store,
            )
        except Exception as exc:
            raise _service_host.AgentContextPreviewConflict(
                "recovery_source_stale",
                "the original sources can no longer be verified; read or copy the recovery text instead",
            ) from exc
        if current != dict(expected):
            raise _service_host.AgentContextPreviewConflict(
                "recovery_source_stale",
                "the source chapter or context changed; read or copy the recovery text instead",
            )

    @staticmethod
    def _recovery_continuation_request_id(project_id: str, session_id: str, artifact_id: str) -> str:
        identity = f"{project_id}:{session_id}:{artifact_id}".encode("utf-8")
        return "recovery-" + hashlib.sha256(identity).hexdigest()

    async def continue_recovery_candidate(
        self, project_id: str, session_id: str, artifact_id: str
    ) -> _service_host.Submission:
        """Create one source-checked follow-up turn from an open recovery candidate."""

        store = self._require_session(project_id, session_id)
        candidate = store.get_artifact(artifact_id, session_id=session_id)
        if candidate is None:
            raise KeyError("recovery candidate not found")
        if not bool(candidate.get("incomplete")):
            raise AgentConflict("artifact is not an incomplete recovery candidate")
        manifest = candidate.get("source_manifest")
        manifest = manifest if isinstance(manifest, Mapping) else {}
        recovery = manifest.get("recovery")
        recovery = recovery if isinstance(recovery, Mapping) else {}
        request_id = self._recovery_continuation_request_id(project_id, session_id, artifact_id)
        resolution = str(recovery.get("resolution_state") or "open")
        existing = store.find_turn_by_request(session_id, request_id)
        if resolution == "continued":
            if existing is None:
                raise AgentConflict("continued recovery candidate has no durable follow-up turn")
            existing_context = existing.get("context")
            existing_binding = (
                existing_context.get("recovery_continuation")
                if isinstance(existing_context, Mapping)
                else None
            )
            if (
                str(recovery.get("continued_request_id") or "") != request_id
                or str(recovery.get("continued_turn_id") or "") != str(existing.get("id") or "")
                or not isinstance(existing_binding, Mapping)
                or str(existing_binding.get("artifact_id") or "") != artifact_id
            ):
                raise AgentConflict("recovery continuation request id is already bound to another turn")
            if existing.get("status") == "queued" and existing.get("current_attempt_id"):
                self._schedule_turn(
                    project_id,
                    session_id,
                    existing,
                    attempt_id=str(existing["current_attempt_id"]),
                )
            return _service_host.Submission(
                session=store.public_session(store.get_session(session_id)) or {},
                turn=store.public_turn(existing) or {},
                created=False,
            )
        if resolution != "open":
            raise AgentConflict("recovery candidate is no longer open")
        if existing is not None:
            raise AgentConflict("recovery continuation request id is already bound to another turn")

        content = str(candidate.get("content") or "")
        if not content.strip() or hashlib.sha256(content.encode("utf-8")).hexdigest() != str(
            candidate.get("content_sha256") or ""
        ):
            raise AgentConflict("recovery candidate content failed its integrity check")
        parent_turn = store.get_turn(str(candidate.get("turn_id") or ""))
        if parent_turn is None or parent_turn.get("session_id") != session_id:
            raise KeyError("recovery candidate not found")
        if str(parent_turn.get("status") or "") not in {"failed", "canceled", "expired", "outcome_unknown"}:
            raise AgentConflict("recovery candidate source turn is not terminal")
        if store.has_reconciled_applied_operation(str(parent_turn["id"])):
            raise AgentConflict("a mutating operation was proven applied; start a new request instead of continuing")
        if store.has_unknown_mutating_operation(str(parent_turn["id"])):
            raise AgentConflict("mutating Agent operation outcome is unknown; reconcile before continuing")

        source_attempt = store.get_attempt(str(candidate.get("attempt_id") or ""))
        if source_attempt is None:
            raise _service_host.AgentContextPreviewConflict(
                "recovery_source_unavailable",
                "the original attempt is unavailable; read or copy the recovery text instead",
            )
        source_context = dict(parent_turn.get("context") or {})
        for private_key in (
            "recovery_source_snapshot", "recovery_artifact_spec", "recovery_continuation",
        ):
            source_context.pop(private_key, None)
        source_prompt = str(parent_turn.get("prompt") or "")
        source_snapshot = recovery.get("source_snapshot")
        source_snapshot = source_snapshot if isinstance(source_snapshot, Mapping) else {}
        source_config = source_attempt.get("config") or {}
        self._require_recovery_sources_unchanged(
            project_id,
            session_id,
            source_turn=parent_turn,
            source_prompt=source_prompt,
            source_context=source_context,
            config=source_config,
            expected=source_snapshot,
        )

        prompt = (
            f"原任务：{source_prompt}\n\n"
            "上次运行失败，下面是已经展示给作者的残稿。请把它视为现有结尾，从最后一句之后继续；"
            "不要重写、复述或自动写入原文。只生成仍待作者审阅的后续正文。\n"
            "-----已显示正文开始-----\n"
            f"{content}\n"
            "-----已显示正文结束-----\n"
        )
        if len(prompt) > _service_host.MAX_AGENT_PROMPT_CHARS:
            raise ValueError(
                "recovery candidate is too large for a checked continuation; read or copy it into a new task"
            )
        turn_context = dict(source_context)
        turn_context.pop("context_preparation_id", None)
        turn_context.pop("context_fingerprint", None)
        submission = await self.submit_message(
            project_id,
            session_id,
            request_id=request_id,
            content=prompt,
            chapter_id=str(parent_turn.get("chapter_id") or "") or None,
            context=turn_context,
            _recovery_continuation={
                "artifact_id": artifact_id,
                "source_snapshot": dict(source_snapshot),
                "source_prompt": source_prompt,
                "source_context": source_context,
                "source_config": {
                    key: source_config[key]
                    for key in ("context_window", "max_output_tokens")
                    if key in source_config
                },
            },
        )
        submission = await self._wait_for_submission_turn(
            store, session_id, request_id, submission
        )
        await self._notify_session(project_id, session_id)
        return submission

    def _repair_chapter_settlement(self, project_id: str, artifact: Mapping[str, Any]) -> None:
        receipt = artifact.get("applied_result") or {}
        if receipt.get("chapter_id"):
            ChapterSettlementService(self.store_provider(project_id)).record_prose_application(receipt)

    def apply_artifact(
        self,
        project_id: str,
        session_id: str,
        artifact_id: str,
        *,
        artifact_version: int,
        request_id: str,
        target_version: str | None = None,
        replacement_hash: str | None = None,
    ) -> dict[str, Any]:
        """Write the reviewed bytes to the target this artifact is bound to (C-AR-11).

        The caller sends no content: the text comes from the durable artifact, so the
        model never re-transmits an answer and cannot smuggle a different one past the
        review. Everything the answer can be — applied, refused, or unverifiable — is
        reported as one of the controlled statuses, and only `applied` moves the row.
        """
        recovered = self._recover_artifact_apply_after_document_commit(
            project_id,
            session_id,
            artifact_id,
            artifact_version=artifact_version,
            request_id=request_id,
            target_version=target_version,
        )
        if recovered is not None:
            return recovered

        plan = self._plan_artifact_write(
            project_id,
            session_id,
            artifact_id,
            artifact_version=artifact_version,
            target_version=target_version,
            request_id=request_id,
        )
        if plan["status"] != "ready":
            if plan["status"] == "applied" and plan.get("replayed"):
                # A crash after the artifact commit can leave the separate plot
                # receipt missing. Reconcile only the same reviewed operation.
                self._repair_chapter_settlement(project_id, plan["artifact"])
                plot_flow.mark_applied(self, project_id, plan["artifact"])
            return {key: value for key, value in plan.items() if key not in {"written_text", "expected", "placement"}}

        if replacement_hash != plan.get("replacement_hash") or (replacement_hash and not target_version):
            return {
                "status": "bad_placement",
                "artifact": plan["artifact"],
                "detail": "写入范围与确认的预览不一致，请重新核对整章。",
            }
        documents = self._documents(project_id)
        written_text = str(plan["written_text"])
        expected = str(plan["expected"])
        artifact = plan["artifact"]
        # Only chapter writes need the settlement callback. Ordinary document
        # failures keep their existing journal and exception semantics.
        target = documents.get(artifact["target_document_id"])
        chapter = target and documents.store.find_chapter_by_note_path(target["path"])
        try:
            result = documents.save(
                artifact["target_document_id"],
                written_text,
                expected_fingerprint=expected,
                operation_id=request_id,
                # The chapter chain is the write service's to keep; the author of the
                # revision is the one piece of provenance only the caller knows.
                author="agent",
                before_finalize=ChapterSettlementService(documents.store).record_prose_application
                if chapter else None,
                operation_result_extra={
                    "_agent_artifact_apply": {
                        "artifact_id": artifact["artifact_id"],
                        "artifact_version": int(artifact["artifact_version"]),
                        "content_sha256": str(artifact["content_sha256"]),
                        "target_document_id": str(artifact["target_document_id"]),
                        "expected_fingerprint": expected,
                        "placement": str(plan["placement"]),
                    }
                },
            )
        except StoryStateError as exc:
            message = str(exc)
            # The document journal can be uncertain about restoring a file
            # overwritten by another writer. A rejected chapter revision, however,
            # proves that this candidate was not accepted. Preserve both facts.
            cause = exc.__cause__
            if "outcome unknown" in message and isinstance(cause, StoryStateError) and "revision conflict" in str(cause):
                return {"status": "stale", "artifact": artifact, "detail": "目标章节已被改过，请重新核对文稿"}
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
        applied = self._with_artifact_revision_history(self._store(project_id), applied)
        plot_flow.mark_applied(self, project_id, applied)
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

    def _recover_artifact_apply_after_document_commit(
        self,
        project_id: str,
        session_id: str,
        artifact_id: str,
        *,
        artifact_version: int,
        request_id: str,
        target_version: str | None,
    ) -> dict[str, Any] | None:
        """Finish the artifact acknowledgement when its document write already committed.

        The document journal stores the binding in the same SQLite transaction as its
        `applied` result. This lets a restarted process distinguish that narrow crash
        window from a new append/splice, which must never be recomputed from changed
        file contents.
        """
        store = self._require_session(project_id, session_id)
        artifact = store.get_artifact(artifact_id, session_id=session_id)
        if artifact is None or artifact.get("status") != "staged":
            return None
        if (
            int(artifact_version) != int(artifact.get("artifact_version") or 0)
            or artifact.get("incomplete")
            or not artifact.get("target_document_id")
        ):
            return None
        body = str(artifact.get("content") or "")
        body_sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()
        if body_sha256 != str(artifact.get("content_sha256") or ""):
            # Let the normal planner return its established integrity refusal.
            return None

        documents = self._documents(project_id)
        journal = documents.operation_status(request_id)
        if journal is None or journal.get("kind") != "save":
            return None
        target_document_id = str(artifact["target_document_id"])
        if str(journal.get("document_id") or "") != target_document_id:
            # A reused request ID for another target remains a normal identity conflict.
            return None
        if journal.get("status") in {"running", "outcome_unknown"}:
            return {
                "status": "outcome_unknown",
                "artifact": artifact,
                "detail": "目标文档操作尚未得到可确认的终态，请先核对文档操作记录",
            }
        if journal.get("status") != "applied":
            return None

        recorded_result = documents.operation_result(request_id)
        result = recorded_result if isinstance(recorded_result, Mapping) else {}
        binding = result.get("_agent_artifact_apply")
        expected = target_version or str(artifact.get("base_fingerprint") or "")
        target = documents.get(target_document_id) or {}
        try:
            recorded_artifact_version = int(binding.get("artifact_version") or 0) if isinstance(binding, Mapping) else 0
        except (TypeError, ValueError):
            recorded_artifact_version = 0
        binding_matches = (
            isinstance(binding, Mapping)
            and str(binding.get("artifact_id") or "") == artifact_id
            and recorded_artifact_version == int(artifact_version)
            and str(binding.get("content_sha256") or "") == body_sha256
            and str(binding.get("target_document_id") or "") == target_document_id
            and str(binding.get("expected_fingerprint") or "") == expected
            and str(binding.get("placement") or "") in {"splice", "append", "replace"}
            and str(journal.get("path") or "") == str(target.get("path") or "")
            and str(result.get("document_id") or "") == target_document_id
            and str(result.get("path") or "") == str(journal.get("path") or "")
            and bool(result.get("content_fingerprint"))
        )
        if not binding_matches:
            return {
                "status": "outcome_unknown",
                "artifact": artifact,
                "detail": "文档操作已完成，但记录无法证明它对应当前成果版本；请先核对写入结果",
            }

        applied = store.mark_artifact_applied(
            artifact_id,
            operation_id=request_id,
            expected_artifact_version=int(artifact["artifact_version"]),
            result={**result, "replayed": True},
        )
        applied = self._with_artifact_revision_history(store, applied)
        self._repair_chapter_settlement(project_id, applied)
        plot_flow.mark_applied(self, project_id, applied)
        for persisted_event in applied.get("events") or []:
            self._publish(project_id, session_id, persisted_event)
        return {
            "status": "applied",
            "placement": str(binding["placement"]),
            "replayed": True,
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
        revised = self._with_artifact_revision_history(store, revised)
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
        decision: str | None,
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
        preview = operation.get("preview") if isinstance(operation.get("preview"), Mapping) else {}
        external_binding = preview.get("mcp_binding") if isinstance(preview, Mapping) else None
        if isinstance(external_binding, Mapping):
            # 外部（MCP）操作：作者点的是"去核对"，不是"判定"。结论由服务端用批准的只读工具
            # 取到的业务证据决定；证据不足就保持 unknown，绝不把点击当成成功。
            return await self._reconcile_external_operation(
                project_id,
                session_id,
                turn_id,
                operation_id,
                operation=operation,
                binding=external_binding,
                decision=decision,
            )
        if decision not in {"applied", "not_applied"}:
            raise AgentConflict("reconcile needs an applied/not_applied decision for this operation")
        if operation.get("tool_name") == "apply_story_proposals":
            if decision not in {"applied", "not_applied"}:
                raise AgentConflict("unsupported story changeset reconciliation decision")
            preview = operation.get("preview") if isinstance(operation.get("preview"), Mapping) else {}
            proposal_ids = preview.get("proposal_ids") if isinstance(preview, Mapping) else None
            if not isinstance(proposal_ids, list) or len(proposal_ids) != 1:
                raise AgentConflict("only one confirmed story changeset can be reconciled")
            proposal_id = str(proposal_ids[0])
            batch_id = f"story_engine_documents:{proposal_id}"
            from .document_store import DocumentStore
            from .story_engine_recovery import StoryEngineDocumentCoordinator

            batch = DocumentStore(store.story_store).get_story_engine_batch(batch_id)
            if decision == "not_applied" and batch is None:
                raise AgentConflict("story changeset has no durable proof that its database transaction did not commit")
            if batch is not None:
                notes_root = Path(self.notes_root_provider(project_id)).resolve()
                recovered = StoryEngineDocumentCoordinator(
                    store.story_store, str(notes_root)
                ).reconcile(batch_id)
                expected_sync_status = "applied" if decision == "applied" else "not_committed"
                if recovered.get("sync_status") != expected_sync_status:
                    if decision == "applied":
                        raise AgentConflict("story document recovery has not reached a verified applied state")
                    raise AgentConflict("story document journal does not prove the changeset was not applied")
            reconciled = store.reconcile_operation(
                operation_id,
                decision=decision,
                current_hash=str(operation.get("args_hash") or ""),
            )
            if reconciled.get("event"):
                self._publish(project_id, session_id, reconciled["event"])
            await self._notify_session(project_id, session_id)
            return {
                "operation": public_operation(reconciled),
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
            agent_store=store,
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
                if str(operation.get("status") or "") != "outcome_unknown":
                    raise AgentConflict("only unknown operations can be reconciled")
                expected_hash = preview.get("after_hash")
                if expected_hash is None:
                    hash_matches = current_hash is None
                else:
                    hash_matches = str(current_hash or "") == str(expected_hash)
                if not hash_matches:
                    raise AgentConflict("current target hash does not prove the requested reconcile decision")
                expected_revision_id = str(preview.get("expected_revision_id") or "").strip()
                if not expected_revision_id or not current_revision_id:
                    raise AgentConflict("chapter revision evidence is required to reconcile write_chapter")
                if current_revision_id == expected_revision_id:
                    raise AgentConflict("current chapter revision does not prove write_chapter was applied")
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
