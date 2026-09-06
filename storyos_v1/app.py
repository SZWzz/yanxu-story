"""Optional FastAPI transport for the shared StoryOS API.

The stdlib runtime remains the dependency-light development and sidecar entry
point.  Docker deployments may use this factory with uvicorn; both transports
call the same ``api_request`` functions and therefore share their semantics.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
import secrets
from typing import Any

from .api.http import api_request
from . import __version__
from .storage.db import open_project


def create_app(project_path: Path | str, *, token: str | None = None, static_dir: Path | str | None = None):
    try:
        from fastapi import FastAPI, Request
        from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
    except ImportError as exc:  # pragma: no cover - exercised only in minimal runtimes
        raise RuntimeError("FastAPI is required for the optional web transport") from exc

    session = open_project(Path(project_path))
    auth_token = token or secrets.token_urlsafe(32)
    static_root = (Path(static_dir) if static_dir else Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()
    app = FastAPI(title="StoryOS", version=__version__)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "protocol_version": 1}

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT"])
    async def api_route(path: str, request: Request):
        if request.headers.get("Authorization", "") != f"Bearer {auth_token}":
            return JSONResponse({"error": {"code": "unauthorized", "message": "authorization required", "request_id": "web"}}, status_code=401)
        payload: dict[str, Any] | None = None
        if request.method in {"POST", "PUT"}:
            try:
                value = await request.json()
                if not isinstance(value, dict):
                    raise ValueError("JSON body must be an object")
                payload = value
            except (ValueError, TypeError):
                return JSONResponse({"error": {"code": "invalid_json", "message": "JSON body must be an object", "request_id": "web"}}, status_code=400)
        response = api_request(session, request.method, "/api/" + path, payload)
        return JSONResponse(response.json, status_code=response.status)

    @app.get("/")
    async def index() -> HTMLResponse:
        path = static_root / "index.html"
        if not path.is_file():
            return HTMLResponse("<h1>StoryOS</h1><p>Frontend assets are not built.</p>", status_code=503)
        body = path.read_text(encoding="utf-8").replace('<meta name="storyos-token" content="" />', f'<meta name="storyos-token" content="{escape(auth_token, quote=True)}" />')
        return HTMLResponse(body)

    @app.get("/{asset_path:path}")
    async def static_asset(asset_path: str):
        candidate = (static_root / asset_path).resolve()
        if static_root not in candidate.parents or not candidate.is_file():
            return JSONResponse({"error": {"code": "not_found", "message": "route not found", "request_id": "web"}}, status_code=404)
        return FileResponse(candidate)

    app.state.storyos_token = auth_token
    app.state.storyos_project_id = session.project_id
    return app
