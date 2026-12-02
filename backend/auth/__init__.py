"""Vault-owned authentication state and policy for multi-author deployments.

The package is deliberately independent of the HTTP layer: `store` is SQL, `service` is
policy, and only the routers know about requests and sessions.
"""

from .service import (
    LoginResult,
    auth_enabled_in,
    login_attempt,
    recent_audit,
    revoke_all,
    revoke_session,
    session_is_valid,
)
from .store import AuthStore, password_tag

__all__ = [
    "AuthStore",
    "LoginResult",
    "auth_enabled_in",
    "login_attempt",
    "password_tag",
    "recent_audit",
    "revoke_all",
    "revoke_session",
    "session_is_valid",
]
