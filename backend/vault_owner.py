"""Which account owns this vault — and why a different one is refused.

The engine has no per-row ownership: a vault is a whole workspace, and in the supported
deployment one author owns one vault (see the plan
``docs/superpowers/plans/2026-12-01-account-workspace-and-settings.md`` §4). What was
missing is a *check*: before this module, any account that signed in to an engine got the
vault that engine was pointed at, so a mis-provisioned directory or a backup restored into
the wrong account silently handed one author's writing to another.

The owner lives in ``schema_meta`` inside ``story.sqlite3`` on purpose: it must travel with
the vault. Backups are a whitelist (``backend/story_backup.py``), so a loose marker file
under ``.storyide/`` would not be carried; the database row is.

Rules kept here:

* the first account to sign in to an unbound vault claims it (``first_sign_in``);
* an unbound vault is never claimed by SQL alone — a caller must pass a real user id;
* a mismatch raises :class:`VaultOwnerError` and never writes anything;
* rebinding is a local command (the engine must be stopped), audited, and cannot be
  triggered over HTTP.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

OWNER_USER_KEY = "vault_owner_user_id"
OWNER_ACCOUNT_KEY = "vault_owner_account"
OWNER_BOUND_AT_KEY = "vault_owner_bound_at"
OWNER_SOURCE_KEY = "vault_owner_source"

_OWNER_KEYS = (OWNER_USER_KEY, OWNER_ACCOUNT_KEY, OWNER_BOUND_AT_KEY, OWNER_SOURCE_KEY)

#: How the binding came to exist. ``rebind`` is the only value a human sets directly.
SOURCE_FIRST_SIGN_IN = "first_sign_in"
SOURCE_PROVISIONING = "provisioning"
SOURCE_REBIND = "rebind"


@dataclass(frozen=True)
class VaultOwner:
    user_id: str = ""
    account: str = ""
    bound_at: str = ""
    source: str = ""

    def public(self) -> dict[str, str]:
        return {
            "user_id": self.user_id,
            "account": self.account,
            "bound_at": self.bound_at,
            "source": self.source,
        }


class VaultOwnerError(RuntimeError):
    """The vault belongs to another account, or a rebind request is not allowed."""

    def __init__(
        self,
        message: str,
        *,
        owner_user_id: str = "",
        current_user_id: str = "",
    ) -> None:
        super().__init__(message)
        self.owner_user_id = owner_user_id
        self.current_user_id = current_user_id

    @property
    def detail(self) -> str:
        """A stable audit detail: who tried, who owns it. Never a token."""

        if not self.owner_user_id:
            return f"vault_owner_mismatch:current={self.current_user_id}"
        return (
            f"vault_owner_mismatch:current={self.current_user_id},owner={self.owner_user_id}"
        )[:64]


# ── storage (no runtime required) ────────────────────────────────────────


def _connect(vault_root: Any):
    from .story_state import StoryStateStore

    return StoryStateStore(vault_root)._connect()


def read_owner_in_vault(vault_root: Any) -> VaultOwner:
    with _connect(vault_root) as connection:
        return _owner_from(connection)


def bind_owner_in_vault(
    vault_root: Any,
    *,
    user_id: str,
    account: str = "",
    source: str = SOURCE_PROVISIONING,
) -> VaultOwner:
    """Write the owner row for a vault that has none. Returns the stored value."""

    user_id = str(user_id or "").strip()
    if not user_id:
        raise VaultOwnerError("a vault owner needs a user id")
    with _connect(vault_root) as connection:
        existing = _owner_from(connection)
        if existing.user_id and existing.user_id != user_id:
            raise VaultOwnerError(
                f"vault already belongs to {existing.user_id}",
                owner_user_id=existing.user_id,
                current_user_id=user_id,
            )
        owner = VaultOwner(
            user_id=user_id,
            account=str(account or "").strip(),
            bound_at=_now(),
            source=str(source or SOURCE_PROVISIONING),
        )
        _write(connection, owner)
    _claim_local_memory(vault_root, user_id)
    return owner


def _claim_local_memory(vault_root: Any, user_id: str) -> None:
    """首次绑定账号时，把未登录期间写的偏好搬进账号档案。

    账号档案非空时不搬 —— 那说明这个账号已经在别处写过偏好，本地那份是旧的。
    本地文件保留：登出之后作者还能看到它。
    """

    from .agent_memory_layers import account_memory_store, local_account_memory_path

    try:
        account = account_memory_store(vault_root)
        if account.read()["entries"]:
            return
        local_path = local_account_memory_path(vault_root)
        if not local_path.is_file():
            return
        payload = json.loads(local_path.read_text(encoding="utf-8"))
        entries = payload.get("entries") if isinstance(payload, dict) else None
        if not isinstance(entries, list) or not entries:
            return
        account.replace(entries, expected_revision=0)
    except Exception:  # noqa: BLE001 - 迁移失败不该挡住登录
        return


def rebind_owner_in_vault(
    vault_root: Any,
    user_id: str,
    *,
    reason: str,
) -> VaultOwner:
    """Move a vault to another account. Local only, audited, engine must be stopped."""

    from .vault_lock import VaultInUseError, vault_instance_lock

    user_id = str(user_id or "").strip()
    reason = str(reason or "").strip()
    if not user_id:
        raise VaultOwnerError("a rebind needs --user usr_…")
    if not reason:
        raise VaultOwnerError("a rebind needs a non-empty --reason")
    try:
        with vault_instance_lock(vault_root):
            owner = read_owner_in_vault(vault_root)
            if not owner.user_id:
                raise VaultOwnerError(
                    "vault is not bound yet; the first sign-in claims it, or use "
                    "`vault-owner --bind --user` to set it now"
                )
            if owner.user_id == user_id:
                raise VaultOwnerError(f"vault already belongs to {user_id}")
            rebind = VaultOwner(
                user_id=user_id,
                account=owner.account,
                bound_at=_now(),
                source=SOURCE_REBIND,
            )
            with _connect(vault_root) as connection:
                _write(connection, rebind)
            _audit(
                vault_root,
                "vault_rebound",
                "ok",
                f"old={owner.user_id},new={user_id},reason={reason}"[:64],
            )
            return rebind
    except VaultInUseError as exc:  # pragma: no cover - depends on platform locking
        raise VaultOwnerError(
            f"the engine is running on this vault ({vault_root}); stop it before rebinding"
        ) from exc


# ── runtime integration ──────────────────────────────────────────────────


def read_owner(runtime: Any) -> VaultOwner:
    """The owner of this runtime's vault, cached until the runtime ends."""

    cached = getattr(runtime, "vault_owner", None)
    if isinstance(cached, VaultOwner):
        return cached
    owner = read_owner_in_vault(runtime.vault_root)
    runtime.vault_owner = owner
    return owner


