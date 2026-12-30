"""Safe, idempotent compaction for ``agent.sqlite3`` runtime noise (P1).

Preserves all author-visible history, canonical artifacts, session histories,
turn prompts/answers, active/unresolved turns, pending interactions, active
child runs, the latest ``keep_recent_turns_per_session`` terminal turns per
session, all non-delta events, and every session's ``MAX(sequence)`` watermark.
"""

from __future__ import annotations

import base64
import binascii
import sqlite3
import zlib
from pathlib import Path
from typing import Any

DEFAULT_KEEP_RECENT_TURNS_PER_SESSION = 3
TRANSCRIPT_ZLIB_PREFIX = "zlib+b64:"
TRANSCRIPT_COMPRESS_MIN_BYTES = 1024
TRANSCRIPT_COMPRESS_RATIO_LIMIT = 0.80

TERMINAL_TURN_STATUSES = ("succeeded", "failed", "canceled", "cancelled")
ACTIVE_TURN_OR_ATTEMPT_STATUSES = (
    "queued",
    "running",
    "waiting_user",
    "outcome_unknown",
    "unknown",
)
TERMINAL_CHILD_RUN_STATUSES = ("succeeded", "failed", "canceled", "cancelled")


def encode_transcript_inline_zlib(raw_utf8: bytes, *, level: int = 6) -> str | None:
    """Losslessly compress inline transcript UTF-8 JSON if savings meet threshold.

    Returns ``None`` when the entry is too small or doesn't compress enough.
    """

    if len(raw_utf8) < TRANSCRIPT_COMPRESS_MIN_BYTES:
        return None
    compressed = zlib.compress(raw_utf8, level)
    encoded = TRANSCRIPT_ZLIB_PREFIX + base64.b64encode(compressed).decode("ascii")
    if len(encoded.encode("ascii")) >= len(raw_utf8) * TRANSCRIPT_COMPRESS_RATIO_LIMIT:
        return None
    # Verify exact round-trip before returning
    if zlib.decompress(base64.b64decode(encoded[len(TRANSCRIPT_ZLIB_PREFIX):].encode("ascii"))) != raw_utf8:
        return None
    return encoded


def decode_transcript_inline_payload(raw_value: str) -> bytes:
    """Decode an inline transcript ``payload_json`` field (plain or ``zlib+b64:``)."""

    if raw_value.startswith(TRANSCRIPT_ZLIB_PREFIX):
        encoded = raw_value[len(TRANSCRIPT_ZLIB_PREFIX):]
        try:
            return zlib.decompress(base64.b64decode(encoded.encode("ascii"), validate=True))
        except (binascii.Error, zlib.error, UnicodeEncodeError, ValueError) as exc:
            raise ValueError("compressed transcript payload is corrupt") from exc
    return raw_value.encode("utf-8")


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        is not None
    )


def _column_names(connection: sqlite3.Connection, table: str) -> set[str]:
    return {
        str(row[1])
        for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    }


