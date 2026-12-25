"""Unified ASGI middleware assembly shared by ``backend.main:app`` and ``create_app()``."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.middleware.sessions import SessionMiddleware

from ..auth.csrf import CsrfOriginMiddleware
from ..auth.proxy import TrustedProxyMiddleware
from ..bootstrap.config import resolve_cookie_secure
from .machine_surfaces import MachineSurfaceMiddleware
from .rate_limits import create_limiter
from .request_timing import RequestTimingMiddleware
from ..licensing_gate import LicenseGateMiddleware
from ..bootstrap.runtime import AppRuntime, RuntimeBindingMiddleware


def configure_app_middleware(
    application: FastAPI,
    settings: dict[str, Any],
    *,
    runtime: AppRuntime,
    session_secret: str,
    auth_required_by_config: bool,
) -> list[str]:
    """Attach the exact same middleware stack in LIFO order to any app instance.

    Starlette wraps middleware in reverse registration order (last added runs
    outermost):
      RuntimeBindingMiddleware -> CORSMiddleware -> TrustedProxyMiddleware ->
      MachineSurfaceMiddleware -> CsrfOriginMiddleware -> SessionMiddleware ->
      LicenseGateMiddleware -> RequestTimingMiddleware -> GZipMiddleware -> Router
    """
    allowed_origins = settings.get("server", {}).get(
        "allowed_origins", ["http://127.0.0.1:8000"]
    )
    allow_credentials = "*" not in allowed_origins
    trusted_proxy = bool(settings.get("authentication", {}).get("trusted_proxy", False))
    proxy_secret = str(settings.get("authentication", {}).get("proxy_secret") or "")

    application.add_middleware(GZipMiddleware, minimum_size=1000)
    application.add_middleware(RequestTimingMiddleware)
    application.add_middleware(LicenseGateMiddleware)
    application.add_middleware(
        SessionMiddleware,
        secret_key=session_secret,
        max_age=settings.get("authentication", {}).get("session_max_age", 604800),
        same_site="lax",
        https_only=resolve_cookie_secure(
            settings.get("server", {}), settings.get("authentication", {})
        ),
    )
    application.add_middleware(
        CsrfOriginMiddleware,
        enabled=auth_required_by_config,
        allowed_origins=allowed_origins,
        secret=session_secret,
        trusted_proxy=trusted_proxy,
    )
    application.add_middleware(
        MachineSurfaceMiddleware,
        enabled=auth_required_by_config,
    )
    application.add_middleware(
        TrustedProxyMiddleware,
        enabled=trusted_proxy,
        secret=proxy_secret,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(RuntimeBindingMiddleware, runtime=runtime)

    application.state.session_secret = session_secret
    application.state.limiter = create_limiter(enabled=runtime.rate_limit_enabled)
    application.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    return list(allowed_origins)
