"""Account-service state for one engine runtime.

This is the glue between three things that must not know about each other: the encrypted
token store (outside the vault), the HTTP client (the only code that talks to the NAS), and
the engine's own session table (`backend/auth`). Policy kept here:

* signing in stores the rotated refresh token and opens a *local* session;
* the local session's password tag is derived from the signed-in user id, so clearing the
  token store invalidates every local session on the next request;
* the access token is refreshed lazily, 60 seconds before it expires, and never persisted
  in clear;
* an unreachable account service is `offline` and changes nothing — writing continues;
  only a 401 from the service clears the store and forces a new sign-in.
"""

from __future__ import annotations

import time
from typing import Any, Mapping

from .identity import IdentityClient, IdentityError, IdentitySession
from .token_store import IdentityTokenStore, IdentityTokens

#: Refresh this early so a request never starts with an already-dead token.
REFRESH_SKEW_SECONDS = 60

def identity_config(runtime: Any) -> dict[str, Any]:
    value = runtime.config.get("identity")
    return value if isinstance(value, dict) else {}


def identity_base_url(runtime: Any) -> str:
    return str(identity_config(runtime).get("url") or "").strip().rstrip("/")


def identity_configured(runtime: Any) -> bool:
    return bool(identity_base_url(runtime))


def identity_ca_bundle(runtime: Any) -> str:
    """The PEM file that signs the account service's certificate, when one is pinned.

    Empty means "system trust store": a CA-issued certificate needs nothing here, while
    a self-signed NAS certificate is trusted by naming its file. Verification stays on.
    """

    return str(identity_config(runtime).get("ca_bundle") or "").strip()


def store_for_runtime(runtime: Any) -> IdentityTokenStore:
    store = getattr(runtime, "identity_token_store", None)
    if store is None:
        store = IdentityTokenStore()
        runtime.identity_token_store = store
    return store


def client_for_runtime(runtime: Any) -> IdentityClient:
    return IdentityClient(identity_base_url(runtime), ca_bundle=identity_ca_bundle(runtime))


def device_name(runtime: Any) -> str:
    return str(identity_config(runtime).get("device_name") or "")


def current_tokens(runtime: Any) -> IdentityTokens | None:
    tokens = store_for_runtime(runtime).load()
    if tokens is None:
        return None
    # Tokens issued by a different account service cannot be used against this one.
    if tokens.base_url and tokens.base_url != identity_base_url(runtime):
        return None
    return tokens


def identity_session_tag(runtime: Any) -> str:
    """The password tag for local sessions in identity mode.

    Signing out clears the store, so this value changes and every local session fails
    its next validation — no separate "revoke" bookkeeping is required for correctness.
    """

    tokens = current_tokens(runtime)
    return f"identity:{tokens.user_id}" if tokens is not None else "identity:signed-out"


def sign_in(runtime: Any, email: str, password: str) -> IdentityTokens:
    """Authenticate at the account service and persist the refresh token."""

    session = client_for_runtime(runtime).login(
        email, password, device_name=device_name(runtime)
    )
    _claim_vault(runtime, session)
    tokens = _tokens_from(runtime, session)
    store_for_runtime(runtime).save(tokens)
    _remember_access(runtime, tokens)
    _clear_status_cache(runtime)
    _sync_settings_quietly(runtime)
    return tokens


def register(
    runtime: Any, email: str, password: str, invite_code: str, display_name: str = ""
) -> IdentityTokens:
    """Redeem an invite code at the account service and sign in as the new author."""

    session = client_for_runtime(runtime).register(
        email,
        password,
        invite_code,
        display_name=display_name,
        device_name=device_name(runtime),
    )
    _claim_vault(runtime, session)
    tokens = _tokens_from(runtime, session)
    store_for_runtime(runtime).save(tokens)
    _remember_access(runtime, tokens)
    _clear_status_cache(runtime)
    _sync_settings_quietly(runtime)
    return tokens


def _sync_settings_quietly(runtime: Any) -> None:
    """Settings are a convenience: they must never turn a good sign-in into a failure."""

    try:
        refresh_account_settings(runtime)
    except Exception:  # noqa: BLE001 - local-first product: keep writing
        _set_settings_state(runtime, "local_only", "settings sync failed")


def _claim_vault(runtime: Any, session: IdentitySession) -> None:
    """Bind this vault to the account, or refuse a different one.

    Runs *before* the token store is written and before any local session exists, so a
    refused account leaves no trace in a vault it does not own.
    """

    from ..vault_owner import VaultOwnerError, claim_or_require

    user = str((session.user or {}).get("user_id") or "").strip()
    if not user:
        return
    try:
        claim_or_require(runtime, user_id=user, account=identity_base_url(runtime))
    except VaultOwnerError as exc:
        raise IdentityError(
            "vault_owned_by_another_account",
            str(exc),
            status=403,
            detail=exc.detail,
        ) from exc


