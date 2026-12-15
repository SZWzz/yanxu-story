"""Publisher trust store for signed plugins (TOFU, out of the project vault).

First install of a publisher key shows its fingerprint and asks the author to trust it;
later installs/upgrades must present the same key. The store lives in the user's config
directory (never in a project database/backup) and is written atomically with 0600.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

TRUST_SCHEMA = 1


@dataclass(frozen=True)
class TrustedKey:
    fingerprint: str
    publisher: str
    public_key: str
    trusted_at: str


def default_trust_path() -> Path:
    override = os.environ.get("STORYIDE_PLUGIN_TRUST_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "yanxu-story" / "plugin-trust.json"


class PluginTrustStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else default_trust_path()

    def _load(self) -> dict:
        if not self.path.exists():
            return {"schema": TRUST_SCHEMA, "keys": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {"schema": TRUST_SCHEMA, "keys": {}}
        if not isinstance(data, dict) or not isinstance(data.get("keys"), dict):
            return {"schema": TRUST_SCHEMA, "keys": {}}
        return data

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, raw_path = tempfile.mkstemp(
            prefix=".plugin-trust-", suffix=".json", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
            os.chmod(raw_path, 0o600)
            os.replace(raw_path, self.path)
        except Exception:
            try:
                os.unlink(raw_path)
            except OSError:
                pass
            raise

    def get(self, fingerprint: str) -> TrustedKey | None:
        row = self._load()["keys"].get(str(fingerprint))
        if not isinstance(row, dict):
            return None
        if not isinstance(row.get("public_key"), str):
            return None
        return TrustedKey(
            fingerprint=str(fingerprint),
            publisher=str(row.get("publisher") or ""),
            public_key=row["public_key"],
            trusted_at=str(row.get("trusted_at") or ""),
        )

    def is_trusted(self, fingerprint: str, public_key: str) -> bool:
        record = self.get(fingerprint)
        return record is not None and record.public_key == public_key

    def trust(self, *, fingerprint: str, publisher: str, public_key: str) -> TrustedKey:
        """Pin one publisher key. A different key for the same fingerprint is refused."""
        data = self._load()
        existing = data["keys"].get(fingerprint)
        if isinstance(existing, dict) and existing.get("public_key") not in (None, public_key):
            raise ValueError("这个指纹已经对应另一把公钥，拒绝覆盖")
        record = {
            "publisher": publisher,
            "public_key": public_key,
            "trusted_at": existing.get("trusted_at")
            if isinstance(existing, dict) and existing.get("trusted_at")
            else datetime.now(timezone.utc).isoformat(),
        }
        data["keys"][fingerprint] = record
        self._save(data)
        return TrustedKey(
            fingerprint=fingerprint,
            publisher=record["publisher"],
            public_key=public_key,
            trusted_at=record["trusted_at"],
        )

    def revoke(self, fingerprint: str) -> bool:
        data = self._load()
        if fingerprint not in data["keys"]:
            return False
        del data["keys"][fingerprint]
        self._save(data)
        return True

    def list(self) -> list[TrustedKey]:
        return [
            TrustedKey(
                fingerprint=str(fingerprint),
                publisher=str(row.get("publisher") or ""),
                public_key=str(row.get("public_key") or ""),
                trusted_at=str(row.get("trusted_at") or ""),
            )
            for fingerprint, row in sorted(self._load()["keys"].items())
            if isinstance(row, dict)
        ]
