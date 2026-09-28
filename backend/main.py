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
import re
import mimetypes
import tempfile
import time
import yaml
import json
import logging
import zipfile
import shutil
from contextlib import asynccontextmanager
import asyncio
from pathlib import Path
from typing import Any, List, Mapping, Optional
from html import escape as html_escape
from urllib.parse import quote, quote_plus, parse_qs, urlparse
import hashlib
import importlib.metadata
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
    search_notes,
    create_note_metadata,
    ensure_directories,
    create_folder,
    move_note,
    move_folder,
    rename_folder,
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
from .story_documents import ChapterDocumentAdapter, content_fingerprint, normalize_note_path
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
from .story_review import ReviewError, ReviewService
from .story_backup import BackupError, create_story_backup, restore_story_backup
from .story_semantics import (
    SemanticError,
    analyze_story_document,
    apply_refactor,
    find_story_references,
    preview_refactor,
)
from .agent_service import AgentContextPreviewConflict, AgentService
from .agent_store import AgentConflict, AgentExpired
from .agent_memory import AgentMemoryConflict, AgentMemoryStore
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

# Load configuration. A source checkout and the Docker image keep these two files
# beside the `backend` package; an installed wheel ships neither, so the startup
# lookup must not assume the checkout layout (gate: tests/test_backend_bootstrap.py
# ::test_import_from_installed_layout_reads_its_own_config_and_metadata_version).
_APP_SOURCE_ROOT = Path(__file__).resolve().parent.parent


def _startup_file(filename: str, env_var: str | None = None) -> Path | None:
    """Locate a file the checkout keeps at its root, or ``None`` when it isn't there.

    Order: an explicit ``env_var`` override, the source root (unchanged for
    development and Docker), then the working directory — which is where an
    installed distribution is normally run from.
    """
    override = os.environ.get(env_var, "").strip() if env_var else ""
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"{env_var} points at a missing file: {path}")
        return path
    for path in (_APP_SOURCE_ROOT / filename, Path.cwd() / filename):
        if path.is_file():
            return path
    return None


config_path = _startup_file("config.yaml", "STORYIDE_CONFIG_FILE")
if config_path is None:
    raise FileNotFoundError(
        "config.yaml not found. Looked in the application root "
        f"({_APP_SOURCE_ROOT / 'config.yaml'}) and the working directory "
        f"({Path.cwd() / 'config.yaml'}); an installed distribution can be pointed at "
        "one with the STORYIDE_CONFIG_FILE environment variable."
    )
logger.info("Config loaded from %s", config_path)
with open(config_path, 'r', encoding='utf-8') as f:
    config = yaml.safe_load(f)

# Load version from VERSION file (single source of truth in a checkout); an
# installed distribution has no such file, so its metadata carries the same string.
version_path = _startup_file("VERSION")
if version_path is None:
    try:
        version = importlib.metadata.version("storyide")
    except importlib.metadata.PackageNotFoundError as exc:
        raise FileNotFoundError(
            "VERSION file not found (checked "
            f"{_APP_SOURCE_ROOT / 'VERSION'} and {Path.cwd() / 'VERSION'}), and this is "
            "not an installed distribution either, so there is no package metadata to "
            "read the version from."
        ) from exc
else:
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

# Keep the command-line launcher and imported ASGI app aligned for deliberate
# host overrides. The default remains the loopback value from config.yaml.
if os.environ.get('STORYIDE_HOST', '').strip():
    config.setdefault('server', {})['host'] = os.environ['STORYIDE_HOST'].strip()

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
# There is no implicit password fallback; authentication must be configured
# explicitly before a non-loopback deployment is allowed to start.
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


_LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}
_INSECURE_SECRET_KEYS = {'', 'change_this_to_a_random_secret_key_in_production', 'insecure_default_key_change_this'}


def validate_runtime_security(resolved_config: Mapping[str, Any]) -> None:
    """Reject deployment combinations that make local-first defaults public."""
    server = resolved_config.get('server') or {}
    authentication = resolved_config.get('authentication') or {}
    host = str(server.get('host') or '').strip().lower()
    auth_enabled = bool(authentication.get('enabled', False))
    allowed_origins = [str(origin).strip() for origin in (server.get('allowed_origins') or [])]

    if host not in _LOOPBACK_HOSTS and not auth_enabled:
        raise RuntimeError(
            f"Refusing non-loopback host '{host or '<empty>'}' with authentication disabled; "
            "bind to loopback or enable authentication with explicit credentials."
        )

    if not auth_enabled:
        return

    secret_key = str(authentication.get('secret_key') or '').strip()
    if secret_key in _INSECURE_SECRET_KEYS:
        raise RuntimeError(
            "Authentication is enabled but authentication.secret_key is empty or uses a default value. "
            "Set AUTHENTICATION_SECRET_KEY to a random secret before starting."
        )

    has_password = bool(str(authentication.get('password_hash') or '').strip())
    has_api_key = bool(str(authentication.get('api_key') or '').strip())
    if not has_password and not has_api_key:
        raise RuntimeError(
            "Authentication is enabled but no password or API key is configured. "
            "Set AUTHENTICATION_PASSWORD or AUTHENTICATION_API_KEY before starting."
        )

    if '*' in allowed_origins:
        raise RuntimeError(
            "Authentication is enabled but CORS allowed_origins contains a wildcard; "
            "set explicit browser origins before starting."
        )


validate_runtime_security(config)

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
app = FastAPI(
    title=config['app']['name'],
    version=config['app']['version'],
    docs_url='/api', # Default is /docs
    redoc_url=None,    # Disable ReDoc at /redoc
    openapi_tags=tags_metadata
)

# CORS middleware configuration
# Use config.yaml to control allowed origins. The default is an explicit list
# of local development origins so credentialed requests never inherit a
# wildcard policy.
allowed_origins = config.get('server', {}).get('allowed_origins', ["http://127.0.0.1:8000"])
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

# Session middleware for authentication. Local-only mode gets an ephemeral
# secret when no persistent secret is configured; authenticated deployments
# are rejected above until they provide an explicit secret.
# Security: Session ID is regenerated after login to prevent session fixation attacks
_session_secret = str(config.get('authentication', {}).get('secret_key') or '').strip()
if not _session_secret:
    _session_secret = secrets.token_urlsafe(32)
    logger.info("Generated an ephemeral local session secret because no secret_key is configured")
app.add_middleware(
    SessionMiddleware,
    secret_key=_session_secret,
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

# PluginManager stays at import because plugin routes are registered through
# plugin_manager.build_router() while assembling api_router, below. Moving it into
# the lifespan would mean moving route registration, so instead only its *side
# effects* moved: directory creation and on_app_startup now run at startup
# (see _runtime_lifespan) and importing this module no longer touches the vault.
plugin_manager = PluginManager(
    config['storage']['plugins_dir'],
    notes_dir=config['storage']['notes_dir'],
    config=config,
)


mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/woff2", ".woff2")

# Mount static files
def resolve_static_root(repo_root: Path) -> Path:
    """The browser bundle lives in the Vite build output, never beside its sources.

    ``frontend/index.html`` is Vite's *entry document* and references
    ``/src/main.tsx``; if it were ever served as the production page the browser
    would get a 200 with HTML that then 404s its own module — a broken app that
    looks alive. Pointing at ``frontend/dist`` makes an unbuilt tree simply
    unbuilt, which ``_ui_index()`` already reports honestly.
    """
    return repo_root / "frontend" / "dist"


static_path = resolve_static_root(Path(__file__).parent.parent)


def _ui_index() -> Path | None:
    """The SPA entrypoint, or None when the frontend has not been built."""
    index = static_path / "index.html"
    return index if index.is_file() else None


# The exported page renders its markdown in the browser, so these are not decorations:
# without marked.js the shared page is a styled frame around nothing. `scripts/
# vendor_assets.py` writes them where the static root can serve them (Vite copies
# ``frontend/public/`` into ``dist/``), and the Docker image drops them in directly.
# The runtime does not fall back to a CDN - docs/licenses/…-notices.md records that as
# a product constraint - so a served page checks them instead of promising them.
_VENDORED_EXPORT_ASSETS = (
    "vendor/marked/marked.min.js",
    "vendor/dompurify/purify.min.js",
    "vendor/highlight.js/highlight.min.js",
    "vendor/highlight.js/styles/github.min.css",
    "vendor/highlight.js/styles/github-dark.min.css",
    "vendor/mathjax/tex-mml-chtml.js",
    "vendor/mermaid/mermaid.esm.min.mjs",
)


def _vendored_assets_ready() -> bool:
    return all((static_path / relative).is_file() for relative in _VENDORED_EXPORT_ASSETS)


def _attachment_headers(filename: str) -> dict[str, str]:
    """A Content-Disposition that survives a Chinese chapter title.

    Header values leave as latin-1, so a non-ASCII filename used to raise inside the
    export route's catch-all and answer 500 for every CJK note - which is most of what
    this product writes. RFC 6266 keeps an ASCII fallback for old clients and the real
    name in ``filename*``; quotes and newlines are stripped so a note title cannot add
    a header of its own.
    """
    cleaned = filename.replace('"', "").replace("\r", "").replace("\n", "")
    fallback = cleaned.encode("ascii", "replace").decode("ascii").replace("?", "_") or "export.html"
    return {"Content-Disposition": f"attachment; filename=\"{fallback}\"; filename*=UTF-8\'\'{quote(cleaned, safe='')}"}


def _vendor_assets_unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "vendor_assets_missing",
            "message": "离线渲染库没有安装，公开分享页与打印预览会渲染不出正文。",
            "fix": "python scripts/vendor_assets.py && npm --prefix frontend run build",
        },
    )


