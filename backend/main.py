"""
StoryIDE - Local-first narrative writing workspace
Main FastAPI application
"""

from fastapi import FastAPI, HTTPException, UploadFile, File, Request, Form, Depends, APIRouter, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from .http.request_timing import RequestTimingMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.background import BackgroundTask
import os
import re
import mimetypes
import json
import logging
import zipfile
import shutil
import copy
from contextlib import asynccontextmanager
import asyncio
from pathlib import Path
from typing import Any, List, Mapping, Optional
from html import escape as html_escape
from urllib.parse import quote, quote_plus, parse_qs, urlparse
import hashlib
import aiofiles
from datetime import datetime
import secrets
import uuid
from pydantic import ValidationError
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

logger = logging.getLogger("uvicorn.error")

from .utils import (
    scan_notes_fast_walk,
    ensure_index_built,
    get_note_content,
    search_notes,
    create_note_metadata,
    ensure_directories,
    create_folder,
    move_note,
    move_folder,
    rename_folder,
    _scan_cache_invalidate,
    validate_path_security,
    resolve_vault_folder,
    collect_folder_files,
    get_all_tags,
    get_notes_by_tag,
    get_templates,
    get_template_content,
    apply_template_placeholders,
    paginate,
    get_backlinks,
)
from . import note_index
from .project_context import (
    ProjectContextRegistry,
    context_for_runtime,
    existing_context_for_runtime,
    notes_dir_for_runtime,
    story_store_for_runtime,
)
from .story_documents import ChapterDocumentAdapter, content_fingerprint, normalize_note_path
from .plugins import PluginManager
from .themes import get_available_themes, get_theme_css
from .resource_paths import resource_root
from .share import (
    create_share_token,
    get_share_token,
    get_share_info,
    revoke_share_token,
    get_note_by_token,
    delete_token_for_note,
    update_token_path,
    get_all_shared_paths,
    is_slug_available,
    validate_slug,
    ShareSlugError,
)
from .export import generate_export_html, embed_images_as_base64, convert_wikilinks_to_html, strip_frontmatter
from .document_service import DocumentService
from .story_state import (
    ENTITY_KINDS,
    RELATION_TYPE_ALIASES_BY_ID,
    RELATION_TYPES,
    StoryRevisionError,
    StoryStateError,
    StoryStateStore,
)
from .ai import (
    ProviderError,
    normalize_reasoning_effort,
)
from .story_jobs import DurableJobService, JobError
from .story_job_worker import StoryJobWorker
from .story_narrative import NarrativeError, NarrativeStore
from .story_appearances import entity_appearances
from .story_timeline import build_timeline
from .word_count import project_word_count
from .story_knowledge import (
    apply_tag_batch,
    build_unified_graph,
    get_note_backlink_view,
    preview_tag_batch,
    story_rule_module_for_path,
    delete_story_record,
    sync_story_rule_documents,
    sync_story_record,
    update_note_tags,
)
from .context_builder import build_context
from .story_review import ReviewError, ReviewService
from .story_backup import BackupError, create_story_backup, restore_story_backup
from .story_semantics import (
    SemanticError,
    analyze_story_document,
    apply_refactor,
    find_story_references,
    preview_refactor,
)
from .agent_service import AgentContextPreviewConflict
from .agent_host import get_story_agent_service
from .plugin_host import get_plugin_manager
from .http.offline_assets import (
    VENDORED_EXPORT_ASSETS as _VENDORED_EXPORT_ASSETS,
    vendor_assets_unavailable as _shared_vendor_assets_unavailable,
    vendored_assets_ready as _shared_vendored_assets_ready,
)
from .http.routers.discovery import (
    SEARCH_MIN_QUERY_LENGTH,
    api_router as discovery_api_router,
    search,
    get_graph,
    list_plugins,
    toggle_plugin,
    get_index_stats,
    get_stats,
)
from .http.routers.pages import (
    VersionedStaticFiles,
    auth_router as auth_pages_router,
    catch_all,
    html_page_response as _html_page_response,
    login,
    login_page,
    logout,
    logout_get_not_allowed,
    mount_static_files,
    pages_router,
    pwa_manifest,
    pwa_router as pwa_assets_router,
    render_app_name_html as _render_app_name_html,
    render_app_name_json as _render_app_name_json,
    resolve_static_root,
    runtime_default_theme as _runtime_default_theme,
    service_worker,
    ui_index as _ui_index_for_root,
    ui_not_built_response as _ui_not_built_response,
)
from .http.routers.workspace import (
    api_router as workspace_api_router,
    sync_saved_story_rule_document,
    defer_story_rule_document_sync,
    _chapter_owning_note_path,
    create_new_folder,
    get_media,
    put_media,
    upload_media,
    move_media_endpoint,
    move_note_endpoint,
    move_folder_endpoint,
    rename_folder_endpoint,
    delete_folder_endpoint,
    list_tags,
    preview_tag_batch_endpoint,
    apply_tag_batch_endpoint,
    get_notes_by_tag_endpoint,
    list_templates,
    get_template,
    create_note_from_template,
    list_notes,
    update_note_tags_endpoint,
    get_note_backlinks_endpoint,
    get_note,
    create_or_update_note,
    append_to_note,
    remove_note,
)
from .archive_service import (
    ARCHIVE_TEMP_PREFIX,
    LEGACY_ARCHIVE_TEMP_PREFIX,
    STORED_ARCHIVE_EXTENSIONS,
    sweep_stale_archives,
)
from .http.routers.exports import (
    _attachment_headers,
    api_router as exports_api_router,
    download_folder_archive,
    export_note_to_html,
)
from .http.routers.sharing import (
    api_router as sharing_api_router,
    public_router as public_sharing_router,
    _share_base_url,
    create_share,
    get_share_status,
    check_share_slug,
    list_shared_notes,
    delete_share,
    _share_notes_root,
    view_shared_note,
)
from .agent_store import AgentConflict, AgentExpired
from .agent_memory import AgentMemoryConflict, AgentMemoryStore
from .auth.csrf import CsrfOriginMiddleware
from .auth.proxy import TrustedProxyMiddleware
from .auth.service import trusted_proxy_enabled
from .http.machine_surfaces import MachineSurfaceMiddleware
from .bootstrap.config import (
    load_config_snapshot,
    resolve_cookie_secure,
    startup_file as _startup_file,
    validate_runtime_security,
)
from .agent_runtime.harness_runtime import verify_harness_runtime
from .bootstrap.lifecycle import LifecycleHooks, create_lifespan
from .bootstrap.runtime import (
    AppRuntime,
    ConfigProxy,
    RuntimeBindingMiddleware,
    current_runtime,
    set_default_runtime,
)
from .http.middleware import configure_app_middleware
from .http.dependencies import (
    api_key_header,
    auth_enabled,
    bearer_scheme,
    get_api_key,
    require_auth,
    verify_api_key,
    verify_password,
)
from .local_secret import local_session_secret
from .licensing_gate import require_license_for_request
from .http.rate_limits import rate_limit
from .http.errors import (
    http_exception_handler,
    narrative_http_error,
    safe_error_message,
    story_http_error,
    workflow_http_error,
)
from .http.story_json_budget import check_story_json_response
from .http.story_json_budget import require_story_json_write_budget
from .http.routers.licenses import router as licenses_api_router
from .http.routers.system import (
    UI_NOT_BUILT,
    api_router as system_api_router,
    get_config,
    health_check,
    health_live,
    health_ready,
    health_router,
)
from .http.routers.auth_api import api_router as auth_api_router
from .http.routers.identity_api import api_router as identity_api_router
from .http.routers.identity_api import public_router as identity_public_router
from .http.routers.mcp import api_router as mcp_api_router
from .http.routers.presentation import (
    _locale_leaf_keys,
    _storyide_locale_missing_keys,
    api_router as presentation_api_router,
    get_available_locales,
    get_locale,
    get_theme,
    list_themes,
    public_router as public_presentation_router,
)
from .http.routers.documents import (
    DOCUMENT_CONTENT_LIMIT_BYTES,
    _document_error,
    _document_service,
    _document_write_error,
    _optional_json_body,
    api_router as documents_api_router,
    export_documents,
    get_document,
    get_document_fingerprint,
    get_document_operation,
    import_documents,
    list_document_trash,
    list_documents,
    restore_document,
    save_document_content,
    scan_documents,
    trash_document,
)
from .http.routers.projects import (
    api_router as projects_api_router,
    claim_story_project,
    create_story_project,
    delete_story_project,
    list_story_projects,
)
from .http.routers.story_settings import (
    api_router as story_settings_api_router,
    scaffold_story_entry,
    list_story_rule_documents,
    get_story_project,
    update_story_project,
    get_story_model_settings,
    update_story_model_settings,
    list_story_model_settings_providers,
    list_story_model_settings_models,
    test_story_provider,
)
from .http.routers.plot_graphs import api_router as plot_graphs_api_router
from .http.routers.plot_batches import api_router as plot_batches_api_router
from .http.routers.blueprints import (
    api_router as blueprints_api_router,
)
from .http.routers.chapters import (
    api_router as chapters_api_router,
    list_story_chapters,
    promote_story_draft,
    create_story_chapter,
    get_story_chapter,
    list_story_chapter_revisions,
    update_story_chapter,
    analyze_story_chapter_semantics,
    preview_story_semantic_refactor,
    apply_story_semantic_refactor,
    find_story_semantic_references,
)
from .http.routers.story_workflows import (
    api_router as story_workflows_api_router,
    create_story_audit,
    list_story_audits,
    get_story_audit,
    add_story_finding,
    waive_story_finding,
    create_reviewed_story_commit,
    create_story_backup_route,
    restore_story_backup_route,
    enqueue_story_job,
    list_story_jobs,
    run_story_job_once,
    get_story_job,
    list_story_job_events,
    claim_story_job,
    heartbeat_story_job,
    finish_story_job,
    cancel_story_job,
    retry_story_job,
)
from .http.routers.story_materials import (
    api_router as story_materials_api_router,
)
from .http.routers.story_records import (
    api_router as story_records_api_router,
    list_story_entity_types,
    list_story_entities,
    get_story_entity,
    list_story_relation_types,
    create_story_entity,
    update_story_entity,
    delete_story_entity,
    list_story_relationships,
    create_story_relationship,
    update_story_relationship,
    delete_story_relationship,
    list_story_facts,
    create_story_fact,
    get_story_fact,
    update_story_fact,
    list_story_threads,
    create_story_thread,
    get_story_thread,
    update_story_thread,
    list_story_catalogs,
    create_story_catalog,
    move_story_catalog,
    delete_story_catalog,
    list_story_catalog_members,
    add_story_catalog_member,
    remove_story_catalog_member,
    list_story_positions,
    create_story_position,
    add_story_position_precedence,
    add_story_position_cause,
    get_story_position_order,
    list_story_relationship_episodes,
    add_story_relationship_episode,
    read_story_relationship_episode_at,
    remove_story_relationship_episode,
    list_story_events,
    create_story_event,
    update_story_event,
    delete_story_event,
    list_story_thread_nodes,
    add_story_thread_node,
    update_story_thread_node,
    read_story_thread_roadmap,
    read_story_thread_progress_at,
    remove_story_thread_node,
    list_story_cognitions,
    record_story_cognition,
    remove_story_cognition,
    list_story_disclosures,
    record_story_disclosure,
    remove_story_disclosure,
    list_story_visibility_grants,
    add_story_visibility_grant,
    remove_story_visibility_grant,
    list_story_assets,
    add_story_asset,
    remove_story_asset,
    read_story_record_scope,
    filter_story_records_by_scope,
    get_story_graph,
    search_story_state,
    list_story_diagnostics,
    list_story_commits,
    create_story_commit,
    diff_story_commit,
    get_story_commit,
    restore_story_commit,
    list_story_proposals,
    create_story_proposal,
    update_story_proposal,
)
from .http.routers.context import (
    api_router as context_api_router,
    get_story_rag_settings,
    update_story_rag_settings,
    get_story_agentic_rag_settings,
    update_story_agentic_rag_settings,
    list_story_agentic_rag_models,
    get_story_embedding_settings,
    update_story_embedding_settings,
    get_story_reranker_settings,
    update_story_reranker_settings,
    preview_story_context,
    search_story_rag,
)
from .http.routers.agent_plans import plan_routes as agent_plans_api_router
from .http.routers.simulations import simulations_api_router
from .http.routers.notifications import api_router as notifications_api_router
from .http.routers.agent import (
    api_router as agent_api_router,
    _agent_project_id,
    _agent_http_error,
    _agent_request_model,
    _public_agent_memory_payload,
    get_agent_memory,
    replace_agent_short_term_memory,
    propose_agent_long_term_memory,
    activate_agent_long_term_memory,
    forget_agent_long_term_memory,
    list_agent_sessions,
    update_agent_session,
    list_agent_artifacts,
    get_agent_artifact,
    preview_agent_artifact_apply,
    revise_agent_artifact,
    apply_agent_artifact,
    create_agent_session,
    update_agent_authorization,
    get_agent_timeline,
    send_agent_message,
    preview_agent_context,
    get_agent_context_suggestions,
    list_agent_events,
    stream_agent_events,
    resolve_agent_interaction,
    cancel_agent_turn,
    retry_agent_turn,
    list_agent_operations,
    reconcile_agent_operation,
)
from .agent_contracts import (
    AgentArtifactApplyRequest,
    AgentArtifactReviseRequest,
    AgentAuthorizationRequest,
    AgentInteractionRequest,
    AgentLongTermMemoryRequest,
    AgentMemoryRevisionRequest,
    AgentMessageRequest,
    AgentOperationReconcileRequest,
    AgentSessionRequest,
    AgentSessionUpdateRequest,
    AgentShortTermMemoryRequest,
    public_artifact,
)

