"""Deterministic, project-scoped story cards used to seed narrative direction."""

from __future__ import annotations

import hashlib
import json
import random
import secrets
from typing import Any
import uuid

from ..storage.db import ProjectSession, json_dumps


class CardError(RuntimeError):
    """Raised when a card set cannot be created or changed safely."""


CARD_TYPES = ("event", "conflict", "revelation", "cost", "image")

CARD_LIBRARY: tuple[dict[str, Any], ...] = (
    {
        "type": "event",
        "title": "External event",
        "instruction": "Introduce an external event that breaks the current balance and needs a response in this chapter.",
        "weight": 1.0,
    },
    {
        "type": "conflict",
        "title": "Core conflict",
        "instruction": "Put the chapter goal and its resistance into direct collision, with an immediate cost.",
        "weight": 1.0,
    },
    {
        "type": "revelation",
        "title": "Revelation",
        "instruction": "Reveal information that changes a reader or character judgment while preserving the necessary mystery.",
        "weight": 1.0,
    },
    {
        "type": "cost",
        "title": "Required cost",
        "instruction": "Make the character give up a resource, relationship, time, or safety to advance the goal.",
        "weight": 1.0,
    },
    {
        "type": "image",
        "title": "Resonant image",
        "instruction": "Use a concrete image to carry the theme and leave an echo at the ending.",
        "weight": 1.0,
    },
)


def _fingerprint(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json_dumps(payload).encode("utf-8")).hexdigest()