# Vite writes every bundle name with an embedded content hash
# (``assets/index-CwvslrDU.js``), which is what makes an indefinite cache safe: a new
# build cannot reuse an address that still holds different bytes. The mount hands
# ``scope["path"]`` both with and without the ``/static`` prefix depending on how the
# request arrived, so either shape counts.
_HASHED_ASSET_RE = re.compile(r"^(?:/static)?/assets/[^/]+-[A-Za-z0-9_-]{8,}(?:\.[^/]+)*$")


class VersionedStaticFiles(StaticFiles):
    """StaticFiles that lets browsers keep version-addressed assets indefinitely.

    Three kinds of URL can never change content for a given address: anything asked
    for with a ?v=<release> query, the vendored bundler chunks whose filenames embed a
    content hash, and Vite's own ``/assets/<name>-<hash>`` output. Caching those forever
    removes a revalidation round trip per file on every page load, which for a Mermaid
    diagram alone is two dozen of them. The HTML that names them always revalidates, so
    an upgraded client still picks up new URLs at once.

    Everything else keeps the default last-modified revalidation.
    """


    IMMUTABLE = "public, max-age=31536000, immutable"

    async def check_config(self) -> None:
        """Tolerate an unbuilt bundle instead of failing the first request.

        StaticFiles calls this lazily and raises RuntimeError when its directory is
        gone, which would turn "frontend not built" into a 500 on every asset
        request even though the mount itself was allowed to exist. A missing
        directory should answer 404 like any other missing file.
        """
        if self.directory is not None and not os.path.isdir(self.directory):
            return
        await super().check_config()

    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        path = scope.get("path", "")
        content_hashed = path.startswith("/vendor/mermaid/chunks/") or _HASHED_ASSET_RE.match(path)
        if "v" in query or content_hashed:
            response.headers["Cache-Control"] = self.IMMUTABLE
        return response


# `frontend/` is a build artifact, so a missing directory must not decide whether
# the API can start: mounted without Starlette's import-time directory check, it
# serves 404s and the page routes below report ui_not_built explicitly.
app.mount("/static", VersionedStaticFiles(directory=static_path, check_dir=False), name="static")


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


UI_NOT_BUILT = "ui_not_built"


def _ui_index_ready() -> bool:
    return _ui_index() is not None


def _ui_not_built_response() -> JSONResponse:
    """Report "no browser workspace" as data, never as a rendered page.

    503 rather than 404: the address is real and starts working once a bundle is
    built. It is not 500 either, which is what the uncaught FileNotFoundError on
    this path used to produce for every non-API URL.
    """
    return JSONResponse(
        status_code=503,
        content={
            "code": UI_NOT_BUILT,
            "message": "The browser workspace has not been built for this installation.",
            "hint": "Build the frontend (npm --prefix frontend run build); the API is serving normally.",
        },
    )


def _story_store_ready() -> bool:
    try:
        # ensure_default=False: an unreadable or moved vault must report as not
        # ready, not silently fabricate a project to probe successfully.
        get_story_store().list_projects(ensure_default=False)
    except Exception:
        logger.warning("Readiness probe failed", exc_info=True)
        return False
    return True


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
    """Retire the previous installation's service worker instead of 404-ing on it.

    This build ships no offline cache, but a machine that ran the old frontend still
    has its worker registered, and a failed update check *keeps* the old script - which
    would serve the deleted SPA's precached bundle forever and pair it with the new
    HTML. Answering with a worker that unregisters itself and drops its caches is what
    actually clears that state; ``no-cache`` so the browser re-checks on every load.
    """
    sw_path = static_path / "sw.js"
    if sw_path.exists():
        async with aiofiles.open(sw_path, 'r', encoding='utf-8') as f:
            content = await f.read()
        # Same token as index.html: it names the cache and the precached app.js URL
        content = content.replace('__APP_VERSION__', version_token)
        return Response(content=content, media_type="application/javascript")
    return Response(
        content=(
            "/* StoryIDE: this build ships no service worker. If a previous installation\n"
            "   registered one, this script clears it so the browser stops serving the\n"
            "   removed frontend out of cache. */\n"
            "self.addEventListener('install', () => self.skipWaiting());\n"
            "self.addEventListener('activate', (event) => {\n"
            "  event.waitUntil((async () => {\n"
            "    for (const key of await caches.keys()) await caches.delete(key);\n"
            "    await self.registration.unregister();\n"
            "  })());\n"
            "});\n"
        ),
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache, no-transform"},
    )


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
    if not login_path.is_file():
        # The login form ships with the bundle; without it there is nothing to
        # render, and answering 200 with an empty page would read as a working
        # sign-in screen.
        return _ui_not_built_response()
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


_story_agent_service: AgentService | None = None
_story_agent_service_root: str = ""


def get_story_agent_service() -> AgentService:
    """Return the clean Agent service for the current vault configuration."""

    global _story_agent_service, _story_agent_service_root
    root = str(Path(config['storage']['notes_dir']).expanduser().resolve())
    if _story_agent_service is None or _story_agent_service_root != root:
        _story_agent_service = AgentService(
            lambda project_id: get_story_store(project_id),
            lambda project_id: get_project_context(project_id).notes_root,
        )
        _story_agent_service_root = root
    return _story_agent_service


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
        "manifest": context["manifest"],
        "budget": context["budget"],
        "model_input": context["model_input"],
        "scene": context["scene"],
        "scope": context["scope"],
        "context_options": context["context_options"],
    }


def get_story_review(project_id: str | None = None) -> ReviewService:
    context = get_project_context(project_id)
    return ReviewService(
        context.story_store,
        notes_root=get_project_notes_dir(project_id, create=True),
    )


def story_http_error(error: StoryStateError) -> HTTPException:
    """Map domain validation failures to a stable client error."""
    if isinstance(error, StoryRevisionError):
        return HTTPException(
            status_code=error.status,
            detail={"code": error.code, "message": str(error)},
        )
    return HTTPException(status_code=400, detail=str(error))


def _reject_caller_revision(data: dict) -> None:
    if "revision_id" in data:
        raise StoryRevisionError(
            "revision_id_is_server_managed", "revision_id is assigned by the server"
        )


def workflow_http_error(error: Exception) -> HTTPException:
    """Map provider/job validation to a stable, non-secret API detail."""
    if isinstance(error, NarrativeError):
        return narrative_http_error(error)
    detail = getattr(error, "code", None) or str(error)
    status_code = getattr(error, "status", None)
    if not isinstance(status_code, int) or status_code < 400:
        status_code = 400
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

        # The recycle bin and the delivery output are engine state of *this* project
        # living outside its notes tree, so deleting the project without them leaves the
        # author's text on disk after they asked for it to be gone.
        engine_state = context.vault_root / ".storyide"
        removable: dict[str, tuple[Path, int]] = {}
        for area in ("trash", "deliveries"):
            area_root = (engine_state / area).resolve()
            target = area_root / project_id
            if target.is_symlink() or target.resolve().parent != area_root:
                raise StoryStateError(f"project {area} path is invalid")
            count = sum(1 for item in target.rglob("*") if item.is_file()) if target.is_dir() else 0
            removable[area] = (target, count)

        deleted = context.story_store.delete_project(project_id)
        if project_root.exists():
            shutil.rmtree(project_root)
        for target, _count in removable.values():
            if target.exists():
                shutil.rmtree(target)
        _scan_cache_invalidate()
        _project_contexts.discard(context.vault_root, project_id)
        return {
            **deleted,
            "project_id": project_id,
            "documents_removed": document_count,
            "storage_removed": True,
            "trash_documents_removed": removable["trash"][1],
            "trash_removed": not removable["trash"][0].exists(),
            "deliveries_removed": removable["deliveries"][1],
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
            context_window_override=data.get("context_window_override"),
            clear_context_window_override=bool(data.get("clear_context_window_override", False)),
            reasoning_effort=data.get("reasoning_effort"),
        )
    except (StoryStateError, ValueError) as exc:
        raise workflow_http_error(exc) from exc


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
            project_id=project_id or _story_project_id,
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


