"""Publisher trust store for signed plugins (TOFU, out of the project vault).

First install of a publisher key shows its fingerprint and asks the author to trust it;
later installs/upgrades must present the same key. The store lives in the user's config
directory (never in a project database/backup) and is written atomically with 0600.
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .path_safety import is_link_or_junction

TRUST_SCHEMA = 1


class PluginTrustError(ValueError):
    code = "trust_store_unavailable"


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
        try:
            if is_link_or_junction(self.path) or self.path.stat().st_nlink != 1:
                raise PluginTrustError("插件信任记录不能使用链接。")
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"schema": TRUST_SCHEMA, "keys": {}}
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise PluginTrustError("无法读取插件信任记录，请检查文件和目录权限。") from exc
        if (not isinstance(data, dict) or data.get("schema") != TRUST_SCHEMA
                or not isinstance(data.get("keys"), dict) or not all(
                    isinstance(row, dict) and isinstance(row.get("public_key"), str) and row["public_key"]
                    for row in data["keys"].values()
                )):
            raise PluginTrustError("插件信任记录损坏或版本不兼容，已保留原文件。")
        return data

    @contextmanager
    def _edit(self):
        from .provider_credentials import encrypted_store_lock, ProviderCredentialError

        try:
            with encrypted_store_lock(self.path):
                yield self._load()
        except (OSError, ProviderCredentialError) as exc:
            raise PluginTrustError("无法保存插件信任记录，请检查目录权限。") from exc

    def _save(self, data: dict) -> None:
        from .provider_credentials import atomic_write_private_file

        content = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
        atomic_write_private_file(self.path, content + "\n")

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
        with self._edit() as data:
            existing = data["keys"].get(fingerprint)
            if existing and existing["public_key"] != public_key:
                raise PluginTrustError("这个指纹已经对应另一把公钥，拒绝覆盖")
            record = {
                "publisher": publisher,
                "public_key": public_key,
                "trusted_at": (existing or {}).get("trusted_at") or datetime.now(timezone.utc).isoformat(),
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
        with self._edit() as data:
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
