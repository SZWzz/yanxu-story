"""Durable, session-scoped staging for long chapter drafts.

Segments are candidate material only. This module never writes story documents;
the canonical transition remains the reviewed ``write_chapter`` operation.
"""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from .agent_tool_schemas import (
    MAX_CHAPTER_DRAFT_CHARS,
    MAX_CHAPTER_DRAFT_SEGMENT_CHARS,
    MAX_CHAPTER_DRAFT_SEGMENTS,
)
from .agent_store_util import _now
from .story_state import StoryStateError


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _connection(agent_store: Any):
    return agent_store._connect()


def _check_store(agent_store: Any, project_id: str) -> None:
    if agent_store is None or str(getattr(agent_store, "project_id", "")) != project_id:
        raise StoryStateError("chapter draft storage is unavailable for this project")


def _draft_row(
    connection: sqlite3.Connection,
    *,
    project_id: str,
    session_id: str,
    draft_id: str,
    any_session: bool = False,
):
    """按草稿定位一行；`any_session` 用于**显式跨会话续写**（归属任务对得上才允许）。"""

    if any_session:
        return connection.execute(
            "SELECT * FROM agent_v2_chapter_drafts WHERE project_id = ? AND draft_id = ?",
            (project_id, draft_id),
        ).fetchone()
    return connection.execute(
        "SELECT * FROM agent_v2_chapter_drafts "
        "WHERE project_id = ? AND session_id = ? AND draft_id = ?",
        (project_id, session_id, draft_id),
    ).fetchone()