@api_router.get("/story/draft-candidates", tags=["Story Control"])
async def list_story_draft_candidates(
    chapter_id: str | None = None,
    status: str | None = None,
    project_id: str | None = None,
):
    try:
        return {"candidates": get_story_narrative(project_id).list_candidates(chapter_id=chapter_id, status=status)}
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.get("/story/draft-candidates/{candidate_id}", tags=["Story Control"])
async def get_story_draft_candidate(candidate_id: str, project_id: str | None = None):
    try:
        return get_story_narrative(project_id).get_candidate(candidate_id)
    except (NarrativeError, StoryStateError, ValueError, TypeError) as exc:
        raise workflow_http_error(exc) from exc


@api_router.post("/story/draft-candidates/{candidate_id}/apply", tags=["Story Control"])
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


@api_router.post("/story/draft-candidates/{candidate_id}/reject", tags=["Story Control"])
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
        if "content" in data and not data.get("expected_revision_id") and not data.get(
            "expected_updated_at"
        ):
            # A chapter write without a version is how a stale editor silently
            # replaces someone else's text. The Agent tool already requires this;
            # the HTTP entry was the weaker of the two.
            raise HTTPException(
                status_code=400,
                detail={
                    'code': 'revision_precondition_required',
                    'message': 'expected_revision_id is required when writing chapter content',
                },
            )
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
    offset: int = 0,
    project_id: str | None = None,
):
    try:
        store = get_story_store(project_id)
        entities = store.list_entities(kind=kind, query=q, status=status, limit=limit, offset=offset)
        has_more = len(entities) == limit and bool(
            store.list_entities(kind=kind, query=q, status=status, limit=1, offset=offset + len(entities))
        )
        return {
            "entities": entities,
            "options": store.list_entity_options(kind=kind, query=q, status=status, limit=limit, offset=offset),
            "has_more": has_more,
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
            {
                "id": relation_id,
                **definition,
                "aliases": list(RELATION_TYPE_ALIASES_BY_ID.get(relation_id, ())),
            }
            for relation_id, definition in RELATION_TYPES.items()
        ]
    }


