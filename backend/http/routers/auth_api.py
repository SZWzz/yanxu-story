"""Session control and audit readback for the engine's own authentication.

These routes exist so the author (or an operator with the API key) can end every session
after a password leak and see who tried to sign in. They are mounted on the authenticated
API router, so they inherit `require_auth`.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from ...auth.service import recent_audit, revoke_all
from ...bootstrap.runtime import current_runtime
from ...remote.identity import current_identity

api_router = APIRouter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else ""


@api_router.post("/auth/logout-all", tags=["System"])
async def logout_all(request: Request):
    """Revoke every live session, including the caller's."""

    revoked = revoke_all(
        current_runtime(),
        ip=_client_ip(request),
        user_agent=request.headers.get("user-agent", ""),
    )
    return {"revoked": revoked}


@api_router.get("/auth/audit", tags=["System"])
async def read_audit(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
):
    """Return recent authentication events; never a password, token or body."""

    return {"events": recent_audit(current_runtime(), limit)}


@api_router.get("/auth/remote-identity", tags=["System"])
async def remote_identity():
    """Report the account service's view of this deployment, or why it is unavailable.

    "Not configured" is a first-class answer: a local-only install must not look like a
    logged-out account, and an unreachable service must not look like a valid session.
    """

    return current_identity().public()
