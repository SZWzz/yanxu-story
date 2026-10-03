"""Project-scoped cleanup for indirect references to Story records.

This module owns only SQLite side-table deletion. Markdown and vault media are
handled by their existing document and asset boundaries.
"""

from __future__ import annotations

from typing import Any


_REFERENCE_TABLES = (
    "story_cognitions",
    "story_disclosures",
    "story_visibility_grants",
    "story_assets",
)


def delete_record_references(connection: Any, store: Any, record_type: str, record_id: str) -> None:
    """Remove indirect rows that point to a deleted entity, relationship, or fact."""

    clean_type = str(record_type or "").strip().lower()
    clean_id = str(record_id or "").strip()
    if clean_type not in {"entity", "relationship", "fact"} or not clean_id:
        return

    for table in _REFERENCE_TABLES:
        if table == "story_disclosures" and clean_type == "entity":
            connection.execute(
                "DELETE FROM story_disclosures WHERE project_id = ? AND "
                "((record_type = ? AND record_id = ?) OR audience = ?)",
                (store.project_id, clean_type, clean_id, clean_id),
            )
        else:
            connection.execute(
                f"DELETE FROM {table} WHERE project_id = ? AND record_type = ? AND record_id = ?",
                (store.project_id, clean_type, clean_id),
            )
