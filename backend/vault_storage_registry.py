"""Declarative registry of all SQLite storage domains inside one Yanxu vault.

Single source of truth for path resolution, connection pragmas, backup scoping,
and project-deletion cleanup across the 7 vault-level SQLite databases:
``story``, ``agent``, ``knowledge``, ``simulations``, ``goals``, ``goal_evidence``,
and ``auth``.

This module intentionally does not call ``sqlite3.connect`` directly so the
persistence-layer boundary guard stays strict.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

StorageScope = Literal["project_partitioned", "vault_private"]


@dataclass(frozen=True)
class StorageDomainSpec:
    domain_id: str
    filename: str
    scope: StorageScope
    backup_member: str | None
    wal_default: bool
    busy_timeout_ms: int
    foreign_keys: bool
    cleanup_tables: tuple[str, ...]
    description: str


STORAGE_DOMAINS: tuple[StorageDomainSpec, ...] = (
    StorageDomainSpec(
        domain_id="story",
        filename="story.sqlite3",
        scope="project_partitioned",
        backup_member="story.sqlite3",
        wal_default=True,
        busy_timeout_ms=5000,
        foreign_keys=True,
        cleanup_tables=(),
        description="Authoritative story state, commits, chapters, entities, facts, relationships, threads.",
    ),
    StorageDomainSpec(
        domain_id="agent",
        filename="agent.sqlite3",
        scope="project_partitioned",
        backup_member="agent.sqlite3",
        wal_default=True,
        busy_timeout_ms=5000,
        foreign_keys=True,
        cleanup_tables=(),
        description="Agent sessions, turns, runs, memory, and Harness control-plane tables.",
    ),
    StorageDomainSpec(
        domain_id="knowledge",
        filename="knowledge.sqlite3",
        scope="project_partitioned",
        backup_member="knowledge.sqlite3",
        wal_default=True,
        busy_timeout_ms=5000,
        foreign_keys=True,
        cleanup_tables=(),
        description="Rebuildable semantic/lexical RAG index per project.",
    ),
    StorageDomainSpec(
        domain_id="simulations",
        filename="simulations.sqlite3",
        scope="project_partitioned",
        backup_member="simulations.sqlite3",
        wal_default=True,
        busy_timeout_ms=5000,
        foreign_keys=True,
        cleanup_tables=(
            "story_simulation_bindings",
            "story_simulation_run_reservations",
            "story_simulation_meta",
            "story_custom_agents",
            "story_simulation_presets",
        ),
        description="Multi-agent simulations, group chats, custom agent metadata, and presets.",
    ),
    StorageDomainSpec(
        domain_id="goals",
        filename="goals.sqlite3",
        scope="project_partitioned",
        backup_member="goals/goals.sqlite3",
        wal_default=True,
        busy_timeout_ms=5000,
        foreign_keys=True,
        cleanup_tables=("goal_rounds", "goal_events", "goal_requests", "goal_records"),
        description="Harness goal records, rounds, requests, and lifecycle events.",
    ),
    StorageDomainSpec(
        domain_id="goal_evidence",
        filename="goal_evidence.sqlite3",
        scope="project_partitioned",
        backup_member="goals/evidence.sqlite3",
        wal_default=True,
        busy_timeout_ms=5000,
        foreign_keys=True,
        cleanup_tables=("goal_evidence",),
        description="Evidence items attached to harness goals.",
    ),
    StorageDomainSpec(
        domain_id="auth",
        filename="auth.sqlite3",
        scope="vault_private",
        backup_member=None,
        wal_default=True,
        busy_timeout_ms=5000,
        foreign_keys=True,
        cleanup_tables=(),
        description="Sessions, login throttling, and audit log (never included in project backups).",
    ),
)

_DOMAINS_BY_ID: dict[str, StorageDomainSpec] = {spec.domain_id: spec for spec in STORAGE_DOMAINS}


def get_storage_domain(domain_id: str) -> StorageDomainSpec:
    spec = _DOMAINS_BY_ID.get(domain_id)
    if spec is None:
        raise KeyError(f"unknown storage domain: {domain_id}")
    return spec


def resolve_domain_path(state_dir: str | Path, domain_id: str) -> Path:
    return Path(state_dir) / get_storage_domain(domain_id).filename


def backup_domain_pairs(*domain_ids: str) -> tuple[tuple[str, str], ...]:
    """Return ``(filename, backup_member)`` pairs for backup-enabled domains."""
    specs = (
        tuple(get_storage_domain(did) for did in domain_ids)
        if domain_ids
        else STORAGE_DOMAINS
    )
    return tuple(
        (spec.filename, spec.backup_member)
        for spec in specs
        if spec.backup_member is not None
    )


def goal_cleanup_specs() -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return ``(filename, tables)`` cleanup specs for goal-scoped databases."""
    return tuple(
        (spec.filename, spec.cleanup_tables)
        for spec in (get_storage_domain("goals"), get_storage_domain("goal_evidence"))
    )


def apply_connection_pragmas(
    connection: Any,
    domain_id: str = "story",
    *,
    enable_wal: bool = False,
) -> None:
    """Apply consistent busy_timeout, foreign_keys, and optional WAL pragmas for one storage domain."""
    spec = get_storage_domain(domain_id)
    connection.execute(f"PRAGMA busy_timeout = {int(spec.busy_timeout_ms)}")
    if spec.foreign_keys:
        connection.execute("PRAGMA foreign_keys = ON")
    if enable_wal and spec.wal_default:
        connection.execute("PRAGMA journal_mode = WAL")


def vault_storage_health(state_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Non-mutating inventory of every declared SQLite domain inside ``state_dir``."""
    base = Path(state_dir)
    report: dict[str, dict[str, Any]] = {}
    for spec in STORAGE_DOMAINS:
        path = base / spec.filename
        exists = path.is_file()
        size_bytes = 0
        if exists:
            try:
                size_bytes = path.stat().st_size
            except OSError:
                size_bytes = -1
        report[spec.domain_id] = {
            "filename": spec.filename,
            "scope": spec.scope,
            "exists": exists,
            "size_bytes": size_bytes,
            "included_in_project_backup": spec.backup_member is not None,
        }
    return report
