"""Account-service routes on the engine: sign-in status and sign-out.

The browser talks only to the local engine (the engine is the BFF for the NAS account
service), so these routes are ordinary same-origin API calls. The login *form* posts to
`/login`; that handler owns the cookie and the redirect.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ...account_settings import AccountSettingsError
from ...auth.service import revoke_all
from ...bootstrap.runtime import current_runtime
from ...remote.identity import IdentityError
from ...remote.identity_service import (
    refresh_account_settings,
    resolve_settings_conflict,
    save_account_settings,
    sign_out,
    status,
    status_for_settings,
)

#: Mounted on the app directly: signing in must work before a session exists.
public_router = APIRouter(prefix="/api")

#: Mounted on the authenticated API router.
api_router = APIRouter()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else ""


@api_router.get("/auth/identity/status", tags=["System"])
async def identity_status():
    """``ok`` / ``offline`` / ``unauthorized`` / ``signed_out`` / ``not_configured``."""

    return await run_in_threadpool(status, current_runtime())


@api_router.post("/auth/identity/logout", tags=["System"])
async def identity_logout(request: Request):
    """Sign out locally and at the account service, then revoke local sessions."""

    runtime = current_runtime()
    confirmed = await run_in_threadpool(sign_out, runtime)
    revoked = await run_in_threadpool(
        revoke_all,
        runtime,
        ip=_client_ip(request),
        user_agent=request.headers.get("user-agent", ""),
    )
    return {"signed_out": True, "remote_revoked": confirmed, "revoked_sessions": revoked}


@api_router.get("/auth/identity/settings", tags=["System"])
async def read_account_settings():
    """The account's non-secret settings and whether they are synced.

    Never returns a key: the document is allow-listed in `backend/account_settings.py`.
    """

    return await run_in_threadpool(status_for_settings, current_runtime())


@api_router.put("/auth/identity/settings", tags=["System"])
async def write_account_settings(request: Request):
    """Save allow-listed settings locally first, then push best-effort.

    A rejected key (anything credential-shaped) is a 422, not a silent drop: the whole
    point is that a key can never reach the account service.
    """

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001 - malformed body is a client error
        raise HTTPException(status_code=422, detail={"code": "invalid_account_setting"}) from exc
    updates = payload.get("settings") if isinstance(payload, dict) else None
    if not isinstance(updates, dict):
        raise HTTPException(status_code=422, detail={"code": "invalid_account_setting"})
    try:
        return await run_in_threadpool(save_account_settings, current_runtime(), updates)
    except AccountSettingsError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_account_setting", "message": str(exc)},
        ) from exc
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail={"code": exc.code}) from exc


@api_router.post("/auth/identity/settings/sync", tags=["System"])
async def sync_account_settings():
    """Re-run the pull/push cycle (used by the "retry" affordance)."""

    return await run_in_threadpool(refresh_account_settings, current_runtime())


@api_router.get("/auth/identity/vault", tags=["System"])
async def read_vault_owner():
    """Which account owns this workspace (read-only).

    Rebinding stays a local CLI operation (plan §4.5): exposing it over HTTP would let a
    single request move one author's writing to another account.
    """

    from ...vault_owner import read_owner_in_vault

    owner = await run_in_threadpool(read_owner_in_vault, current_runtime().vault_root)
    return {"bound": bool(owner.user_id), **owner.public()}


@api_router.post("/auth/identity/settings/resolve", tags=["System"])
async def resolve_account_settings_conflict(request: Request):
    """Settle a synced-settings conflict as a whole (local or remote), never per key."""

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail={"code": "invalid_conflict_choice"}) from exc
    choice = str((payload or {}).get("choice") or "") if isinstance(payload, dict) else ""
    try:
        return await run_in_threadpool(resolve_settings_conflict, current_runtime(), choice)
    except IdentityError as exc:
        status_code = 409 if exc.code in {"invalid_request"} else 401
        raise HTTPException(status_code=status_code, detail={"code": exc.code}) from exc

