#!/usr/bin/env python3
"""Offline Vault Storage Compaction CLI (P0 backups + P1 agent DB + P2 commits).

Usage:
    .venv/bin/python scripts/compact_vault.py --vault /path/to/vault --dry-run
    .venv/bin/python scripts/compact_vault.py --vault /path/to/vault --apply
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.agent_store_compaction import DEFAULT_KEEP_RECENT_TURNS_PER_SESSION
from backend.story_backup import DEFAULT_BACKUP_KEEP, DEFAULT_BACKUP_MAX_BYTES
from backend.story_commit_delta import COMMIT_KEYFRAME_INTERVAL
from backend.vault_maintenance import run_vault_maintenance


def _ensure_utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _mb(byte_count: int) -> str:
    return f"{byte_count / (1024 * 1024):.2f} MB"


def _check_no_active_write_lock(vault_root: Path) -> str | None:
    """Return an error message if a live process currently holds a write lock."""

    state_dir = vault_root / ".storyide"
    for name in ("story.sqlite3", "agent.sqlite3"):
        db_path = state_dir / name
        if not db_path.is_file():
            continue
        conn = sqlite3.connect(str(db_path), timeout=1.0)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.rollback()
        except sqlite3.OperationalError as exc:
            return f"Refusing to apply compaction: {name} appears locked by an active writer ({exc}). Stop the app first."
        finally:
            conn.close()
    return None


def _print_summary(report: dict) -> None:
    mode = "DRY RUN" if report["dry_run"] else "APPLIED"
    before = report["before"]
    after = report["after"]
    print(f"=== Vault Storage Compaction ({mode}) ===")
    print(f"Vault: {report['vault_root']}")
    print(
        f"Backups:     {_mb(before['backups']['total_bytes'])} -> {_mb(after['backups']['total_bytes'])} "
        f"(auto: {before['backups']['auto_count']} -> {after['backups']['auto_count']})"
    )
    print(
        f"agent.sqlite3: {_mb(before['agent']['file_size_bytes'])} -> {_mb(after['agent']['file_size_bytes'])} "
        f"(delta events: {before['agent']['delta_event_count']} -> {after['agent']['delta_event_count']})"
    )
    print(
        f"story.sqlite3: {_mb(before['commits']['file_size_bytes'])} -> {_mb(after['commits']['file_size_bytes'])} "
        f"(commit blobs: {_mb(before['commits']['total_blob_bytes'])} -> {_mb(after['commits']['total_blob_bytes'])})"
    )
    if report.get("backups"):
        print(f"  backups removed: {len(report['backups'].get('removed', []))}, skipped: {len(report['backups'].get('skipped', []))}")
    if report.get("agent"):
        ag = report["agent"]
        print(
            f"  agent pruned: deltas={ag.get('deleted_delta_events', 0)}, "
            f"attempts={ag.get('pruned_attempts', 0)}, turns={ag.get('pruned_turns', 0)}, "
            f"checkpoints={ag.get('deleted_checkpoints', 0)}, "
            f"compressed_transcripts={ag.get('compressed_transcript_entries', 0)}"
        )
    if report.get("commits"):
        cm = report["commits"]
        print(
            f"  commits repacked: converted={cm.get('converted_count', 0)}, "
            f"keyframes={cm.get('keyframe_count', 0)}, deltas={cm.get('delta_count', 0)}, "
            f"blob_bytes={_mb(cm.get('bytes_before', 0))} -> {_mb(cm.get('bytes_after', 0))}"
        )
    print(f"Total reclaimed: {_mb(report['reclaimed_bytes'])}")


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="Compact Yanxu Story vault storage (P0-P2).")
    parser.add_argument("--vault", required=True, help="Path to the vault root directory.")
    parser.add_argument("--project-id", default=None, help="Limit compaction to one project ID (default: all).")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Inspect and estimate savings without modifying files.")
    mode.add_argument("--apply", action="store_true", help="Apply backup pruning, agent compaction, and commit repacking.")
    parser.add_argument("--keep-backups", type=int, default=DEFAULT_BACKUP_KEEP, help="Number of newest auto backups to keep.")
    parser.add_argument(
        "--max-backup-mb",
        type=float,
        default=DEFAULT_BACKUP_MAX_BYTES / (1024 * 1024),
        help="Maximum total size of auto backups in MB.",
    )
    parser.add_argument(
        "--keep-recent-turns",
        type=int,
        default=DEFAULT_KEEP_RECENT_TURNS_PER_SESSION,
        help="Recent terminal turns per session kept full for retry/regenerate.",
    )
    parser.add_argument(
        "--keyframe-interval",
        type=int,
        default=COMMIT_KEYFRAME_INTERVAL,
        help="Story commit full keyframe interval.",
    )
    parser.add_argument("--no-vacuum", action="store_true", help="Skip SQLite VACUUM.")
    parser.add_argument("--json", action="store_true", help="Output report as JSON.")
    args = parser.parse_args(argv)

    vault_root = Path(args.vault).expanduser().resolve()
    if not vault_root.is_dir():
        print(f"Vault directory not found: {vault_root}", file=sys.stderr)
        return 2

    if args.apply:
        lock_err = _check_no_active_write_lock(vault_root)
        if lock_err:
            print(lock_err, file=sys.stderr)
            return 3

    report = run_vault_maintenance(
        vault_root,
        project_id=args.project_id,
        all_projects=(args.project_id is None),
        prune_backups=True,
        compact_agent=True,
        compact_commits=True,
        vacuum=(not args.no_vacuum),
        dry_run=bool(args.dry_run),
        keep_backups=args.keep_backups,
        max_backup_bytes=int(max(0.0, args.max_backup_mb) * 1024 * 1024),
        keep_recent_turns_per_session=args.keep_recent_turns,
        keyframe_interval=args.keyframe_interval,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_summary(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
