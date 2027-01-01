"""Archive downloads and standalone note export HTTP routes."""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urlencode

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from starlette.background import BackgroundTask

from ...archive_service import (
    ARCHIVE_TEMP_PREFIX,
    LEGACY_ARCHIVE_TEMP_PREFIX,
    STORED_ARCHIVE_EXTENSIONS,
    create_archive_temp_file,
)
from ...bootstrap.runtime import current_runtime
from ...export import (
    convert_wikilinks_to_html,
    embed_images_as_base64,
    generate_export_html,
    strip_frontmatter,
)
from ...http.errors import safe_error_message
from ...http.offline_assets import (
    VENDORED_EXPORT_ASSETS as _VENDORED_EXPORT_ASSETS,
    vendor_assets_unavailable,
    vendored_assets_ready,
)
from ...http.rate_limits import rate_limit
from ...plugin_host import get_plugin_manager
from ...project_context import notes_dir_for_runtime
from ...themes import get_theme_css
from ...utils import collect_folder_files, get_note_content, resolve_vault_folder

logger = logging.getLogger("uvicorn.error")
api_router = APIRouter()


def get_project_notes_dir(project_id: str | None = None) -> str:
    return notes_dir_for_runtime(current_runtime(), project_id)


def _runtime_demo_mode() -> bool:
    return current_runtime().demo_mode


def _runtime_option(name: str):
    return current_runtime().options.get(name)


def _attachment_headers(filename: str) -> dict[str, str]:
    """Build a safe RFC 6266 attachment name with an ASCII fallback."""

    cleaned = filename.replace('"', "").replace("\r", "").replace("\n", "")
    fallback = cleaned.encode("ascii", "replace").decode("ascii").replace("?", "_") or "export.html"
    return {"Content-Disposition": f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(cleaned, safe='')}"}


# Kept off the /export/ prefix on purpose: /export/{note_path} uses a path
# converter that swallows everything after it, so any sibling route there is only
# reachable by being declared first and can be broken by reordering.
#
# Deliberately sync rather than async. Zipping blocks, so on the event loop it
# would freeze every other request for the duration; as a plain def, FastAPI runs
# it in a worker thread and the app stays responsive while it works.
@api_router.get("/archive", tags=["Export"])
@rate_limit("10/minute")
def download_folder_archive(request: Request, folder: str = "", project_id: str | None = None):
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
    if _runtime_demo_mode():
        raise HTTPException(status_code=403, detail="Archiving is disabled in demo mode")

    notes_dir = get_project_notes_dir(project_id)
    folder_path = (folder or '').strip().strip('/')

    folder_dir = resolve_vault_folder(notes_dir, folder_path)
    if folder_dir is None:
        raise HTTPException(status_code=404, detail="Folder not found")

    files, total_bytes = collect_folder_files(notes_dir, folder_dir)
    if not files:
        raise HTTPException(status_code=404, detail="Folder has no files to archive")

    archive_max_mb = int(_runtime_option('archive_max_folder_mb'))
    if total_bytes > archive_max_mb * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Folder is {total_bytes / (1024 * 1024):.0f} MB, which is over the "
                f"{archive_max_mb} MB limit. Archive a subfolder instead, "
                f"or raise ARCHIVE_MAX_FOLDER_MB."
            ),
        )

    # Built on disk, not in memory: a vault-sized archive has no business in RAM,
    # and a real file lets FileResponse send a Content-Length so browsers can show
    # download progress.
    archive_path = create_archive_temp_file()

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
    label = Path(folder_path).name or current_runtime().config['app']['name']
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
@rate_limit("30/minute")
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
        content = get_plugin_manager().dispatch('on_note_load', note_path=note_path, content=content)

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
        theme_css = get_theme_css(str(request.app.state.themes_dir), theme_name)
        if not theme_css:
            theme_css = get_theme_css(str(request.app.state.themes_dir), "light")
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
        if not download and not vendored_assets_ready(request.app.state.static_root):
            raise vendor_assets_unavailable()
        html_content = generate_export_html(
            title=title,
            content=content_with_links,
            theme_css=theme_css,
            is_dark=is_dark,
            show_print_button=not download,
            local_assets=not download,
            download_url="?" + urlencode({
                **{key: request.query_params[key] for key in ("project_id", "theme") if key in request.query_params},
                "download": "true",
            }),
        )

        # Return as downloadable file or inline (for print preview)
        security_headers = {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "SAMEORIGIN",
        }
        if download:
            return Response(
                content=html_content,
                media_type="text/html",
                headers={**_attachment_headers(f"{title}.html"), **security_headers},
            )
        else:
            # Return inline for browser display (print preview)
            return HTMLResponse(
                content=html_content,
                headers={
                    **security_headers,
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
        raise HTTPException(status_code=500, detail=safe_error_message(e, "Failed to export note"))
