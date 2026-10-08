"""Project-Agent memory with a bounded Markdown working set and durable facts.

The StoryIDE Agent is owned by a project, not by a conversation session.  A
session stores provider history for replay; this module stores the small,
author-reviewable memory that can be reused by later sessions.  Story canon
remains in :mod:`story_state` and is never replaced by Agent memory.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from .story_state import COGNITION_BEARING_RECORD_TYPES, StoryStateError, StoryStateStore


SHORT_TERM_MEMORY_RELATIVE_PATH = ".storyide/agent/memory/working.md"
DEFAULT_SHORT_TERM_MEMORY_MAX_BYTES = 64 * 1024
DEFAULT_SHORT_TERM_MEMORY_TTL_DAYS = 30
SHORT_TERM_MEMORY_COMPACTION_THRESHOLD = 0.80
MAX_LONG_TERM_MEMORY_CHARS = 20_000
MAX_MEMORY_SEARCH_RESULTS = 50
MEMORY_EMBEDDING_DIMENSIONS = 64
MEMORY_STATUSES = {"candidate", "active", "superseded", "deleted"}
MEMORY_KINDS = {"preference", "workflow", "lesson", "episode", "constraint", "summary"}
EXCLUSIVE_MEMORY_KINDS = {"workflow", "constraint"}

_HEADING_RE = re.compile(r"^#{1,6}\s+.+$", re.MULTILINE)
_WORD_RE = re.compile(r"[A-Za-z0-9_\-]+|[\u3400-\u4dbf\u4e00-\u9fff]", re.UNICODE)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)(?P<key>api[_ -]?key|access[_ -]?token|secret(?:[_ -]?key)?|authorization)"
    r"\s*[:=]\s*(?P<value>[^\s]+)"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_SECRET_TOKEN_RE = re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9][A-Za-z0-9_-]{7,}\b")

_MEMORY_LOCKS: dict[str, threading.RLock] = {}
_MEMORY_LOCKS_GUARD = threading.Lock()


def _memory_lock_for(path: Path) -> threading.RLock:
    """Share one process lock across store instances for the same file.

    ``AgentMemoryStore`` is intentionally cheap to construct and the HTTP
    layer creates one per request.  A lock kept on the instance would leave a
    race between two requests that both read the same Agent revision.  The
    registry keeps the file CAS and atomic replace in one critical section for
    the local runtime (the supported server runs one process/worker).
    """

    key = str(path.resolve(strict=False))
    with _MEMORY_LOCKS_GUARD:
        lock = _MEMORY_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _MEMORY_LOCKS[key] = lock
        return lock


class AgentMemoryError(StoryStateError):
    """A memory operation violated the Agent memory contract."""


class AgentMemoryConflict(AgentMemoryError):
    """A memory update lost its durable version/CAS race."""


class AgentMemoryLimitError(AgentMemoryError):
    """A memory payload cannot be represented within its hard limit."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _json(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sanitize_memory_markdown(value: Any) -> str:
    """Remove credential-shaped values before any memory reaches disk."""

    text = str(value or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in text.split("\n"):
        line = _SECRET_ASSIGNMENT_RE.sub(lambda match: f"{match.group('key')}: [REDACTED]", line)
        line = _BEARER_RE.sub("Bearer [REDACTED]", line)
        line = _SECRET_TOKEN_RE.sub("[REDACTED]", line)
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def _safe_utf8_prefix(value: str, max_bytes: int) -> str:
    """Return a valid UTF-8 prefix without splitting a code point."""

    if max_bytes <= 0:
        return ""
    encoded = value.encode("utf-8")
    if len(encoded) <= max_bytes:
        return value
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def _memory_vector(value: str, dimensions: int = MEMORY_EMBEDDING_DIMENSIONS) -> list[float]:
    """Build a deterministic local lexical-semantic vector for small memories.

    Agent memory must remain useful when the configured provider is offline.
    This feature-hash vector is intentionally modest: it is not presented as a
    provider embedding, but gives the local hybrid retriever a stable dense
    signal without credentials, network calls, or a heavyweight dependency.
    """

    dimensions = max(8, int(dimensions))
    vector = [0.0] * dimensions
    tokens = _WORD_RE.findall(str(value or "").casefold())
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(item * item for item in vector))
    if norm <= 0:
        return vector
    return [round(item / norm, 8) for item in vector]


def _cosine(left: Iterable[float], right: Iterable[float]) -> float:
    values_left = list(left)
    values_right = list(right)
    if not values_left or len(values_left) != len(values_right):
        return 0.0
    return sum(a * b for a, b in zip(values_left, values_right))


def _sectionize(markdown: str) -> list[tuple[int, str, list[str]]]:
    lines = markdown.splitlines()
    sections: list[tuple[int, str, list[str]]] = []
    current_heading = ""
    current_lines: list[str] = []
    start = 0
    for index, line in enumerate(lines):
        if re.match(r"^#{1,6}\s+\S", line):
            if current_heading or current_lines:
                sections.append((start, current_heading, current_lines))
            current_heading = line.strip()
            current_lines = [line]
            start = index
        else:
            current_lines.append(line)
    if current_heading or current_lines:
        sections.append((start, current_heading, current_lines))
    return sections


def _section_priority(heading: str) -> int:
    value = heading.casefold()
    if any(token in value for token in ("当前", "目标", "未解决", "下一步", "确认", "author", "objective", "open")):
        return 0
    if any(token in value for token in ("章节", "状态", "决定", "decision", "task")):
        return 1
    return 2


