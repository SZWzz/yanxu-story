"""Story knowledge records, scope, graph and commit HTTP routes."""

from __future__ import annotations

from typing import Callable, Mapping

from fastapi import APIRouter, Header, HTTPException
from pydantic import ValidationError

from ...bootstrap.runtime import current_runtime
from ...http.errors import story_http_error, workflow_http_error
from ...http.story_json_budget import StoryRecordBudgetRoute
from ...project_context import (
    context_for_runtime,
    existing_context_for_runtime,
    notes_dir_for_runtime,
    story_store_for_runtime,
)
from ...story_knowledge import (
    delete_story_record,
    sync_story_record,
    update_story_relationship_record,
)
from ...story_write_coordinator import commit_record_change
from ...story_review import ReviewError, ReviewService
from ... import story_world_rule_sync
from ...story_entity_kind_catalog import (
    can_create_story_entity,
    get_story_entity_kind_definition,
    list_story_entity_type_definitions,
)
from ...story_character_profile_sync import update_story_character_profile_record
from ...story_world_rule_profile_sync import update_story_world_rule_profile_record
from ...story_world_profile_sync import update_story_world_profile_record
from ...story_organization_profile_sync import update_story_organization_profile_record
from ...story_faction_profile_sync import update_story_faction_profile_record
from ...story_place_profile_sync import update_story_place_profile_record
from ...story_term_profile_sync import update_story_term_profile_record
from ...story_object_profile_sync import update_story_object_profile_record
from ...story_state import (
    StoryRevisionError,
    StoryStateError,
)
from ...story_timeline_projection import project_entity_timeline

api_router = APIRouter(route_class=StoryRecordBudgetRoute)


def get_story_store(project_id: str | None = None):
    """Resolve one project store through the active app's vault registry."""

    return story_store_for_runtime(current_runtime(), project_id)


def get_project_context(project_id: str | None = None):
    """Resolve a project context through the active app runtime."""

    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve notes only for a known project in the active runtime."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def _runtime_project_id() -> str:
    return current_runtime().project_id


def _page_rows(
    load_rows: Callable[..., list[dict]],
    *args: object,
    limit: int,
    offset: int,
    **filters: object,
) -> tuple[list[dict], dict[str, object]]:
    if not isinstance(limit, int) or not 1 <= limit <= 200:
        raise StoryStateError("limit must be between 1 and 200")
    if not isinstance(offset, int) or offset < 0:
        raise StoryStateError("offset must be a non-negative integer")
    rows = load_rows(*args, **filters, limit=limit, offset=offset)
    has_more = len(rows) == limit and bool(
        load_rows(*args, **filters, limit=1, offset=offset + len(rows))
    )
    return rows, {
        "has_more": has_more,
        "page": {"limit": limit, "offset": offset},
    }


def _reject_caller_revision(data: dict) -> None:
    if "revision_id" in data:
        raise StoryRevisionError(
            "revision_id_is_server_managed", "revision_id is assigned by the server"
        )


def get_story_review(project_id: str | None = None) -> ReviewService:
    context = get_project_context(project_id)
    return ReviewService(
        context.story_store,
        notes_root=get_project_notes_dir(project_id, create=True),
    )


@api_router.get("/story/entity-types", tags=["Story"])
async def list_story_entity_types():
    return {"entity_types": list_story_entity_type_definitions()}


