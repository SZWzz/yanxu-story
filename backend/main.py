"""
StoryIDE - Local-first narrative writing workspace
Main FastAPI application
"""

from fastapi import FastAPI, HTTPException, UploadFile, File, Request, Form, Depends, APIRouter, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from starlette.middleware.sessions import SessionMiddleware
from starlette.background import BackgroundTask
import os
import asyncio
import re
import mimetypes
import tempfile
import time
import yaml
import json
import logging
import zipfile
import shutil
import threading
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, List, Mapping, Optional
from html import escape as html_escape
from urllib.parse import quote_plus, parse_qs, urlparse
import hashlib
import aiofiles
from datetime import datetime
import bcrypt
import secrets
import uuid
from pydantic import ValidationError
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

logger = logging.getLogger("uvicorn.error")

from .utils import (
    scan_notes_fast_walk,
    ensure_index_built,
    get_note_content,
    save_note,
    delete_note,
    search_notes,
    create_note_metadata,
    ensure_directories,
    create_folder,
    move_note,
    move_folder,
    rename_folder,
    delete_folder,
    save_uploaded_image,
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
from .project_context import ProjectContextRegistry
from .story_documents import ChapterDocumentAdapter
from .plugins import PluginManager
from .themes import get_available_themes, get_theme_css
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
from .story_state import ENTITY_KINDS, RELATION_TYPES, StoryStateError, StoryStateStore
from .ai import (
    ModelRequest,
    ProviderError,
    get_model_settings,
    list_provider_models,
    normalize_reasoning_effort,
    test_provider as run_provider_test,
    update_model_settings,
)
from .story_jobs import DurableJobService, JobError
from .story_job_worker import StoryJobWorker
from .story_narrative import NarrativeError, NarrativeStore
from .story_rag import (
    get_embedding_settings,
    get_rag_settings,
    get_reranker_settings,
    retrieve_story_context,
    update_embedding_settings,
    update_rag_settings,
    update_reranker_settings,
)
from .story_knowledge import (
    apply_tag_batch,
    build_unified_graph,
    ensure_story_entry,
    get_note_backlink_view,
    preview_tag_batch,
    read_story_rule_documents,
    story_rule_module_for_path,
    delete_story_record,
    sync_story_rule_documents,
    sync_story_record,
    update_note_tags,
)
from .context_builder import build_context
from .agent import AgentError, AgentService, AgentStore
from .agent_models import build_agent_model
from .agent_runtime import AgentRuntime
from .agent_runtime_config import AgentRuntimeConfigError, get_agent_runtime_mode
from .agent_runtime_store import AgentRuntimeStore, RuntimeStoreError
from .agent_runtime_worker import AgentRuntimeWorker
from .agent_canon import AgentCanonService, CanonProposalError
from .agent_policy import AgentPolicyError, normalize_tool_arguments
from .agent_tools import TOOL_SPECS
from .story_review import ReviewError, ReviewService
from .story_backup import BackupError, create_story_backup, restore_story_backup
from .story_semantics import (
    SemanticError,
    analyze_story_document,
    apply_refactor,
    find_story_references,
    preview_refactor,
)

# Load configuration
config_path = Path(__file__).parent.parent / "config.yaml"
with open(config_path, 'r', encoding='utf-8') as f:
    config = yaml.safe_load(f)

# Load version from VERSION file (single source of truth)
version_path = Path(__file__).parent.parent / "VERSION"
if not version_path.exists():
    raise FileNotFoundError("VERSION file not found. Please create it with the current version number.")
with open(version_path, 'r', encoding='utf-8') as f:
    version = f.read().strip()
    config['app']['version'] = version

# App name: APP_NAME env var > app.name in config.yaml. An empty value is
# treated as unset (matches Docker convention and DEFAULT_THEME below), since a
# blank name would leave the UI and the login page unlabeled.
_app_name_source = "config.yaml"
if os.environ.get('APP_NAME', '').strip():
    config['app']['name'] = os.environ['APP_NAME'].strip()
    _app_name_source = "APP_NAME env var"
logger.info("App name: %s (from %s)", config['app']['name'], _app_name_source)

# Environment variable overrides for authentication settings
# Allows different configs for local vs production deployments
if 'AUTHENTICATION_ENABLED' in os.environ:
    auth_enabled = os.getenv('AUTHENTICATION_ENABLED', 'false').lower() in ('true', '1', 'yes')
    config['authentication']['enabled'] = auth_enabled
    logger.info("Authentication %s (from AUTHENTICATION_ENABLED env var)", 'ENABLED' if auth_enabled else 'DISABLED')
else:
    logger.info("Authentication %s (from config.yaml)", 'ENABLED' if config.get('authentication', {}).get('enabled', False) else 'DISABLED')

# Password configuration priority:
# 1. AUTHENTICATION_PASSWORD env var (hashed at startup)
# 2. authentication.password in config.yaml (hashed at startup)
# Default password is "admin" if nothing is configured
if 'AUTHENTICATION_PASSWORD' in os.environ:
    plain_password = os.getenv('AUTHENTICATION_PASSWORD', '').strip()
    if plain_password:
        config['authentication']['password_hash'] = bcrypt.hashpw(
            plain_password.encode('utf-8'), 
            bcrypt.gensalt()
        ).decode('utf-8')
        logger.info("Password loaded from AUTHENTICATION_PASSWORD env var")
    else:
        logger.warning("AUTHENTICATION_PASSWORD env var is empty - ignoring")
elif config.get('authentication', {}).get('password', '').strip():
    plain_password = config['authentication']['password'].strip()
    config['authentication']['password_hash'] = bcrypt.hashpw(
        plain_password.encode('utf-8'), 
        bcrypt.gensalt()
    ).decode('utf-8')
    del config['authentication']['password']
    logger.info("Password loaded from config.yaml")

# Allow secret key to be set via environment variable (for session security)
if 'AUTHENTICATION_SECRET_KEY' in os.environ:
    config['authentication']['secret_key'] = os.getenv('AUTHENTICATION_SECRET_KEY')
    logger.info("Secret key loaded from AUTHENTICATION_SECRET_KEY env var")

# API key configuration for external integrations (MCP servers, scripts, etc.)
# Priority: AUTHENTICATION_API_KEY env var > authentication.api_key in config.yaml
if 'AUTHENTICATION_API_KEY' in os.environ:
    api_key_value = os.getenv('AUTHENTICATION_API_KEY', '').strip()
    if api_key_value:
        config['authentication']['api_key'] = api_key_value
        logger.info("API key loaded from AUTHENTICATION_API_KEY env var")
    else:
        config['authentication']['api_key'] = ''
elif config.get('authentication', {}).get('api_key', '').strip():
    logger.info("API key loaded from config.yaml")
else:
    config['authentication']['api_key'] = ''

# Warnings for missing authentication methods (only when auth is enabled)
if config.get('authentication', {}).get('enabled', False):
    _has_password = bool(config.get('authentication', {}).get('password_hash', ''))
    _has_api_key = bool(config.get('authentication', {}).get('api_key', '').strip())
    _secret_key = config.get('authentication', {}).get('secret_key', '')
    _is_default_secret = _secret_key in ('', 'change_this_to_a_random_secret_key_in_production')
    
    if not _has_password and not _has_api_key:
        logger.critical("Authentication enabled but NO auth methods configured - ALL access will be denied!")
    else:
        if not _has_password:
            logger.warning("No password configured - web UI login will not work")
        if not _has_api_key:
            logger.warning("No API key configured - external integrations will require session cookies")
    
    if _is_default_secret:
        logger.critical("Using default secret_key - sessions can be forged! Change it in config.yaml")

# Storage paths: env vars override config.yaml. Logged either way so the
# resolved location is visible at startup.
_notes_source = "config.yaml"
if 'NOTES_DIR' in os.environ:
    config['storage']['notes_dir'] = os.getenv('NOTES_DIR')
    _notes_source = "NOTES_DIR env var"
logger.info("Notes directory: %s (from %s)", config['storage']['notes_dir'], _notes_source)

_plugins_source = "config.yaml"
if 'PLUGINS_DIR' in os.environ:
    config['storage']['plugins_dir'] = os.getenv('PLUGINS_DIR')
    _plugins_source = "PLUGINS_DIR env var"
logger.info("Plugins directory: %s (from %s)", config['storage']['plugins_dir'], _plugins_source)

# Story state is scoped to the configured vault root and one explicit project
# id.  A future multi-project host can create one StoryStateStore per
# ProjectContext without changing the domain API.
_story_project_id = os.getenv(
    'STORY_PROJECT_ID',
    config.get('story', {}).get('project_id', 'default'),
).strip() or 'default'
logger.info("Story project id: %s", _story_project_id)
_project_contexts = ProjectContextRegistry(default_project_id=_story_project_id)

# Agent Runtime workers are process-local executors; their queues are only a
# wake-up optimization. Attempts, leases and events remain durable in SQLite.
_agent_runtime_workers: dict[str, AgentRuntimeWorker] = {}
_agent_runtime_tasks: set[asyncio.Task] = set()
_agent_runtime_threads: set[threading.Thread] = set()
_agent_runtime_thread_projects: dict[threading.Thread, str] = {}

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
    {"name": "Plugins", "description": "Plugin management"},
    {"name": "System", "description": "Health checks and configuration"},
]

# Initialize app
app = FastAPI(
    title=config['app']['name'],
    version=config['app']['version'],
    docs_url='/api', # Default is /docs
    redoc_url=None,    # Disable ReDoc at /redoc
    openapi_tags=tags_metadata
)

# CORS middleware configuration
# Use config.yaml to control allowed origins (default: ["*"] for self-hosted simplicity)
allowed_origins = config.get('server', {}).get('allowed_origins', ["*"])
# Starlette swaps the wildcard for the requesting Origin once a cookie is present,
# so "*" plus credentials would allow credentialed reads from any origin.
_allow_credentials = "*" not in allowed_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)
logger.info("CORS allowed origins: %s", allowed_origins)

# The vendored libraries are served from here rather than a CDN, so nothing
# compresses them for us. The threshold leaves small responses alone, where the
# gzip header would cost more than it saves.
app.add_middleware(GZipMiddleware, minimum_size=1000)

# ===========================================================
# =================
# Security Helpers
# ============================================================================

def safe_error_message(error: Exception, user_message: str = "An error occurred") -> str:
    """
    Return safe error message for API responses.
    In debug mode, returns full error details.
    In production, returns generic message and logs full details server-side.
    
    Args:
        error: The caught exception
        user_message: User-friendly message to show in production
    
    Returns:
        Safe error message string
    """
    error_details = f"{type(error).__name__}: {str(error)}"
    
    # Always log the full error server-side
    logger.error(error_details)
    
    # In debug mode, return detailed error to help with development
    if config.get('server', {}).get('debug', False):
        return error_details
    
    # In production, return generic message (full details already logged)
    return user_message

# Session middleware for authentication
# Security: Session ID is regenerated after login to prevent session fixation attacks
app.add_middleware(
    SessionMiddleware,
    secret_key=config.get('authentication', {}).get('secret_key', 'insecure_default_key_change_this'),
    max_age=config.get('authentication', {}).get('session_max_age', 604800),  # 7 days default
    same_site='lax',  # Prevents CSRF attacks
    https_only=False  # Set to True if using HTTPS in production
)

# Demo mode - Centralizes all demo-specific restrictions
# When DEMO_MODE=true, enables rate limiting and other demo protections
# Add additional demo restrictions here as needed (e.g., disable certain features)
DEMO_MODE = os.getenv('DEMO_MODE', 'false').lower() in ('true', '1', 'yes')
ALREADY_DONATED = os.getenv('ALREADY_DONATED', 'false').lower() in ('true', '1', 'yes')

# Upload size limits (in MB) - configurable via environment variables
UPLOAD_MAX_IMAGE_MB = int(os.getenv('UPLOAD_MAX_IMAGE_MB', '10'))
UPLOAD_MAX_AUDIO_MB = int(os.getenv('UPLOAD_MAX_AUDIO_MB', '50'))
UPLOAD_MAX_VIDEO_MB = int(os.getenv('UPLOAD_MAX_VIDEO_MB', '100'))
UPLOAD_MAX_PDF_MB = int(os.getenv('UPLOAD_MAX_PDF_MB', '20'))
UPLOAD_MAX_NOTE_MB = int(os.getenv('UPLOAD_MAX_NOTE_MB', '10'))

# Ceiling on a folder/vault zip archive, measured on the files going in. Checked
# before any zipping starts so an oversized request fails at once instead of
# after spending the CPU. Raise it if your vault is bigger than this and you are
# happy to wait: the work is roughly 100 MB/s, and the archive needs that much
# free temp disk while it is being built.
ARCHIVE_MAX_FOLDER_MB = int(os.getenv('ARCHIVE_MAX_FOLDER_MB', '500'))

# Shortest query the search endpoint will act on. A single character matches
# most of a vault and cannot use the search index, so answering it means reading
# every note for a result nobody wants. Mirrored by SEARCH_MIN_QUERY_LENGTH in
# frontend/app.js, which stops sending those queries in the first place.
SEARCH_MIN_QUERY_LENGTH = 2

# Autosave debounce in milliseconds (applies to note typing AND drawing PNG autosave).
try:
    _autosave_raw = int(os.getenv(
        'AUTOSAVE_DELAY_MS',
        str(config.get('ui', {}).get('autosave_delay_ms', 1000))
    ))
except (TypeError, ValueError):
    _autosave_raw = 1000
AUTOSAVE_DELAY_MS = max(250, min(60000, _autosave_raw))

# Themes directory (single source of truth reused by /api/themes, exports, share view,
# and the default-theme validation below).
THEMES_DIR = Path(__file__).parent.parent / "themes"

# Default UI theme for browsers that do not have a saved preference yet.
# Priority: DEFAULT_THEME env var > ui.default_theme in config.yaml > 'light'.
# Invalid values are logged with their source and coerced back to 'light' so a
# bad config can never lock users out of the UI. Empty-string env var is treated
# as unset (matches Docker convention and how NOTES_DIR/PLUGINS_DIR behave above).
_theme_source = "config.yaml"
if os.environ.get('DEFAULT_THEME'):
    _theme_raw = os.environ['DEFAULT_THEME']
    _theme_source = "DEFAULT_THEME env var"
else:
    _theme_raw = config.get('ui', {}).get('default_theme') or 'light'
DEFAULT_THEME = str(_theme_raw).strip() or 'light'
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

_share_origin_source = "config.yaml"
if os.environ.get('SHARE_PUBLIC_ORIGIN', '').strip():
    _share_origin_raw = os.environ['SHARE_PUBLIC_ORIGIN']
    _share_origin_source = "SHARE_PUBLIC_ORIGIN env var"
else:
    _share_origin_raw = config.get('server', {}).get('share_public_origin') or ''
SHARE_PUBLIC_ORIGIN = _normalize_share_public_origin(_share_origin_raw)
if (_share_origin_raw or '').strip() and not SHARE_PUBLIC_ORIGIN:
    logger.warning(
        "Configured share_public_origin %r (from %s) is not a valid http(s) URL; ignoring",
        _share_origin_raw.strip(),
        _share_origin_source,
    )
elif SHARE_PUBLIC_ORIGIN:
    logger.info("Share public origin: %s (from %s)", SHARE_PUBLIC_ORIGIN, _share_origin_source)

if DEMO_MODE:
    # Enable rate limiting for demo deployments
    limiter = Limiter(key_func=get_remote_address, default_limits=["200/hour"])
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    logger.info("DEMO MODE enabled - Rate limiting active")
else:
    # Production/self-hosted mode - no restrictions
    # Create a dummy limiter that doesn't actually limit
    class DummyLimiter:
        def limit(self, *args, **kwargs):
            def decorator(func):
                return func
            return decorator
    limiter = DummyLimiter()

# Ensure required directories exist
ensure_directories(config)

# Initialize plugin manager
plugin_manager = PluginManager(
    config['storage']['plugins_dir'],
    notes_dir=config['storage']['notes_dir'],
    config=config,
)

# Run app startup hooks
plugin_manager.dispatch('on_app_startup')


mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/woff2", ".woff2")

# Mount static files
static_path = Path(__file__).parent.parent / "frontend"


class VersionedStaticFiles(StaticFiles):
    """StaticFiles that lets browsers keep version-addressed assets indefinitely.

    Two kinds of URL can never change content for a given address: anything asked
    for with a ?v=<release> query (our own scripts, see _render_app_name_html) and
    the vendored bundler chunks, whose filenames embed a content hash. Caching
    those forever removes a revalidation round trip per file on every page load,
    which for a Mermaid diagram alone is two dozen of them. The HTML that names
    them always revalidates, so an upgraded client still picks up new URLs at once.

    Everything else keeps the default last-modified revalidation.
    """

    IMMUTABLE = "public, max-age=31536000, immutable"

    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        content_hashed = scope.get("path", "").startswith("/vendor/mermaid/chunks/")
        if "v" in query or content_hashed:
            response.headers["Cache-Control"] = self.IMMUTABLE
        return response


app.mount("/static", VersionedStaticFiles(directory=static_path), name="static")


def _check_vendored_assets() -> None:
    """Warn if the UI references browser libraries that were never downloaded.

    Reads the expected set out of index.html rather than keeping a second list in
    sync, so adding a library or changing its path cannot silently escape this.
    Only entry points are checked, not every font or lazy-loaded chunk.
    """
    index_file = static_path / "index.html"
    if not index_file.exists():
        return

    try:
        markup = index_file.read_text(encoding="utf-8")
    except OSError:
        return

    referenced = set(re.findall(r'["\']/static/(vendor/[^"\']+)["\']', markup))
    missing = sorted(path for path in referenced if not (static_path / path).exists())
    if not missing:
        logger.info("Vendored browser libraries: %d present", len(referenced))
        return

    logger.warning(
        "%d of %d vendored browser libraries are missing - the web UI will not load",
        len(missing), len(referenced),
    )
    for path in missing[:5]:
        logger.warning("    missing: frontend/%s", path)
    if len(missing) > 5:
        logger.warning("    ... and %d more", len(missing) - 5)
    logger.warning("    Fix with: python scripts/vendor_assets.py")


