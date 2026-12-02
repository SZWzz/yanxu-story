"""Authentication policy for one app runtime.

`store` owns SQL; this module owns the decisions: when a login is refused because the
counter is locked, when a session is still alive, and what gets audited. Keeping policy
here means the HTTP layer never re-implements a security rule.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import secrets
from typing import Any, Literal

import bcrypt

from .store import (
    DEFAULT_LOCKOUT_SECONDS,
    DEFAULT_MAX_ATTEMPTS,
    AuthStore,
    now_epoch,
    password_tag,
)

logger = logging.getLogger("uvicorn.error")

LoginStatus = Literal["ok", "incorrect", "locked"]


@dataclass(frozen=True)
class LoginResult:
    """The only three outcomes a password check may report."""

    status: LoginStatus
    sid: str = ""
    retry_after: int = 0


def auth_enabled_in(runtime: Any) -> bool:
    """Whether the local password/API-key gate is configured."""

    return bool((runtime.config.get("authentication") or {}).get("enabled", False))


def auth_required_in(runtime: Any) -> bool:
    """Whether a request must be authenticated at all.

    Identity mode (an account service) adds a second reason: the workspace is remote
    even though there is no local password, so an anonymous request must not reach data.
    """

    from ..remote.identity_service import identity_configured

    return auth_enabled_in(runtime) or identity_configured(runtime)


def session_password_tag(runtime: Any) -> str:
    """The tag a live session must still match.

    In identity mode it derives from the signed-in account: signing out clears the token
    store, which changes the tag and invalidates every local session immediately.
    """

    from ..remote.identity_service import identity_configured, identity_session_tag

    if identity_configured(runtime):
        return identity_session_tag(runtime)
    return current_password_tag(runtime)


def store_for_runtime(runtime: Any) -> AuthStore:
    """Return the vault-owned auth store, creating it on first use."""

    store = getattr(runtime, "auth_store", None)
    if store is None:
        store = AuthStore(runtime.vault_root)
        runtime.auth_store = store
    return store


def _authentication(runtime: Any) -> dict[str, Any]:
    value = runtime.config.get("authentication")
    return value if isinstance(value, dict) else {}


def max_attempts(runtime: Any) -> int:
    try:
        return max(1, int(_authentication(runtime).get("login_max_attempts", DEFAULT_MAX_ATTEMPTS)))
    except (TypeError, ValueError):
        return DEFAULT_MAX_ATTEMPTS


def lockout_seconds(runtime: Any) -> int:
    try:
        return max(1, int(_authentication(runtime).get("login_lockout_seconds", DEFAULT_LOCKOUT_SECONDS)))
    except (TypeError, ValueError):
        return DEFAULT_LOCKOUT_SECONDS


def trusted_proxy_enabled(runtime: Any) -> bool:
    """Whether the gateway in front of this engine is allowed to assert an identity."""

    return bool(_authentication(runtime).get("trusted_proxy", False))


def proxy_secret(runtime: Any) -> str:
    return str(_authentication(runtime).get("proxy_secret") or "")


def current_password_tag(runtime: Any) -> str:
    return password_tag(str(_authentication(runtime).get("password_hash") or ""))


def throttle_keys(ip: str, user_id: str = "") -> list[str]:
    """Counters are per network source and per injected identity.

    The identity dimension matters behind a gateway (all traffic arrives from loopback);
    the IP dimension keeps a direct attacker out when no gateway is in front.
    """

    keys: list[str] = []
    if str(ip or "").strip():
        keys.append(f"ip:{str(ip).strip()}")
    if str(user_id or "").strip():
        keys.append(f"user:{str(user_id).strip()}")
    return keys


def verify_password_for(runtime: Any, password: str) -> bool:
    """Compare against this runtime's bcrypt hash; empty hash never verifies."""

    password_hash = str(_authentication(runtime).get("password_hash") or "")
    if not password_hash or not password:
        return False
    try:
        return bcrypt.checkpw(str(password).encode("utf-8"), password_hash.encode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - a broken hash means "no", never a 500
        logger.error("Password verification error: %s", exc)
        return False


def login_attempt(
    runtime: Any,
    password: str,
    *,
    ip: str = "",
    user_agent: str = "",
    user_id: str = "",
) -> LoginResult:
    """Check a password, update throttle state and audit exactly one outcome."""

    store = store_for_runtime(runtime)
    keys = throttle_keys(ip, user_id)

    allowed, retry_after = store.attempt_allowed(keys)
    if not allowed:
        store.record_audit(
            "login", "locked", ip=ip, user_agent=user_agent, detail=f"retry_after={retry_after}"
        )
        return LoginResult(status="locked", retry_after=retry_after)

    if not verify_password_for(runtime, password):
        store.record_failure(
            keys,
            max_attempts=max_attempts(runtime),
            lockout_seconds=lockout_seconds(runtime),
        )
        store.record_audit("login", "bad_password", ip=ip, user_agent=user_agent)
        return LoginResult(status="incorrect")

    store.clear_failures(keys)
    sid = secrets.token_urlsafe(32)
    store.create_session(
        sid,
        password_tag=current_password_tag(runtime),
        ip=ip,
        user_agent=user_agent,
    )
    store.record_audit("login", "ok", ip=ip, user_agent=user_agent)
    return LoginResult(status="ok", sid=sid)


def session_is_valid(runtime: Any, sid: str) -> bool:
    """True only for a live session whose password tag still matches this runtime."""

    if not sid:
        return False
    return store_for_runtime(runtime).session_valid(
        sid,
        password_tag=session_password_tag(runtime),
    )


def revoke_session(runtime: Any, sid: str, *, ip: str = "", user_agent: str = "") -> bool:
    revoked = store_for_runtime(runtime).revoke_session(sid)
    store_for_runtime(runtime).record_audit(
        "logout", "ok" if revoked else "not_found", ip=ip, user_agent=user_agent
    )
    return revoked


def revoke_all(runtime: Any, *, ip: str = "", user_agent: str = "") -> int:
    count = store_for_runtime(runtime).revoke_all()
    store_for_runtime(runtime).record_audit(
        "logout_all", "ok", ip=ip, user_agent=user_agent, detail=f"revoked={count}"
    )
    return count


def start_identity_session(runtime: Any, *, ip: str = "", user_agent: str = "") -> str:
    """Open a local session after the account service accepted the credentials."""

    sid = secrets.token_urlsafe(32)
    store_for_runtime(runtime).create_session(
        sid,
        password_tag=session_password_tag(runtime),
        ip=ip,
        user_agent=user_agent,
    )
    store_for_runtime(runtime).record_audit("login", "ok", ip=ip, user_agent=user_agent, detail="identity")
    return sid


def audit_identity_failure(
    runtime: Any, code: str, *, ip: str = "", user_agent: str = "", detail: str = ""
) -> None:
    """Record the account service's refusal with a closed-vocabulary outcome.

    A vault-ownership refusal is neither a wrong password nor a lockout: recording it as
    ``bad_password`` would make an operator hunt for a credential problem that does not
    exist.
    """

    if code == "vault_owned_by_another_account":
        outcome = "refused"
    elif code == "locked":
        outcome = "locked"
    else:
        outcome = "bad_password"
    store_for_runtime(runtime).record_audit(
        "login",
        outcome,
        ip=ip,
        user_agent=user_agent,
        detail=(detail or f"identity:{code}")[:64],
    )


def recent_audit(runtime: Any, limit: int = 50) -> list[dict[str, Any]]:
    return store_for_runtime(runtime).recent_audit(limit)


def purge_after_password_rotation(runtime: Any) -> int:
    """Called when the configured password hash changed: kill every existing session."""

    return store_for_runtime(runtime).revoke_all(now=now_epoch())