def _file_size(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def _protected_turn_ids(
    connection: sqlite3.Connection,
    *,
    project_id: str | None = None,
) -> set[tuple[str, str]]:
    """Return ``(project_id, turn_id)`` pairs that must NEVER be mutated."""

    protected: set[tuple[str, str]] = set()
    active_marks = ", ".join("?" for _ in ACTIVE_TURN_OR_ATTEMPT_STATUSES)
    terminal_marks = ", ".join("?" for _ in TERMINAL_TURN_STATUSES)
    child_terminal_marks = ", ".join("?" for _ in TERMINAL_CHILD_RUN_STATUSES)

    where_proj = " WHERE project_id = ?" if project_id is not None else ""
    params_proj = (project_id,) if project_id is not None else ()

    # Non-terminal turns
    for row in connection.execute(
        f"SELECT project_id, id FROM agent_v2_turns{where_proj}"
        + (" AND" if where_proj else " WHERE")
        + f" status NOT IN ({terminal_marks})",
        (*params_proj, *TERMINAL_TURN_STATUSES),
    ).fetchall():
        protected.add((str(row[0]), str(row[1])))

    # Turns with any active/unresolved attempt
    if _table_exists(connection, "agent_v2_attempts"):
        for row in connection.execute(
            f"SELECT project_id, turn_id FROM agent_v2_attempts{where_proj}"
            + (" AND" if where_proj else " WHERE")
            + f" status IN ({active_marks})",
            (*params_proj, *ACTIVE_TURN_OR_ATTEMPT_STATUSES),
        ).fetchall():
            protected.add((str(row[0]), str(row[1])))

    # Turns with pending interactions
    if _table_exists(connection, "agent_v2_interactions"):
        for row in connection.execute(
            f"SELECT project_id, turn_id FROM agent_v2_interactions{where_proj}"
            + (" AND" if where_proj else " WHERE")
            + " status = 'pending'",
            params_proj,
        ).fetchall():
            protected.add((str(row[0]), str(row[1])))

    # Turns with active/non-terminal child runs
    if _table_exists(connection, "agent_v2_child_runs"):
        for row in connection.execute(
            f"SELECT project_id, parent_turn_id FROM agent_v2_child_runs{where_proj}"
            + (" AND" if where_proj else " WHERE")
            + f" status NOT IN ({child_terminal_marks})",
            (*params_proj, *TERMINAL_CHILD_RUN_STATUSES),
        ).fetchall():
            protected.add((str(row[0]), str(row[1])))

    return protected


def _compact_agent_connection(
    connection: sqlite3.Connection,
    *,
    project_id: str | None = None,
    keep_recent_turns_per_session: int = DEFAULT_KEEP_RECENT_TURNS_PER_SESSION,
    compress_transcripts: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run safe runtime-noise compaction inside an open SQLite connection."""

    keep_recent = max(0, int(keep_recent_turns_per_session))
    stats: dict[str, Any] = {
        "dry_run": bool(dry_run),
        "project_id": project_id,
        "keep_recent_turns_per_session": keep_recent,
        "deleted_delta_events": 0,
        "pruned_attempts": 0,
        "pruned_turns": 0,
        "deleted_checkpoints": 0,
        "compressed_transcript_entries": 0,
        "transcript_bytes_saved": 0,
    }
    if not _table_exists(connection, "agent_v2_turns"):
        return stats

    protected = _protected_turn_ids(connection, project_id=project_id)

    where_proj = " WHERE project_id = ?" if project_id is not None else ""
    params_proj = (project_id,) if project_id is not None else ()
    terminal_marks = ", ".join("?" for _ in TERMINAL_TURN_STATUSES)

    turn_rows = connection.execute(
        f"""SELECT id, project_id, session_id, status, current_attempt_id,
                   message_history_json, created_at
            FROM agent_v2_turns{where_proj}
            ORDER BY project_id, session_id, created_at DESC, id DESC""",
        params_proj,
    ).fetchall()

    # Group terminal turns per (project_id, session_id) in newest-first order
    terminal_by_session: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    eligible_turns: set[tuple[str, str]] = set()
    eligible_turn_current_attempt: dict[tuple[str, str], str] = {}
    older_eligible_turns: set[tuple[str, str]] = set()
    older_turns_with_history: list[tuple[str, str]] = []

    for row in turn_rows:
        pid = str(row[1])
        sid = str(row[2])
        tid = str(row[0])
        status = str(row[3] or "")
        if status not in TERMINAL_TURN_STATUSES:
            continue
        bucket = terminal_by_session.setdefault((pid, sid), [])
        bucket.append((tid, str(row[4] or ""), str(row[5] or "")))

    for (pid, _sid), bucket in terminal_by_session.items():
        for rank, (tid, current_attempt_id, msg_history_json) in enumerate(bucket):
            key = (pid, tid)
            if key in protected:
                continue
            eligible_turns.add(key)
            eligible_turn_current_attempt[key] = current_attempt_id
            if rank >= keep_recent:
                older_eligible_turns.add(key)
                if msg_history_json not in ("", "[]"):
                    older_turns_with_history.append(key)

    # 1) Prune assistant_message_delta events for eligible terminal turns,
    #    ALWAYS preserving each session's MAX(sequence) event and all non-delta events.
    if _table_exists(connection, "agent_v2_events") and eligible_turns:
        max_seq_by_session: dict[tuple[str, str], int] = {}
        for row in connection.execute(
            f"""SELECT project_id, session_id, MAX(sequence)
                FROM agent_v2_events{where_proj}
                GROUP BY project_id, session_id""",
            params_proj,
        ).fetchall():
            max_seq_by_session[(str(row[0]), str(row[1]))] = int(row[2] or 0)

        event_candidates = connection.execute(
            f"""SELECT id, project_id, session_id, turn_id, sequence
                FROM agent_v2_events{where_proj}"""
            + (" AND" if where_proj else " WHERE")
            + " type = 'assistant_message_delta'",
            params_proj,
        ).fetchall()
        delete_event_ids: list[int] = []
        for row in event_candidates:
            eid = int(row[0])
            pid = str(row[1])
            sid = str(row[2])
            tid = str(row[3])
            seq = int(row[4])
            if (pid, tid) not in eligible_turns:
                continue
            if seq >= max_seq_by_session.get((pid, sid), 0):
                continue
            delete_event_ids.append(eid)

        stats["deleted_delta_events"] = len(delete_event_ids)
        if not dry_run and delete_event_ids:
            for start in range(0, len(delete_event_ids), 500):
                chunk = delete_event_ids[start : start + 500]
                marks = ", ".join("?" for _ in chunk)
                connection.execute(f"DELETE FROM agent_v2_events WHERE id IN ({marks})", chunk)

    # 2) Prune redundant history / deferred payloads on:
    #    - superseded non-latest attempts of ANY eligible terminal turn
    #    - ALL attempts of older eligible terminal turns (rank >= keep_recent)
    if _table_exists(connection, "agent_v2_attempts") and eligible_turns:
        att_cols = _column_names(connection, "agent_v2_attempts")
        has_base = "base_history_json" in att_cols
        has_result = "result_history_json" in att_cols
        has_deferred = "deferred_results_json" in att_cols
        if has_base or has_result or has_deferred:
            attempts_by_turn: dict[tuple[str, str], list[sqlite3.Row]] = {}
            select_cols = ["id", "project_id", "turn_id", "attempt_no", "created_at"]
            if has_base:
                select_cols.append("base_history_json")
            if has_result:
                select_cols.append("result_history_json")
            if has_deferred:
                select_cols.append("deferred_results_json")
            for row in connection.execute(
                f"SELECT {', '.join(select_cols)} FROM agent_v2_attempts{where_proj}"
                " ORDER BY project_id, turn_id, attempt_no ASC, created_at ASC, id ASC",
                params_proj,
            ).fetchall():
                tkey = (str(row[1]), str(row[2]))
                if tkey in eligible_turns:
                    attempts_by_turn.setdefault(tkey, []).append(row)

            attempt_ids_to_prune: list[str] = []
            for tkey, rows in attempts_by_turn.items():
                current_id = eligible_turn_current_attempt.get(tkey, "")
                latest_id = current_id if any(str(r[0]) == current_id for r in rows) else str(rows[-1][0])
                prune_all = tkey in older_eligible_turns
                for row in rows:
                    aid = str(row[0])
                    if not prune_all and aid == latest_id:
                        continue
                    idx = 5
                    dirty = False
                    if has_base:
                        if str(row[idx] or "") not in ("", "[]"):
                            dirty = True
                        idx += 1
                    if has_result:
                        if str(row[idx] or "") not in ("", "[]"):
                            dirty = True
                        idx += 1
                    if has_deferred:
                        if str(row[idx] or "") not in ("", "{}"):
                            dirty = True
                    if dirty:
                        attempt_ids_to_prune.append(aid)

            stats["pruned_attempts"] = len(attempt_ids_to_prune)
            if not dry_run and attempt_ids_to_prune:
                sets = []
                if has_base:
                    sets.append("base_history_json = '[]'")
                if has_result:
                    sets.append("result_history_json = '[]'")
                if has_deferred:
                    sets.append("deferred_results_json = '{}'")
                set_sql = ", ".join(sets)
                for start in range(0, len(attempt_ids_to_prune), 500):
                    chunk = attempt_ids_to_prune[start : start + 500]
                    marks = ", ".join("?" for _ in chunk)
                    connection.execute(
                        f"UPDATE agent_v2_attempts SET {set_sql} WHERE id IN ({marks})",
                        chunk,
                    )

    # 3) Clear message_history_json on older eligible terminal turns
    stats["pruned_turns"] = len(older_turns_with_history)
    if not dry_run and older_turns_with_history:
        connection.executemany(
            "UPDATE agent_v2_turns SET message_history_json = '[]' WHERE project_id = ? AND id = ?",
            older_turns_with_history,
        )

    # 4) Delete obsolete checkpoints for older eligible terminal turns
    if _table_exists(connection, "agent_v2_checkpoints") and older_eligible_turns:
        ckpt_ids: list[str] = []
        for row in connection.execute(
            f"SELECT id, project_id, turn_id FROM agent_v2_checkpoints{where_proj}",
            params_proj,
        ).fetchall():
            if (str(row[1]), str(row[2])) in older_eligible_turns:
                ckpt_ids.append(str(row[0]))
        stats["deleted_checkpoints"] = len(ckpt_ids)
        if not dry_run and ckpt_ids:
            for start in range(0, len(ckpt_ids), 500):
                chunk = ckpt_ids[start : start + 500]
                marks = ", ".join("?" for _ in chunk)
                connection.execute(
                    f"DELETE FROM agent_v2_checkpoints WHERE id IN ({marks})",
                    chunk,
                )

    # 5) Losslessly compress large inline transcript entries (chunk_count = 0).
    #    Chunked rows in agent_v2_transcript_chunks are intentionally left raw to
    #    preserve their per-chunk payload_bytes/payload_sha256 storage contract.
    if compress_transcripts and _table_exists(connection, "agent_v2_transcript_entries"):
        rows = connection.execute(
            f"""SELECT project_id, session_id, entry_id, payload_json
                FROM agent_v2_transcript_entries{where_proj}"""
            + (" AND" if where_proj else " WHERE")
            + " chunk_count = 0 AND length(CAST(payload_json AS BLOB)) >= ?",
            (*params_proj, TRANSCRIPT_COMPRESS_MIN_BYTES),
        ).fetchall()
        updates: list[tuple[str, str, str, str]] = []
        saved = 0
        for row in rows:
            raw_text = str(row[3] or "")
            if not raw_text or raw_text.startswith(TRANSCRIPT_ZLIB_PREFIX):
                continue
            raw_bytes = raw_text.encode("utf-8")
            encoded = encode_transcript_inline_zlib(raw_bytes)
            if encoded is None:
                continue
            saved += len(raw_bytes) - len(encoded.encode("ascii"))
            updates.append((encoded, str(row[0]), str(row[1]), str(row[2])))
        stats["compressed_transcript_entries"] = len(updates)
        stats["transcript_bytes_saved"] = saved
        if not dry_run and updates:
            connection.executemany(
                """UPDATE agent_v2_transcript_entries
                   SET payload_json = ?
                   WHERE project_id = ? AND session_id = ? AND entry_id = ?""",
                updates,
            )

    return stats


def prune_turn_superseded_noise_connection(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    session_id: str,
    turn_id: str,
    keep_recent_turns_per_session: int = DEFAULT_KEEP_RECENT_TURNS_PER_SESSION,
) -> dict[str, int]:
    """Lightweight incremental cleanup hook invoked after a turn reaches terminal status.

    Never runs ``VACUUM``, never lowers ``agent_v2_event_state.last_sequence``,
    and keeps the latest ``keep_recent_turns_per_session`` terminal turns' delta
    events intact for immediate SSE replay and diagnostics.
    """

    pruned_attempts = 0
    deleted_deltas = 0
    if not _table_exists(connection, "agent_v2_turns"):
        return {"pruned_attempts": 0, "deleted_delta_events": 0}

    turn = connection.execute(
        "SELECT status, current_attempt_id FROM agent_v2_turns WHERE project_id = ? AND id = ?",
        (project_id, turn_id),
    ).fetchone()
    if turn is None or str(turn[0] or "") not in TERMINAL_TURN_STATUSES:
        return {"pruned_attempts": 0, "deleted_delta_events": 0}

    current_attempt_id = str(turn[1] or "")
    active_marks = ", ".join("?" for _ in ACTIVE_TURN_OR_ATTEMPT_STATUSES)
    has_active_attempt = (
        connection.execute(
            f"""SELECT 1 FROM agent_v2_attempts
                WHERE project_id = ? AND turn_id = ? AND status IN ({active_marks}) LIMIT 1""",
            (project_id, turn_id, *ACTIVE_TURN_OR_ATTEMPT_STATUSES),
        ).fetchone()
        is not None
    )
    has_pending_interaction = (
        _table_exists(connection, "agent_v2_interactions")
        and connection.execute(
            """SELECT 1 FROM agent_v2_interactions
               WHERE project_id = ? AND turn_id = ? AND status = 'pending' LIMIT 1""",
            (project_id, turn_id),
        ).fetchone()
        is not None
    )
    child_terminal_marks = ", ".join("?" for _ in TERMINAL_CHILD_RUN_STATUSES)
    has_active_child = (
        _table_exists(connection, "agent_v2_child_runs")
        and connection.execute(
            f"""SELECT 1 FROM agent_v2_child_runs
                WHERE project_id = ? AND parent_turn_id = ?
                  AND status NOT IN ({child_terminal_marks}) LIMIT 1""",
            (project_id, turn_id, *TERMINAL_CHILD_RUN_STATUSES),
        ).fetchone()
        is not None
    )

    if current_attempt_id and not (has_active_attempt or has_pending_interaction or has_active_child):
        cursor = connection.execute(
            """UPDATE agent_v2_attempts
               SET base_history_json = '[]',
                   result_history_json = '[]',
                   deferred_results_json = '{}'
               WHERE project_id = ? AND turn_id = ? AND id <> ?
                 AND (base_history_json <> '[]'
                      OR result_history_json <> '[]'
                      OR deferred_results_json <> '{}')""",
            (project_id, turn_id, current_attempt_id),
        )
        pruned_attempts = int(cursor.rowcount or 0)

    # Also drop deltas only for strictly older terminal turns beyond keep_recent
    if keep_recent_turns_per_session >= 0 and _table_exists(connection, "agent_v2_events"):
        terminal_marks = ", ".join("?" for _ in TERMINAL_TURN_STATUSES)
        older_rows = connection.execute(
            f"""SELECT id FROM agent_v2_turns
                WHERE project_id = ? AND session_id = ? AND status IN ({terminal_marks})
                ORDER BY created_at DESC, id DESC
                LIMIT -1 OFFSET ?""",
            (project_id, session_id, *TERMINAL_TURN_STATUSES, int(keep_recent_turns_per_session)),
        ).fetchall()
        if older_rows:
            protected = _protected_turn_ids(connection, project_id=project_id)
            older_ids = [str(r[0]) for r in older_rows if (project_id, str(r[0])) not in protected]
            if older_ids:
                max_seq_row = connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) FROM agent_v2_events WHERE project_id = ? AND session_id = ?",
                    (project_id, session_id),
                ).fetchone()
                max_seq = int(max_seq_row[0] or 0) if max_seq_row else 0
                marks = ", ".join("?" for _ in older_ids)
                del_cur = connection.execute(
                    f"""DELETE FROM agent_v2_events
                        WHERE project_id = ? AND session_id = ?
                          AND type = 'assistant_message_delta'
                          AND sequence < ?
                          AND turn_id IN ({marks})""",
                    (project_id, session_id, max_seq, *older_ids),
                )
                deleted_deltas = int(del_cur.rowcount or 0)

    return {"pruned_attempts": pruned_attempts, "deleted_delta_events": deleted_deltas}


def compact_agent_database(
    store: Any,
    *,
    keep_recent_turns_per_session: int = DEFAULT_KEEP_RECENT_TURNS_PER_SESSION,
    compress_transcripts: bool = True,
    vacuum: bool = False,
    dry_run: bool = False,
    all_projects: bool = False,
) -> dict[str, Any]:
    """Safely compact runtime noise in ``store``'s ``agent.sqlite3`` database."""

    db_path = Path(store.story_store.agent_db_path)
    before_bytes = _file_size(db_path)
    scope_project_id = None if all_projects else str(store.project_id)

    with store._lock, store._connect() as connection:  # noqa: SLF001 - store owns connection lock
        if dry_run:
            connection.execute("BEGIN")
            report = _compact_agent_connection(
                connection,
                project_id=scope_project_id,
                keep_recent_turns_per_session=keep_recent_turns_per_session,
                compress_transcripts=compress_transcripts,
                dry_run=True,
            )
            connection.rollback()
        else:
            connection.execute("BEGIN IMMEDIATE")
            report = _compact_agent_connection(
                connection,
                project_id=scope_project_id,
                keep_recent_turns_per_session=keep_recent_turns_per_session,
                compress_transcripts=compress_transcripts,
                dry_run=False,
            )
            connection.commit()
            if vacuum:
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                connection.execute("VACUUM")

    after_bytes = _file_size(db_path)
    report["file_size_before"] = before_bytes
    report["file_size_after"] = after_bytes
    report["reclaimed_bytes"] = max(0, before_bytes - after_bytes)
    report["vacuumed"] = bool(vacuum and not dry_run)
    return report


def compact_agent_sqlite_file(
    database_path: str | Path,
    *,
    project_id: str | None = None,
    keep_recent_turns_per_session: int = DEFAULT_KEEP_RECENT_TURNS_PER_SESSION,
    compress_transcripts: bool = True,
    vacuum: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Compact an ``agent.sqlite3`` file directly (used by backup snapshot and offline CLI)."""

    db_path = Path(database_path)
    before_bytes = _file_size(db_path)
    connection = sqlite3.connect(str(db_path), timeout=30)
    try:
        if dry_run:
            connection.execute("BEGIN")
            report = _compact_agent_connection(
                connection,
                project_id=project_id,
                keep_recent_turns_per_session=keep_recent_turns_per_session,
                compress_transcripts=compress_transcripts,
                dry_run=True,
            )
            connection.rollback()
        else:
            connection.execute("BEGIN IMMEDIATE")
            report = _compact_agent_connection(
                connection,
                project_id=project_id,
                keep_recent_turns_per_session=keep_recent_turns_per_session,
                compress_transcripts=compress_transcripts,
                dry_run=False,
            )
            connection.commit()
            if vacuum:
                connection.execute("VACUUM")
    finally:
        connection.close()

    after_bytes = _file_size(db_path)
    report["file_size_before"] = before_bytes
    report["file_size_after"] = after_bytes
    report["reclaimed_bytes"] = max(0, before_bytes - after_bytes)
    report["vacuumed"] = bool(vacuum and not dry_run)
    return report
