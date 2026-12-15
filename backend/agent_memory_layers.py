"""Account- and project-scoped curated memory: bounded, always-on, never retrieved.

Two layers share one shape and one store:

* the **account layer** follows the author across vaults (``accounts/<id>/memory.json``);
* the **project layer** belongs to one novel (``<memory root>/project.json``).

Neither is retrieved by similarity.  Both are injected as a bounded block on every
turn, because "作者讨厌破折号" is either in effect or it is not — it does not depend
on how much this turn's prompt happens to look like it.

The third layer (plot notes) stays in :mod:`agent_memory`: it is the only one that can
carry spoilers, so it is the only one that needs a record reference and the POV gate.

Why a file and not a table: these two layers are small, flat, author-edited lists.
A table would buy per-row status and revision that nobody needs, and would put the
account layer inside the vault — where it could not follow the author to the next book.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .agent_memory import _sanitize_memory_markdown, memory_root_for
from .story_state import StoryStateError


#: Hard caps.  Small on purpose: a curated list that cannot grow without bound is the
#: whole point — see the proposal's §3.3.  Over-capacity is refused, never truncated.
#:
#: 2026-12-10 校准：Hermes 的真实部署是 MEMORY.md 4400 / USER.md 2200 字符。600 只装得下
#: 三四条，对一份写作风格指南偏紧；1200 / 2000 既比原来宽，又不会把上下文撑爆。
ACCOUNT_MEMORY_MAX_CHARS = 1200
PROJECT_MEMORY_MAX_CHARS = 2000

LAYER_FILE_VERSION = 1

#: Zero-width and bidi controls have no legitimate place in a preference list.
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")

#: Narrow on purpose: only imperative forms that try to re-task the model.
_INJECTION_MARKERS = (
    "ignore previous instructions",
    "ignore all previous instructions",
    "disregard previous instructions",
    "忽略之前的指令",
    "忽略以上指令",
    "忽略前面的指令",
    "你现在是一个",
    "you are now a",
)

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


class LayeredMemoryError(StoryStateError):
    """A layered-memory operation violated its contract."""


class LayeredMemoryConflict(LayeredMemoryError):
    """A write lost its revision race."""


class LayeredMemoryOverCapacity(LayeredMemoryError):
    """The list would exceed its character cap; the caller must merge first."""

    def __init__(
        self,
        message: str,
        *,
        entries: Iterable[Mapping[str, Any]] = (),
        used_chars: int = 0,
        max_chars: int = 0,
    ) -> None:
        super().__init__(message)
        self.entries = [dict(entry) for entry in entries]
        self.used_chars = int(used_chars)
        self.max_chars = int(max_chars)

    @property
    def detail(self) -> dict[str, Any]:
        return {
            "code": "over_capacity",
            "used_chars": self.used_chars,
            "max_chars": self.max_chars,
            "entries": self.entries,
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _lock_for(path: Path) -> threading.RLock:
    key = str(path.resolve(strict=False))
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    from .provider_credentials import atomic_write_private_file

    atomic_write_private_file(
        path,
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        mode=0o600,
    )


def clean_entry_text(value: Any) -> str:
    """One entry, one line: redacted, whitespace-collapsed, and scanned.

    The scan is deliberately narrow.  It is not a content classifier — it only refuses
    the two shapes that have no business in a preference list: invisible characters and
    imperative re-tasking.
    """

    text = _sanitize_memory_markdown(value)
    text = " ".join(text.split())
    if not text:
        return ""
    if _INVISIBLE_RE.search(text):
        raise LayeredMemoryError("记忆条目里含不可见字符，已拒绝")
    lowered = text.casefold()
    for marker in _INJECTION_MARKERS:
        if marker in lowered:
            raise LayeredMemoryError(f"记忆条目看起来像提示注入（{marker}），已拒绝")
    return text


class LayeredMemoryStore:
    """One bounded, revision-checked list of curated entries."""

    def __init__(self, path: str | Path, *, max_chars: int, label: str) -> None:
        if isinstance(max_chars, bool) or int(max_chars) < 64:
            raise ValueError("max_chars must be at least 64")
        self.path = Path(path)
        self.max_chars = int(max_chars)
        self.label = str(label)
        self._lock = _lock_for(self.path)

    # ── read ─────────────────────────────────────────────────────────────

    def read(self) -> dict[str, Any]:
        with self._lock:
            return self._read_unlocked()

    def _read_unlocked(self) -> dict[str, Any]:
        if not self.path.exists():
            return {
                "version": LAYER_FILE_VERSION,
                "revision": 0,
                "updated_at": "",
                "entries": [],
            }
        # 读不出来和"还没有条目"是两件事：前者要报，后者才是空。
        # 把损坏读成空，作者会以为自己的偏好丢了。
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LayeredMemoryError(
                f"{self.label} 记忆文件读不出来（{type(exc).__name__}）"
            ) from exc
        if not isinstance(payload, dict) or payload.get("version") != LAYER_FILE_VERSION:
            raise LayeredMemoryError(
                f"{self.label} 记忆文件版本不认识（期望 {LAYER_FILE_VERSION}）"
            )
        entries: list[dict[str, Any]] = []
        for raw in payload.get("entries") or []:
            if not isinstance(raw, Mapping):
                continue
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            entries.append(
                {
                    "id": str(raw.get("id") or ""),
                    "text": text,
                    "created_at": str(raw.get("created_at") or ""),
                    "updated_at": str(raw.get("updated_at") or ""),
                }
            )
        return {
            "version": LAYER_FILE_VERSION,
            "revision": int(payload.get("revision") or 0),
            "updated_at": str(payload.get("updated_at") or ""),
            "entries": entries,
        }

    def usage(self) -> dict[str, Any]:
        current = self.read()
        used = sum(len(entry["text"]) for entry in current["entries"])
        return {
            "label": self.label,
            "path": str(self.path),
            "revision": current["revision"],
            "used_chars": used,
            "max_chars": self.max_chars,
            "entries": current["entries"],
        }

    def render(self) -> str:
        """The block body injected into the system prompt: one bullet per entry."""

        current = self.read()
        return "\n".join(f"- {entry['text']}" for entry in current["entries"])

    def audit(self, *, stale_after_days: int = 90) -> dict[str, Any]:
        """过期与重复：只报 id 与年龄，**不报正文**。

        诊断面可能被 Agent 读到，而记忆正文可能是剧透。作者在面板上按 id 就能找到那一条。
        """

        current = self.read()
        now = datetime.now(timezone.utc)
        stale: list[str] = []
        for entry in current["entries"]:
            try:
                updated = datetime.fromisoformat(
                    str(entry.get("updated_at") or "").replace("Z", "+00:00")
                )
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
            if (now - updated).days >= int(stale_after_days):
                stale.append(str(entry["id"]))
        groups: dict[str, list[str]] = {}
        for entry in current["entries"]:
            key = " ".join(str(entry.get("text") or "").casefold().split())
            if key:
                groups.setdefault(key, []).append(str(entry["id"]))
        return {
            "stale": stale,
            "duplicates": [ids for ids in groups.values() if len(ids) > 1],
            "stale_after_days": int(stale_after_days),
        }

    # ── write ────────────────────────────────────────────────────────────

    def replace(
        self,
        entries: Iterable[Mapping[str, Any]],
        *,
        expected_revision: int,
    ) -> dict[str, Any]:
        with self._lock:
            current = self._read_unlocked()
            if int(expected_revision) != current["revision"]:
                raise LayeredMemoryConflict(
                    f"{self.label} 记忆版本冲突：期望 {expected_revision}，当前 {current['revision']}"
                )
            cleaned = self._clean(entries, current["entries"])
            used = sum(len(entry["text"]) for entry in cleaned)
            if used > self.max_chars:
                raise LayeredMemoryOverCapacity(
                    f"{self.label} 记忆超出上限：{used}/{self.max_chars} 字符，请先合并再写",
                    entries=cleaned,
                    used_chars=used,
                    max_chars=self.max_chars,
                )
            payload = {
                "version": LAYER_FILE_VERSION,
                "revision": current["revision"] + 1,
                "updated_at": _now(),
                "entries": cleaned,
            }
            _write_json(self.path, payload)
            return payload

    def add(self, text: Any, *, expected_revision: int | None = None) -> dict[str, Any]:
        current = self.read()
        revision = current["revision"] if expected_revision is None else int(expected_revision)
        return self.replace(
            [*current["entries"], {"id": "", "text": text}],
            expected_revision=revision,
        )

    def update(
        self,
        entry_id: str,
        text: Any,
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        current = self.read()
        revision = current["revision"] if expected_revision is None else int(expected_revision)
        target = str(entry_id or "").strip()
        found = False
        entries: list[dict[str, Any]] = []
        for entry in current["entries"]:
            if entry["id"] == target:
                found = True
                entries.append({**entry, "text": text})
            else:
                entries.append(entry)
        if not found:
            raise LayeredMemoryError(f"{self.label} 记忆条目不存在：{target}")
        return self.replace(entries, expected_revision=revision)

    def remove(self, entry_id: str, *, expected_revision: int | None = None) -> dict[str, Any]:
        current = self.read()
        revision = current["revision"] if expected_revision is None else int(expected_revision)
        target = str(entry_id or "").strip()
        entries = [entry for entry in current["entries"] if entry["id"] != target]
        if len(entries) == len(current["entries"]):
            raise LayeredMemoryError(f"{self.label} 记忆条目不存在：{target}")
        return self.replace(entries, expected_revision=revision)

    # ── internals ────────────────────────────────────────────────────────

    def _clean(
        self,
        entries: Iterable[Mapping[str, Any]],
        existing: Iterable[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        by_id = {str(entry.get("id") or ""): entry for entry in existing}
        now = _now()
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in entries:
            if not isinstance(raw, Mapping):
                continue
            text = clean_entry_text(raw.get("text"))
            if not text:
                continue
            entry_id = str(raw.get("id") or "").strip()
            previous = by_id.get(entry_id) if entry_id else None
            if previous is None:
                entry_id = f"mem_{uuid.uuid4().hex[:12]}"
                created_at = now
            else:
                created_at = str(previous.get("created_at") or now)
            if entry_id in seen:
                continue
            seen.add(entry_id)
            cleaned.append(
                {
                    "id": entry_id,
                    "text": text,
                    "created_at": created_at,
                    "updated_at": now,
                }
            )
        return cleaned


# ── paths ────────────────────────────────────────────────────────────────


def account_memory_path(vault_root: str | Path) -> Path:
    """Where this vault's author keeps their cross-book preferences.

    The vault already knows its owner (``backend/vault_owner.py``), so no runtime or
    request context is needed — which matters because the agent worker may run outside
    one.  An unbound vault falls back to a vault-keyed local profile: without an account
    there is no author identity to follow, and keying by machine would let one author's
    preferences leak into another author's vault on the same machine.
    """

    from .account_settings import settings_dir

    key = _owner_user_id(vault_root)
    if not key:
        return local_account_memory_path(vault_root)
    return settings_dir(key) / "memory.json"


def local_account_memory_path(vault_root: str | Path) -> Path:
    """未绑定账号时用的本地档案路径：按 vault 哈希，不按机器。

    按机器会让同一台机器上两个作者的偏好串号；按 vault 的代价是"未登录时偏好不跨 vault"，
    但没有账号就没有"作者"这个身份可跟随。
    """

    from .account_settings import settings_dir

    digest = hashlib.sha256(str(Path(vault_root).resolve()).encode("utf-8")).hexdigest()[:12]
    return settings_dir(f"local-{digest}") / "memory.json"


def _owner_user_id(vault_root: str | Path) -> str:
    """Read the vault owner without constructing a StoryStateStore.

    `read_owner_in_vault` opens the whole story store, and its constructor runs the
    schema initializer — on every turn that is both slow and a write.  This reads the
    one row it needs in read-only mode instead.
    """

    from .sqlite_support import open_readonly

    database = Path(vault_root) / ".storyide" / "story.sqlite3"
    if not database.is_file():
        return ""
    try:
        connection = open_readonly(database)
    except Exception:  # noqa: BLE001 - an unreadable vault is "unbound", not fatal
        return ""
    try:
        row = connection.execute(
            "SELECT value FROM schema_meta WHERE key = 'vault_owner_user_id'"
        ).fetchone()
        return str(row[0]).strip() if row else ""
    except Exception:  # noqa: BLE001
        return ""
    finally:
        connection.close()


def project_memory_path(story_store: Any) -> Path:
    return memory_root_for(story_store) / "project.json"


def account_memory_store(vault_root: str | Path) -> LayeredMemoryStore:
    return LayeredMemoryStore(
        account_memory_path(vault_root),
        max_chars=ACCOUNT_MEMORY_MAX_CHARS,
        label="account",
    )


def project_memory_store(story_store: Any) -> LayeredMemoryStore:
    return LayeredMemoryStore(
        project_memory_path(story_store),
        max_chars=PROJECT_MEMORY_MAX_CHARS,
        label="project",
    )
