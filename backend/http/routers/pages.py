"""Static browser assets, authentication pages and protected SPA routing."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, quote_plus

import aiofiles
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from ...bootstrap.runtime import current_runtime
from ...http.dependencies import auth_enabled, require_auth, verify_password
from ...http.rate_limits import rate_limit
from ...themes import get_theme_css
from .system import UI_NOT_BUILT

_HASHED_ASSET_RE = re.compile(r"^(?:/static)?/assets/[^/]+-[A-Za-z0-9_-]{8,}(?:\.[^/]+)*$")


def resolve_static_root(repo_root: Path) -> Path:
    """Resolve the production UI build output, never the Vite source tree."""
    return repo_root / "frontend" / "dist"


class VersionedStaticFiles(StaticFiles):
    """Serve content-addressed UI assets with immutable cache headers."""

    IMMUTABLE = "public, max-age=31536000, immutable"

    async def check_config(self) -> None:
        """Tolerate an unbuilt bundle and answer 404 for absent static files."""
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


def mount_static_files(application, static_root: str | Path) -> None:
    """Install the static mount at the caller's original route-order position."""
    application.mount(
        "/static",
        VersionedStaticFiles(directory=static_root, check_dir=False),
        name="static",
    )


def ui_index(static_root: str | Path) -> Path | None:
    index = Path(static_root) / "index.html"
    return index if index.is_file() else None


def ui_not_built_response() -> JSONResponse:
    """Explain when the browser bundle is missing while the API still runs."""
    return JSONResponse(
        status_code=503,
        content={
            "code": UI_NOT_BUILT,
            "message": "The browser workspace has not been built for this installation.",
            "hint": "Build the frontend (npm --prefix frontend run build); the API is serving normally.",
        },
    )


def render_app_name_html(content: str) -> str:
    """Substitute app name and version into an HTML document safely."""
    settings = current_runtime().config["app"]
    content = content.replace("__APP_NAME__", html.escape(settings["name"], quote=True))
    return content.replace("__APP_VERSION__", quote_plus(str(settings["version"])))


def render_app_name_json(content: str) -> str:
    """Substitute the configured name inside a JSON string literal."""
    app_name = current_runtime().config["app"]["name"]
    return content.replace("__APP_NAME__", json.dumps(app_name)[1:-1])


def html_page_response(content: str, request: Request) -> Response:
    """Return a revalidating page and an ETag over the rendered bytes."""
    etag = '"' + hashlib.sha256(content.encode("utf-8")).hexdigest()[:16] + '"'
    headers = {"Cache-Control": "no-cache", "ETag": etag}
    if_none_match = request.headers.get("if-none-match", "")
    if etag in [tag.strip().removeprefix("W/") for tag in if_none_match.split(",")]:
        return Response(status_code=304, headers=headers)
    return HTMLResponse(content=content, headers=headers)


def runtime_default_theme() -> str:
    theme = str(current_runtime().options.get("default_theme", "")).strip() or "light"
    themes_root = Path(__file__).resolve().parents[3] / "themes"
    return theme if get_theme_css(str(themes_root), theme) else "light"


pwa_router = APIRouter()
auth_router = APIRouter()
pages_router = APIRouter(dependencies=[Depends(require_auth)])


@pwa_router.get("/manifest.json", include_in_schema=False)
@rate_limit("120/minute")
async def pwa_manifest(request: Request):
    """Serve the configured PWA manifest from the browser build root."""
    manifest_path = Path(request.app.state.static_root) / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="Manifest not found")
    async with aiofiles.open(manifest_path, "r", encoding="utf-8") as file:
        content = await file.read()
    return Response(content=render_app_name_json(content), media_type="application/manifest+json")


@pwa_router.get("/sw.js", include_in_schema=False)
@rate_limit("120/minute")
async def service_worker(request: Request):
    """Serve the worker or retire caches left by an earlier installation."""
    sw_path = Path(request.app.state.static_root) / "sw.js"
    if sw_path.exists():
        async with aiofiles.open(sw_path, "r", encoding="utf-8") as file:
            content = await file.read()
        content = content.replace(
            "__APP_VERSION__",
            quote_plus(str(current_runtime().config["app"]["version"])),
        )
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


@auth_router.get("/login", response_class=HTMLResponse, include_in_schema=False)
async def login_page(request: Request, error: str = None):
    """Serve the login page or clearly report that the UI bundle is missing."""
    if not auth_enabled():
        return RedirectResponse(url="/", status_code=303)
    if request.session.get("authenticated"):
        return RedirectResponse(url="/", status_code=303)

    login_path = Path(request.app.state.static_root) / "login.html"
    if not login_path.is_file():
        return ui_not_built_response()
    async with aiofiles.open(login_path, "r", encoding="utf-8") as file:
        content = await file.read()
    content = render_app_name_html(content)
    content = content.replace("__DEFAULT_THEME__", runtime_default_theme())
    return html_page_response(content, request)


@auth_router.post("/login", include_in_schema=False)
async def login(request: Request, password: str = Form(...)):
    """Authenticate the submitted password using an app-scoped session."""
    if not auth_enabled():
        return RedirectResponse(url="/", status_code=303)
    if verify_password(password):
        request.session.clear()
        request.session["authenticated"] = True
        return RedirectResponse(url="/", status_code=303)
    return RedirectResponse(url="/login?error=incorrect_password", status_code=303)


@auth_router.get("/logout", include_in_schema=False)
async def logout_get_not_allowed():
    """Reject GET so an image or third-party page cannot force logout."""
    return Response(status_code=405, headers={"Allow": "POST"})


@auth_router.post("/logout", include_in_schema=False)
async def logout(request: Request):
    """Clear the current local session."""
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@pages_router.get("/{full_path:path}", response_class=HTMLResponse)
@rate_limit("120/minute")
async def catch_all(full_path: str, request: Request):
    """Serve the SPA build for protected non-API browser routes."""
    if full_path.startswith("api/") or full_path.startswith("static/"):
        raise HTTPException(status_code=404, detail="Not found")

    static_root = Path(request.app.state.static_root)
    if ui_index(static_root) is None:
        return ui_not_built_response()
    index_path = static_root / "index.html"
    async with aiofiles.open(index_path, "r", encoding="utf-8") as file:
        content = await file.read()
    return html_page_response(render_app_name_html(content), request)