_APP_SOURCE_ROOT = resource_root()
_config_snapshot = load_config_snapshot(source_root=_APP_SOURCE_ROOT)
config_path = _config_snapshot.config_path
version_path = _config_snapshot.version_path
_default_runtime = AppRuntime(_config_snapshot)
set_default_runtime(_default_runtime)
config = ConfigProxy()


def _runtime_option(name: str) -> Any:
    return current_runtime().options[name]


version = config['app']['version']
_app_name_source = "APP_NAME env var" if os.environ.get('APP_NAME', '').strip() else "config.yaml"
_notes_source = "NOTES_DIR env var" if 'NOTES_DIR' in os.environ else "config.yaml"
_plugins_source = "PLUGINS_DIR env var" if 'PLUGINS_DIR' in os.environ else "config.yaml"
logger.info("App name: %s (from %s)", config['app']['name'], _app_name_source)
logger.info("Authentication %s", 'ENABLED' if config['authentication'].get('enabled', False) else 'DISABLED')
logger.info("Notes directory: %s (from %s)", config['storage']['notes_dir'], _notes_source)
logger.info("Plugins directory: %s (from %s)", config['storage']['plugins_dir'], _plugins_source)

# Story state is scoped to the configured vault root and one explicit project
# id.  A future multi-project host can create one StoryStateStore per
# ProjectContext without changing the domain API.
_story_project_id = _default_runtime.project_id
logger.info("Story project id: %s", _story_project_id)
_project_contexts = _default_runtime.project_contexts

