"""Reject cross-site state changes while keeping API-key clients working.

Cookies are sent by the browser, not by the page, so an unsafe request that carries a
session cookie but no trustworthy origin signal is indistinguishable from a forged one.
The rule implemented here is:

* ``Origin`` present → it must be one of ``server.allowed_origins``.
* no ``Origin`` but ``Referer`` → the referer's origin must be allowed.
* neither → a browser-shaped request (it carries a session cookie) must prove itself with
  ``Sec-Fetch-Site: same-origin`` or the ``X-Storyide-CSRF`` token published by
  ``/api/config``. A non-browser client (API key, no cookie) is not subject to this rule.

The middleware only reads headers, so it can sit outside ``SessionMiddleware`` and reject
before any route, body parse or database work happens.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, Iterable
from urllib.parse import urlsplit

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

#: Paths that must answer even when a deployment is locked down, because a supervisor or
#: load balancer probes them directly and never sends a browser-shaped request.
EXEMPT_PATHS = frozenset({"/health", "/health/live", "/health/ready"})

CSRF_HEADER = "x-storyide-csrf"
SAFE_FETCH_SITES = frozenset({"same-origin", "none"})

#: Only a local reverse proxy may assert an identity, so only it may widen the origin.
LOOPBACK_PEERS = frozenset({"127.0.0.1", "::1", "localhost"})


def normalize_origin(value: str) -> str:
    """Return ``scheme://host[:port]`` with a trailing slash removed."""

    text = str(value or "").strip()
    if not text:
        return ""
    parts = urlsplit(text)
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}".lower()


def csrf_token_for_cookie(secret: str, session_cookie: str) -> str:
    """A token bound to the signed session cookie, so it is useless without it."""

    if not secret or not session_cookie:
        return ""
    return hmac.new(secret.encode("utf-8"), session_cookie.encode("utf-8"), hashlib.sha256).hexdigest()


def session_cookie_value(cookie_header: str, name: str = "session") -> str:
    for part in str(cookie_header or "").split(";"):
        key, _, value = part.strip().partition("=")
        if key.strip() == name:
            return value.strip()
    return ""


def _reject(message: str) -> tuple[int, bytes, list[tuple[bytes, bytes]]]:
    body = json.dumps({"code": "csrf_origin_rejected", "message": message}).encode("utf-8")
    return (
        403,
        body,
        [
            (b"content-type", b"application/json"),
            (b"cache-control", b"no-store"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
    )


class CsrfOriginMiddleware:
    """ASGI middleware; disabled entirely when authentication is off."""

    def __init__(
        self,
        app: Any,
        *,
        enabled: bool,
        allowed_origins: Iterable[str],
        secret: str,
        cookie_name: str = "session",
        trusted_proxy: bool = False,
    ) -> None:
        self.app = app
        self.enabled = bool(enabled)
        self.allowed_origins = {
            origin for origin in (normalize_origin(item) for item in allowed_origins or []) if origin
        }
        self.secret = str(secret or "")
        self.cookie_name = cookie_name
        self.trusted_proxy = bool(trusted_proxy)

    async def __call__(self, scope, receive, send) -> None:
        if not self.enabled or scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        method = str(scope.get("method", "")).upper()
        path = str(scope.get("path", ""))
        if method not in UNSAFE_METHODS or path in EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope.get("headers", [])}
        raw_origin = headers.get("origin")
        raw_referer = headers.get("referer")
        accepted = self._accepted_origins(scope, headers)

        if raw_origin is not None:
            origin = normalize_origin(raw_origin)
            if not origin or origin not in accepted:
                status, body, response_headers = _reject("request origin is not allowed")
                await _send(send, status, body, response_headers)
                return
        elif raw_referer is not None:
            referer = normalize_origin(raw_referer)
            if not referer or referer not in accepted:
                status, body, response_headers = _reject("request referer is not allowed")
                await _send(send, status, body, response_headers)
                return
        else:
            cookie_value = session_cookie_value(headers.get("cookie", ""), self.cookie_name)
            has_api_key_header = bool(headers.get("authorization") or headers.get("x-api-key"))
            if cookie_value or (self.trusted_proxy and not has_api_key_header):
                fetch_site = headers.get("sec-fetch-site", "").strip().lower()
                presented = headers.get(CSRF_HEADER, "").strip()
                expected = csrf_token_for_cookie(self.secret, cookie_value) if cookie_value else ""
                if fetch_site not in SAFE_FETCH_SITES and not (
                    expected and presented and hmac.compare_digest(presented, expected)
                ):
                    status, body, response_headers = _reject("missing origin signal for a cookie request")
                    await _send(send, status, body, response_headers)
                    return

        await self.app(scope, receive, send)


    def _accepted_origins(self, scope, headers: dict[str, str]) -> set[str]:
        """Configured origins plus, behind the trusted gateway, its public origin.

        Browsers send the *public* Origin (`https://story.example.com`) while the engine
        itself only knows `127.0.0.1:<port>`. The gateway strips any client-supplied
        `X-Forwarded-*` and rewrites them, so on a loopback peer these two headers are
        the gateway's own statement of the origin the page is actually served from.
        """

        origins = set(self.allowed_origins)
        if not self.trusted_proxy:
            return origins
        client = scope.get("client")
        peer = str(client[0]) if client else ""
        if peer not in LOOPBACK_PEERS:
            return origins
        proto = headers.get("x-forwarded-proto", "").strip().lower()
        host = headers.get("x-forwarded-host", "").strip()
        if proto in {"http", "https"} and host:
            forwarded = normalize_origin(f"{proto}://{host}")
            if forwarded:
                origins.add(forwarded)
        return origins


async def _send(send, status: int, body: bytes, headers: list[tuple[bytes, bytes]]) -> None:
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
