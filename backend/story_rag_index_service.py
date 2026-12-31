"""The file-diff and refresh owner for the rebuildable RAG index (SV05).

This module decides *what changed* by comparing file metadata against the stored
document stamps, reads only the changed files, and stages them through the
repository.  It never writes SQL itself and never decides which sources are
allowed — that belongs to the caller (the retrieval/context owner) and to the
repository.

Two budgets matter here:

* a **metadata quick path** for warm queries: unchanged files are recognised by
  ``size``/``mtime_ns``/``ctime_ns`` and are never opened, so a warm query does
  not read the whole library;
* an **inline budget** for anything embedded during a query (8 files / 64 chunks /
  80 000 characters, embedding batches capped at 16 chunks).  If the pending work
  is larger, the bounded part is staged and the rest is reported as
  ``refresh_required`` — never silently truncated and then called ready.  A full
  rebuild belongs to an explicit author refresh (SV06).

A periodic *deep* reconcile (target 300 s, only ever triggered by a later
retrieval call, never by a background timer) re-reads and re-hashes everything,
so even a file whose size and timestamps were restored is caught.
"""

from __future__ import annotations

import hashlib
import math
import os
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping, Sequence

from .story_rag_index_contracts import (
    EmbeddingSpec,
    SourceStamp,
    config_id,
    encode_vector,
    notes_root_key,
    vector_space_id,
)
from .story_rag_index_repository import RagIndexRepository
from .story_rule_documents import agent_visible_story_rule_content
from .story_state import StoryStateStore
from .utils import validate_path_security

INLINE_MAX_FILES = 8
INLINE_MAX_CHUNKS = 64
INLINE_MAX_CHARS = 80_000
EMBED_BATCH_SIZE = 16
DEEP_RECONCILE_SECONDS = 300.0
EMPTY_CONTENT_HASH = hashlib.sha256(b"").hexdigest()
MAX_REPORTED_ERRORS = 20
MAX_REFRESH_PASSES = 200

# Process-local depth-check clock: the first reconcile in a process is deep, then
# every DEEP_RECONCILE_SECONDS.  Never a background timer.
_deep_checked_at: dict[tuple[str, str, str], float] = {}


@dataclass(frozen=True)
class NoteScan:
    """One query's complete metadata manifest, never cached across queries."""

    root: Path
    metadata: Mapping[str, os.stat_result | None]
    failed_prefixes: tuple[str, ...] = ()

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(self.metadata)


def _note_path_sort_key(path: str) -> tuple[str, ...]:
    # Match pathlib ordering, including Windows case folding and path components.
    return tuple((path.lower() if os.name == "nt" else path).split("/"))


def scan_notes(root: Path) -> NoteScan:
    """Collect paths and stat together, resolving directory/link boundaries.

    Ordinary entries inherit membership from their actually resolved parent;
    they are not checked by a string-prefix approximation. File symlinks and
    Windows reparse points still require actual target containment. Directory
    symlinks are not traversed, matching rglob; internal junctions are retained.
    """

    resolved = Path(root).expanduser().resolve()
    found: dict[str, os.stat_result | None] = {}
    failed: list[str] = []
    if not resolved.exists():
        return NoteScan(resolved, MappingProxyType(found))

    def visit(directory: Path, prefix: str, ancestors: frozenset[Path]) -> None:
        try:
            scan_directory(directory, prefix, ancestors)
        except (OSError, RuntimeError):
            # An unobserved subtree is not evidence that its documents were deleted.
            failed.append(prefix.rstrip("/"))

    def scan_directory(directory: Path, prefix: str, ancestors: frozenset[Path]) -> None:
        actual = directory.resolve()
        try:
            actual.relative_to(resolved)
        except ValueError:
            return
        if actual in ancestors:  # junction cycles must not recurse forever
            return
        ancestors = ancestors | {actual}
        with os.scandir(actual) as entries:
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                relative = prefix + entry.name
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    failed.append(relative)
                    if entry.name.lower().endswith(".md"):
                        found[relative] = None
                    continue
                link = stat.S_ISLNK(info.st_mode)
                reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
                target = Path(entry.path)
                if link or reparse:
                    try:
                        target = target.resolve()
                        target.relative_to(resolved)
                    except (OSError, RuntimeError):
                        if stat.S_ISDIR(info.st_mode):
                            failed.append(relative)
                        continue
                    except ValueError:
                        continue
                    if link and target.is_dir():
                        continue
                    try:
                        info = entry.stat(follow_symlinks=True)
                    except OSError:
                        # Broken file links were not sources in the rglob walker.
                        if stat.S_ISDIR(info.st_mode):
                            failed.append(relative)
                        continue
                if stat.S_ISDIR(info.st_mode):
                    visit(target, relative + "/", ancestors)
                elif stat.S_ISREG(info.st_mode) and (
                    entry.name.lower().endswith(".md") if os.name == "nt" else entry.name.endswith(".md")
                ):
                    found[relative] = info

    visit(resolved, "", frozenset())
    ordered = sorted(found.items(), key=lambda item: _note_path_sort_key(item[0]))
    return NoteScan(resolved, MappingProxyType(dict(ordered)), tuple(sorted(set(failed))))


