"""Close the machine-readable surfaces when authentication is on.

`/openapi.json` and the Swagger UI describe every route, parameter and schema this engine
serves; that is a deployment map, not a feature for anonymous visitors. FastAPI can stop
registering them (see `create_app`), but the SPA catch-all would still answer them with
HTML. Answering 404 here keeps the surface closed no matter which route would match.
"""

from __future__ import annotations

from typing import Any

MACHINE_SURFACES = frozenset({"/openapi.json", "/docs", "/redoc", "/api"})


class MachineSurfaceMiddleware:
    """Return 404 for the schema/doc URLs while authentication is enabled."""

    def __init__(self, app: Any, *, enabled: bool) -> None:
        self.app = app
        self.enabled = bool(enabled)

    async def __call__(self, scope, receive, send) -> None:
        if self.enabled and scope.get("type") == "http":
            path = str(scope.get("path", ""))
            if path in MACHINE_SURFACES:
                body = b'{"detail":"Not Found"}'
                await send(
                    {
                        "type": "http.response.start",
                        "status": 404,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"cache-control", b"no-store"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