# OpenAPI tag metadata for grouping endpoints in Swagger UI
tags_metadata = [
    {"name": "Notes", "description": "Create, read, update, and delete workspace documents"},
    {"name": "Folders", "description": "Folder management"},
    {"name": "Media", "description": "Media files (images, audio, video, PDF)"},
    {"name": "Search", "description": "Full-text search"},
    {"name": "Sharing", "description": "Public document sharing via tokens"},
    {"name": "Tags", "description": "Tag-based organization"},
    {"name": "Templates", "description": "Workspace document templates"},
    {"name": "Themes", "description": "UI theme management"},
    {"name": "Locales", "description": "Internationalization (i18n)"},
    {"name": "Graph", "description": "Document relationship graph"},
    {"name": "Story", "description": "Project-scoped story settings and reviewable proposals"},
    {"name": "Agent", "description": "PydanticAI-backed author-controlled conversations"},
    {"name": "Plugins", "description": "Plugin management"},
    {"name": "System", "description": "Health checks and configuration"},
]

# Initialize app
# The schema is a deployment map: with authentication on it must not answer to an
# unauthenticated caller. `/api` is this project's Swagger UI (the default was /docs).
_auth_required_by_config = bool(config.get('authentication', {}).get('enabled', False)) or bool(
    config.get('identity', {}).get('url')
)
_public_docs_enabled = not _auth_required_by_config
app = FastAPI(
    title=config['app']['name'],
    version=config['app']['version'],
    docs_url='/api' if _public_docs_enabled else None,
    openapi_url='/openapi.json' if _public_docs_enabled else None,
    redoc_url=None,    # Disable ReDoc at /redoc
    openapi_tags=tags_metadata
)
app.state.runtime = _default_runtime

_session_secret = local_session_secret(config)
allowed_origins = configure_app_middleware(
    app,
    config,
    runtime=_default_runtime,
    session_secret=_session_secret,
    auth_required_by_config=_auth_required_by_config,
)
logger.info("CORS allowed origins: %s", allowed_origins)

# Demo mode - Centralizes all demo-specific restrictions
# When DEMO_MODE=true, enables rate limiting and other demo protections
# Add additional demo restrictions here as needed (e.g., disable certain features)
DEMO_MODE = _default_runtime.demo_mode
ALREADY_DONATED = _runtime_option('already_donated')

# Upload size limits (in MB) - configurable via environment variables
UPLOAD_MAX_IMAGE_MB = _runtime_option('upload_max_image_mb')
UPLOAD_MAX_AUDIO_MB = _runtime_option('upload_max_audio_mb')
UPLOAD_MAX_VIDEO_MB = _runtime_option('upload_max_video_mb')
UPLOAD_MAX_PDF_MB = _runtime_option('upload_max_pdf_mb')
UPLOAD_MAX_NOTE_MB = _runtime_option('upload_max_note_mb')

# Ceiling on a folder/vault zip archive, measured on the files going in. Checked
# before any zipping starts so an oversized request fails at once instead of
# after spending the CPU. Raise it if your vault is bigger than this and you are
# happy to wait: the work is roughly 100 MB/s, and the archive needs that much
# free temp disk while it is being built.
ARCHIVE_MAX_FOLDER_MB = _runtime_option('archive_max_folder_mb')

AUTOSAVE_DELAY_MS = _runtime_option('autosave_delay_ms')

# Themes directory (single source of truth reused by /api/themes, exports, share view,
# and the default-theme validation below).
RESOURCE_ROOT = _APP_SOURCE_ROOT
THEMES_DIR = RESOURCE_ROOT / "themes"
LOCALES_DIR = RESOURCE_ROOT / "locales"

# Default UI theme for browsers that do not have a saved preference yet.
# Priority: DEFAULT_THEME env var > ui.default_theme in config.yaml > 'light'.
# Invalid values are logged with their source and coerced back to 'light' so a
# bad config can never lock users out of the UI. Empty-string env var is treated
# as unset (matches Docker convention and how NOTES_DIR/PLUGINS_DIR behave above).
_theme_source = "DEFAULT_THEME env var" if os.environ.get('DEFAULT_THEME') else "config.yaml"
DEFAULT_THEME = str(_runtime_option('default_theme')).strip() or 'light'
if not get_theme_css(str(THEMES_DIR), DEFAULT_THEME):
    logger.warning(
        "Configured default theme %r (from %s) was not found in %s; falling back to 'light'",
        DEFAULT_THEME,
        _theme_source,
        THEMES_DIR,
    )
    DEFAULT_THEME = 'light'
else:
    logger.info("Default theme: %s (from %s)", DEFAULT_THEME, _theme_source)


# Optional public origin for share links. When set, create/status share URLs use
# this instead of request.base_url (and the frontend prefers it over
# window.location.origin). Empty = current behavior.
# Priority: SHARE_PUBLIC_ORIGIN env var > server.share_public_origin in config.yaml.
def _normalize_share_public_origin(raw: str) -> str:
    """Return scheme://host[:port] or '' if unset/invalid."""
    value = (raw or '').strip()
    if not value:
        return ''
    parsed = urlparse(value)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return ''
    return f"{parsed.scheme}://{parsed.netloc}"

_share_origin_source = "SHARE_PUBLIC_ORIGIN env var" if os.environ.get('SHARE_PUBLIC_ORIGIN', '').strip() else "config.yaml"
_share_origin_raw = str(_default_runtime.options['share_public_origin_raw'])
SHARE_PUBLIC_ORIGIN = str(_default_runtime.options['share_public_origin'])
if (_share_origin_raw or '').strip() and not SHARE_PUBLIC_ORIGIN:
    logger.warning(
        "Configured share_public_origin %r (from %s) is not a valid http(s) URL; ignoring",
        _share_origin_raw.strip(),
        _share_origin_source,
    )
elif SHARE_PUBLIC_ORIGIN:
    logger.info("Share public origin: %s (from %s)", SHARE_PUBLIC_ORIGIN, _share_origin_source)

limiter = app.state.limiter
if _default_runtime.rate_limit_enabled:
    logger.info("Rate limiting active (DEMO_MODE=%s)", DEMO_MODE)