_check_vendored_assets()


# __APP_VERSION__ lands in a query string in index.html and in the service worker's
# copy of that same URL. Both must resolve to identical text or the worker precaches
# an address the page never asks for, so they share this one encoded value.
version_token = quote_plus(version)


# The app name is admin-controlled configuration rather than user input, but it
# still has to be escaped for the context it lands in: an unescaped quote or
# angle bracket in the name would corrupt the HTML attribute or JSON string
# literal it is substituted into.
def _render_app_name_html(content: str) -> str:
    """Substitute __APP_NAME__ and __APP_VERSION__ placeholders in an HTML document.

    The version turns our own scripts into per-release URLs. Without it an upgraded
    client can pair new HTML with the previous app.js still held by the service
    worker, which breaks the page until a manual reload.
    """
    content = content.replace('__APP_NAME__', html_escape(config['app']['name'], quote=True))
    return content.replace('__APP_VERSION__', version_token)


def _render_app_name_json(content: str) -> str:
    """Substitute __APP_NAME__ placeholders inside JSON string literals."""
    return content.replace('__APP_NAME__', json.dumps(config['app']['name'])[1:-1])


def _html_page_response(content: str, request: Request) -> Response:
    """Serve a rendered page that always revalidates but rarely re-downloads.

    no-cache stops a browser from pairing a cached page with scripts from a
    different release; the ETag, taken from the rendered bytes themselves, turns
    that revalidation into a 304 whenever nothing actually changed.
    """
    etag = '"' + hashlib.sha256(content.encode('utf-8')).hexdigest()[:16] + '"'
    headers = {"Cache-Control": "no-cache", "ETag": etag}
    if_none_match = request.headers.get("if-none-match", "")
    if etag in [tag.strip().removeprefix("W/") for tag in if_none_match.split(",")]:
        return Response(status_code=304, headers=headers)
    return HTMLResponse(content=content, headers=headers)


# PWA manifest - served from root rather than /static because the service worker
# serves /static/ cache-first, which would pin a stale app name.
@app.get("/manifest.json", include_in_schema=False)
# Fetched on every page load alongside /sw.js, so this tracks the catch-all page limit.
@limiter.limit("120/minute")
async def pwa_manifest(request: Request):
    """Serve the PWA manifest with the configured app name injected."""
    manifest_path = static_path / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="Manifest not found")
    async with aiofiles.open(manifest_path, 'r', encoding='utf-8') as f:
        content = await f.read()
    return Response(content=_render_app_name_json(content), media_type="application/manifest+json")


# PWA Service Worker - must be served from root for proper scope
@app.get("/sw.js", include_in_schema=False)
# Fetched on every page load alongside /manifest.json.
@limiter.limit("120/minute")
async def service_worker(request: Request):
    """Serve the PWA service worker from root path for proper scope.
    Injects the app version from VERSION file for cache invalidation."""
    sw_path = static_path / "sw.js"
    if sw_path.exists():
        async with aiofiles.open(sw_path, 'r', encoding='utf-8') as f:
            content = await f.read()
        # Same token as index.html: it names the cache and the precached app.js URL
        content = content.replace('__APP_VERSION__', version_token)
        return Response(content=content, media_type="application/javascript")
    raise HTTPException(status_code=404, detail="Service worker not found")


# ============================================================================
# Custom Exception Handlers
# ============================================================================

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """
    Custom exception handler for HTTP exceptions.
    Handles 401 errors specially:
    - For API requests: return JSON error
    - For page requests: redirect to login
    """
    # Only handle 401 errors specially
    if exc.status_code == 401:
        # Check if this is an API request
        if request.url.path.startswith('/api/'):
            return JSONResponse(
                status_code=401,
                content={"detail": exc.detail}
            )
        
        # For page requests, redirect to login
        return RedirectResponse(url='/login', status_code=303)
    
    # For all other HTTP exceptions, return default JSON response
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail}
    )


# ============================================================================
# Authentication Helpers
# ============================================================================

# Security schemes for API authentication (auto_error=False for optional auth)
# These are automatically added to OpenAPI docs (/api)
bearer_scheme = HTTPBearer(auto_error=False, description="Bearer token authentication")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="API key header authentication")


def auth_enabled() -> bool:
    """Check if authentication is enabled in config"""
    return config.get('authentication', {}).get('enabled', False)


def get_api_key() -> str:
    """Get the configured API key (empty string if not set)"""
    return config.get('authentication', {}).get('api_key', '').strip()


def verify_api_key(provided_key: str) -> bool:
    """
    Verify an API key using constant-time comparison.
    
    Uses secrets.compare_digest to prevent timing attacks where an attacker
    could determine the correct key by measuring response times.
    
    Args:
        provided_key: The API key provided in the request
        
    Returns:
        True if the key is valid, False otherwise
    """
    configured_key = get_api_key()
    
    # No API key configured = API key auth disabled
    if not configured_key:
        return False
    
    # Empty provided key is always invalid
    if not provided_key:
        return False
    
    # Constant-time comparison to prevent timing attacks
    try:
        return secrets.compare_digest(provided_key.encode('utf-8'), configured_key.encode('utf-8'))
    except Exception:
        return False


async def require_auth(
    request: Request,
    bearer_credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_api_key: Optional[str] = Depends(api_key_header)
):
    """
    Dependency to require authentication on protected routes.
    
    Supports two authentication methods:
    1. Session-based auth (web UI login with password)
    2. API key auth (for external integrations like MCP servers)
    
    API key can be provided via:
    - Authorization: Bearer YOUR_API_KEY
    - X-API-Key: YOUR_API_KEY
    
    Raises:
        HTTPException: 401 if authentication fails
    """
    if not auth_enabled():
        return  # Auth disabled, allow all
    
    # Method 1: Check Bearer token (parsed by FastAPI's HTTPBearer)
    if bearer_credentials and verify_api_key(bearer_credentials.credentials):
        return  # Valid Bearer token - authenticated
    
    # Method 2: Check X-API-Key header (parsed by FastAPI's APIKeyHeader)
    if x_api_key and verify_api_key(x_api_key):
        return  # Valid API key header - authenticated
    
    # Method 3: Check session-based authentication (web UI)
    if request.session.get('authenticated'):
        return  # Valid session - authenticated
    
    # No valid authentication method - deny access
    raise HTTPException(status_code=401, detail="Not authenticated")


def verify_password(password: str) -> bool:
    """Verify password against stored hash"""
    password_hash = config.get('authentication', {}).get('password_hash', '')
    if not password_hash:
        return False
    
    try:
        return bcrypt.checkpw(password.encode('utf-8'), password_hash.encode('utf-8'))
    except Exception as e:
        logger.error("Password verification error: %s", e)
        return False


# ============================================================================
# Authentication Routes
# ============================================================================

@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
async def login_page(request: Request, error: str = None):
    """Serve the login page"""
    if not auth_enabled():
        return RedirectResponse(url="/", status_code=303)
    
    # If already authenticated, redirect to home
    if request.session.get('authenticated'):
        return RedirectResponse(url="/", status_code=303)
    
    # Serve login page
    login_path = static_path / "login.html"
    async with aiofiles.open(login_path, 'r', encoding='utf-8') as f:
        content = await f.read()
    
    # Inject app name throughout the login page
    content = _render_app_name_html(content)
    content = content.replace('__DEFAULT_THEME__', DEFAULT_THEME)
    
    return _html_page_response(content, request)


@app.post("/login", include_in_schema=False)
async def login(request: Request, password: str = Form(...)):
    """Handle login form submission"""
    if not auth_enabled():
        return RedirectResponse(url="/", status_code=303)
    
    # Verify password
    if verify_password(password):
        # Session regeneration: Clear old session to prevent session fixation attacks
        # This forces the creation of a new session ID after successful authentication
        request.session.clear()
        
        # Set authenticated flag in the NEW session
        request.session['authenticated'] = True
        return RedirectResponse(url="/", status_code=303)
    else:
        # Redirect back to login with error code (frontend will translate)
        return RedirectResponse(url="/login?error=incorrect_password", status_code=303)


@app.get("/logout", include_in_schema=False)
async def logout_get_not_allowed():
    """Reject GET so the SPA catch-all cannot serve the app here, and so
    <img src="/logout"> cannot clear the session (use POST instead)."""
    return Response(status_code=405, headers={"Allow": "POST"})


@app.post("/logout", include_in_schema=False)
async def logout(request: Request):
    """Log out the current user.

    POST-only so a third-party page cannot force logout via a GET (e.g. <img src>).
    """
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)

# ============================================================================
# Routers with Authentication
# ============================================================================

# Create API router with authentication dependency applied globally
api_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_auth)]  # Apply auth to ALL routes in this router
)

# Create pages router with authentication dependency applied globally
pages_router = APIRouter(
    dependencies=[Depends(require_auth)]  # Apply auth to ALL routes in this router
)


def get_story_store(project_id: str | None = None) -> StoryStateStore:
    """Return a project-scoped StoryIDE store for the current document vault."""
    store = get_project_context(project_id).story_store
    # Keep the legacy implicit default available to old callers, but do not
    # allow an arbitrary deleted/unknown project id to recreate Story rows.
    if project_id is not None and project_id != _story_project_id:
        store.get_project(create_if_missing=False)
    return store


def get_global_story_store() -> StoryStateStore:
    """Return the app-level settings store for the current vault.

    The SQLite file is shared by all project contexts. Global AI/RAG settings
    use this explicit default context while story data and search results keep
    their caller-supplied project context.
    """
    return get_project_context().story_store


def get_project_context(project_id: str | None = None):
    """Return a cached context while keeping the current single-app runtime."""
    return _project_contexts.get(
        config['storage']['notes_dir'],
        _story_project_id if project_id is None else project_id,
    )


def get_project_notes_dir(project_id: str | None = None, *, create: bool = False) -> str:
    """Resolve the document root for one known story project."""
    project_id = _story_project_id if project_id is None else project_id
    catalog = get_project_context().story_store
    known_projects = {project["id"] for project in catalog.list_projects()}
    if project_id not in known_projects:
        raise StoryStateError(f"project not found: {project_id}")

    context = get_project_context(project_id)
    notes_dir = context.notes_root
    if create:
        context.ensure_notes_root()
    return str(notes_dir)


def ensure_story_project_document_structure(project_id: str) -> str:
    """Provision the current project's document root.

    The returned directory is the project document root. The Files panel
    renders it as a visible ``<project_id>/`` root, while implementation files
    remain outside the author-facing tree.
    """
    notes_dir = get_project_notes_dir(project_id, create=True)
    return notes_dir


def sync_saved_story_rule_document(
    notes_dir: str,
    note_path: str,
    project_id: str | None,
) -> dict | None:
    """Reconcile a saved root rule document without failing the file save."""

    module = story_rule_module_for_path(note_path)
    if module is None:
        return None
    resolved_project_id = project_id or _story_project_id
    try:
        result = sync_story_rule_documents(notes_dir, get_story_store(project_id))
        result["trigger_module"] = module
        return result
    except Exception as exc:
        # Markdown remains the author's saved source even if a structured
        # import encounters an unexpected storage/parser problem. Surface an
        # explicit state to the UI and keep the next save retryable.
        logger.exception("Story rule sync failed for project %s (%s)", resolved_project_id, module)
        return {
            "project_id": resolved_project_id,
            "trigger_module": module,
            "status": "error",
            "changed": False,
            "created": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
            "updated": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
            "deleted": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
            "skipped": {key: 0 for key in ("entities", "relationships", "facts", "threads")},
            "errors": [safe_error_message(exc, "规则文档未能同步到故事数据")],
            "warnings": [],
            "documents": {},
        }


def defer_story_rule_document_sync(
    note_path: str,
    project_id: str | None,
) -> dict | None:
    """Describe a rule-document save that only persisted Markdown.

    The editor uses this for autosave.  A draft must remain recoverable on
    disk, but it must not become Story canon until the author explicitly saves
    or leaves the editor.
    """

    module = story_rule_module_for_path(note_path)
    if module is None:
        return None
    return {
        "project_id": project_id or _story_project_id,
        "trigger_module": module,
        "status": "deferred",
        "changed": False,
        "reason": "author_draft",
    }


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


def get_agent_service(project_id: str | None = None) -> AgentService:
    """Return the global Agent envelope with an optional project scope."""
    normalized_project_id = str(project_id or "").strip()
    if normalized_project_id:
        context = get_project_context(normalized_project_id)
        context.story_store.get_project(create_if_missing=False)
        project_store = context.story_store
        notes_root = get_project_notes_dir(normalized_project_id, create=True)
    else:
        project_store = None
        notes_root = None
    return AgentService(
        AgentStore(get_global_story_store()),
        project_store=project_store,
        notes_root=notes_root,
    )


def get_agent_runtime_store() -> AgentRuntimeStore:
    """Bind runtime tables to the same shared SQLite file as AgentStore."""

    return AgentRuntimeStore(get_global_story_store())


def _agent_runtime_worker(project_id: str) -> AgentRuntimeWorker:
    normalized_project_id = str(project_id or "").strip()
    worker = _agent_runtime_workers.get(normalized_project_id)
    if worker is not None:
        return worker
    service = get_agent_service(normalized_project_id)
    runtime_store = get_agent_runtime_store()
    runtime = AgentRuntime(
        runtime_store=runtime_store,
        service=service,
        model_factory=build_agent_model,
        worker_id=f"storyide:{uuid.uuid4().hex[:12]}",
    )
    worker = AgentRuntimeWorker(
        runtime=runtime,
        runtime_store=runtime_store,
        project_id=normalized_project_id,
    )
    _agent_runtime_workers[normalized_project_id] = worker
    return worker


async def _run_agent_runtime_task(worker: AgentRuntimeWorker, attempt_id: str) -> None:
    try:
        await worker.run_once(attempt_id)
    except Exception:
        logger.exception("Agent Runtime worker failed for attempt %s", attempt_id)


def _run_agent_runtime_thread(worker: AgentRuntimeWorker, attempt_id: str) -> None:
    """Run one attempt on a detached event loop so request cancellation is harmless."""

    try:
        asyncio.run(_run_agent_runtime_task(worker, attempt_id))
    finally:
        current = threading.current_thread()
        _agent_runtime_threads.discard(current)
        _agent_runtime_thread_projects.pop(current, None)


def enqueue_agent_runtime_attempt(project_id: str, attempt_id: str) -> None:
    """Wake a detached worker without making the HTTP request wait for it."""

    worker = _agent_runtime_worker(project_id)
    thread = threading.Thread(
        target=_run_agent_runtime_thread,
        args=(worker, attempt_id),
        name=f"agent-runtime-{str(attempt_id)[:24]}",
        daemon=True,
    )
    _agent_runtime_threads.add(thread)
    _agent_runtime_thread_projects[thread] = str(project_id or "").strip()
    thread.start()


def _agent_runtime_project_busy(project_id: str) -> bool:
    """Return whether a detached worker is already servicing this project.

    The supervisor may dispatch different projects concurrently, but it should
    not create a new process-local worker for the same project on every poll
    while the previous thread is still claiming its durable attempt.
    """

    normalized_project_id = str(project_id or "").strip()
    busy = False
    for thread, thread_project_id in list(_agent_runtime_thread_projects.items()):
        if not thread.is_alive():
            _agent_runtime_thread_projects.pop(thread, None)
            _agent_runtime_threads.discard(thread)
            continue
        if thread_project_id == normalized_project_id:
            busy = True
    return busy


def _runtime_public_run(run: Mapping[str, Any]) -> dict[str, Any]:
    """Project a durable run without exposing protocol history or leases."""

    context = run.get("context_snapshot_json")
    if isinstance(context, str):
        try:
            context = json.loads(context)
        except json.JSONDecodeError:
            context = {}
    context = context if isinstance(context, Mapping) else {}
    attempts = []
    for raw_attempt in run.get("attempts", []) if isinstance(run.get("attempts"), list) else []:
        usage = raw_attempt.get("usage_json", "{}")
        error = raw_attempt.get("error_json")
        try:
            usage = json.loads(usage) if isinstance(usage, str) else usage
        except json.JSONDecodeError:
            usage = {}
        try:
            error = json.loads(error) if isinstance(error, str) else error
        except json.JSONDecodeError:
            error = None
        attempts.append({
            "id": raw_attempt.get("id"),
            "attempt_no": raw_attempt.get("attempt_no"),
            "trigger": raw_attempt.get("trigger"),
            "status": raw_attempt.get("status"),
            "pydantic_run_id": raw_attempt.get("pydantic_run_id"),
            "approval_batch_id": raw_attempt.get("approval_batch_id"),
            "usage": usage if isinstance(usage, Mapping) else {},
            "error": error,
            "started_at": raw_attempt.get("started_at"),
            "completed_at": raw_attempt.get("completed_at"),
        })
    return {
        "run_id": run.get("id"),
        "project_id": run.get("project_id"),
        "session_id": run.get("session_id"),
        "user_message_id": run.get("user_message_id"),
        "status": run.get("status"),
        "runtime": run.get("runtime"),
        "conversation_id": run.get("conversation_id"),
        "provider": run.get("provider"),
        "model": run.get("model"),
        "requested_reasoning_effort": run.get("requested_reasoning_effort"),
        "effective_reasoning_effort": run.get("effective_reasoning_effort"),
        "reasoning_fallback": run.get("reasoning_fallback"),
        "context": {
            "project_id": context.get("project_id"),
            "fingerprint": context.get("fingerprint"),
            "sources": context.get("sources", []),
            "retrieval": context.get("retrieval", {}),
            "retrieval_mode": context.get("retrieval_mode"),
            "project_summary": context.get("project_summary", {}),
            "requested_action": context.get("requested_action"),
        },
        "current_attempt_no": run.get("current_attempt_no"),
        "model_request_count": run.get("model_request_count", 0),
        "tool_call_count": run.get("tool_call_count", 0),
        "active_elapsed_ms": run.get("active_elapsed_ms", 0),
        "created_at": run.get("created_at"),
        "updated_at": run.get("updated_at"),
        "completed_at": run.get("completed_at"),
        "error": run.get("error"),
        "attempts": attempts,
    }


