"""Trust the gateway, and only the gateway.

`yanxu-server`'s gateway signs every forwarded request with the per-user secret handed to
this engine's supervisor:

    X-Storyide-User: <user_id>
    X-Storyide-Ts:   <unix seconds>
    X-Storyide-Sig:  hex(HMAC-SHA256(secret, f"{user_id}\n{ts}\n{METHOD}\n{path}"))

This middleware verifies exactly that message. It only runs when
``authentication.trusted_proxy`` is on **and** the peer is loopback; a request from the
network is never trusted even with a valid signature, so a leaked secret cannot be used
from outside the host. Health probes stay open because the supervisor calls them directly.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

from .csrf import EXEMPT_PATHS, LOOPBACK_PEERS

#: Replay window. The gateway signs at send time, so a minute covers clock skew and a
#: retried request without leaving an old signature usable for long.
MAX_CLOCK_SKEW_SECONDS = 60

#: Health is probed by the supervisor; the login/logout pages answer for themselves (the
#: handlers refuse to mint a session while the gateway is the identity source).
PROXY_EXEMPT_PATHS = EXEMPT_PATHS | frozenset({"/login", "/logout"})


def signature_for(user_id: str, timestamp: str, method: str, path: str, secret: str) -> str:
    """The one canonical message both sides sign (mirrors the gateway helper)."""

    message = f"{user_id}\n{timestamp}\n{method}\n{path}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _unauthorized(message: str) -> tuple[int, bytes, list[tuple[bytes, bytes]]]:
    body = json.dumps({"code": "proxy_auth_failed", "message": message}).encode("utf-8")
    return (
        401,
        body,
        [
            (b"content-type", b"application/json"),
            (b"cache-control", b"no-store"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
    )


async def _send(send, status: int, body: bytes, headers: list[tuple[bytes, bytes]]) -> None:
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class TrustedProxyMiddleware:
    """Resolve the caller's identity from a signed gateway header or refuse the request."""

    def __init__(
        self,
        app: Any,
        *,
        enabled: bool,
        secret: str,
        clock=time.time,
        max_skew_seconds: int = MAX_CLOCK_SKEW_SECONDS,
    ) -> None:
        self.app = app
        self.enabled = bool(enabled)
        self.secret = str(secret or "")
        self.clock = clock
        self.max_skew_seconds = int(max_skew_seconds)

    async def __call__(self, scope, receive, send) -> None:
        if not self.enabled or scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        if str(scope.get("method", "")).upper() == "OPTIONS":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        if path in PROXY_EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        peer = str(client[0]) if client else ""
        if peer not in LOOPBACK_PEERS:
            status, body, headers = _unauthorized("identity headers are only accepted from loopback")
            await _send(send, status, body, headers)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        user_id = headers.get("x-storyide-user", "").strip()
        timestamp = headers.get("x-storyide-ts", "").strip()
        presented = headers.get("x-storyide-sig", "").strip()
        if not user_id or not timestamp or not presented:
            status, body, response_headers = _unauthorized("missing gateway identity headers")
            await _send(send, status, body, response_headers)
            return
        try:
            issued_at = int(timestamp)
        except ValueError:
            status, body, response_headers = _unauthorized("invalid gateway timestamp")
            await _send(send, status, body, response_headers)
            return
        if abs(int(self.clock()) - issued_at) > self.max_skew_seconds:
            status, body, response_headers = _unauthorized("gateway timestamp outside the replay window")
            await _send(send, status, body, response_headers)
            return

        expected = signature_for(user_id, timestamp, str(scope.get("method", "")).upper(), path, self.secret)
        if not hmac.compare_digest(presented, expected):
            status, body, response_headers = _unauthorized("invalid gateway signature")
            await _send(send, status, body, response_headers)
            return

        scope.setdefault("state", {})["storyide_user"] = user_id
        await self.app(scope, receive, send)
