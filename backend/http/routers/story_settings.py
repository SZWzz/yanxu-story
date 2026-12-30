"""Story project settings and provider configuration HTTP routes."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException

from ...ai import (
    ModelRequest,
    ProviderError,
    get_model_settings,
    list_provider_options,
    list_provider_models,
    test_provider as run_provider_test,
    update_model_settings,
)
from ...bootstrap.runtime import current_runtime
from ...http.errors import story_http_error, workflow_http_error
from ...project_context import (
    context_for_runtime,
    existing_context_for_runtime,
    notes_dir_for_runtime,
    story_store_for_runtime,
)
from ...provider_credentials import ProviderCredentialError
from ...project_service import project_overview
from ...story_knowledge import ensure_story_entry, read_story_rule_documents
from ...story_state import StoryStateError
from ...web_search_settings import (
    WebSearchSettingsError,
    get_web_search_settings_payload,
    update_web_search_settings,
)

api_router = APIRouter()


def get_story_store(project_id: str | None = None):
    """Resolve a project store through the active app's vault registry."""

    return story_store_for_runtime(current_runtime(), project_id)


def get_global_story_store():
    """Return app-level settings from the active vault's shared database."""

    return context_for_runtime(current_runtime()).story_store


def get_project_context(project_id: str | None = None):
    """Resolve a project context from the active app runtime."""

    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve notes only for a known project in the active runtime."""

    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def _runtime_project_id() -> str:
    return current_runtime().project_id


@api_router.post("/story/scaffold", tags=["Story"])
async def scaffold_story_entry(data: dict, project_id: str | None = None):
    """Provision one stable, author-visible Story document or folder."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        result = ensure_story_entry(
            get_project_notes_dir(resolved_project_id, create=True),
            data.get("module", ""),
            get_story_store(resolved_project_id),
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/rules", tags=["Story"])
async def list_story_rule_documents(project_id: str | None = None):
    """Read the four author-facing Markdown rule documents for a project."""
    try:
        resolved_project_id = project_id or _runtime_project_id()
        return read_story_rule_documents(
            get_project_notes_dir(resolved_project_id, create=True),
            resolved_project_id,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/project", tags=["Story"])
async def get_story_project(project_id: str | None = None):
    try:
        return project_overview(current_runtime(), project_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.put("/story/project", tags=["Story"])
async def update_story_project(data: dict, project_id: str | None = None):
    try:
        publication = data.get("publication")
        cadence_mode = data.get("drafting_cadence_mode")
        if cadence_mode is not None:
            if not isinstance(cadence_mode, str) or cadence_mode not in {
                "single_polish",
                "continuous_draft",
            }:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "invalid_drafting_cadence_mode",
                        "message": "drafting_cadence_mode 必须是 single_polish 或 continuous_draft。",
                    },
                )
        get_story_store(project_id).update_project(
            name=data.get("name"),
            description=data.get("description"),
            publication=publication if isinstance(publication, dict) else None,
            drafting_cadence_mode=cadence_mode,
        )
        return project_overview(current_runtime(), project_id)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/model-settings", tags=["Story"])
async def get_story_model_settings(project_id: str | None = None):
    try:
        return get_model_settings(get_global_story_store())
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/model-settings", tags=["Story"])
async def update_story_model_settings(data: dict, project_id: str | None = None):
    try:
        return update_model_settings(
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            clear_api_key=bool(data.get("clear_api_key", False)),
            timeout_seconds=data.get("timeout_seconds"),
            context_window_override=data.get("context_window_override"),
            clear_context_window_override=bool(data.get("clear_context_window_override", False)),
            reasoning_effort=data.get("reasoning_effort"),
            subagent_fast_provider=data.get("subagent_fast_provider"),
            subagent_fast_model=data.get("subagent_fast_model"),
            context_policy_options=data.get("context_policy_options"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/web-search-settings", tags=["Story"])
async def get_story_web_search_settings():
    """Return global web search choices and credential presence, never key values."""

    try:
        return get_web_search_settings_payload()
    except ProviderCredentialError as exc:
        raise HTTPException(status_code=503, detail="网页搜索设置或密钥存储暂时不可用。") from exc


@api_router.put("/story/web-search-settings", tags=["Story"])
async def update_story_web_search_settings(data: dict):
    """Save global web search settings and optional encrypted API key changes."""

    try:
        return update_web_search_settings(data)
    except WebSearchSettingsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderCredentialError as exc:
        raise HTTPException(status_code=503, detail="网页搜索密钥存储暂时不可用。") from exc


@api_router.get("/story/model-settings/providers", tags=["Story"])
async def list_story_model_settings_providers(project_id: str | None = None):
    """List registered provider ids and display labels without exposing settings or secrets."""

    return {"providers": list_provider_options()}


@api_router.post("/story/model-settings/models", tags=["Story"])
async def list_story_model_settings_models(data: dict, project_id: str | None = None):
    try:
        # The catalog adapter is intentionally synchronous because it still
        # supports urllib and provider-specific fallback discovery. Never run
        # it on the asyncio event loop: a slow models.dev/provider endpoint
        # must not freeze Agent SSE, cancellation, or heartbeats.
        return await asyncio.to_thread(
            list_provider_models,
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


@api_router.post("/story/ai/test", tags=["Story"])
def test_story_provider(data: dict, project_id: str | None = None):
    try:
        request = ModelRequest(
            task=data.get("task", "provider_connection_check"),
            prompt=data.get("prompt", "检查服务商模型清单"),
            output_mode=data.get("output_mode", "text"),
            model=data.get("model", ""),
            project_id=project_id or _runtime_project_id(),
            input_fingerprint=data.get("input_fingerprint", ""),
            chapter_id=data.get("chapter_id"),
            chapter_revision_id=data.get("chapter_revision_id"),
            story_commit_id=data.get("story_commit_id"),
        )
        return run_provider_test(
            get_project_context(project_id).story_store,
            request,
            fake_response=data.get("fake_response"),
            settings_override={
                field: data[field]
                for field in (
                    "provider",
                    "base_url",
                    "model",
                    "api_key",
                    "reasoning_effort",
                    "timeout_seconds",
                )
                if field in data
            },
        )
    except (StoryStateError, ProviderError, ValueError) as exc:
        raise workflow_http_error(exc) from exc