_RUNTIME_CANON_ACTION_FIELDS: dict[str, frozenset[str]] = {
    "preview_entity_merge": frozenset({"source_entity_id", "target_entity_id", "archive_source"}),
    "preview_relationship_batch": frozenset({"items"}),
    "preview_chapter_update": frozenset({
        "chapter_id", "pov_entity_id", "participant_entity_ids", "contract", "status",
        "title", "content_hash", "content_length",
    }),
    "preview_rule_document_patch": frozenset({"path", "content", "expected_fingerprint"}),
    "preview_canon_reconciliation": frozenset({"proposal_id", "resolution"}),
    "apply_canon_proposal": frozenset({"proposal_id"}),
    "apply_setting_candidate": frozenset({"candidate_id"}),
    "apply_draft": frozenset({"candidate_id", "expected_revision_id"}),
    "promote_draft_to_chapter": frozenset({"candidate_id"}),
}
_RUNTIME_ACTION_NAMES = frozenset(TOOL_SPECS) | frozenset(_RUNTIME_CANON_ACTION_FIELDS)


def _runtime_selected_action(payload: Mapping[str, Any]) -> dict[str, Any] | None:
    """Validate an optional UI action hint without granting it authority."""

    intent = str(payload.get("intent") or "").strip()
    if not intent:
        return None
    if intent not in _RUNTIME_ACTION_NAMES:
        raise RuntimeStoreError(
            f"unsupported runtime action: {intent}",
            "unsupported_runtime_action",
            400,
        )
    raw_arguments = payload.get("arguments") or {}
    try:
        arguments = normalize_tool_arguments(raw_arguments)
    except (AgentPolicyError, TypeError, ValueError) as exc:
        code = getattr(exc, "code", "invalid_tool_arguments")
        raise RuntimeStoreError(str(exc), code, 400) from exc
    spec = TOOL_SPECS.get(intent)
    if spec is not None:
        try:
            arguments = spec.args_model.model_validate(arguments).model_dump(exclude_none=True)
        except ValidationError as exc:
            fields = ", ".join(str(item.get("loc", ["argument"])[0]) for item in exc.errors())
            raise RuntimeStoreError(
                f"invalid arguments for {intent}: {fields}",
                "invalid_tool_arguments",
                400,
            ) from exc
    else:
        allowed = _RUNTIME_CANON_ACTION_FIELDS[intent]
        unexpected = sorted(set(arguments) - allowed)
        if unexpected:
            raise RuntimeStoreError(
                f"invalid arguments for {intent}: {', '.join(unexpected)}",
                "invalid_tool_arguments",
                400,
            )
    return {"tool_name": intent, "arguments": arguments}


def _runtime_prompt(content: str, action: Mapping[str, Any] | None) -> str:
    if not action:
        return str(content or "")[:20_000]
    directive = (
        "\n\n[StoryIDE server-validated author-selected action]\n"
        "The following action is a request hint, not an authority override. "
        "Use the named visible tool with these arguments when appropriate; all normal policy and approval checks still apply.\n"
        + json.dumps(dict(action), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )
    return (str(content or "")[: max(0, 20_000 - len(directive))] + directive)[:20_000]


def _runtime_public_approval(approval: Mapping[str, Any]) -> dict[str, Any]:
    preview = approval.get("preview_json", {})
    decision = approval.get("decision_json")
    for key, value in (("preview", preview), ("decision", decision)):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                value = {}
        if key == "preview":
            preview = value if isinstance(value, Mapping) else {}
        else:
            decision = value if isinstance(value, Mapping) else None
    return {
        "id": approval.get("id"),
        "run_id": approval.get("run_id"),
        "attempt_id": approval.get("attempt_id"),
        "project_id": approval.get("project_id"),
        "tool_call_id": approval.get("tool_call_id"),
        "tool_name": approval.get("tool_name"),
        "args_hash": approval.get("args_hash"),
        "proposal_id": approval.get("proposal_id"),
        "batch_id": approval.get("batch_id"),
        "status": approval.get("status"),
        "version": approval.get("version"),
        "preview": preview,
        "decision": decision,
        "created_at": approval.get("created_at"),
        "expires_at": approval.get("expires_at"),
        "resolved_at": approval.get("resolved_at"),
        "resume_attempt_id": approval.get("resume_attempt_id"),
    }


def get_agent_canon_service(project_id: str) -> AgentCanonService:
    context = get_project_context(str(project_id or "").strip())
    return AgentCanonService(
        store=context.story_store,
        runtime_store=get_agent_runtime_store(),
        notes_root=get_project_notes_dir(str(project_id or "").strip(), create=True),
    )


def _runtime_public_proposal(proposal: Mapping[str, Any]) -> dict[str, Any]:
    def bounded(value: Any, limit: int = 20_000) -> Any:
        if isinstance(value, str):
            return value[:limit]
        if isinstance(value, Mapping):
            return {str(key): bounded(item, limit) for key, item in list(value.items())[:100]}
        if isinstance(value, list):
            return [bounded(item, limit) for item in value[:100]]
        return value

    return {
        "id": proposal.get("id"),
        "project_id": proposal.get("project_id"),
        "kind": proposal.get("kind"),
        "status": proposal.get("status"),
        "source_revision": proposal.get("source_revision"),
        "payload_hash": proposal.get("payload_hash"),
        "payload": bounded(proposal.get("payload") or {}),
        "before": bounded(proposal.get("before") or {}),
        "after": bounded(proposal.get("after") or {}),
        "affected": bounded(proposal.get("affected") or {}),
        "conflicts": bounded(proposal.get("conflicts") or []),
        "risks": bounded(proposal.get("risks") or []),
        "source_fingerprint": proposal.get("source_fingerprint"),
        "idempotency_key": proposal.get("idempotency_key"),
        "commit_message": proposal.get("commit_message"),
        "operation_id": proposal.get("operation_id"),
        "created_at": proposal.get("created_at"),
        "updated_at": proposal.get("updated_at"),
    }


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
    )
    return {
        "fingerprint": context["fingerprint"],
        "manifest": context["manifest"],
        "budget": context["budget"],
        "model_input": context["model_input"],
        "scene": context["scene"],
        "scope": context["scope"],
    }


def get_story_review(project_id: str | None = None) -> ReviewService:
    context = get_project_context(project_id)
    return ReviewService(
        context.story_store,
        notes_root=get_project_notes_dir(project_id, create=True),
    )


def story_http_error(error: StoryStateError) -> HTTPException:
    """Map domain validation failures to a stable client error."""
    return HTTPException(status_code=400, detail=str(error))


def workflow_http_error(error: Exception) -> HTTPException:
    """Map provider/job validation to a stable, non-secret API detail."""
    if isinstance(error, NarrativeError):
        return narrative_http_error(error)
    detail = getattr(error, "code", None) or str(error)
    status_code = getattr(error, "status", None)
    if not isinstance(status_code, int) or status_code < 400:
        status_code = 404 if detail in {"agent_session_not_found", "agent_run_not_found", "agent_attempt_not_found"} else 400
    return HTTPException(status_code=status_code, detail=detail)


def narrative_http_error(error: Exception) -> HTTPException:
    """Return a stable code/message pair for the final director contract."""
    code = getattr(error, "code", None) or "invalid_payload"
    message = str(error)
    status_code = 409 if code in {"card_stale", "stale_result", "revision_conflict"} else 400
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


# ============================================================================
# Application Routes (with auth via router dependencies)
# ============================================================================

@api_router.get("/config", tags=["System"])
async def get_config():
    """Get app configuration for frontend"""
    return {
        "name": config['app']['name'],
        "version": config['app']['version'],
        "searchEnabled": config['search']['enabled'],
        "demoMode": DEMO_MODE,  # Expose demo mode flag to frontend
        "alreadyDonated": ALREADY_DONATED,  # Hide support buttons if true
        "autosaveDelayMs": AUTOSAVE_DELAY_MS,  # Debounce for note/drawing autosave
        "defaultTheme": DEFAULT_THEME,  # Used when the browser has no saved preference
        "uploadMaxNoteMb": UPLOAD_MAX_NOTE_MB,  # Client-side size cap for .md drops
        # Empty string when unset; frontend falls back to window.location.origin
        "sharePublicOrigin": SHARE_PUBLIC_ORIGIN,
        "story": {
            "projectId": _story_project_id,
            "proposalsRequireReview": True,
            "schemaVersion": get_project_context().schema_info()["schema_version"],
        },
        "agentRuntime": {
            "mode": get_agent_runtime_mode(),
        },
        "authentication": {
            "enabled": config.get('authentication', {}).get('enabled', False)
        }
    }


# ============================================================================
# StoryIDE settings and reviewable proposal endpoints
# ============================================================================

@api_router.get("/story/projects", tags=["Story"])
async def list_story_projects():
    try:
        catalog = get_story_store()
        projects = catalog.list_projects(ensure_default=False)
        visible = []
        unclaimed = []
        for project in projects:
            if bool(project.get("is_implicit")):
                if catalog.project_has_story_data(project["id"]):
                    unclaimed.append({"id": project["id"], "has_story_data": True})
                continue
            visible.append(project)
        return {"projects": visible, "unclaimed_projects": unclaimed}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/projects", tags=["Story"])