def refresh_account_settings(runtime: Any) -> dict[str, Any]:
    """Pull the account document, push a pending local edit, never raise.

    Sign-in calls this best-effort: a settings outage must not stop an author from
    signing in, and an older account service (404) simply means "local only".
    """

    from ..account_settings import (
        STATE_CONFLICT,
        STATE_LOCAL_ONLY,
        STATE_PENDING,
        STATE_SIGNED_OUT,
        STATE_SYNCED,
        STATE_UNSUPPORTED,
        current_account,
        merge_account_over_machine,
        read_local,
        read_pending,
        sanitize,
        save_conflict,
        write_local,
    )

    account = current_account(runtime)
    if not account:
        _set_settings_state(runtime, STATE_SIGNED_OUT)
        return status_for_settings(runtime)
    try:
        token = access_token(runtime)
    except IdentityError as exc:
        _set_settings_state(
            runtime,
            STATE_SIGNED_OUT if exc.code in {"unauthorized", "not_configured"} else STATE_LOCAL_ONLY,
            str(exc),
        )
        return status_for_settings(runtime)
    client = client_for_runtime(runtime)
    try:
        remote = client.settings(token)
    except IdentityError as exc:
        if exc.code == "not_supported":
            _set_settings_state(runtime, STATE_UNSUPPORTED)
        elif exc.code == "offline":
            _set_settings_state(runtime, STATE_PENDING if read_pending(account) else STATE_LOCAL_ONLY, str(exc))
        elif exc.code == "unauthorized":
            _set_settings_state(runtime, STATE_SIGNED_OUT, str(exc))
        else:
            _set_settings_state(runtime, STATE_LOCAL_ONLY, str(exc))
        return status_for_settings(runtime)

    revision = int(remote.get("revision") or 0)
    server_settings = sanitize(remote.get("settings") or {})
    pending = read_pending(account)
    if pending is None:
        local = read_local(account)
        write_local(
            account,
            revision=revision,
            settings=merge_account_over_machine(server_settings, local["settings"]),
        )
        _set_settings_state(runtime, STATE_SYNCED)
        return status_for_settings(runtime)

    if revision > int(pending["base_revision"]) and server_settings != sanitize(pending["settings"]):
        path = save_conflict(account, "remote", server_settings)
        _set_settings_state(runtime, STATE_CONFLICT, f"another machine changed settings; saved {path.name}")
        return status_for_settings(runtime)
    return _push_pending(runtime, account, client, token, base_revision=revision)


def save_account_settings(runtime: Any, updates: Mapping[str, Any]) -> dict[str, Any]:
    """Local first, then best-effort push. Never blocks the author on the network."""

    from ..account_settings import (
        STATE_PENDING,
        current_account,
        read_local,
        sanitize,
        write_local,
        write_pending,
    )

    account = current_account(runtime)
    if not account:
        raise IdentityError("unauthorized", "settings belong to a signed-in account")
    cleaned = sanitize(updates)
    local = read_local(account)
    merged = {**local["settings"], **cleaned}
    write_local(account, revision=local["revision"], settings=merged)
    write_pending(account, base_revision=local["revision"], settings=merged)
    _set_settings_state(runtime, STATE_PENDING)

    try:
        token = access_token(runtime)
        client = client_for_runtime(runtime)
    except IdentityError as exc:
        _set_settings_state(runtime, STATE_PENDING, str(exc))
        return status_for_settings(runtime)
    try:
        return _push_pending(runtime, account, client, token, base_revision=local["revision"])
    except IdentityError as exc:
        _set_settings_state(runtime, STATE_PENDING, str(exc))
        return status_for_settings(runtime)