def _chapter_snapshot(session: ProjectSession, chapter_id: str) -> dict[str, Any]:
    connection = session.connect()
    try:
        row = connection.execute(
            """SELECT c.id, c.current_revision_id, c.current_contract_revision_id,
                      p.head_commit_id, c.display_order
               FROM chapters c JOIN project_meta p ON p.project_id = c.project_id
               WHERE c.id = ? AND c.project_id = ?""",
            (chapter_id, session.project_id),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        raise CardError("chapter_not_found")
    return {
        "chapter_id": row[0],
        "chapter_revision_id": row[1],
        "contract_revision_id": row[2],
        "head_commit_id": row[3],
        "display_order": row[4],
    }


def _assert_snapshot_current(connection: Any, session: ProjectSession, chapter_id: str, expected_revision_id: str) -> dict[str, Any]:
    row = connection.execute(
        """SELECT c.current_revision_id, c.current_contract_revision_id,
                  p.head_commit_id, c.display_order
           FROM chapters c JOIN project_meta p ON p.project_id = c.project_id
           WHERE c.id = ? AND c.project_id = ?""",
        (chapter_id, session.project_id),
    ).fetchone()
    if row is None:
        raise CardError("chapter_not_found")
    if row[0] != expected_revision_id:
        raise CardError("card_stale")
    return {
        "chapter_id": chapter_id,
        "chapter_revision_id": row[0],
        "contract_revision_id": row[1],
        "head_commit_id": row[2],
        "display_order": row[3],
    }


def _card_payload(item: dict[str, Any], *, position: int, locked: bool = False) -> dict[str, Any]:
    return {
        "type": item["type"],
        "title": item["title"],
        "instruction": item["instruction"],
        "weight": float(item.get("weight", 1.0)),
        "position": position,
        "locked": bool(locked),
        "status": "ready",
    }


def draw_card_set(
    session: ProjectSession,
    *,
    chapter_id: str,
    expected_revision_id: str,
    count: int = 3,
    seed: int | None = None,
    locked_card_ids: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Draw a deterministic set of distinct cards bound to a revision."""

    if not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > len(CARD_LIBRARY):
        raise CardError("count must be between 1 and 5")
    snapshot = _chapter_snapshot(session, chapter_id)
    if snapshot["chapter_revision_id"] != expected_revision_id:
        raise CardError("card_stale")
    actual_seed = int(seed) if seed is not None else secrets.randbelow(2**31)
    input_data: dict[str, Any] = {
        **snapshot,
        "seed": actual_seed,
        "count": count,
        "locked_card_ids": list(locked_card_ids),
        "card_types": list(CARD_TYPES),
    }
    fingerprint = _fingerprint(input_data)
    card_set_id = f"card-set-{uuid.uuid4()}"
    selected = random.Random(actual_seed).sample(CARD_LIBRARY, count)
    with session.transaction() as connection:
        _assert_snapshot_current(connection, session, chapter_id, expected_revision_id)
        connection.execute(
            "INSERT INTO card_sets (id, project_id, chapter_id, input_fingerprint, input_json) VALUES (?, ?, ?, ?, ?)",
            (card_set_id, session.project_id, chapter_id, fingerprint, json_dumps(input_data)),
        )
        for position, item in enumerate(selected):
            card = _card_payload(item, position=position, locked=False)
            connection.execute(
                """INSERT INTO story_cards
                   (id, card_set_id, project_id, type, title, instruction, weight, position, locked, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"card-{uuid.uuid4()}",
                    card_set_id,
                    session.project_id,
                    card["type"],
                    card["title"],
                    card["instruction"],
                    card["weight"],
                    position,
                    0,
                    card["status"],
                ),
            )
    result = get_card_set(session, card_set_id)
    if result is None:
        raise CardError("card_set_not_found")
    return result


def get_card_set(session: ProjectSession, card_set_id: str) -> dict[str, Any] | None:
    connection = session.connect()
    try:
        card_set = connection.execute(
            "SELECT id, chapter_id, input_fingerprint, input_json, status, created_at FROM card_sets WHERE id = ? AND project_id = ?",
            (card_set_id, session.project_id),
        ).fetchone()
        if card_set is None:
            return None
        cards = connection.execute(
            """SELECT id, type, title, instruction, weight, position, locked, status
               FROM story_cards WHERE card_set_id = ? AND project_id = ? ORDER BY position""",
            (card_set_id, session.project_id),
        ).fetchall()
    finally:
        connection.close()
    return {
        "id": card_set[0],
        "chapter_id": card_set[1],
        "input_fingerprint": card_set[2],
        "input": json.loads(card_set[3]),
        "status": card_set[4],
        "created_at": card_set[5],
        "cards": [
            {
                "id": row[0],
                "type": row[1],
                "title": row[2],
                "instruction": row[3],
                "weight": row[4],
                "position": row[5],
                "locked": bool(row[6]),
                "status": row[7],
            }
            for row in cards
        ],
    }


def _load_card_set_for_update(connection: Any, session: ProjectSession, card_set_id: str, card_id: str) -> tuple[Any, Any]:
    row = connection.execute(
        """SELECT s.id, s.chapter_id, s.input_json, c.id, c.type, c.locked, c.position
           FROM card_sets s JOIN story_cards c ON c.card_set_id = s.id
           WHERE s.id = ? AND c.id = ? AND s.project_id = ? AND c.project_id = ?""",
        (card_set_id, card_id, session.project_id, session.project_id),
    ).fetchone()
    if row is None:
        raise CardError("card_not_found")
    return row, json.loads(row[2])


def _update_input(connection: Any, card_set_id: str, input_data: dict[str, Any]) -> None:
    connection.execute(
        "UPDATE card_sets SET input_json = ?, input_fingerprint = ? WHERE id = ?",
        (json_dumps(input_data), _fingerprint(input_data), card_set_id),
    )


def set_card_lock(session: ProjectSession, *, card_set_id: str, card_id: str, locked: bool) -> dict[str, Any]:
    if not isinstance(locked, bool):
        raise CardError("locked must be boolean")
    with session.transaction() as connection:
        row, input_data = _load_card_set_for_update(connection, session, card_set_id, card_id)
        connection.execute(
            "UPDATE story_cards SET locked = ? WHERE id = ? AND card_set_id = ? AND project_id = ?",
            (1 if locked else 0, card_id, card_set_id, session.project_id),
        )
        lock_ids = {str(value) for value in input_data.get("locked_card_ids", [])}
        if locked:
            lock_ids.add(card_id)
        else:
            lock_ids.discard(card_id)
        input_data["locked_card_ids"] = sorted(lock_ids)
        _update_input(connection, card_set_id, input_data)
    result = get_card_set(session, card_set_id)
    if result is None:
        raise CardError("card_set_not_found")
    return result


def replace_card(session: ProjectSession, *, card_set_id: str, card_id: str, seed: int) -> dict[str, Any]:
    try:
        actual_seed = int(seed)
    except (TypeError, ValueError) as exc:
        raise CardError("seed must be an integer") from exc
    with session.transaction() as connection:
        row, input_data = _load_card_set_for_update(connection, session, card_set_id, card_id)
        snapshot = _assert_snapshot_current(
            connection,
            session,
            row[1],
            str(input_data.get("chapter_revision_id", "")),
        )
        if bool(row[5]):
            raise CardError("card_locked")
        existing_types = {
            item[0]
            for item in connection.execute(
                "SELECT type FROM story_cards WHERE card_set_id = ? AND project_id = ?",
                (card_set_id, session.project_id),
            ).fetchall()
            if item[0] != row[4]
        }
        choices = [item for item in CARD_LIBRARY if item["type"] not in existing_types]
        if not choices:
            choices = list(CARD_LIBRARY)
        replacement = random.Random(actual_seed).choice(choices)
        card = _card_payload(replacement, position=row[6], locked=False)
        connection.execute(
            """UPDATE story_cards SET type = ?, title = ?, instruction = ?, weight = ?, status = 'ready'
               WHERE id = ? AND card_set_id = ? AND project_id = ?""",
            (card["type"], card["title"], card["instruction"], card["weight"], card_id, card_set_id, session.project_id),
        )
        replacements = dict(input_data.get("replacement_seeds", {}))
        replacements[card_id] = actual_seed
        input_data["replacement_seeds"] = replacements
        input_data.update({key: snapshot[key] for key in ("chapter_revision_id", "contract_revision_id", "head_commit_id")})
        _update_input(connection, card_set_id, input_data)
    result = get_card_set(session, card_set_id)
    if result is None:
        raise CardError("card_set_not_found")
    return result
