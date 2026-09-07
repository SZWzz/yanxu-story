"""Transport-neutral API functions and a tiny stdlib server fallback.

The production Docker image can mount these operations behind FastAPI.  The
stdlib transport keeps the T00/T03 engine smoke path usable before optional
web dependencies are installed.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import base64
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ..context.search import search
from ..context.embeddings import EmbeddingServiceError, EmbeddingUnavailable
from ..context.rag import get_embedding_index_status, invalidate_embedding_index_status_cache, rebuild_embedding_index
from ..context.reranker import RerankRequest, RerankerServiceError, RerankerUnavailable
from ..context.settings import RagSettingsError, get_rag_settings, provider_for as rag_provider_for, provider_for_values as rag_provider_for_values, reranker_for_values, secret_storage_name, update_rag_settings
from ..context.secrets import SecretStoreUnavailable
from ..ai.provider import ModelRequest, ModelServiceError, ProviderUnavailable
from ..ai.narrative import NarrativeError, create_generation_session, get_generation_session, record_direction_decision, save_direction_options
from ..ai.settings import SettingsError, get_settings, provider_for_values, secret_storage_name as model_secret_storage_name, update_settings
from ..diagnostics.service import DiagnosticError, add_waiver, create_finding, run_chapter_review
from ..canon.commit_service import AuditStaleError, CommitError, CommitRequest, commit_chapter, record_audit
from ..canon.proposals import ProposalError, create_proposal, list_proposals, reject_proposal
from ..canon.graph import query_graph
from ..canon.catalog import entity_type_catalog, relation_type_catalog
from ..canon.manual import ManualCanonError, create_entity, create_fact, create_relation, update_entity
from ..canon.threads import create_thread, list_threads
from ..canon.validation import enqueue_story_analysis, list_story_analyses, validate_story_settings
from ..jobs.service import JobError, cancel_job, create_job, get_job, list_events, retry_job
from ..manuscript.service import ManuscriptError, add_chapter_participant, create_chapter, get_contract, list_chapter_participants, save_chapter, save_contract
from ..projects.text_import import TextImportError, apply_preview, preview_text, record_preview
from ..projects.setup import get_setup, save_setup
from ..storage.db import SCHEMA_VERSION, ProjectSession
from ..writing.candidates import CandidateError, apply_candidate, create_candidate_batch, list_candidates, reject_candidate
from ..writing.cards import CardError, draw_card_set, get_card_set, replace_card, set_card_lock
from ..writing.narrative_apply import NarrativeApplyError, apply_narrative_draft, enqueue_audit_job, enqueue_direction_job, enqueue_draft_job, enqueue_outline_job
from ..versions.backup import BackupError, restore_project_backup
from ..versions.export import backup_artifact, export_manuscript
from ..versions.diff import diff_version
from ..versions.service import restore_checkpoint


@dataclass(frozen=True)
class ApiResponse:
    status: int
    json: dict[str, Any]


def _error(status: int, code: str, message: str) -> ApiResponse:
    return ApiResponse(status, {"error": {"code": code, "message": message, "request_id": "local"}})


def _chapter(session: ProjectSession, chapter_id: str) -> dict[str, Any] | None:
    connection = session.connect()
    try:
        row = connection.execute(
            """SELECT c.id, c.title, c.pov, c.pov_entity_id, c.status, c.current_revision_id,
                      c.current_contract_revision_id, r.body, r.body_sha256, r.created_at,
                      cr.contract_json
               FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id
               LEFT JOIN contract_revisions cr ON cr.id = c.current_contract_revision_id
               WHERE c.id = ? AND c.project_id = ?""",
            (chapter_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    result = dict(row)
    raw_contract = result.pop("contract_json", None)
    result["contract"] = json.loads(raw_contract) if raw_contract else None
    if result["contract"]:
        result.update({key: result["contract"].get(key, "") for key in ("objective", "forbidden", "exit_state")})
    return result


def _entity_references(session: ProjectSession, entity_id: str, chapter_revision_id: str | None = None) -> dict[str, Any] | None:
    connection = session.connect()
    try:
        entity = connection.execute("SELECT id, entity_type, name, definition, aliases_json, profile_json FROM entities WHERE id = ? AND project_id = ?", (entity_id, session.project_id)).fetchone()
        if entity is None:
            return None
        target_chapter_id = None
        if chapter_revision_id:
            revision = connection.execute("SELECT chapter_id FROM chapter_revisions WHERE id = ? AND project_id = ?", (chapter_revision_id, session.project_id)).fetchone()
            if revision is None:
                return {"entity": {"id": entity[0], "type": entity[1], "name": entity[2], "definition": entity[3], "aliases": json.loads(entity[4]), "profile": json.loads(entity[5] or "{}")}, "references": [], "knowledge": [], "chapter_revision_id": chapter_revision_id}
            target_chapter_id = revision[0]

        def source_applies(raw: str) -> tuple[bool, dict[str, Any]]:
            try:
                source = json.loads(raw or "{}")
            except json.JSONDecodeError:
                source = {"raw": raw}
            if not chapter_revision_id:
                return True, source
            source_revision = source.get("chapter_revision_id")
            source_chapter = source.get("chapter_id")
            if source_revision and str(source_revision) != chapter_revision_id:
                return False, source
            if source_chapter and str(source_chapter) != str(target_chapter_id):
                return False, source
            return True, source

        name = entity[2]
        references: list[dict[str, Any]] = []
        for row in connection.execute("SELECT id, subject_entity_id, subject, predicate, object_entity_id, object, valid_from, valid_to, status, source_json FROM facts WHERE project_id = ? AND (subject_entity_id = ? OR object_entity_id = ? OR subject = ? OR object = ?)", (session.project_id, entity_id, entity_id, name, name)).fetchall():
            applies, source = source_applies(row[9])
            if applies:
                references.append({"kind": "fact", "id": row[0], "label": f"{row[2]} · {row[3]} = {row[5]}", "valid_from": row[6], "valid_to": row[7], "status": row[8], "source": source})
        for row in connection.execute("""SELECT r.id, e1.name, e2.name, r.relation_type, r.valid_from, r.valid_to, r.status, r.source_json
          FROM relations r LEFT JOIN entities e1 ON e1.id = r.from_entity_id LEFT JOIN entities e2 ON e2.id = r.to_entity_id
          WHERE r.project_id = ? AND (r.from_entity_id = ? OR r.to_entity_id = ?)""", (session.project_id, entity_id, entity_id)).fetchall():
            applies, source = source_applies(row[7])
            if applies:
                references.append({"kind": "relation", "id": row[0], "label": f"{row[1] or '?'} → {row[2] or '?'} · {row[3]}", "valid_from": row[4], "valid_to": row[5], "status": row[6], "source": source})
        knowledge = [dict(row) for row in connection.execute("SELECT id, character_id, fact_id, state, learned_at, source_json FROM knowledge_assertions WHERE project_id = ? AND character_id = ?", (session.project_id, entity_id)).fetchall()]
    finally:
        connection.close()
    filtered_knowledge = []
    for item in knowledge:
        applies, source = source_applies(item.pop("source_json"))
        if applies:
            filtered_knowledge.append({**item, "source": source})
    return {"entity": {"id": entity[0], "type": entity[1], "name": entity[2], "definition": entity[3], "aliases": json.loads(entity[4]), "profile": json.loads(entity[5] or "{}")}, "references": references, "knowledge": filtered_knowledge, "chapter_revision_id": chapter_revision_id}


def _entity_payload(row: Any, *, matched_by: str | None = None) -> dict[str, Any]:
    try:
        aliases = json.loads(row[5] or "[]")
    except (TypeError, json.JSONDecodeError):
        aliases = []
    return {
        "id": row[0],
        "project_id": row[1],
        "type": row[2],
        "name": row[3],
        "label": row[3],
        "definition": row[4],
        "aliases": aliases,
        "status": row[6] if len(row) > 6 else "active",
        "visibility": row[7] if len(row) > 7 else "public",
        "profile": json.loads(row[8] or "{}") if len(row) > 8 else {},
        "matched_by": matched_by,
    }


def _query_entities(session: ProjectSession, query: dict[str, str]) -> dict[str, Any]:
    text = str(query.get("query", "")).strip()
    types = {item.strip() for item in str(query.get("types", "")).split(",") if item.strip()}
    status = str(query.get("status", "active")).strip() or "active"
    try:
        limit = max(1, min(100, int(query.get("limit", "50"))))
        offset = max(0, int(query.get("cursor", "0") or "0"))
    except ValueError as exc:
        raise ValueError("limit and cursor must be integers") from exc
    clauses = ["project_id = ?"]
    params: list[Any] = [session.project_id]
    if types:
        clauses.append("entity_type IN (%s)" % ",".join("?" for _ in types))
        params.extend(sorted(types))
    if status != "all":
        clauses.append("status = ?")
        params.append(status)
    if text:
        needle = f"%{text}%"
        clauses.append("(name LIKE ? COLLATE NOCASE OR aliases_json LIKE ? COLLATE NOCASE OR definition LIKE ? COLLATE NOCASE)")
        params.extend([needle, needle, needle])
    connection = session.connect()
    try:
        rows = connection.execute(
            "SELECT id, project_id, entity_type, name, definition, aliases_json, status, visibility, profile_json FROM entities WHERE "
            + " AND ".join(clauses)
            + " ORDER BY name COLLATE NOCASE, id LIMIT ? OFFSET ?",
            (*params, limit + 1, offset),
        ).fetchall()
    finally:
        connection.close()
    has_more = len(rows) > limit
    rows = rows[:limit]
    entities = []
    for row in rows:
        matched_by = None
        if text:
            lowered = text.casefold()
            aliases = json.loads(row[5] or "[]")
            if lowered in str(row[3]).casefold() or str(row[3]).casefold().startswith(lowered):
                matched_by = "label"
            elif any(lowered in str(alias).casefold() for alias in aliases):
                matched_by = "alias"
            elif lowered in str(row[4]).casefold():
                matched_by = "definition"
        entities.append(_entity_payload(row, matched_by=matched_by))
    return {"entities": entities, "next_cursor": str(offset + limit) if has_more else None}


def _query_relations(session: ProjectSession, query: dict[str, str]) -> dict[str, Any]:
    types = {item.strip() for item in str(query.get("types", "")).split(",") if item.strip()}
    clauses = ["r.project_id = ?"]
    params: list[Any] = [session.project_id]
    for key, column in (("from_id", "r.from_entity_id"), ("to_id", "r.to_entity_id"), ("revision", "r.revision_id")):
        value = str(query.get(key, "")).strip()
        if value:
            clauses.append(f"{column} = ?")
            params.append(value)
    if types:
        clauses.append("r.relation_type IN (%s)" % ",".join("?" for _ in types))
        params.extend(sorted(types))
    connection = session.connect()
    try:
        rows = connection.execute(
            """SELECT r.id, r.project_id, r.from_entity_id, r.to_entity_id, r.relation_type,
                      r.valid_from, r.valid_to, r.status, r.source_json, r.direction,
                      r.visibility, r.source_type, r.confidence, r.revision_id,
                      e1.entity_type, e1.name, e1.aliases_json,
                      e2.entity_type, e2.name, e2.aliases_json
               FROM relations r
               LEFT JOIN entities e1 ON e1.id = r.from_entity_id AND e1.project_id = r.project_id
               LEFT JOIN entities e2 ON e2.id = r.to_entity_id AND e2.project_id = r.project_id
               WHERE """ + " AND ".join(clauses) + " ORDER BY r.updated_at DESC, r.id",
            params,
        ).fetchall()
    finally:
        connection.close()
    result = []
    for row in rows:
        try:
            source = json.loads(row[8] or "{}")
        except json.JSONDecodeError:
            source = {"raw": row[8]}
        result.append({
            "id": row[0], "project_id": row[1], "from_entity_id": row[2], "to_entity_id": row[3],
            "type": row[4], "valid_from": row[5], "valid_to": row[6], "status": row[7],
            "source": source, "direction": row[9], "visibility": row[10], "source_type": row[11],
            "confidence": row[12], "revision_id": row[13],
            "from": {"id": row[2], "type": row[14], "name": row[15], "aliases": json.loads(row[16] or "[]")} if row[2] else None,
            "to": {"id": row[3], "type": row[17], "name": row[18], "aliases": json.loads(row[19] or "[]")} if row[3] else None,
        })
    return {"relations": result}

def api_request(session: ProjectSession, method: str, path: str, payload: dict[str, Any] | None = None) -> ApiResponse:
    """Execute one API operation without starting a server (testable core)."""

    method = method.upper()
    parsed = urlsplit(path)
    path = parsed.path.rstrip("/") or "/"
    query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
    payload = payload or {}
    if path == "/api/v1/project" and method == "GET":
        current = session.refresh()
        connection = current.connect()
        try:
            row = connection.execute("SELECT title, head_commit_id FROM project_meta WHERE project_id = ?", (current.project_id,)).fetchone()
        finally:
            connection.close()
        return ApiResponse(200, {"project_id": current.project_id, "title": row[0] if row else "", "head_commit_id": row[1] if row else None, "workspace_revision": current.workspace_revision, "schema_version": SCHEMA_VERSION})
    if path == "/api/v1/setup" and method == "GET":
        try:
            result = get_setup(session)
        except ValueError as exc:
            return _error(404, "not_found", str(exc))
        return ApiResponse(200, result)
    if path == "/api/v1/setup" and method == "PUT":
        try:
            draft_payload = payload.get("draft")
            if draft_payload is None:
                draft_payload = get_setup(session)["setup"]["draft"]
            result = save_setup(
                session,
                draft=dict(draft_payload),
                status=str(payload.get("status", "in_progress")),
                template_id=str(payload.get("template_id", "light-novel")),
                current_step=int(payload.get("current_step", 1)),
                title=payload.get("project_title"),
            )
        except (TypeError, ValueError) as exc:
            return _error(422, "invalid_payload", str(exc))
        return ApiResponse(200, result)
    if path == "/api/v1/templates" and method == "GET":
        return ApiResponse(200, {"templates": get_setup(session)["templates"]})
    if path == "/api/v1/health" and method == "GET":
        connection = session.connect()
        try:
            chapter_count = int(connection.execute("SELECT COUNT(*) FROM chapters WHERE project_id = ?", (session.project_id,)).fetchone()[0])
            missing_revisions = int(connection.execute(
                """SELECT COUNT(*) FROM chapters c
                   LEFT JOIN chapter_revisions r ON r.id = c.current_revision_id AND r.project_id = c.project_id
                   WHERE c.project_id = ? AND r.id IS NULL""",
                (session.project_id,),
            ).fetchone()[0])
        finally:
            connection.close()
        checks = [
            {"ok": True, "label": "引擎", "detail": "V1 引擎已连接"},
            {"ok": True, "label": "章节记录", "detail": f"已读取 {chapter_count} 个章节"},
            {"ok": missing_revisions == 0, "label": "当前修订", "detail": "所有章节均有当前修订" if missing_revisions == 0 else f"{missing_revisions} 个章节缺少当前修订"},
        ]
        return ApiResponse(200, {"ok": all(check["ok"] for check in checks), "chapter_count": chapter_count, "checks": checks})
    if path == "/api/v1/entity-types" and method == "GET":
        return ApiResponse(200, {"entity_types": entity_type_catalog(), "relation_types": relation_type_catalog()})
    if path == "/api/v1/entities" and method == "GET":
        try:
            return ApiResponse(200, _query_entities(session, query))
        except ValueError as exc:
            return _error(422, "invalid_payload", str(exc))
    if path == "/api/v1/entities" and method == "POST":
        try:
            entity = create_entity(
                session,
                name=str(payload.get("name", "")),
                entity_type=str(payload.get("type", payload.get("entity_type", "character"))),
                definition=str(payload.get("definition", "")),
                aliases=list(payload.get("aliases", [])),
                profile=payload.get("profile"),
            )
        except (ManualCanonError, TypeError, ValueError) as exc:
            message = str(exc)
            return _error(409 if message == "entity_exists" else 422, "revision_conflict" if message == "entity_exists" else "invalid_payload", message)
        return ApiResponse(201, {"entity": entity})
    if path.startswith("/api/v1/entities/") and "/references" not in path and method in {"GET", "PATCH"}:
        entity_id = path[len("/api/v1/entities/"):].rstrip("/")
        if not entity_id or "/" in entity_id:
            return _error(404, "not_found", "entity route not found")
        if method == "GET":
            connection = session.connect()
            try:
                row = connection.execute("SELECT id, project_id, entity_type, name, definition, aliases_json, status, visibility, profile_json FROM entities WHERE id = ? AND project_id = ?", (entity_id, session.project_id)).fetchone()
            finally:
                connection.close()
            if row is None:
                return _error(404, "not_found", f"entity not found: {entity_id}")
            return ApiResponse(200, {"entity": _entity_payload(row)})
        try:
            entity = update_entity(
                session,
                entity_id,
                name=payload.get("name"),
                definition=payload.get("definition"),
                aliases=payload.get("aliases") if "aliases" in payload else None,
                profile=payload.get("profile") if "profile" in payload else None,
                status=payload.get("status"),
            )
        except ManualCanonError as exc:
            message = str(exc)
            code = "not_found" if message == "entity_not_found" else ("revision_conflict" if message == "entity_exists" else "invalid_payload")
            return _error(404 if code == "not_found" else (409 if code == "revision_conflict" else 422), code, message)
        return ApiResponse(200, {"entity": entity})
    if path == "/api/v1/relations" and method == "GET":
        return ApiResponse(200, _query_relations(session, query))
    if path == "/api/v1/relations" and method == "POST":
        try:
            relation = create_relation(
                session,
                from_name=payload.get("from", payload.get("from_name")),
                to_name=payload.get("to", payload.get("to_name")),
                from_entity_id=payload.get("from_entity_id", payload.get("subject_id")),
                to_entity_id=payload.get("to_entity_id", payload.get("object_id")),
                relation_type=str(payload.get("type", payload.get("relation_type", ""))),
                valid_from=payload.get("valid_from"),
                valid_to=payload.get("valid_to"),
                source_ref=payload.get("source_ref"),
                direction=payload.get("direction"),
                status=str(payload.get("status", "canon")),
                visibility=str(payload.get("visibility", "public")),
                source_type=str(payload.get("source_type", "author")),
                confidence=str(payload.get("confidence", "confirmed")),
            )
        except ManualCanonError as exc:
            message = str(exc)
            code = "not_found" if message == "entity_not_found" else ("revision_conflict" if message == "ambiguous_entity" else "invalid_payload")
            return _error(404 if code == "not_found" else (409 if code == "revision_conflict" else 422), code, message)
        return ApiResponse(201, {"relation": relation})
    if path == "/api/v1/story-settings/validate" and method == "POST":
        try:
            result = validate_story_settings(session, relation_ids=payload.get("relation_ids"))
        except (TypeError, ValueError) as exc:
            return _error(422, "invalid_payload", str(exc))
        return ApiResponse(200, result)
    if path == "/api/v1/story-settings/analyses" and method == "GET":
        return ApiResponse(200, {"analyses": list_story_analyses(session)})
    if path == "/api/v1/story-settings/analyses" and method == "POST":
        try:
            analysis, job = enqueue_story_analysis(session, idempotency_key=str(payload.get("idempotency_key", "")))
        except JobError as exc:
            code = "revision_conflict" if str(exc) == "idempotency_conflict" else "invalid_payload"
            return _error(409 if code == "revision_conflict" else 422, code, str(exc))
        return ApiResponse(202, {"analysis": analysis, "job": job})
    if path == "/api/v1/facts" and method == "POST":
        try:
            fact = create_fact(
                session,
                subject=str(payload.get("subject", "")),
                predicate=str(payload.get("predicate", "")),
                object_value=str(payload.get("object", "")),
                subject_entity_id=payload.get("subject_id", payload.get("subject_entity_id")),
                object_entity_id=payload.get("object_id", payload.get("object_entity_id")),
                valid_from=payload.get("valid_from"),
                valid_to=payload.get("valid_to"),
                source_ref=payload.get("source_ref"),
                status=str(payload.get("status", "proposed")),
            )
        except ManualCanonError as exc:
            code = "not_found" if str(exc) == "entity_not_found" else "invalid_payload"
            return _error(404 if code == "not_found" else 422, code, str(exc))
        return ApiResponse(201, {"fact": fact})
    if path == "/api/v1/settings/model" and method == "GET":
        try:
            settings = get_settings(session.project_id, session=session)
        except SecretStoreUnavailable as exc:
            return _error(503, "secret_store_unavailable", str(exc))
        return ApiResponse(200, {"settings": settings.public(secret_storage=model_secret_storage_name())})
    if path == "/api/v1/settings/model" and method == "PUT":
        try:
            settings = update_settings(session.project_id, base_url=payload.get("base_url"), model=payload.get("model"), api_key=payload.get("api_key"), clear_api_key=bool(payload.get("clear_api_key", False)), session=session)
        except SecretStoreUnavailable as exc:
            return _error(503, "secret_store_unavailable", str(exc))
        except (SettingsError, TypeError, ValueError) as exc:
            return _error(422, "invalid_payload", str(exc))
        return ApiResponse(200, {"settings": settings.public(secret_storage=model_secret_storage_name())})
    if path == "/api/v1/settings/model/test" and method == "POST":
        try:
            saved = get_settings(session.project_id, session=session)
            base_url = str(payload.get("base_url") or saved.base_url)
            model = str(payload.get("model") or saved.model)
            api_key = "" if payload.get("clear_api_key") else str(payload.get("api_key") or saved.api_key)
            provider = provider_for_values(base_url=base_url, model=model, api_key=api_key)
            result = provider.generate(ModelRequest(prompt="Reply with exactly: OK", output_mode="text", model=model, max_tokens=4))
        except ProviderUnavailable as exc:
            return _error(503, "provider_unavailable", str(exc))
        except ModelServiceError as exc:
            return _error(502, "provider_error", str(exc))
        return ApiResponse(200, {"ok": True, "provider": result.provider, "model": result.model, "message": "model connection succeeded"})
    if path == "/api/v1/settings/rag" and method == "GET":
        try:
            settings = get_rag_settings(session.project_id, session=session)
        except SecretStoreUnavailable as exc:
            return _error(503, "secret_store_unavailable", str(exc))
        return ApiResponse(200, {"settings": settings.public(secret_storage=secret_storage_name())})
    if path == "/api/v1/settings/rag" and method == "PUT":
        try:
            settings = update_rag_settings(
                session.project_id,
                enabled=payload.get("enabled"),
                mode=payload.get("mode"),
                profile=payload.get("profile"),
                model=payload.get("model"),
                dimensions=payload.get("dimensions"),
                base_url=payload.get("base_url"),
                model_path=payload.get("model_path"),
                reranker_model=payload.get("reranker_model"),
                api_key=payload.get("api_key"),
                clear_api_key=bool(payload.get("clear_api_key", False)),
                session=session,
            )
        except SecretStoreUnavailable as exc:
            return _error(503, "secret_store_unavailable", str(exc))
        except (RagSettingsError, TypeError, ValueError) as exc:
            return _error(422, "invalid_payload", str(exc))
        return ApiResponse(200, {"settings": settings.public(secret_storage=secret_storage_name())})
    if path == "/api/v1/settings/rag/test" and method == "POST":
        try:
            saved = get_rag_settings(session.project_id, session=session)
            values = {
                "enabled": payload.get("enabled", saved.enabled),
                "mode": payload.get("mode", saved.mode),
                "profile": payload.get("profile", saved.profile),
                "model": payload.get("model", saved.model),
                "dimensions": payload.get("dimensions", saved.dimensions),
                "base_url": payload.get("base_url", saved.base_url),
                "model_path": payload.get("model_path", saved.model_path),
                "reranker_model": payload.get("reranker_model", saved.reranker_model),
                "api_key": "" if payload.get("clear_api_key") else str(payload.get("api_key") or saved.api_key),
            }
            provider = rag_provider_for_values(values)
            result = provider.embed(["StoryOS RAG connection test"], task="document")
        except RagSettingsError as exc:
            return _error(422, "invalid_payload", str(exc))
        except (EmbeddingUnavailable, SecretStoreUnavailable) as exc:
            return _error(503, "embedding_unavailable", str(exc))
        except EmbeddingServiceError as exc:
            return _error(502, "embedding_error", str(exc))
        return ApiResponse(200, {"ok": True, "provider": result.provider, "model": result.model, "dimensions": result.dimensions, "message": "embedding connection succeeded"})
    if path == "/api/v1/settings/rag/reranker/test" and method == "POST":
        try:
            provider = reranker_for_values(payload)
            result = provider.rerank(RerankRequest(query="StoryOS RAG connection test", documents=({"id": "test", "text": "StoryOS RAG connection test"},), top_n=1))
        except RagSettingsError as exc:
            return _error(422, "invalid_payload", str(exc))
        except RerankerUnavailable as exc:
            return _error(503, "reranker_unavailable", str(exc))
        except RerankerServiceError as exc:
            return _error(502, "reranker_error", str(exc))
        return ApiResponse(200, {"ok": True, "provider": result.provider, "model": result.model, "message": "reranker connection succeeded"})
    if path == "/api/v1/rag/index" and method == "GET":
        return ApiResponse(200, {"index": get_embedding_index_status(session)})
    if path == "/api/v1/rag/index/rebuild" and method == "POST":
        try:
            chunker_version = str(payload.get("chunker_version", "v1"))
            index_generation = payload.get("index_generation")
            current_revision = session.refresh().workspace_revision
            idempotency_key = str(payload.get("idempotency_key") or f"rag-index-rebuild:{current_revision}:{chunker_version}:{index_generation or 'new'}")
            job = create_job(
                session,
                task="rag.index.rebuild",
                input={
                    "chunker_version": chunker_version,
                    "model_revision": str(payload.get("model_revision", "")),
                    "index_generation": index_generation,
                    "batch_size": int(payload.get("batch_size", 32)),
                    "requested_workspace_revision": current_revision,
                },
                idempotency_key=idempotency_key,
            )
        except (JobError, RagSettingsError, TypeError, ValueError) as exc:
            code = "idempotency_conflict" if str(exc) == "idempotency_conflict" else "invalid_payload"
            return _error(409 if code == "idempotency_conflict" else 422, code, str(exc))
        invalidate_embedding_index_status_cache(session)
        return ApiResponse(202, {"job": {"id": job.id, "task": job.task, "status": job.status, "input": job.input, "attempt": job.attempt}, "index": get_embedding_index_status(session)})
    if path == "/api/v1/chapters" and method == "GET":
        connection = session.connect()
        try:
            rows = connection.execute("SELECT id, title, pov, pov_entity_id, status, current_revision_id, display_order FROM chapters WHERE project_id = ? ORDER BY display_order", (session.project_id,)).fetchall()
        finally:
            connection.close()
        return ApiResponse(200, {"chapters": [dict(row) for row in rows]})
    if path == "/api/v1/chapters" and method == "POST":
        title = str(payload.get("title", "")).strip()
        if not title:
            return _error(422, "invalid_payload", "title is required")
        contract = payload.get("contract")
        if contract is None and any(key in payload for key in ("objective", "forbidden", "exit_state")):
            contract = {key: str(payload.get(key, "")) for key in ("objective", "forbidden", "exit_state")}
        try:
            chapter = create_chapter(session, title=title, pov=str(payload.get("pov", "")), pov_entity_id=payload.get("pov_entity_id"), body=str(payload.get("body", "")), contract=contract)
        except ManuscriptError as exc:
            code = "not_found" if str(exc) == "pov_entity_not_found" else "invalid_payload"
            return _error(404 if code == "not_found" else 422, code, str(exc))
        return ApiResponse(201, {"chapter": chapter})
    if path.startswith("/api/v1/chapters/") and path.endswith("/participants"):
        chapter_id = path[len("/api/v1/chapters/"):-len("/participants")].rstrip("/")
        if method == "GET":
            return ApiResponse(200, {"participants": list_chapter_participants(session, chapter_id)})
        if method == "POST":
            try:
                participant = add_chapter_participant(
                    session,
                    chapter_id,
                    entity_id=str(payload.get("entity_id", "")),
                    role=str(payload.get("role", "participant")),
                    status=str(payload.get("status", "active")),
                    source_ref=payload.get("source_ref"),
                )
            except ManuscriptError as exc:
                message = str(exc)
                code = "not_found" if message in {"chapter_not_found", "participant_entity_not_found"} else ("revision_conflict" if message == "participant_exists" else "invalid_payload")
                return _error(404 if code == "not_found" else (409 if code == "revision_conflict" else 422), code, message)
            return ApiResponse(201, {"participant": participant})
        return _error(405, "method_not_allowed", "participants route only supports GET and POST")
    if path == "/api/v1/imports/preview" and method == "POST":
        try:
            if "content_base64" in payload:
                raw = base64.b64decode(str(payload["content_base64"]), validate=True)
            elif "content" in payload:
                raw = str(payload["content"]).encode("utf-8")
            else:
                return _error(422, "invalid_payload", "content or content_base64 is required")
            preview = preview_text(raw, encoding=payload.get("encoding"), split_pattern=payload.get("split_pattern"))
        except (ValueError, TextImportError) as exc:
            return _error(422, "invalid_source", str(exc))
        import_id = record_preview(session, preview)
        return ApiResponse(200, {"import_id": import_id, "preview": preview.as_dict()})
    if path.startswith("/api/v1/imports/") and method == "GET":
        import_id = path[len("/api/v1/imports/"):].rstrip("/")
        connection = session.connect()
        try:
            row = connection.execute(
                "SELECT source_sha256, report_json, created_at FROM legacy_imports WHERE import_id = ? AND project_id = ?",
                (import_id, session.project_id),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return _error(404, "not_found", "import_not_found")
        try:
            report = json.loads(row[1])
        except json.JSONDecodeError:
            return _error(500, "invalid_source", "stored import preview is invalid")
        return ApiResponse(200, {"import_id": import_id, "source_sha256": row[0], "status": report.get("status", "preview"), "preview": report.get("preview", {}), "result": json.loads(report["result_json"]) if report.get("result_json") else None, "created_at": row[2]})
    if path.startswith("/api/v1/imports/") and path.endswith("/apply") and method == "POST":
        import_id = path[len("/api/v1/imports/"):-len("/apply")].rstrip("/")
        try:
            result = apply_preview(
                session,
                import_id,
                selected_ordinals=payload.get("selected_ordinals"),
                idempotency_key=str(payload.get("idempotency_key", "")),
            )
        except ValueError as exc:
            code = str(exc)
            if code == "import_not_found":
                return _error(404, "not_found", code)
            if code == "import_not_applicable":
                return _error(422, "invalid_payload", code)
            if code == "idempotency_conflict":
                return _error(409, "revision_conflict", code)
            if code == "invalid_selected_ordinals":
                return _error(422, "invalid_payload", code)
            return _error(422, "invalid_payload", code)
        return ApiResponse(201, {"result": result})
    if path == "/api/v1/search" and method == "GET":
        try:
            limit = int(query.get("limit", "50"))
        except ValueError:
            return _error(422, "invalid_payload", "limit must be an integer")
        return ApiResponse(200, {"hits": search(session, query.get("q", ""), scope=query.get("scope", "author"), chapter_id=query.get("chapter_id"), limit=limit)})
    if path == "/api/v1/jobs" and method == "POST":
        try:
            job = create_job(session, task=str(payload.get("task", "")), input=dict(payload.get("input", {})), idempotency_key=str(payload.get("idempotency_key", "")))
        except (JobError, TypeError, ValueError) as exc:
            code = "revision_conflict" if str(exc) == "idempotency_conflict" else "invalid_payload"
            return _error(409 if code == "revision_conflict" else 422, code, str(exc))
        return ApiResponse(202, {"job": {"id": job.id, "task": job.task, "status": job.status, "input": job.input, "attempt": job.attempt}})
    if path == "/api/v1/proposals" and method == "GET":
        return ApiResponse(200, {"proposals": list_proposals(session, status=query.get("status"))})
    if path == "/api/v1/proposals" and method == "POST":
        try:
            proposal = create_proposal(session, proposal_type=str(payload.get("proposal_type", "")), payload=dict(payload.get("payload", {})), input_revision=payload.get("input_revision"), source=dict(payload.get("source", {})))
        except (ProposalError, TypeError, ValueError) as exc:
            message = str(exc)
            if message.startswith("unsupported_proposal_type"):
                return _error(422, "unsupported_proposal_type", message)
            if message == "input_revision_not_found":
                return _error(409, "proposal_stale", message)
            if message == "entity_not_found":
                return _error(404, "not_found", message)
            return _error(422, "invalid_payload", message)
        return ApiResponse(201, {"proposal": proposal})
    if path.startswith("/api/v1/proposals/") and path.endswith("/reject") and method == "POST":
        proposal_id = path[len("/api/v1/proposals/"):-len("/reject")].rstrip("/")
        try:
            result = reject_proposal(session, proposal_id, str(payload.get("reason", "")))
        except ProposalError as exc:
            message = str(exc); return _error(404 if message == "proposal_not_found" else 409, "not_found" if message == "proposal_not_found" else "proposal_stale", message)
        return ApiResponse(200, {"proposal": result})
    if path == "/api/v1/audits" and method == "POST":
        try:
            revision_id = str(payload.get("chapter_revision_id", ""))
            selected = list(payload.get("selected_proposal_ids", []))
            if bool(payload.get("run_rules", False)):
                result = run_chapter_review(session, chapter_revision_id=revision_id, selected_proposal_ids=selected)
            else:
                result = record_audit(session, revision_id, selected_proposal_ids=selected, report=dict(payload.get("report", {})))
        except DiagnosticError as exc:
            message = str(exc)
            return _error(409 if message.startswith(("revision_", "proposal_")) else 422, "review_stale" if message.startswith("revision_") else ("proposal_stale" if message.startswith("proposal_") else "invalid_payload"), message)
        except (CommitError, TypeError, ValueError) as exc:
            return _error(422, "invalid_payload", str(exc))
        return ApiResponse(201, {"audit": result})
    if path.startswith("/api/v1/findings/") and path.endswith("/waivers") and method == "POST":
        finding_id = path[len("/api/v1/findings/"):-len("/waivers")].rstrip("/")
        try:
            waiver = add_waiver(session, finding_id=finding_id, scope=str(payload.get("scope", "chapter")), reason=str(payload.get("reason", "")))
        except DiagnosticError as exc:
            message = str(exc)
            if message == "finding_not_found":
                return _error(404, "not_found", message)
            if message == "waiver_stale":
                return _error(409, "waiver_stale", message)
            return _error(422, "invalid_payload", message)
        return ApiResponse(201, {"waiver": waiver})
    if path.startswith("/api/v1/audits/") and path.endswith("/findings") and method == "POST":
        audit_id = path[len("/api/v1/audits/"):-len("/findings")].rstrip("/")
        try:
            finding = create_finding(session, audit_id=audit_id, rule_id=str(payload.get("rule_id", "")), rule_version=str(payload.get("rule_version", "1")), severity=str(payload.get("severity", "warning")), message=str(payload.get("message", "")), source=dict(payload.get("source", {})))
        except (DiagnosticError, TypeError, ValueError) as exc:
            return _error(404 if str(exc) == "audit_not_found" else 422, "not_found" if str(exc) == "audit_not_found" else "invalid_payload", str(exc))
        return ApiResponse(201, {"finding": finding})
    if path.startswith("/api/v1/audits/") and method == "GET":
        audit_id = path[len("/api/v1/audits/"):]
        connection = session.connect()
        try:
            row = connection.execute("SELECT id, input_fingerprint, report_json, status FROM audit_reports WHERE id = ? AND project_id = ?", (audit_id, session.project_id)).fetchone()
        finally:
            connection.close()
        if row is None:
            return _error(404, "not_found", f"audit not found: {audit_id}")
        return ApiResponse(200, {"audit": {"id": row[0], "input_fingerprint": row[1], "report": json.loads(row[2]), "status": row[3]}})
    if path == "/api/v1/commits" and method == "POST":
        try:
            request = CommitRequest(chapter_id=str(payload["chapter_id"]), chapter_revision_id=str(payload["chapter_revision_id"]), audit_id=str(payload["audit_id"]), selected_proposal_ids=tuple(payload.get("selected_proposal_ids", [])), expected_workspace_revision=int(payload["expected_workspace_revision"]), idempotency_key=str(payload["idempotency_key"]))
            commit = commit_chapter(session, request)
        except AuditStaleError as exc:
            return _error(409, "audit_stale", str(exc))
        except (CommitError, KeyError, TypeError, ValueError) as exc:
            message = str(exc)
            if message.startswith("audit_unverified"):
                code = "audit_unverified"
            elif message.startswith("audit_blocked"):
                code = "audit_blocked"
            elif message.startswith("proposal_stale"):
                code = "proposal_stale"
            elif message.startswith("revision_conflict"):
                code = "revision_conflict"
            elif message.startswith("duplicate_proposal"):
                code = "duplicate_proposal"
            elif message.startswith("unsupported_proposal_type"):
                code = "unsupported_proposal_type"
            elif message.startswith("relation_entity_not_found"):
                code = "relation_entity_not_found"
            else:
                code = "invalid_payload"
            return _error(409 if code in {"audit_unverified", "audit_blocked", "proposal_stale", "revision_conflict", "relation_entity_not_found"} else 422, code, message)
        return ApiResponse(201, {"commit": commit})
    if path == "/api/v1/versions" and method == "GET":
        connection = session.connect()
        try:
            commits = [dict(row) for row in connection.execute("SELECT id, parent_commit_id, commit_json FROM canon_commits WHERE project_id = ? ORDER BY rowid DESC LIMIT 200", (session.project_id,)).fetchall()]
            checkpoints = [dict(row) for row in connection.execute("SELECT id, restored_from, state_json, created_at FROM checkpoints WHERE project_id = ? ORDER BY created_at DESC LIMIT 200", (session.project_id,)).fetchall()]
        finally:
            connection.close()
        for row in commits: row["commit"] = json.loads(row.pop("commit_json"))
        for row in checkpoints: row["state"] = json.loads(row.pop("state_json"))
        return ApiResponse(200, {"commits": commits, "checkpoints": checkpoints})
    if path.startswith("/api/v1/versions/") and path.endswith("/diff") and method == "GET":
        version_id = path[len("/api/v1/versions/"):-len("/diff")].rstrip("/")
        try:
            result = diff_version(session, version_id, max_chars=int(query.get("max_chars", "100000")))
        except ValueError as exc:
            return _error(404 if str(exc) == "version_not_found" else 422, "not_found" if str(exc) == "version_not_found" else "invalid_payload", str(exc))
        return ApiResponse(200, result)
    if path.startswith("/api/v1/versions/") and path.endswith("/restore") and method == "POST":
        version_id = path[len("/api/v1/versions/"):-len("/restore")].rstrip("/")
        try:
            restored = restore_checkpoint(session, version_id, expected_workspace_revision=int(payload["expected_workspace_revision"]), idempotency_key=str(payload["idempotency_key"]))
        except (ValueError, KeyError, TypeError) as exc:
            message = str(exc); code = "revision_conflict" if message.startswith("revision_conflict") else "invalid_payload"
            return _error(409 if code == "revision_conflict" else 422, code, message)
        return ApiResponse(201, {"commit": restored})
    if path == "/api/v1/exports" and method == "POST":
        kind = str(payload.get("kind", "manuscript"))
        try:
            artifact = backup_artifact(session) if kind == "backup" else export_manuscript(session, format=str(payload.get("format", "markdown")))
        except (ValueError, OSError) as exc:
            return _error(422, "invalid_payload", str(exc))
        return ApiResponse(202, {"artifact": artifact})
    if path == "/api/v1/backups/restore" and method == "POST":
        try:
            restored = restore_project_backup(session, artifact_id=str(payload["artifact_id"]), target_name=str(payload["target_name"]))
        except (BackupError, KeyError, TypeError, ValueError) as exc:
            message = str(exc)
            code = "backup_not_found" if message in {"backup artifact not found", "backup file not found"} else ("invalid_restore_target" if message.startswith("invalid restore target") or "escapes" in message else "restore_failed")
            return _error(404 if code == "backup_not_found" else 422, code, message)
        return ApiResponse(201, {"restore": restored})
    if path == "/api/v1/graph" and method == "GET":
        try:
            result = query_graph(session, focus_id=query.get("focus_id"), hops=int(query.get("hops", "2")), limit=int(query.get("limit", "100")))
        except ValueError:
            return _error(422, "invalid_payload", "hops and limit must be integers")
        return ApiResponse(200, result)
    if path == "/api/v1/threads" and method == "GET":
        return ApiResponse(200, {"threads": list_threads(session)})
    if path == "/api/v1/threads" and method == "POST":
        if not isinstance(payload.get("payload"), dict):
            return _error(422, "invalid_payload", "payload is required")
        try:
            thread = create_thread(session, payload["payload"])
        except ValueError as exc:
            return _error(404 if str(exc) == "thread_entity_not_found" else 422, "not_found" if str(exc) == "thread_entity_not_found" else "invalid_payload", str(exc))
        return ApiResponse(201, {"thread": thread})
    if path == "/api/v1/narrative/sessions" and method == "POST":
        try:
            generation = create_generation_session(
                session,
                chapter_id=str(payload.get("chapter_id", "")),
                card_set_id=str(payload.get("card_set_id", "")),
                mode=str(payload.get("mode", "direction")),
            )
        except NarrativeError as exc:
            message = str(exc)
            code = "generation_stale" if message == "generation_stale" else ("not_found" if message in {"chapter_not_found", "card_set_not_found"} else "invalid_payload")
            return _error(409 if code == "generation_stale" else (404 if code == "not_found" else 422), code, message)
        return ApiResponse(201, {"session": generation})
    if path.startswith("/api/v1/narrative/sessions/"):
        tail = path[len("/api/v1/narrative/sessions/"):]
        if tail.endswith("/directions") and method == "POST":
            generation_id = tail[:-len("/directions")].rstrip("/")
            if "options" not in payload:
                try:
                    job = enqueue_direction_job(session, generation_id, idempotency_key=str(payload.get("idempotency_key", "")))
                except NarrativeApplyError as exc:
                    message = str(exc)
                    code = "revision_conflict" if message == "idempotency_conflict" else ("generation_stale" if message == "generation_stale" else ("not_found" if message in {"generation_not_found", "card_set_not_found", "chapter_not_found"} else "invalid_payload"))
                    return _error(409 if code in {"revision_conflict", "generation_stale"} else (404 if code == "not_found" else 422), code, message)
                return ApiResponse(202, {"job": job})
            try:
                directions = save_direction_options(session, generation_id, output=payload, model_call_id=payload.get("model_call_id"))
            except (NarrativeError, TypeError, ValueError) as exc:
                message = str(exc)
                code = "generation_stale" if message == "generation_stale" else ("not_found" if message == "generation_not_found" else "invalid_payload")
                return _error(409 if code == "generation_stale" else (404 if code == "not_found" else 422), code, message)
            return ApiResponse(200, {"directions": directions})
        if tail.endswith("/decision") and method == "POST":
            generation_id = tail[:-len("/decision")].rstrip("/")
            try:
                decision = record_direction_decision(
                    session,
                    generation_id,
                    selected_ids=list(payload.get("selected_ids", [])),
                    locked_beats=list(payload.get("locked_beats", [])),
                    merged_payload=payload.get("merged_payload"),
                )
            except (NarrativeError, TypeError, ValueError) as exc:
                message = str(exc)
                code = "generation_stale" if message == "generation_stale" else ("not_found" if message == "generation_not_found" else "invalid_payload")
                return _error(409 if code == "generation_stale" else (404 if code == "not_found" else 422), code, message)
            return ApiResponse(200, {"decision": decision})
        if tail.endswith("/outline") and method == "POST":
            generation_id = tail[:-len("/outline")].rstrip("/")
            try:
                job = enqueue_outline_job(session, generation_id, str(payload.get("decision_id", "")), idempotency_key=str(payload.get("idempotency_key", "")))
            except NarrativeApplyError as exc:
                message = str(exc)
                code = "revision_conflict" if message == "idempotency_conflict" else ("generation_stale" if message == "generation_stale" else ("not_found" if message == "generation_not_found" else "invalid_payload"))
                return _error(409 if code in {"revision_conflict", "generation_stale"} else (404 if code == "not_found" else 422), code, message)
            return ApiResponse(202, {"job": job})
        if tail.endswith("/draft") and method == "POST":
            generation_id = tail[:-len("/draft")].rstrip("/")
            try:
                job = enqueue_draft_job(session, generation_id, str(payload.get("draft_run_id", "")), idempotency_key=str(payload.get("idempotency_key", "")))
            except NarrativeApplyError as exc:
                message = str(exc)
                code = "generation_stale" if message == "generation_stale" else ("not_found" if message in {"generation_not_found", "draft_not_found", "chapter_not_found"} else "invalid_payload")
                return _error(409 if code == "generation_stale" else (404 if code == "not_found" else 422), code, message)
            return ApiResponse(202, {"job": job})
        if tail.endswith("/audit") and method == "POST":
            generation_id = tail[:-len("/audit")].rstrip("/")
            try:
                job = enqueue_audit_job(session, generation_id, str(payload.get("draft_run_id", "")), idempotency_key=str(payload.get("idempotency_key", "")))
            except NarrativeApplyError as exc:
                message = str(exc)
                code = "generation_stale" if message == "generation_stale" else ("not_found" if message in {"generation_not_found", "draft_not_found", "chapter_not_found"} else "invalid_payload")
                return _error(409 if code == "generation_stale" else (404 if code == "not_found" else 422), code, message)
            return ApiResponse(202, {"job": job})
        if method == "GET":
            generation = get_generation_session(session, tail)
            if generation is None:
                return _error(404, "not_found", f"generation session not found: {tail}")
            return ApiResponse(200, {"session": generation})
    if path.startswith("/api/v1/narrative/drafts/") and path.endswith("/apply") and method == "POST":
        draft_run_id = path[len("/api/v1/narrative/drafts/"):-len("/apply")].rstrip("/")
        try:
            result = apply_narrative_draft(
                session,
                draft_run_id=draft_run_id,
                expected_revision_id=str(payload.get("expected_revision_id", "")),
                idempotency_key=str(payload.get("idempotency_key", "")),
            )
        except NarrativeApplyError as exc:
            message = str(exc)
            code = "generation_stale" if message == "generation_stale" else ("revision_conflict" if message == "idempotency_conflict" else ("not_found" if message in {"draft_not_found", "chapter_not_found"} else "invalid_payload"))
            return _error(409 if code in {"generation_stale", "revision_conflict"} else (404 if code == "not_found" else 422), code, message)
        return ApiResponse(201, result)
    if path == "/api/v1/card-sets" and method == "POST":
        try:
            card_set = draw_card_set(
                session,
                chapter_id=str(payload.get("chapter_id", "")),
                expected_revision_id=str(payload.get("expected_revision_id", "")),
                count=payload.get("count", 3),
                seed=payload.get("seed"),
                locked_card_ids=tuple(str(value) for value in payload.get("locked_card_ids", ())),
            )
        except (CardError, TypeError, ValueError) as exc:
            message = str(exc)
            code = "card_stale" if message == "card_stale" else "invalid_payload"
            return _error(409 if code == "card_stale" else 422, code, message)
        return ApiResponse(201, {"card_set": card_set})
    if path.startswith("/api/v1/card-sets/"):
        tail = path[len("/api/v1/card-sets/"):]
        if tail.endswith("/lock") and method == "POST":
            card_path = tail[:-len("/lock")].rstrip("/")
            if "/cards/" not in card_path:
                return _error(404, "not_found", "card route not found")
            card_set_id, card_id = card_path.split("/cards/", 1)
            try:
                card_set = set_card_lock(session, card_set_id=card_set_id, card_id=card_id, locked=payload.get("locked"))
            except CardError as exc:
                message = str(exc)
                code = "not_found" if message in {"card_not_found", "card_set_not_found"} else "invalid_payload"
                return _error(404 if code == "not_found" else 422, code, message)
            return ApiResponse(200, {"card_set": card_set})
        if tail.endswith("/replace") and method == "POST":
            card_path = tail[:-len("/replace")].rstrip("/")
            if "/cards/" not in card_path:
                return _error(404, "not_found", "card route not found")
            card_set_id, card_id = card_path.split("/cards/", 1)
            try:
                card_set = replace_card(session, card_set_id=card_set_id, card_id=card_id, seed=payload.get("seed"))
            except (CardError, TypeError, ValueError) as exc:
                message = str(exc)
                if message == "card_stale":
                    return _error(409, "card_stale", message)
                code = "not_found" if message in {"card_not_found", "card_set_not_found", "chapter_not_found"} else "invalid_payload"
                return _error(404 if code == "not_found" else 422, code, message)
            return ApiResponse(200, {"card_set": card_set})
        if method == "GET":
            card_set = get_card_set(session, tail)
            if card_set is None:
                return _error(404, "not_found", f"card set not found: {tail}")
            return ApiResponse(200, {"card_set": card_set})
    if path.startswith("/api/v1/entities/") and path.endswith("/references") and method == "GET":
        entity_id = path[len("/api/v1/entities/"):-len("/references")].rstrip("/")
        references = _entity_references(session, entity_id, query.get("chapter_revision_id"))
        if references is None:
            return _error(404, "not_found", f"entity not found: {entity_id}")
        return ApiResponse(200, references)
    if path.startswith("/api/v1/artifacts/") and path.endswith("/meta") and method == "GET":
        artifact_id = path[len("/api/v1/artifacts/"):-len("/meta")].rstrip("/")
        connection = session.connect()
        try:
            row = connection.execute("SELECT id, kind, path, sha256, size, created_at FROM artifacts WHERE id = ? AND project_id = ?", (artifact_id, session.project_id)).fetchone()
        finally:
            connection.close()
        if row is None:
            return _error(404, "not_found", f"artifact not found: {artifact_id}")
        return ApiResponse(200, {"artifact": {"id": row[0], "kind": row[1], "sha256": row[3], "size": row[4], "created_at": row[5]}})
    if path.startswith("/api/v1/artifacts/") and method == "GET":
        artifact_id = path[len("/api/v1/artifacts/"):]
        connection = session.connect()
        try:
            row = connection.execute("SELECT id, kind, path, sha256, size, created_at FROM artifacts WHERE id = ? AND project_id = ?", (artifact_id, session.project_id)).fetchone()
        finally:
            connection.close()
        if row is None:
            return _error(404, "not_found", f"artifact not found: {artifact_id}")
        return ApiResponse(200, {"artifact": {"id": row[0], "kind": row[1], "sha256": row[3], "size": row[4], "created_at": row[5]}})
    if path == "/api/v1/candidates" and method == "GET":
        return ApiResponse(200, {"candidates": list_candidates(session, chapter_id=query.get("chapter_id"))})
    if path == "/api/v1/candidates" and method == "POST":
        try:
            batch = create_candidate_batch(session, chapter_id=str(payload.get("chapter_id", "")), expected_revision_id=str(payload.get("expected_revision_id", "")), candidates=list(payload.get("candidates", [])))
        except (CandidateError, TypeError, ValueError) as exc:
            message = str(exc); code = "candidate_stale" if message == "candidate_stale" else "invalid_payload"
            return _error(409 if code == "candidate_stale" else 422, code, message)
        return ApiResponse(201, {"batch": batch})
    if path.startswith("/api/v1/candidates/") and path.endswith("/reject") and method == "POST":
        candidate_id = path[len("/api/v1/candidates/"):-len("/reject")].rstrip("/")
        try:
            result = reject_candidate(session, candidate_id=candidate_id, reason=str(payload.get("reason", "")))
        except CandidateError as exc:
            message = str(exc); code = "not_found" if message == "candidate_not_found" else "invalid_payload"
            return _error(404 if code == "not_found" else 409, code, message)
        return ApiResponse(200, {"candidate": result})
    if path.startswith("/api/v1/candidates/") and path.endswith("/apply") and method == "POST":
        candidate_id = path[len("/api/v1/candidates/"):-len("/apply")].rstrip("/")
        try:
            result = apply_candidate(session, candidate_id=candidate_id, expected_revision_id=str(payload.get("expected_revision_id", "")), selection=dict(payload.get("selection", {})), idempotency_key=str(payload.get("idempotency_key", "")))
        except (CandidateError, TypeError, ValueError) as exc:
            message = str(exc); code = "candidate_stale" if message == "candidate_stale" else ("revision_conflict" if message == "idempotency_conflict" else "invalid_payload")
            return _error(409 if code in {"candidate_stale", "revision_conflict"} else 422, code, message)
        return ApiResponse(200, result)
    if path.startswith("/api/v1/jobs/"):
        tail = path[len("/api/v1/jobs/"):]
        if tail.endswith("/events") and method == "GET":
            job_id = tail[:-len("/events")].rstrip("/")
            if get_job(session, job_id) is None:
                return _error(404, "not_found", f"job not found: {job_id}")
            try:
                after = int(query.get("after", "0"))
            except ValueError:
                return _error(422, "invalid_payload", "after must be an integer")
            return ApiResponse(200, {"events": list_events(session, job_id, after=after)})
        if tail.endswith("/cancel") and method == "POST":
            job_id = tail[:-len("/cancel")].rstrip("/")
            try:
                job = cancel_job(session, job_id)
            except JobError as exc:
                return _error(404 if str(exc) == "job_not_found" else 422, "not_found" if str(exc) == "job_not_found" else "invalid_payload", str(exc))
            return ApiResponse(200, {"job": {"id": job.id, "status": job.status, "attempt": job.attempt}})
        if tail.endswith("/retry") and method == "POST":
            job_id = tail[:-len("/retry")].rstrip("/")
            try:
                job = retry_job(session, job_id, idempotency_key=str(payload.get("idempotency_key", "")))
            except JobError as exc:
                message = str(exc); code = "outcome_unknown" if message.startswith("outcome_unknown") else "invalid_payload"
                return _error(409 if code == "outcome_unknown" else 422, code, message)
            return ApiResponse(202, {"job": {"id": job.id, "status": job.status, "attempt": job.attempt}})
        if method == "GET":
            job = get_job(session, tail)
            if job is None:
                return _error(404, "not_found", f"job not found: {tail}")
            return ApiResponse(200, {"job": {"id": job.id, "task": job.task, "status": job.status, "input": job.input, "attempt": job.attempt, "result": job.result, "error": job.error}})
    if path.startswith("/api/v1/chapters/"):
        tail = path[len("/api/v1/chapters/"):]
        if tail.endswith("/contract"):
            chapter_id = tail[:-len("/contract")].rstrip("/")
            if method == "GET":
                if _chapter(session, chapter_id) is None:
                    return _error(404, "not_found", f"chapter not found: {chapter_id}")
                return ApiResponse(200, {"contract_revision": get_contract(session, chapter_id)})
            if method == "PUT":
                if "contract" not in payload:
                    return _error(422, "invalid_payload", "contract is required")
                try:
                    revision = save_contract(session, chapter_id, payload.get("expected_contract_revision_id"), payload["contract"])
                except ManuscriptError as exc:
                    code = "contract_revision_conflict" if str(exc).startswith("contract_revision_conflict") else "invalid_payload"
                    return _error(409 if code.endswith("conflict") else 422, code, str(exc))
                return ApiResponse(200, {"contract_revision": revision})
            return _error(405, "method_not_allowed", "contract route only supports GET and PUT")
        chapter_id = tail
        current = _chapter(session, chapter_id)
        if current is None:
            return _error(404, "not_found", f"chapter not found: {chapter_id}")
        if method == "GET":
            return ApiResponse(200, {"chapter": current})
        if method == "PUT":
            expected = str(payload.get("expected_revision_id", ""))
            if not expected:
                return _error(422, "invalid_payload", "expected_revision_id is required")
            try:
                revision = save_chapter(
                    session,
                    chapter_id,
                    expected,
                    str(payload.get("body", "")),
                    title=payload.get("title"),
                    pov=payload.get("pov"),
                    pov_entity_id=payload.get("pov_entity_id") if "pov_entity_id" in payload else None,
                    contract=payload.get("contract"),
                    expected_contract_revision_id=payload.get("expected_contract_revision_id"),
                )
            except ManuscriptError as exc:
                if str(exc).startswith("revision_conflict"):
                    return _error(409, "revision_conflict", str(exc))
                if str(exc).startswith("contract_revision_conflict"):
                    return _error(409, "contract_revision_conflict", str(exc))
                if str(exc) in {"pov_entity_not_found", "pov_entity_invalid_type"}:
                    return _error(404 if str(exc) == "pov_entity_not_found" else 422, "not_found" if str(exc) == "pov_entity_not_found" else "invalid_payload", str(exc))
                return _error(422, "invalid_payload", str(exc))
            return ApiResponse(200, {"revision": revision})
    return _error(404, "not_found", "route not found")