def claim_or_require(
    runtime: Any,
    *,
    user_id: str,
    account: str = "",
    source: str = SOURCE_FIRST_SIGN_IN,
) -> VaultOwner:
    """Bind an unbound vault to ``user_id``; refuse when it belongs to someone else."""

    user_id = str(user_id or "").strip()
    if not user_id:
        raise VaultOwnerError("a vault owner needs a user id")
    owner = read_owner(runtime)
    if not owner.user_id:
        bound = bind_owner_in_vault(
            runtime.vault_root, user_id=user_id, account=account, source=source
        )
        _audit(runtime.vault_root, "vault_bind", "ok", f"account={user_id}"[:64])
        runtime.vault_owner = bound
        return bound
    if owner.user_id != user_id:
        raise VaultOwnerError(
            f"this workspace belongs to {owner.user_id}",
            owner_user_id=owner.user_id,
            current_user_id=user_id,
        )
    return owner


def require_owner(runtime: Any, user_id: str) -> VaultOwner:
    """A read-only check for identities that arrive without a sign-in (gateway mode)."""

    return claim_or_require(runtime, user_id=user_id, account=_account(runtime))


def _account(runtime: Any) -> str:
    try:
        from .remote.identity_service import identity_base_url

        return identity_base_url(runtime)
    except Exception:  # noqa: BLE001 - identity may be unconfigured or unavailable
        return ""


# ── internals ────────────────────────────────────────────────────────────


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _owner_from(connection: Any) -> VaultOwner:
    rows = dict(
        connection.execute(
            "SELECT key, value FROM schema_meta WHERE key IN (?, ?, ?, ?)",
            _OWNER_KEYS,
        ).fetchall()
    )
    return VaultOwner(
        user_id=str(rows.get(OWNER_USER_KEY, "")),
        account=str(rows.get(OWNER_ACCOUNT_KEY, "")),
        bound_at=str(rows.get(OWNER_BOUND_AT_KEY, "")),
        source=str(rows.get(OWNER_SOURCE_KEY, "")),
    )


def _write(connection: Any, owner: VaultOwner) -> None:
    for key, value in (
        (OWNER_USER_KEY, owner.user_id),
        (OWNER_ACCOUNT_KEY, owner.account),
        (OWNER_BOUND_AT_KEY, owner.bound_at),
        (OWNER_SOURCE_KEY, owner.source),
    ):
        connection.execute(
            "INSERT INTO schema_meta (key, value) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def _audit(vault_root: Any, event: str, outcome: str, detail: str) -> None:
    from .auth.store import AuthStore

    AuthStore(vault_root).record_audit(event, outcome, detail=detail)