def walk_notes(root: Path) -> list[str]:
    """Compatibility path listing over the same secure scanner."""

    return list(scan_notes(root).paths)


def chunk_text(content: str, *, size: int, overlap: int) -> list[str]:
    """The existing chunking rule, kept identical to ``story_rag._note_chunks``."""

    if not content:
        return []
    parts: list[str] = []
    start = 0
    while start < len(content):
        parts.append(content[start:start + size])
        if start + size >= len(content):
            break
        start += size - overlap
    return parts


def corpus_idf(
    texts: Sequence[str],
    tokenize: Callable[[str], set[str]],
) -> dict[str, float]:
    """这一代语料上的 IDF：token 出现在越少的 chunk 里，权重越高。

    本地哈希向量没有 IDF 时，`的`/`一` 这类出现在几乎每个 chunk 里的 bigram
    会主导方向，任意两段的余弦都被抬到 0.5 上下，稠密通道就分不出东西了。
    """

    frequency: dict[str, int] = {}
    for text in texts:
        for token in set(tokenize(text)):
            frequency[token] = frequency.get(token, 0) + 1
    total = len(texts)
    return {
        token: math.log((total + 1) / (count + 1)) + 1.0
        for token, count in frequency.items()
    }


class RagIndexService:
    """Reconcile files against one project index generation."""

    def __init__(
        self,
        store: StoryStateStore,
        *,
        embed_texts: Callable[
            [Sequence[str], Mapping[str, float] | None],
            tuple[list[tuple[float, ...]], str],
        ],
        read_spec: Callable[[], EmbeddingSpec],
        tokenize: Callable[[str], set[str]],
    ) -> None:
        self.store = store
        self.embed_texts = embed_texts
        self.read_spec = read_spec
        self.tokenize = tokenize

    # ------------------------------------------------------------ invalidation
    def invalidate_paths(self, notes_root: str | Path, paths: Sequence[str | Path]) -> int:
        """Mark stored documents dirty after a successful author write (best effort)."""

        root = Path(notes_root).expanduser().resolve()
        relatives = []
        for path in paths:
            candidate = Path(path)
            if candidate.is_absolute():
                try:
                    candidate = candidate.relative_to(root)
                except ValueError:
                    continue
            relatives.append(candidate.as_posix())
        return RagIndexRepository(self.store).mark_dirty(relatives)

    def invalidate_prefix(self, notes_root: str | Path, prefix: str | Path) -> int:
        root = Path(notes_root).expanduser().resolve()
        candidate = Path(prefix)
        if candidate.is_absolute():
            try:
                candidate = candidate.relative_to(root)
            except ValueError:
                return 0
        return RagIndexRepository(self.store).mark_dirty_prefix(candidate.as_posix())

    # --------------------------------------------------------------- reconcile
    def _deep_due(self, root_key: str) -> bool:
        key = (str(self.store.db_path), self.store.project_id, root_key)
        now = time.monotonic()
        last = _deep_checked_at.get(key)
        if last is None or now - last >= DEEP_RECONCILE_SECONDS:
            _deep_checked_at[key] = now
            return True
        return False

    def _resolve_target(self, repo: RagIndexRepository, status: dict[str, Any], spec: EmbeddingSpec):
        """Which generation may be written to, and its identity."""

        if not (status["root_matches"] and status["config_matches"]):
            return "new", None, None, None, {}
        stored_dimensions = int(status["dimensions"]) if status["dimensions"] is not None else None
        stored_space = status["space_id"]
        if stored_dimensions is None or stored_space != vector_space_id(spec, stored_dimensions):
            return "new", None, None, None, {}
        building = status["building_generation"]
        if building:
            return "building", str(building), str(stored_space), stored_dimensions, repo.document_stamps(str(building))
        active = status["active_generation"]
        if active:
            return "active", str(active), str(stored_space), stored_dimensions, repo.document_stamps(str(active))
        return "new", None, None, None, {}

    def ensure_current(
        self, notes_root: str | Path, *, allowed_paths: Sequence[str] | None = None,
        allow_remote: bool = True, full: bool = False,
        snapshot: NoteScan | None = None,
    ) -> dict[str, Any]:
        """Bring the index up to date within the inline budget (query-time entry)."""

        return self._reconcile(
            notes_root, allowed_paths=allowed_paths, allow_remote=allow_remote,
            deep=bool(full), publish=True, budget_enabled=not full,
            snapshot=snapshot,
        )

    def _reconcile(
        self, notes_root: str | Path, *, allowed_paths: Sequence[str] | None = None,
        allow_remote: bool = True, deep: bool = False, publish: bool = True,
        budget_enabled: bool = True,
        snapshot: NoteScan | None = None,
    ) -> dict[str, Any]:
        """Bring the index up to date with the files on disk, within the inline budget."""

        started = time.perf_counter()
        root = Path(notes_root).expanduser().resolve()
        repo = RagIndexRepository(self.store)
        repo.ensure_schema()
        spec = self.read_spec()
        config = config_id(spec)
        root_key = notes_root_key(root)
        status = repo.read_status(root_key, config)
        revision = int(status["revision"])
        is_remote = str(spec.provider or "") != "builtin-local"

        snapshot = scan_notes(root) if snapshot is None else snapshot
        if snapshot.root != root:
            raise ValueError("metadata snapshot belongs to another notes root")
        mode, generation, space, dimensions, stamps = self._resolve_target(repo, status, spec)
        unobserved = {
            path for path in stamps
            if path not in snapshot.metadata and any(
                not prefix or path.startswith(prefix + "/") for prefix in snapshot.failed_prefixes
            )
        }
        manifest = tuple(sorted(set(snapshot.paths) | unobserved, key=_note_path_sort_key)) if unobserved else snapshot.paths
        manifest_set = set(manifest)
        if is_remote and allowed_paths is not None:
            scope = sorted({str(path) for path in allowed_paths} & manifest_set)
        else:
            scope = list(manifest)

        deep_due = self._deep_due(root_key)
        deep = bool(deep) or deep_due

        errors: list[dict[str, str]] = [
            {"path": prefix or ".", "reason": "scan_failed"} for prefix in snapshot.failed_prefixes
        ]
        unchanged = 0
        to_read: list[tuple[str, Any, bool]] = []
        for path in scope:
            if path in unobserved:
                continue
            info = snapshot.metadata[path]
            if info is None:
                errors.append({"path": path, "reason": "stat_failed"})
                continue
            stored = stamps.get(path)
            if stored is not None and stored[1] == "ready":
                stamp, _state = stored
                stamps_match = (
                    stamp.size == int(info.st_size)
                    and stamp.mtime_ns == int(info.st_mtime_ns)
                    and stamp.ctime_ns == int(info.st_ctime_ns)
                )
                if stamps_match and not deep:
                    unchanged += 1
                    continue
                to_read.append((path, info, stamps_match))
            else:
                to_read.append((path, info, False))

        pending_budget = _Budget(enabled=budget_enabled)
        refreshed: list[tuple[str, str, SourceStamp, list[str]]] = []
        refresh_required = False
        blocked_reason: str | None = None
        for path, info, stamps_match in to_read:
            if is_remote and not allow_remote:
                refresh_required = True
                blocked_reason = "remote_not_allowed"
                break
            try:
                # A directory/link may have been replaced after the scan. Recheck
                # changed/deep sources before reading or embedding their content.
                if not validate_path_security(str(root), root / path):
                    errors.append({"path": path, "reason": "path_rejected"})
                    continue
                content = (root / path).read_text(encoding="utf-8")
            except (OSError, UnicodeError, RuntimeError):
                errors.append({"path": path, "reason": "read_failed"})
                continue
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            indexed_content = agent_visible_story_rule_content(path, content)
            chunks = chunk_text(indexed_content, size=spec.chunk_size, overlap=spec.chunk_overlap)
            if not indexed_content:
                chunks = []
            stored = stamps.get(path)
            # 深度对账也要先把"内容哈希一致"这一格走完：否则第一份文件会绕过"未改就不重嵌"，
            # 把每次深对账都变成一次无谓的全量重嵌（也把坏数据"修好"，看不出查询侧该拒绝）。
            if stamps_match and stored is not None and stored[0].content_hash == content_hash:
                unchanged += 1
                continue
            if not pending_budget.fits(chunks, len(content)) and not pending_budget.is_empty:
                refresh_required = True
                blocked_reason = "inline_budget"
                break
            pending_budget.add(chunks, len(content))
            refreshed.append((
                path,
                content_hash,
                SourceStamp(
                    path=path, content_hash=content_hash, size=int(info.st_size),
                    mtime_ns=int(info.st_mtime_ns), ctime_ns=int(info.st_ctime_ns),
                ),
                chunks,
            ))

        embedded = 0
        vectors: list[tuple[float, ...]] = []
        used_provider = str(spec.provider or "builtin-local")
        if refreshed:
            texts = [text for _path, _hash, _stamp, chunks in refreshed for text in chunks]
            # 本地哈希向量按语料 IDF 加权；远端语义向量不需要（也不该）走这一步。
            idf = corpus_idf(texts, self.tokenize) if used_provider == "builtin-local" else None
            for start in range(0, len(texts), EMBED_BATCH_SIZE):
                batch_vectors, used_provider = self.embed_texts(
                    texts[start:start + EMBED_BATCH_SIZE], idf
                )
                vectors.extend(batch_vectors)
            if len(vectors) != len(texts):
                raise ValueError("embedding provider returned an invalid vector batch")
        # A new blank chapter (or an emptied one) has a stamp and no chunks.
        if vectors:
            actual = len(vectors[0])
            if dimensions is None:
                dimensions = actual
            elif dimensions != actual:
                raise ValueError(
                    f"embedding provider returned {actual} dimensions; the index space is {dimensions}"
                )

        if dimensions is None and spec.requested_dimensions:
            dimensions = int(spec.requested_dimensions)
        removed = [path for path in stamps if path not in manifest_set]

        if refreshed or removed:
            if mode == "new":
                if dimensions is None:
                    return self._summary(
                        repo, root_key, config, spec, None, None, None, 0, 0, len(manifest),
                        errors, started, refresh_required=True, deep=deep,
                        status="refreshing", blocked_reason=blocked_reason or "dimensions_unknown",
                        revision=revision,
                    )
                space = vector_space_id(spec, dimensions)
                generation = f"rag-{config[:12]}-{space[:12]}-{revision + 1}"
                repo.begin_generation(
                    generation_id=generation, root_key=root_key, config_id=config, space_id=space,
                    dimensions=dimensions, expected_revision=revision,
                )
            assert generation is not None and dimensions is not None and space is not None
            position = 0
            for path, content_hash, stamp, chunks in refreshed:
                prepared = []
                for index, text in enumerate(chunks):
                    prepared.append({
                        "chunk_index": index,
                        "chunk_start": index * (spec.chunk_size - spec.chunk_overlap),
                        "text": text,
                        "embedding_blob": encode_vector(list(vectors[position]), int(dimensions)),
                        "tokens": sorted(self.tokenize(text)),
                    })
                    position += 1
                    embedded += 1
                repo.replace_document(
                    generation_id=generation, expected_revision=revision, source=stamp, chunks=prepared
                )
            for path in removed:
                repo.remove_document(generation_id=generation, expected_revision=revision, path=path)

        publishable = (
            publish
            and mode in {"new", "building"}
            and not refresh_required
            and not errors
            and generation is not None
        )
        if publishable:
            repo.publish_generation(
                generation_id=str(generation), expected_revision=revision, expected_config_id=config,
                manifest_hash=repo.staged_manifest_hash(str(generation)),
            )
        elif mode in {"new", "building"} and generation is not None and (refresh_required or errors):
            blocked_reason = blocked_reason or ("source_errors" if errors else "inline_budget")
            refresh_required = True

        state = "ready"
        if generation is None:
            state = "empty" if not manifest and not errors else "refreshing"
        elif refresh_required or errors:
            state = "dirty" if repo.ready_document_count(str(generation)) else "refreshing"
        return self._summary(
            repo, root_key, config, spec, generation, space, dimensions, embedded,
            len(refreshed), len(manifest), errors, started, refresh_required=refresh_required,
            deep=deep, status=state, blocked_reason=blocked_reason, revision=revision,
        )

    def _summary(
        self, repo: RagIndexRepository, root_key: str, config: str, spec: EmbeddingSpec,
        generation: str | None, space: str | None, dimensions: int | None, updated_chunks: int,
        changed_documents: int, total_documents: int, errors: list[dict[str, str]], started: float,
        *, refresh_required: bool, deep: bool, status: str, blocked_reason: str | None,
        revision: int = 0,
    ) -> dict[str, Any]:
        ready = repo.ready_document_count(generation) if generation else 0
        chunks = repo.vector_count(generation) if generation else 0
        coverage = (ready / total_documents) if total_documents else 1.0
        return {
            "project_id": self.store.project_id,
            "status": status,
            "phase": status,
            "root_key": root_key,
            "config_id": config,
            "generation_id": generation,
            "space_id": space,
            "dimensions": dimensions,
            "provider": str(spec.provider or "builtin-local"),
            "chunk_count": chunks,
            "updated_chunks": updated_chunks,
            "changed_documents": changed_documents,
            "removed_documents": 0,
            "ready_documents": ready,
            "total_documents": total_documents,
            "coverage": round(coverage, 6),
            "revision": int(revision),
            "refresh_required": bool(refresh_required),
            "blocked_reason": blocked_reason,
            "deep_reconciled": bool(deep),
            "reconcile_ms": round((time.perf_counter() - started) * 1000.0, 3),
            "errors": errors[:MAX_REPORTED_ERRORS],
            "error_count": len(errors),
        }

    def refresh_batch(
        self, notes_root: str | Path, *, job_id: str, lease_token: str,
        heartbeat: Callable[[], bool],
    ) -> dict[str, Any]:
        """Job-driven full refresh: bounded passes, a heartbeat before each one.

        Staging only.  The caller publishes and settles the job in one transaction, so a
        lease that dies between the last batch and the pointer switch cannot leave a
        half-published generation.
        """

        passes = 0
        summary: dict[str, Any] | None = None
        while True:
            if not heartbeat():
                return {"status": "stale", "reason": "lease_lost", "passes": passes}
            # First pass is deep (content hashes), the rest only chase what the first missed.
            summary = self._reconcile(
                notes_root, deep=passes == 0, publish=False, budget_enabled=True,
            )
            passes += 1
            if not summary["refresh_required"]:
                break
            if passes >= MAX_REFRESH_PASSES:
                return {"status": "stale", "reason": "batch_budget_exceeded", "passes": passes}
        generation = summary.get("generation_id")
        if not generation:
            return {"status": "empty", "passes": passes, "summary": summary}
        repo = RagIndexRepository(self.store)
        return {
            "status": "staged",
            "generation_id": str(generation),
            "expected_revision": int(summary.get("revision") or 0),
            "config_id": str(summary.get("config_id") or ""),
            "root_key": str(summary.get("root_key") or ""),
            "space_id": summary.get("space_id"),
            "dimensions": summary.get("dimensions"),
            "manifest_hash": repo.staged_manifest_hash(str(generation)),
            "chunk_count": int(summary.get("chunk_count") or 0),
            "updated_chunks": int(summary.get("updated_chunks") or 0),
            "ready_documents": int(summary.get("ready_documents") or 0),
            "total_documents": int(summary.get("total_documents") or 0),
            "passes": passes,
        }


class _Budget:
    """Inline budget accounting for one reconcile pass.

    Disabled for an explicit full refresh (``full=True``): the author asking for a
    complete rebuild must be able to finish it.  Query-time reconciles stay bounded.
    """

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled
        self.files = 0
        self.chunks = 0
        self.chars = 0

    @property
    def is_empty(self) -> bool:
        return self.files == 0

    def fits(self, chunks: Sequence[str], chars: int) -> bool:
        if not self.enabled:
            return True
        return (
            self.files + 1 <= INLINE_MAX_FILES
            and self.chunks + len(chunks) <= INLINE_MAX_CHUNKS
            and self.chars + chars <= INLINE_MAX_CHARS
        )

    def add(self, chunks: Sequence[str], chars: int) -> None:
        self.files += 1
        self.chunks += len(chunks)
        self.chars += chars
