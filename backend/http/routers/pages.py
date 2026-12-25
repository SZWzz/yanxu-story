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

from ...auth.service import (
    audit_identity_failure,
    login_attempt,
    revoke_session,
    session_is_valid,
    start_identity_session,
    trusted_proxy_enabled,
)
from ...remote.identity import IdentityError
from ...remote.identity_service import identity_configured, register as register_identity, sign_in
from ...bootstrap.runtime import current_runtime
from ...http.dependencies import auth_enabled, require_auth
from ...http.rate_limits import rate_limit
from ...themes import get_theme_css
from ..login_page import login_theme_for, render_login_page
from .system import UI_NOT_BUILT

_HASHED_ASSET_RE = re.compile(r"^(?:/static)?/assets/[^/]+-[A-Za-z0-9_-]{8,}(?:\.[^/]+)*$")


def resolve_static_root(repo_root: Path) -> Path:
    """Resolve the production UI build output, never the Vite source tree."""
    return repo_root / "frontend" / "dist"


class VersionedStaticFiles(StaticFiles):
    """Serve content-addressed UI assets with immutable cache headers."""

    IMMUTABLE = "public, max-age=31536000, immutable"
    # 固定路径（logo、theme-boot、manifest、favicon）名字里没有内容哈希，改了地址也不变，
    # 所以不能承诺 immutable；但也不能什么都不给 —— 那样浏览器每次刷新都重新下载
    # 82KB 的 logo（2026-11-23 第三轮审计 P1）。`no-cache` 让浏览器每次发条件请求，
    # Starlette 的 ETag 逻辑负责回 304（几十字节），字节真变了才重下。
    REVALIDATE = "no-cache"

    async def check_config(self) -> None:
        """Tolerate an unbuilt bundle and answer 404 for absent static files."""
        if self.directory is not None and not os.path.isdir(self.directory):
            return
        await super().check_config()

    async def get_response(self, path: str, scope):
        if Path(path).name == ".src-digest.json":
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        return await super().get_response(path, scope)

    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        path = scope.get("path", "")
        content_hashed = path.startswith("/vendor/mermaid/chunks/") or _HASHED_ASSET_RE.match(path)
        if "v" in query or content_hashed:
            response.headers["Cache-Control"] = self.IMMUTABLE
        elif status_code == 200:
            # 只有 200 才谈缓存：304 沿用首次响应的头，404 不该被缓存。
            response.headers["Cache-Control"] = self.REVALIDATE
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


def _client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else ""


def _user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")


def _trusted_user(request: Request) -> str:
    """The identity injected by the gateway, when the trusted proxy is enabled."""

    return str(getattr(request.state, "storyide_user", "") or "")


def _session_authenticated(request: Request) -> bool:
    """A cookie only counts while its server-side session row is alive."""

    if not request.session.get("authenticated"):
        return False
    return session_is_valid(current_runtime(), str(request.session.get("sid") or ""))


def _login_locked_page(mode: str, retry_after: int) -> HTMLResponse:
    """A 429 the author can read, in the same shell as the form they just used."""

    seconds = max(1, int(retry_after))
    runtime = current_runtime()
    body = render_login_page(
        app_name=str(runtime.config["app"]["name"]),
        mode=mode,
        error="locked",
        theme=login_theme_for(runtime),
        version=str(runtime.config["app"]["version"]),
        locked=True,
        retry_after=seconds,
    )
    return HTMLResponse(
        body,
        status_code=429,
        headers={"Retry-After": str(seconds), "Cache-Control": "no-store"},
    )


def _identity_sign_in(runtime, request: Request, *, email: str, password: str):
    try:
        sign_in(runtime, str(email or "").strip(), str(password or ""))
    except IdentityError as exc:
        audit_identity_failure(
            runtime,
            exc.code,
            ip=_client_ip(request),
            user_agent=_user_agent(request),
            detail=str(getattr(exc, "detail", "") or ""),
        )
        if exc.code == "vault_owned_by_another_account":
            # This workspace belongs to another account: not a password problem.
            return RedirectResponse(
                url="/login?error=vault_owned_by_another_account", status_code=303
            )
        if exc.code == "locked":
            return _login_locked_page("login", exc.retry_after or 60)
        if exc.code == "tls_config":
            # The certificate the client was told to trust is unusable: say so instead of
            # reporting the account service as merely unreachable.
            return RedirectResponse(url="/login?error=identity_tls", status_code=303)
        if exc.code == "offline":
            return RedirectResponse(url="/login?error=identity_offline", status_code=303)
        if exc.code == "invalid_credentials":
            return RedirectResponse(url="/login?error=invalid_credentials", status_code=303)
        return RedirectResponse(url="/login?error=identity_error", status_code=303)

    sid = start_identity_session(
        runtime,
        ip=_client_ip(request),
        user_agent=_user_agent(request),
    )
    request.session.clear()
    request.session["authenticated"] = True
    request.session["sid"] = sid
    return RedirectResponse(url="/", status_code=303)


@auth_router.get("/login", response_class=HTMLResponse, include_in_schema=False)
async def login_page(request: Request, error: str = None):
    """Serve the sign-in page for whichever authentication mode this runtime uses."""
    if not auth_enabled():
        return RedirectResponse(url="/", status_code=303)
    if trusted_proxy_enabled(current_runtime()):
        # Identity comes from the gateway; a local form would only mint a session the
        # engine then refuses to honour.
        return RedirectResponse(url="/", status_code=303)
    if _session_authenticated(request):
        return RedirectResponse(url="/", status_code=303)

    runtime = current_runtime()
    identity = identity_configured(runtime)
    register_mode = identity and request.query_params.get("mode") == "register"
    content = render_login_page(
        app_name=str(runtime.config["app"]["name"]),
        mode="register" if register_mode else ("login" if identity else "password"),
        error=str(error or ""),
        theme=login_theme_for(runtime),
        version=str(runtime.config["app"]["version"]),
    )
    return html_page_response(content, request)