@api_router.post("/story/entities", tags=["Story"])
async def create_story_entity(data: dict, project_id: str | None = None):
    try:
        _reject_caller_revision(data)
        store = get_story_store(project_id)
        entity = store.create_entity(
            kind=data.get("kind", ""),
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
        _reject_caller_revision(data)
        store = get_story_store(project_id)
        thread = store.create_thread(
            title=data.get("title", ""),
            summary=data.get("summary", ""),
            status=data.get("status", "open"),
            entity_ids=data.get("entity_ids", []),
            chapter_ids=data.get("chapter_ids", []),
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
async def list_story_catalogs(project_id: str | None = None):
    """K02 §4.1 的导航投影读取面：目录树与成员引用都是投影，不是第二套正典。"""
    try:
        store = get_story_store(project_id)
        return {"catalogs": store.list_catalogs()}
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
async def list_story_catalog_members(catalog_id: str, project_id: str | None = None):
    try:
        return {"members": get_story_store(project_id).list_catalog_members(catalog_id)}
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
async def list_story_positions(project_id: str | None = None):
    """K03 §4.2 的故事位置：显式顺序 + 可选虚构日历标签，序号允许为空。"""
    try:
        return {"positions": get_story_store(project_id).list_positions()}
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
async def list_story_relationship_episodes(relationship_id: str, project_id: str | None = None):
    """一条关系的全部故事阶段：当前投影与历史阶段是两件事，这里只给历史。"""
    try:
        return {"episodes": get_story_store(project_id).list_relationship_episodes(relationship_id)}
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
async def list_story_events(project_id: str | None = None):
    try:
        return {"events": get_story_store(project_id).list_events()}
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
async def list_story_thread_nodes(thread_id: str, project_id: str | None = None):
    try:
        return {"nodes": get_story_store(project_id).list_thread_nodes(thread_id)}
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
    project_id: str | None = None,
):
    try:
        return {
            "cognitions": get_story_store(project_id).list_cognitions(
                knower_entity_id=knower_entity_id, record_type=record_type, record_id=record_id
            )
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
    project_id: str | None = None,
):
    try:
        return {
            "disclosures": get_story_store(project_id).list_disclosures(
                record_type=record_type, record_id=record_id, audience=audience
            )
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
    project_id: str | None = None,
):
    """DEC-007：作者本地界面读得到"这条 `pov-limited` 点名给了谁"。

    这一族是**作者侧的名单**，不是模型输入：模型那一面只问 `#record_scope` 得到的
    `visibility` / `pov_grant_count`（报数不报名），没有读名单成员、也没有写名单的工具。
    """

    try:
        return {
            "grants": get_story_store(project_id).list_visibility_grants(
                record_type=record_type, record_id=record_id
            )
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
        store = get_story_store(project_id)
        status = str(data.get("status", "")).strip()
        proposal = store.get_proposal(proposal_id)
        if status == "accepted" and proposal is not None:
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


def _agent_project_id(project_id: str | None) -> str:
    """Resolve the URL-scoped project; request JSON can never override it."""

    return str(project_id or _story_project_id).strip() or _story_project_id


def _agent_http_error(error: Exception) -> HTTPException:
    if isinstance(error, AgentExpired):
        return HTTPException(status_code=410, detail="agent interaction expired")
    if isinstance(error, AgentMemoryConflict):
        return HTTPException(status_code=409, detail=str(error) or "agent memory state conflict")
    if isinstance(error, AgentContextPreviewConflict):
        return HTTPException(
            status_code=409,
            detail={"code": error.code, "message": str(error)},
        )
    if isinstance(error, AgentConflict):
        return HTTPException(status_code=409, detail=str(error) or "agent state conflict")
    if isinstance(error, KeyError):
        return HTTPException(status_code=404, detail=str(error).strip("'") or "agent resource not found")
    if isinstance(error, ValueError):
        return HTTPException(status_code=400, detail=str(error))
    if isinstance(error, StoryStateError):
        return story_http_error(error)
    return HTTPException(status_code=500, detail="Agent service failed")


def _agent_request_model(model, payload: object, *, error_code: str | None = None):
    """Validate Agent JSON with a stable 400 contract instead of FastAPI's 422.

    `error_code` asks for the machine-readable form (a dict detail with a `code`) that the
    newer artifact routes answer with; the older routes keep the plain string.
    """

    try:
        return model.model_validate(payload if isinstance(payload, dict) else {})
    except ValidationError as exc:
        # Do not echo arbitrary request values into the response.  The field
        # locations and Pydantic error text are implementation details.
        if error_code is None:
            raise HTTPException(status_code=400, detail="invalid Agent request") from exc
        raise HTTPException(
            status_code=400,
            detail={"code": error_code, "message": "the request was not accepted"},
        ) from exc


def _public_agent_memory_payload(value: Mapping[str, Any], memory: AgentMemoryStore) -> dict[str, Any]:
    """Expose memory metadata without leaking the host's absolute filesystem path."""

    result = dict(value)
    vault_root = memory.story_store.vault_root.resolve()
    for key in ("path", "memory_root", "short_term_path"):
        raw = result.get(key)
        if not raw:
            continue
        try:
            result[key] = Path(str(raw)).resolve().relative_to(vault_root).as_posix()
        except (OSError, ValueError):
            result[key] = ""
    return result


@api_router.get("/agent/memory", tags=["Agent"])
async def get_agent_memory(
    project_id: str | None = None,
    query: str = "",
    limit: int = 20,
):
    try:
        resolved_project_id = _agent_project_id(project_id)
        memory = AgentMemoryStore(get_story_store(resolved_project_id))
        bounded_limit = max(1, min(int(limit), 50))
        return {
            "project_id": resolved_project_id,
            "agent": _public_agent_memory_payload(memory.profile(), memory),
            "short_term": _public_agent_memory_payload(memory.read_short_term(), memory),
            "memories": [
                _public_agent_memory_payload(item, memory)
                for item in memory.search(query, limit=bounded_limit)
            ],
            "candidates": [
                _public_agent_memory_payload(item, memory)
                for item in memory.list_long_term(status="candidate", limit=bounded_limit)
            ],
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/memory/short-term", tags=["Agent"])
async def replace_agent_short_term_memory(
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentShortTermMemoryRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        result = memory.replace_short_term(
            request_model.content,
            expected_revision=request_model.expected_revision,
        )
        return {"project_id": memory.project_id, "memory": _public_agent_memory_payload(result, memory)}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/memory/long-term", status_code=201, tags=["Agent"])
async def propose_agent_long_term_memory(
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentLongTermMemoryRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        item = memory.propose_long_term(
            kind=request_model.kind,
            content=request_model.content,
            title=request_model.title,
            summary=request_model.summary,
            confidence=request_model.confidence,
        )
        return {
            "project_id": memory.project_id,
            "agent_id": memory.agent_id,
            "memory": _public_agent_memory_payload(item, memory),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/memory/{memory_id}/activate", tags=["Agent"])
async def activate_agent_long_term_memory(
    memory_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentMemoryRevisionRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        item = memory.activate_long_term(memory_id, expected_revision=request_model.expected_revision)
        return {
            "project_id": memory.project_id,
            "agent_id": memory.agent_id,
            "memory": _public_agent_memory_payload(item, memory),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.delete("/agent/memory/{memory_id}", tags=["Agent"])
async def forget_agent_long_term_memory(
    memory_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentMemoryRevisionRequest, data)
    try:
        memory = AgentMemoryStore(get_story_store(_agent_project_id(project_id)))
        item = memory.delete_long_term(memory_id, expected_revision=request_model.expected_revision)
        return {
            "project_id": memory.project_id,
            "agent_id": memory.agent_id,
            "memory": _public_agent_memory_payload(item, memory),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions", tags=["Agent"])
async def list_agent_sessions(
    project_id: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    search: str | None = None,
    archive: str = "active",
):
    """A page of sessions, newest first. `sessions` keeps its old shape (C-SR-05)."""
    try:
        resolved_project_id = _agent_project_id(project_id)
        page = get_story_agent_service().list_sessions(
            resolved_project_id, limit=limit, cursor=cursor, search=search, archive=archive
        )
        return {"project_id": resolved_project_id, **page}
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.patch("/agent/sessions/{session_id}", tags=["Agent"])
async def update_agent_session(session_id: str, data: dict, project_id: str | None = None):
    """Rename or archive a session under a version precondition.

    Archiving never cancels anything: a session with a live turn is refused with
    `session_running` so the author has to cancel explicitly.
    """
    request_model = _agent_request_model(AgentSessionUpdateRequest, data)
    if request_model.expected_updated_at is None or not request_model.expected_updated_at.strip():
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "expected_updated_at is required"},
        )
    if request_model.title is None and request_model.archived is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "empty_patch", "message": "title or archived is required"},
        )
    try:
        return get_story_agent_service().update_session(
            _agent_project_id(project_id),
            session_id,
            title=request_model.title,
            archived=request_model.archived,
            expected_updated_at=request_model.expected_updated_at,
        )
    except AgentConflict as exc:
        message = str(exc)
        code = "session_running" if "running" in message else "precondition_failed"
        raise HTTPException(status_code=409, detail={"code": code, "message": message}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_patch", "message": str(exc)}) from exc
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/artifacts", tags=["Agent"])
async def list_agent_artifacts(
    session_id: str,
    project_id: str | None = None,
    limit: int = 20,
    cursor: str | None = None,
    kind: str | None = None,
    status: str | None = None,
):
    """Summaries of what the Agent produced for review — no bodies, in the order produced.

    The body is deliberately absent here: a client that wants to show a candidate has to
    ask for that one artifact, so a list of a hundred answers cannot move a hundred texts.
    """
    try:
        resolved_project_id = _agent_project_id(project_id)
        page = get_story_agent_service().list_artifacts(
            resolved_project_id, session_id, limit=limit, cursor=cursor, kind=kind, status=status
        )
        return {
            "project_id": resolved_project_id,
            "session_id": session_id,
            "artifacts": [public_artifact(row) for row in page["artifacts"]],
            "next_cursor": page["next_cursor"],
            "has_more": page["has_more"],
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/artifacts/{artifact_id}", tags=["Agent"])
async def get_agent_artifact(session_id: str, artifact_id: str, project_id: str | None = None):
    try:
        resolved_project_id = _agent_project_id(project_id)
        artifact = get_story_agent_service().get_artifact(resolved_project_id, session_id, artifact_id)
        if artifact is None:
            raise HTTPException(status_code=404, detail="agent artifact not found")
        return public_artifact(artifact, include_content=True)
    except HTTPException:
        raise
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/artifacts/{artifact_id}/apply-preview", tags=["Agent"])
async def preview_agent_artifact_apply(
    session_id: str,
    artifact_id: str,
    project_id: str | None = None,
    artifact_version: int | None = None,
    target_version: str | None = None,
):
    """What an apply would write, computed by the same code that writes it (C-AR-11).

    Read-only by construction: no request id, no body, no state change. The author reviews
    the resulting text in the target, not the artifact's text beside an unrelated file.
    """
    if artifact_version is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "artifact_version is required"},
        )
    try:
        outcome = get_story_agent_service().preview_artifact_apply(
            _agent_project_id(project_id),
            session_id,
            artifact_id,
            artifact_version=artifact_version,
            target_version=target_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    artifact = outcome.pop("artifact", None)
    if artifact is not None:
        outcome["artifact"] = public_artifact(artifact, include_content=False)
    return JSONResponse(status_code=200, content=outcome)


@api_router.patch("/agent/sessions/{session_id}/artifacts/{artifact_id}", tags=["Agent"])
async def revise_agent_artifact(
    session_id: str, artifact_id: str, data: dict, project_id: str | None = None
):
    """Revise a staged artifact under its own version precondition (C-AR-10).

    Editing the text or the target binding is what retires the approval that covered the
    earlier bytes; the version number is how a second editor's change is noticed instead
    of overwritten.
    """
    request_model = _agent_request_model(AgentArtifactReviseRequest, data, error_code="invalid_patch")
    if request_model.expected_artifact_version is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "expected_artifact_version is required"},
        )
    patch = {
        key: value
        for key, value in (
            ("title", request_model.title),
            ("content", request_model.content),
            ("kind", request_model.kind),
            ("target_document_id", request_model.target_document_id),
            ("target_chapter_id", request_model.target_chapter_id),
            ("base_fingerprint", request_model.base_fingerprint),
            ("status", request_model.status),
        )
        if value is not None
    }
    if not patch:
        raise HTTPException(
            status_code=400,
            detail={"code": "empty_patch", "message": "no artifact field to change"},
        )
    try:
        revised = get_story_agent_service().revise_artifact(
            _agent_project_id(project_id),
            session_id,
            artifact_id,
            expected_artifact_version=request_model.expected_artifact_version,
            patch=patch,
        )
    except AgentConflict as exc:
        message = str(exc)
        code = "artifact_not_editable" if "no longer editable" in message else "precondition_failed"
        raise HTTPException(status_code=409, detail={"code": code, "message": message}) from exc
    except ValueError as exc:
        message = str(exc)
        code = "nothing_to_change" if "nothing to change" in message else "invalid_patch"
        raise HTTPException(status_code=400, detail={"code": code, "message": message}) from exc
    except Exception as exc:
        raise _agent_http_error(exc) from exc
    return public_artifact(revised, include_content=True)


@api_router.post("/agent/sessions/{session_id}/artifacts/{artifact_id}/apply", tags=["Agent"])
async def apply_agent_artifact(session_id: str, artifact_id: str, data: dict, project_id: str | None = None):
    """Write a reviewed artifact to its own bound target (C-AR-11).

    The body carries an operation id and the versions the caller has seen — never the
    text. Outcomes are the controlled set: `applied`, `stale`, `stale_version`,
    `awaiting_target`, `incomplete`, `integrity`, `already_applied`, `outcome_unknown`.
    """
    request_model = _agent_request_model(AgentArtifactApplyRequest, data, error_code="invalid_patch")
    if request_model.request_id is None or not request_model.request_id.strip():
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "request_id is required"},
        )
    if request_model.artifact_version is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "precondition_required", "message": "artifact_version is required"},
        )
    try:
        outcome = get_story_agent_service().apply_artifact(
            _agent_project_id(project_id),
            session_id,
            artifact_id,
            artifact_version=request_model.artifact_version,
            request_id=request_model.request_id.strip(),
            target_version=request_model.target_version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    artifact = outcome.get("artifact")
    payload = {
        key: value
        for key, value in outcome.items()
        if key not in {"artifact"}
    }
    if artifact is not None:
        payload["artifact"] = public_artifact(artifact, include_content=False)
    status_code = 200 if outcome["status"] == "applied" else 409
    return JSONResponse(status_code=status_code, content=payload)


@api_router.post("/agent/sessions", tags=["Agent"])
async def create_agent_session(data: dict | None = None, project_id: str | None = None):
    request_model = _agent_request_model(AgentSessionRequest, data or {})
    resolved_project_id = _agent_project_id(project_id)
    try:
        return get_story_agent_service().create_session(
            resolved_project_id,
            chapter_id=request_model.chapter_id,
            context=request_model.context,
            title=request_model.title,
            authorization_mode=request_model.authorization_mode,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.patch("/agent/sessions/{session_id}/authorization", tags=["Agent"])
async def update_agent_authorization(
    session_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentAuthorizationRequest, data)
    try:
        return get_story_agent_service().update_authorization_mode(
            _agent_project_id(project_id),
            session_id,
            request_model.authorization_mode,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}", tags=["Agent"])
async def get_agent_timeline(
    session_id: str,
    project_id: str | None = None,
    after: int = 0,
    limit: int = 200,
):
    try:
        return get_story_agent_service().timeline(
            _agent_project_id(project_id), session_id, after=after, limit=limit
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/messages", tags=["Agent"])
async def send_agent_message(
    session_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentMessageRequest, data)
    context = dict(request_model.context)
    if request_model.workflow:
        # The task the author picked travels with the turn: it shapes the artifact the run
        # produces, and the timeline can still say which task a past turn was.
        context["workflow"] = request_model.workflow
    try:
        submission = await get_story_agent_service().submit_message(
            _agent_project_id(project_id),
            session_id,
            request_id=request_model.request_id,
            content=request_model.content,
            chapter_id=request_model.chapter_id,
            context=context,
        )
        return JSONResponse(
            status_code=202 if submission.created else 200,
            content={"created": submission.created, "session": submission.session, "turn": submission.turn},
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/context-preview", tags=["Agent"])
async def preview_agent_context(session_id: str, data: dict, project_id: str | None = None):
    """Build the Agent's context preview with the same server budget used by its turn."""
    try:
        return get_story_agent_service().preview_context(
            _agent_project_id(project_id),
            session_id,
            context=data.get("context") if isinstance(data.get("context"), dict) else {},
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/events", tags=["Agent"])
async def list_agent_events(
    session_id: str,
    project_id: str | None = None,
    after: int = 0,
    limit: int = 200,
):
    try:
        timeline = get_story_agent_service().timeline(
            _agent_project_id(project_id), session_id, after=after, limit=limit
        )
        return {
            "session_id": session_id,
            "events": timeline["events"],
            "last_sequence": timeline["last_sequence"],
            "has_more": timeline.get("has_more", False),
            "next_cursor": timeline.get("next_cursor", timeline["last_sequence"]),
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/events/stream", tags=["Agent"])
async def stream_agent_events(
    session_id: str,
    request: Request,
    project_id: str | None = None,
    after: int = 0,
):
    resolved_project_id = _agent_project_id(project_id)
    service = get_story_agent_service()
    try:
        service.timeline(resolved_project_id, session_id, after=after)
    except Exception as exc:
        raise _agent_http_error(exc) from exc

    async def iterator():
        async for event in service.events_stream(resolved_project_id, session_id, after=after):
            if await request.is_disconnected():
                break
            payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
            yield f"id: {event['sequence']}\nevent: {event['type']}\ndata: {payload}\n\n"

    return StreamingResponse(
        iterator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/interaction", tags=["Agent"])
async def resolve_agent_interaction(
    session_id: str,
    turn_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentInteractionRequest, data)
    approved = request_model.approved
    if request_model.decision is not None:
        approved = request_model.decision == "approve"
    try:
        return await get_story_agent_service().resolve_interaction(
            _agent_project_id(project_id),
            session_id,
            turn_id,
            approved=approved,
            answer=request_model.answer,
            reason=request_model.reason,
            interaction_id=request_model.interaction_id,
            tool_call_id=request_model.tool_call_id,
            version=request_model.version,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/cancel", tags=["Agent"])
async def cancel_agent_turn(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    try:
        return await get_story_agent_service().cancel(_agent_project_id(project_id), session_id, turn_id)
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/retry", tags=["Agent"])
async def retry_agent_turn(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    try:
        return await get_story_agent_service().retry(
            _agent_project_id(project_id),
            session_id,
            turn_id,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.get("/agent/sessions/{session_id}/turns/{turn_id}/operations", tags=["Agent"])
async def list_agent_operations(
    session_id: str,
    turn_id: str,
    project_id: str | None = None,
):
    try:
        return {
            "operations": get_story_agent_service().list_operations(
                _agent_project_id(project_id), session_id, turn_id
            )
        }
    except Exception as exc:
        raise _agent_http_error(exc) from exc


@api_router.post("/agent/sessions/{session_id}/turns/{turn_id}/operations/{operation_id}/reconcile", tags=["Agent"])
async def reconcile_agent_operation(
    session_id: str,
    turn_id: str,
    operation_id: str,
    data: dict,
    project_id: str | None = None,
):
    request_model = _agent_request_model(AgentOperationReconcileRequest, data)
    try:
        return await get_story_agent_service().reconcile_operation(
            _agent_project_id(project_id),
            session_id,
            turn_id,
            operation_id,
            decision=request_model.decision,
        )
    except Exception as exc:
        raise _agent_http_error(exc) from exc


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
    """Move a note, keeping its document identity and any chapter mapping.

    This used to call `utils.move_note` directly, which renamed the file and
    nothing else: a registered chapter kept pointing at the old path and reported
    `content_available: false` for text that was intact (audit F04). It now goes
    through the same service the documents API uses.
    """
    old_path = data.get('oldPath', '')
    new_path = data.get('newPath', '')

    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Both oldPath and newPath required")

    operation_id = data.get('operation_id') or f"move-{uuid.uuid4().hex}"
    try:
        notes_dir = get_project_notes_dir(project_id)
        service = _document_service(project_id)
        result = service.move(old_path, new_path, operation_id=operation_id)
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    # Update share token path if note was shared
    update_token_path(notes_dir, old_path, new_path)

    # Run plugin hooks
    plugin_manager.dispatch('on_note_save', note_path=new_path, content='')

    return {
        "success": True,
        "oldPath": old_path,
        "newPath": new_path,
        "message": "Note moved successfully",
        "document_id": result.get("document_id"),
        "operation_id": operation_id,
        "moved_chapters": result.get("moved_chapters", 0),
        "replayed": result.get("replayed", False),
    }


@api_router.post("/folders/move", tags=["Folders"])
@limiter.limit("20/minute")
async def move_folder_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Move a folder, rewriting every document path and chapter mapping beneath it."""
    old_path = data.get('oldPath', '')
    new_path = data.get('newPath', '')

    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Both oldPath and newPath required")

    operation_id = data.get('operation_id') or f"move-folder-{uuid.uuid4().hex}"
    try:
        result = _document_service(project_id).move_folder(
            old_path, new_path, operation_id=operation_id
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    return {
        "success": True,
        "oldPath": old_path,
        "newPath": new_path,
        "message": "Folder moved successfully",
        "moved_documents": result.get("moved_documents", 0),
        "moved_chapters": result.get("moved_chapters", 0),
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
    }


@api_router.post("/folders/rename", tags=["Folders"])
@limiter.limit("30/minute")
async def rename_folder_endpoint(request: Request, data: dict, project_id: str | None = None):
    """Rename a folder.

    Same service call as a move: a rename is a move, and the old path was the only
    thing `utils.rename_folder` changed, leaving documents and chapters behind.
    """
    old_path = data.get('oldPath', '')
    new_path = data.get('newPath', '')

    if not old_path or not new_path:
        raise HTTPException(status_code=400, detail="Both oldPath and newPath required")

    operation_id = data.get('operation_id') or f"rename-folder-{uuid.uuid4().hex}"
    try:
        result = _document_service(project_id).move_folder(
            old_path, new_path, operation_id=operation_id
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    return {
        "success": True,
        "oldPath": old_path,
        "newPath": new_path,
        "message": "Folder renamed successfully",
        "moved_documents": result.get("moved_documents", 0),
        "moved_chapters": result.get("moved_chapters", 0),
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
    }


@api_router.delete("/folders/{folder_path:path}", tags=["Folders"])
@limiter.limit("20/minute")
async def delete_folder_endpoint(request: Request, folder_path: str, project_id: str | None = None):
    """Move a folder and everything under it into the project trash.

    A folder that holds anything is refused until the caller confirms, because the
    old route `rmtree`'d the whole subtree in one unguarded click.
    """
    if not folder_path:
        raise HTTPException(status_code=400, detail="Folder path required")

    payload = await _optional_json_body(request)
    operation_id = payload.get("operation_id") or f"trash-folder-{uuid.uuid4().hex}"
    try:
        service = _document_service(project_id)
        result = service.trash(
            folder_path,
            operation_id=operation_id,
            confirm_children=bool(payload.get("confirm_children")),
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    return {
        "success": True,
        "path": folder_path,
        "message": "Folder moved to trash",
        "hard_deleted": False,
        "trash_id": result["trash_id"],
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
        "trashed_documents": result.get("trashed_documents", 0),
        "affected_chapters": result.get("affected_chapters", []),
    }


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
        
        # Save through the document service with an explicit "must not exist"
        # precondition: this is a create, and an Agent that names a path which is
        # already someone's chapter has to be refused rather than handed an
        # unconditional overwrite (§5.1).
        service = _document_service(project_id)
        chapter = _chapter_owning_note_path(str(service.notes_root), note_path, project_id)
        if chapter is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    'code': 'chapter_write_requires_revision',
                    'message': 'this file is a registered chapter; write it through the chapter API',
                    'chapter_id': chapter['id'],
                },
            )
        operation_id = data.get('operation_id') or f"template-{uuid.uuid4().hex}"
        try:
            written = service.save_path(
                note_path,
                transformed_content,
                expected_fingerprint=None,
                if_absent=True,
                operation_id=operation_id,
            )
        except StoryStateError as exc:
            raise _document_write_error(exc) from exc

        return {
            "success": True,
            "path": written["path"],
            "message": "Note created from template successfully",
            "content": final_content,
            "document_id": written.get("document_id"),
            "content_fingerprint": written.get("content_fingerprint"),
            "operation_id": operation_id,
            "replayed": written.get("replayed", False),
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

        # Fingerprint of the bytes on disk, taken *before* any plugin transform:
        # a conditional write is compared against what is actually stored, and a
        # decrypting `on_note_load` hook would otherwise hand out a value that no
        # save could ever match.
        disk_fingerprint = content_fingerprint(content)

        # Run on_note_load hook (can transform content, e.g., decrypt)
        content = plugin_manager.dispatch('on_note_load', note_path=note_path, content=content)

        response = {
            "path": note_path,
            "content": content,
            "content_fingerprint": disk_fingerprint,
            "metadata": create_note_metadata(notes_dir, note_path)
        }
        
        if include_backlinks:
            response["backlinks"] = get_backlinks(notes_dir, note_path)
        
        return response
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load note"))


def _chapter_owning_note_path(notes_dir: str, note_path: str, project_id: str | None) -> dict | None:
    """Return the chapter that owns this file, if any.

    Chapter text is versioned and committed through the chapter API. Letting the
    note routes write the same file would move the bytes while
    `chapters.current_revision_id` and `content_hash` quietly disagreed with them.
    """
    try:
        chapters = get_chapter_adapter(project_id).list()
    except StoryStateError:
        return None
    wanted = normalize_note_path(note_path)
    for chapter in chapters:
        candidate = chapter.get("note_path")
        if candidate and normalize_note_path(candidate) == wanted:
            return chapter
    return None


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
    """Create or update a note, but never overwrite existing bytes blindly.

    The old behaviour here was an unconditional overwrite, which is unsafe once
    the Agent and a human editor can touch the same file (main plan §2). Now:

    * overwriting an existing document requires `expected_fingerprint` — the value
      the writer last read from this endpoint;
    * creating one needs no fingerprint (there is nothing to destroy), and
      `if_absent: true` asserts the target must not already exist;
    * every write carries a stable `operation_id` so a retry cannot apply twice.

    Deviation from main plan §5.1's literal "新建使用明确的『目标不存在』前置条件":
    the not-exists precondition is inferred server-side for a plain create rather
    than declared by the client, because demanding a flag there buys no safety
    while it invalidates every existing caller. `if_absent` remains for clients
    that do want to assert it.
    """
    expected_fingerprint = content.get('expected_fingerprint')
    if_absent = content.get('if_absent') is True
    operation_id = content.get('operation_id')

    if not isinstance(operation_id, str) or not operation_id.strip():
        # A missing id costs idempotency, not safety: the fingerprint check above
        # is what stops a stale writer destroying content. The new
        # /api/documents/{id}/content endpoint requires a real operation_id, and
        # the frontend is expected to use that one.
        operation_id = f"auto-{uuid.uuid4().hex}"

    try:
        notes_dir = get_project_notes_dir(project_id, create=True)
    except StoryStateError as exc:
        raise story_http_error(exc) from exc

    if not expected_fingerprint and not if_absent:
        # Only now is it worth asking whether the target already holds content:
        # a create against an absent path stays allowed.
        if get_note_content(notes_dir, note_path) is not None:
            raise HTTPException(
                status_code=400,
                detail={
                    'code': 'precondition_required',
                    'message': 'expected_fingerprint is required to overwrite an existing document',
                },
            )

    chapter = _chapter_owning_note_path(notes_dir, note_path, project_id)
    if chapter is not None:
        raise HTTPException(
            status_code=409,
            detail={
                'code': 'chapter_write_requires_revision',
                'message': 'this file is a registered chapter; write it through the chapter API',
                'chapter_id': chapter['id'],
            },
        )

    note_content = content.get('content', '')

    # Check if this is a new note (doesn't exist yet)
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

    try:
        result = _document_service(project_id).save_path(
            note_path,
            transformed_content,
            expected_fingerprint=expected_fingerprint,
            if_absent=if_absent,
            operation_id=operation_id,
        )
    except StoryStateError as exc:
        message = str(exc)
        if 'fingerprint conflict' in message:
            raise HTTPException(
                status_code=409,
                detail={'code': 'conflict_fingerprint', 'message': message},
            ) from exc
        if 'already exists' in message:
            raise HTTPException(
                status_code=409,
                detail={'code': 'already_exists', 'message': message},
            ) from exc
        if 'invalid document path' in message:
            raise HTTPException(
                status_code=400,
                detail={'code': 'invalid_path', 'message': message},
            ) from exc
        if 'outcome unknown' in message:
            raise HTTPException(
                status_code=409,
                detail={'code': 'outcome_unknown', 'message': message},
            ) from exc
        raise HTTPException(
            status_code=400,
            detail={'code': 'document_error', 'message': message},
        ) from exc

    response = {
        "success": True,
        "path": note_path,
        "message": "Note created successfully" if is_new_note else "Note saved successfully",
        "content": note_content,  # Return the (potentially modified) content
        "document_id": result["document_id"],
        "content_fingerprint": result["content_fingerprint"],
        "operation_id": result["operation_id"],
        "replayed": result["replayed"],
    }
    if content.get("sync_story_rules", True) is False:
        story_sync = defer_story_rule_document_sync(note_path, project_id)
    else:
        story_sync = sync_saved_story_rule_document(notes_dir, note_path, project_id)
    if story_sync is not None:
        response["story_sync"] = story_sync
    return response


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

        # Commit through the same compare-and-swap every other write uses, with the
        # fingerprint of the text this request actually read (§5.1: no legacy route
        # may keep an unconditional overwrite). Two appends racing therefore leave
        # one *refused* rather than one silently deleted.
        service = _document_service(project_id)
        chapter = _chapter_owning_note_path(str(service.notes_root), note_path, project_id)
        if chapter is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    'code': 'chapter_write_requires_revision',
                    'message': 'this file is a registered chapter; write it through the chapter API',
                    'chapter_id': chapter['id'],
                },
            )
        operation_id = data.get('operation_id') or f"append-{uuid.uuid4().hex}"
        try:
            written = service.save_path(
                note_path,
                transformed_content,
                expected_fingerprint=content_fingerprint(existing_content),
                operation_id=operation_id,
            )
        except StoryStateError as exc:
            raise _document_write_error(exc) from exc

        response = {
            "success": True,
            "path": note_path,
            "message": "Content appended successfully",
            "content_fingerprint": written.get("content_fingerprint"),
            "operation_id": operation_id,
            "replayed": written.get("replayed", False),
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
    """Move a note into the project trash.

    This used to `unlink()` the file outright, so a mis-click — or an Agent calling
    the same route — destroyed text with no way back. Deleting now goes through the
    document service: the identity and the chapter mapping survive, and
    `POST /api/documents/restore` puts the file back.
    """
    payload = await _optional_json_body(request)
    operation_id = payload.get("operation_id") or f"trash-note-{uuid.uuid4().hex}"
    try:
        service = _document_service(project_id)
        result = service.trash(
            note_path,
            operation_id=operation_id,
            confirm_children=bool(payload.get("confirm_children")),
        )
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc

    notes_dir = str(service.notes_root)
    # A trashed note is unreachable for readers, so its public share must go even
    # though the file itself is kept for the author.
    delete_token_for_note(notes_dir, note_path)
    plugin_manager.dispatch('on_note_delete', note_path=note_path)

    return {
        "success": True,
        "path": note_path,
        "message": "Note moved to trash",
        "hard_deleted": False,
        "trash_id": result["trash_id"],
        "operation_id": operation_id,
        "replayed": result.get("replayed", False),
        "affected_chapters": result.get("affected_chapters", []),
        "trashed_documents": result.get("trashed_documents", 0),
    }


# ============================================================================
# Document identity facade (T06)
#
# Reads and an additive scan only. Conditional writes are T07, and deliberately
# do not exist here yet so no caller can mistake this route set for a protected
# save path. New-style error codes are explicit because the legacy notes routes
# disagree with each other (chapter conflicts answer 400, narrative 409).
# ============================================================================

DOCUMENT_CONTENT_LIMIT_BYTES = 2_000_000


def _document_service(project_id: str | None = None) -> DocumentService:
    return DocumentService(
        store=get_story_store(project_id),
        notes_root=get_project_notes_dir(project_id, create=False),
    )


async def _optional_json_body(request: Request) -> dict:
    """Read a DELETE body if the client sent one, and nothing if it did not.

    The legacy delete routes took no body at all, so trashing has to stay callable
    that way; the new fields (`operation_id`, `confirm_children`) are optional.
    """
    raw = await request.body()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _document_error(exc: StoryStateError) -> HTTPException:
    message = str(exc)
    if 'project not found' in message:
        return HTTPException(status_code=404, detail={'code': 'project_not_found', 'message': message})
    if 'invalid document path' in message:
        return HTTPException(status_code=400, detail={'code': 'invalid_path', 'message': message})
    if 'already registered' in message:
        return HTTPException(status_code=409, detail={'code': 'already_registered', 'message': message})
    return HTTPException(status_code=400, detail={'code': 'document_error', 'message': message})


@api_router.get("/documents", tags=["Documents"])
async def list_documents(project_id: str | None = None, limit: int = 500):
    """Registered documents for one project, with their current paths."""
    try:
        service = _document_service(project_id)
        documents = service.list_documents()
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    page = documents[: max(1, min(limit, 2000))]
    return {
        "project_id": service.store.project_id,
        "documents": page,
        "total": len(documents),
        "has_more": len(documents) > len(page),
    }


@api_router.get("/documents/trash", tags=["Documents"])
async def list_document_trash(project_id: str | None = None):
    """What the project has deleted, oldest first, and whether it is still there.

    Declared before `/documents/{document_id}` on purpose: that route's parameter
    also matches the literal segment `trash`, and FastAPI answers with the first
    route that matches.
    """
    try:
        service = _document_service(project_id)
        entries = service.list_trash()
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    return {"project_id": service.store.project_id, "entries": entries, "total": len(entries)}


@api_router.get("/documents/{document_id}", tags=["Documents"])
async def get_document(document_id: str, project_id: str | None = None, include: str = ""):
    """Read one document by stable id; `?include=content` adds the bounded text."""
    try:
        service = _document_service(project_id)
        document = service.get(document_id)
        if document is None:
            raise HTTPException(
                status_code=404,
                detail={'code': 'not_found', 'message': 'document not found'},
            )
        document["content_fingerprint"] = service.current_fingerprint(document_id)
        if "content" in include:
            target = service.notes_root / document["path"]
            if document["content_fingerprint"] is None:
                document["content"] = None
            else:
                raw = target.read_bytes()[:DOCUMENT_CONTENT_LIMIT_BYTES]
                # 与 `document_service` 用同一个读法：`read_text` 把 CRLF/CR 归一成 LF，
                # 而 `content_fingerprint` 算的正是归一后的那串文本。原来这里直接解字节，
                # 于是同一份回包里的正文与它自己的版本戳对不上 —— 前端没法核对"盘上没变"。
                text = raw.decode("utf-8", errors="replace")
                document["content"] = text.replace("\r\n", "\n").replace("\r", "\n")
                document["content_truncated"] = target.stat().st_size > len(raw)
        return {"project_id": service.store.project_id, "document": document}
    except StoryStateError as exc:
        raise _document_error(exc) from exc


@api_router.put("/documents/{document_id}/content", tags=["Documents"])
@limiter.limit("300/minute")
async def save_document_content(
    request: Request,
    document_id: str,
    payload: dict,
    project_id: str | None = None,
):
    """Conditional save by stable id: requires the fingerprint the author last saw.

    A registered chapter is written here too — refusing it used to be the guard, but the
    editor's only write path is this route, so the refusal meant the author could not edit
    their own chapter. The version chain is now kept by the write service itself
    (`DocumentService` looks the chapter up by path and records a `chapter_revisions` row
    inside the same journaled operation), which is the stronger property.
    """
    content = payload.get("content")
    expected_fingerprint = payload.get("expected_fingerprint")
    operation_id = payload.get("operation_id")
    if not isinstance(content, str):
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_content', 'message': 'content must be a string'}
        )
    if not expected_fingerprint or not isinstance(operation_id, str) or not operation_id.strip():
        raise HTTPException(
            status_code=400,
            detail={
                'code': 'precondition_required',
                'message': 'expected_fingerprint and operation_id are required',
            },
        )

    try:
        service = _document_service(project_id)
        document = service.get(document_id)
        if document is None:
            raise HTTPException(
                status_code=404, detail={'code': 'not_found', 'message': 'document not found'}
            )
        # No chapter refusal here: `DocumentService.save` keeps the revision chain for a
        # chapter-bound path and refuses a stale one atomically, which is stronger than
        # sending the author's own editor to a route they cannot use.
        result = service.save(
            document_id, content,
            expected_fingerprint=expected_fingerprint,
            operation_id=operation_id,
        )
        return {"project_id": service.store.project_id, **result}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


def _document_write_error(exc: StoryStateError) -> HTTPException:
    message = str(exc)
    impact = getattr(exc, "impact", None)
    if impact is not None:
        return HTTPException(
            status_code=409,
            detail={'code': 'confirmation_required', 'message': message, 'impact': impact},
        )
    if 'fingerprint conflict' in message:
        return HTTPException(status_code=409, detail={'code': 'conflict_fingerprint', 'message': message})
    if 'revision conflict' in message:
        # The chapter chain moved underneath this write: same 409 shape as a stale
        # fingerprint, so a client treats it as "re-read before trying again".
        return HTTPException(status_code=409, detail={'code': 'conflict_revision', 'message': message})
    if 'outcome unknown' in message:
        return HTTPException(status_code=409, detail={'code': 'outcome_unknown', 'message': message})
    if 'already used by' in message:
        return HTTPException(status_code=400, detail={'code': 'operation_id_reused', 'message': message})
    if 'restore target exists' in message:
        return HTTPException(status_code=409, detail={'code': 'restore_target_exists', 'message': message})
    if 'trash entry not found' in message:
        return HTTPException(status_code=404, detail={'code': 'not_found', 'message': message})
    if 'already exists' in message:
        return HTTPException(status_code=409, detail={'code': 'already_exists', 'message': message})
    if 'not found on disk' in message or 'document not found' in message:
        return HTTPException(status_code=404, detail={'code': 'not_found', 'message': message})
    if 'invalid document path' in message:
        return HTTPException(status_code=400, detail={'code': 'invalid_path', 'message': message})
    if 'too many documents' in message:
        return HTTPException(status_code=413, detail={'code': 'too_many_documents', 'message': message})
    return HTTPException(status_code=400, detail={'code': 'document_error', 'message': message})


@api_router.get("/documents/{document_id}/fingerprint", tags=["Documents"])
async def get_document_fingerprint(document_id: str, project_id: str | None = None):
    """Read-only version check for one document: identity, existence and fingerprint.

    Declared after `/documents/{document_id}` so the plain read keeps matching its
    own shape. Nothing here leaks content: the client compares a hash.
    """
    try:
        service = _document_service(project_id)
        probe = service.version_probe(document_id)
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    if probe is None:
        raise HTTPException(
            status_code=404, detail={'code': 'not_found', 'message': 'document not found'}
        )
    return probe


@api_router.get("/documents/operations/{operation_id}", tags=["Documents"])
async def get_document_operation(operation_id: str, project_id: str | None = None):
    """Reconcile an interrupted write: applied, failed, or genuinely unknown."""
    try:
        service = _document_service(project_id)
        operation = service.operation_status(operation_id)
    except StoryStateError as exc:
        raise _document_error(exc) from exc
    if operation is None:
        raise HTTPException(
            status_code=404, detail={'code': 'not_found', 'message': 'operation not found'}
        )
    return {"project_id": service.store.project_id, "operation": operation}


@api_router.post("/documents/scan", tags=["Documents"])
async def scan_documents(request: Request, project_id: str | None = None):
    """Register markdown files that have no identity yet.

    Additive and idempotent: it never moves, renames or rewrites a file, and a
    second scan registers nothing new.
    """
    try:
        service = _document_service(project_id)
        summary = service.register_existing()
        return {"project_id": service.store.project_id, **summary}
    except StoryStateError as exc:
        raise _document_error(exc) from exc


@api_router.post("/documents/trash", tags=["Documents"])
@limiter.limit("60/minute")
async def trash_document(request: Request, payload: dict, project_id: str | None = None):
    """Soft-delete one document or folder into the project trash.

    A non-empty folder is refused with 409 and its impact in the body, which is the
    answer the confirmation dialog renders; the retry carries `confirm_children`.
    """
    path = payload.get("path")
    operation_id = payload.get("operation_id") or f"trash-{uuid.uuid4().hex}"
    if not isinstance(path, str) or not path.strip():
        raise HTTPException(status_code=400, detail={'code': 'invalid_path', 'message': 'path is required'})
    try:
        service = _document_service(project_id)
        result = service.trash(
            path,
            operation_id=operation_id,
            confirm_children=bool(payload.get("confirm_children")),
        )
        return {"project_id": service.store.project_id, **result}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/documents/restore", tags=["Documents"])
@limiter.limit("60/minute")
async def restore_document(request: Request, payload: dict, project_id: str | None = None):
    """Put a trashed document or folder back where it came from."""
    trash_id = payload.get("trash_id")
    operation_id = payload.get("operation_id")
    if not trash_id or not isinstance(operation_id, str) or not operation_id.strip():
        raise HTTPException(
            status_code=400,
            detail={'code': 'precondition_required', 'message': 'trash_id and operation_id are required'},
        )
    try:
        service = _document_service(project_id)
        result = service.restore(trash_id, operation_id=operation_id)
        return {"project_id": service.store.project_id, **result}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/documents/import", tags=["Documents"])
@limiter.limit("20/minute")
async def import_documents(request: Request, payload: dict, project_id: str | None = None):
    """Import markdown documents in bulk, answering with one result per item.

    Partial failure is normal here (a bad path, a name already taken), so the
    request succeeds and each item reports its own outcome. Nothing overwrites
    existing text unless `conflict` says so, and `overwrite` still needs the
    fingerprint the caller read.
    """
    items = payload.get("items")
    batch_id = payload.get("batch_id") or f"import-{uuid.uuid4().hex}"
    if not isinstance(items, list) or not items:
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_batch', 'message': 'items must be a non-empty list'}
        )
    try:
        service = _document_service(project_id)
        report = service.import_batch(
            items,
            batch_id=batch_id,
            conflict=payload.get("conflict", "error"),
            target_dir=payload.get("target_dir"),
        )
        return {"project_id": service.store.project_id, **report}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


@api_router.post("/documents/export", tags=["Documents"])
@limiter.limit("20/minute")
async def export_documents(request: Request, payload: dict, project_id: str | None = None):
    """Read documents back out as markdown text, one result per requested item."""
    document_ids = payload.get("document_ids") or []
    paths = payload.get("paths") or []
    if not isinstance(document_ids, list) or not isinstance(paths, list):
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_request', 'message': 'document_ids and paths must be lists'}
        )
    if not document_ids and not paths:
        raise HTTPException(
            status_code=400, detail={'code': 'invalid_request', 'message': 'nothing requested'}
        )
    limit = payload.get("total_limit_bytes")
    try:
        service = _document_service(project_id)
        report = service.export_batch(
            document_ids=document_ids,
            paths=paths,
            total_limit_bytes=limit if isinstance(limit, int) and limit > 0 else None,
        )
        return {"project_id": service.store.project_id, **report}
    except StoryStateError as exc:
        raise _document_write_error(exc) from exc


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
        if not download and not _vendored_assets_ready():
            raise _vendor_assets_unavailable()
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
            return Response(
                content=html_content,
                media_type="text/html",
                headers=_attachment_headers(f"{title}.html"),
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

def _share_notes_root(project_id: str | None) -> str:
    """The notes root whose token table answers this link, without writing anything.

    A share token is only valid inside the project that minted it — the URL the app
    hands out carries ``?project_id=`` and ``tests/test_story_api.py`` pins the
    cross-project refusal — so this resolves exactly one scope. Two things it must not
    do: create the implicit default project on the way to answering a public 404 (which
    is what ``get_project_notes_dir`` does), and accept a ``project_id`` that is really a
    relative path, since it is about to be interpolated into one.
    """
    resolved = _story_project_id if project_id is None else project_id
    catalog = get_project_context().story_store
    known = {project["id"] for project in catalog.list_projects(ensure_default=False)}
    if resolved not in known:
        raise StoryStateError(f"project not found: {resolved}")
    return str(get_project_context(resolved).notes_root)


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
        notes_dir = Path(_share_notes_root(project_id))
    except StoryStateError:
        # An unknown or malformed ``project_id`` is the same answer as an unknown token:
        # the link is not ours to explain.
        raise HTTPException(status_code=404, detail="Shared note not found or link expired")
    try:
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
        
        # Served by this instance, so the vendored libraries are reachable — or the
        # page would be a frame around nothing, and the runtime must not reach for a CDN.
        if not _vendored_assets_ready():
            raise _vendor_assets_unavailable()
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
    """Liveness, story-state readiness and UI availability, reported separately.

    Stays 200 whenever the API answers at all: the container HEALTHCHECK only reads
    the status code, so an unbuilt frontend bundle must not surface as a dead
    database. Use /health/ready for a probe that can fail.
    """
    ready = _story_store_ready()
    ui = {"built": True} if _ui_index_ready() else {"built": False, "code": UI_NOT_BUILT}
    return {
        "status": "healthy" if ready else "degraded",
        "app": config['app']['name'],
        "version": config['app']['version'],
        "alive": True,
        "ready": ready,
        "ui": ui,
    }


@app.get("/health/live", tags=["System"])
async def health_live():
    """The process is up and serving; nothing else is implied."""
    return {"alive": True}


@app.get("/health/ready", tags=["System"])
async def health_ready():
    """Story state is reachable; UI build state is reported but not gated here."""
    ready = _story_store_ready()
    payload = {"ready": ready, "ui": {"built": _ui_index_ready()}}
    if not ready:
        return JSONResponse(status_code=503, content=payload)
    return payload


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
    if _ui_index() is None:
        return _ui_not_built_response()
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


async def _start_story_agents() -> None:
    """Wake durable Agent attempts left queued by a previous app process."""
    try:
        projects = get_story_store().list_projects(ensure_default=False)
        await get_story_agent_service().start(project["id"] for project in projects)
    except Exception as exc:
        # Agent state remains in SQLite and can still be discovered by the
        # first timeline request; startup must not make the whole editor fail.
        logger.warning("Agent supervisor recovery skipped: %s", exc)


@asynccontextmanager
async def _runtime_lifespan(_application):
    """Keep the existing FastAPI app as the only runtime lifecycle boundary."""
    ensure_directories(config)
    plugin_manager.dispatch('on_app_startup')
    _sweep_stale_archives()
    _recover_story_jobs()
    await _start_story_agents()
    _warmup_note_index()
    try:
        yield
    finally:
        pass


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
