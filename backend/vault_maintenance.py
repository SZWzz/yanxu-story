"""Unified Vault Storage inspection and maintenance service (P0 + P1 + P2)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Mapping

from .agent_store import AgentStore
from .agent_store_compaction import (
    DEFAULT_KEEP_RECENT_TURNS_PER_SESSION,
    compact_agent_database,
)
from .story_backup import (
    DEFAULT_BACKUP_KEEP,
    DEFAULT_BACKUP_MAX_BYTES,
    _is_readable_backup,
    backup_directory,
    prune_story_backups,
    storage_backup_limits,
)
from .story_commit_delta import COMMIT_KEYFRAME_INTERVAL
from .story_commit_repository import compact_story_commits
from .story_state import StoryStateStore


def _resolve_target(
    target: Any,
    project_id: str | None = None,
) -> tuple[Path, str, Mapping[str, Any] | None]:
    """Resolve either an ``AppRuntime`` or a vault root path."""

    if hasattr(target, "vault_root") and hasattr(target, "config"):
        vault_root = Path(target.vault_root).expanduser().resolve()
        resolved_project = str(project_id or getattr(target, "project_id", "default"))
        return vault_root, resolved_project, target.config
    vault_root = Path(target).expanduser().resolve()
    resolved_project = str(project_id or "default")
    return vault_root, resolved_project, None


def _file_size(path: Path) -> int:
    try:
        return int(path.stat().st_size) if path.is_file() else 0
    except OSError:
        return 0


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        is not None
    )


def _inspect_backups(
    bdir: Path,
    *,
    keep: int = DEFAULT_BACKUP_KEEP,
    max_total_bytes: int = DEFAULT_BACKUP_MAX_BYTES,
) -> dict[str, Any]:
    if not bdir.is_dir():
        return {
            "directory": str(bdir),
            "file_count": 0,
            "total_bytes": 0,
            "auto_count": 0,
            "auto_bytes": 0,
            "manual_count": 0,
            "manual_bytes": 0,
            "other_count": 0,
            "other_bytes": 0,
            "keep_limit": int(keep),
            "max_total_bytes": int(max_total_bytes),
        }

    auto_count = auto_bytes = 0
    manual_count = manual_bytes = 0
    other_count = other_bytes = 0
    for entry in bdir.iterdir():
        if not entry.is_file():
            continue
        size = _file_size(entry)
        if entry.name.startswith("auto-") and entry.name.endswith(".zip"):
            auto_count += 1
            auto_bytes += size
        elif entry.name.endswith(".zip"):
            manual_count += 1
            manual_bytes += size
        else:
            other_count += 1
            other_bytes += size

    return {
        "directory": str(bdir),
        "file_count": auto_count + manual_count + other_count,
        "total_bytes": auto_bytes + manual_bytes + other_bytes,
        "auto_count": auto_count,
        "auto_bytes": auto_bytes,
        "manual_count": manual_count,
        "manual_bytes": manual_bytes,
        "other_count": other_count,
        "other_bytes": other_bytes,
        "keep_limit": int(keep),
        "max_total_bytes": int(max_total_bytes),
    }


def _simulate_prune_backups(
    bdir: Path,
    *,
    keep: int,
    max_total_bytes: int,
) -> dict[str, Any]:
    if not bdir.is_dir():
        return {
            "removed": [],
            "skipped": [],
            "kept": 0,
            "total_bytes": 0,
            "reclaimed_bytes": 0,
            "max_total_bytes": int(max_total_bytes),
        }
    candidates = sorted(
        (path for path in bdir.glob("auto-*.zip") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    keep = max(1, int(keep))
    total = sum(_file_size(path) for path in candidates)
    initial_total = total
    removed: list[str] = []
    skipped: list[str] = []
    dropped_set: set[Path] = set()

    def plan_drop(path: Path) -> None:
        nonlocal total
        if path in dropped_set:
            return
        if not _is_readable_backup(path):
            skipped.append(path.name)
            return
        total -= _file_size(path)
        dropped_set.add(path)
        removed.append(path.name)

    for path in reversed(candidates[keep:]):
        plan_drop(path)
    for path in reversed(candidates[1:]):
        if total <= max_total_bytes:
            break
        plan_drop(path)

    return {
        "removed": removed,
        "skipped": skipped,
        "kept": len(candidates) - len(dropped_set),
        "total_bytes": total,
        "reclaimed_bytes": max(0, initial_total - total),
        "max_total_bytes": int(max_total_bytes),
    }


def _inspect_story_commits(db_path: Path, project_id: str | None = None) -> dict[str, Any]:
    if not db_path.is_file():
        return {
            "file_size_bytes": 0,
            "wal_size_bytes": 0,
            "total_count": 0,
            "total_blob_bytes": 0,
            "by_encoding": {},
        }
    wal_size = _file_size(db_path.with_name(db_path.name + "-wal"))
    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=15)
    try:
        if not _table_exists(connection, "story_commits"):
            return {
                "file_size_bytes": _file_size(db_path),
                "wal_size_bytes": wal_size,
                "total_count": 0,
                "total_blob_bytes": 0,
                "by_encoding": {},
            }
        where = " WHERE project_id = ?" if project_id is not None else ""
        params = (project_id,) if project_id is not None else ()
        rows = connection.execute(
            f"""SELECT COALESCE(snapshot_encoding, 'json'),
                       COUNT(*),
                       COALESCE(SUM(length(snapshot_json)), 0)
                FROM story_commits{where}
                GROUP BY COALESCE(snapshot_encoding, 'json')""",
            params,
        ).fetchall()
    finally:
        connection.close()

    by_encoding: dict[str, dict[str, int]] = {}
    total_count = 0
    total_blob_bytes = 0
    for enc, count, blob_bytes in rows:
        enc_key = str(enc)
        c_val = int(count or 0)
        b_val = int(blob_bytes or 0)
        by_encoding[enc_key] = {"count": c_val, "bytes": b_val}
        total_count += c_val
        total_blob_bytes += b_val

    return {
        "file_size_bytes": _file_size(db_path),
        "wal_size_bytes": wal_size,
        "total_count": total_count,
        "total_blob_bytes": total_blob_bytes,
        "by_encoding": by_encoding,
    }


def _inspect_agent_db(db_path: Path, project_id: str | None = None) -> dict[str, Any]:
    if not db_path.is_file():
        return {
            "file_size_bytes": 0,
            "wal_size_bytes": 0,
            "delta_event_count": 0,
            "tables": {},
        }
    wal_size = _file_size(db_path.with_name(db_path.name + "-wal"))
    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=15)
    try:
        where = " WHERE project_id = ?" if project_id is not None else ""
        params = (project_id,) if project_id is not None else ()
        tables: dict[str, int] = {}
        for table in (
            "agent_v2_sessions",
            "agent_v2_turns",
            "agent_v2_attempts",
            "agent_v2_events",
            "agent_v2_checkpoints",
            "agent_v2_transcript_entries",
            "agent_v2_transcript_chunks",
        ):
            if _table_exists(connection, table):
                tables[table] = int(
                    connection.execute(f"SELECT COUNT(*) FROM {table}{where}", params).fetchone()[0]
                )
        delta_count = 0
        if _table_exists(connection, "agent_v2_events"):
            delta_count = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM agent_v2_events{where}"
                    + (" AND" if where else " WHERE")
                    + " type = 'assistant_message_delta'",
                    params,
                ).fetchone()[0]
            )
    finally:
        connection.close()

    return {
        "file_size_bytes": _file_size(db_path),
        "wal_size_bytes": wal_size,
        "delta_event_count": delta_count,
        "tables": tables,
    }


def _total_tracked_bytes(snapshot: Mapping[str, Any]) -> int:
    return (
        int(snapshot["backups"]["total_bytes"])
        + int(snapshot["agent"]["file_size_bytes"])
        + int(snapshot["commits"]["file_size_bytes"])
    )


def inspect_vault_storage(
    target: Any,
    project_id: str | None = None,
    *,
    all_projects: bool = False,
) -> dict[str, Any]:
    """Read-only report of vault storage usage across backups, agent DB, and commits."""

    vault_root, resolved_project, config = _resolve_target(target, project_id)
    keep, max_bytes = storage_backup_limits(config)
    state_dir = vault_root / ".storyide"
    scope_project = None if all_projects else resolved_project

    return {
        "vault_root": str(vault_root),
        "project_id": scope_project,
        "backups": _inspect_backups(state_dir / "backups", keep=keep, max_total_bytes=max_bytes),
        "agent": _inspect_agent_db(state_dir / "agent.sqlite3", project_id=scope_project),
        "commits": _inspect_story_commits(state_dir / "story.sqlite3", project_id=scope_project),
    }


def run_vault_maintenance(
    target: Any,
    project_id: str | None = None,
    *,
    prune_backups: bool = True,
    compact_agent: bool = True,
    compact_commits: bool = True,
    vacuum: bool = True,
    dry_run: bool = False,
    keep_backups: int | None = None,
    max_backup_bytes: int | None = None,
    keep_recent_turns_per_session: int = DEFAULT_KEEP_RECENT_TURNS_PER_SESSION,
    keyframe_interval: int = COMMIT_KEYFRAME_INTERVAL,
    all_projects: bool = False,
) -> dict[str, Any]:
    """Run P0 (backup prune) + P1 (agent compaction) + P2 (commit delta repack)."""

    vault_root, resolved_project, config = _resolve_target(target, project_id)
    cfg_keep, cfg_max_bytes = storage_backup_limits(config)
    keep = cfg_keep if keep_backups is None else max(1, int(keep_backups))
    max_bytes = cfg_max_bytes if max_backup_bytes is None else max(0, int(max_backup_bytes))

    store = StoryStateStore(vault_root, project_id=resolved_project)
    before = inspect_vault_storage(target, resolved_project, all_projects=all_projects)

    report: dict[str, Any] = {
        "dry_run": bool(dry_run),
        "vault_root": str(vault_root),
        "project_id": None if all_projects else resolved_project,
        "before": before,
        "backups": None,
        "agent": None,
        "commits": None,
    }

    if prune_backups:
        bdir = backup_directory(store, vault_root)
        if dry_run:
            report["backups"] = _simulate_prune_backups(bdir, keep=keep, max_total_bytes=max_bytes)
        else:
            bytes_before = _inspect_backups(bdir, keep=keep, max_total_bytes=max_bytes)["total_bytes"]
            res = prune_story_backups(store, vault_root, keep=keep, max_total_bytes=max_bytes)
            bytes_after = _inspect_backups(bdir, keep=keep, max_total_bytes=max_bytes)["total_bytes"]
            res["reclaimed_bytes"] = max(0, bytes_before - bytes_after)
            report["backups"] = res

    if compact_agent and store.agent_db_path.is_file():
        agent_store = AgentStore(store)
        report["agent"] = compact_agent_database(
            agent_store,
            keep_recent_turns_per_session=keep_recent_turns_per_session,
            compress_transcripts=True,
            vacuum=vacuum,
            dry_run=dry_run,
            all_projects=all_projects,
        )

    if compact_commits and store.db_path.is_file():
        if all_projects:
            with store._connect() as connection:  # noqa: SLF001 - discover all projects in vault
                project_ids = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT DISTINCT project_id FROM story_commits ORDER BY project_id"
                    ).fetchall()
                ]
            if not project_ids:
                project_ids = [resolved_project]
            combined: dict[str, Any] = {
                "dry_run": bool(dry_run),
                "projects": {},
                "converted_count": 0,
                "verified_count": 0,
                "keyframe_count": 0,
                "delta_count": 0,
                "bytes_before": 0,
                "bytes_after": 0,
            }
            for idx, pid in enumerate(project_ids):
                pstore = StoryStateStore(vault_root, project_id=pid)
                pres = compact_story_commits(
                    pstore,
                    keyframe_interval=keyframe_interval,
                    vacuum=(vacuum and idx == len(project_ids) - 1),
                    dry_run=dry_run,
                )
                combined["projects"][pid] = pres
                for field in ("converted_count", "verified_count", "keyframe_count", "delta_count", "bytes_before", "bytes_after"):
                    combined[field] += int(pres.get(field) or 0)
            combined["reclaimed_bytes"] = max(0, combined["bytes_before"] - combined["bytes_after"])
            report["commits"] = combined
        else:
            report["commits"] = compact_story_commits(
                store,
                keyframe_interval=keyframe_interval,
                vacuum=vacuum,
                dry_run=dry_run,
            )

    after = inspect_vault_storage(target, resolved_project, all_projects=all_projects)
    report["after"] = after
    report["reclaimed_bytes"] = max(0, _total_tracked_bytes(before) - _total_tracked_bytes(after))
    return report