class _PluginManagerCompatibilityProxy:
    """Keep the old module attribute lazy so importing main performs no plugin I/O."""

    def __getattr__(self, name: str) -> Any:
        return getattr(get_plugin_manager(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(get_plugin_manager(), name, value)


plugin_manager = _PluginManagerCompatibilityProxy()


def _start_runtime_plugins(runtime: AppRuntime, application: FastAPI) -> None:
    """Start enabled signed plugins. HTTP routes are proxied by the discovery router."""
    manager = get_plugin_manager()
    manager.start_all()
    manager.dispatch('on_app_startup')


def _stop_runtime_plugins(_runtime: AppRuntime) -> None:
    manager = get_plugin_manager()
    try:
        manager.dispatch('on_app_shutdown')
    finally:
        manager.stop_all()


def _runtime_project_id() -> str:
    return current_runtime().project_id


def _runtime_demo_mode() -> bool:
    return current_runtime().demo_mode


mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/woff2", ".woff2")

# Keep the static mount registration here so it remains ahead of all page and API routes.
static_path = resolve_static_root(RESOURCE_ROOT)
app.state.static_root = static_path
app.state.themes_dir = THEMES_DIR
app.state.locales_dir = LOCALES_DIR


def _ui_index() -> Path | None:
    """Compatibility lookup for CLI and older callers."""
    return _ui_index_for_root(static_path)


def _vendored_assets_ready() -> bool:
    return _shared_vendored_assets_ready(static_path)


def _vendor_assets_unavailable() -> HTTPException:
    return _shared_vendor_assets_unavailable()


mount_static_files(app, static_path)


def _check_vendored_assets() -> None:
    """Say out loud what missing offline libraries cost, and how to install them.

    It used to scrape ``/static/vendor/`` references out of ``index.html`` - the React
    build names none of them, so it could only ever report "0 present" while the pages
    that do need them (share view, print preview) answered with an empty frame. The
    authoritative list is now ``_VENDORED_EXPORT_ASSETS``, the same one the routes
    check, so the log and the 503 cannot drift apart.
    """
    missing = [relative for relative in _VENDORED_EXPORT_ASSETS if not (static_path / relative).is_file()]
    if not missing:
        logger.info("Offline browser libraries: %d present", len(_VENDORED_EXPORT_ASSETS))
        return

    logger.warning(
        "%d of %d offline browser libraries are missing - the public share page and print preview answer 503 until they are installed",
        len(missing), len(_VENDORED_EXPORT_ASSETS),
    )
    for relative in missing[:5]:
        logger.warning("    missing: frontend/%s", relative)
    if len(missing) > 5:
        logger.warning("    ... and %d more", len(missing) - 5)
    logger.warning("    Fix with: python scripts/vendor_assets.py && npm --prefix frontend run build")


_check_vendored_assets()


# Preserve the release token compatibility name and register root-scoped PWA routes
# before login, API and SPA routes.
version_token = quote_plus(version)
app.include_router(pwa_assets_router)


app.add_exception_handler(HTTPException, http_exception_handler)


# Authentication routes are public and retain their position before protected pages.
app.include_router(auth_pages_router)
# Sign-in roots must answer before any session exists.
app.include_router(identity_public_router)

# ============================================================================
# Routers with Authentication
# ============================================================================

# Create API router with authentication dependency applied globally
api_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_auth), Depends(require_license_for_request)],
)

def get_story_store(project_id: str | None = None) -> StoryStateStore:
    """Return a project-scoped StoryIDE store for the current document vault."""
    return story_store_for_runtime(current_runtime(), project_id)


def get_global_story_store() -> StoryStateStore:
    """Return the app-level settings store for the current vault.

    The SQLite file is shared by all project contexts. Global AI/RAG settings
    use this explicit default context while story data and search results keep
    their caller-supplied project context.
    """
    return get_project_context().story_store


def get_project_context(project_id: str | None = None):
    """Return a project context from the active app's vault-scoped registry.

    P0-4：显式点名的项目必须真的存在（`existing_context_for_runtime`）。
    8 个 router 各自复制了一份 `get_project_context`，全部指向同一个检查入口。
    """

    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve the document root for one known story project."""
    return notes_dir_for_runtime(current_runtime(), project_id, create=create)


def ensure_story_project_document_structure(project_id: str) -> str:
    """Provision the current project's document root.

    The returned directory is the project document root. The Files panel
    renders it as a visible ``<project_id>/`` root, while implementation files
    remain outside the author-facing tree.
    """
    notes_dir = get_project_notes_dir(project_id, create=True)
    return notes_dir


def get_chapter_adapter(project_id: str | None = None) -> ChapterDocumentAdapter:
    """Bind chapter metadata to the current project's existing note root."""
    context = get_project_context(project_id)
    notes_dir = get_project_notes_dir(project_id, create=True)
    return ChapterDocumentAdapter(notes_dir, context.story_store)


def get_story_jobs(project_id: str | None = None) -> DurableJobService:
    """Return durable jobs bound to the same project context as Story state."""
    return DurableJobService(get_project_context(project_id).story_store)


def get_story_narrative(project_id: str | None = None) -> NarrativeStore:
    """Return the author-controlled narrative director for one project."""
    context = get_project_context(project_id)
    return NarrativeStore(
        context.story_store,
        notes_root=get_project_notes_dir(project_id, create=True),
    )


def build_story_narrative_context(project_id: str | None, data: dict, chapter_id: str) -> dict:
    """Build the bounded context captured by every director action.

    Callers may replay a previously previewed context bundle, but the normal
    UI path builds one from the current project and chapter so the run cannot
    silently operate on an untracked prompt.
    """
    supplied = data.get("context_manifest")
    if isinstance(supplied, dict) and supplied.get("fingerprint"):
        return dict(supplied)
    context = build_context(
        get_project_notes_dir(project_id, create=False),
        get_story_store(project_id),
        scene=data.get("scene", "chapter_generation"),
        chapter_id=chapter_id,
        query=data.get("query", ""),
        tag_filters=data.get("tag_filters", []),
        source_ids=data.get("source_ids", []),
        max_chars=data.get("max_chars", 12_000),
        scope=data.get("scope", "pov"),
        # 视角与故事时点由作者这一侧显式给；不筛与"筛不动"由产物自己说
        viewer_entity_id=data.get("viewer_entity_id"),
        story_position_id=data.get("story_position_id"),
        reader_position_id=data.get("reader_position_id"),
    )
    return {
        "fingerprint": context["fingerprint"],
        "model_input_fingerprint": context.get("model_input_fingerprint", ""),
        "manifest": context["manifest"],
        "budget": context["budget"],
        "model_input": context["model_input"],
        "scene": context["scene"],
        "scope": context["scope"],
        "coverage_gaps": context.get("coverage_gaps", []),
        "context_options": context["context_options"],
    }


def get_story_review(project_id: str | None = None) -> ReviewService:
    context = get_project_context(project_id)
    return ReviewService(
        context.story_store,
        notes_root=get_project_notes_dir(project_id, create=True),
    )


def _reject_caller_revision(data: dict) -> None:
    if "revision_id" in data:
        raise StoryRevisionError(
            "revision_id_is_server_managed", "revision_id is assigned by the server"
        )


api_router.include_router(system_api_router)
api_router.include_router(licenses_api_router)


# ============================================================================
# StoryIDE settings and reviewable proposal endpoints
# ============================================================================

api_router.include_router(projects_api_router)

api_router.include_router(story_settings_api_router)


api_router.include_router(context_api_router)


api_router.include_router(story_workflows_api_router)