def resolve_settings_conflict(runtime: Any, choice: str) -> dict[str, Any]:
    """Settle a conflict as a whole: adopt the account copy, or push the local one.

    Per-key merging is deliberately not offered: half of one machine's model configuration
    plus half of another's is a state nobody can reason about.
    """

    from ..account_settings import (
        STATE_CONFLICT,
        STATE_SYNCED,
        clear_pending,
        current_account,
        for_sync,
        merge_account_over_machine,
        read_local,
        read_pending,
        sanitize,
        write_local,
    )

    account = current_account(runtime)
    if not account:
        raise IdentityError("unauthorized", "settings belong to a signed-in account")
    if choice not in {"local", "remote"}:
        raise IdentityError("invalid_request", "choice must be local or remote")
    token = access_token(runtime)
    client = client_for_runtime(runtime)
    try:
        remote = client.settings(token)
    except IdentityError as exc:
        _set_settings_state(runtime, STATE_CONFLICT, str(exc))
        return status_for_settings(runtime)
    revision = int(remote.get("revision") or 0)
    remote_settings = sanitize(remote.get("settings") or {})
    if choice == "remote":
        write_local(
            account,
            revision=revision,
            settings=merge_account_over_machine(remote_settings, read_local(account)["settings"]),
        )
        clear_pending(account)
        _set_settings_state(runtime, STATE_SYNCED)
        return status_for_settings(runtime)

    pending = read_pending(account) or {
        "base_revision": revision,
        "settings": read_local(account)["settings"],
    }
    try:
        stored = client.put_settings(
            token, base_revision=revision, settings=for_sync(pending["settings"])
        )
    except IdentityError as exc:
        _set_settings_state(runtime, STATE_CONFLICT, str(exc))
        return status_for_settings(runtime)
    write_local(
        account,
        revision=int(stored.get("revision") or revision + 1),
        settings=sanitize(stored.get("settings") or pending["settings"]),
    )
    clear_pending(account)
    _set_settings_state(runtime, STATE_SYNCED)
    return status_for_settings(runtime)


def status_for_settings(runtime: Any) -> dict[str, Any]:
    from ..account_settings import status_for

    return status_for(runtime)


def _push_pending(runtime: Any, account: str, client: IdentityClient, token: str, *, base_revision: int):
    from ..account_settings import (
        STATE_CONFLICT,
        STATE_PENDING,
        STATE_SYNCED,
        STATE_UNSUPPORTED,
        clear_pending,
        for_sync,
        read_pending,
        sanitize,
        save_conflict,
        write_local,
    )

    pending = read_pending(account)
    if pending is None:
        _set_settings_state(runtime, STATE_SYNCED)
        return status_for_settings(runtime)
    try:
        stored = client.put_settings(
            token, base_revision=base_revision, settings=for_sync(pending["settings"])
        )
    except IdentityError as exc:
        if exc.code in {"stale_revision", "conflict"}:
            remote = {}
            try:
                remote = client.settings(token)
            except IdentityError:
                remote = {}
            save_conflict(account, "remote", sanitize(remote.get("settings") or {}))
            _set_settings_state(runtime, STATE_CONFLICT, "the account copy moved on; choose one side")
        elif exc.code == "not_supported":
            _set_settings_state(runtime, STATE_UNSUPPORTED, str(exc))
        else:
            _set_settings_state(runtime, STATE_PENDING, str(exc))
        return status_for_settings(runtime)
    revision = int(stored.get("revision") or base_revision + 1)
    write_local(account, revision=revision, settings=sanitize(stored.get("settings") or pending["settings"]))
    clear_pending(account)
    _set_settings_state(runtime, STATE_SYNCED)
    return status_for_settings(runtime)


def _set_settings_state(runtime: Any, state: str, detail: str = "") -> None:
    runtime.account_settings_state = state
    runtime.account_settings_detail = detail


def sign_out(runtime: Any) -> bool:
    """Best-effort remote revoke, then always clear local state.

    Returns whether the account service confirmed the revoke. A network failure still
    signs the author out locally — a token left behind is worse than a session that dies
    with its 30-day expiry on the server.
    """

    tokens = current_tokens(runtime)
    confirmed = False
    if tokens is not None:
        access = _cached_access(runtime)
        if not access:
            access = _refresh(runtime, tokens).access_token
        try:
            client_for_runtime(runtime).logout(access)
            confirmed = True
        except IdentityError:
            confirmed = False
    store_for_runtime(runtime).clear()
    _forget_access(runtime)
    _clear_status_cache(runtime)
    _forget_account(runtime)
    return confirmed


def access_token(runtime: Any) -> str:
    """Return a live access token, refreshing it if needed.

    Raises `IdentityError` with ``offline`` / ``unauthorized`` / ``not_configured``; the
    caller decides whether that blocks the request (it must not block local editing).
    """

    if not identity_configured(runtime):
        raise IdentityError("not_configured", "identity service is not configured")
    tokens = current_tokens(runtime)
    if tokens is None:
        raise IdentityError("unauthorized", "not signed in")
    cached = _cached_access(runtime)
    if cached and int(time.time()) < tokens.access_expires_at - REFRESH_SKEW_SECONDS:
        return cached
    return _refresh(runtime, tokens).access_token