def _compact_markdown(markdown: str, max_bytes: int) -> tuple[str, bool]:
    """Keep complete useful sections until the Markdown byte budget is met."""

    clean = _sanitize_memory_markdown(markdown)
    if len(clean.encode("utf-8")) <= max_bytes:
        return clean, False
    if max_bytes < 96:
        raise AgentMemoryLimitError("short-term memory limit is too small for a valid Markdown header")

    sections = _sectionize(clean)
    ranked = sorted(
        enumerate(sections),
        key=lambda item: (_section_priority(item[1][1]), -item[1][0]),
    )
    selected: set[int] = set()
    header = "# Agent 工作记忆\n\n"
    for section_index, (_start, heading, lines) in ranked:
        candidate_indexes = sorted((*selected, section_index))
        body = "\n\n".join(
            "\n".join(sections[index][2]).strip()
            for index in candidate_indexes
            if "\n".join(sections[index][2]).strip()
        )
        candidate = header + body
        if len(candidate.encode("utf-8")) <= max_bytes:
            selected.add(section_index)

    if not selected:
        fallback = (
            "# Agent 工作记忆\n\n"
            "> 短期记忆已达到硬上限，旧 section 已省略；请从当前任务继续。\n"
        )
        return _safe_utf8_prefix(fallback, max_bytes), True

    body = "\n\n".join(
        "\n".join(sections[index][2]).strip()
        for index in sorted(selected)
        if "\n".join(sections[index][2]).strip()
    )
    result = header + body
    if len(result.encode("utf-8")) > max_bytes:
        # This can only happen if the fixed header itself changed or a
        # pathological section was selected; drop the last complete section.
        while selected and len(result.encode("utf-8")) > max_bytes:
            selected.remove(max(selected))
            body = "\n\n".join(
                "\n".join(sections[index][2]).strip()
                for index in sorted(selected)
                if "\n".join(sections[index][2]).strip()
            )
            result = header + body
    return result, True


def _short_term_compaction_limit(max_bytes: int) -> int:
    """Compact working memory before it reaches its hard byte ceiling."""

    return max(96, int(max_bytes * SHORT_TERM_MEMORY_COMPACTION_THRESHOLD))


MEMORY_SOURCE_TYPES = {
    "agent_short_term_memory",
    "agent_memory",
    "agent_long_term_memory",
}


