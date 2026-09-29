"""Request dependencies shared by StoryIDE HTTP routers."""

from __future__ import annotations

import bcrypt
import logging
import secrets
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from ..bootstrap.runtime import current_runtime

logger = logging.getLogger("uvicorn.error")

bearer_scheme = HTTPBearer(auto_error=False, description="Bearer token authentication")
api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="API key header authentication",
)


def auth_enabled() -> bool:
    return bool(current_runtime().config.get("authentication", {}).get("enabled", False))


def get_api_key() -> str:
    return str(current_runtime().config.get("authentication", {}).get("api_key", "")).strip()


def verify_api_key(provided_key: str) -> bool:
    configured_key = get_api_key()
    if not configured_key or not provided_key:
        return False
    try:
        return secrets.compare_digest(provided_key.encode("utf-8"), configured_key.encode("utf-8"))
    except Exception:
        return False


async def require_auth(
    request: Request,
    bearer_credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_api_key: Optional[str] = Depends(api_key_header),
):
    """Accept an app-scoped API key or an authenticated session when required."""

    if not auth_enabled():
        return
    if bearer_credentials and verify_api_key(bearer_credentials.credentials):
        return
    if x_api_key and verify_api_key(x_api_key):
        return
    if request.session.get("authenticated"):
        return
    raise HTTPException(status_code=401, detail="Not authenticated")


def verify_password(password: str) -> bool:
    password_hash = str(
        current_runtime().config.get("authentication", {}).get("password_hash", "")
    )
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception as exc:
        logger.error("Password verification error: %s", exc)
        return False