def status(runtime: Any) -> dict[str, Any]:
    """A browser-safe snapshot: never a token, never a raw account-service body."""

    if not identity_configured(runtime):
        return {"status": "not_configured", "user": None}
    tokens = current_tokens(runtime)
    if tokens is None:
        return {"status": "signed_out", "user": None}

    # No cache: this endpoint is only called when the UI asks "am I still signed in?".
    # Caching an `ok` here would keep showing "online" after the NAS went away.
    result: dict[str, Any]
    try:
        token = access_token(runtime)
        me = client_for_runtime(runtime).me(token)
        result = {
            "status": "ok",
            "user": {
                "user_id": str(me.get("user_id") or tokens.user_id),
                "email": str(me.get("email") or tokens.email),
                "display_name": str(me.get("display_name") or tokens.display_name),
                "status": str(me.get("status") or "active"),
            },
        }
    except IdentityError as exc:
        if exc.code == "unauthorized":
            # The session was revoked or the refresh token replayed: stop pretending.
            store_for_runtime(runtime).clear()
            _forget_access(runtime)
            _forget_account(runtime)
            result = {"status": "unauthorized", "user": None}
        elif exc.code == "offline":
            # Keep the tokens and the local session: works offline, signs back in when
            # the service returns.
            result = {
                "status": "offline",
                "user": {
                    "user_id": tokens.user_id,
                    "email": tokens.email,
                    "display_name": tokens.display_name,
                    "status": "unknown",
                },
            }
        elif exc.code == "tls_config":
            # Same "keep writing" behaviour as offline, but the cause is local trust
            # configuration, so it is reported instead of being hidden as an outage.
            result = {
                "status": "offline",
                "detail": str(exc)[:120],
                "user": {
                    "user_id": tokens.user_id,
                    "email": tokens.email,
                    "display_name": tokens.display_name,
                    "status": "unknown",
                },
            }
        else:
            result = {"status": "unauthorized", "user": None}
    return result


def public_identity_config(runtime: Any) -> dict[str, Any]:
    """What `/api/config` may say without touching the network."""

    if not identity_configured(runtime):
        return {"configured": False, "signedIn": False, "email": "", "displayName": ""}
    tokens = current_tokens(runtime)
    return {
        "configured": True,
        "signedIn": tokens is not None,
        "email": tokens.email if tokens is not None else "",
        "displayName": tokens.display_name if tokens is not None else "",
    }


# ── access-token cache (memory only) ─────────────────────────────────────


def _tokens_from(runtime: Any, session: IdentitySession) -> IdentityTokens:
    user = session.user or {}
    base_url = identity_base_url(runtime)
    # The local secret namespaces (provider keys, web search, MCP) follow the account.
    # This is a directory name, never a token, and it never leaves the machine.
    if str(user.get("user_id") or ""):
        runtime.identity_account_id = str(user["user_id"]).strip()
    previous = current_tokens(runtime)
    return IdentityTokens(
        base_url=base_url,
        user_id=str(user.get("user_id") or (previous.user_id if previous else "")),
        refresh_token=session.refresh_token,
        access_token=session.access_token,
        access_expires_at=int(time.time()) + max(0, session.expires_in),
        email=str(user.get("email") or (previous.email if previous else "")),
        display_name=str(user.get("display_name") or (previous.display_name if previous else "")),
    )


def _refresh(runtime: Any, tokens: IdentityTokens) -> IdentityTokens:
    try:
        session = client_for_runtime(runtime).refresh(tokens.refresh_token)
    except IdentityError as exc:
        if exc.code == "unauthorized":
            store_for_runtime(runtime).clear()
            _forget_access(runtime)
            _clear_status_cache(runtime)
            _forget_account(runtime)
        raise
    refreshed = IdentityTokens(
        base_url=tokens.base_url,
        user_id=tokens.user_id,
        refresh_token=session.refresh_token,
        access_token=session.access_token,
        access_expires_at=int(time.time()) + max(0, session.expires_in),
        email=tokens.email,
        display_name=tokens.display_name,
    )
    store_for_runtime(runtime).save(refreshed)
    _remember_access(runtime, refreshed)
    return refreshed


def _cached_access(runtime: Any) -> str:
    cached = getattr(runtime, "identity_access_cache", None)
    if not cached:
        return ""
    token, expires_at = cached
    if time.time() >= int(expires_at) - REFRESH_SKEW_SECONDS:
        return ""
    return str(token)


def _remember_access(runtime: Any, tokens: IdentityTokens) -> None:
    runtime.identity_access_cache = (tokens.access_token, tokens.access_expires_at)


def _forget_access(runtime: Any) -> None:
    runtime.identity_access_cache = None


def _forget_account(runtime: Any) -> None:
    runtime.identity_account_id = ""


def _clear_status_cache(runtime: Any) -> None:
    """Kept explicit so callers that cleared the old cache do not need a second path."""

    runtime.identity_status_cache = None