async def create_story_project(data: dict):
    try:
        project = get_story_store().create_project(
            project_id=data.get("project_id", data.get("id", "")),
            name=data.get("name", ""),
            description=data.get("description", ""),
        )
        ensure_story_project_document_structure(project["id"])
        return project
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.delete("/story/projects/{project_id}", tags=["Story"])
async def delete_story_project(project_id: str, data: dict | None = None):
    """Delete an explicit project after an author-confirmed request."""
    try:
        if not isinstance(data, dict) or data.get("confirm") is not True:
            raise StoryStateError("project deletion requires confirm=true")
        context = get_project_context(project_id)
        project = context.story_store.get_project(create_if_missing=False)

        project_parent = (context.vault_root / ".storyide" / "projects").resolve()
        project_root = project_parent / project_id
        if project_root.is_symlink() or project_root.resolve() != project_root:
            raise StoryStateError("project storage path is invalid")
        document_count = 0
        if project_root.exists():
            if not project_root.is_dir():
                raise StoryStateError("project storage path is not a directory")
            document_count = sum(1 for item in project_root.rglob("*") if item.is_file())

        deleted = context.story_store.delete_project(project_id)
        if project_root.exists():
            shutil.rmtree(project_root)
        _scan_cache_invalidate()
        _project_contexts.discard(context.vault_root, project_id)
        return {
            **deleted,
            "project_id": project_id,
            "documents_removed": document_count,
            "storage_removed": True,
            "project": project,
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/projects/{project_id}/claim", tags=["Story"])
async def claim_story_project(project_id: str, data: dict):
    try:
        project = get_story_store(project_id).claim_project(
            name=data.get("name", ""),
            description=data.get("description", ""),
        )
        ensure_story_project_document_structure(project["id"])
        return project
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/scaffold", tags=["Story"])
async def scaffold_story_entry(data: dict, project_id: str | None = None):
    """Provision one stable, author-visible Story document or folder."""
    try:
        resolved_project_id = project_id or _story_project_id
        result = ensure_story_entry(
            get_project_notes_dir(resolved_project_id, create=True),
            data.get("module", ""),
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/rules", tags=["Story"])
async def list_story_rule_documents(project_id: str | None = None):
    """Read the four author-facing Markdown rule documents for a project."""
    try:
        resolved_project_id = project_id or _story_project_id
        return read_story_rule_documents(
            get_project_notes_dir(resolved_project_id, create=True),
            resolved_project_id,
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/project", tags=["Story"])
async def get_story_project(project_id: str | None = None):
    try:
        return get_story_store(project_id).get_project(create_if_missing=project_id is None)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.put("/story/project", tags=["Story"])
async def update_story_project(data: dict, project_id: str | None = None):
    try:
        return get_story_store(project_id).update_project(
            name=data.get("name"),
            description=data.get("description"),
        )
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
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/model-settings/models", tags=["Story"])
async def list_story_model_settings_models(data: dict, project_id: str | None = None):
    try:
        return list_provider_models(
            get_global_story_store(),
            provider=data.get("provider"),
            base_url=data.get("base_url"),
            model=data.get("model"),
            api_key=data.get("api_key"),
            timeout_seconds=data.get("timeout_seconds"),
            project_id=project_id or _story_project_id,
        )
    except (StoryStateError, ProviderError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/ai/test", tags=["Story"])
async def test_story_provider(data: dict, project_id: str | None = None):
    try:
        request = ModelRequest(
            task=data.get("task", ""),
            prompt=data.get("prompt", ""),
            output_mode=data.get("output_mode", "text"),
            model=data.get("model", ""),
            project_id=project_id or _story_project_id,
            input_fingerprint=data.get("input_fingerprint", ""),
            chapter_id=data.get("chapter_id"),
            chapter_revision_id=data.get("chapter_revision_id"),
            story_commit_id=data.get("story_commit_id"),
        )
        return run_provider_test(
            get_project_context(project_id).story_store,
            request,
            fake_response=data.get("fake_response"),
        )
    except (StoryStateError, ProviderError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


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
        resolved_project_id = project_id or _story_project_id
        return build_context(
            get_project_notes_dir(resolved_project_id, create=False),
            get_story_store(resolved_project_id),
            scene=data.get("scene", ""),
            chapter_id=data.get("chapter_id"),
            query=data.get("query", ""),
            tag_filters=data.get("tag_filters", []),
            source_ids=data.get("source_ids", []),
            max_chars=data.get("max_chars", 12_000),
            scope=data.get("scope", "pov"),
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


@api_router.post("/story/audits", tags=["Story"])
async def create_story_audit(data: dict, project_id: str | None = None):
    try:
        return get_story_review(project_id).create_audit(
            chapter_id=data.get("chapter_id", ""),
            chapter_revision_id=data.get("chapter_revision_id", ""),
            run_rules=bool(data.get("run_rules", True)),
            report=data.get("report"),
        )
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/audits", tags=["Story"])
async def list_story_audits(
    chapter_id: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {"audits": get_story_review(project_id).list_audits(chapter_id=chapter_id, limit=limit)}
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/audits/{audit_id}", tags=["Story"])
async def get_story_audit(audit_id: str, project_id: str | None = None):
    try:
        audit = get_story_review(project_id).get_audit(audit_id)
        if audit is None:
            raise HTTPException(status_code=404, detail="audit not found")
        audit["findings"] = get_story_review(project_id).list_findings(audit_id=audit_id)
        return audit
    except HTTPException:
        raise
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/audits/{audit_id}/findings", tags=["Story"])
async def add_story_finding(audit_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_review(project_id).add_finding(
            audit_id=audit_id,
            rule_id=data.get("rule_id", ""),
            rule_version=data.get("rule_version", "deterministic-v1"),
            severity=data.get("severity", "error"),
            message=data.get("message", ""),
            source=data.get("source", {}),
        )
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/findings/{finding_id}/waive", tags=["Story"])
async def waive_story_finding(finding_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_review(project_id).waive_finding(
            finding_id,
            reason=data.get("reason", ""),
            scope=data.get("scope", "chapter"),
        )
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/review/commit", tags=["Story Control"])
async def create_reviewed_story_commit(data: dict, project_id: str | None = None):
    try:
        return get_story_review(project_id).commit(
            audit_id=data.get("audit_id", ""),
            message=data.get("message", ""),
            idempotency_key=data.get("idempotency_key", ""),
            selected_proposal_ids=data.get("selected_proposal_ids", []),
            author=data.get("author", "author"),
        )
    except (StoryStateError, ReviewError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/backups", tags=["Story Control"])
async def create_story_backup_route(data: dict, project_id: str | None = None):
    try:
        context = get_project_context(project_id)
        destination = Path(data.get("path") or (context.vault_root / ".storyide" / "backups" / "storyide.zip"))
        destination = destination.expanduser().resolve()
        if context.vault_root not in destination.parents:
            raise BackupError("backup path must stay inside the project root")
        artifact = create_story_backup(
            context.story_store,
            get_project_notes_dir(project_id, create=True),
            destination,
        )
        return {"path": str(artifact), "project_id": context.project_id}
    except (StoryStateError, BackupError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/backups/restore", tags=["Story Control"])
async def restore_story_backup_route(data: dict, project_id: str | None = None):
    try:
        context = get_project_context(project_id)
        target_name = str(data.get("target_name") or "").strip()
        if not target_name or target_name in {".", ".."} or "/" in target_name or "\\" in target_name:
            raise BackupError("invalid restore target name")
        artifact = Path(data.get("path") or "").expanduser().resolve()
        target = (context.vault_root / ".storyide" / "restored-projects" / target_name).resolve()
        restore_root = (context.vault_root / ".storyide" / "restored-projects").resolve()
        if restore_root not in target.parents:
            raise BackupError("restore target escapes project data root")
        return restore_story_backup(artifact, target, project_id=context.project_id)
    except (StoryStateError, BackupError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs", tags=["Story"])
async def enqueue_story_job(data: dict, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).enqueue(
            task=data.get("task", ""),
            input=data.get("input", {}),
            idempotency_key=data.get("idempotency_key", ""),
            input_fingerprint=data.get("input_fingerprint", ""),
            chapter_id=data.get("chapter_id"),
            chapter_revision_id=data.get("chapter_revision_id"),
            story_commit_id=data.get("story_commit_id"),
        )
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/jobs", tags=["Story"])
async def list_story_jobs(
    status: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {"jobs": get_story_jobs(project_id).list(status=status, limit=limit)}
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/run", tags=["Story"])
async def run_story_job_once(job_id: str, data: dict, project_id: str | None = None):
    """Execute one queued job through the current app's worker boundary."""
    try:
        context = get_project_context(project_id)
        jobs = DurableJobService(context.story_store)
        current = jobs.get(job_id)
        if current is None:
            raise HTTPException(status_code=404, detail="job not found")
        if current["status"] not in {"queued"}:
            return current
        result = StoryJobWorker(
            context.story_store,
            worker_id=data.get("worker_id", "storyide-api-worker"),
            lease_seconds=data.get("lease_seconds", 120),
        ).run_once(job_id)
        return result or jobs.get(job_id)
    except HTTPException:
        raise
    except (StoryStateError, JobError, ProviderError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/jobs/{job_id}", tags=["Story"])
async def get_story_job(job_id: str, project_id: str | None = None):
    try:
        job = get_story_jobs(project_id).get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/jobs/{job_id}/events", tags=["Story"])
async def list_story_job_events(
    job_id: str,
    after: int = 0,
    project_id: str | None = None,
):
    try:
        return {"events": get_story_jobs(project_id).events(job_id, after=after)}
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/claim", tags=["Story"])
async def claim_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        claimed = get_story_jobs(project_id).claim(
            worker_id=data.get("worker_id", ""),
            lease_seconds=data.get("lease_seconds", 60),
            job_id=job_id,
        )
        if claimed is None:
            return {"job": None, "lease_token": None}
        job, lease_token = claimed
        return {"job": job, "lease_token": lease_token}
    except HTTPException:
        raise
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/heartbeat", tags=["Story"])
async def heartbeat_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        return {
            "ok": get_story_jobs(project_id).heartbeat(
                job_id,
                data.get("lease_token", ""),
                lease_seconds=data.get("lease_seconds", 60),
            )
        }
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/finish", tags=["Story"])
async def finish_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).finish(
            job_id,
            data.get("lease_token", ""),
            result=data.get("result"),
            error=data.get("error"),
            status=data.get("status"),
        )
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/cancel", tags=["Story"])
async def cancel_story_job(job_id: str, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).cancel(job_id)
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/jobs/{job_id}/retry", tags=["Story"])
async def retry_story_job(job_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_jobs(project_id).retry(
            job_id,
            idempotency_key=data.get("idempotency_key", ""),
        )
    except (StoryStateError, JobError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/sessions", tags=["Agent"])
async def create_agent_session(data: dict | None = None, project_id: str | None = None):
    payload = data or {}
    normalized_project_id = str(project_id or payload.get("project_id") or "").strip()
    try:
        service = get_agent_service(normalized_project_id or None)
        return service.store.create_session(
            normalized_project_id,
            title=str(payload.get("title") or "").strip(),
        )
    except (AgentError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/sessions", tags=["Agent"])
async def list_agent_sessions(project_id: str | None = None, limit: int = 30):
    normalized_project_id = str(project_id or "").strip()
    try:
        return {"sessions": get_agent_service(normalized_project_id or None).store.list_sessions(normalized_project_id, limit=limit)}
    except (AgentError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}", tags=["Agent"])
async def get_agent_session(session_id: str, project_id: str | None = None):
    normalized_project_id = str(project_id or "").strip()
    try:
        return get_agent_service(normalized_project_id or None).store.get_session(session_id, normalized_project_id)
    except (AgentError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.patch("/agent/sessions/{session_id}", tags=["Agent"])
async def update_agent_session(session_id: str, data: dict | None = None, project_id: str | None = None):
    payload = data or {}
    normalized_project_id = str(project_id or payload.get("project_id") or "").strip()
    try:
        return get_agent_service(normalized_project_id or None).store.update_session_status(
            session_id,
            normalized_project_id,
            str(payload.get("status") or "").strip(),
        )
    except (AgentError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/messages", tags=["Agent"])
async def send_agent_message(session_id: str, data: dict, project_id: str | None = None):
    normalized_project_id = str(project_id or data.get("project_id") or "").strip()
    try:
        service = get_agent_service(normalized_project_id or None)
        return service.reply(
            project_id=normalized_project_id,
            session_id=session_id,
            content=data.get("content", ""),
            intent=data.get("intent", ""),
            context_payload=data.get("context") or {},
            arguments=data.get("arguments") or {},
            model=data.get("model", ""),
            reasoning_effort=data.get("reasoning_effort", "none"),
            attachments=data.get("attachments") or [],
        )
    except (AgentError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/runs/{run_id}/cancel", tags=["Agent"])
async def cancel_agent_run(run_id: str, project_id: str | None = None):
    try:
        return get_agent_service(project_id).cancel_run(run_id)
    except (AgentError, NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/runs/{run_id}/retry", tags=["Agent"])
async def retry_agent_run(run_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        return get_agent_service(project_id).retry_run(
            run_id,
            idempotency_key=(data or {}).get("idempotency_key", ""),
        )
    except (AgentError, NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/runtime-runs", tags=["Agent Runtime"])
async def list_agent_runtime_runs(session_id: str, project_id: str | None = None, limit: int = 50):
    try:
        normalized_project_id = str(project_id or "").strip()
        runs = get_agent_runtime_store().list_runs(
            project_id=normalized_project_id,
            session_id=session_id,
            limit=limit,
        )
        return {"session_id": session_id, "runs": [_runtime_public_run(run) for run in runs]}
    except RuntimeStoreError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/runtime-runs", status_code=202, tags=["Agent Runtime"])
async def create_agent_runtime_run(
    session_id: str,
    data: dict,
    request: Request,
    project_id: str | None = None,
):
    """Queue a PydanticAI logical run and return before model execution finishes."""

    try:
        if get_agent_runtime_mode() != "pydanticai":
            raise RuntimeStoreError(
                "PydanticAI Agent Runtime is disabled; set STORYIDE_AGENT_RUNTIME=pydanticai",
                "agent_runtime_disabled",
                409,
            )
        payload = data or {}
        normalized_project_id = str(project_id or payload.get("project_id") or "").strip()
        content = str(payload.get("content") or payload.get("prompt") or "").strip()
        if not normalized_project_id or not content:
            raise RuntimeStoreError("project_id and content are required", "invalid_payload", 400)
        runtime_store = get_agent_runtime_store()
        request_id = str(
            payload.get("request_id")
            or request.headers.get("X-Request-ID")
            or ""
        ).strip()[:200]
        service = get_agent_service(normalized_project_id)
        service.store.get_session(session_id, normalized_project_id, include_children=False)
        selected_action = _runtime_selected_action(payload)
        context = service.context_snapshot(payload.get("context") or {}, content=content)
        if selected_action:
            context = dict(context)
            context["requested_action"] = selected_action
        settings = get_model_settings(get_global_story_store())
        provider = str(payload.get("provider") or settings.get("provider") or "offline").strip().lower()
        model = str(payload.get("model") or settings.get("model") or "").strip()
        requested_effort = str(payload.get("reasoning_effort") or "none").strip().lower()
        allowed_efforts = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}
        if requested_effort not in allowed_efforts:
            requested_effort = "none"
        effective_effort, reasoning_fallback = normalize_reasoning_effort(
            provider,
            model,
            requested_effort,
        )
        created = runtime_store.create_logical_run(
            project_id=normalized_project_id,
            session_id=session_id,
            prompt=_runtime_prompt(content, selected_action),
            request_id=request_id or None,
            runtime="pydanticai",
            provider=provider,
            model=model,
            requested_reasoning_effort=requested_effort,
            effective_reasoning_effort=effective_effort,
            reasoning_fallback=reasoning_fallback,
            context_fingerprint=str(context.get("fingerprint") or ""),
            context_snapshot=context,
        )
        if created.get("idempotent_replay"):
            existing_run = runtime_store.get_run(created["run"]["id"], project_id=normalized_project_id) or created["run"]
            response = _runtime_public_run(existing_run)
            messages = service.store.get_session(session_id, normalized_project_id).get("messages", [])
            response["user_message"] = next(
                (message for message in messages if message.get("id") == existing_run.get("user_message_id")),
                None,
            )
            events = runtime_store.events(
                project_id=normalized_project_id,
                run_id=created["run"]["id"],
                after_sequence=0,
                limit=1_000,
            )
            response["event_cursor"] = events[-1]["sequence"] if events else 0
            return response
        user = service.store.add_message(
            project_id=normalized_project_id,
            session_id=session_id,
            role="user",
            content={
                "type": "text",
                "text": content[:20_000],
                "attachments": service._attachments(payload.get("attachments") or []),
                "runtime": "pydanticai",
            },
            context_snapshot=context,
        )
        runtime_store.attach_user_message(
            project_id=normalized_project_id,
            run_id=created["run"]["id"],
            message_id=user["id"],
        )
        if not created.get("idempotent_replay"):
            enqueue_agent_runtime_attempt(normalized_project_id, created["attempt"]["id"])
        run = runtime_store.get_run(created["run"]["id"], project_id=normalized_project_id) or created["run"]
        response = _runtime_public_run(run)
        response["user_message"] = user
        response["event_cursor"] = int((created.get("event") or {}).get("sequence") or 0)
        return response
    except (AgentError, RuntimeStoreError, AgentRuntimeConfigError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/runtime-runs/{run_id}", tags=["Agent Runtime"])
async def get_agent_runtime_run(run_id: str, project_id: str | None = None):
    try:
        normalized_project_id = str(project_id or "").strip()
        run = get_agent_runtime_store().get_run(run_id, project_id=normalized_project_id)
        if run is None:
            raise RuntimeStoreError("agent runtime run not found", "agent_run_not_found", 404)
        return _runtime_public_run(run)
    except RuntimeStoreError as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/runtime-runs/{run_id}/events", tags=["Agent Runtime"])
async def get_agent_runtime_events(
    run_id: str,
    project_id: str | None = None,
    after_sequence: int = 0,
    limit: int = 200,
):
    try:
        events = get_agent_runtime_store().events(
            project_id=str(project_id or "").strip(),
            run_id=run_id,
            after_sequence=after_sequence,
            limit=limit,
        )
        return {
            "run_id": run_id,
            "events": events,
            "next_sequence": events[-1]["sequence"] if events else max(0, int(after_sequence)),
            "has_more": len(events) >= limit,
        }
    except RuntimeStoreError as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/runtime-runs/{run_id}/approvals", tags=["Agent Runtime"])
async def list_agent_runtime_approvals(
    run_id: str,
    project_id: str | None = None,
    batch_id: str | None = None,
):
    try:
        approvals = get_agent_runtime_store().list_approvals(
            project_id=str(project_id or "").strip(),
            run_id=run_id,
            batch_id=batch_id,
        )
        return {"run_id": run_id, "approvals": [_runtime_public_approval(item) for item in approvals]}
    except RuntimeStoreError as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/runtime-runs/{run_id}/approvals/{approval_id}", tags=["Agent Runtime"])
async def get_agent_runtime_approval(run_id: str, approval_id: str, project_id: str | None = None):
    try:
        approval = get_agent_runtime_store().get_approval(
            approval_id,
            project_id=str(project_id or "").strip(),
            run_id=run_id,
        )
        if approval is None:
            raise RuntimeStoreError("approval not found", "approval_not_found", 404)
        return _runtime_public_approval(approval)
    except RuntimeStoreError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/runtime-runs/{run_id}/approvals/{approval_id}/resolve", tags=["Agent Runtime"])
async def resolve_agent_runtime_approval(
    run_id: str,
    approval_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        normalized_project_id = str(project_id or "").strip()
        allowed_fields = {"decision", "decision_version", "author_message"}
        unexpected_fields = sorted(set(data or {}) - allowed_fields)
        if unexpected_fields:
            raise RuntimeStoreError(
                "approval decisions cannot include tool arguments or authority overrides",
                "invalid_payload",
                400,
            )
        runtime_store = get_agent_runtime_store()
        approval_before = runtime_store.get_approval(
            approval_id,
            project_id=normalized_project_id,
            run_id=run_id,
        )
        if approval_before is None:
            raise RuntimeStoreError("approval not found", "approval_not_found", 404)
        resolved = runtime_store.resolve_approval(
            project_id=normalized_project_id,
            run_id=run_id,
            approval_id=approval_id,
            decision=str(data.get("decision") or ""),
            decision_version=int(data.get("decision_version", approval_before.get("version", 1))),
            decided_by="author",
            author_message=str(data.get("author_message") or ""),
        )
        if not resolved.get("idempotent_replay"):
            runtime_store.append_event(
                project_id=normalized_project_id,
                run_id=run_id,
                attempt_id=str(resolved.get("attempt_id") or "") or None,
                event_type="approval_resolved",
                status=str(resolved.get("status") or "resolved"),
                payload={
                    "approval_id": resolved.get("id"),
                    "batch_id": resolved.get("batch_id"),
                    "decision": resolved.get("status"),
                    "tool_name": resolved.get("tool_name"),
                    "tool_call_id": resolved.get("tool_call_id"),
                },
            )
        resume_attempt = None
        if runtime_store.approval_batch_ready(
            project_id=normalized_project_id,
            run_id=run_id,
            batch_id=str(resolved.get("batch_id") or ""),
        ):
            resume_attempt = runtime_store.create_approval_resume_attempt(
                project_id=normalized_project_id,
                run_id=run_id,
                batch_id=str(resolved.get("batch_id") or ""),
            )
            if resume_attempt and not resume_attempt.get("idempotent_replay"):
                enqueue_agent_runtime_attempt(normalized_project_id, resume_attempt["id"])
        run = runtime_store.get_run(run_id, project_id=normalized_project_id) or {}
        return {
            "approval": _runtime_public_approval(resolved),
            "resume_attempt_id": (resume_attempt or {}).get("id"),
            "run": _runtime_public_run(run),
        }
    except (RuntimeStoreError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/runtime-runs/{run_id}/events/stream", tags=["Agent Runtime"])
async def stream_agent_runtime_events(request: Request, run_id: str, project_id: str | None = None, after_sequence: int = 0):
    normalized_project_id = str(project_id or "").strip()
    runtime_store = get_agent_runtime_store()
    # Resolve the project/run relationship before opening a long-lived response.
    if runtime_store.get_run(run_id, project_id=normalized_project_id) is None:
        raise workflow_http_error(RuntimeStoreError("agent runtime run not found", "agent_run_not_found", 404))
    try:
        cursor = max(0, int(request.headers.get("Last-Event-ID") or after_sequence or 0))
    except (TypeError, ValueError):
        cursor = max(0, int(after_sequence or 0))

    async def event_stream():
        nonlocal cursor
        while True:
            if await request.is_disconnected():
                return
            events = runtime_store.events(
                project_id=normalized_project_id,
                run_id=run_id,
                after_sequence=cursor,
                limit=200,
            )
            for event in events:
                cursor = int(event["sequence"])
                yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            run = runtime_store.get_run(run_id, project_id=normalized_project_id) or {}
            if run.get("status") in {"waiting_approval", "succeeded", "failed", "canceled", "outcome_unknown"}:
                return
            yield ": heartbeat\n\n"
            await asyncio.sleep(0.25)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@api_router.post("/agent/runtime-runs/{run_id}/cancel", tags=["Agent Runtime"])
async def cancel_agent_runtime_run(run_id: str, project_id: str | None = None):
    try:
        normalized_project_id = str(project_id or "").strip()
        runtime_store = get_agent_runtime_store()
        run = runtime_store.request_cancel(project_id=normalized_project_id, run_id=run_id)
        worker = _agent_runtime_workers.get(normalized_project_id)
        if worker is not None:
            worker.runtime.cancel(run_id)
        return _runtime_public_run(runtime_store.get_run(run_id, project_id=normalized_project_id) or run)
    except RuntimeStoreError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/runtime-runs/{run_id}/approvals/{approval_id}/approve", tags=["Agent Runtime"])
async def approve_agent_runtime_approval(
    run_id: str,
    approval_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    payload = dict(data or {})
    payload["decision"] = "approved"
    return await resolve_agent_runtime_approval(run_id, approval_id, payload, project_id)


@api_router.post("/agent/runtime-runs/{run_id}/approvals/{approval_id}/reject", tags=["Agent Runtime"])
async def reject_agent_runtime_approval(
    run_id: str,
    approval_id: str,
    data: dict | None = None,
    project_id: str | None = None,
):
    payload = dict(data or {})
    payload["decision"] = "rejected"
    return await resolve_agent_runtime_approval(run_id, approval_id, payload, project_id)


@api_router.post("/agent/runtime-runs/{run_id}/retry", status_code=202, tags=["Agent Runtime"])
async def retry_agent_runtime_run(run_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        if get_agent_runtime_mode() != "pydanticai":
            raise RuntimeStoreError("PydanticAI Agent Runtime is disabled", "agent_runtime_disabled", 409)
        normalized_project_id = str(project_id or "").strip()
        runtime_store = get_agent_runtime_store()
        attempt = runtime_store.retry_attempt(project_id=normalized_project_id, run_id=run_id)
        enqueue_agent_runtime_attempt(normalized_project_id, attempt["id"])
        run = runtime_store.get_run(run_id, project_id=normalized_project_id)
        return _runtime_public_run(run or {})
    except RuntimeStoreError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/canon-proposals/preview", tags=["Agent Runtime"])
async def preview_agent_canon_proposal(data: dict, project_id: str | None = None):
    try:
        normalized_project_id = str(project_id or data.get("project_id") or "").strip()
        proposal = get_agent_canon_service(normalized_project_id).preview(
            kind=data.get("kind", ""),
            payload=data.get("payload") or {},
            idempotency_key=str(data.get("idempotency_key") or ""),
            commit_message=str(data.get("commit_message") or ""),
            actor="author",
        )
        return _runtime_public_proposal(proposal)
    except (CanonProposalError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/canon-proposals", tags=["Agent Runtime"])
async def list_agent_canon_proposals(status: str | None = None, project_id: str | None = None):
    try:
        service = get_agent_canon_service(str(project_id or "").strip())
        return {"proposals": [_runtime_public_proposal(item) for item in service.store.list_proposals(status=status)]}
    except (CanonProposalError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/agent/canon-proposals/{proposal_id}", tags=["Agent Runtime"])
async def get_agent_canon_proposal(proposal_id: str, project_id: str | None = None):
    try:
        proposal = get_agent_canon_service(str(project_id or "").strip()).store.get_proposal(proposal_id)
        if proposal is None:
            raise CanonProposalError("proposal not found", "proposal_not_found", 404)
        return _runtime_public_proposal(proposal)
    except (CanonProposalError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/canon-proposals/{proposal_id}/apply", tags=["Agent Runtime"])
async def apply_agent_canon_proposal(proposal_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        payload = data or {}
        result = get_agent_canon_service(str(project_id or "").strip()).apply(
            proposal_id,
            idempotency_key=str(payload.get("idempotency_key") or ""),
            actor="author",
        )
        result["proposal"] = _runtime_public_proposal(result["proposal"])
        return result
    except (CanonProposalError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/canon-proposals/{proposal_id}/reject", tags=["Agent Runtime"])
async def reject_agent_canon_proposal(proposal_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        result = get_agent_canon_service(str(project_id or "").strip()).reject(
            proposal_id, author_message=str((data or {}).get("author_message") or "")
        )
        return _runtime_public_proposal(result)
    except (CanonProposalError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/canon-proposals/{proposal_id}/reconcile", tags=["Agent Runtime"])
async def reconcile_agent_canon_proposal(proposal_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        result = get_agent_canon_service(str(project_id or "").strip()).reconcile(proposal_id, actor="author")
        result["proposal"] = _runtime_public_proposal(result["proposal"])
        return result
    except (CanonProposalError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/agent/proposals/{proposal_id}/reject", tags=["Agent Runtime"])
async def reject_agent_proposal_alias(proposal_id: str, data: dict | None = None, project_id: str | None = None):
    """Stable runtime contract alias for author rejection of a proposal."""

    return await reject_agent_canon_proposal(proposal_id, data, project_id)


@api_router.post("/agent/proposals/{proposal_id}/reconcile", tags=["Agent Runtime"])
async def reconcile_agent_proposal_alias(proposal_id: str, data: dict | None = None, project_id: str | None = None):
    """Stable runtime contract alias for durable Saga reconciliation."""

    return await reconcile_agent_canon_proposal(proposal_id, data, project_id)


@api_router.post("/story/card-sets", tags=["Story Director"])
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


@api_router.get("/story/card-sets", tags=["Story Director"])
async def list_story_card_sets(
    chapter_id: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {"card_sets": get_story_narrative(project_id).list_card_sets(chapter_id=chapter_id, limit=limit)}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/card-sets/{card_set_id}", tags=["Story Director"])
async def get_story_card_set(card_set_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_card_set(card_set_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.patch("/story/card-sets/{card_set_id}/cards/{card_id}", tags=["Story Director"])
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


@api_router.post("/story/card-sets/{card_set_id}/cards/{card_id}/replace", tags=["Story Director"])
async def replace_story_card(card_set_id: str, card_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).replace_card(
            card_set_id,
            card_id,
            seed=(data or {}).get("seed"),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/card-sets/{card_set_id}/select", tags=["Story Director"])
async def select_story_card(card_set_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).select_card(card_set_id, data.get("card_id", ""))
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/card-sets/{card_set_id}/discard", tags=["Story Director"])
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


@api_router.post("/story/narrative-runs", tags=["Story Director"])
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
            ).run_once(run["job"]["id"])
            run = narrative.sync_run(run["id"])
        return run
    except (NarrativeError, StoryStateError, JobError, ProviderError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/setting-runs", tags=["Story Director"])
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


@api_router.get("/story/setting-runs", tags=["Story Director"])
async def list_story_setting_runs(limit: int = 50, project_id: str | None = None):
    try:
        runs = [run for run in get_story_narrative(project_id).list_runs(limit=limit) if run["kind"] == "setting"]
        return {"runs": runs}
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/stage-settings", tags=["Story Director"])
async def stage_story_setting_candidates(run_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).stage_setting_candidates(run_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/setting-candidates", tags=["Story Director"])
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


@api_router.get("/story/setting-candidates/{candidate_id}", tags=["Story Director"])
async def get_story_setting_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_setting_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/setting-candidates/{candidate_id}/apply", tags=["Story Director"])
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


@api_router.post("/story/setting-candidates/{candidate_id}/reject", tags=["Story Director"])
async def reject_story_setting_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).reject_setting_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/narrative-runs", tags=["Story Director"])
async def list_story_narrative_runs(
    chapter_id: str | None = None,
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        return {"runs": get_story_narrative(project_id).list_runs(chapter_id=chapter_id, limit=limit)}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/narrative-runs/{run_id}", tags=["Story Director"])
async def get_story_narrative_run(run_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_run(run_id)
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/run", tags=["Story Director"])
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
            ).run_once(run["job"]["id"])
        return narrative.sync_run(run_id)
    except (NarrativeError, StoryStateError, JobError, ProviderError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/cancel", tags=["Story Director"])
async def cancel_story_narrative(run_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).cancel_run(run_id)
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/retry", tags=["Story Director"])
async def retry_story_narrative(run_id: str, data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).retry_run(run_id, idempotency_key=data.get("idempotency_key", ""))
    except (NarrativeError, StoryStateError, JobError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/narrative-runs/{run_id}/stage-draft", tags=["Story Director"])
async def stage_story_draft(run_id: str, data: dict, project_id: str | None = None):
    try:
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


@api_router.get("/story/draft-candidates", tags=["Story Director"])
async def list_story_draft_candidates(
    chapter_id: str | None = None,
    status: str | None = None,
    project_id: str | None = None,
):
    try:
        return {"candidates": get_story_narrative(project_id).list_candidates(chapter_id=chapter_id, status=status)}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/draft-candidates/{candidate_id}", tags=["Story Director"])
async def get_story_draft_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/draft-candidates/{candidate_id}/apply", tags=["Story Director"])
async def apply_story_draft_candidate(candidate_id: str, data: dict | None = None, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).apply_draft(
            candidate_id,
            adapter=get_chapter_adapter(project_id),
            author=(data or {}).get("author", "author"),
            expected_revision_id=(data or {}).get("expected_revision_id"),
            author_message=(data or {}).get("author_message", ""),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/draft-candidates/{candidate_id}/reject", tags=["Story Director"])
async def reject_story_draft_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).reject_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/deliveries/preview", tags=["Story Delivery"])
async def preview_story_delivery(format: str = "markdown", project_id: str | None = None):
    try:
        return get_story_narrative(project_id).preview_delivery(format=format)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/deliveries/preview", tags=["Story Delivery"])
async def preview_story_delivery_post(data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).preview_delivery(format=data.get("format", "markdown"))
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/deliveries", tags=["Story Delivery"])
async def create_story_delivery(data: dict, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).create_delivery(
            format=data.get("format", "markdown"),
            title=data.get("title"),
            source_story_commit_id=data.get("source_story_commit_id"),
        )
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/deliveries", tags=["Story Delivery"])
async def list_story_deliveries(limit: int = 50, project_id: str | None = None):
    try:
        return {"deliveries": get_story_narrative(project_id).list_deliveries(limit=limit)}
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
        path = Path(artifact.get("artifact_path") or "").expanduser().resolve()
        root = (get_project_context(project_id).vault_root / ".storyide" / "deliveries" / (project_id or _story_project_id)).resolve()
        if root not in path.parents or not path.is_file():
            raise NarrativeError("delivery artifact file is unavailable")
        media_type = "text/html" if artifact["format"] == "html" else "text/markdown"
        return FileResponse(path, media_type=media_type, filename=path.name)
    except HTTPException:
        raise
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/chapters", tags=["Story"])
async def list_story_chapters(
    status: str | None = None,
    project_id: str | None = None,
):
    try:
        return {"chapters": get_chapter_adapter(project_id).list(status=status)}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/drafts/promote", tags=["Story"])
async def promote_story_draft(data: dict, project_id: str | None = None):
    """Promote an existing Markdown draft without copying its document."""
    try:
        note_path = str(data.get("note_path") or "").strip()
        if not note_path:
            raise StoryStateError("note_path is required")
        adapter = get_chapter_adapter(project_id)
        existing = next((item for item in adapter.list() if item.get("note_path") == note_path), None)
        if existing is not None:
            return adapter.get(existing["id"], include_content=True)
        notes_root = get_project_notes_dir(project_id, create=True)
        content = data.get("content")
        if content is None:
            content = get_note_content(notes_root, note_path) or ""
        return adapter.create(
            note_path=note_path,
            title=str(data.get("title") or Path(note_path).stem),
            content=str(content),
            status=str(data.get("status") or "drafting"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/chapters", tags=["Story"])
async def create_story_chapter(data: dict, project_id: str | None = None):
    try:
        return get_chapter_adapter(project_id).create(
            note_path=data.get("note_path", data.get("path", "")),
            title=data.get("title"),
            content=data.get("content"),
            status=data.get("status", "planned"),
            pov_entity_id=data.get("pov_entity_id"),
            participant_entity_ids=data.get("participant_entity_ids", []),
            contract=data.get("contract", {}),
            author=data.get("author", "author"),
        )
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}", tags=["Story"])
async def get_story_chapter(chapter_id: str, project_id: str | None = None):
    try:
        chapter = get_chapter_adapter(project_id).get(chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        return chapter
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/revisions", tags=["Story"])
async def list_story_chapter_revisions(chapter_id: str, project_id: str | None = None):
    try:
        return {
            "revisions": get_project_context(project_id).story_store.list_chapter_revisions(
                chapter_id
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.patch("/story/chapters/{chapter_id}", tags=["Story"])
async def update_story_chapter(
    chapter_id: str,
    data: dict,
    project_id: str | None = None,
):
    try:
        changes = {
            field: data[field]
            for field in (
                "title",
                "status",
                "pov_entity_id",
                "participant_entity_ids",
                "contract",
            )
            if field in data
        }
        chapter = get_chapter_adapter(project_id).update(
            chapter_id,
            expected_revision_id=data.get("expected_revision_id"),
            expected_updated_at=data.get("expected_updated_at"),
            content=data.get("content"),
            content_supplied="content" in data,
            author=data.get("author", "author"),
            **changes,
        )
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        return chapter
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/chapters/{chapter_id}/semantic", tags=["Story"])
async def analyze_story_chapter_semantics(
    chapter_id: str,
    project_id: str | None = None,
):
    try:
        context = get_project_context(project_id)
        chapter = get_chapter_adapter(project_id).get(chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        latest_commit = context.story_store.list_commits(limit=1)
        return analyze_story_document(
            context.story_store,
            chapter_id,
            chapter.get("content", ""),
            document_revision=chapter.get("current_revision_id"),
            canon_commit_id=latest_commit[0]["id"] if latest_commit else "",
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        if str(exc).startswith("project not found:"):
            raise HTTPException(status_code=404, detail="project not found") from exc
        raise story_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/semantic/refactor/preview", tags=["Story"])
async def preview_story_semantic_refactor(data: dict, project_id: str | None = None):
    try:
        context = get_project_context(project_id)
        chapter_id = str(data.get("chapter_id") or "").strip()
        chapter = get_chapter_adapter(project_id).get(chapter_id)
        if chapter is None:
            raise HTTPException(status_code=404, detail="chapter not found")
        return preview_refactor(
            context.story_store,
            chapter_id,
            data.get("text", chapter.get("content", "")),
            entity_id=data.get("entity_id", ""),
            replacement=data.get("replacement", ""),
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        if str(exc).startswith("project not found:"):
            raise HTTPException(status_code=404, detail="project not found") from exc
        raise story_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/semantic/refactor/apply", tags=["Story Control"])
async def apply_story_semantic_refactor(data: dict, project_id: str | None = None):
    try:
        context = get_project_context(project_id)
        chapter_id = str(data.get("chapter_id") or "").strip()
        return apply_refactor(
            context.story_store,
            get_chapter_adapter(project_id),
            chapter_id,
            entity_id=data.get("entity_id", ""),
            replacement=data.get("replacement", ""),
            expected_revision_id=data.get("expected_revision_id"),
            expected_input_fingerprint=data.get("input_fingerprint", ""),
        )
    except HTTPException:
        raise
    except StoryStateError as exc:
        if str(exc).startswith("project not found:") or str(exc) == "chapter not found":
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise story_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/semantic/references", tags=["Story"])
async def find_story_semantic_references(
    entity_id: str = "",
    limit: int = 200,
    project_id: str | None = None,
):
    try:
        return {
            "references": find_story_references(
                get_project_context(project_id).story_store,
                entity_id,
                limit=limit,
                notes_root=get_project_notes_dir(project_id, create=True),
            )
        }
    except StoryStateError as exc:
        if str(exc).startswith("project not found:"):
            raise HTTPException(status_code=404, detail="project not found") from exc
        raise workflow_http_error(exc) from exc
    except ValueError as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/entity-types", tags=["Story"])
async def list_story_entity_types():
    return {
        "entity_types": [
            {"id": kind, "label": kind.replace("_", " ").title()}
            for kind in sorted(ENTITY_KINDS)
        ]
    }


@api_router.get("/story/entities", tags=["Story"])
async def list_story_entities(
    kind: str | None = None,
    q: str | None = None,
    status: str | None = "active",
    limit: int = 50,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        return {
            "entities": store.list_entities(kind=kind, query=q, status=status, limit=limit),
            "options": store.list_entity_options(kind=kind, query=q, status=status, limit=limit),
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
async def list_story_relation_types():
    return {
        "relation_types": [
            {"id": relation_id, **definition}
            for relation_id, definition in RELATION_TYPES.items()
        ]
    }


@api_router.post("/story/entities", tags=["Story"])
async def create_story_entity(data: dict, project_id: str | None = None):
    try:
        store = get_story_store(project_id)
        entity = store.create_entity(
            kind=data.get("kind", ""),
            name=data.get("name", ""),
            summary=data.get("summary", ""),
            aliases=data.get("aliases", []),
            status=data.get("status", "active"),
            metadata=data.get("metadata", {}),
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
        return get_story_store(project_id).update_entity(entity_id, **data)
    except StoryStateError as exc:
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
        store = get_story_store(project_id)
        entity = store.get_entity(entity_id)
        if entity is None:
            raise HTTPException(status_code=404, detail="entity not found")
        return delete_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "entity",
            entity_id,
            expected_updated_at=data.get("expected_updated_at"),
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
    project_id: str | None = None,
):
    try:
        return {
            "relationships": get_story_store(project_id).list_relationships(
                entity_id=entity_id,
                source_entity_id=source_entity_id,
                target_entity_id=target_entity_id,
                relation_type=relation_type,
                status=status,
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/relationships", tags=["Story"])
async def create_story_relationship(data: dict, project_id: str | None = None):
    try:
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
            revision_id=data.get("revision_id", "initial"),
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
    expected_revision_id = data.pop("expected_revision_id", None)
    try:
        return get_story_store(project_id).update_relationship(
            relationship_id,
            expected_revision_id=expected_revision_id,
            **data,
        )
    except StoryStateError as exc:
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
        store = get_story_store(project_id)
        relationship = store.get_relationship(relationship_id)
        if relationship is None:
            raise HTTPException(status_code=404, detail="relationship not found")
        return delete_story_record(
            get_project_notes_dir(project_id, create=True),
            store,
            "relationship",
            relationship_id,
            expected_revision_id=data.get("expected_revision_id"),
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
    project_id: str | None = None,
):
    try:
        return {
            "facts": get_story_store(project_id).list_facts(
                entity_id=entity_id,
                predicate=predicate,
                status=status,
            )
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/facts", tags=["Story"])
async def create_story_fact(data: dict, project_id: str | None = None):
    try:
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
            revision_id=data.get("revision_id", "initial"),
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


@api_router.get("/story/threads", tags=["Story"])
async def list_story_threads(
    status: str | None = None,
    project_id: str | None = None,
):
    try:
        return {"threads": get_story_store(project_id).list_threads(status=status)}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.post("/story/threads", tags=["Story"])
async def create_story_thread(data: dict, project_id: str | None = None):
    try:
        store = get_story_store(project_id)
        thread = store.create_thread(
            title=data.get("title", ""),
            summary=data.get("summary", ""),
            status=data.get("status", "open"),
            entity_ids=data.get("entity_ids", []),
            chapter_ids=data.get("chapter_ids", []),
            revision_id=data.get("revision_id", "initial"),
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


@api_router.get("/story/threads/{thread_id}", tags=["Story"])
async def get_story_thread(thread_id: str, project_id: str | None = None):
    try:
        thread = get_story_store(project_id).get_thread(thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail="thread not found")
        return thread
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/graph", tags=["Graph", "Story"])
async def get_story_graph(project_id: str | None = None):
    try:
        return get_story_store(project_id).story_graph()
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
            "project_id": project_id or _story_project_id,
            "results": get_story_store(project_id).search_story(q, limit=limit),
        }
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/diagnostics", tags=["Story"])
async def list_story_diagnostics(project_id: str | None = None):
    try:
        return {"diagnostics": get_story_store(project_id).list_diagnostics()}
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/story/commits", tags=["Story Control"])
async def list_story_commits(limit: int = 50, project_id: str | None = None):
    try:
        return {"commits": get_story_store(project_id).list_commits(limit=limit)}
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
        # Changing proposal state never applies it to canon.  A later explicit
        # author command will implement an acceptance transaction.
        return get_story_store(project_id).set_proposal_status(proposal_id, data.get("status", ""))
    except StoryStateError as exc:
        raise story_http_error(exc) from exc


@api_router.get("/themes", tags=["Themes"])
async def list_themes():
    """Get all available themes"""
    themes = get_available_themes(str(THEMES_DIR))
    return {"themes": themes}


@app.get("/api/themes/{theme_id}", tags=["Themes"]) # Don't use the router here, as we want this route unsecured
async def get_theme(theme_id: str):
    """Get CSS for a specific theme"""
    css = get_theme_css(str(THEMES_DIR), theme_id)
    
    if not css:
        raise HTTPException(status_code=404, detail="Theme not found")
    
    return {"css": css, "theme_id": theme_id}


# Locales endpoints (unauthenticated - needed for login page and initial load)
def _locale_leaf_keys(value, prefix=""):
    if not isinstance(value, dict):
        return {prefix}
    keys = set()
    for key, child in value.items():
        child_prefix = f"{prefix}.{key}" if prefix else key
        if isinstance(child, dict):
            keys.update(_locale_leaf_keys(child, child_prefix))
        else:
            keys.add(child_prefix)
    return keys


def _storyide_locale_missing_keys(data, baseline):
    missing = set()
    for section in ("settings", "story"):
        required = _locale_leaf_keys(baseline.get(section, {}), section)
        available = _locale_leaf_keys(data.get(section, {}), section)
        missing.update(required - available)
    return missing


@app.get("/api/locales", tags=["Locales"])
async def get_available_locales():
    """Get list of available locales"""
    import json
    locales_dir = Path(__file__).parent.parent / "locales"
    locales = []
    baseline = {}
    baseline_path = locales_dir / "en-US.json"
    try:
        with open(baseline_path, "r", encoding="utf-8") as f:
            baseline = json.load(f)
    except (json.JSONDecodeError, IOError):
        baseline = {}
    
    if locales_dir.exists():
        for file in sorted(locales_dir.glob("*.json")):
            try:
                with open(file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    meta = data.get('_meta', {})
                    missing = _storyide_locale_missing_keys(data, baseline)
                    locales.append({
                        "code": meta.get('code', file.stem),
                        "name": meta.get('name', file.stem),
                        "flag": meta.get('flag', '🌐'),
                        "storyide_ready": not missing,
                        "storyide_fallback": bool(missing),
                    })
            except (json.JSONDecodeError, IOError):
                # Skip invalid locale files
                continue
    
    return {"locales": locales}


@app.get("/api/locales/{locale_code}", tags=["Locales"])
async def get_locale(locale_code: str):
    """Get translations for a specific locale"""
    import json
    import re
    
    # Security: Validate locale_code to prevent path traversal
    # Only allow alphanumeric, hyphens, and underscores (e.g., "en", "pt-BR", "zh_CN")
    if not re.match(r'^[a-zA-Z0-9_-]+$', locale_code):
        raise HTTPException(status_code=400, detail="Invalid locale code")
    
    locales_dir = Path(__file__).parent.parent / "locales"
    locale_file = locales_dir / f"{locale_code}.json"
    
    # Security: Ensure resolved path is still within locales directory
    if not locale_file.resolve().is_relative_to(locales_dir.resolve()):
        raise HTTPException(status_code=400, detail="Invalid locale code")
    
    if not locale_file.exists():
        raise HTTPException(status_code=404, detail="Locale not found")
    
    try:
        with open(locale_file, 'r', encoding='utf-8') as f:
            translations = json.load(f)
        return translations
    except (json.JSONDecodeError, IOError) as e:
        raise HTTPException(status_code=500, detail=f"Failed to load locale: {str(e)}")


@api_router.post("/folders", tags=["Folders"])
@limiter.limit("30/minute")
async def create_new_folder(request: Request, data: dict, project_id: str | None = None):
    """Create a new folder"""
    try:
        folder_path = data.get('path', '')
        if not folder_path:
            raise HTTPException(status_code=400, detail="Folder path required")
        
        notes_dir = get_project_notes_dir(project_id, create=True)
        success = create_folder(notes_dir, folder_path)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to create folder")
        
        return {
            "success": True,
            "path": folder_path,
            "message": "Folder created successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to create folder"))


@api_router.get("/media/{media_path:path}", tags=["Media"])
async def get_media(media_path: str, project_id: str | None = None):
    """
    Serve a media file (image, audio, video, PDF) with authentication protection.
    """
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS
        
        notes_dir = get_project_notes_dir(project_id)
        full_path = Path(notes_dir) / media_path
        
        # Security: Validate path is within notes directory
        if not validate_path_security(notes_dir, full_path):
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Check file exists
        if not full_path.exists() or not full_path.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        
        # Validate it's an allowed media file
        if full_path.suffix.lower() not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Not an allowed media file")
        
        # Return the file
        return FileResponse(full_path)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load media file"))


@api_router.put("/media/{media_path:path}", tags=["Media"])
@limiter.limit("120/minute")
async def put_media(media_path: str, request: Request, project_id: str | None = None):
    """
    Overwrite an existing media file in place (used for saving drawing PNGs).
    Only files named drawing-*.png are accepted to avoid accidental overwrites.
    """
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS

        notes_dir = get_project_notes_dir(project_id)
        full_path = Path(notes_dir) / media_path

        if not validate_path_security(notes_dir, full_path):
            raise HTTPException(status_code=403, detail="Access denied")

        name_lower = full_path.name.lower()
        if not (name_lower.startswith('drawing-') and name_lower.endswith('.png')):
            raise HTTPException(
                status_code=400,
                detail="Only drawing PNG files (drawing-*.png) can be updated in place",
            )

        if full_path.suffix.lower() not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Not an allowed media file")

        if not full_path.exists() or not full_path.is_file():
            raise HTTPException(status_code=404, detail="File not found")

        body = await request.body()
        max_size = UPLOAD_MAX_IMAGE_MB * 1024 * 1024
        if len(body) > max_size:
            raise HTTPException(
                status_code=400,
                detail=f"File too large. Maximum size: {UPLOAD_MAX_IMAGE_MB}MB",
            )

        # Reject non-PNG payloads (defense in depth; path already restricts to .png)
        if len(body) < 8 or body[:8] != b"\x89PNG\r\n\x1a\n":
            raise HTTPException(status_code=400, detail="Body must be a valid PNG image")

        try:
            with open(full_path, 'wb') as f:
                f.write(body)
        except OSError as e:
            raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to save file"))

        return {"success": True, "path": media_path}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to update media file"))


@api_router.post("/upload-media", tags=["Media"])
@limiter.limit("20/minute")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    note_path: str = Form(""),
    content_folder: str = Form(""),
    next_to_notes: str = Form(""),
    project_id: str | None = None,
):
    """
    Upload a media file (image, audio, video, PDF) and save it to the attachments directory,
    or (when next_to_notes=1) save a new drawing PNG next to markdown notes in content_folder.
    Returns the relative path for markdown linking.
    """
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS, get_media_type
        
        # Allowed MIME types for each category
        allowed_types = {
            # Images
            'image/jpeg', 'image/jpg', 'image/png', 'image/gif', 'image/webp',
            # Audio
            'audio/mpeg', 'audio/mp3', 'audio/wav', 'audio/ogg', 'audio/m4a', 'audio/x-m4a',
            # Video
            'video/mp4', 'video/webm', 'video/quicktime', 'video/x-msvideo',
            # Documents
            'application/pdf',
        }
        
        # Get file extension
        file_ext = Path(file.filename).suffix.lower() if file.filename else ''
        
        if file.content_type not in allowed_types and file_ext not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid file type. Allowed: images, audio (mp3), video (mp4), PDF. Got: {file.content_type}"
            )
        
        # Read file data
        file_data = await file.read()
        
        # Validate file size - different limits for different types
        media_type = get_media_type(file.filename) if file.filename else None
        
        # Size limits (configurable via UPLOAD_MAX_*_MB environment variables)
        size_limits = {
            'image': UPLOAD_MAX_IMAGE_MB * 1024 * 1024,
            'audio': UPLOAD_MAX_AUDIO_MB * 1024 * 1024,
            'video': UPLOAD_MAX_VIDEO_MB * 1024 * 1024,
            'document': UPLOAD_MAX_PDF_MB * 1024 * 1024,
        }
        max_size = size_limits.get(media_type, UPLOAD_MAX_IMAGE_MB * 1024 * 1024)
        
        if len(file_data) > max_size:
            raise HTTPException(
                status_code=400,
                detail=f"File too large. Maximum size for {media_type or 'this type'}: {max_size // (1024*1024)}MB. Uploaded: {len(file_data) / 1024 / 1024:.2f}MB"
            )
        
        if (next_to_notes or "").strip() == "1":
            is_png = file.content_type in ("image/png",) or (file.filename and file.filename.lower().endswith(".png"))
            if not is_png:
                raise HTTPException(
                    status_code=400,
                    detail="next_to_notes requires a PNG file",
                )
            notes_dir = get_project_notes_dir(project_id, create=True)
            file_path = save_uploaded_image(
                notes_dir,
                "",
                file.filename or "drawing.png",
                file_data,
                sibling_folder=content_folder or "",
            )
            if not file_path:
                raise HTTPException(status_code=500, detail="Failed to save drawing")
            out_name = Path(file_path).name
            media_type = get_media_type(out_name) or "drawing"
            return {
                "success": True,
                "path": file_path,
                "filename": out_name,
                "type": media_type,
                "message": "Drawing created",
            }
        
        # Save the file (reusing image save function - it works for any file)
        notes_dir = get_project_notes_dir(project_id, create=True)
        file_path = save_uploaded_image(
            notes_dir,
            note_path,
            file.filename,
            file_data
        )
        
        if not file_path:
            raise HTTPException(status_code=500, detail="Failed to save file")
        
        return {
            "success": True,
            "path": file_path,
            "filename": Path(file_path).name,
            "type": media_type,
            "message": f"{media_type.capitalize() if media_type else 'File'} uploaded successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to upload file"))


@api_router.post("/media/move", tags=["Media"])
@limiter.limit("30/minute")
async def move_media_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Move a media file to a different folder"""
    try:
        from backend.utils import ALL_MEDIA_EXTENSIONS
        
        old_path = data.get('oldPath', '')
        new_path = data.get('newPath', '')
        
        if not old_path or not new_path:
            raise HTTPException(status_code=400, detail="Both oldPath and newPath required")
        
        notes_dir = get_project_notes_dir(project_id)
        old_full_path = Path(notes_dir) / old_path
        new_full_path = Path(notes_dir) / new_path
        
        # Security: Validate paths are within notes directory
        if not validate_path_security(notes_dir, old_full_path):
            raise HTTPException(status_code=403, detail="Invalid source path")
        if not validate_path_security(notes_dir, new_full_path):
            raise HTTPException(status_code=403, detail="Invalid destination path")
        
        # Validate it's a media file
        if old_full_path.suffix.lower() not in ALL_MEDIA_EXTENSIONS:
            raise HTTPException(status_code=400, detail="Not a valid media file")
        
        # Check source exists
        if not old_full_path.exists():
            raise HTTPException(status_code=404, detail=f"Media file not found: {old_path}")
        
        # Check target doesn't exist
        if new_full_path.exists():
            raise HTTPException(status_code=409, detail=f"A file already exists at: {new_path}")
        
        # Create parent directory if needed
        new_full_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Move the file
        import shutil
        shutil.move(str(old_full_path), str(new_full_path))
        _scan_cache_invalidate()

        return {"success": True, "message": "Media moved successfully", "newPath": new_path}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to move media file"))


@api_router.post("/notes/move", tags=["Notes"])
@limiter.limit("30/minute")
async def move_note_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Move a note to a different folder"""
    try:
        old_path = data.get('oldPath', '')
        new_path = data.get('newPath', '')
        
        if not old_path or not new_path:
            raise HTTPException(status_code=400, detail="Both oldPath and newPath required")
        
        notes_dir = get_project_notes_dir(project_id)
        success, error_msg = move_note(notes_dir, old_path, new_path)
        
        if not success:
            raise HTTPException(status_code=400, detail=error_msg or "Failed to move note")
        
        # Update share token path if note was shared
        update_token_path(notes_dir, old_path, new_path)
        
        # Run plugin hooks
        plugin_manager.dispatch('on_note_save', note_path=new_path, content='')
        
        return {
            "success": True,
            "oldPath": old_path,
            "newPath": new_path,
            "message": "Note moved successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to move note"))


@api_router.post("/folders/move", tags=["Folders"])
@limiter.limit("20/minute")
async def move_folder_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Move a folder to a different location"""
    try:
        old_path = data.get('oldPath', '')
        new_path = data.get('newPath', '')
        
        if not old_path or not new_path:
            raise HTTPException(status_code=400, detail="Both oldPath and newPath required")
        
        notes_dir = get_project_notes_dir(project_id)
        success, error_msg = move_folder(notes_dir, old_path, new_path)
        
        if not success:
            raise HTTPException(status_code=400, detail=error_msg or "Failed to move folder")
        
        return {
            "success": True,
            "oldPath": old_path,
            "newPath": new_path,
            "message": "Folder moved successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to move folder"))


@api_router.post("/folders/rename", tags=["Folders"])
@limiter.limit("30/minute")
async def rename_folder_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Rename a folder"""
    try:
        old_path = data.get('oldPath', '')
        new_path = data.get('newPath', '')
        
        if not old_path or not new_path:
            raise HTTPException(status_code=400, detail="Both oldPath and newPath required")
        
        notes_dir = get_project_notes_dir(project_id)
        success, error_msg = rename_folder(notes_dir, old_path, new_path)
        
        if not success:
            raise HTTPException(status_code=400, detail=error_msg or "Failed to rename folder")
        
        return {
            "success": True,
            "oldPath": old_path,
            "newPath": new_path,
            "message": "Folder renamed successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to rename folder"))


@api_router.delete("/folders/{folder_path:path}", tags=["Folders"])
@limiter.limit("20/minute")
async def delete_folder_endpoint(request: Request, folder_path: str, project_id: str | None = None):
    """Delete a folder and all its contents"""
    try:
        if not folder_path:
            raise HTTPException(status_code=400, detail="Folder path required")
        
        notes_dir = get_project_notes_dir(project_id)
        success = delete_folder(notes_dir, folder_path)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete folder")
        
        return {
            "success": True,
            "path": folder_path,
            "message": "Folder deleted successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to delete folder"))


# --- Tags Endpoints ---

@api_router.get("/tags", tags=["Tags"])
async def list_tags(project_id: str | None = None):
    """
    Get all tags used across all notes with their counts.
    
    Returns:
        Dictionary mapping tag names to note counts
    """
    try:
        tags = get_all_tags(get_project_notes_dir(project_id))
        return {"tags": tags}
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load tags"))


@api_router.post("/tags/preview", tags=["Tags"])
async def preview_tag_batch_endpoint(data: dict, project_id: str | None = None):
    """Preview a tag rename/merge using current document fingerprints."""
    try:
        resolved_project_id = project_id or _story_project_id
        result = preview_tag_batch(
            get_project_notes_dir(resolved_project_id),
            operation=data.get("operation", "rename"),
            source_tag=data.get("from_tag"),
            target_tag=data.get("to_tag"),
            paths=data.get("paths"),
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to preview tag update"))


@api_router.post("/tags/apply", tags=["Tags"])
async def apply_tag_batch_endpoint(data: dict, project_id: str | None = None):
    """Apply a previously previewed tag batch only if it is still fresh."""
    try:
        resolved_project_id = project_id or _story_project_id
        result = apply_tag_batch(
            get_project_notes_dir(resolved_project_id),
            operation=data.get("operation", "rename"),
            source_tag=data.get("from_tag"),
            target_tag=data.get("to_tag"),
            preview_id=data.get("preview_id", ""),
            paths=data.get("paths"),
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to apply tag update"))


@api_router.get("/tags/{tag_name}", tags=["Tags"])
async def get_notes_by_tag_endpoint(
    tag_name: str,
    limit: Optional[int] = None,
    offset: int = 0,
    project_id: str | None = None,
):
    """
    Get all notes that have a specific tag with optional pagination.

    Args:
        tag_name: The tag to filter by (case-insensitive)
        limit: Maximum number of notes to return (optional, no default limit)
        offset: Number of notes to skip (default: 0)

    Returns:
        List of notes matching the tag
    
    Examples:
        GET /api/tags/docker              -> All notes with #docker tag
        GET /api/tags/docker?limit=10     -> First 10 notes with #docker tag
    """
    try:
        notes = get_notes_by_tag(get_project_notes_dir(project_id), tag_name)
        
        # Apply pagination with consistent sorting by path
        paginated = paginate(
            items=notes,
            limit=limit,
            offset=offset,
            sort_key=lambda x: x.get('path', '').lower()
        )
        
        response = {
            "tag": tag_name,
            "count": paginated.total,
            "notes": paginated.items
        }
        
        # Include pagination metadata only when limit is specified
        if limit is not None:
            response["pagination"] = paginated.to_dict()
        
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get notes by tag"))


# --- Template Endpoints ---

@api_router.get("/templates", tags=["Templates"])
@limiter.limit("120/minute")
async def list_templates(request: Request, project_id: str | None = None):
    """
    List all available templates from _templates folder.
    
    Returns:
        List of template metadata
    """
    try:
        templates = get_templates(get_project_notes_dir(project_id))
        return {"templates": templates}
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to list templates"))


@api_router.get("/templates/{template_name}", tags=["Templates"])
@limiter.limit("120/minute")
async def get_template(request: Request, template_name: str, project_id: str | None = None):
    """
    Get content of a specific template.
    
    Args:
        template_name: Name of the template (without .md extension)
        
    Returns:
        Template name and content
    """
    try:
        content = get_template_content(get_project_notes_dir(project_id), template_name)
        
        if content is None:
            raise HTTPException(status_code=404, detail="Template not found")
        
        return {
            "name": template_name,
            "content": content
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get template"))


@api_router.post("/templates/create-note", tags=["Templates"])
@limiter.limit("60/minute")
async def create_note_from_template(request: Request, data: dict, project_id: str | None = None):
    """
    Create a new note from a template with placeholder replacement.
    
    Args:
        data: Dictionary containing templateName and notePath
        
    Returns:
        Success status, path, and created content
    """
    try:
        template_name = data.get('templateName', '')
        note_path = data.get('notePath', '')
        
        if not template_name or not note_path:
            raise HTTPException(status_code=400, detail="Template name and note path required")
        
        # Get template content
        notes_dir = get_project_notes_dir(project_id, create=True)
        template_content = get_template_content(notes_dir, template_name)
        
        if template_content is None:
            raise HTTPException(status_code=404, detail="Template not found")
        
        # Apply placeholder replacements
        final_content = apply_template_placeholders(template_content, note_path)
        
        # Run on_note_create hook BEFORE saving (allows plugins to modify initial content)
        final_content = plugin_manager.dispatch(
            'on_note_create',
            note_path=note_path,
            initial_content=final_content
        )
        
        # Run on_note_save hook (can transform content, e.g., encrypt)
        transformed_content = plugin_manager.dispatch('on_note_save', note_path=note_path, content=final_content)
        
        # Save the note with the (potentially modified/transformed) content
        success = save_note(notes_dir, note_path, transformed_content)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to create note from template")
        
        return {
            "success": True,
            "path": note_path,
            "message": "Note created from template successfully",
            "content": final_content
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to create note from template"))


# --- Notes Endpoints ---

@api_router.get("/notes", tags=["Notes"])
async def list_notes(
    limit: Optional[int] = None,
    offset: int = 0,
    project_id: str | None = None,
):
    """
    List all notes with metadata.
    
    Supports optional pagination for API consumers (MCP, scripts):
    - No parameters: Returns all notes (frontend compatibility)
    - With limit: Returns paginated results with metadata
    
    Args:
        limit: Maximum number of notes to return (optional, no default limit)
        offset: Number of notes to skip (default: 0)
    
    Examples:
        GET /api/notes              -> All notes
        GET /api/notes?limit=20     -> First 20 notes
        GET /api/notes?limit=20&offset=20 -> Notes 21-40
    """
    try:
        resolved_project_id = project_id or _story_project_id
        notes_dir = get_project_notes_dir(resolved_project_id)
        notes, folders = scan_notes_fast_walk(notes_dir, include_media=True)
        
        # Apply pagination with consistent sorting by path for stable results
        result = paginate(
            items=notes,
            limit=limit,
            offset=offset,
            sort_key=lambda x: x.get('path', '').lower()
        )
        
        response = {
            "project_id": resolved_project_id,
            # The API paths remain relative to the project document root. The
            # frontend presents this descriptor as the visible <project_id>/
            # folder, so users can work with a programming-project-shaped tree
            # without leaking the internal storage path.
            "project_root": {"id": resolved_project_id, "path": ""},
            "notes": result.items,
            "folders": folders
        }
        
        # Include pagination metadata only when limit is specified
        if limit is not None:
            response["pagination"] = result.to_dict()
        
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to list notes"))


@api_router.patch("/notes/{note_path:path}/tags", tags=["Tags", "Notes"])
@limiter.limit("60/minute")
async def update_note_tags_endpoint(
    note_path: str,
    data: dict,
    project_id: str | None = None,
):
    """Add or remove frontmatter tags without replacing the note body."""
    try:
        resolved_project_id = project_id or _story_project_id
        result = update_note_tags(
            get_project_notes_dir(resolved_project_id),
            note_path,
            add=data.get("add", []),
            remove=data.get("remove", []),
            expected_fingerprint=data.get("expected_fingerprint"),
        )
        result["project_id"] = resolved_project_id
        return result
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to update note tags"))


@api_router.get("/notes/{note_path:path}/backlinks", tags=["Graph", "Notes"])
async def get_note_backlinks_endpoint(
    note_path: str,
    project_id: str | None = None,
):
    """Return reverse links as a first-class, project-scoped view."""
    try:
        resolved_project_id = project_id or _story_project_id
        return get_note_backlink_view(
            get_project_notes_dir(resolved_project_id),
            note_path,
            resolved_project_id,
        )
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load backlinks"))


@api_router.get("/notes/{note_path:path}", tags=["Notes"])
async def get_note(
    note_path: str,
    include_backlinks: bool = True,
    project_id: str | None = None,
):
    """Get a specific note's content with optional backlinks"""
    try:
        notes_dir = get_project_notes_dir(project_id)
        content = get_note_content(notes_dir, note_path)
        if content is None:
            raise HTTPException(status_code=404, detail="Note not found")

        # Run on_note_load hook (can transform content, e.g., decrypt)
        content = plugin_manager.dispatch('on_note_load', note_path=note_path, content=content)

        response = {
            "path": note_path,
            "content": content,
            "metadata": create_note_metadata(notes_dir, note_path)
        }
        
        if include_backlinks:
            response["backlinks"] = get_backlinks(notes_dir, note_path)
        
        return response
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load note"))


@api_router.post("/notes/{note_path:path}", tags=["Notes"])
# This is the autosave endpoint. With autosave_delay_ms at its 1000ms default a single
# editing session can approach one request per second on its own, so the limit has to
# sit well clear of that or active typing starts failing to save.
@limiter.limit("300/minute")
async def create_or_update_note(
    request: Request,
    note_path: str,
    content: dict,
    project_id: str | None = None,
):
    """Create or update a note"""
    try:
        note_content = content.get('content', '')
        
        # Check if this is a new note (doesn't exist yet)
        notes_dir = get_project_notes_dir(project_id, create=True)
        existing_content = get_note_content(notes_dir, note_path)
        is_new_note = existing_content is None
        
        # If creating a new note, run on_note_create hook to allow plugins to modify initial content
        if is_new_note:
            note_content = plugin_manager.dispatch(
                'on_note_create',
                note_path=note_path,
                initial_content=note_content
            )
        
        # Run on_note_save hook (can transform content, e.g., encrypt)
        transformed_content = plugin_manager.dispatch('on_note_save', note_path=note_path, content=note_content)
        
        success = save_note(notes_dir, note_path, transformed_content)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to save note")
        
        response = {
            "success": True,
            "path": note_path,
            "message": "Note created successfully" if is_new_note else "Note saved successfully",
            "content": note_content  # Return the (potentially modified) content
        }
        if content.get("sync_story_rules", True) is False:
            story_sync = defer_story_rule_document_sync(note_path, project_id)
        else:
            story_sync = sync_saved_story_rule_document(notes_dir, note_path, project_id)
        if story_sync is not None:
            response["story_sync"] = story_sync
        return response
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to save note"))


@api_router.patch("/notes/{note_path:path}", tags=["Notes"])
@limiter.limit("60/minute")
async def append_to_note(
    request: Request,
    note_path: str,
    data: dict,
    project_id: str | None = None,
):
    """
    Append content to an existing note without overwriting.
    
    Perfect for journals, logs, or collecting ideas incrementally.
    
    Args:
        note_path: Path to the note
        data: Dictionary with 'content' to append and optional 'add_timestamp' boolean
    """
    try:
        content_to_append = data.get('content', '')
        add_timestamp = data.get('add_timestamp', False)
        
        if not content_to_append:
            raise HTTPException(status_code=400, detail="Content to append is required")
        
        # Get existing content
        notes_dir = get_project_notes_dir(project_id)
        existing_content = get_note_content(notes_dir, note_path)
        
        if existing_content is None:
            raise HTTPException(status_code=404, detail="Note not found")
        
        # Build the appended content
        if add_timestamp:
            from datetime import datetime
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
            content_to_append = f"\n\n---\n\n**{timestamp}**\n\n{content_to_append}"
        else:
            content_to_append = f"\n\n{content_to_append}"
        
        new_content = existing_content + content_to_append
        
        # Run on_note_save hook
        transformed_content = plugin_manager.dispatch('on_note_save', note_path=note_path, content=new_content)
        
        success = save_note(notes_dir, note_path, transformed_content)
        
        if not success:
            raise HTTPException(status_code=500, detail="Failed to append to note")
        
        response = {
            "success": True,
            "path": note_path,
            "message": "Content appended successfully"
        }
        if data.get("sync_story_rules", True) is False:
            story_sync = defer_story_rule_document_sync(note_path, project_id)
        else:
            story_sync = sync_saved_story_rule_document(notes_dir, note_path, project_id)
        if story_sync is not None:
            response["story_sync"] = story_sync
        return response
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to append to note"))


@api_router.delete("/notes/{note_path:path}", tags=["Notes"])
@limiter.limit("30/minute")
async def remove_note(request: Request, note_path: str, project_id: str | None = None):
    """Delete a note"""
    try:
        notes_dir = get_project_notes_dir(project_id)
        success = delete_note(notes_dir, note_path)
        
        if not success:
            raise HTTPException(status_code=404, detail="Note not found")
        
        # Clean up any share token for this note
        delete_token_for_note(notes_dir, note_path)
        
        # Run plugin hooks
        plugin_manager.dispatch('on_note_delete', note_path=note_path)
        
        return {
            "success": True,
            "message": "Note deleted successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to delete note"))


# Shared by the archive route and the startup sweep that clears its leftovers.
ARCHIVE_TEMP_PREFIX = 'storyide-archive-'
LEGACY_ARCHIVE_TEMP_PREFIX = 'notediscovery-archive-'

# Already-compressed formats. Deflating these again costs six times the CPU and
# saves nothing: on a 110 MB test vault, storing them instead took the zip from
# 6.7s to 1.1s and grew the archive by 0.1 MB.
STORED_ARCHIVE_EXTENSIONS = {
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif',
    '.mp3', '.m4a', '.ogg', '.oga', '.opus', '.flac',
    '.mp4', '.webm', '.mov', '.mkv', '.avi',
    '.pdf', '.zip', '.gz', '.bz2', '.xz', '.7z', '.rar',
}


# Kept off the /export/ prefix on purpose: /export/{note_path} uses a path
# converter that swallows everything after it, so any sibling route there is only
# reachable by being declared first and can be broken by reordering.
#
# Deliberately sync rather than async. Zipping blocks, so on the event loop it
# would freeze every other request for the duration; as a plain def, FastAPI runs
# it in a worker thread and the app stays responsive while it works.
@api_router.get("/archive", tags=["Export"])
@limiter.limit("10/minute")
def download_folder_archive(request: Request, folder: str = ""):
    """
    Download a folder and everything under it as a zip file.

    The vault on disk is the source of truth: notes, their `_attachments` and any
    other files come out exactly as they are stored, so the archive can be
    unzipped into another vault or read in any editor. Note content is not
    parsed, which means media a note links to from a *different* folder is not
    pulled in — exporting a folder gives you that folder.

    Symlinks, dot-files and dot-directories are skipped. Disabled in demo mode.

    Query Parameters:
        folder: Folder to archive, relative to the vault root. Omit it (or pass an
                empty value) to archive the whole vault.

    Returns:
        A zip file, with paths inside it relative to the requested folder.
    """
    # Notes can be written in demo mode, so without this anyone could upload
    # attachments and then ask for a zip of the whole vault ten times a minute, on
    # the demo's bandwidth. Nothing about trying the app out needs its content
    # downloaded. This also puts the rate limit above out of reach, since limits
    # only apply in demo mode; it stays for the day this guard is lifted.
    if DEMO_MODE:
        raise HTTPException(status_code=403, detail="Archiving is disabled in demo mode")

    notes_dir = config['storage']['notes_dir']
    folder_path = (folder or '').strip().strip('/')

    folder_dir = resolve_vault_folder(notes_dir, folder_path)
    if folder_dir is None:
        raise HTTPException(status_code=404, detail="Folder not found")

    files, total_bytes = collect_folder_files(notes_dir, folder_dir)
    if not files:
        raise HTTPException(status_code=404, detail="Folder has no files to archive")

    if total_bytes > ARCHIVE_MAX_FOLDER_MB * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Folder is {total_bytes / (1024 * 1024):.0f} MB, which is over the "
                f"{ARCHIVE_MAX_FOLDER_MB} MB limit. Archive a subfolder instead, "
                f"or raise ARCHIVE_MAX_FOLDER_MB."
            ),
        )

    # Built on disk, not in memory: a vault-sized archive has no business in RAM,
    # and a real file lets FileResponse send a Content-Length so browsers can show
    # download progress.
    handle = tempfile.NamedTemporaryFile(prefix=ARCHIVE_TEMP_PREFIX, suffix='.zip', delete=False)
    handle.close()
    archive_path = Path(handle.name)

    try:
        with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for file_path, arcname in files:
                try:
                    archive.write(file_path, arcname, compress_type=(
                        zipfile.ZIP_STORED if file_path.suffix.lower() in STORED_ARCHIVE_EXTENSIONS
                        else zipfile.ZIP_DEFLATED
                    ))
                except OSError:
                    # The response only carries a generic message, so name the file
                    # here: one unreadable file fails the whole archive and the owner
                    # needs to know which one to fix.
                    logger.error("Folder archive aborted, cannot read %s", file_path)
                    raise
    except Exception as e:
        archive_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to archive folder"))

    logger.info(
        "Folder archive: %s | %d files | %.1f MB in | %.1f MB out",
        folder_path or '(vault root)', len(files),
        total_bytes / (1024 * 1024), archive_path.stat().st_size / (1024 * 1024),
    )

    # The vault root has no folder name to borrow, so it takes the app's. Also
    # catches ".", which Path reduces to no name at all.
    label = Path(folder_path).name or config['app']['name']
    return FileResponse(
        archive_path,
        media_type='application/zip',
        filename=f'{label}.zip',
        # Declaring an encoding is how Starlette's GZipMiddleware is told to leave a
        # response alone. Without it every download is gzipped again, which on a zip
        # costs CPU to make the payload slightly larger, and drops the Content-Length
        # the browser needs to show download progress.
        headers={'Content-Encoding': 'identity'},
        # Deleted once the response has been sent, however that turns out.
        background=BackgroundTask(archive_path.unlink, missing_ok=True),
    )


@api_router.get("/export/{note_path:path}", tags=["Export"])
@limiter.limit("30/minute")
async def export_note_to_html(request: Request, note_path: str, theme: Optional[str] = None, download: bool = True):
    """
    Export a note as a standalone HTML file.

    The HTML includes all necessary CSS, MathJax, Mermaid, and syntax highlighting
    for offline viewing. Images are embedded as base64.

    Query Parameters:
        theme: Optional theme name (defaults to current theme or 'light')
        download: If true (default), returns as file download. If false, displays in browser with print button.

    Returns:
        HTML file (download or inline based on download parameter)
    """
    try:
        notes_dir = Path(get_project_notes_dir(request.query_params.get('project_id')))
        
        # Read note content
        content = get_note_content(str(notes_dir), note_path)
        if content is None:
            raise HTTPException(status_code=404, detail="Note not found")
        
        # Run on_note_load hook (can transform content, e.g., decrypt)
        content = plugin_manager.dispatch('on_note_load', note_path=note_path, content=content)
        
        # Strip YAML frontmatter (like the preview does)
        content = strip_frontmatter(content)
        
        # Get note folder for resolving relative image paths
        note_file_path = notes_dir / note_path
        note_folder = note_file_path.parent
        
        # Embed images as base64
        content_with_images = embed_images_as_base64(content, note_folder, notes_dir)
        
        # Convert wikilinks to decorative HTML links
        content_with_links = convert_wikilinks_to_html(content_with_images)
        
        # Get theme CSS
        theme_name = theme or 'light'
        theme_css = get_theme_css(str(THEMES_DIR), theme_name)
        if not theme_css:
            theme_css = get_theme_css(str(THEMES_DIR), "light")
            theme_name = "light"
        
        # Strip data-theme selector
        theme_css = theme_css.replace(f':root[data-theme="{theme_name}"]', ':root')
        theme_css = theme_css.replace(':root[data-theme="light"]', ':root')
        theme_css = theme_css.replace(':root[data-theme="dark"]', ':root')
        
        # Determine if dark theme
        is_dark = 'dark' in theme_name.lower() or theme_name in ['dracula', 'nord', 'monokai', 'cobalt2', 'gruvbox-dark']
        
        # Get note title
        title = Path(note_path).stem
        
        # A download has to render anywhere, so it keeps the CDN URLs; the print
        # preview is served by us and can use the vendored copies.
        html_content = generate_export_html(
            title=title,
            content=content_with_links,
            theme_css=theme_css,
            is_dark=is_dark,
            show_print_button=not download,
            local_assets=not download
        )
        
        # Return as downloadable file or inline (for print preview)
        if download:
            filename = f"{title}.html"
            return Response(
                content=html_content,
                media_type="text/html",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"'
                }
            )
        else:
            # Return inline for browser display (print preview)
            return HTMLResponse(content=html_content)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to export note"))


@api_router.get("/search", tags=["Search"])
async def search(
    q: str,
    limit: Optional[int] = None,
    offset: int = 0,
    project_id: str | None = None,
):
    """
    Search notes by content with optional pagination.
    
    Args:
        q: Search query string
        limit: Maximum number of results to return (optional, no default limit)
        offset: Number of results to skip (default: 0)
    
    Examples:
        GET /api/search?q=docker              -> All matching results
        GET /api/search?q=docker&limit=10     -> First 10 results
        GET /api/search?q=docker&limit=10&offset=10 -> Results 11-20
    """
    try:
        if not config['search']['enabled']:
            raise HTTPException(status_code=403, detail="Search is disabled")

        # Handle empty query gracefully
        if not q or not q.strip():
            return {
                "results": [],
                "query": q,
                "message": "No search term provided"
            }

        # Below the floor, skip the vault read but still run the hooks, so a
        # plugin answering a short trigger of its own keeps working.
        if len(q.strip()) < SEARCH_MIN_QUERY_LENGTH:
            results = []
        else:
            results = search_notes(get_project_notes_dir(project_id), q)

        # Run plugin hooks — a plugin may return a replacement result set
        hooked = plugin_manager.dispatch('on_search', query=q, results=results)
        plugin_replaced = hooked is not results
        results = hooked

        # Core results are sorted by path so pagination is reproducible between
        # requests (search_notes emits them in mtime order, which shifts as notes
        # are edited). A plugin that returns its own list has chosen an order —
        # relevance, due date — so keep it, and with it the responsibility for
        # making that order stable across calls.
        paginated = paginate(
            items=results,
            limit=limit,
            offset=offset,
            sort_key=None if plugin_replaced else (lambda x: x.get('path', '').lower())
        )
        
        response = {
            "results": paginated.items,
            "query": q
        }
        
        # Include pagination metadata only when limit is specified
        if limit is not None:
            response["pagination"] = paginated.to_dict()
        
        return response
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Search failed"))


@api_router.get("/graph", tags=["Graph"])
async def get_graph(
    project_id: str | None = None,
    view: str = "documents",
    node_types: str = "",
    edge_types: str = "",
    tag: str = "",
    root: str = "",
    depth: int = 1,
    q: str = "",
    limit: int = 500,
):
    """Return the selected project graph, preserving the document view shape."""
    try:
        resolved_project_id = project_id or _story_project_id
        return build_unified_graph(
            get_project_notes_dir(resolved_project_id),
            get_story_store(resolved_project_id),
            view=view,
            node_types=[item for item in node_types.split(",") if item.strip()],
            edge_types=[item for item in edge_types.split(",") if item.strip()],
            tag=tag or None,
            root=root or None,
            depth=depth,
            query=q,
            limit=limit,
        )
    except StoryStateError as exc:
        raise workflow_http_error(exc) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to generate graph data"))


@api_router.get("/plugins", tags=["Plugins"])
async def list_plugins():
    """List all available plugins"""
    return {"plugins": plugin_manager.list_plugins()}


@api_router.post("/plugins/{plugin_name}/toggle", tags=["Plugins"])
@limiter.limit("10/minute")
async def toggle_plugin(request: Request, plugin_name: str, enabled: dict):
    """Enable or disable a plugin"""
    try:
        is_enabled = enabled.get('enabled', False)
        if is_enabled:
            plugin_manager.enable_plugin(plugin_name)
        else:
            plugin_manager.disable_plugin(plugin_name)
        
        return {
            "success": True,
            "plugin": plugin_name,
            "enabled": is_enabled
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to toggle plugin"))


# ============================================================================
# Index observability — internal counters & sizes for debugging
#
# Useful for confirming the index is doing what we expect (build_count >0,
# search_terms not empty, fingerprint_short_circuits incrementing on idle
# warm scans). Not rate-limited — cheap, no I/O, dict lookups only.
# ============================================================================

@api_router.get("/index/stats", tags=["System"])
async def get_index_stats(project_id: str | None = None):
    return note_index.stats(get_project_notes_dir(project_id))


# ============================================================================
# Stats Endpoint (for dashboards)
# ============================================================================

@api_router.get("/stats", tags=["Stats"])
@limiter.limit("30/minute")
async def get_stats(request: Request, project_id: str | None = None):
    """At-a-glance counts for dashboard widgets (Homepage etc.).

    All vault aggregates are read from the in-memory index — no file walk on
    the request path. Templates / plugins / version are looked up directly."""
    try:
        notes_dir = get_project_notes_dir(project_id)
        ensure_index_built(notes_dir)
        s = note_index.summary(notes_dir)

        templates_count = len(get_templates(notes_dir))
        enabled_plugins = sum(1 for p in plugin_manager.plugins.values() if p.enabled)

        version = "unknown"
        version_file = Path(__file__).parent.parent / "VERSION"
        if version_file.exists():
            version = version_file.read_text().strip()

        return {
            "notes_count": s["notes_count"],
            "folders_count": s["folders_count"],
            "tags_count": s["tags_count"],
            "templates_count": templates_count,
            "media_count": s["media_count"],
            "total_size_bytes": s["total_size_bytes"],
            "last_modified": s["last_modified"],
            "plugins_enabled": enabled_plugins,
            "version": version,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get stats"))


# ============================================================================
# Share Token Endpoints (authenticated)
# ============================================================================

def _share_base_url(request: Request) -> str:
    """Origin used when building share links for the API response.

    Prefer SHARE_PUBLIC_ORIGIN when configured so API consumers (and the UI
    before _localizeShareUrl runs) see the public host. Otherwise use the
    request's base URL as before.
    """
    if SHARE_PUBLIC_ORIGIN:
        return SHARE_PUBLIC_ORIGIN
    return str(request.base_url).rstrip('/')


@api_router.post("/share/{note_path:path}", tags=["Sharing"])
@limiter.limit("30/minute")
async def create_share(
    request: Request,
    note_path: str,
    data: dict = None,
    project_id: str | None = None,
):
    """
    Create a share token for a note.
    Returns the share URL that can be accessed without authentication.
    Optionally accepts { "theme": "theme-name" } to set the display theme, and
    { "slug": "custom-name" } to choose the token instead of generating one. On a
    note that is already shared, a different slug renames the link and the previous
    URL stops working.
    """
    try:
        notes_dir = get_project_notes_dir(project_id)
        
        # Get theme from request body (default to light)
        theme = "light"
        slug = None
        if data and isinstance(data, dict):
            theme = data.get('theme', 'light')
            # Absent and blank both mean "generate one", so the UI can send the field
            # unconditionally.
            if data.get('slug') not in (None, ''):
                slug = data.get('slug')
        
        # Add .md extension if not present
        if not note_path.endswith('.md'):
            note_path = f"{note_path}.md"
        
        # Check if note exists
        content = get_note_content(notes_dir, note_path)
        if content is None:
            raise HTTPException(status_code=404, detail="Note not found")
        
        # Create or get existing token (with theme)
        try:
            token = create_share_token(notes_dir, note_path, theme, slug)
        except ShareSlugError as e:
            # 409 for a name someone else holds, 400 for a name that could never work.
            raise HTTPException(
                status_code=409 if e.reason == 'taken' else 400,
                detail={"reason": e.reason, "message": f"Share slug rejected: {e.reason}"},
            )
        if not token:
            raise HTTPException(status_code=500, detail="Failed to create share token")
        
        # Build share URL
        share_url = f"{_share_base_url(request)}/share/{token}"
        if project_id:
            share_url += f"?project_id={quote_plus(project_id)}"
        
        return {
            "success": True,
            "token": token,
            "url": share_url,
            "path": note_path,
            "theme": theme
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to create share"))


@api_router.get("/share/{note_path:path}", tags=["Sharing"])
@limiter.limit("120/minute")
async def get_share_status(
    request: Request,
    note_path: str,
    project_id: str | None = None,
):
    """
    Get the share status for a note.
    Returns whether the note is shared and its share URL if so.
    """
    try:
        notes_dir = get_project_notes_dir(project_id)
        
        # Add .md extension if not present
        if not note_path.endswith('.md'):
            note_path = f"{note_path}.md"
        
        # Get share info
        info = get_share_info(notes_dir, note_path)
        
        if info.get('shared'):
            info['url'] = f"{_share_base_url(request)}/share/{info['token']}"
        
        return info
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get share status"))


@api_router.get("/share-slug", tags=["Sharing"])
@limiter.limit("120/minute")
async def check_share_slug(
    request: Request,
    slug: str,
    note_path: str = "",
    project_id: str | None = None,
):
    """
    Report whether a custom share slug is usable, so the share dialog can say so
    before the user commits to it. Advisory: the POST validates again, since another
    request can claim the same name in between.

    The limit is generous because the UI calls this while the user types.
    """
    try:
        candidate = validate_slug(slug)
    except ShareSlugError as e:
        return {"available": False, "reason": e.reason}

    # A note's own current token is not a conflict, so editing a link and saving it
    # unchanged is not reported as taken.
    owner_path = note_path or None
    if owner_path and not owner_path.endswith('.md'):
        owner_path = f"{owner_path}.md"

    notes_dir = get_project_notes_dir(project_id)
    if not is_slug_available(notes_dir, candidate, owner_path):
        return {"available": False, "reason": "taken"}
    return {"available": True, "reason": None}


@api_router.get("/shared-notes", tags=["Sharing"])
@limiter.limit("60/minute")
async def list_shared_notes(request: Request, project_id: str | None = None):
    """
    Get a list of all currently shared note paths.
    Used for displaying share indicators in the UI.
    """
    try:
        notes_dir = get_project_notes_dir(project_id)
        shared_paths = get_all_shared_paths(notes_dir)
        return {"paths": shared_paths}
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get shared notes"))


@api_router.delete("/share/{note_path:path}", tags=["Sharing"])
@limiter.limit("30/minute")
async def delete_share(
    request: Request,
    note_path: str,
    project_id: str | None = None,
):
    """
    Revoke sharing for a note (delete the share token).
    """
    try:
        notes_dir = get_project_notes_dir(project_id)
        
        # Add .md extension if not present
        if not note_path.endswith('.md'):
            note_path = f"{note_path}.md"
        
        # Revoke token
        success = revoke_share_token(notes_dir, note_path)
        
        return {
            "success": success,
            "message": "Share revoked" if success else "Note was not shared"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to revoke share"))


# ============================================================================
# Public Share Endpoint (no authentication required)
# ============================================================================

@app.get("/share/{token}", response_class=HTMLResponse, tags=["Sharing"])
@limiter.limit("60/minute")
async def view_shared_note(
    request: Request,
    token: str,
    project_id: str | None = None,
):
    """
    View a shared note by its token.
    No authentication required - anyone with the token can view.
    """
    try:
        notes_dir = Path(get_project_notes_dir(project_id))
        
        # Look up note by token (returns dict with path and theme)
        share_info = get_note_by_token(str(notes_dir), token)
        if not share_info:
            raise HTTPException(status_code=404, detail="Shared note not found or link expired")
        
        note_path = share_info['path']
        theme = share_info.get('theme', 'light')
        
        # Read note content
        content = get_note_content(str(notes_dir), note_path)
        if content is None:
            # Note was deleted but token still exists - clean up
            delete_token_for_note(str(notes_dir), note_path)
            raise HTTPException(status_code=404, detail="Note no longer exists")
        
        # Strip YAML frontmatter (like the preview does)
        content = strip_frontmatter(content)
        
        # Get note folder for resolving relative image paths
        note_file_path = notes_dir / note_path
        note_folder = note_file_path.parent
        
        # Embed images as base64
        content_with_images = embed_images_as_base64(content, note_folder, notes_dir)
        
        # Convert wikilinks to decorative HTML links
        content_with_links = convert_wikilinks_to_html(content_with_images)
        
        # Use the theme that was set when sharing
        theme_css = get_theme_css(str(THEMES_DIR), theme)
        if not theme_css:
            theme_css = get_theme_css(str(THEMES_DIR), "light")
            theme = "light"
        
        # Strip data-theme selector
        theme_css = theme_css.replace(f':root[data-theme="{theme}"]', ':root')
        theme_css = theme_css.replace(':root[data-theme="light"]', ':root')
        theme_css = theme_css.replace(':root[data-theme="dark"]', ':root')
        
        # Determine if dark theme
        is_dark = 'dark' in theme.lower() or theme in ['dracula', 'nord', 'monokai', 'cobalt2', 'gruvbox-dark']
        
        # Get note title
        title = Path(note_path).stem
        
        # Served by this instance, so the vendored libraries are reachable
        html_content = generate_export_html(
            title=title,
            content=content_with_links,
            theme_css=theme_css,
            is_dark=is_dark,
            local_assets=True
        )
        
        return HTMLResponse(content=html_content)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load shared note"))


@app.get("/health", tags=["System"])
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "app": config['app']['name'],
        "version": config['app']['version']
    }


# Catch-all route for SPA (Single Page Application) routing
# This allows URLs like /folder/note to work for direct navigation
@pages_router.get("/{full_path:path}", response_class=HTMLResponse)
@limiter.limit("120/minute")
async def catch_all(full_path: str, request: Request):
    """
    Serve index.html for all non-API routes (including root /).
    This enables client-side routing (e.g., /folder/note)
    """
    # Skip if it's an API route or static file (shouldn't reach here, but just in case)
    if full_path.startswith('api/') or full_path.startswith('static/'):
        raise HTTPException(status_code=404, detail="Not found")
    
    # Serve index.html with app name injected
    index_path = static_path / "index.html"
    async with aiofiles.open(index_path, 'r', encoding='utf-8') as f:
        content = await f.read()
    return _html_page_response(_render_app_name_html(content), request)


# ============================================================================
# Register Routers
# ============================================================================

# Register routers with the main app
# Authentication is applied via router dependencies
# Plugin routes go on api_router so they inherit the same auth dependency;
# mounted last so a plugin cannot shadow a core endpoint.
api_router.include_router(plugin_manager.build_router())
app.include_router(api_router)
app.include_router(pages_router)


# ============================================================================
# Startup warmup
# ============================================================================
# Pre-build the note index off the request path. Mid-warmup requests are safe
# (bulk_set is serialized and short-circuits on the fingerprint).
# Success is logged from inside bulk_set so we get a single line for both
# the initial build and any subsequent rebuilds triggered by external changes.
def _sweep_stale_archives() -> None:
    """Delete archives left behind by downloads that never finished.

    The temp file is removed by a background task once the response has been sent,
    but Starlette runs that after the body loop rather than in a finally, so a
    client that cancels mid-download leaves the archive on disk. Anything older
    than an hour cannot belong to a live request.
    """
    cutoff = time.time() - 3600
    for archive_prefix in (ARCHIVE_TEMP_PREFIX, LEGACY_ARCHIVE_TEMP_PREFIX):
        for stale in Path(tempfile.gettempdir()).glob(f'{archive_prefix}*.zip'):
            try:
                if stale.stat().st_mtime < cutoff:
                    stale.unlink()
                    logger.info("Removed stale archive %s", stale.name)
            except OSError:
                pass  # Being tidy is not worth failing startup over.


def _warmup_note_index() -> None:
    import threading

    def _build() -> None:
        try:
            ensure_index_built(config['storage']['notes_dir'])
        except Exception as exc:
            logger.warning("Vault index rebuild failed (will retry on first request): %s", exc)

    threading.Thread(target=_build, name="note-index-warmup", daemon=True).start()


def _recover_story_jobs() -> None:
    """Mark abandoned leases unknown before the first request after restart."""
    try:
        projects = get_story_store().list_projects(ensure_default=False)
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
    except Exception as exc:
        logger.warning("Story job recovery skipped: %s", exc)


async def _agent_runtime_supervisor(stop_event: asyncio.Event) -> None:
    """Recover queued/expired attempts after a process restart."""

    while not stop_event.is_set():
        try:
            if get_agent_runtime_mode() == "pydanticai":
                runtime_store = get_agent_runtime_store()
                for project in get_global_story_store().list_projects(ensure_default=False):
                    project_id = str(project.get("id") or "").strip()
                    if not project_id:
                        continue
                    runtime_store.recover_expired_attempts(project_id=project_id)
                    # HTTP requests already dispatch detached threads.  The
                    # supervisor only wakes durable queued work after restart;
                    # it must never run model I/O on the FastAPI event loop.
                    if _agent_runtime_project_busy(project_id):
                        continue
                    queued = runtime_store.next_queued_attempt(project_id=project_id)
                    if queued:
                        enqueue_agent_runtime_attempt(project_id, str(queued["id"]))
        except AgentRuntimeConfigError:
            raise
        except Exception:
            logger.exception("Agent Runtime supervisor cycle failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            continue


@asynccontextmanager
async def _runtime_lifespan(_application):
    """Keep the existing FastAPI app as the only runtime lifecycle boundary."""
    get_agent_runtime_mode()  # Invalid values fail startup instead of silently falling back.
    _sweep_stale_archives()
    _recover_story_jobs()
    _warmup_note_index()
    stop_event = asyncio.Event()
    supervisor = None
    if get_agent_runtime_mode() == "pydanticai":
        supervisor = asyncio.create_task(_agent_runtime_supervisor(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if supervisor is not None:
            supervisor.cancel()
            with suppress(asyncio.CancelledError):
                await supervisor
        for worker in _agent_runtime_workers.values():
            worker.stop()
        for task in list(_agent_runtime_tasks):
            task.cancel()
        _agent_runtime_tasks.clear()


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