def partition_memory_sources(
    store: StoryStateStore,
    rows: Iterable[Mapping[str, Any]],
    *,
    viewer_entity_id: str | None,
    story_position_id: str | None,
    reader_position_id: str | None = None,
) -> tuple[
    list[Mapping[str, Any]],
    list[tuple[Mapping[str, Any], Mapping[str, Any]]],
    int,
    list[Mapping[str, Any]],
]:
    """按一条记忆**引用的记录**判它能不能进本回合 —— 引用与悬空引用这两条规则各只有一处。

    记忆自己不是可判记录（没有 `visibility`，也没人给它写认知行），能判的只有"它引了什么"
    （`#memory_reference_records` 与 `#StoryStateStore.judgeable_records`）。
    这一层组合被两个调用方共用：打包层的范围过滤、运行时拼给模型的那一段记忆；
    工具面的记忆检索组合同样这两条规则，只是它还要把多条命中的理由并成一句。
    回四样：留下的行（非记忆行原样带着）、`[(被挡的行, 判定)]`、判不动的条数、判不动**是哪些行**。
    判不动有两种（没有引用可判、引用的记录已删或类型不可判），都与"判过且放行"分开计 ——
    一个空的挡住清单不许被模型或作者读成"这一批已按视角核过"。

    2026-09-27 DEC-005（OPEN-022 那句裁定）之后，判不动的那些**不再留在 kept**："没有可判引用"
    不等于"在范围内"，而这类文本是作者写的自由材料，判定对它没有答案 ⇒ 默认不进这一趟模型输入。
    条数照旧单独报，第四样给打包层去写缺口行。作者档不进这个函数（两个调用方各自挡在更前面），
    所以这一条不会把作者自己的记忆段裁掉。
    """

    memory_rows = [
        row
        for row in rows
        if isinstance(row, Mapping) and str(row.get("type") or "") in MEMORY_SOURCE_TYPES
    ]
    references = {
        str(row.get("source_id") or ""): [
            record for record in memory_reference_records(row)
        ]
        for row in memory_rows
    }
    judgeable = store.judgeable_records(
        [record for refs in references.values() for record in refs]
    )
    verdicts = store.filter_records_for_scope(
        judgeable,
        viewer_entity_id=viewer_entity_id or None,
        at_position_id=story_position_id or None,
        reader_position_id=reader_position_id or story_position_id or None,
    )
    blocked = {
        (str(item["record_type"]), str(item["record_id"])): item
        for item in verdicts["excluded"]
    }
    unsafe_belief = {
        (str(item["record_type"]), str(item["record_id"])): {
            **dict(item),
            "reason": "该记忆引用的人物认知与正典不同；记忆正文没有可验证的信念投影，已省略",
        }
        for item in verdicts["allowed"]
        if str(item.get("record_type") or "") in COGNITION_BEARING_RECORD_TYPES
        and str(item.get("epistemic") or "") != "confirmed"
    }
    judgeable_keys = set(judgeable)
    kept: list[Mapping[str, Any]] = []
    withheld: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    unjudged_rows: list[Mapping[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping) or str(row.get("type") or "") not in MEMORY_SOURCE_TYPES:
            kept.append(row)
            continue
        refs = references.get(str(row.get("source_id") or ""), [])
        hits = [blocked[key] for key in refs if key in blocked]
        if not hits:
            hits = [unsafe_belief[key] for key in refs if key in unsafe_belief]
        if hits:
            withheld.append((row, hits[0]))
            continue
        if not any(key in judgeable_keys for key in refs):
            unjudged_rows.append(row)
            continue
        kept.append(row)
    return kept, withheld, len(unjudged_rows), unjudged_rows


def memory_reference_records(memory: Mapping[str, Any]) -> list[tuple[str, str]]:
    """一条记忆**引用**了哪些可判记录 —— 这条规则只在这一处（工具面与打包层共用）。

    记忆自己不是正典记录：没有 `visibility`，也没人给它写认知行，能判的只有"它引了什么"。
    引用为空（工作记忆那种自由文本）就是判不动，调用方要如实报缺口，不许让空的挡住清单冒充已核。
    """

    found: list[tuple[str, str]] = []
    for reference in memory.get("source_refs") or []:
        if not isinstance(reference, Mapping):
            continue
        record_type = str(reference.get("record_type") or reference.get("type") or "").strip()
        record_id = str(reference.get("record_id") or reference.get("id") or "").strip()
        if record_type and record_id:
            found.append((record_type, record_id))
    return found


class AgentMemoryStore:
    """Memory storage bound to one project-owned Agent identity."""

    def __init__(
        self,
        story_store: StoryStateStore,
        *,
        memory_root: str | Path | None = None,
        max_short_term_bytes: int = DEFAULT_SHORT_TERM_MEMORY_MAX_BYTES,
        short_term_ttl_days: int = DEFAULT_SHORT_TERM_MEMORY_TTL_DAYS,
    ) -> None:
        if isinstance(max_short_term_bytes, bool) or int(max_short_term_bytes) < 256:
            raise ValueError("max_short_term_bytes must be at least 256 bytes")
        if isinstance(short_term_ttl_days, bool) or not 1 <= int(short_term_ttl_days) <= 3650:
            raise ValueError("short_term_ttl_days must be between 1 and 3650")
        self.story_store = story_store
        self.project_id = story_store.project_id
        self.max_short_term_bytes = int(max_short_term_bytes)
        self.short_term_ttl_days = int(short_term_ttl_days)
        # A direct store can be opened before the caller has touched the
        # project catalog.  Preserve the existing implicit-project behavior
        # and make its Agent identity in the same operation.
        self.story_store.get_project()
        self.agent_id = str(self.story_store.get_agent_profile()["id"])
        self.memory_root = self._resolve_memory_root(memory_root)
        self.working_path = self.memory_root / "working.md"
        self._lock = _memory_lock_for(self.working_path)
        self._initialize()

    def _resolve_memory_root(self, memory_root: str | Path | None) -> Path:
        if memory_root is not None:
            candidate = Path(memory_root).expanduser().resolve(strict=False)
        elif self.project_id == self.story_store.default_project_id:
            candidate = self.story_store.vault_root / ".storyide" / "agent" / "memory"
        else:
            candidate = (
                self.story_store.vault_root
                / ".storyide"
                / "projects"
                / self.project_id
                / "agent"
                / "memory"
            )
        root = self.story_store.vault_root.resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise AgentMemoryError("Agent memory path must stay inside the vault") from exc
        return candidate

    def _initialize(self) -> None:
        with self._lock, self.story_store._agent_connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_memory_items (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'candidate',
                    confidence REAL NOT NULL DEFAULT 0.5,
                    revision INTEGER NOT NULL DEFAULT 1,
                    source_session_id TEXT,
                    source_turn_id TEXT,
                    source_refs_json TEXT NOT NULL DEFAULT '[]',
                    content_fingerprint TEXT NOT NULL,
                    supersedes_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    expires_at TEXT,
                    FOREIGN KEY(agent_id) REFERENCES agent_profiles(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_memory_items_scope
                    ON agent_memory_items(project_id, agent_id, status, kind, updated_at);
                CREATE INDEX IF NOT EXISTS idx_agent_memory_items_fingerprint
                    ON agent_memory_items(project_id, agent_id, content_fingerprint);

                CREATE TABLE IF NOT EXISTS agent_memory_chunks (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    memory_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    normalized_text TEXT NOT NULL,
                    content_fingerprint TEXT NOT NULL,
                    embedding_json TEXT,
                    embedding_provider TEXT NOT NULL DEFAULT '',
                    embedding_model TEXT NOT NULL DEFAULT '',
                    embedding_dimensions INTEGER,
                    created_at TEXT NOT NULL,
                    UNIQUE(memory_id, chunk_index),
                    FOREIGN KEY(memory_id) REFERENCES agent_memory_items(id) ON DELETE CASCADE,
                    FOREIGN KEY(agent_id) REFERENCES agent_profiles(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_memory_chunks_search
                    ON agent_memory_chunks(project_id, agent_id, normalized_text);

                CREATE TABLE IF NOT EXISTS agent_memory_events (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    memory_id TEXT,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    idempotency_key TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(memory_id) REFERENCES agent_memory_items(id) ON DELETE SET NULL,
                    FOREIGN KEY(agent_id) REFERENCES agent_profiles(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_agent_memory_events_scope
                    ON agent_memory_events(project_id, agent_id, created_at, id);
                """
            )

    def profile(self) -> dict[str, Any]:
        value = self.story_store.get_agent_profile()
        return {
            **value,
            "memory_root": str(self.memory_root),
            "short_term_path": str(self.working_path),
            "short_term_max_bytes": self.max_short_term_bytes,
            "short_term_ttl_days": self.short_term_ttl_days,
        }

    def _record_event(
        self,
        event_type: str,
        *,
        memory_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
        idempotency_key: str = "",
    ) -> None:
        with self.story_store._agent_connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_memory_events
                    (id, project_id, agent_id, memory_id, event_type, payload_json, idempotency_key, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"memory_event_{uuid.uuid4().hex}",
                    self.project_id,
                    self.agent_id,
                    memory_id,
                    event_type,
                    _canonical(dict(payload or {})),
                    str(idempotency_key or "").strip(),
                    _now(),
                ),
            )

    def _insert_memory_chunks(
        self,
        connection: Any,
        *,
        memory_id: str,
        content: str,
        content_fingerprint: str,
        created_at: str,
    ) -> None:
        """Persist bounded local dense vectors for the hybrid memory index."""

        chunks = [
            content[index : index + 1_600].strip()
            for index in range(0, len(content), 1_600)
            if content[index : index + 1_600].strip()
        ] or [""]
        for chunk_index, chunk in enumerate(chunks):
            connection.execute(
                """
                INSERT INTO agent_memory_chunks
                    (id, project_id, agent_id, memory_id, chunk_index, text,
                     normalized_text, content_fingerprint, embedding_json,
                     embedding_provider, embedding_model, embedding_dimensions, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'local-hash', 'agent-memory-v1', ?, ?)
                """,
                (
                    f"agent_memory_chunk_{uuid.uuid4().hex}",
                    self.project_id,
                    self.agent_id,
                    memory_id,
                    chunk_index,
                    chunk,
                    chunk.casefold(),
                    content_fingerprint,
                    _canonical(_memory_vector(chunk)),
                    MEMORY_EMBEDDING_DIMENSIONS,
                    created_at,
                ),
            )

    def _assert_working_path(self) -> None:
        if self.memory_root.is_symlink() or self.working_path.is_symlink():
            raise AgentMemoryError("Agent working memory path cannot be a symlink")
        try:
            self.working_path.resolve(strict=False).relative_to(self.memory_root.resolve())
        except ValueError as exc:
            raise AgentMemoryError("Agent working memory path escaped its memory root") from exc

    def _write_working_file(self, content: str) -> None:
        self._assert_working_path()
        self.memory_root.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=self.memory_root,
                prefix=".working.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                handle.write(content.encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.working_path)
        except OSError as exc:
            raise AgentMemoryError("Agent short-term memory could not be written atomically") from exc
        finally:
            if temporary is not None and temporary.exists():
                try:
                    temporary.unlink()
                except OSError:
                    pass

    def read_short_term(self) -> dict[str, Any]:
        with self._lock:
            self._assert_working_path()
            if not self.working_path.exists():
                return {
                    "agent_id": self.agent_id,
                    "project_id": self.project_id,
                    "path": str(self.working_path),
                    "content": "",
                    "byte_size": 0,
                    "content_fingerprint": _sha256(""),
                    "memory_revision": int(self.profile().get("memory_revision") or 0),
                    "status": "empty",
                }
            try:
                content = self.working_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise AgentMemoryError("Agent short-term memory could not be read") from exc
            clean, compacted = _compact_markdown(
                content,
                _short_term_compaction_limit(self.max_short_term_bytes),
            )
            revision = int(self.profile().get("memory_revision") or 0)
            if clean != content:
                self._write_working_file(clean)
                compacted = True
                try:
                    updated = self.story_store.bump_agent_memory_revision(
                        expected_revision=revision,
                    )
                except StoryStateError as exc:
                    raise AgentMemoryConflict(str(exc)) from exc
                revision = int(updated.get("memory_revision") or revision)
                self._record_event(
                    "short_term_compacted",
                    payload={
                        "memory_revision": revision,
                        "byte_size": len(clean.encode("utf-8")),
                    },
                )
            return {
                "agent_id": self.agent_id,
                "project_id": self.project_id,
                "path": str(self.working_path),
                "content": clean,
                "byte_size": len(clean.encode("utf-8")),
                "content_fingerprint": _sha256(clean),
                "memory_revision": revision,
                "status": "compacted" if compacted else "active",
            }

    def replace_short_term(
        self,
        content: str,
        *,
        expected_revision: int | None = None,
        source_session_id: str | None = None,
        source_turn_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            profile = self.profile()
            current_revision = int(profile.get("memory_revision") or 0)
            if expected_revision is not None and int(expected_revision) != current_revision:
                raise AgentMemoryConflict(
                    f"short-term memory revision conflict: expected {expected_revision}, current {current_revision}"
                )
            clean, compacted = _compact_markdown(
                content,
                _short_term_compaction_limit(self.max_short_term_bytes),
            )
            self._write_working_file(clean)
            try:
                updated = self.story_store.bump_agent_memory_revision(
                    expected_revision=current_revision,
                )
            except StoryStateError as exc:
                raise AgentMemoryConflict(str(exc)) from exc
            result = {
                "agent_id": self.agent_id,
                "project_id": self.project_id,
                "path": str(self.working_path),
                "content": clean,
                "byte_size": len(clean.encode("utf-8")),
                "content_fingerprint": _sha256(clean),
                "memory_revision": int(updated.get("memory_revision") or 0),
                "status": "compacted" if compacted else "active",
            }
            self._record_event(
                "short_term_replaced",
                payload={
                    "memory_revision": result["memory_revision"],
                    "byte_size": result["byte_size"],
                    "compacted": compacted,
                    "source_session_id": str(source_session_id or "")[:200],
                    "source_turn_id": str(source_turn_id or "")[:200],
                },
            )
            return result

    def append_short_term(
        self,
        heading: str,
        content: str,
        *,
        expected_revision: int | None = None,
        source_session_id: str | None = None,
        source_turn_id: str | None = None,
    ) -> dict[str, Any]:
        normalized_heading = str(heading or "").strip().lstrip("#").strip()
        if not normalized_heading:
            raise AgentMemoryError("short-term memory heading is required")
        current = self.read_short_term()
        section = f"## {normalized_heading}\n\n{_sanitize_memory_markdown(content)}"
        combined = "\n\n".join(item for item in (current["content"], section) if item)
        return self.replace_short_term(
            combined,
            expected_revision=expected_revision if expected_revision is not None else current["memory_revision"],
            source_session_id=source_session_id,
            source_turn_id=source_turn_id,
        )

    def record_turn_summary(
        self,
        *,
        prompt: str,
        assistant_text: str,
        source_session_id: str,
        source_turn_id: str,
    ) -> dict[str, Any]:
        """Compatibility shim that writes only to the owning session summary."""

        clean_session_id = str(source_session_id or "").strip()
        clean_turn_id = str(source_turn_id or "").strip()
        if not clean_session_id or not clean_turn_id:
            raise AgentMemoryError("source session and turn are required for a turn summary")
        from .agent_history import deterministic_session_summary
        from .agent_store import AgentStore

        store = AgentStore(self.story_store)
        turn = store.get_turn(clean_turn_id)
        if turn is None or str(turn.get("session_id") or "") != clean_session_id:
            raise AgentMemoryError("summary source turn does not belong to the source session")
        context = turn.get("context") if isinstance(turn.get("context"), Mapping) else {}
        return store.record_session_summary(
            clean_session_id,
            summary=deterministic_session_summary(prompt, assistant_text),
            source_turn_id=clean_turn_id,
            scope_fingerprint=str(context.get("policy_fingerprint") or ""),
        )

    @staticmethod
    def _memory_row(row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["source_refs"] = _json(item.pop("source_refs_json", "[]"), [])
        return item

    def _validate_kind(self, kind: str) -> str:
        normalized = str(kind or "").strip().casefold()
        if normalized not in MEMORY_KINDS:
            raise AgentMemoryError(f"unsupported Agent memory kind: {normalized}")
        return normalized

    def propose_long_term(
        self,
        *,
        kind: str,
        content: str,
        title: str = "",
        summary: str = "",
        confidence: float = 0.5,
        source_session_id: str | None = None,
        source_turn_id: str | None = None,
        source_refs: Iterable[Mapping[str, Any]] | None = None,
        idempotency_key: str = "",
        expires_at: str | None = None,
    ) -> dict[str, Any]:
        kind = self._validate_kind(kind)
        clean = _sanitize_memory_markdown(content)
        if not clean:
            raise AgentMemoryError("Agent memory content is required")
        if len(clean) > MAX_LONG_TERM_MEMORY_CHARS:
            raise AgentMemoryLimitError("Agent long-term memory content exceeds the limit")
        try:
            confidence_value = float(confidence)
        except (TypeError, ValueError) as exc:
            raise AgentMemoryError("Agent memory confidence must be a number") from exc
        if not 0 <= confidence_value <= 1:
            raise AgentMemoryError("Agent memory confidence must be between 0 and 1")
        references: list[dict[str, Any]] = []
        for reference in (source_refs or []):
            if not isinstance(reference, Mapping):
                continue
            clean_reference: dict[str, Any] = {}
            for key, value in reference.items():
                clean_key = str(key or "").strip()[:200]
                if not clean_key:
                    continue
                if isinstance(value, (str, int, float, bool)) or value is None:
                    clean_reference[clean_key] = (
                        _sanitize_memory_markdown(value)[:1_000]
                        if isinstance(value, str)
                        else value
                    )
                else:
                    clean_reference[clean_key] = _sanitize_memory_markdown(_canonical(value))[:1_000]
            references.append(clean_reference)
            if len(references) >= 32:
                break
        fingerprint = _sha256(_canonical({"kind": kind, "content": clean}))
        now = _now()
        with self._lock, self.story_store._agent_connect() as connection:
            existing = connection.execute(
                """
                SELECT * FROM agent_memory_items
                WHERE project_id = ? AND agent_id = ? AND content_fingerprint = ?
                  AND status != 'deleted'
                ORDER BY updated_at DESC LIMIT 1
                """,
                (self.project_id, self.agent_id, fingerprint),
            ).fetchone()
            if existing is not None:
                return self._memory_row(existing)  # type: ignore[return-value]
            memory_id = f"agent_memory_{uuid.uuid4().hex}"
            connection.execute(
                """
                INSERT INTO agent_memory_items
                    (id, project_id, agent_id, kind, title, content, summary, status,
                     confidence, revision, source_session_id, source_turn_id,
                     source_refs_json, content_fingerprint, created_at, updated_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'candidate', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    self.project_id,
                    self.agent_id,
                    kind,
                    _sanitize_memory_markdown(title)[:240],
                    clean,
                    _sanitize_memory_markdown(summary)[:2_000],
                    confidence_value,
                    1,
                    str(source_session_id or "").strip()[:200] or None,
                    str(source_turn_id or "").strip()[:200] or None,
                    _canonical(references),
                    fingerprint,
                    now,
                    now,
                    expires_at,
                ),
            )
            self._insert_memory_chunks(
                connection,
                memory_id=memory_id,
                content=clean,
                content_fingerprint=fingerprint,
                created_at=now,
            )
            row = connection.execute(
                "SELECT * FROM agent_memory_items WHERE id = ? AND project_id = ?",
                (memory_id, self.project_id),
            ).fetchone()
        self._record_event(
            "long_term_proposed",
            memory_id=memory_id,
            payload={"kind": kind, "confidence": confidence_value},
            idempotency_key=idempotency_key,
        )
        return self._memory_row(row)  # type: ignore[return-value]

    def get_long_term(self, memory_id: str) -> dict[str, Any] | None:
        with self.story_store._agent_connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_memory_items WHERE id = ? AND project_id = ? AND agent_id = ?",
                (str(memory_id or "").strip(), self.project_id, self.agent_id),
            ).fetchone()
        return self._memory_row(row)

    def list_long_term(
        self,
        *,
        status: str | None = "active",
        kind: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if status is not None and status not in MEMORY_STATUSES:
            raise AgentMemoryError(f"unsupported Agent memory status: {status}")
        if kind is not None:
            kind = self._validate_kind(kind)
        bounded_limit = max(1, min(int(limit), MAX_MEMORY_SEARCH_RESULTS))
        clauses = ["project_id = ?", "agent_id = ?"]
        values: list[Any] = [self.project_id, self.agent_id]
        if status is not None:
            clauses.append("status = ?")
            values.append(status)
        if kind is not None:
            clauses.append("kind = ?")
            values.append(kind)
        with self.story_store._agent_connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM agent_memory_items WHERE {' AND '.join(clauses)} "
                "ORDER BY updated_at DESC, id DESC LIMIT ?",
                (*values, bounded_limit),
            ).fetchall()
        return [self._memory_row(row) for row in rows]  # type: ignore[list-item]

    def _active_conflict_exists(self, memory: Mapping[str, Any]) -> bool:
        if str(memory.get("kind") or "") not in EXCLUSIVE_MEMORY_KINDS:
            return False
        with self.story_store._agent_connect() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM agent_memory_items
                WHERE project_id = ? AND agent_id = ? AND kind = ? AND status = 'active' AND id != ?
                LIMIT 1
                """,
                (self.project_id, self.agent_id, memory["kind"], memory["id"]),
            ).fetchone()
        return row is not None

    def activate_long_term(self, memory_id: str, *, expected_revision: int) -> dict[str, Any]:
        with self._lock:
            current = self.get_long_term(memory_id)
            if current is None:
                raise AgentMemoryError("Agent memory not found")
            if int(current.get("revision") or 0) != int(expected_revision):
                raise AgentMemoryConflict(
                    f"Agent memory revision conflict: expected {expected_revision}, current {current.get('revision')}"
                )
            if current.get("status") == "active":
                return current
            if current.get("status") != "candidate":
                raise AgentMemoryConflict("only candidate memory can be activated")
            if self._active_conflict_exists(current):
                raise AgentMemoryConflict(
                    f"Agent memory conflict: an active {current['kind']} memory already exists"
                )
            agent_profile = self.story_store.get_agent_profile()
            agent_revision = int(agent_profile.get("memory_revision") or 0)
            now = _now()
            with self.story_store._agent_connect() as connection:
                cursor = connection.execute(
                    """
                    UPDATE agent_memory_items
                    SET status = 'active', revision = revision + 1, updated_at = ?
                    WHERE id = ? AND project_id = ? AND agent_id = ?
                      AND status = 'candidate' AND revision = ?
                    """,
                    (now, memory_id, self.project_id, self.agent_id, int(expected_revision)),
                )
                if cursor.rowcount != 1:
                    raise AgentMemoryConflict("Agent memory changed before activation")
                revision_cursor = connection.execute(
                    """
                    UPDATE agent_profiles
                    SET memory_revision = ?, updated_at = ?
                    WHERE id = ? AND project_id = ? AND memory_revision = ?
                    """,
                    (
                        agent_revision + 1,
                        now,
                        agent_profile["id"],
                        self.project_id,
                        agent_revision,
                    ),
                )
                if revision_cursor.rowcount != 1:
                    raise AgentMemoryConflict("Agent memory revision changed before activation")
            self._record_event("long_term_activated", memory_id=memory_id)
            return self.get_long_term(memory_id)  # type: ignore[return-value]

    def delete_long_term(self, memory_id: str, *, expected_revision: int) -> dict[str, Any]:
        with self._lock:
            current = self.get_long_term(memory_id)
            if current is None:
                raise AgentMemoryError("Agent memory not found")
            if int(current.get("revision") or 0) != int(expected_revision):
                raise AgentMemoryConflict("Agent memory changed before deletion")
            agent_profile = self.story_store.get_agent_profile()
            agent_revision = int(agent_profile.get("memory_revision") or 0)
            now = _now()
            with self.story_store._agent_connect() as connection:
                cursor = connection.execute(
                    """
                    UPDATE agent_memory_items
                    SET status = 'deleted', revision = revision + 1, updated_at = ?
                    WHERE id = ? AND project_id = ? AND agent_id = ? AND revision = ?
                    """,
                    (now, memory_id, self.project_id, self.agent_id, int(expected_revision)),
                )
                if cursor.rowcount != 1:
                    raise AgentMemoryConflict("Agent memory changed before deletion")
                revision_cursor = connection.execute(
                    """
                    UPDATE agent_profiles
                    SET memory_revision = ?, updated_at = ?
                    WHERE id = ? AND project_id = ? AND memory_revision = ?
                    """,
                    (
                        agent_revision + 1,
                        now,
                        agent_profile["id"],
                        self.project_id,
                        agent_revision,
                    ),
                )
                if revision_cursor.rowcount != 1:
                    raise AgentMemoryConflict("Agent memory revision changed before deletion")
            self._record_event("long_term_deleted", memory_id=memory_id)
            return self.get_long_term(memory_id)  # type: ignore[return-value]

    def search(self, query: str, *, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        """按融合分数排好的长期记忆，取第 `offset` 格往后的 `limit` 条。

        `offset` 是给"先判范围再截断"那条链往下走的：本回合读不到的那几条不许占掉可给那几条的名额。
        排序是 `score` 倒排 + 稳定排序（同分保持 `list_long_term` 的顺序），所以同一趟里翻页不重不漏。
        """
        if not isinstance(offset, int) or offset < 0:
            raise AgentMemoryError("offset must be a non-negative integer")
        needle = str(query or "").strip().casefold()
        results = self.list_long_term(status="active", limit=MAX_MEMORY_SEARCH_RESULTS)
        if not results:
            # Chunks only score active memories. Avoid hashing the query and
            # reading the chunk table when there is nothing to rank.
            return []
        query_terms = set(_WORD_RE.findall(needle))
        query_vector = _memory_vector(needle) if needle else []
        now = datetime.now(timezone.utc)
        with self.story_store._agent_connect() as connection:
            chunk_rows = connection.execute(
                """
                SELECT memory_id, embedding_json
                FROM agent_memory_chunks
                WHERE project_id = ? AND agent_id = ?
                ORDER BY chunk_index ASC
                """,
                (self.project_id, self.agent_id),
            ).fetchall()
        vectors_by_memory: dict[str, list[list[float]]] = {}
        for row in chunk_rows:
            vector = _json(row["embedding_json"], [])
            if isinstance(vector, list) and vector and all(isinstance(value, (int, float)) for value in vector):
                vectors_by_memory.setdefault(str(row["memory_id"]), []).append(
                    [float(value) for value in vector]
                )

        ranked: list[dict[str, Any]] = []
        for item in results:
            haystack = " ".join(
                str(item.get(key) or "") for key in ("title", "content", "summary")
            ).casefold()
            terms = set(_WORD_RE.findall(haystack))
            exact = 1.0 if needle and needle in haystack else 0.0
            overlap = len(query_terms & terms) / max(1, len(query_terms)) if needle else 0.0
            lexical_score = min(1.0, exact * 0.7 + overlap * 0.3)
            dense_score = 0.0
            if query_vector:
                dense_score = max(
                    (_cosine(query_vector, vector) for vector in vectors_by_memory.get(str(item["id"]), [])),
                    default=0.0,
                )
                dense_score = max(0.0, min(1.0, dense_score))
            try:
                updated_at = datetime.fromisoformat(str(item.get("updated_at") or "").replace("Z", "+00:00"))
                if updated_at.tzinfo is None:
                    updated_at = updated_at.replace(tzinfo=timezone.utc)
                age_days = max(0.0, (now - updated_at).total_seconds() / 86_400)
            except (TypeError, ValueError):
                age_days = 3650.0
            recency_score = 1.0 / (1.0 + age_days / 30.0)
            if needle:
                # Require either a lexical hit or a meaningful dense hit; the
                # dense path lets related wording work without making every
                # memory appear for every query.
                if lexical_score <= 0 and dense_score < 0.25:
                    continue
                score = lexical_score * 0.55 + dense_score * 0.35 + recency_score * 0.10
                channel = "hybrid"
            else:
                score = recency_score
                channel = "recency"
            ranked.append(
                {
                    **item,
                    "score": round(score, 6),
                    "retrieval_channel": channel,
                    "retrieval_trace": {
                        "lexical_score": round(lexical_score, 6),
                        "dense_score": round(dense_score, 6),
                        "recency_score": round(recency_score, 6),
                        "fused_score": round(score, 6),
                    },
                }
            )
        ranked.sort(key=lambda item: float(item.get("score") or 0), reverse=True)
        results = ranked
        return results[offset : offset + max(1, min(int(limit), MAX_MEMORY_SEARCH_RESULTS))]

    def context_source_count(
        self,
        query: str = "",
        *,
        limit: int = 8,
        include_working_memory: bool = False,
    ) -> int:
        """Count eligible sources without reading shared working memory by default."""

        has_working_memory = False
        if include_working_memory:
            with self._lock:
                self._assert_working_path()
                try:
                    with self.working_path.open("r", encoding="utf-8") as handle:
                        for line in handle:
                            if line.replace("\x00", "").strip():
                                has_working_memory = True
                                break
                except FileNotFoundError:
                    pass
                except (OSError, UnicodeError) as exc:
                    raise AgentMemoryError("Agent short-term memory could not be read") from exc
        return int(has_working_memory) + len(self.search(query, limit=limit))

    def context_sources(
        self,
        query: str = "",
        *,
        limit: int = 8,
        include_working_memory: bool = False,
    ) -> list[dict[str, Any]]:
        """Return active project memory; shared working.md requires an explicit opt-in."""

        sources: list[dict[str, Any]] = []
        short = self.read_short_term() if include_working_memory else {}
        if short.get("content"):
            sources.append(
                {
                    "source_id": f"agent-memory:working:{self.agent_id}",
                    "type": "agent_short_term_memory",
                    "memory_kind": "working",
                    "summary": "",
                    "label": "Agent 工作记忆",
                    "path": SHORT_TERM_MEMORY_RELATIVE_PATH,
                    "locator": "working.md",
                    "status": "active",
                    "priority": 58,
                    "reason": "显式选择的旧项目共享工作记忆",
                    "project_id": self.project_id,
                    "agent_id": self.agent_id,
                    "excerpt": str(short["content"])[:1400],
                    "text": str(short["content"]),
                    "content_fingerprint": str(short["content_fingerprint"]),
                    "retrieval_channel": "working-memory-review",
                    "selected": False,
                    "omitted_reason": "",
                    "included_chars": 0,
                    "included_tokens": 0,
                }
            )
        for item in self.search(query, limit=limit):
            sources.append(
                {
                    "source_id": f"agent-memory:{item['id']}",
                    "type": "agent_long_term_memory",
                    "memory_kind": str(item.get("kind") or ""),
                    "label": str(item.get("title") or item.get("kind") or "Agent 记忆"),
                    "path": "",
                    "locator": str(item["id"]),
                    "status": str(item.get("status") or "active"),
                    "priority": 55,
                    "reason": "作者确认的 Agent 长期记忆",
                    "project_id": self.project_id,
                    "agent_id": self.agent_id,
                    "excerpt": str(item.get("content") or "")[:1400],
                    "text": str(item.get("content") or ""),
                    "summary": str(item.get("summary") or ""),
                    "content_fingerprint": str(item.get("content_fingerprint") or ""),
                    "retrieval_channel": str(item.get("retrieval_channel") or "lexical"),
                    "retrieval_score": item.get("score", 0),
                    "memory_id": item["id"],
                    "revision": int(item.get("revision") or 0),
                    "updated_at": str(item.get("updated_at") or ""),
                    # 这条记忆引了哪些可判记录：打包层要在**进包之前**按同一道判定裁它，
                    # 而 `search()` 之外的形状里没有别的地方带着这个信息
                    "source_refs": list(item.get("source_refs") or []),
                    "selected": False,
                    "omitted_reason": "",
                    "included_chars": 0,
                    "included_tokens": 0,
                }
            )
        return sources

    def snapshot_for_turn(
        self,
        *,
        query: str = "",
        scope_fingerprint: str,
        token_budget: int = 1_500,
        max_bytes: int = 8_192,
        candidate_sources: Iterable[Mapping[str, Any]] | None = None,
        pre_omitted: Iterable[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        """Freeze active, author-approved memory under independent token and byte caps."""

        import json

        from .context_prep import estimate_context_tokens

        token_limit = max(0, min(int(token_budget), 1_500))
        byte_limit = max(512, min(int(max_bytes), 8_192))
        candidates = (
            [dict(source) for source in candidate_sources if isinstance(source, Mapping)]
            if candidate_sources is not None
            else self.context_sources(query, limit=8, include_working_memory=False)
        )
        selected: list[dict[str, Any]] = []
        omitted: list[dict[str, Any]] = [dict(item) for item in pre_omitted if isinstance(item, Mapping)][:8]
        included_tokens = 0

        def byte_size(sources: list[dict[str, Any]], omissions: list[dict[str, Any]]) -> int:
            payload = {
                "project_id": self.project_id,
                "agent_id": self.agent_id,
                "scope_fingerprint": str(scope_fingerprint or ""),
                "sources": sources,
                "omitted": omissions,
                "budget": {
                    "token_limit": token_limit,
                    "included_tokens": sum(int(source.get("included_tokens") or 0) for source in sources),
                    "byte_limit": byte_limit,
                },
            }
            return len(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))

        for source in candidates:
            memory_id = str(source.get("memory_id") or "")
            source_id = str(source.get("source_id") or "")
            if source.get("status") != "active":
                omitted.append({"source_id": source_id, "memory_id": memory_id, "reason": "not_active"})
                continue
            text = str(source.get("text") or "")
            block = "\n".join(
                item for item in (
                    f"[{source.get('type', 'agent_memory')}] {source.get('label', 'Agent memory')}",
                    text.strip(),
                ) if item
            )
            token_count = estimate_context_tokens(block)
            base = {
                "source_id": source_id,
                "type": "agent_long_term_memory",
                "memory_id": memory_id,
                "memory_kind": str(source.get("memory_kind") or ""),
                "label": str(source.get("label") or "Agent 记忆"),
                "project_id": self.project_id,
                "agent_id": self.agent_id,
                "status": "active",
                "revision": int(source.get("revision") or 0),
                "updated_at": str(source.get("updated_at") or ""),
                "source_refs": list(source.get("source_refs") or []),
                "content_fingerprint": str(source.get("content_fingerprint") or ""),
                "text": text,
                "selected": True,
                "omitted_reason": "",
                "included_chars": len(block),
                "included_tokens": int(token_count),
            }
            if included_tokens + token_count > token_limit:
                omitted.append({"source_id": source_id, "memory_id": memory_id, "revision": base["revision"], "reason": "agent_memory_token_budget"})
                continue
            proposed = [*selected, base]
            if byte_size(proposed, omitted) > byte_limit:
                omitted.append({"source_id": source_id, "memory_id": memory_id, "revision": base["revision"], "reason": "agent_memory_byte_budget"})
                continue
            selected.append(base)
            included_tokens += int(token_count)

        snapshot: dict[str, Any] = {
            "project_id": self.project_id,
            "agent_id": self.agent_id,
            "memory_revision": int(self.profile().get("memory_revision") or 0),
            "scope_fingerprint": str(scope_fingerprint or ""),
            "sources": selected,
            "omitted": omitted,
            "budget": {
                "token_limit": token_limit,
                "included_tokens": included_tokens,
                "byte_limit": byte_limit,
                "included_bytes": byte_size(selected, omitted),
            },
        }
        snapshot["fingerprint"] = _sha256(_canonical(snapshot))
        while selected and len(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")) > byte_limit:
            removed = selected.pop()
            included_tokens -= int(removed.get("included_tokens") or 0)
            omitted.append(
                {
                    "source_id": str(removed.get("source_id") or ""),
                    "memory_id": str(removed.get("memory_id") or ""),
                    "revision": int(removed.get("revision") or 0),
                    "reason": "agent_memory_byte_budget",
                }
            )
            snapshot["sources"] = selected
            snapshot["omitted"] = omitted
            snapshot["budget"]["included_tokens"] = included_tokens
            snapshot["budget"]["included_bytes"] = byte_size(selected, omitted)
            snapshot["fingerprint"] = _sha256(_canonical({key: value for key, value in snapshot.items() if key != "fingerprint"}))
        return snapshot

    def cleanup_expired_short_term(self) -> dict[str, Any]:
        """Clear an old working file while retaining an auditable event."""

        with self._lock:
            if not self.working_path.exists():
                return {"deleted": False, "reason": "missing", "path": str(self.working_path)}
            modified = datetime.fromtimestamp(self.working_path.stat().st_mtime, tz=timezone.utc)
            if modified >= datetime.now(timezone.utc) - timedelta(days=self.short_term_ttl_days):
                return {"deleted": False, "reason": "within_ttl", "path": str(self.working_path)}
            self.working_path.unlink()
            self.story_store.bump_agent_memory_revision()
            self._record_event("short_term_expired")
            return {"deleted": True, "reason": "ttl", "path": str(self.working_path)}
