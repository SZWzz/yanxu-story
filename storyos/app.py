"""Optional FastAPI transport for the shared StoryOS API.

The stdlib runtime remains the dependency-light development and sidecar entry
point.  Docker deployments may use this factory with uvicorn; both transports
call the same ``api_request`` functions and therefore share their semantics.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
import secrets
import threading
import time
from typing import Any

from .api.http import api_request
from . import __version__
from .jobs.worker import run_once_configured
from .storage.db import open_project
from .versions.export import artifact_file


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

    worker_stop = threading.Event()
    worker_thread: threading.Thread | None = None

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
        route_path = "/api/" + path
        if request.method == "GET" and route_path.startswith("/api/v1/artifacts/") and not route_path.endswith("/meta"):
            artifact_id = route_path[len("/api/v1/artifacts/"):]
            item = artifact_file(session, artifact_id)
            if item is None:
                return JSONResponse({"error": {"code": "not_found", "message": "artifact not found"}}, status_code=404)
            artifact_path, kind = item
            return FileResponse(artifact_path, media_type="application/zip" if kind == "backup" else "text/markdown", filename=artifact_path.name)
        query = request.url.query
        if query:
            route_path = f"{route_path}?{query}"
        response = api_request(session, request.method, route_path, payload)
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

    @app.on_event("startup")
    async def start_worker() -> None:
        nonlocal worker_thread
        worker_stop.clear()

        def loop() -> None:
            while not worker_stop.wait(0.25):
                try:
                    run_once_configured(session, worker_id=f"fastapi-{session.project_id}")
                except Exception:
                    # Job state contains the durable error; the web transport
                    # must remain available when a provider is unavailable.
                    time.sleep(0.05)

        worker_thread = threading.Thread(target=loop, name="storyos-fastapi-worker", daemon=True)
        worker_thread.start()

    @app.on_event("shutdown")
    async def stop_worker() -> None:
        worker_stop.set()
        if worker_thread is not None:
            worker_thread.join(timeout=2)

    app.state.storyos_token = auth_token
    app.state.storyos_project_id = session.project_id
    return app