@api_router.get("/story/entities", tags=["Story"])
async def list_story_entities(
    kind: str | None = None,
    q: str | None = None,
    status: str | None = "active",
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        effective_status = None if status == "all" else status
        entities, page = _page_rows(
            store.list_entities,
            kind=kind,
            query=q,
            status=effective_status,
            limit=limit,
            offset=offset,
        )
        return {
            "entities": entities,
            "options": store.list_entity_options(
                kind=kind, query=q, status=effective_status, limit=limit, offset=offset
            ),
            **page,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}", tags=["Story"])
async def get_story_entity(entity_id: str, project_id: str | None = None):
    try:
        entity = get_story_store(project_id).get_entity(entity_id)
        if entity is None:
            raise HTTPException(status_code=404, detail="entity not found")
        return entity
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/relation-types", tags=["Story"])
async def list_story_relation_types(project_id: str | None = None):
    try:
        return {"relation_types": get_story_store(project_id).list_relation_types()}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/world-owner", tags=["Story"])
async def get_story_world_rule_owner(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_world_rule_owner(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/world-owner", tags=["Story"])
async def update_story_world_rule_owner(
    entity_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        owner_world_id = payload.get("owner_world_id")
        if set(payload) - {"owner_world_id"}:
            raise StoryStateError("unsupported world-rule owner fields")
        return story_world_rule_sync.update_story_world_rule_owner_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            owner_world_id,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/profile", tags=["Story"])
async def get_story_character_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_character_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/timeline", tags=["Story"])
async def get_story_entity_timeline(
    entity_id: str,
    position_id: str,
    project_id: str | None = None,
):
    try:
        return project_entity_timeline(
            get_story_store(project_id), entity_id, position_id
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/engine-state", tags=["Story"])
async def get_story_entity_engine_state(
    entity_id: str,
    position_id: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    project_id: str | None = None,
):
    """Author-facing entry to the shared, bounded Story Engine query service."""
    from ...story_engine_queries import StoryEngineQueryError, StoryEngineQueryService

    try:
        return StoryEngineQueryService(get_story_store(project_id)).query_state(
            entity_id, position_id=position_id, limit=limit, cursor=cursor
        )
    except StoryEngineQueryError as exc:
        status_code = 404 if exc.code == "reference_not_found" else 400
        raise HTTPException(
            status_code=status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/changesets", tags=["Story"])
async def stage_story_changeset(
    data: dict,
    project_id: str | None = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """Stage one strict Story ChangeSet candidate through the shared simulator."""
    from ...agent_tool_schemas import StageStoryChangesetArgs
    from ...story_engine_changes import SCHEMA_VERSION, StoryEngineChangeError, StoryEngineChangeService
    from ...story_engine_queries import StoryQueryScope

    clean_key = str(idempotency_key or "").strip()
    if not clean_key or len(clean_key) > 180:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_request", "message": "Idempotency-Key is required and must be at most 180 characters"},
        )
    try:
        args = StageStoryChangesetArgs.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_request", "message": str(exc)},
        ) from exc
    try:
        store = get_story_store(project_id)
        scope = StoryQueryScope(project_id=store.project_id, mode="author")
        if args.workflow_run_id is not None and args.workflow_batch_id is not None:
            from ...story_material_workflows import StoryMaterialWorkflowError, StoryMaterialWorkflowService

            workflow_session = f"http:{clean_key}"
            scoped = StoryQueryScope(
                project_id=store.project_id,
                session_id=workflow_session,
                mode="author",
            )
            try:
                staged = StoryMaterialWorkflowService(
                    store, notes_root=get_project_notes_dir(project_id)
                ).stage_changeset(
                    args.workflow_run_id,
                    args.workflow_batch_id,
                    {"schema_version": SCHEMA_VERSION, "actions": args.actions},
                    actor="author:http",
                    session_id=workflow_session,
                    scope=scoped,
                )
            except StoryMaterialWorkflowError as exc:
                raise HTTPException(
                    status_code=exc.status,
                    detail={"code": exc.code, "message": exc.message},
                ) from exc
            return {
                **staged,
                "project_id": store.project_id,
                "message": "已暂存为本章的变化候选；正典未修改，等待作者决定。",
            }
        staged = StoryEngineChangeService(
            store, get_project_notes_dir(project_id)
        ).stage(
            {"schema_version": SCHEMA_VERSION, "actions": args.actions},
            idempotency_key=f"author:http:{clean_key}",
            operation_id=f"author:http:{clean_key}",
            scope=scope,
            intent_category="candidate",
            actor="author:http",
        )
        return {
            **staged,
            "project_id": store.project_id,
            "message": "已暂存为一份故事变更候选；正典未修改。作者采用后才会写入并记录一个 Story Commit。",
        }
    except StoryEngineChangeError as exc:
        status_code = 409 if exc.code in {"validation_expired", "version_conflict", "operation_id_conflict"} else 400
        raise HTTPException(
            status_code=status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/proposals/{proposal_id}/validate", tags=["Story"])
async def validate_story_changeset(proposal_id: str, project_id: str | None = None):
    """Recompute a pending ChangeSet under its frozen, server-owned scope."""
    from ...story_engine_apply import StoryEngineApplyError, validate_story_changeset_payload
    from ...story_engine_changes import SCHEMA_VERSION

    try:
        store = get_story_store(project_id)
        proposal = store.get_proposal(proposal_id)
        if proposal is None or proposal.get("kind") != "story_changeset":
            raise HTTPException(
                status_code=404,
                detail={"code": "proposal_not_found", "message": "story changeset proposal not found"},
            )
        if proposal.get("status") != "pending":
            raise HTTPException(
                status_code=409,
                detail={"code": "proposal_stale", "message": "story changeset proposal is no longer pending"},
            )
        preview = validate_story_changeset_payload(
            store,
            proposal.get("payload") or {},
            notes_root=get_project_notes_dir(project_id),
            allow_file_backed=True,
        )
        return {**preview, "proposal_id": proposal_id}
    except StoryEngineApplyError as exc:
        status_code = 409 if exc.code in {"validation_expired", "scope_denied", "sync_pending"} else 400
        raise HTTPException(
            status_code=status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/profile", tags=["Story"])
async def update_story_character_profile(
    entity_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported character profile request fields")
        return update_story_character_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/world-rule-profile", tags=["Story"])
async def get_story_world_rule_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_world_rule_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/worlds/{world_id}/rules", tags=["Story"])
async def list_story_world_rules(
    world_id: str,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        return get_story_store(project_id).list_world_rules_for_world(
            world_id, limit=limit, offset=offset
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/world-rule-profile", tags=["Story"])
async def update_story_world_rule_profile(
    entity_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported world-rule profile request fields")
        return update_story_world_rule_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/world-profile", tags=["Story"])
async def get_story_world_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_world_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/world-profile", tags=["Story"])
async def update_story_world_profile(
    entity_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported world profile request fields")
        return update_story_world_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/organization-profile", tags=["Story"])
async def get_story_organization_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_organization_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/organization-profile", tags=["Story"])
async def update_story_organization_profile(
    entity_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported organization profile request fields")
        return update_story_organization_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/faction-profile", tags=["Story"])
async def get_story_faction_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_faction_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/faction-profile", tags=["Story"])
async def update_story_faction_profile(entity_id: str, data: dict, project_id: str | None = None):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported faction profile request fields")
        return update_story_faction_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/place-profile", tags=["Story"])
async def get_story_place_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_place_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/place-profile", tags=["Story"])
async def update_story_place_profile(entity_id: str, data: dict, project_id: str | None = None):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported place profile request fields")
        return update_story_place_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/term-profile", tags=["Story"])
async def get_story_term_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_term_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/term-profile", tags=["Story"])
async def update_story_term_profile(entity_id: str, data: dict, project_id: str | None = None):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported term profile request fields")
        return update_story_term_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.post("/story/relation-types", tags=["Story"])
async def create_story_relation_type(data: dict, project_id: str | None = None):
    try:
        _reject_caller_revision(data)
        store = get_story_store(project_id)
        return store.create_relation_type(
            label=data.get("label", ""),
            aliases=data.get("aliases", []),
            direction=data.get("direction", ""),
            source_kinds=data.get("source_kinds", []),
            target_kinds=data.get("target_kinds", []),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/object-profile", tags=["Story"])
async def get_story_object_profile(entity_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).get_object_profile(entity_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}/object-profile", tags=["Story"])
async def update_story_object_profile(entity_id: str, data: dict, project_id: str | None = None):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        profile = payload.pop("profile", None)
        if payload:
            raise StoryStateError("unsupported object profile request fields")
        return update_story_object_profile_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            entity_id,
            profile,
            expected_revision_id=expected_revision_id,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/relation-types/{relation_type_id}", tags=["Story"])
async def update_story_relation_type(
    relation_type_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        return get_story_store(project_id).update_relation_type(
            relation_type_id,
            expected_revision_id=expected_revision_id,
            **payload,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/relation-types/{relation_type_id}", tags=["Story"])
async def delete_story_relation_type(
    relation_type_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        expected_revision_id = data.get("expected_revision_id")
        get_story_store(project_id).delete_relation_type(
            relation_type_id,
            expected_revision_id=expected_revision_id,
        )
        return {"deleted": True}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/entities", tags=["Story"])
async def create_story_entity(data: dict, project_id: str | None = None):
    try:
        _reject_caller_revision(data)
        kind = str(data.get("kind", "")).strip().lower()
        definition = get_story_entity_kind_definition(kind)
        if definition is not None and not can_create_story_entity(kind):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "entity_kind_not_creatable",
                    "message": f"{definition.label}请使用专用资料入口。",
                },
            )
        store = get_story_store(project_id)
        entity = store.create_entity(
            kind=kind,
            name=data.get("name", ""),
            summary=data.get("summary", ""),
            aliases=data.get("aliases", []),
            status=data.get("status", "active"),
            metadata=data.get("metadata", {}),
            source_stamp=data.get("source_stamp"),
        )
        entity["document_sync"] = sync_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "entity",
            entity,
        )
        return entity
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/entities/{entity_id}", tags=["Story"])
async def update_story_entity(entity_id: str, data: dict, project_id: str | None = None):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        expected_updated_at = payload.pop("expected_updated_at", None)
        return commit_record_change(
            get_story_store(project_id),
            get_project_notes_dir(project_id, create=True),
            {
                "kind": "entity_update",
                "payload": {
                    "entity_id": entity_id,
                    "expected_revision_id": expected_revision_id,
                    "expected_updated_at": expected_updated_at,
                    "changes": payload,
                },
            },
        )["entity"]
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.delete("/story/entities/{entity_id}", tags=["Story"])
async def delete_story_entity(
    entity_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    """Delete a character/world setting and its author-document block."""
    try:
        if not isinstance(data, dict) or data.get("confirm") is not True:
            raise StoryStateError("setting deletion requires confirm=true")
        expected_revision_id = data.get("expected_revision_id")
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        expected_updated_at = data.get("expected_updated_at")
        store = get_story_store(project_id)
        entity = store.get_entity(entity_id)
        if entity is None:
            raise HTTPException(status_code=404, detail="entity not found")
        return delete_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "entity",
            entity_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/relationships", tags=["Story"])
async def list_story_relationships(
    entity_id: str | None = None,
    source_entity_id: str | None = None,
    target_entity_id: str | None = None,
    relation_type: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        relationships, page = _page_rows(
            store.list_relationships,
            entity_id=entity_id,
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            relation_type=relation_type,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {
            "relationships": relationships,
            **page,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/relationships/{relationship_id}", tags=["Story"])
async def get_story_relationship(relationship_id: str, project_id: str | None = None):
    try:
        relationship = get_story_store(project_id).get_relationship(relationship_id)
        if relationship is None:
            raise HTTPException(status_code=404, detail="relationship not found")
        return relationship
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/relationships", tags=["Story"])
async def create_story_relationship(data: dict, project_id: str | None = None):
    try:
        _reject_caller_revision(data)
        store = get_story_store(project_id)
        relationship = store.create_relationship(
            source_entity_id=data.get("source_entity_id", ""),
            target_entity_id=data.get("target_entity_id", ""),
            relation_type=data.get("relation_type", ""),
            direction=data.get("direction"),
            evidence=data.get("evidence", []),
            status=data.get("status", "active"),
            valid_from=data.get("valid_from"),
            valid_to=data.get("valid_to"),
            visibility=data.get("visibility", "public"),
            source=data.get("source", "author"),
            confidence=data.get("confidence", "confirmed"),
            source_stamp=data.get("source_stamp"),
            notes=data.get("notes", ""),
        )
        relationship["document_sync"] = sync_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "relationship",
            relationship,
        )
        return relationship
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/relationships/{relationship_id}", tags=["Story"])
async def update_story_relationship(
    relationship_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        payload = dict(data)
        _reject_caller_revision(payload)
        expected_revision_id = payload.pop("expected_revision_id", None)
        expected_updated_at = payload.pop("expected_updated_at", None)
        return update_story_relationship_record(
            get_project_notes_dir(project_id, create=True),
            get_story_store(project_id),
            relationship_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **payload,
        )
    except StoryStateError as exc:
        if "operation outcome unknown:" in str(exc):
            raise HTTPException(
                status_code=503,
                detail={"code": "outcome_unknown", "message": str(exc)},
            ) from exc
        raise story_http_error(exc) from exc


@api_router.delete("/story/relationships/{relationship_id}", tags=["Story"])
async def delete_story_relationship(
    relationship_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    """Delete a relationship and its author-document block."""
    try:
        if not isinstance(data, dict) or data.get("confirm") is not True:
            raise StoryStateError("relationship deletion requires confirm=true")
        expected_revision_id = data.get("expected_revision_id")
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        expected_updated_at = data.get("expected_updated_at")
        store = get_story_store(project_id)
        relationship = store.get_relationship(relationship_id)
        if relationship is None:
            raise HTTPException(status_code=404, detail="relationship not found")
        return delete_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "relationship",
            relationship_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/facts", tags=["Story"])
async def list_story_facts(
    entity_id: str | None = None,
    predicate: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        facts, page = _page_rows(
            store.list_facts,
            entity_id=entity_id,
            predicate=predicate,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {
            "facts": facts,
            **page,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/facts", tags=["Story"])
async def create_story_fact(data: dict, project_id: str | None = None):
    try:
        _reject_caller_revision(data)
        store = get_story_store(project_id)
        fact = store.create_fact(
            subject_entity_id=data.get("subject_entity_id", ""),
            predicate=data.get("predicate", ""),
            object_entity_id=data.get("object_entity_id"),
            object_value=data.get("object_value"),
            status=data.get("status", "active"),
            evidence=data.get("evidence", []),
            valid_from=data.get("valid_from"),
            valid_to=data.get("valid_to"),
            source=data.get("source", "author"),
            confidence=data.get("confidence", "confirmed"),
            source_stamp=data.get("source_stamp"),
            notes=data.get("notes", ""),
        )
        fact["document_sync"] = sync_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "fact",
            fact,
        )
        return fact
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/facts/{fact_id}", tags=["Story"])
async def get_story_fact(fact_id: str, project_id: str | None = None):
    try:
        fact = get_story_store(project_id).get_fact(fact_id)
        if fact is None:
            raise HTTPException(status_code=404, detail="fact not found")
        return fact
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/facts/{fact_id}", tags=["Story"])
async def update_story_fact(
    fact_id: str,
    data: dict,
    project_id: str | None = None,
):
    expected_revision_id = data.get("expected_revision_id")
    changes = {key: value for key, value in data.items() if key != "expected_revision_id"}
    try:
        return get_story_store(project_id).update_fact(
            fact_id,
            expected_revision_id=expected_revision_id,
            **changes,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/resources", tags=["Story"])
async def list_story_entity_resources(
    entity_id: str,
    up_to_chapter_id: str | None = None,
    project_id: str | None = None,
):
    """Project character dynamic resources and pending changeset proposals up to a chapter."""
    try:
        return get_story_store(project_id).project_entity_resources(
            entity_id=entity_id,
            up_to_chapter_id=up_to_chapter_id,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/entities/{entity_id}/resources/deltas", tags=["Story"])
async def record_story_entity_resource_delta(
    entity_id: str,
    data: dict,
    project_id: str | None = None,
):
    """Record an explicit author-confirmed resource/status delta and create a Story Commit."""
    try:
        if data.get("confirm") is not True:
            raise StoryRevisionError(
                "author_confirmation_required",
                "resource updates require explicit author confirmation",
            )
        message = str(data.get("message") or "").strip()
        if not message:
            raise StoryStateError("story commit message is required")
        store = get_story_store(project_id)
        with store.transaction(immediate=True):
            delta = store.record_resource_delta(
                entity_id=entity_id,
                name=data.get("name", ""),
                category=data.get("category", "item"),
                unit=data.get("unit", ""),
                chapter_id=data.get("chapter_id"),
                position_id=data.get("position_id"),
                delta_type=data.get("delta_type", "set"),
                value_after=data.get("value_after", ""),
                quantity_after=data.get("quantity_after"),
                quantity_delta=data.get("quantity_delta"),
                status_badge=data.get("status_badge"),
                evidence_paragraph=data.get("evidence_paragraph"),
                note=data.get("note", ""),
            )
            commit = store.create_commit(message=message, author="author")
        return {**delta, "story_commit": commit}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/threads", tags=["Story"])
async def list_story_threads(
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        threads, page = _page_rows(store.list_threads, status=status, limit=limit, offset=offset)
        return {"threads": threads, **page}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/threads", tags=["Story"])
async def create_story_thread(data: dict, project_id: str | None = None):
    try:
        _reject_caller_revision(data)
        store = get_story_store(project_id)
        thread = store.create_thread(
            title=data.get("title", ""),
            summary=data.get("summary", ""),
            status=data.get("status", "open"),
            entity_ids=data.get("entity_ids", []),
            chapter_ids=data.get("chapter_ids", []),
            payoff_min_chapter=data.get("payoff_min_chapter"),
            payoff_max_chapter=data.get("payoff_max_chapter"),
            payoff_priority=data.get("payoff_priority", "normal"),
            thread_kind=data.get("thread_kind", "plot"),
            source_stamp=data.get("source_stamp"),
        )
        thread["document_sync"] = sync_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "thread",
            thread,
        )
        return thread
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/threads/payoff-status", tags=["Story"])
async def list_story_thread_payoff_status(
    chapter_id: str | None = None,
    current_chapter_order: int | None = None,
    project_id: str | None = None,
):
    try:
        return get_story_store(project_id).evaluate_thread_payoff_windows(
            chapter_id=chapter_id,
            current_chapter_order=current_chapter_order,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/threads/{thread_id}", tags=["Story"])
async def get_story_thread(thread_id: str, project_id: str | None = None):
    try:
        thread = get_story_store(project_id).get_thread(thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail="thread not found")
        return thread
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/threads/{thread_id}", tags=["Story"])
async def update_story_thread(thread_id: str, data: dict, project_id: str | None = None):
    """Apply an explicit author edit and save its exact result as a Story Commit.

    Agent-originated changes continue through staged proposals and the review
    commit endpoint; this route is for an author-confirmed workspace edit.
    """
    try:
        if data.get("confirm") is not True:
            raise StoryRevisionError(
                "author_confirmation_required",
                "thread updates require explicit author confirmation",
            )
        message = str(data.get("message") or "").strip()
        if not message:
            raise StoryStateError("story commit message is required")

        expected_revision_id = data.get("expected_revision_id")
        expected_updated_at = data.get("expected_updated_at")
        reserved = {"confirm", "message", "expected_revision_id", "expected_updated_at"}
        changes = {key: value for key, value in data.items() if key not in reserved}
        store = get_story_store(project_id)

        # The revision CAS and its reviewable/restorable snapshot must commit
        # together. A failed or stale update leaves no Story Commit behind.
        with store.transaction(immediate=True):
            if store.get_thread(thread_id) is None:
                raise HTTPException(status_code=404, detail="thread not found")
            updated = store.update_thread(
                thread_id,
                expected_revision_id=expected_revision_id,
                expected_updated_at=expected_updated_at,
                **changes,
            )
            commit = store.create_commit(message=message, author="author")
        return {**updated, "story_commit": commit}
    except HTTPException:
        raise
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/catalogs", tags=["Story"])
async def list_story_catalogs(
    limit: int = 50, offset: int = 0, project_id: str | None = None
):
    """K02 §4.1 的导航投影读取面：目录树与成员引用都是投影，不是第二套正典。"""
    try:
        store = get_story_store(project_id)
        catalogs, page = _page_rows(store.list_catalogs, limit=limit, offset=offset)
        return {"catalogs": catalogs, **page}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/catalogs", tags=["Story"])
async def create_story_catalog(data: dict, project_id: str | None = None):
    try:
        return get_story_store(project_id).create_catalog(
            name=data.get("name", ""),
            parent_id=data.get("parent_id"),
            position=data.get("position"),
            metadata=data.get("metadata", {}),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/catalogs/{catalog_id}", tags=["Story"])
async def move_story_catalog(catalog_id: str, data: dict, project_id: str | None = None):
    """只动挂父与顺序：目录归类不改故事中的"位于/包含"，那些走 relationships。"""
    try:
        if "parent_id" not in data:
            # 少了这个键就默认"移到根"，等于一次笔误把目录顶层化：要求显式传 null。
            raise StoryStateError("parent_id is required; send null to move a catalog to the root")
        return get_story_store(project_id).move_catalog(
            catalog_id,
            parent_id=data.get("parent_id"),
            position=data.get("position"),
            expected_revision_id=data.get("expected_revision_id"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/catalogs/{catalog_id}", tags=["Story"])
async def delete_story_catalog(catalog_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).delete_catalog(catalog_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/catalogs/{catalog_id}/members", tags=["Story"])
async def list_story_catalog_members(
    catalog_id: str, limit: int = 50, offset: int = 0, project_id: str | None = None
):
    try:
        store = get_story_store(project_id)
        members, page = _page_rows(
            store.list_catalog_members, catalog_id, limit=limit, offset=offset
        )
        return {"members": members, **page}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/catalogs/{catalog_id}/members", tags=["Story"])
async def add_story_catalog_member(catalog_id: str, data: dict, project_id: str | None = None):
    """挂一条引用。类型与所指记录必须对得上，且必须落在本项目内。"""
    try:
        return get_story_store(project_id).add_catalog_member(
            catalog_id,
            record_type=data.get("record_type", ""),
            record_id=data.get("record_id", ""),
            position=data.get("position"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/catalog-members/{member_id}", tags=["Story"])
async def remove_story_catalog_member(member_id: str, project_id: str | None = None):
    """删导航引用：权威记录原样留着。"""
    try:
        return get_story_store(project_id).remove_catalog_member(member_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/positions", tags=["Story"])
async def list_story_positions(
    limit: int = 50, offset: int = 0, project_id: str | None = None
):
    """K03 §4.2 的故事位置：显式顺序 + 可选虚构日历标签，序号允许为空。"""
    try:
        store = get_story_store(project_id)
        positions, page = _page_rows(store.list_positions, limit=limit, offset=offset)
        return {"positions": positions, **page}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/time-model", tags=["Story"])
async def get_story_time_model(project_id: str | None = None):
    try:
        return get_story_store(project_id).get_story_time_model()
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.put("/story/time-model", tags=["Story"])
async def update_story_time_model(data: dict, project_id: str | None = None):
    """作者显式保存全局故事时间约定；设置与提交快照处于同一事务。"""
    try:
        store = get_story_store(project_id)
        with store.transaction(immediate=True):
            settings = store.update_story_time_model(
                calendar_name=data.get("calendar_name", ""),
                era_name=data.get("era_name", ""),
                smallest_unit=data.get("smallest_unit", ""),
                conventions=data.get("conventions", {}),
                expected_revision_id=data.get("expected_revision_id"),
            )
            commit = store.create_commit(
                message=str(data.get("commit_message") or "更新故事时间约定"), author="author"
            )
        return {"settings": settings, "commit": commit}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/positions", tags=["Story"])
async def create_story_position(data: dict, project_id: str | None = None):
    try:
        return get_story_store(project_id).create_position(
            label=data.get("label", ""),
            chapter_id=data.get("chapter_id"),
            ordinal=data.get("ordinal"),
            calendar_label=data.get("calendar_label", ""),
            metadata=data.get("metadata", {}),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/positions/{position_id}", tags=["Story"])
async def update_story_position(position_id: str, data: dict, project_id: str | None = None):
    try:
        kwargs: dict = {}
        if "label" in data:
            kwargs["label"] = data["label"]
        if "chapter_id" in data:
            kwargs["chapter_id"] = data["chapter_id"]
        if "ordinal" in data:
            kwargs["ordinal"] = data["ordinal"]
        if "calendar_label" in data:
            kwargs["calendar_label"] = data["calendar_label"]
        return get_story_store(project_id).update_position(position_id, **kwargs)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/positions/precedence", tags=["Story"])
async def add_story_position_precedence(data: dict, project_id: str | None = None):
    """"A 早于 B"。成环是 400，不是悄悄收下之后让顺序问不出来。"""
    try:
        return get_story_store(project_id).add_position_precedence(
            before_position_id=data.get("before_position_id", ""),
            after_position_id=data.get("after_position_id", ""),
            note=data.get("note", ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/positions/cause", tags=["Story"])
async def add_story_position_cause(data: dict, project_id: str | None = None):
    """"A 导致 B"：与先后边分开写、各自查环 —— 早于不等于导致。"""
    try:
        return get_story_store(project_id).add_position_cause(
            source_position_id=data.get("source_position_id", ""),
            target_position_id=data.get("target_position_id", ""),
            note=data.get("note", ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/positions/{position_id}/order", tags=["Story"])
async def get_story_position_order(position_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).position_order(position_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/relationships/{relationship_id}/episodes", tags=["Story"])
async def list_story_relationship_episodes(
    relationship_id: str,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    """一条关系的全部故事阶段：当前投影与历史阶段是两件事，这里只给历史。"""
    try:
        store = get_story_store(project_id)
        episodes, page = _page_rows(
            store.list_relationship_episodes,
            relationship_id,
            limit=limit,
            offset=offset,
        )
        return {"episodes": episodes, **page}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/relationships/{relationship_id}/episodes", tags=["Story"])
async def add_story_relationship_episode(relationship_id: str, data: dict, project_id: str | None = None):
    """挂一段阶段。互相矛盾的区间重叠要么 400，要么显式带 `allow_overlap` 记成争议。"""
    try:
        return get_story_store(project_id).add_relationship_episode(
            relationship_id,
            status=data.get("status", ""),
            start_position_id=data.get("start_position_id"),
            end_position_id=data.get("end_position_id"),
            occurrence=data.get("occurrence", "occurred"),
            notes=data.get("notes", ""),
            evidence=data.get("evidence"),
            metadata=data.get("metadata", {}),
            allow_overlap=bool(data.get("allow_overlap", False)),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/relationships/{relationship_id}/episode-at", tags=["Story"])
async def read_story_relationship_episode_at(
    relationship_id: str,
    position_id: str,
    only_occurred: bool = False,
    project_id: str | None = None,
):
    """按故事位置问"这一刻这条关系是什么状态"。未知就是 `unknown`，不挑一段顶上去。"""
    try:
        return get_story_store(project_id).relationship_episode_at(
            relationship_id, at_position_id=position_id, only_occurred=only_occurred
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/episodes/{episode_id}", tags=["Story"])
async def remove_story_relationship_episode(episode_id: str, project_id: str | None = None):
    """删一段历史阶段：关系行的当前投影不受影响。"""
    try:
        return get_story_store(project_id).remove_relationship_episode(episode_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/events", tags=["Story"])
async def list_story_events(
    limit: int = 50, offset: int = 0, project_id: str | None = None
):
    try:
        store = get_story_store(project_id)
        events, page = _page_rows(store.list_events, limit=limit, offset=offset)
        return {"events": events, **page}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/events/{event_id}", tags=["Story"])
async def get_story_event(event_id: str, project_id: str | None = None):
    """Read one event in the selected project for stable linked-record reconciliation."""
    try:
        event = get_story_store(project_id).get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="event not found")
        return event
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/events", tags=["Story"])
async def create_story_event(data: dict, project_id: str | None = None):
    """一条事件：多条故事线各挂一个节点指回**同一条**，不每条线各抄一份。"""
    try:
        store = get_story_store(project_id)
        if data.get("confirm") is True:
            message = str(data.get("message") or "").strip()
            if not message:
                raise StoryStateError("story commit message is required")
            # The event and its reviewable/restorable Story Commit are one write.
            # Legacy callers without confirm retain the existing event-only response.
            with store.transaction(immediate=True):
                event = store.create_event(
                    title=data.get("title", ""),
                    summary=data.get("summary", ""),
                    position_id=data.get("position_id"),
                    occurrence=data.get("occurrence", "occurred"),
                    evidence=data.get("evidence"),
                    metadata=data.get("metadata", {}),
                )
                commit = store.create_commit(message=message, author="author")
            return {**event, "story_commit": commit}
        return store.create_event(
            title=data.get("title", ""),
            summary=data.get("summary", ""),
            position_id=data.get("position_id"),
            occurrence=data.get("occurrence", "occurred"),
            evidence=data.get("evidence"),
            metadata=data.get("metadata", {}),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/events/{event_id}", tags=["Story"])
async def update_story_event(event_id: str, data: dict, project_id: str | None = None):
    """Apply an author-confirmed CAS edit and commit its restorable snapshot atomically."""
    try:
        if data.get("confirm") is not True:
            raise StoryRevisionError(
                "author_confirmation_required",
                "event updates require explicit author confirmation",
            )
        message = str(data.get("message") or "").strip()
        if not message:
            raise StoryStateError("story commit message is required")
        reserved = {"confirm", "message", "expected_revision_id", "expected_updated_at"}
        changes = {key: value for key, value in data.items() if key not in reserved}
        store = get_story_store(project_id)
        with store.transaction(immediate=True):
            updated = store.update_event(
                event_id,
                expected_revision_id=data.get("expected_revision_id"),
                expected_updated_at=data.get("expected_updated_at"),
                **changes,
            )
            commit = store.create_commit(message=message, author="author")
        return {**updated, "story_commit": commit}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/events/{event_id}", tags=["Story"])
async def delete_story_event(event_id: str, data: dict | None = None, project_id: str | None = None):
    """Remove an event only with an author confirmation, CAS token and Story Commit note."""
    try:
        payload = data or {}
        if payload.get("confirm") is not True:
            raise StoryRevisionError(
                "author_confirmation_required",
                "event removal requires explicit author confirmation",
            )
        message = str(payload.get("message") or "").strip()
        if not message:
            raise StoryStateError("story commit message is required")
        if not str(payload.get("expected_revision_id") or "").strip() or not str(payload.get("expected_updated_at") or "").strip():
            raise StoryRevisionError(
                "expected_revision_required",
                "expected_revision_id and expected_updated_at are required",
            )
        store = get_story_store(project_id)
        with store.transaction(immediate=True):
            removed = store.delete_event(
                event_id,
                expected_revision_id=payload.get("expected_revision_id"),
                expected_updated_at=payload.get("expected_updated_at"),
            )
            commit = store.create_commit(message=message, author="author")
        return {**removed, "story_commit": commit}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/threads/{thread_id}/nodes", tags=["Story"])
async def list_story_thread_nodes(
    thread_id: str, limit: int = 50, offset: int = 0, project_id: str | None = None
):
    try:
        store = get_story_store(project_id)
        nodes, page = _page_rows(
            store.list_thread_nodes, thread_id, limit=limit, offset=offset
        )
        return {"nodes": nodes, **page}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/threads/{thread_id}/nodes", tags=["Story"])
async def add_story_thread_node(thread_id: str, data: dict, project_id: str | None = None):
    """埋设 / 推进 / 兑现。`occurrence` 不给就跟随所连事件；显式矛盾要拒，不静默改档。"""
    try:
        store = get_story_store(project_id)
        if data.get("confirm") is True:
            message = str(data.get("message") or "").strip()
            if not message:
                raise StoryStateError("story commit message is required")
            with store.transaction(immediate=True):
                node = store.add_thread_node(
                    thread_id,
                    stage=data.get("stage", ""),
                    event_id=data.get("event_id"),
                    position_id=data.get("position_id"),
                    occurrence=data.get("occurrence"),
                    note=data.get("note", ""),
                    evidence=data.get("evidence"),
                    metadata=data.get("metadata", {}),
                )
                commit = store.create_commit(message=message, author="author")
            return {**node, "story_commit": commit}
        return store.add_thread_node(
            thread_id,
            stage=data.get("stage", ""),
            event_id=data.get("event_id"),
            position_id=data.get("position_id"),
            occurrence=data.get("occurrence"),
            note=data.get("note", ""),
            evidence=data.get("evidence"),
            metadata=data.get("metadata", {}),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/thread-nodes/{node_id}", tags=["Story"])
async def update_story_thread_node(node_id: str, data: dict, project_id: str | None = None):
    """Explicit author edit with revision CAS and a restorable Story Commit."""
    try:
        if data.get("confirm") is not True:
            raise StoryRevisionError(
                "author_confirmation_required",
                "storyline node updates require explicit author confirmation",
            )
        message = str(data.get("message") or "").strip()
        if not message:
            raise StoryStateError("story commit message is required")
        reserved = {"confirm", "message", "expected_revision_id", "expected_updated_at"}
        changes = {key: value for key, value in data.items() if key not in reserved}
        store = get_story_store(project_id)
        with store.transaction(immediate=True):
            updated = store.update_thread_node(
                node_id,
                expected_revision_id=data.get("expected_revision_id"),
                expected_updated_at=data.get("expected_updated_at"),
                **changes,
            )
            commit = store.create_commit(message=message, author="author")
        return {**updated, "story_commit": commit}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/threads/{thread_id}/roadmap", tags=["Story"])
async def read_story_thread_roadmap(thread_id: str, project_id: str | None = None):
    """这条线三档各走到哪、还缺哪几档。"""
    try:
        return get_story_store(project_id).thread_roadmap(thread_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/threads/{thread_id}/progress-at", tags=["Story"])
async def read_story_thread_progress_at(
    thread_id: str,
    position_id: str,
    only_occurred: bool = False,
    project_id: str | None = None,
):
    try:
        return get_story_store(project_id).thread_progress_at(
            thread_id, at_position_id=position_id, only_occurred=only_occurred
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/thread-nodes/{node_id}", tags=["Story"])
async def remove_story_thread_node(node_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        payload = data or {}
        if payload.get("confirm") is not True:
            raise StoryRevisionError(
                "author_confirmation_required",
                "storyline node removal requires explicit author confirmation",
            )
        message = str(payload.get("message") or "").strip()
        if not message:
            raise StoryStateError("story commit message is required")
        if not str(payload.get("expected_revision_id") or "").strip() or not str(payload.get("expected_updated_at") or "").strip():
            raise StoryRevisionError(
                "expected_revision_required",
                "expected_revision_id and expected_updated_at are required",
            )
        store = get_story_store(project_id)
        with store.transaction(immediate=True):
            removed = store.remove_thread_node(
                node_id,
                expected_revision_id=payload.get("expected_revision_id"),
                expected_updated_at=payload.get("expected_updated_at"),
            )
            commit = store.create_commit(message=message, author="author")
        return {**removed, "story_commit": commit}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/cognitions", tags=["Story"])
async def list_story_cognitions(
    knower_entity_id: str | None = None,
    record_type: str | None = None,
    record_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        cognitions = store.list_cognitions(
            knower_entity_id=knower_entity_id,
            record_type=record_type,
            record_id=record_id,
            limit=limit,
            offset=offset,
        )
        has_more = bool(store.list_cognitions(
            knower_entity_id=knower_entity_id,
            record_type=record_type,
            record_id=record_id,
            limit=1,
            offset=offset + len(cognitions),
        ))
        return {
            "cognitions": cognitions,
            "has_more": has_more,
            "page": {"limit": limit, "offset": offset},
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/cognitions", tags=["Story"])
async def record_story_cognition(data: dict, project_id: str | None = None):
    """记一条"谁相信什么"。误解写在这里，不写回正典。"""
    try:
        return get_story_store(project_id).record_cognition(
            data.get("knower_entity_id", ""),
            record_type=data.get("record_type", ""),
            record_id=data.get("record_id", ""),
            stance=data.get("stance", ""),
            content=data.get("content", ""),
            from_position_id=data.get("from_position_id"),
            until_position_id=data.get("until_position_id"),
            evidence=data.get("evidence"),
            metadata=data.get("metadata", {}),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/cognitions/{cognition_id}", tags=["Story"])
async def update_story_cognition(cognition_id: str, data: dict, project_id: str | None = None):
    try:
        payload = dict(data)
        expected_revision_id = payload.pop("expected_revision_id", None)
        expected_updated_at = payload.pop("expected_updated_at", None)
        return get_story_store(project_id).update_cognition(
            cognition_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **payload,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/cognitions/{cognition_id}", tags=["Story"])
async def remove_story_cognition(cognition_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).remove_cognition(cognition_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/disclosures", tags=["Story"])
async def list_story_disclosures(
    record_type: str | None = None,
    record_id: str | None = None,
    audience: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        disclosures, page = _page_rows(
            store.list_disclosures,
            record_type=record_type,
            record_id=record_id,
            audience=audience,
            limit=limit,
            offset=offset,
        )
        return {
            "disclosures": disclosures,
            **page,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/disclosures", tags=["Story"])
async def record_story_disclosure(data: dict, project_id: str | None = None):
    """读者（或某人物）在第几幕被告知 —— 与事情发生在第几幕各存各的。"""
    try:
        return get_story_store(project_id).record_disclosure(
            record_type=data.get("record_type", ""),
            record_id=data.get("record_id", ""),
            audience=data.get("audience", "reader"),
            position_id=data.get("position_id"),
            evidence=data.get("evidence"),
            metadata=data.get("metadata", {}),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/disclosures/{disclosure_id}", tags=["Story"])
async def update_story_disclosure(disclosure_id: str, data: dict, project_id: str | None = None):
    try:
        payload = dict(data)
        expected_revision_id = payload.pop("expected_revision_id", None)
        expected_updated_at = payload.pop("expected_updated_at", None)
        return get_story_store(project_id).update_disclosure(
            disclosure_id,
            expected_revision_id=expected_revision_id,
            expected_updated_at=expected_updated_at,
            **payload,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/disclosures/{disclosure_id}", tags=["Story"])
async def remove_story_disclosure(disclosure_id: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).remove_disclosure(disclosure_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/visibility-grants", tags=["Story"])
async def list_story_visibility_grants(
    record_type: str | None = None,
    record_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    """DEC-007：作者本地界面读得到"这条 `pov-limited` 点名给了谁"。

    这一族是**作者侧的名单**，不是模型输入：模型那一面只问 `#record_scope` 得到的
    `visibility` / `pov_grant_count`（报数不报名），没有读名单成员、也没有写名单的工具。
    """

    try:
        store = get_story_store(project_id)
        grants, page = _page_rows(
            store.list_visibility_grants,
            record_type=record_type,
            record_id=record_id,
            limit=limit,
            offset=offset,
        )
        return {
            "grants": grants,
            **page,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/visibility-grants", tags=["Story"])
async def add_story_visibility_grant(data: dict, project_id: str | None = None):
    try:
        return get_story_store(project_id).add_visibility_grant(
            record_type=data.get("record_type", ""),
            record_id=data.get("record_id", ""),
            entity_id=data.get("entity_id", ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/visibility-grants/{grant_id}", tags=["Story"])
async def remove_story_visibility_grant(grant_id: str, project_id: str | None = None):
    """撤名是"作者改了主意"，不是"没这东西" ⇒ 找不到要报 4xx，静默 200 会让界面以为撤成功了。"""

    try:
        removed = get_story_store(project_id).remove_visibility_grant(grant_id)
        if removed is None:
            raise StoryStateError(f"POV grant not found: {grant_id}")
        return removed
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


# ------------------------------------------------------------------ #
# V08 形象图：照 `visibility-grants` 那一族的形状（列表 / 挂靠 / 摘掉）。
# 上传走已有的 `POST /upload-media`；这里只存路径，不搬运像素。
# ------------------------------------------------------------------ #


@api_router.get("/story/assets", tags=["Story"])
async def list_story_assets(
    record_type: str | None = None,
    record_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        assets, page = _page_rows(
            store.list_assets,
            record_type=record_type,
            record_id=record_id,
            limit=limit,
            offset=offset,
        )
        return {
            "assets": assets,
            **page,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/assets", tags=["Story"])
async def add_story_asset(data: dict, project_id: str | None = None):
    """把一个已上传的图片挂到某个槽上；同一个槽再挂一次就是换图。"""

    try:
        return get_story_store(project_id).add_asset(
            record_type=data.get("record_type", ""),
            record_id=data.get("record_id", ""),
            role=data.get("role", ""),
            media_path=data.get("media_path", ""),
            label=data.get("label", ""),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/assets/{asset_id}", tags=["Story"])
async def remove_story_asset(asset_id: str, project_id: str | None = None):
    """摘图是"作者撤掉了"，不是"没这东西" ⇒ 找不到报 4xx（与撤名同一句理由）。"""

    try:
        removed = get_story_store(project_id).remove_asset(asset_id)
        if removed is None:
            raise StoryStateError(f"story asset not found: {asset_id}")
        return removed
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/scope", tags=["Story"])
async def read_story_record_scope(
    record_type: str,
    record_id: str,
    viewer_entity_id: str | None = None,
    at_position_id: str | None = None,
    reader_position_id: str | None = None,
    project_id: str | None = None,
):
    """**一处**范围判定：这条资料此刻对这个视角能不能用。

    `at_position_id` 是写到哪一幕（故事轴），`reader_position_id` 是读者读到哪（披露轴）——
    两条轴不共用一个数，否则插叙永远判不可用。
    """
    try:
        return get_story_store(project_id).record_scope(
            record_type=record_type,
            record_id=record_id,
            viewer_entity_id=viewer_entity_id,
            at_position_id=at_position_id,
            reader_position_id=reader_position_id,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/scope/check", tags=["Story"])
async def filter_story_records_by_scope(data: dict, project_id: str | None = None):
    """批量判定。排除项只带类型、id 与理由，**不带正文**。"""
    try:
        records = [
            (str(item.get("record_type") or ""), str(item.get("record_id") or ""))
            for item in (data.get("records") or [])
            if isinstance(item, Mapping)
        ]
        return get_story_store(project_id).filter_records_for_scope(
            records,
            viewer_entity_id=data.get("viewer_entity_id"),
            at_position_id=data.get("at_position_id"),
            reader_position_id=data.get("reader_position_id"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/graph", tags=["Graph", "Story"])
async def get_story_graph(
    project_id: str | None = None,
    viewer_entity_id: str | None = None,
    at_position_id: str | None = None,
    reader_position_id: str | None = None,
    focus_type: str | None = None,
    focus_id: str | None = None,
    relationship_type: str | None = None,
    depth: int = 1,
    node_limit: int = 100,
    edge_limit: int = 200,
):
    try:
        store = get_story_store(project_id)
        if focus_id is not None:
            if focus_type is None:
                raise StoryStateError("focus_type is required when focus_id is supplied")
            focus_readers = {
                "entity": store.get_entity,
                "chapter": store.get_chapter,
                "thread": store.get_thread,
            }
            if focus_type not in focus_readers:
                raise StoryStateError("focus_type must be entity, chapter, or thread")
            if focus_readers[focus_type](focus_id) is None:
                raise HTTPException(status_code=404, detail="story graph focus not found")
            return store.story_graph_neighborhood(
                focus_type=focus_type,
                focus_id=focus_id,
                relationship_type=relationship_type,
                at_position_id=at_position_id,
                reader_position_id=reader_position_id,
                viewer_entity_id=viewer_entity_id,
                depth=depth,
                node_limit=node_limit,
                edge_limit=edge_limit,
            )
        if focus_type is not None or relationship_type is not None or depth != 1 or node_limit != 100 or edge_limit != 200:
            raise StoryStateError("focus_id is required for bounded graph filters")
        if viewer_entity_id is not None:
            return store.story_graph_for_scope(
                viewer_entity_id=viewer_entity_id,
                at_position_id=at_position_id,
                reader_position_id=reader_position_id,
            )
        if at_position_id is not None or reader_position_id is not None:
            raise StoryStateError("viewer_entity_id is required for a POV graph projection")
        return store.story_graph()
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/search", tags=["Search", "Story"])
async def search_story_state(
    q: str = "",
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {
            "project_id": project_id or _runtime_project_id(),
            "results": get_story_store(project_id).search_story(q, limit=limit),
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/diagnostics", tags=["Story"])
async def list_story_diagnostics(project_id: str | None = None):
    try:
        return {
            "diagnostics": get_story_store(project_id).list_diagnostics(
                notes_root=get_project_notes_dir(project_id)
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/commits", tags=["Story Control"])
async def list_story_commits(
    limit: int = 50,
    cursor: str | None = None,
    project_id: str | None = None,
):
    try:
        return get_story_store(project_id).list_commits_page(limit=limit, cursor=cursor)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/commits", tags=["Story Control"])
async def create_story_commit(data: dict, project_id: str | None = None):
    try:
        return get_story_store(project_id).create_commit(
            message=data.get("message", ""),
            author=data.get("author", "author"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/commits/{commit_id}/diff", tags=["Story Control"])
async def diff_story_commit(
    commit_id: str,
    target_commit_id: str | None = None,
    project_id: str | None = None,
):
    try:
        return get_story_store(project_id).diff_commit(
            commit_id,
            target_commit_id=target_commit_id,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/commits/{commit_id}", tags=["Story Control"])
async def get_story_commit(commit_id: str, project_id: str | None = None):
    try:
        commit = get_story_store(project_id).get_commit(commit_id)
        if commit is None:
            raise HTTPException(status_code=404, detail="commit not found")
        return commit
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/commits/{commit_id}/tags", status_code=201, tags=["Story Control"])
async def create_story_commit_tag(
    commit_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        return {
            "tag": get_story_store(project_id).create_commit_tag(
                commit_id, name=str(data.get("name") or "")
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/commit-tags/{name}", tags=["Story Control"])
async def delete_story_commit_tag(name: str, project_id: str | None = None):
    try:
        return get_story_store(project_id).delete_commit_tag(name)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/commits/{commit_id}/restore", tags=["Story Control"])
async def restore_story_commit(
    commit_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        return get_story_store(project_id).restore_commit(
            commit_id,
            message=data.get("message"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/proposals", tags=["Story"])
async def list_story_proposals(status: str | None = None, project_id: str | None = None):
    try:
        return {"proposals": get_story_store(project_id).list_proposals(status=status)}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/proposals/{proposal_id}", tags=["Story"])
async def get_story_proposal(proposal_id: str, project_id: str | None = None):
    try:
        proposal = get_story_store(project_id).get_proposal(proposal_id)
        if proposal is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "proposal_not_found", "message": "story proposal not found"},
            )
        return proposal
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/proposals", tags=["Story"])
async def create_story_proposal(data: dict, project_id: str | None = None):
    try:
        return get_story_store(project_id).create_proposal(
            kind=data.get("kind", ""),
            payload=data.get("payload", {}),
            source_revision=data.get("source_revision"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/proposals/{proposal_id}", tags=["Story"])
async def update_story_proposal(
    proposal_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        status = str(data.get("status", "")).strip()
        proposal = store.get_proposal(proposal_id)
        if proposal is not None and proposal.get("kind") == "story_changeset" and status == "rejected":
            if proposal.get("status") == "rejected":
                return proposal
            if proposal.get("status") != "pending":
                raise HTTPException(
                    status_code=409,
                    detail={"code": "proposal_stale", "message": "only a pending story changeset can be rejected"},
                )
            if set(data) != {"status"}:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "invalid_request", "message": "story changeset rejection accepts only status"},
                )
            return store.set_proposal_status(
                proposal_id,
                "rejected",
                expected_status="pending",
                expected_payload_hash=str(proposal.get("payload_hash") or ""),
            )
        if status == "accepted" and proposal is not None:
            if proposal.get("kind") == "story_changeset":
                if set(data) - {"status"}:
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "invalid_request", "message": "story changeset adoption accepts only status"},
                    )
                return get_story_review(project_id).commit_agent_proposal(
                    proposal_id=proposal_id,
                    message=proposal.get("commit_message") or "作者确认采用故事变更集",
                    author="author via HTTP",
                )
            direct_kinds = {
                "entity_create", "entity_update", "entity_delete",
                "relationship_create", "relationship_update", "relationship_delete",
                "fact_create", "fact_update", "fact_delete",
                "thread_create", "thread_update", "thread_delete",
            }
            if proposal.get("status") == "committed":
                return proposal
            if proposal.get("kind") in direct_kinds:
                return get_story_review(project_id).commit_agent_proposal(
                    proposal_id=proposal_id,
                    message=proposal.get("commit_message") or "作者确认的故事变更",
                )["proposal"]
        # Non-canonical candidates (directions, drafts, outlines, audits) keep
        # their staged status because selecting a candidate is a different
        # author action from approving a bounded canon mutation.
        return store.set_proposal_status(proposal_id, status)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc
    except ReviewError as exc:
        raise workflow_http_error(exc) from exc