def stage_chapter_draft_segment(
    agent_store: Any,
    *,
    project_id: str,
    session_id: str,
    draft_id: str,
    chapter_id: str,
    segment_index: int,
    content: str,
    current_revision_id: str,
    base_content_fingerprint: str,
    expected_revision_id: str | None = None,
    turn_id: str = "",
    attempt_id: str = "",
    operation_id: str = "",
    writing_task_id: str = "",
    allow_cross_session: bool = False,
    expected_draft_version: int | None = None,
) -> dict[str, Any]:
    """Store one immutable segment; exact retries are idempotent.

    `turn_id`/`attempt_id`/`operation_id` 是**这一步的出处**（HA05 第 3 层）：业务游标（第几段）
    与 run 游标（哪一跑产生的）必须是同一件事的两种视图，而不是两个各自推进的计数。

    `writing_task_id` 是**归属任务**（作者 2026-10-17 决定）：草稿绑定 project + 写作任务，
    `session_id` 只记创建/修改来源。同一草稿只有一个归属任务；跨会话续写要由调用方显式给出
    （`allow_cross_session=True` + 同一个 `writing_task_id`），普通新会话不会自动接管或合并草稿。
    """

    _check_store(agent_store, project_id)
    if not session_id:
        raise StoryStateError("chapter draft requires an active Agent session")
    if not draft_id.strip() or not chapter_id.strip():
        raise StoryStateError("draft_id and chapter_id are required")
    if not 1 <= segment_index <= MAX_CHAPTER_DRAFT_SEGMENTS:
        raise StoryStateError("chapter draft segment index is outside the supported range")
    if not content or len(content) > MAX_CHAPTER_DRAFT_SEGMENT_CHARS or "\x00" in content:
        raise StoryStateError("chapter draft segment is empty or exceeds its character limit")
    content_hash = _sha256(content)
    now = _now()
    lock = getattr(agent_store, "_lock", None)
    if lock is None:
        raise StoryStateError("chapter draft storage lock is unavailable")
    with lock:
        connection = _connection(agent_store)
        try:
            connection.execute("BEGIN IMMEDIATE")
            session = connection.execute(
                "SELECT 1 FROM agent_v2_sessions WHERE project_id = ? AND id = ?",
                (project_id, session_id),
            ).fetchone()
            if session is None:
                raise StoryStateError("Agent session not found for chapter draft")

            draft = _draft_row(
                connection,
                project_id=project_id,
                session_id=session_id,
                draft_id=draft_id,
                any_session=bool(allow_cross_session),
            )
            if draft is None:
                if expected_revision_id and expected_revision_id != current_revision_id:
                    raise StoryStateError("chapter revision changed before the first draft segment")
                collision = connection.execute(
                    "SELECT 1 FROM agent_v2_chapter_drafts "
                    "WHERE project_id = ? AND draft_id = ?",
                    (project_id, draft_id),
                ).fetchone()
                if collision is not None:
                    raise StoryStateError("draft_id already belongs to another session")
                connection.execute(
                    """INSERT INTO agent_v2_chapter_drafts(
                        draft_id, project_id, session_id, chapter_id, expected_revision_id,
                        base_content_fingerprint, status, created_at, updated_at, writing_task_id
                    ) VALUES (?, ?, ?, ?, ?, ?, 'building', ?, ?, ?)""",
                    (
                        draft_id,
                        project_id,
                        session_id,
                        chapter_id,
                        current_revision_id,
                        base_content_fingerprint,
                        now,
                        now,
                        str(writing_task_id or ""),
                    ),
                )
                draft = _draft_row(
                    connection,
                    project_id=project_id,
                    session_id=session_id,
                    draft_id=draft_id,
                    any_session=bool(allow_cross_session),
                )
            elif str(draft["chapter_id"]) != chapter_id:
                raise StoryStateError("draft_id is already bound to a different chapter")
            elif expected_revision_id and str(draft["expected_revision_id"]) != expected_revision_id:
                raise StoryStateError("chapter draft revision does not match its first segment")

            if str(draft["status"]) not in {"building", "ready"}:
                raise StoryStateError(f"chapter draft cannot accept segments while {draft['status']}")

            # 归属任务：一个草稿只有一个写作任务，session 只是来源。
            bound_task = str(draft["writing_task_id"] or "")
            incoming_task = str(writing_task_id or "")
            if bound_task and incoming_task and bound_task != incoming_task:
                raise StoryStateError(
                    "chapter_draft_task_conflict: "
                    f"这份草稿属于写作任务 {bound_task}，不能从任务 {incoming_task} 续写"
                )
            if bound_task and not incoming_task and str(draft["session_id"]) != session_id:
                # 普通新会话不会自动接管一份属于某个写作任务的草稿：必须显式带上那个任务。
                raise StoryStateError(
                    "chapter_draft_task_required: 这份草稿属于写作任务 "
                    f"{bound_task}，跨会话续写必须显式指定它"
                )
            if str(draft["session_id"]) != session_id and not allow_cross_session:
                raise StoryStateError("chapter draft belongs to another session")
            if (
                expected_draft_version is not None
                and int(draft["draft_version"] or 0) != int(expected_draft_version)
            ):
                # 并发续写/人工编辑：谁先把这一版写下去谁赢，另一侧拿明确的冲突，不覆盖。
                raise StoryStateError(
                    "chapter_draft_version_conflict: "
                    f"草稿已是第 {int(draft['draft_version'] or 0)} 版，调用方基于第 {expected_draft_version} 版"
                )

            previous = connection.execute(
                "SELECT * FROM agent_v2_chapter_draft_segments "
                "WHERE project_id = ? AND draft_id = ? AND segment_index = ?",
                (project_id, draft_id, segment_index),
            ).fetchone()
            if previous is not None:
                if (
                    str(previous["content_sha256"]) != content_hash
                    or str(previous["content"]) != content
                ):
                    raise StoryStateError(
                        "chapter draft segment is immutable; use a new draft_id to replace it"
                    )
            else:
                if str(draft["status"]) == "ready":
                    raise StoryStateError("finalized chapter drafts are immutable")
                staged_count = int(
                    connection.execute(
                        "SELECT COUNT(*) FROM agent_v2_chapter_draft_segments "
                        "WHERE project_id = ? AND draft_id = ?",
                        (project_id, draft_id),
                    ).fetchone()[0]
                )
                if segment_index > staged_count + 1:
                    # 只允许**接着下一段**写：业务进度只有一个游标。跳着写会让「第几段」与
                    # 「这一跑做了哪些」对不上，而两份各自推进的游标正是这一层要消灭的东西。
                    raise StoryStateError(
                        "chapter_draft_segment_out_of_order: "
                        f"已暂存 {staged_count} 段，下一段必须是 {staged_count + 1}，不能直接写到 {segment_index}"
                    )
                total_chars = int(
                    connection.execute(
                        "SELECT COALESCE(SUM(content_chars), 0) "
                        "FROM agent_v2_chapter_draft_segments WHERE project_id = ? AND draft_id = ?",
                        (project_id, draft_id),
                    ).fetchone()[0]
                )
                if total_chars + len(content) > MAX_CHAPTER_DRAFT_CHARS:
                    raise StoryStateError("chapter draft exceeds the total character limit")
                connection.execute(
                    """INSERT INTO agent_v2_chapter_draft_segments(
                        project_id, draft_id, segment_index, content, content_sha256,
                        content_chars, created_at, turn_id, attempt_id, operation_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        project_id, draft_id, segment_index, content, content_hash, len(content), now,
                        str(turn_id or ""), str(attempt_id or ""), str(operation_id or ""),
                    ),
                )
                connection.execute(
                    "UPDATE agent_v2_chapter_drafts "
                    "SET updated_at = ?, draft_version = draft_version + 1 "
                    "WHERE project_id = ? AND draft_id = ? AND status = 'building'",
                    (now, project_id, draft_id),
                )

            count = int(
                connection.execute(
                    "SELECT COUNT(*) FROM agent_v2_chapter_draft_segments "
                    "WHERE project_id = ? AND draft_id = ?",
                    (project_id, draft_id),
                ).fetchone()[0]
            )
            chars = int(
                connection.execute(
                    "SELECT COALESCE(SUM(content_chars), 0) "
                    "FROM agent_v2_chapter_draft_segments WHERE project_id = ? AND draft_id = ?",
                    (project_id, draft_id),
                ).fetchone()[0]
            )
            connection.commit()
            return {
                "draft_id": draft_id,
                "chapter_id": chapter_id,
                "segment_index": segment_index,
                "segment_count": count,
                "content_chars": chars,
                "status": str(draft["status"]),
                "idempotent_retry": previous is not None,
            }
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


def _assemble(connection: sqlite3.Connection, *, project_id: str, draft: sqlite3.Row) -> tuple[str, int, str]:
    rows = connection.execute(
        "SELECT * FROM agent_v2_chapter_draft_segments "
        "WHERE project_id = ? AND draft_id = ? ORDER BY segment_index",
        (project_id, str(draft["draft_id"])),
    ).fetchall()
    pieces: list[str] = []
    for row in rows:
        text = str(row["content"])
        if len(text) != int(row["content_chars"]) or _sha256(text) != str(row["content_sha256"]):
            raise StoryStateError("chapter draft segment integrity check failed")
        pieces.append(text)
    content = "".join(pieces)
    return content, len(rows), _sha256(content)


def chapter_draft_progress(
    agent_store: Any,
    *,
    project_id: str,
    session_id: str,
    draft_id: str,
) -> dict[str, Any]:
    """这一份长章节草稿的**唯一**进度视图（业务游标 + 每一步的出处）。

    它不推进任何状态，只回答四个问题：到第几段了、下一段该写几号、每一步是谁做的、有没有缺口。
    「有没有缺口」是显式的：老的段可能没有出处（迁移前的行），那记 `provenance_missing` 而不是
    假装有；索引不连续记 `gaps` —— 让读的人看见漂移，而不是让两份游标互相覆盖。
    """

    _check_store(agent_store, project_id)
    if not draft_id.strip():
        raise StoryStateError("draft_id is required")
    lock = getattr(agent_store, "_lock", None)
    if lock is None:
        raise StoryStateError("chapter draft storage lock is unavailable")
    with lock:
        connection = _connection(agent_store)
        draft = connection.execute(
            "SELECT * FROM agent_v2_chapter_drafts WHERE project_id = ? AND draft_id = ?",
            (project_id, draft_id),
        ).fetchone()
        if draft is None:
            raise StoryStateError("chapter draft not found")
        rows = connection.execute(
            "SELECT segment_index, content_sha256, content_chars, created_at, "
            "turn_id, attempt_id, operation_id FROM agent_v2_chapter_draft_segments "
            "WHERE project_id = ? AND draft_id = ? ORDER BY segment_index",
            (project_id, draft_id),
        ).fetchall()
        # 「最近写入来自哪个会话」= 最后一步所属的回合属于哪个会话。这是可查的事实，
        # 不是根据「哪份会话最近活跃」猜出来的。
        last_turn_id = str(rows[-1]["turn_id"] or "") if rows else ""
        last_writer_session = ""
        if last_turn_id:
            turn_row = connection.execute(
                "SELECT session_id FROM agent_v2_turns WHERE project_id = ? AND id = ?",
                (project_id, last_turn_id),
            ).fetchone()
            last_writer_session = str(turn_row["session_id"]) if turn_row is not None else ""
    steps = [
        {
            "segment_index": int(row["segment_index"]),
            "content_sha256": str(row["content_sha256"]),
            "content_chars": int(row["content_chars"]),
            "created_at": str(row["created_at"]),
            "turn_id": str(row["turn_id"] or ""),
            "attempt_id": str(row["attempt_id"] or ""),
            "operation_id": str(row["operation_id"] or ""),
        }
        for row in rows
    ]
    indexes = [step["segment_index"] for step in steps]
    expected = list(range(1, len(indexes) + 1))
    gaps = [index for index in expected if index not in indexes]
    writing_task_id = str(draft["writing_task_id"] or "")
    return {
        "draft_id": str(draft["draft_id"]),
        "chapter_id": str(draft["chapter_id"]),
        "status": str(draft["status"]),
        # 归属：草稿绑 project + writing_task_id；session 只记来源（创建者与最近写入者在这里都能看出来）。
        "writing_task_id": writing_task_id,
        "task_mapping": {
            "status": "mapped" if writing_task_id else "unmapped",
            "writing_task_id": writing_task_id,
        },
        "draft_version": int(draft["draft_version"] or 0),
        "created_session_id": str(draft["session_id"]),
        "last_writer_session_id": last_writer_session,
        "segment_count": int(draft["segment_count"]),
        "staged_segments": len(steps),
        "next_segment_index": (max(indexes) + 1) if indexes else 1,
        "contiguous": gaps == [],
        "gaps": gaps,
        "provenance_missing": any(not step["turn_id"] for step in steps),
        "steps": steps,
        "content_sha256": str(draft["content_sha256"] or ""),
        "updated_at": str(draft["updated_at"] or ""),
    }


def continue_chapter_draft(
    agent_store: Any,
    *,
    project_id: str,
    session_id: str,
    writing_task_id: str,
) -> dict[str, Any]:
    """作者在新会话里**显式**选择「继续这个写作任务」：返回可以接着写的那份草稿。

    不做「取最近一份」这种猜测：同一任务下必须只有一份可续写的草稿（`building`/`ready`），
    多于一份就把候选 id 列出来让作者选，少于一份就说没有 —— 猜出来的续写比拒绝更危险。
    """

    _check_store(agent_store, project_id)
    task = str(writing_task_id or "").strip()
    if not task:
        raise StoryStateError("continue_chapter_draft requires a writing_task_id")
    if not session_id:
        raise StoryStateError("continuing a chapter draft requires an active Agent session")
    lock = getattr(agent_store, "_lock", None)
    if lock is None:
        raise StoryStateError("chapter draft storage lock is unavailable")
    with lock:
        connection = _connection(agent_store)
        rows = connection.execute(
            "SELECT * FROM agent_v2_chapter_drafts WHERE project_id = ? AND writing_task_id = ? "
            "AND status IN ('building', 'ready') ORDER BY updated_at DESC, draft_id",
            (project_id, task),
        ).fetchall()
    if not rows:
        raise StoryStateError(f"chapter_draft_task_not_found: 写作任务 {task} 没有可续写的草稿")
    distinct = {str(row["draft_id"]) for row in rows}
    if len(distinct) > 1:
        raise StoryStateError(
            "chapter_draft_task_ambiguous: 写作任务 "
            f"{task} 下有 {len(distinct)} 份草稿，请指定 draft_id：{sorted(distinct)}"
        )
    draft_id = next(iter(distinct))
    return chapter_draft_progress(
        agent_store, project_id=project_id, session_id=session_id, draft_id=draft_id
    )


def bind_writing_task(
    agent_store: Any,
    *,
    project_id: str,
    draft_id: str,
    writing_task_id: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    """给**旧草稿**补上归属任务（作者显式指定；不按「最近任务」猜）。

    - 已经绑定了别的任务 → 拒绝（`chapter_draft_task_conflict`）；
    - 已经绑定同一个任务 → `already_bound`，不动数据；
    - `dry_run=True` 只报告会发生什么，一个字节都不写。
    """

    _check_store(agent_store, project_id)
    task = str(writing_task_id or "").strip()
    if not task:
        raise StoryStateError("bind_writing_task requires a writing_task_id")
    lock = getattr(agent_store, "_lock", None)
    if lock is None:
        raise StoryStateError("chapter draft storage lock is unavailable")
    with lock:
        connection = _connection(agent_store)
        row = connection.execute(
            "SELECT draft_id, writing_task_id, status FROM agent_v2_chapter_drafts "
            "WHERE project_id = ? AND draft_id = ?",
            (project_id, draft_id),
        ).fetchone()
        if row is None:
            raise StoryStateError("chapter draft not found")
        current = str(row["writing_task_id"] or "")
        if current and current != task:
            raise StoryStateError(
                f"chapter_draft_task_conflict: 这份草稿已经属于写作任务 {current}"
            )
        report = {
            "draft_id": str(draft_id),
            "writing_task_id": task,
            "previous_task_id": current,
            "already_bound": current == task,
            "dry_run": bool(dry_run),
            "status": str(row["status"]),
        }
        if current == task or dry_run:
            return report
        # 只读检查做完再开写事务：dry-run / already-bound 这两条早退路径不许留下未提交的写锁
        # （上一版就是在这里把库锁住，下一个调用直接 "database is locked"）。
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE agent_v2_chapter_drafts SET writing_task_id = ?, updated_at = ? "
            "WHERE project_id = ? AND draft_id = ?",
            (task, _now(), project_id, draft_id),
        )
        connection.commit()
    return report


def finalize_chapter_draft(
    agent_store: Any,
    *,
    project_id: str,
    session_id: str,
    draft_id: str,
    expected_segment_count: int,
) -> dict[str, Any]:
    """Freeze a contiguous segment set and return the assembled content to the host."""

    _check_store(agent_store, project_id)
    if not 1 <= expected_segment_count <= MAX_CHAPTER_DRAFT_SEGMENTS:
        raise StoryStateError("expected_segment_count is outside the supported range")
    lock = getattr(agent_store, "_lock", None)
    if lock is None:
        raise StoryStateError("chapter draft storage lock is unavailable")
    with lock:
        connection = _connection(agent_store)
        try:
            connection.execute("BEGIN IMMEDIATE")
            draft = _draft_row(
                connection,
                project_id=project_id,
                session_id=session_id,
                draft_id=draft_id,
            )
            if draft is None:
                raise StoryStateError("chapter draft not found in this session")
            status = str(draft["status"])
            if status not in {"building", "ready"}:
                raise StoryStateError(f"chapter draft cannot be finalized while {status}")
            content, actual_count, content_hash = _assemble(
                connection, project_id=project_id, draft=draft
            )
            if actual_count != expected_segment_count:
                raise StoryStateError(
                    f"chapter draft has {actual_count} segments; expected {expected_segment_count}"
                )
            indexes = [
                int(row[0])
                for row in connection.execute(
                    "SELECT segment_index FROM agent_v2_chapter_draft_segments "
                    "WHERE project_id = ? AND draft_id = ? ORDER BY segment_index",
                    (project_id, draft_id),
                ).fetchall()
            ]
            if indexes != list(range(1, expected_segment_count + 1)):
                raise StoryStateError("chapter draft segments must be consecutive and start at 1")
            content_chars = len(content)
            if not content or content_chars > MAX_CHAPTER_DRAFT_CHARS:
                raise StoryStateError("assembled chapter draft is empty or exceeds its character limit")
            if status == "building":
                connection.execute(
                    """UPDATE agent_v2_chapter_drafts
                    SET status = 'ready', segment_count = ?, content_sha256 = ?,
                        content_chars = ?, updated_at = ?
                    WHERE project_id = ? AND session_id = ? AND draft_id = ? AND status = 'building'""",
                    (
                        actual_count,
                        content_hash,
                        content_chars,
                        _now(),
                        project_id,
                        session_id,
                        draft_id,
                    ),
                )
            elif (
                int(draft["segment_count"]) != actual_count
                or int(draft["content_chars"]) != content_chars
                or str(draft["content_sha256"]) != content_hash
            ):
                raise StoryStateError("finalized chapter draft metadata does not match its segments")
            connection.commit()
            return {
                "draft_id": draft_id,
                "chapter_id": str(draft["chapter_id"]),
                "expected_revision_id": str(draft["expected_revision_id"]),
                "base_content_fingerprint": str(draft["base_content_fingerprint"]),
                "segment_count": actual_count,
                "content_chars": content_chars,
                "content_sha256": content_hash,
                "status": "ready",
                "content": content,
            }
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


def get_ready_chapter_draft(
    agent_store: Any, *, project_id: str, session_id: str, draft_id: str
) -> dict[str, Any]:
    """Read and integrity-check one complete draft bound to this project/session."""

    _check_store(agent_store, project_id)
    lock = getattr(agent_store, "_lock", None)
    if lock is None:
        raise StoryStateError("chapter draft storage lock is unavailable")
    with lock, _connection(agent_store) as connection:
        draft = _draft_row(
            connection,
            project_id=project_id,
            session_id=session_id,
            draft_id=draft_id,
        )
        if draft is None:
            raise StoryStateError("chapter draft not found in this session")
        if str(draft["status"]) != "ready":
            raise StoryStateError("chapter draft must be finalized before it can be written")
        content, count, content_hash = _assemble(connection, project_id=project_id, draft=draft)
        if (
            count != int(draft["segment_count"])
            or len(content) != int(draft["content_chars"])
            or content_hash != str(draft["content_sha256"])
            or not content
        ):
            raise StoryStateError("finalized chapter draft integrity check failed")
        return {
            "draft_id": draft_id,
            "chapter_id": str(draft["chapter_id"]),
            "expected_revision_id": str(draft["expected_revision_id"]),
            "base_content_fingerprint": str(draft["base_content_fingerprint"]),
            "segment_count": count,
            "content_chars": len(content),
            "content_sha256": content_hash,
            "status": str(draft["status"]),
            "content": content,
        }


def mark_chapter_draft_stale(
    agent_store: Any, *, project_id: str, session_id: str, draft_id: str
) -> None:
    _check_store(agent_store, project_id)
    with getattr(agent_store, "_lock"), _connection(agent_store) as connection:
        connection.execute(
            "UPDATE agent_v2_chapter_drafts SET status = 'stale', updated_at = ? "
            "WHERE project_id = ? AND session_id = ? AND draft_id = ? AND status IN ('building', 'ready')",
            (_now(), project_id, session_id, draft_id),
        )


def mark_chapter_draft_applied(
    agent_store: Any,
    *,
    project_id: str,
    session_id: str,
    draft_id: str,
    operation_id: str,
) -> None:
    _check_store(agent_store, project_id)
    lock = getattr(agent_store, "_lock", None)
    if lock is None:
        raise StoryStateError("chapter draft storage lock is unavailable")
    with lock, _connection(agent_store) as connection:
        draft = _draft_row(
            connection,
            project_id=project_id,
            session_id=session_id,
            draft_id=draft_id,
        )
        if draft is None:
            raise StoryStateError("chapter draft not found in this session")
        if str(draft["status"]) == "applied":
            if str(draft["applied_operation_id"] or "") != operation_id:
                raise StoryStateError("chapter draft was already applied by another operation")
            return
        if str(draft["status"]) != "ready":
            raise StoryStateError("only a finalized chapter draft can be marked applied")
        connection.execute(
            "UPDATE agent_v2_chapter_drafts SET status = 'applied', applied_operation_id = ?, updated_at = ? "
            "WHERE project_id = ? AND session_id = ? AND draft_id = ? AND status = 'ready'",
            (operation_id, _now(), project_id, session_id, draft_id),
        )