@auth_router.post("/login", include_in_schema=False)
@rate_limit("10/minute")
async def login(request: Request, password: str = Form(...), email: str = Form("")):
    """Sign in: through the account service in identity mode, otherwise by password.

    Identity mode delegates the actual credential check to the NAS and opens a local
    session on success. The local password path keeps its lockout semantics: three
    outcomes only — a fresh session, "wrong password", or "locked".
    """

    if not auth_enabled():
        return RedirectResponse(url="/", status_code=303)
    if trusted_proxy_enabled(current_runtime()):
        return JSONResponse(
            status_code=403,
            content={
                "code": "proxy_identity_only",
                "message": "This deployment signs in through the gateway, not the engine.",
            },
            headers={"Cache-Control": "no-store"},
        )
    runtime = current_runtime()
    if identity_configured(runtime):
        return _identity_sign_in(runtime, request, email=email, password=password)
    from starlette.concurrency import run_in_threadpool

    result = await run_in_threadpool(
        login_attempt,
        current_runtime(),
        password,
        ip=_client_ip(request),
        user_agent=_user_agent(request),
        user_id=_trusted_user(request),
    )
    if result.status == "ok":
        request.session.clear()
        request.session["authenticated"] = True
        request.session["sid"] = result.sid
        return RedirectResponse(url="/", status_code=303)
    if result.status == "locked":
        return _login_locked_page("password", result.retry_after)
    return RedirectResponse(url="/login?error=incorrect_password", status_code=303)


@auth_router.post("/register", include_in_schema=False)
@rate_limit("10/minute")
async def register(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    invite_code: str = Form(""),
    display_name: str = Form(""),
):
    """Redeem an invite code at the account service and open a local session."""

    if not auth_enabled():
        return RedirectResponse(url="/", status_code=303)
    if trusted_proxy_enabled(current_runtime()):
        return JSONResponse(
            status_code=403,
            content={
                "code": "proxy_identity_only",
                "message": "This deployment signs in through the gateway, not the engine.",
            },
            headers={"Cache-Control": "no-store"},
        )
    runtime = current_runtime()
    if not identity_configured(runtime):
        return RedirectResponse(url="/login", status_code=303)
    try:
        register_identity(
            runtime,
            str(email or "").strip(),
            str(password or ""),
            str(invite_code or "").strip(),
            str(display_name or "").strip(),
        )
    except IdentityError as exc:
        audit_identity_failure(
            runtime,
            exc.code,
            ip=_client_ip(request),
            user_agent=_user_agent(request),
            detail=str(getattr(exc, "detail", "") or ""),
        )
        if exc.code == "vault_owned_by_another_account":
            return RedirectResponse(
                url="/login?error=vault_owned_by_another_account", status_code=303
            )
        if exc.code == "locked":
            return _login_locked_page("register", exc.retry_after or 60)
        if exc.code in {"invalid_invite", "email_taken", "weak_password"}:
            return RedirectResponse(url=f"/login?error={exc.code}", status_code=303)
        if exc.code == "tls_config":
            return RedirectResponse(url="/login?error=identity_tls", status_code=303)
        if exc.code == "offline":
            return RedirectResponse(url="/login?error=identity_offline", status_code=303)
        return RedirectResponse(url="/login?error=identity_error", status_code=303)

    sid = start_identity_session(
        runtime,
        ip=_client_ip(request),
        user_agent=_user_agent(request),
    )
    request.session.clear()
    request.session["authenticated"] = True
    request.session["sid"] = sid
    return RedirectResponse(url="/", status_code=303)


@auth_router.get("/logout", include_in_schema=False)
async def logout_get_not_allowed():
    """Reject GET so an image or third-party page cannot force logout."""
    return Response(status_code=405, headers={"Allow": "POST"})


@auth_router.post("/logout", include_in_schema=False)
async def logout(request: Request):
    """Revoke this session server-side, then clear the cookie."""

    if auth_enabled():
        sid = str(request.session.get("sid") or "")
        if sid:
            revoke_session(
                current_runtime(),
                sid,
                ip=_client_ip(request),
                user_agent=_user_agent(request),
            )
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@pages_router.get("/{full_path:path}", response_class=HTMLResponse)
@rate_limit("120/minute")
async def catch_all(full_path: str, request: Request):
    """Serve the SPA build for protected non-API browser routes."""
    if full_path.startswith("api/") or full_path.startswith("static/"):
        raise HTTPException(status_code=404, detail="Not found")
    # Machine surfaces are never SPA routes. When authentication closes them (A0-6) the
    # URLs must 404 rather than fall through to the catch-all and answer 200 with HTML.
    if full_path.lstrip("/") in {"api", "openapi.json", "docs", "redoc"}:
        raise HTTPException(status_code=404, detail="Not found")

    static_root = Path(request.app.state.static_root)
    if ui_index(static_root) is None:
        return ui_not_built_response()
    index_path = static_root / "index.html"
    async with aiofiles.open(index_path, "r", encoding="utf-8") as file:
        content = await file.read()
    return html_page_response(render_app_name_html(content), request)
