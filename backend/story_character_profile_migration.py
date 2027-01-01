"""Move already adopted book voices into their owning character profiles once."""

from __future__ import annotations

import json
import sqlite3
import uuid

from .story_blueprint_rules import blueprint_content_hash, normalize_book_content
from .story_character_profile_rules import VOICE_FIELDS, encode_profile_field, normalize_character_profile
from .story_state_base import _now


def upgrade_character_voice_fields(connection: sqlite3.Connection) -> dict[str, int]:
    """Add columns and backfill together. The columns are the migration marker.

    Archived revisions and proposal drafts stay untouched. Reopening an upgraded
    vault cannot resurrect a card after the author clears or edits the profile.
    Return the number of newly inserted rows per project for backup reconciliation.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(story_entity_profiles)")}
    missing = [field for field in VOICE_FIELDS if field not in columns]
    if not missing:
        return {}
    inserted = {}
    connection.execute("SAVEPOINT character_voice_upgrade")
    try:
        for field in missing:
            connection.execute(f"ALTER TABLE story_entity_profiles ADD COLUMN {field} TEXT")
        for project_id, content_json, expected_hash in connection.execute(
            """SELECT h.project_id, r.content_json, r.content_hash
               FROM story_blueprint_heads h JOIN story_blueprint_revisions r
                 ON r.project_id = h.project_id AND r.scope_key = h.scope_key
                AND r.id = h.current_revision_id
               WHERE h.scope_key = 'book'"""
        ):
            inserted[project_id] = _copy_adopted_cards(connection, project_id, content_json, expected_hash)
    except BaseException:
        connection.execute("ROLLBACK TO character_voice_upgrade")
        raise
    finally:
        connection.execute("RELEASE character_voice_upgrade")
    return inserted


def _copy_adopted_cards(
    connection: sqlite3.Connection, project_id: str, content_json: str, expected_hash: str
) -> int:
    # Match the book service's alignment check. Unverified content stays in
    # the original edition for inspection and must not become character data.
    try:
        book = normalize_book_content(json.loads(content_json))
        if blueprint_content_hash(book) != expected_hash:
            return 0
    except (ValueError, TypeError, RecursionError):
        return 0
    inserted = 0
    for card in book.get("character_voice_cards", ()):
        entity_id = card["entity_id"]
        voice = normalize_character_profile({k: card[k] for k in VOICE_FIELDS if k in card})
        if not voice:
            continue
        stamp = _now()
        values = [encode_profile_field(field, voice.get(field)) for field in VOICE_FIELDS]
        existing = connection.execute(
            "SELECT 1 FROM story_entity_profiles WHERE project_id = ? AND entity_id = ?",
            (project_id, entity_id),
        ).fetchone()
        cursor = connection.execute(
            """INSERT INTO story_entity_profiles
               (project_id, entity_id, speech_traits, catchphrases, taboo_phrases, dialogue_example, updated_at)
               SELECT project_id, id, ?, ?, ?, ?, ? FROM entities
               WHERE project_id = ? AND id = ? AND kind = 'character'
               ON CONFLICT(project_id, entity_id) DO UPDATE SET
                  speech_traits = excluded.speech_traits, catchphrases = excluded.catchphrases,
                  taboo_phrases = excluded.taboo_phrases, dialogue_example = excluded.dialogue_example,
                  updated_at = excluded.updated_at
               WHERE speech_traits IS NULL AND catchphrases IS NULL
                 AND taboo_phrases IS NULL AND dialogue_example IS NULL""",
            (*values, stamp, project_id, entity_id),
        )
        if cursor.rowcount:
            if existing is None:
                inserted += 1
            # A stale pre-upgrade editor must not replace the imported fields.
            connection.execute(
                "UPDATE entities SET revision_id = ?, updated_at = ? WHERE project_id = ? AND id = ?",
                (f"rev_{uuid.uuid4().hex}", stamp, project_id, entity_id),
            )
    return inserted
