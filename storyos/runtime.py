"""Small internal HTTP runtime used by the Docker and sidecar smoke paths."""

from __future__ import annotations

import json
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading
from typing import Any
from urllib.parse import urlsplit

from . import __version__
from .api.http import api_request
from .jobs.worker import run_once_configured
from .storage.db import ProjectSession
from .versions.export import artifact_file


def _send(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("JSON body must be an object")
    return value


def serve(session: ProjectSession, *, host: str, port: int, token: str, static_dir: Path | None = None, parent_stdin: Any | None = None, enable_worker: bool = True) -> None:
    project_id = session.project_id
    static_root = (static_dir or Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()

    class Handler(BaseHTTPRequestHandler):
        server_version = "StoryOS/0.1"

        def log_message(self, format: str, *args: object) -> None:
            # Keep stdout reserved for the sidecar handshake.
            return

        def _authorized(self) -> bool:
            return self.headers.get("Authorization", "") == f"Bearer {token}"

        def _static(self) -> bool:
            relative = urlsplit(self.path).path.lstrip("/") or "index.html"
            candidate = (static_root / relative).resolve()
            if static_root not in candidate.parents and candidate != static_root:
                _send(self, HTTPStatus.NOT_FOUND, {"error": {"code": "not_found"}})
                return True
            if not candidate.is_file():
                return False
            body = candidate.read_bytes()
            if candidate.name == "index.html":
                marker = b"<meta name=\"storyos-token\" content=\"\" />"
                injection = f'<meta name="storyos-token" content="{escape(token, quote=True)}">'.encode("utf-8")
                body = body.replace(marker, injection)
            content_type = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}.get(candidate.suffix, "application/octet-stream")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)
            return True

        def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
            if self.path == "/health":
                _send(self, HTTPStatus.OK, {"ok": True, "protocol_version": 1})
                return
            if not self.path.startswith("/api/") and self._static():
                return
            if not self._authorized():
                _send(self, HTTPStatus.UNAUTHORIZED, {"error": {"code": "unauthorized"}})
                return
            parsed_path = urlsplit(self.path).path
            if parsed_path.startswith("/api/v1/artifacts/") and not parsed_path.endswith("/meta"):
                artifact_id = parsed_path[len("/api/v1/artifacts/"):]
                item = artifact_file(session, artifact_id)
                if item is None:
                    _send(self, HTTPStatus.NOT_FOUND, {"error": {"code": "not_found", "message": "artifact not found"}})
                    return
                path, kind = item
                body = path.read_bytes()
                content_type = "application/zip" if kind == "backup" else "text/markdown; charset=utf-8"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
                self.end_headers()
                self.wfile.write(body)
                return
            response = api_request(session, "GET", self.path)
            _send(self, response.status, response.json)

        def _mutate(self, method: str) -> None:
            if not self._authorized():
                _send(self, HTTPStatus.UNAUTHORIZED, {"error": {"code": "unauthorized"}})
                return
            try:
                payload = _read_json(self)
            except (ValueError, UnicodeDecodeError) as exc:
                _send(self, HTTPStatus.BAD_REQUEST, {"error": {"code": "invalid_json", "message": str(exc)}})
                return
            response = api_request(session, method, urlsplit(self.path).path, payload)
            _send(self, response.status, response.json)

        def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
            self._mutate("POST")

        def do_PUT(self) -> None:  # noqa: N802 - stdlib handler API
            self._mutate("PUT")

    server = ThreadingHTTPServer((host, port), Handler)
    worker_stop = threading.Event()
    worker_thread: threading.Thread | None = None
    if enable_worker:
        def worker_loop() -> None:
            worker_id = f"runtime-{session.project_id}"
            while not worker_stop.wait(0.25):
                try:
                    run_once_configured(session, worker_id=worker_id)
                except Exception as exc:  # keep the HTTP runtime alive; the job row records typed failures
                    print(f"storyos worker error: {type(exc).__name__}", file=sys.stderr, flush=True)

        worker_thread = threading.Thread(target=worker_loop, name="storyos-job-worker", daemon=True)
        worker_thread.start()
    if parent_stdin is not None:
        def watch_parent() -> None:
            # The desktop host keeps the pipe open for the life of the child.
            # EOF means the host crashed or is closing; stop accepting work and
            # let serve return so the process exits without an orphan.
            try:
                while parent_stdin.readline():
                    continue
            finally:
                worker_stop.set()
                server.shutdown()

        threading.Thread(target=watch_parent, name="storyos-parent-watch", daemon=True).start()
    actual_port = server.server_address[1]
    print(json.dumps({
        "ready": True,
        "port": actual_port,
        "protocol_version": 1,
        "engine_version": __version__,
        "project_id": project_id,
    }, ensure_ascii=False), flush=True)
    try:
        server.serve_forever()
    finally:
        worker_stop.set()
        server.server_close()
        if worker_thread is not None:
            worker_thread.join(timeout=2)
