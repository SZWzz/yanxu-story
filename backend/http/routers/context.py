"""Project-scoped story context and retrieval HTTP routes."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter

from ...bootstrap.runtime import current_runtime
from ...context_builder import build_context
from ...ai import ProviderError
from ...http.errors import workflow_http_error
from ...project_context import (
    context_for_runtime,
    notes_dir_for_runtime,
    story_store_for_runtime,
)
from ...story_rag import (
    get_agentic_rag_settings,
    get_embedding_settings,
    get_rag_settings,
    get_reranker_settings,
    list_agentic_rag_models,
    retrieve_story_context,
    update_agentic_rag_settings,
    update_embedding_settings,
    update_rag_settings,
    update_reranker_settings,
)
from ...story_state import StoryStateError

api_router = APIRouter()


def get_story_store(project_id: str | None = None):
    """Resolve the requested project through the active app's vault registry."""

    return story_store_for_runtime(current_runtime(), project_id)


def get_global_story_store():
    """Return app-level story settings from the active vault's shared database."""

    return context_for_runtime(current_runtime()).story_store


def get_project_context(project_id: str | None = None):
    """Resolve one project context from the active app runtime."""

    return context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve notes only for a known project in the active runtime."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def _runtime_project_id() -> str:
    return current_runtime().project_id


@api_router.get("/story/rag/search", tags=["Search", "Story"])
async def search_story_rag(
    q: str = "",
    limit: int = 20,
    project_id: str | None = None,
):
    try:
        context = get_project_context(project_id)
        notes_dir = get_project_notes_dir(project_id, create=False)
        settings = get_rag_settings(get_global_story_store())
        if not settings["enabled"]:
            return {
                "project_id": context.project_id,
                "query": q,
                "provider_status": "disabled",
                "retrieval_mode": settings["retrieval_mode"],
                "input_fingerprint": "",
                "results": [],
                "story_results": [],
                "graph_results": [],
                "reranker": {"status": "skipped", "reason": "rag_disabled"},
                "index": {"status": "skipped", "chunk_count": 0},
                "trace": {"mode": settings["retrieval_mode"], "status": "disabled"},
            }
        return retrieve_story_context(
            notes_dir,
            context.story_store,
            q,
            limit=min(limit, settings["max_results"]),
            include_story_data=settings["include_story_data"],
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/context/preview", tags=["Search", "Story"])
async def preview_story_context(data: dict, project_id: str | None = None):
    """Assemble a bounded, traceable context bundle without writing state."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        return build_context(
            get_project_notes_dir(resolved_project_id, create=False),
            get_story_store(resolved_project_id),
            scene=data.get("scene", ""),
            chapter_id=data.get("chapter_id"),
            query=data.get("query", ""),
            tag_filters=data.get("tag_filters", []),
            source_ids=data.get("source_ids", []),
            excluded_source_ids=data.get("excluded_source_ids", []),
            max_chars=data.get("max_chars", 12_000),
            scope=data.get("scope", "pov"),
            viewer_entity_id=data.get("viewer_entity_id"),
            story_position_id=data.get("story_position_id"),
            reader_position_id=data.get("reader_position_id"),
            editor_selection=data.get("editor_selection"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/rag-settings", tags=["Search", "Story"])
async def get_story_rag_settings(project_id: str | None = None):
    try:
        return get_rag_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/rag-settings", tags=["Search", "Story"])
async def update_story_rag_settings(data: dict, project_id: str | None = None):
    try:
        return update_rag_settings(
            get_global_story_store(),
            enabled=data.get("enabled"),
            max_results=data.get("max_results"),
            include_story_data=data.get("include_story_data"),
            retrieval_mode=data.get("retrieval_mode"),
            lexical_weight=data.get("lexical_weight"),
            dense_weight=data.get("dense_weight"),
            graph_weight=data.get("graph_weight"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/agentic-rag-settings", tags=["Search", "Story"])
async def get_story_agentic_rag_settings(project_id: str | None = None):
    try:
        return get_agentic_rag_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/agentic-rag-settings", tags=["Search", "Story"])
async def update_story_agentic_rag_settings(data: dict, project_id: str | None = None):
    try:
        return update_agentic_rag_settings(
            get_global_story_store(),
            enabled=data.get("enabled"),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
            timeout_seconds=data.get("timeout_seconds"),
            context_window=data.get("context_window"),
            max_output_tokens=data.get("max_output_tokens"),
            context_window_source=data.get("context_window_source"),
            context_window_override=data.get("context_window_override"),
            clear_context_window_override=bool(data.get("clear_context_window_override", False)),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/agentic-rag-settings/models", tags=["Search", "Story"])
async def list_story_agentic_rag_models(data: dict, project_id: str | None = None):
    try:
        return await asyncio.to_thread(
            list_agentic_rag_models,
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            timeout_seconds=data.get("timeout_seconds"),
            project_id=project_id or _runtime_project_id(),
        )
    except (StoryStateError, ProviderError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/embedding-settings", tags=["Search", "Story"])
async def get_story_embedding_settings(project_id: str | None = None):
    try:
        return get_embedding_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/embedding-settings", tags=["Search", "Story"])
async def update_story_embedding_settings(data: dict, project_id: str | None = None):
    try:
        return update_embedding_settings(
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
            timeout_seconds=data.get("timeout_seconds"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/reranker-settings", tags=["Search", "Story"])
async def get_story_reranker_settings(project_id: str | None = None):
    try:
        return get_reranker_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/reranker-settings", tags=["Search", "Story"])
async def update_story_reranker_settings(data: dict, project_id: str | None = None):
    try:
        return update_reranker_settings(
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
            timeout_seconds=data.get("timeout_seconds"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc
