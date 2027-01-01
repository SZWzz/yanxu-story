"""Read-only schema inspection and explicit, copy-based vault upgrades.

Diagnostics never construct a store. Migration simulation and real upgrades run only
against temporary copies; the source vault is kept as the recovery point.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from .path_safety import is_link_or_junction
from .schema_versions import AGENT_SCHEMA_VERSION
from .sqlite_support import open_readonly
from .story_state import (
    SCHEMA_NAME,
    SCHEMA_VERSION,
    StoryStateError,
    StoryStateStore,
    _schema_pending_work,
    _schema_shape,
)


class UpgradeError(ValueError):
    """An upgrade cannot safely proceed with the supplied source or target."""


#: Agent 库与 `story.sqlite3` 并列放在 `.storyide/` 下。HA04 的 dry-run 此前只模拟了 story 库：
#: 临时副本里根本没有 Agent 库，于是「旧会话的 transcript 迁移会动什么、有没有解不开的历史」
#: 一个字都报不出来。
AGENT_DATABASE_NAME = "agent.sqlite3"
_DATABASE_FILES = {
    f"{name}{suffix}"
    for name in ("story.sqlite3", AGENT_DATABASE_NAME)
    for suffix in ("", "-wal", "-shm", "-journal")
}


def _check_database_paths(root: Path) -> None:
    storage = root / ".storyide"
    if is_link_or_junction(storage) or any(is_link_or_junction(storage / name) for name in _DATABASE_FILES):
        raise UpgradeError("database storage must not be redirected by a link or junction")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _source_fingerprint(database: Path) -> str:
    """Include SQLite's WAL, which can hold committed writes not yet in the main file."""

    entries = []
    for path in (database, Path(f"{database}-wal")):
        if path.is_file():
            entries.append((path.name, path.stat().st_size, _sha256(path)))
        else:
            entries.append((path.name, None, None))
    encoded = json.dumps(entries, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _read_database_metadata(database: Path, project_id: str) -> dict[str, Any]:
    try:
        connection = open_readonly(database, timeout=5)
        try:
            check = str(connection.execute("PRAGMA quick_check").fetchone()[0])
            if check != "ok":
                return {"status": "manual_review", "reason": f"SQLite integrity check: {check}"}
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            story_name: str | None = None
            story_version: int | None = None
            if "schema_meta" in tables:
                columns = {
                    str(row[1])
                    for row in connection.execute('PRAGMA table_info("schema_meta")')
                }
                if not {"key", "value"}.issubset(columns):
                    return {"status": "manual_review", "reason": "story schema metadata is invalid"}
                values = dict(connection.execute("SELECT key, value FROM schema_meta").fetchall())
                story_name = str(values.get("schema_name") or "") or None
                raw_story_version = values.get("schema_version")
                try:
                    story_version = int(raw_story_version) if raw_story_version is not None else 0
                except (TypeError, ValueError):
                    return {"status": "manual_review", "reason": "story schema version is invalid"}
                if story_name is not None and story_name != SCHEMA_NAME:
                    return {
                        "status": "unsupported_schema",
                        "reason": f"unsupported story schema name: {story_name}",
                        "schema_name": story_name,
                        "schema_version": story_version,
                    }
                if story_version > SCHEMA_VERSION:
                    return {
                        "status": "unsupported_schema",
                        "reason": f"story schema {story_version} is newer than supported {SCHEMA_VERSION}",
                        "schema_name": story_name,
                        "schema_version": story_version,
                    }

            agent_version: int | None = None
            if "agent_v2_schema_meta" in tables:
                columns = {
                    str(row[1])
                    for row in connection.execute('PRAGMA table_info("agent_v2_schema_meta")')
                }
                if not {"id", "schema_version"}.issubset(columns):
                    return {"status": "manual_review", "reason": "Agent schema metadata is invalid"}
                row = connection.execute(
                    "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
                ).fetchone()
                if row is None:
                    return {"status": "manual_review", "reason": "Agent schema metadata is incomplete"}
                try:
                    agent_version = int(row[0])
                except (TypeError, ValueError):
                    return {"status": "manual_review", "reason": "Agent schema version is invalid"}
                if agent_version > AGENT_SCHEMA_VERSION:
                    return {
                        "status": "unsupported_schema",
                        "reason": f"Agent schema {agent_version} is newer than supported {AGENT_SCHEMA_VERSION}",
                        "schema_name": story_name,
                        "schema_version": story_version,
                        "agent_schema_version": agent_version,
                    }
            return {
                "status": "supported",
                "reason": None,
                "schema_name": story_name or SCHEMA_NAME,
                "schema_version": story_version,
                "target_schema_version": SCHEMA_VERSION,
                "agent_schema_version": agent_version,
                "target_agent_schema_version": AGENT_SCHEMA_VERSION,
                "project_id": project_id,
            }
        finally:
            connection.close()
    except (sqlite3.DatabaseError, OSError) as exc:
        return {"status": "manual_review", "reason": f"database cannot be read safely: {type(exc).__name__}: {exc}"}


def _database_signature(database: Path) -> dict[str, Any]:
    """Fingerprint schema objects and every logical row in a migration copy.

    Shape-only diffs miss constraint changes and same-count backfills. Preflight is
    an explicit maintenance command, so it pays the read cost to compare both.
    Only hashes and table names leave this helper; database contents stay private.
    """

    connection = sqlite3.connect(database)
    try:
        schema_rows = connection.execute(
            "SELECT type, name, tbl_name, COALESCE(sql, '') FROM sqlite_master "
            "WHERE type IN ('table', 'index', 'trigger', 'view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        schema_payload: list[Any] = [tuple(row) for row in schema_rows]
        tables = [
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        table_hashes: dict[str, str] = {}
        row_counts: dict[str, int] = {}
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            index_details = []
            for index_row in connection.execute(f"PRAGMA index_list({quoted})").fetchall():
                index_name = str(index_row[1])
                index_quoted = '"' + index_name.replace('"', '""') + '"'
                columns = [tuple(item) for item in connection.execute(f"PRAGMA index_xinfo({index_quoted})")]
                index_details.append((tuple(index_row), columns))
            schema_payload.append((table, [tuple(row) for row in connection.execute(f"PRAGMA table_info({quoted})")], index_details))
            digest = hashlib.sha256()
            count = 0
            for row in connection.execute(f"SELECT * FROM {quoted}"):
                values = []
                for value in row:
                    if isinstance(value, bytes):
                        values.append({"blob": value.hex()})
                    else:
                        values.append(value)
                encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                digest.update(encoded.encode("utf-8"))
                digest.update(b"\n")
                count += 1
            table_hashes[table] = digest.hexdigest()
            row_counts[table] = count
        encoded_schema = json.dumps(schema_payload, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
        return {
            "schema_sha256": hashlib.sha256(encoded_schema.encode("utf-8")).hexdigest(),
            "table_sha256": table_hashes,
            "row_counts": row_counts,
        }
    finally:
        connection.close()


def diagnose_database(vault_root: str | Path, *, project_id: str = "default") -> dict[str, Any]:
    """Inspect schema markers through SQLite read-only mode; do not construct a Store."""

    try:
        project_id = StoryStateStore._validate_project_id(project_id)
    except StoryStateError as exc:
        raise UpgradeError(str(exc)) from exc
    root = Path(vault_root).expanduser().resolve()
    database = root / ".storyide" / "story.sqlite3"
    _check_database_paths(root)
    if not database.exists():
        return {
            "status": "new_vault",
            "path": str(database),
            "project_id": project_id,
            "target_schema_version": SCHEMA_VERSION,
            "target_agent_schema_version": AGENT_SCHEMA_VERSION,
        }
    if not database.is_file():
        return {"status": "manual_review", "path": str(database), "reason": "database path is not a file"}
    details = _read_database_metadata(database, project_id)
    details["path"] = str(database)
    details["database_sha256"] = _sha256(database)
    details["source_fingerprint"] = _source_fingerprint(database)
    return details


def _agent_database(vault_root: Path) -> Path | None:
    """源 vault 里的 Agent 库；没有就当"这个版本还没有 Agent 数据"。"""

    candidate = Path(vault_root) / ".storyide" / AGENT_DATABASE_NAME
    return candidate if candidate.is_file() else None


def _agent_library_facts(database: Path, *, project_id: str) -> dict[str, Any]:
    """只读地量一份 Agent 库：schema 版本、旧会话待迁移、回合状态直方图、迁移表。

    只出计数、id 与状态，不出正文 —— 报告是拿来给人看和比对的，不是数据导出的第二条路。
    """

    connection = open_readonly(database, timeout=5)
    try:
        tables = [
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        ]
        # Agent schema 的版本不在 `PRAGMA user_version` 里（那是 0），而是 `agent_v2_schema_meta`
        # 的第 1 行：报告这一格要是读了 user_version，就会一路报"0 版本"，看着像没问题。
        schema_version: int | None = None
        if "agent_v2_schema_meta" in tables:
            row = connection.execute(
                "SELECT schema_version FROM agent_v2_schema_meta WHERE id = 1"
            ).fetchone()
            if row is not None:
                schema_version = int(row[0])
        facts: dict[str, Any] = {
            "present": True,
            "schema_version": schema_version,
            "tables": sorted(name for name in tables if name.startswith("agent_v2_")),
            "sessions_total": 0,
            "legacy_sessions_pending": 0,
            "legacy_history_incomplete": 0,
            "legacy_pending_session_ids": [],
            "turn_status_counts": {},
            "migration_rows": [],
        }
        if "agent_v2_sessions" in tables:
            row = connection.execute(
                """SELECT COUNT(1) AS total,
                          SUM(CASE WHEN COALESCE(message_history_json, '') NOT IN ('', '[]', 'null')
                                    AND COALESCE(transcript_legacy_migrated, 0) = 0
                                   THEN 1 ELSE 0 END) AS pending,
                          SUM(CASE WHEN COALESCE(transcript_legacy_incomplete, 0) = 1
                                   THEN 1 ELSE 0 END) AS incomplete
                     FROM agent_v2_sessions WHERE project_id = ?""",
                (project_id,),
            ).fetchone()
            # `open_readonly` 不装 `row_factory`：这里按下标取，别按列名（会 TypeError）。
            facts["sessions_total"] = int(row[0] or 0)
            facts["legacy_sessions_pending"] = int(row[1] or 0)
            facts["legacy_history_incomplete"] = int(row[2] or 0)
            pending_rows = connection.execute(
                """SELECT id, COALESCE(message_history_json, '') FROM agent_v2_sessions
                    WHERE project_id = ?
                      AND COALESCE(message_history_json, '') NOT IN ('', '[]', 'null')
                      AND COALESCE(transcript_legacy_migrated, 0) = 0
                    ORDER BY id LIMIT 200""",
                (project_id,),
            ).fetchall()
            facts["legacy_pending_session_ids"] = [str(item[0]) for item in pending_rows]
            # “解不开”与“解开了但按设计标 incomplete”是两件事：前者要人看（迁移只会把它
            # 标成 migrated、条数 0），后者是每一次非空旧历史都会得到的老实标记（迁移自己写下的
            # 话：“A nonempty legacy copy is therefore preserved as evidence but not falsely
            # claimed to be complete”）。报告把两者分开，免得每次演练都报“阻塞”。
            undecodable: list[str] = []
            for session_id, raw in pending_rows:
                try:
                    parsed = json.loads(str(raw))
                except (TypeError, ValueError):
                    undecodable.append(str(session_id))
                    continue
                if not isinstance(parsed, list):
                    undecodable.append(str(session_id))
            facts["legacy_undecodable_session_ids"] = undecodable
        if "agent_v2_turns" in tables:
            facts["turn_status_counts"] = {
                str(row[0]): int(row[1])
                for row in connection.execute(
                    "SELECT COALESCE(status, ''), COUNT(1) FROM agent_v2_turns WHERE project_id = ? "
                    "GROUP BY COALESCE(status, '') ORDER BY 1",
                    (project_id,),
                ).fetchall()
            }
        if "agent_db_migrations" in tables:
            facts["migration_rows"] = [
                [str(row[0]), str(row[1] or ""), str(row[2] or "")]
                for row in connection.execute(
                    "SELECT migration_key, status, source_sha256 FROM agent_db_migrations ORDER BY migration_key"
                ).fetchall()
            ]
        return facts
    finally:
        connection.close()


def _agent_preflight(
    copied_agent: Path | None,
    copied_root: Path,
    *,
    project_id: str,
    before: dict[str, Any] | None,
    signature_before: dict[str, Any] | None,
    source_sha256_before: str | None,
    source_agent: Path | None,
) -> dict[str, Any]:
    """在临时副本上跑一遍 Agent 侧的迁移，报告"会变成什么"，源库一个字节不写。

    两条硬约束与 story 侧一致：① 只动副本；② 结束前比对源库摘要，变了就报 `manual_review`
    （"跑的时候源库被人写过"本身就是要人看的事实，不能当成一次干净的演练）。
    """

    if before is None or signature_before is None or copied_agent is None:
        return {"present": False, "status": "not_present", "reason": "vault 里没有 Agent 库"}

    simulated: list[dict[str, Any]] = []
    if before["legacy_sessions_pending"]:
        from .agent_store import AgentStore

        journal = AgentStore(StoryStateStore(copied_root, project_id=project_id))
        for session_id in before["legacy_pending_session_ids"]:
            outcome = journal.migrate_legacy_transcript(session_id)
            simulated.append(
                {
                    "session_id": session_id,
                    "migrated_count": int(outcome.get("migrated_count") or 0),
                    "legacy_history_incomplete": bool(outcome.get("legacy_history_incomplete")),
                }
            )

    after = _agent_library_facts(copied_agent, project_id=project_id)
    signature_after = _database_signature(copied_agent)
    changed_tables = sorted(
        table
        for table in set(signature_before["table_sha256"]) | set(signature_after["table_sha256"])
        if signature_before["table_sha256"].get(table) != signature_after["table_sha256"].get(table)
    )
    source_sha256_after = _sha256(source_agent) if source_agent is not None else None
    blocked_reason = ""
    if source_sha256_before != source_sha256_after:
        blocked_reason = "source agent database changed while preflight was running"
    elif before["legacy_undecodable_session_ids"] or after["legacy_undecodable_session_ids"]:
        # 用 before ∪ after：模拟迁移会把该会话标成 migrated，之后它就不再出现在"待迁移"里 ——
        # 只看 after 会让"这份库里有一段解不开的旧历史"这件事在报告里消失。
        blocked_reason = "legacy_history_undecodable"
    if blocked_reason:
        status = "manual_review"
    elif (
        after["schema_version"] != before["schema_version"]
        or signature_before["schema_sha256"] != signature_after["schema_sha256"]
        or changed_tables
    ):
        status = "upgrade_required"
    else:
        status = "up_to_date"
    return {
        "present": True,
        "status": status,
        "blocked_reason": blocked_reason,
        "simulation": "completed_on_temporary_copy",
        "schema_version_expected": AGENT_SCHEMA_VERSION,
        "schema_version_before": before["schema_version"],
        "schema_version_after": after["schema_version"],
        "sessions_total": after["sessions_total"],
        "legacy_sessions_pending_before": before["legacy_sessions_pending"],
        "legacy_sessions_pending_after": after["legacy_sessions_pending"],
        "legacy_history_incomplete": after["legacy_history_incomplete"],
        "legacy_undecodable_sessions": sorted(
            set(before["legacy_undecodable_session_ids"]) | set(after["legacy_undecodable_session_ids"])
        ),
        "simulated_migrations": simulated,
        "turn_status_counts_before": before["turn_status_counts"],
        "turn_status_counts_after": after["turn_status_counts"],
        "changed_tables": changed_tables,
        "migration_rows_before": before["migration_rows"],
        "migration_rows_after": after["migration_rows"],
        "source_sha256_before": source_sha256_before,
        "source_sha256_after": source_sha256_after,
    }


def _snapshot_database(source: Path, destination: Path) -> None:
    """Make a self-contained consistent SQLite snapshot without opening source RW."""

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.tmp-{os.getpid()}")
    read_connection: sqlite3.Connection | None = None
    write_connection: sqlite3.Connection | None = None
    try:
        read_connection = open_readonly(source, timeout=5)
        write_connection = sqlite3.connect(temporary)
        read_connection.backup(write_connection)
        integrity = str(write_connection.execute("PRAGMA integrity_check").fetchone()[0])
        if integrity != "ok":
            raise UpgradeError(f"snapshot integrity check failed: {integrity}")
        # The source may use WAL. Keep a portable, single-file recovery image rather
        # than copying its journal mode into a backup that has no WAL sidecar.
        write_connection.execute("PRAGMA journal_mode = DELETE")
        write_connection.commit()
        write_connection.close()
        write_connection = None
        read_connection.close()
        read_connection = None
        os.replace(temporary, destination)
    except (sqlite3.DatabaseError, OSError) as exc:
        raise UpgradeError(f"SQLite snapshot failed: {type(exc).__name__}: {exc}") from exc
    finally:
        if read_connection is not None:
            read_connection.close()
        if write_connection is not None:
            write_connection.close()
        for leftover in (temporary, Path(f"{temporary}-wal"), Path(f"{temporary}-shm")):
            try:
                leftover.unlink()
            except FileNotFoundError:
                pass


def _migrate_database(vault_root: Path, *, project_id: str) -> dict[str, Any]:
    """Run every owned SQLite initializer against a disposable vault copy."""

    from .agent_memory import AgentMemoryStore
    from .agent_store import AgentStore
    from .document_store import DocumentStore

    store = StoryStateStore(vault_root, project_id=project_id)
    AgentStore(store)
    AgentMemoryStore(store)
    DocumentStore(store)
    return {
        "story_schema_version": int(store.schema_info()["schema_version"]),
        "agent_schema_version": int(AgentStore.get_agent_schema_version(store)),
    }


def _space_report(path: Path, required_bytes: int) -> dict[str, int | bool]:
    usage = shutil.disk_usage(path)
    return {
        "free_bytes": int(usage.free),
        "required_bytes": int(required_bytes),
        "sufficient": usage.free >= required_bytes,
    }


def preflight_upgrade(vault_root: str | Path, *, project_id: str = "default") -> dict[str, Any]:
    """Simulate current migrations on a temporary DB copy, leaving the source untouched."""

    diagnosis = diagnose_database(vault_root, project_id=project_id)
    if diagnosis["status"] != "supported":
        return {
            **diagnosis,
            "pending": [],
            "simulation": "not_run",
            "agent": {"present": False, "status": "not_run", "reason": "story database is not supported"},
            "source_sha256_before": diagnosis.get("database_sha256"),
            "source_sha256_after": diagnosis.get("database_sha256"),
        }
    database = Path(diagnosis["path"])
    vault_root = database.parent.parent
    source_agent = _agent_database(vault_root)
    before_hash = _sha256(database)
    agent_path = database.with_name(AGENT_DATABASE_NAME)
    agent_fingerprint = _source_fingerprint(agent_path)
    agent_hash_before = _sha256(source_agent) if source_agent is not None else None
    required = max(16 * 1024 * 1024, database.stat().st_size * 2)
    space = _space_report(Path(tempfile.gettempdir()), required)
    if not space["sufficient"]:
        return {
            **diagnosis,
            "status": "manual_review",
            "reason": "insufficient disk space in temporary storage for migration simulation",
            "pending": [],
            "simulation": "not_run",
            "agent": {"present": False, "status": "not_run", "reason": "insufficient disk space"},
            "source_sha256_before": before_hash,
            "source_sha256_after": _sha256(database),
            "space": space,
        }
    try:
        with tempfile.TemporaryDirectory(prefix="storyide-preflight-") as temporary:
            copied_root = Path(temporary)
            copied_database = copied_root / ".storyide" / "story.sqlite3"
            copied_database.parent.mkdir(parents=True)
            _snapshot_database(database, copied_database)
            # Agent 库一起进临时副本：只模拟 story 库时，"旧会话迁移会动什么、有没有解不开的
            # 历史"一个字都报不出来（HA04 的 dry-run 缺口）。
            copied_agent = copied_root / ".storyide" / AGENT_DATABASE_NAME
            agent_before = agent_signature_before = None
            if source_agent is not None:
                _snapshot_database(source_agent, copied_agent)
                agent_before = _agent_library_facts(copied_agent, project_id=project_id)
                agent_signature_before = _database_signature(copied_agent)
            before_shape = _schema_shape(copied_database)
            before_signature = _database_signature(copied_database)
            migrated = _migrate_database(copied_root, project_id=project_id)
            agent_report = _agent_preflight(
                copied_agent if source_agent is not None else None,
                copied_root,
                project_id=project_id,
                before=agent_before,
                signature_before=agent_signature_before,
                source_sha256_before=agent_hash_before,
                source_agent=source_agent,
            )
            after_shape = _schema_shape(copied_database)
            after_signature = _database_signature(copied_database)
            pending = _schema_pending_work(before_shape, after_shape)
            changed_tables = sorted(
                table
                for table in set(before_signature["table_sha256"]) | set(after_signature["table_sha256"])
                if before_signature["table_sha256"].get(table) != after_signature["table_sha256"].get(table)
            )
            schema_changed = before_signature["schema_sha256"] != after_signature["schema_sha256"]
            signature_delta = {"schema_changed": schema_changed, "data_changed_tables": changed_tables}
        after_hash = _sha256(database)
        source_fingerprint_after = _source_fingerprint(database)
        # A live conversation may commit to WAL without changing the main file.
        if agent_fingerprint != _source_fingerprint(agent_path):
            agent_report.update(
                status="manual_review",
                blocked_reason="source agent database changed while preflight was running",
            )
        if before_hash != after_hash or diagnosis["source_fingerprint"] != source_fingerprint_after:
            return {
                **diagnosis,
                "status": "manual_review",
                "reason": "source database changed while preflight was running",
                "pending": pending,
                "simulation": "completed_on_temporary_copy",
                "migration": migrated,
                "migration_delta": signature_delta,
                "agent": agent_report,
                "source_sha256_before": before_hash,
                "source_sha256_after": after_hash,
                "space": space,
            }
        agent_pending = agent_report.get("status") == "upgrade_required"
        agent_blocked = agent_report.get("status") == "manual_review"
        return {
            **diagnosis,
            "status": (
                "manual_review"
                if agent_blocked
                else "upgrade_required"
                if pending or schema_changed or changed_tables or agent_pending
                else "up_to_date"
            ),
            "reason": (
                f"agent database needs manual review: {agent_report.get('blocked_reason')}"
                if agent_blocked
                else ""
            ),
            "pending": pending,
            "simulation": "completed_on_temporary_copy",
            "migration": migrated,
            "migration_delta": signature_delta,
            "agent": agent_report,
            "source_sha256_before": before_hash,
            "source_sha256_after": after_hash,
            "space": space,
        }
    except Exception as exc:
        after_hash = _sha256(database) if database.is_file() else None
        return {
            **diagnosis,
            "status": "manual_review",
            "reason": f"migration simulation failed: {type(exc).__name__}: {exc}",
            "pending": [],
            "simulation": "failed_on_temporary_copy",
            "source_sha256_before": before_hash,
            "source_sha256_after": after_hash,
            "space": space,
        }


def _copy_vault_files(source: Path, target: Path) -> None:
    _check_database_paths(source)

    def ignore(directory: str, names: list[str]) -> set[str]:
        path = Path(directory).resolve()
        if path == (source / ".storyide").resolve():
            return _DATABASE_FILES & set(names)
        return set()

    shutil.copytree(source, target, symlinks=True, ignore=ignore)
    _check_database_paths(target)


def upgrade_vault(
    vault_root: str | Path,
    target_root: str | Path,
    backup_path: str | Path,
    *,
    project_id: str = "default",
) -> dict[str, Any]:
    """Produce a migrated vault copy and a validated pre-upgrade SQLite recovery file.

    The original vault is never opened read/write or replaced. Stop StoryIDE while
    running this command so Markdown files and the SQLite snapshot describe one point
    in time; publication is an atomic directory rename into a new target.
    """

    source = Path(vault_root).expanduser().resolve()
    _check_database_paths(source)
    source_db = source / ".storyide" / "story.sqlite3"
    target = Path(target_root).expanduser().resolve()
    backup = Path(backup_path).expanduser().resolve()
    if not source.is_dir() or not source_db.is_file():
        raise UpgradeError("source vault or story database does not exist")
    if target.exists():
        raise UpgradeError("upgrade target must not already exist")
    if not target.parent.is_dir() or not backup.parent.is_dir():
        raise UpgradeError("target and backup parent directories must already exist")
    if target == source or target in source.parents or source in target.parents:
        raise UpgradeError("upgrade target must be outside the source vault tree")
    if backup.exists():
        raise UpgradeError("pre-upgrade backup already exists")
    if backup == source_db or source in backup.parents:
        raise UpgradeError("pre-upgrade backup must be outside the source vault")
    if backup == target or target in backup.parents:
        raise UpgradeError("backup and target paths must be separate")

    before_fingerprint = _source_fingerprint(source_db)
    source_agent = source_db.with_name(AGENT_DATABASE_NAME)
    agent_fingerprint = _source_fingerprint(source_agent)
    before_sha256 = _sha256(source_db)
    preflight = preflight_upgrade(source, project_id=project_id)
    if preflight["status"] not in {"upgrade_required", "up_to_date"}:
        raise UpgradeError(str(preflight.get("reason") or f"preflight status: {preflight['status']}"))

    other_bytes = sum(
        path.stat().st_size
        for path in source.rglob("*")
        if path.is_file() and path not in {source_db, Path(f"{source_db}-wal"), Path(f"{source_db}-shm")}
    )
    database_bytes = source_db.stat().st_size
    required_target = max(16 * 1024 * 1024, other_bytes + 2 * database_bytes)
    required_backup = max(16 * 1024 * 1024, database_bytes)
    if os.stat(target.parent).st_dev == os.stat(backup.parent).st_dev:
        shared_space = _space_report(target.parent, required_target + required_backup)
        target_space = backup_space = shared_space
    else:
        target_space = _space_report(target.parent, required_target)
        backup_space = _space_report(backup.parent, required_backup)
    if not target_space["sufficient"] or not backup_space["sufficient"]:
        raise UpgradeError(
            "insufficient disk space for a recoverable upgrade copy "
            f"(target={target_space}, backup={backup_space})"
        )

    _snapshot_database(source_db, backup)
    backup_check = _read_database_metadata(backup, project_id)
    if backup_check["status"] != "supported":
        raise UpgradeError(f"pre-upgrade backup validation failed: {backup_check.get('reason')}")
    if before_fingerprint != _source_fingerprint(source_db):
        raise UpgradeError("source database changed while creating the pre-upgrade backup")
    if agent_fingerprint != _source_fingerprint(source_agent):
        raise UpgradeError("source agent database changed while creating the pre-upgrade backup")

    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.upgrade-", dir=target.parent))
    try:
        staging.rmdir()
        _copy_vault_files(source, staging)
        staged_database = staging / ".storyide" / "story.sqlite3"
        staged_database.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup, staged_database)
        if source_agent.is_file():
            _snapshot_database(source_agent, staged_database.with_name(AGENT_DATABASE_NAME))
        migration = _migrate_database(staging, project_id=project_id)
        verification = _read_database_metadata(staged_database, project_id)
        if verification["status"] != "supported":
            raise UpgradeError(f"migrated copy validation failed: {verification.get('reason')}")
        if before_fingerprint != _source_fingerprint(source_db):
            raise UpgradeError("source database changed while the upgrade copy was running")
        if agent_fingerprint != _source_fingerprint(source_agent):
            raise UpgradeError("source agent database changed while the upgrade copy was running")
        staging.rename(target)
        return {
            "status": "upgraded_copy",
            "project_id": project_id,
            "source_path": str(source),
            "target_path": str(target),
            "backup_path": str(backup),
            "source_sha256_before": before_sha256,
            "source_sha256_after": _sha256(source_db),
            "migration": migration,
            "migration_delta": preflight.get("migration_delta", {}),
            "pending": preflight.get("pending", []),
            "backup_integrity": "ok",
        }
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