@api_router.post("/story/card-sets", tags=["Story Control (legacy)"])
async def create_story_card_set(data: dict, project_id: str | None = None):
    try:
        chapter_id = data.get("chapter_id", "")
        context = build_story_narrative_context(project_id, data, chapter_id)
        return get_story_narrative(project_id).create_card_set(
            chapter_id=chapter_id,
            expected_revision_id=data.get("expected_revision_id"),
            count=data.get("count", 3),
            seed=data.get("seed"),
            context_manifest=context,
            story_commit_id=data.get("story_commit_id"),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/card-sets", tags=["Story Control (legacy)"])
async def list_story_card_sets(
    chapter_id: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {"card_sets": get_story_narrative(project_id).list_card_sets(chapter_id=chapter_id, limit=limit)}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/card-sets/{card_set_id}", tags=["Story Control (legacy)"])
async def get_story_card_set(card_set_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_card_set(card_set_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.patch("/story/card-sets/{card_set_id}/cards/{card_id}", tags=["Story Control (legacy)"])
async def update_story_card(card_set_id: str, card_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).update_card(
            card_set_id,
            card_id,
            locked=data.get("locked"),
            author_notes=data.get("author_notes"),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/card-sets/{card_set_id}/cards/{card_id}/replace", tags=["Story Control (legacy)"])
async def replace_story_card(card_set_id: str, card_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).replace_card(
            card_set_id,
            card_id,
            seed=(data or {}).get("seed"),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/card-sets/{card_set_id}/select", tags=["Story Control (legacy)"])
async def select_story_card(card_set_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).select_card(card_set_id, data.get("card_id", ""))
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/card-sets/{card_set_id}/discard", tags=["Story Control (legacy)"])
async def discard_story_card_set(card_set_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).discard_card_set(card_set_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


def _narrative_draft_text(run: dict) -> str:
    result = run.get("result") or {}
    output = result.get("output") if isinstance(result, dict) else None
    if isinstance(output, str) and output.strip():
        return output
    if isinstance(result, dict) and isinstance(result.get("text"), str) and result["text"].strip():
        return result["text"]
    if isinstance(output, dict):
        for key in ("content", "draft", "text", "markdown"):
            if isinstance(output.get(key), str) and output[key].strip():
                return output[key]
    return ""


@api_router.post("/story/narrative-runs", tags=["Story Control"])
async def create_story_narrative_run(data: dict, project_id: str | None = None):
    try:
        narrative = get_story_narrative(project_id)
        chapter_id = data.get("chapter_id", "")
        context = build_story_narrative_context(project_id, data, chapter_id)
        run = narrative.create_run(
            chapter_id=chapter_id,
            kind=data.get("kind", data.get("task", "")),
            card_set_id=data.get("card_set_id"),
            selected_card_id=data.get("selected_card_id", data.get("card_id")),
            author_instruction=data.get("author_instruction", data.get("prompt", "")),
            context_manifest=context,
            story_commit_id=data.get("story_commit_id"),
            idempotency_key=data.get("idempotency_key"),
            max_tokens=data.get("max_tokens"),
        )
        if data.get("run") is True and run.get("job") and run["job"].get("status") == "queued":
            context = get_project_context(project_id)
            StoryJobWorker(
                context.story_store,
                worker_id=data.get("worker_id", "storyide-api-worker"),
                lease_seconds=data.get("lease_seconds", 120),
                notes_root=get_project_notes_dir(project_id, create=False),
            ).run_once(run["job"]["id"])
            run = narrative.sync_run(run["id"])
        return run
    except (NarrativeError, StoryStateError, JobError, ProviderError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/setting-runs", tags=["Story Control"])
async def create_story_setting_run(data: dict, project_id: str | None = None):
    """Generate project setting candidates without touching canon."""
    try:
        narrative = get_story_narrative(project_id)
        context_request = dict(data)
        context_request.setdefault("scene", "relationship_analysis")
        context_request.setdefault("scope", "project")
        context = build_story_narrative_context(project_id, context_request, "")
        run = narrative.create_run(
            chapter_id=None,
            kind="setting",
            author_instruction=data.get("author_instruction", data.get("prompt", "")),
            context_manifest=context,
            story_commit_id=data.get("story_commit_id"),
            idempotency_key=data.get("idempotency_key"),
            max_tokens=data.get("max_tokens"),
        )
        if data.get("run") is True and run.get("job") and run["job"].get("status") == "queued":
            app_context = get_project_context(project_id)
            StoryJobWorker(
                app_context.story_store,
                worker_id=data.get("worker_id", "storyide-api-worker"),
                lease_seconds=data.get("lease_seconds", 120),
                notes_root=get_project_notes_dir(project_id, create=False),
            ).run_once(run["job"]["id"])
            run = narrative.sync_run(run["id"])
        run["candidates"] = (
            narrative.stage_setting_candidates(run["id"])["candidates"]
            if run.get("status") == "succeeded"
            else []
        )
        return run
    except (NarrativeError, StoryStateError, JobError, ProviderError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/setting-runs", tags=["Story Control"])
async def list_story_setting_runs(limit: int = 50, project_id: str | None = None):
    try:
        runs = [run for run in get_story_narrative(project_id).list_runs(limit=limit) if run["kind"] == "setting"]
        return {"runs": runs}
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/stage-settings", tags=["Story Control"])
async def stage_story_setting_candidates(run_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).stage_setting_candidates(run_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/setting-candidates", tags=["Story Control"])
async def list_story_setting_candidates(
    run_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {
            "candidates": get_story_narrative(project_id).list_setting_candidates(
                run_id=run_id,
                status=status,
                limit=limit,
            )
        }
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/setting-candidates/{candidate_id}", tags=["Story Control"])
async def get_story_setting_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_setting_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/setting-candidates/{candidate_id}/apply", tags=["Story Control"])
async def apply_story_setting_candidate(candidate_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        payload = data or {}
        return get_story_narrative(project_id).apply_setting_candidate(
            candidate_id,
            author=payload.get("author", "author"),
            author_message=payload.get("author_message", ""),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/setting-candidates/{candidate_id}/reject", tags=["Story Control"])
async def reject_story_setting_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).reject_setting_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/narrative-runs", tags=["Story Control"])
async def list_story_narrative_runs(
    chapter_id: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {"runs": get_story_narrative(project_id).list_runs(chapter_id=chapter_id, limit=limit)}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/narrative-runs/latest-review", tags=["Story"])
async def get_latest_story_narrative_review_report(
    chapter_id: str,
    project_id: str | None = None,
):
    try:
        return get_story_narrative(project_id).latest_review_report(chapter_id)
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{review_run_id}/revise", tags=["Story"])
async def confirm_story_review_revision(
    review_run_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        return get_story_narrative(project_id).confirm_chapter_review_revision(
            review_run_id,
            report_fingerprint=data.get("report_fingerprint", ""),
            selections=data.get("selections", []),
            author_instruction=data.get("author_instruction", ""),
            idempotency_key=data.get("idempotency_key", ""),
        )
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/narrative-runs/{review_run_id}/revision", tags=["Story"])
async def get_story_review_revision_state(
    review_run_id: str,
    project_id: str | None = None,
):
    try:
        return get_story_narrative(project_id).review_revision_state(review_run_id)
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/narrative-runs/{run_id}", tags=["Story Control"])
async def get_story_narrative_run(run_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_run(run_id)
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/run", tags=["Story Control"])
async def run_story_narrative(run_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        narrative = get_story_narrative(project_id)
        run = narrative.get_run(run_id)
        if run.get("job") and run["job"].get("status") == "queued":
            context = get_project_context(project_id)
            StoryJobWorker(
                context.story_store,
                worker_id=(data or {}).get("worker_id", "storyide-api-worker"),
                lease_seconds=(data or {}).get("lease_seconds", 120),
                notes_root=get_project_notes_dir(project_id, create=False),
            ).run_once(run["job"]["id"])
        return narrative.sync_run(run_id)
    except (NarrativeError, StoryStateError, JobError, ProviderError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/cancel", tags=["Story Control"])
async def cancel_story_narrative(run_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).cancel_run(run_id)
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/retry", tags=["Story Control"])
async def retry_story_narrative(run_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).retry_run(run_id, idempotency_key=data.get("idempotency_key", ""))
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/stage-draft", tags=["Story Control"])
async def stage_story_draft(run_id: str, data: dict, request: Request, project_id: str | None = None):
    try:
        await require_story_json_write_budget(request)
        narrative = get_story_narrative(project_id)
        run = narrative.get_run(run_id)
        content = data.get("content") or _narrative_draft_text(run)
        return narrative.stage_draft_candidate(
            run_id,
            title=data.get("title", ""),
            content=content,
            risks=data.get("risks", []),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/draft-candidates", tags=["Story Control"])
async def list_story_draft_candidates(
    chapter_id: str | None = None,
    status: str | None = None,
    project_id: str | None = None,
):
    try:
        return check_story_json_response({
            "candidates": get_story_narrative(project_id).list_candidates(chapter_id=chapter_id, status=status)
        })
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/draft-candidates/{candidate_id}", tags=["Story Control"])
async def get_story_draft_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return check_story_json_response(get_story_narrative(project_id).get_candidate(candidate_id))
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.patch("/story/draft-candidates/{candidate_id}", tags=["Story Control"])
async def update_story_draft_candidate(candidate_id: str, data: dict, project_id: str | None = None):
    try:
        if len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 512 * 1024:
            raise NarrativeError("draft candidate update exceeds the 512 KiB request limit", code="request_too_large")
        candidate = get_story_narrative(project_id).update_candidate_content(
            candidate_id,
            content=data.get("content"),
            expected_content_hash=data.get("expected_content_hash"),
            expected_revision_id=data.get("expected_revision_id"),
        )
        # Keep the write receipt small even when an author saves a near-limit chapter.
        return {
            "id": candidate["id"],
            "status": candidate["status"],
            "content_hash": candidate["content_hash"],
            "base_revision_id": candidate["base_revision_id"],
            "updated_at": candidate["updated_at"],
            "has_working_copy": candidate["has_working_copy"],
            "freshness": candidate["freshness"],
        }
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/draft-candidates/{candidate_id}/apply", tags=["Story Control"])
async def apply_story_draft_candidate(candidate_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        payload = data or {}
        if len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 512 * 1024:
            raise NarrativeError("draft candidate apply exceeds the 512 KiB request limit", code="request_too_large")
        if not str(payload.get("expected_revision_id") or "").strip():
            raise NarrativeError("expected chapter revision is required", code="candidate_precondition_required")
        if not str(payload.get("expected_candidate_hash") or "").strip():
            raise NarrativeError("expected candidate content hash is required", code="candidate_precondition_required")
        applied = get_story_narrative(project_id).apply_draft(
            candidate_id,
            adapter=get_chapter_adapter(project_id),
            author=payload.get("author", "author"),
            expected_revision_id=payload.get("expected_revision_id"),
            expected_candidate_hash=payload.get("expected_candidate_hash"),
            author_message=payload.get("author_message", ""),
        )
        draft = applied["draft"]
        chapter = applied["chapter"]
        return {
            "draft": {
                "id": draft["id"],
                "status": draft["status"],
                "applied_revision_id": draft.get("applied_revision_id"),
                "content_hash": draft.get("content_hash"),
            },
            "chapter": {
                "id": chapter["id"],
                "current_revision_id": chapter["current_revision_id"],
                "content_hash": chapter.get("content_hash"),
                "updated_at": chapter["updated_at"],
            },
        }
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/draft-candidates/{candidate_id}/reject", tags=["Story Control"])
async def reject_story_draft_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).reject_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


def _delivery_chapter_ids(value: Any) -> list[str] | None:
    """选章导出：`None` = 整本；给了列表就只导那几章（顺序仍按稿件顺序）。"""

    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise ValueError("chapter_ids must be a list of chapter ids")
    return [str(item) for item in value]


@api_router.get("/story/deliveries/preview", tags=["Story Delivery"])
async def preview_story_delivery(
    format: str = "markdown",
    allow_drafts: bool = False,
    project_id: str | None = None,
):
    try:
        return get_story_narrative(project_id).preview_delivery(
            format=format,
            allow_drafts=allow_drafts,
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/deliveries/preview", tags=["Story Delivery"])
async def preview_story_delivery_post(data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).preview_delivery(
            format=data.get("format", "markdown"),
            chapter_ids=_delivery_chapter_ids(data.get("chapter_ids")),
            allow_drafts=bool(data.get("allow_drafts", False)),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/deliveries", tags=["Story Delivery"])
async def create_story_delivery(data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).create_delivery(
            format=data.get("format", "markdown"),
            title=data.get("title"),
            source_story_commit_id=data.get("source_story_commit_id"),
            chapter_ids=_delivery_chapter_ids(data.get("chapter_ids")),
            author=data.get("author", ""),
            description=data.get("description", ""),
            language=data.get("language", "zh-CN"),
            cover_path=data.get("cover_path"),
            allow_drafts=bool(data.get("allow_drafts", False)),
            metadata=data.get("metadata") if isinstance(data.get("metadata"), dict) else None,
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/entities/{entity_id}/appearances", tags=["Story Delivery"])
async def get_entity_appearances(entity_id: str, project_id: str | None = None):
    """该实体在哪些章节有已登记的证据（2026-11-24 创作者缺失功能 5）。

    每条出场带 `via` 标注来源（relationship / cognition / thread）——
    「关系推断的出场」与「认知登记的出场」证据强度不同，不能混成一句「确定出场」。
    """
    try:
        context = get_project_context(project_id)
        return entity_appearances(context.story_store, entity_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/timeline", tags=["Story Delivery"])
async def get_story_timeline(project_id: str | None = None):
    """按故事时点组织的位置与事件（2026-11-24 创作者缺失功能 4）。只读。"""
    try:
        context = get_project_context(project_id)
        return build_timeline(context.story_store)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/word-count", tags=["Story Delivery"])
async def get_story_word_count(project_id: str | None = None):
    """全书字数：逐章 + 合计 + 目标（2026-11-24 创作者缺失功能 2）。"""
    try:
        context = get_project_context(project_id)
        return project_word_count(context.story_store, notes_root=context.notes_root)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.put("/story/word-count/target", tags=["Story Delivery"])
async def put_story_word_count_target(data: dict, project_id: str | None = None):
    """设/清全书字数目标。两个都传 `null` 就是清空。"""
    try:
        context = get_project_context(project_id)
        words = data.get("words")
        characters = data.get("characters")
        context.story_store.set_word_count_target(words=words, characters=characters)
        return {"target": context.story_store.get_word_count_target()}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/deliveries", tags=["Story Delivery"])
async def list_story_deliveries(limit: int = 50, project_id: str | None = None):
    try:
        return {"deliveries": get_story_narrative(project_id).list_deliveries(limit=limit)}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/deliveries/covers", tags=["Story Delivery"])
async def list_story_delivery_covers(project_id: str | None = None):
    """List valid PNG/JPEG/WebP cover images inside the project's notes directory."""
    try:
        notes_root = Path(get_story_narrative(project_id).notes_root).expanduser().resolve()
        if not notes_root.is_dir():
            return {"covers": []}
        allowed_suffixes = {".png", ".jpg", ".jpeg", ".webp"}
        covers: list[dict[str, object]] = []
        for dirpath, dirnames, filenames in os.walk(notes_root):
            dirnames[:] = sorted(
                d for d in dirnames
                if not d.startswith(".") and not (Path(dirpath) / d).is_symlink()
            )
            for name in sorted(filenames):
                if name.startswith(".") or len(covers) >= 100:
                    continue
                candidate = Path(dirpath) / name
                if candidate.suffix.lower() not in allowed_suffixes or candidate.is_symlink():
                    continue
                rel = candidate.relative_to(notes_root).as_posix()
                try:
                    loaded = NarrativeStore._load_validated_cover(notes_root, rel)
                except NarrativeError:
                    continue
                if loaded is None:
                    continue
                data, _ext, mime = loaded
                covers.append({"path": rel, "name": name, "size_bytes": len(data), "media_type": mime})
        return {"covers": covers}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/deliveries/covers/upload", tags=["Story Delivery"])
async def upload_story_delivery_cover(
    file: UploadFile = File(...),
    project_id: str | None = None,
):
    """Validate and save an uploaded PNG/JPEG/WebP cover under the project's <notes_root>/covers/."""
    try:
        max_bytes = 5 * 1024 * 1024
        data = await file.read(max_bytes + 1)
        if not data:
            raise NarrativeError("封面图片不能为空。", code="invalid_cover_format")
        if len(data) > max_bytes:
            raise HTTPException(status_code=413, detail={"code": "cover_too_large", "message": "封面图片不能超过 5 MiB。"})
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            ext, mime = "png", "image/png"
        elif data.startswith(b"\xff\xd8\xff"):
            ext, mime = "jpg", "image/jpeg"
        elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ext, mime = "webp", "image/webp"
        else:
            raise NarrativeError("封面图片仅支持有效的 PNG、JPEG 或 WebP 文件。", code="invalid_cover_format")

        notes_root = Path(get_story_narrative(project_id).notes_root).expanduser().resolve()
        covers_dir = notes_root / "covers"
        if covers_dir.is_symlink():
            raise NarrativeError("封面目录不允许使用符号链接。", code="invalid_cover_path")
        covers_dir.mkdir(parents=True, exist_ok=True)
        resolved_covers = covers_dir.resolve()
        if notes_root not in resolved_covers.parents:
            raise NarrativeError("封面目录越界。", code="invalid_cover_path")

        raw_name = Path(str(file.filename or "cover").replace("\\", "/")).name
        stem = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff_-]+", "-", Path(raw_name).stem).strip("-_")[:60] or "cover"
        target_name = f"{stem}.{ext}"
        target = resolved_covers / target_name
        if target.exists() or target.is_symlink():
            target_name = f"{stem}-{uuid.uuid4().hex[:8]}.{ext}"
            target = resolved_covers / target_name
        if target.is_symlink() or notes_root not in target.resolve().parents:
            raise NarrativeError("封面路径无效或越界。", code="invalid_cover_path")
        target.write_bytes(data)
        rel = target.resolve().relative_to(notes_root).as_posix()
        return {"path": rel, "name": target_name, "size_bytes": len(data), "media_type": mime}
    except HTTPException:
        raise
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/deliveries/cover-preview", tags=["Story Delivery"])
async def preview_story_delivery_cover(path: str, project_id: str | None = None):
    """Serve one validated project-relative cover image for delivery preview."""
    try:
        notes_root = Path(get_story_narrative(project_id).notes_root).expanduser().resolve()
        loaded = NarrativeStore._load_validated_cover(notes_root, path)
        if loaded is None:
            raise HTTPException(status_code=404, detail="cover image not specified")
        data, _ext, mime = loaded
        return Response(content=data, media_type=mime, headers={"Cache-Control": "no-store"})
    except HTTPException:
        raise
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/deliveries/{artifact_id}", tags=["Story Delivery"])
async def get_story_delivery(artifact_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_delivery(artifact_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/deliveries/{artifact_id}/download", tags=["Story Delivery"])
async def download_story_delivery(artifact_id: str, project_id: str | None = None):
    try:
        artifact = get_story_narrative(project_id).get_delivery(artifact_id)
        # `get_delivery` 已经把库里存的相对路径解析成绝对路径，并给出 `has_file`。
        # 这里再守一次：记录说自己指向哪不重要，必须仍在自己的交付目录里。
        path = Path(artifact.get("artifact_path") or "").expanduser().resolve()
        root = (get_project_context(project_id).vault_root / ".storyide" / "deliveries" / (project_id or _runtime_project_id())).resolve()
        if root not in path.parents or not path.is_file():
            # 自己的码：以前这句落到 `invalid_payload` 400，界面分不出"文件没了"和"请求写错了"。
            raise NarrativeError("delivery artifact file is unavailable", code="delivery_file_missing")
        # 2026-11-24 创作者缺失功能 1：epub/docx 是二进制，media_type 必须按格式给，
        # 否则浏览器会把它们当文本下载（或直接显示乱码）。
        media_type = {
            "html": "text/html",
            "markdown": "text/markdown",
            "txt": "text/plain; charset=utf-8",
            "epub": "application/epub+zip",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }.get(str(artifact["format"]), "application/octet-stream")
        return FileResponse(path, media_type=media_type, filename=path.name)
    except HTTPException:
        raise
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


api_router.include_router(chapters_api_router)

# 蓝图路由：与章节路由同层，但自带更窄的详情/目录预算（B04）。
api_router.include_router(blueprints_api_router)
api_router.include_router(plot_graphs_api_router)
api_router.include_router(plot_batches_api_router)


api_router.include_router(story_records_api_router)

# AM05：作者资料库的有界列表投影（重点/筛选/分页）。
api_router.include_router(story_materials_api_router)


api_router.include_router(agent_api_router)

# H50-10：作者计划控制面（默认关闭；config.storage.agent_plans_enabled 为真才提供服务）。
api_router.include_router(agent_plans_api_router)
# 0.8.0a1 实验性多 Agent 推演剧场 API。
api_router.include_router(simulations_api_router)
api_router.include_router(notifications_api_router)

# YMC01：外部工具（MCP）设置/发现/项目绑定入口。它是作者设置面，不是 Agent 消息入口。
api_router.include_router(mcp_api_router)


api_router.include_router(presentation_api_router)
app.include_router(public_presentation_router)


api_router.include_router(documents_api_router)

api_router.include_router(workspace_api_router)

api_router.include_router(exports_api_router)


api_router.include_router(discovery_api_router)


# ============================================================================
# Share Token Endpoints (authenticated)
# ============================================================================

api_router.include_router(sharing_api_router)


app.include_router(public_sharing_router)


# ============================================================================
# Register Routers
# ============================================================================

# Register routers with the main app
# Authentication is applied via router dependencies
# Appended last on purpose: existing routes keep their registration order, which the
# contract probe records by index.
api_router.include_router(auth_api_router)
api_router.include_router(identity_api_router)
app.include_router(health_router)
app.include_router(api_router)
app.include_router(pages_router)

# Factory apps copy only routes registered by the module-level application.
# Startup appends plugin routes to ``app.router.routes``; keeping this immutable
# template prevents a later app from inheriting plugins owned by an earlier one.
_STATIC_APP_ROUTES = tuple(app.router.routes)
# The schema and Swagger routes belong to whichever app is being built, not to the
# template: copying them would hand a locked-down factory app the docs routes of a
# module-level app that was created with authentication off (A0-6).
_DOCS_ROUTE_PATHS = frozenset({"/openapi.json", "/docs", "/redoc", "/api"})


# ============================================================================
# Startup warmup
# ============================================================================
# Pre-build the note index off the request path. Mid-warmup requests are safe
# (bulk_set is serialized and short-circuits on the fingerprint).
# Success is logged from inside bulk_set so we get a single line for both
# the initial build and any subsequent rebuilds triggered by external changes.
def _sweep_stale_archives() -> None:
    """Compatibility entry point for the archive temporary-file service."""

    sweep_stale_archives()


def _warmup_note_index(notes_dir: str | None = None) -> asyncio.Task[Any]:
    async def _build() -> None:
        try:
            await asyncio.to_thread(
                ensure_index_built,
                notes_dir or current_runtime().config['storage']['notes_dir'],
            )
        except Exception as exc:
            logger.warning("Vault index rebuild failed (will retry on first request): %s", exc)

    return asyncio.create_task(_build(), name="note-index-warmup")


def _recover_story_jobs(runtime: AppRuntime | None = None) -> None:
    """Recover durable Story jobs and document batches before the first request."""
    runtime = runtime or current_runtime()
    try:
        projects = context_for_runtime(runtime).story_store.list_projects(ensure_default=False)
        for project in projects:
            try:
                recovered = get_story_jobs(project["id"]).recover_expired()
                if recovered:
                    logger.warning(
                        "Recovered %d expired Story job lease(s) for project %s as outcome_unknown",
                        len(recovered),
                        project["id"],
                    )
            except Exception as exc:
                logger.warning("Story job recovery failed for project %s: %s", project["id"], exc)
            try:
                from .story_engine_recovery import recover_story_engine_batches

                context = context_for_runtime(runtime, project["id"])
                outcomes = recover_story_engine_batches(context.story_store, str(context.notes_root))
                for outcome in outcomes:
                    if outcome.get("sync_status") in {
                        "sync_pending",
                        "outcome_unknown",
                        "recovery_failed",
                    }:
                        logger.warning(
                            "Story engine document recovery for project %s remains %s (%s)",
                            project["id"],
                            outcome.get("sync_status"),
                            outcome.get("error_code") or "unknown",
                        )
            except Exception as exc:
                logger.warning(
                    "Story engine document recovery failed for project %s: %s",
                    project["id"],
                    exc,
                )
    except Exception as exc:
        logger.warning("Story job recovery skipped: %s", exc)


async def _start_story_agents() -> None:
    """Wake durable Agent attempts left queued by a previous app process."""
    try:
        projects = get_story_store().list_projects(ensure_default=False)
        await get_story_agent_service().start(project["id"] for project in projects)
    except Exception as exc:
        # Agent state remains in SQLite and can still be discovered by the
        # first timeline request; startup must not make the whole editor fail.
        logger.warning("Agent supervisor recovery skipped: %s", exc)


def _ensure_startup_backup(runtime: AppRuntime) -> None:
    """启动时补一次过期备份；失败只记日志，不让应用起不来。"""

    from .story_backup import ensure_fresh_backup, storage_backup_limits
    from .story_state import StoryStateStore

    notes_root = Path(runtime.config["storage"]["notes_dir"]).expanduser().resolve()
    store = StoryStateStore(notes_root, project_id=runtime.project_id)
    keep, max_bytes = storage_backup_limits(runtime.config)
    created = ensure_fresh_backup(store, notes_root, keep=keep, max_total_bytes=max_bytes)
    if created:
        logger.info("Startup backup created under %s", notes_root / ".storyide" / "backups")


@asynccontextmanager
async def _runtime_lifespan(_application, *, runtime: AppRuntime | None = None):
    """Compatibility facade over the bootstrap-owned runtime lifecycle."""
    runtime = runtime or getattr(_application.state, "runtime", _default_runtime)
    hooks = LifecycleHooks(
        prepare_directories=lambda active: ensure_directories(active.config),
        start_plugins=lambda active, application: _start_runtime_plugins(active, application),
        stop_plugins=lambda active: _stop_runtime_plugins(active),
        sweep_archives=lambda _active: _sweep_stale_archives(),
        recover_story_jobs=lambda _active: _recover_story_jobs(),
        start_note_index=lambda active: _warmup_note_index(
            active.config['storage']['notes_dir']
        ),
        recover_story_agents=lambda _active: _start_story_agents(),
        # 2026-11-24 harness 连接层审计 P2：启动时核对发行物，别等作者发第一条消息才炸。
        # 失败不崩（`create_lifespan` 里只记日志），由 `/health/ready` 报 503。
        verify_harness=lambda _active: verify_harness_runtime(),
        # 2026-11-28 审计 A2：备份过期就补一次。以前只有手动触发，
        # 实测停在 20 天前也没人知道。
        ensure_backup=lambda active: _ensure_startup_backup(active),
    )
    async with create_lifespan(runtime, hooks)(_application):
        yield


def create_app(snapshot=None) -> FastAPI:
    """Create an app bound to an isolated configuration and resource runtime.

    ``backend.main:app`` remains the distribution entry point. The factory is
    used by tests and embedded hosts that need more than one temporary vault in
    a process.
    """
    if snapshot is None or snapshot is _config_snapshot:
        return app
    runtime = AppRuntime(snapshot)

    @asynccontextmanager
    async def lifespan(application):
        async with _runtime_lifespan(application, runtime=runtime):
            yield

    settings = runtime.config
    auth_required_by_config = bool(settings.get('authentication', {}).get('enabled', False)) or bool(
        settings.get('identity', {}).get('url')
    )
    public_docs_enabled = not auth_required_by_config
    application = FastAPI(
        title=settings['app']['name'],
        version=settings['app']['version'],
        docs_url='/api' if public_docs_enabled else None,
        openapi_url='/openapi.json' if public_docs_enabled else None,
        redoc_url=None,
        openapi_tags=tags_metadata,
        lifespan=lifespan,
    )
    application.state.static_root = static_path
    application.state.themes_dir = THEMES_DIR
    application.state.locales_dir = LOCALES_DIR
    application.router.routes.extend(
        copy.copy(route)
        for route in _STATIC_APP_ROUTES
        if getattr(route, "path", "") not in _DOCS_ROUTE_PATHS
    )
    application.exception_handlers.update(app.exception_handlers)
    session_secret = local_session_secret(settings)
    configure_app_middleware(
        application,
        settings,
        runtime=runtime,
        session_secret=session_secret,
        auth_required_by_config=auth_required_by_config,
    )
    application.state.runtime = runtime
    return application


# Assigning the lifespan after all route setup keeps the current module layout
# intact while replacing deprecated startup decorators with one app lifecycle.
app.router.lifespan_context = _runtime_lifespan


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host=config['server']['host'],
        port=config['server']['port'],
        reload=config['server']['reload']
    )
