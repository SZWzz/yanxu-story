"""Authenticated share management and public share-page routes."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from ...bootstrap.runtime import current_runtime
from ...export import (
    convert_wikilinks_to_html,
    embed_images_as_base64,
    generate_export_html,
    strip_frontmatter,
)
from ...http.errors import safe_error_message
from ...http.offline_assets import vendor_assets_unavailable, vendored_assets_ready
from ...http.rate_limits import rate_limit
from ...project_context import context_for_runtime, existing_context_for_runtime, notes_dir_for_runtime
from ...share import (
    ShareSlugError,
    create_share_token,
    get_all_shared_paths,
    get_note_by_token,
    get_share_info,
    is_slug_available,
    revoke_share_token,
    validate_slug,
)
from ...story_state import StoryStateError
from ...themes import get_theme_css
from ...utils import get_note_content

api_router = APIRouter()
public_router = APIRouter()

def get_project_context(project_id: str | None = None):
    return existing_context_for_runtime(current_runtime(), project_id)


def get_project_notes_dir(project_id: str | None = None) -> str:
    return notes_dir_for_runtime(current_runtime(), project_id)


def _runtime_project_id() -> str:
    return current_runtime().project_id


def _themes_dir(request: Request) -> Path:
    return Path(request.app.state.themes_dir)


def _vendored_assets_ready(request: Request) -> bool:
    return vendored_assets_ready(request.app.state.static_root)


def _vendor_assets_unavailable() -> HTTPException:
    return vendor_assets_unavailable()


def _share_base_url(request: Request) -> str:
    """Origin used when building share links for the API response.

    Prefer SHARE_PUBLIC_ORIGIN when configured so API consumers (and the UI
    before _localizeShareUrl runs) see the public host. Otherwise use the
    request's base URL as before.
    """
    share_public_origin = str(current_runtime().options.get("share_public_origin", ""))
    if share_public_origin:
        return share_public_origin
    return str(request.base_url).rstrip('/')


def _share_url(request: Request, token: str, project_id: str | None) -> str:
    base = f"{_share_base_url(request).rstrip('/')}/share/{token}"
    return f"{base}?project_id={quote_plus(project_id)}" if project_id else base


@api_router.post("/share/{note_path:path}", tags=["Sharing"])
@rate_limit("30/minute")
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

        return {
            "success": True,
            "token": token,
            "url": _share_url(request, token, project_id),
            "path": note_path,
            "theme": theme
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to create share"))


@api_router.get("/share/{note_path:path}", tags=["Sharing"])
@rate_limit("120/minute")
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
            info['url'] = _share_url(request, info['token'], project_id)

        return info
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to get share status"))


@api_router.get("/share-slug", tags=["Sharing"])
@rate_limit("120/minute")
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
@rate_limit("60/minute")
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
@rate_limit("30/minute")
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
    resolved = _runtime_project_id() if project_id is None else project_id
    catalog = get_project_context().story_store
    known = {project["id"] for project in catalog.list_projects(ensure_default=False)}
    if resolved not in known:
        raise StoryStateError(f"project not found: {resolved}")
    return str(get_project_context(resolved).notes_root)


@public_router.get("/share/{token}", response_class=HTMLResponse, tags=["Sharing"])
@rate_limit("60/minute")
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
        # A move/revoke racing this read must not publish a replacement at the same path.
        if content is None or get_note_by_token(str(notes_dir), token) != share_info:
            raise HTTPException(status_code=404, detail="Shared note not found or link expired")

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
        theme_css = get_theme_css(str(_themes_dir(request)), theme)
        if not theme_css:
            theme_css = get_theme_css(str(_themes_dir(request)), "light")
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
        if not _vendored_assets_ready(request):
            raise _vendor_assets_unavailable()
        html_content = generate_export_html(
            title=title,
            content=content_with_links,
            theme_css=theme_css,
            is_dark=is_dark,
            local_assets=True
        )

        return HTMLResponse(
            content=html_content,
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "SAMEORIGIN",
                "Content-Security-Policy": (
                    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                    "font-src 'self' data:; connect-src 'none'; frame-ancestors 'self'"
                ),
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to load shared note"))
