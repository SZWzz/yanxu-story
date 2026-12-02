"""Request dependencies shared by StoryIDE HTTP routers."""

from __future__ import annotations

import logging
import secrets
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from ..auth.service import auth_required_in, session_is_valid, trusted_proxy_enabled, verify_password_for
from ..bootstrap.runtime import current_runtime

logger = logging.getLogger("uvicorn.error")

bearer_scheme = HTTPBearer(auto_error=False, description="Bearer token authentication")
api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="API key header authentication",
)


def auth_enabled() -> bool:
    """True when a request must be authenticated (local password or identity mode)."""

    return auth_required_in(current_runtime())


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
    """Accept an app-scoped API key, a live session, or a verified gateway identity.

    A cookie alone is no longer proof: the session must still exist server-side and must
    have been issued under the current password. That is what makes "log out everywhere"
    and a password rotation take effect on the next request rather than at expiry.
    """

    if not auth_enabled():
        return
    runtime = current_runtime()
    if bearer_credentials and verify_api_key(bearer_credentials.credentials):
        return
    if x_api_key and verify_api_key(x_api_key):
        return
    if trusted_proxy_enabled(runtime):
        # In a gateway deployment the signed header is the only identity source. A cookie
        # from a browser pointed straight at this port must not become a second one.
        user = str(getattr(request.state, "storyide_user", "") or "")
        if user:
            _require_vault_owner(runtime, user)
            return
        raise HTTPException(status_code=401, detail="Not authenticated")
    sid = str(request.session.get("sid") or "")
    if request.session.get("authenticated") and session_is_valid(runtime, sid):
        return
    raise HTTPException(status_code=401, detail="Not authenticated")


def _require_vault_owner(runtime, user: str) -> None:
    """A gateway identity does not bypass the vault's owner (plan §4.3)."""

    from ..vault_owner import VaultOwnerError, require_owner

    try:
        require_owner(runtime, user)
    except VaultOwnerError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "vault_owned_by_another_account", "message": str(exc)},
        ) from exc


def verify_password(password: str) -> bool:
    """Compatibility wrapper; policy and storage live in ``backend.auth``."""

    return verify_password_for(current_runtime(), password)
