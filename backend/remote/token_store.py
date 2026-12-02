"""Encrypted, vault-free storage for the account service's refresh token.

The engine is a local-first workspace: an account outage must never block writing, and a
stolen vault must never hand over a session. Both goals are served by keeping the token
outside the vault, encrypted with a key file next to it (the same Fernet primitive the
provider registry uses), and by holding the access token only in process memory.

The token is *not* listed in `secret_file_paths()` on purpose: a project backup walks the
vault, and this file must never be part of it. Removing the file is always safe; the next
request asks the author to sign in again.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
import json
import os
from pathlib import Path
import sys

from ..provider_credentials import (
    atomic_write_private_file,
    encrypted_file_cipher,
    encrypted_store_lock,
)

STORE_VERSION = 1
STORE_ENV = "STORYIDE_IDENTITY_STORE"
KEY_ENV = "STORYIDE_IDENTITY_KEY"


def identity_store_path() -> Path:
    """Where the token lives: user configuration, never the vault.

    Mirrors the provider registry's platform roots so a deployment has one place for
    per-user secrets, and so a vault can be copied to another machine without carrying
    a session with it.
    """

    explicit = os.getenv(STORE_ENV, "").strip()
    if explicit:
        return Path(explicit).expanduser()

    xdg_config_home = os.getenv("XDG_CONFIG_HOME", "").strip()
    if xdg_config_home:
        return Path(xdg_config_home).expanduser() / "storyide" / "identity" / "tokens.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "StoryIDE" / "identity" / "tokens.json"
    if os.name == "nt":
        appdata = os.getenv("APPDATA", "").strip()
        root = Path(appdata).expanduser() if appdata else Path.home() / "AppData" / "Roaming"
        return root / "StoryIDE" / "identity" / "tokens.json"
    return Path.home() / ".config" / "storyide" / "identity" / "tokens.json"


@dataclass(frozen=True)
class IdentityTokens:
    base_url: str
    user_id: str
    refresh_token: str
    access_token: str = ""
    access_expires_at: int = 0
    email: str = ""
    display_name: str = ""

    def public(self) -> dict[str, object]:
        """Browser-safe facts: never the tokens."""

        return {
            "base_url": self.base_url,
            "user_id": self.user_id,
            "email": self.email,
            "display_name": self.display_name,
            "signed_in": True,
        }


class IdentityTokenStore:
    """One encrypted JSON document, 0600, replaced atomically under a cross-process lock."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else identity_store_path()

    def load(self) -> IdentityTokens | None:
        if not self.path.is_file():
            return None
        try:
            cipher = encrypted_file_cipher(self.path, create=False, key_env=KEY_ENV)
            payload = json.loads(cipher.decrypt(self.path.read_bytes()).decode("utf-8"))
        except Exception:
            # A corrupt or undecryptable store is "signed out", never a crash: the
            # author can always sign in again, and local writing is unaffected.
            return None
        if not isinstance(payload, dict) or int(payload.get("version", 0)) != STORE_VERSION:
            return None
        refresh_token = str(payload.get("refresh_token") or "")
        user_id = str(payload.get("user_id") or "")
        if not refresh_token or not user_id:
            return None
        return IdentityTokens(
            base_url=str(payload.get("base_url") or ""),
            user_id=user_id,
            refresh_token=refresh_token,
            access_token=str(payload.get("access_token") or ""),
            access_expires_at=int(payload.get("access_expires_at") or 0),
            email=str(payload.get("email") or ""),
            display_name=str(payload.get("display_name") or ""),
        )

    def save(self, tokens: IdentityTokens) -> None:
        payload = {"version": STORE_VERSION, **asdict(tokens)}
        with encrypted_store_lock(self.path):
            cipher = encrypted_file_cipher(self.path, create=True, key_env=KEY_ENV)
            blob = cipher.encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            atomic_write_private_file(self.path, blob)

    def clear(self) -> None:
        with encrypted_store_lock(self.path):
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                # Report nothing: the caller is signing out and a stale file cannot
                # grant access once the remote session is revoked.
                pass
            # The key file is useless without the document; removing it keeps a new
            # sign-in from reusing a leaked key.
            key_path = self.path.with_name(f"{self.path.stem}.key")
            try:
                key_path.unlink()
            except OSError:
                pass
