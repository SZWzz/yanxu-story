"""Story-state agent_memory write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .story_state_base import (
    CHAPTER_STATUSES,
    COGNITION_BEARING_RECORD_TYPES,
    COGNITION_STANCES,
    COGNITION_STANCE_ALIASES,
    COGNITION_STANCE_EPISTEMICS,
    ENTITY_KINDS,
    ENTITY_STATUSES,
    FACT_STATUSES,
    PROJECT_ID_RE,
    PROPOSAL_STATUSES,
    RELATION_CONFIDENCES,
    RELATION_SOURCES,
    RELATION_STATUSES,
    RELATION_TYPES,
    RELATION_TYPE_ALIASES,
    RELATION_VISIBILITIES,
    SCOPE_RECORD_TYPES,
    SCHEMA_NAME,
    SCHEMA_VERSION,
    STORY_ENTITY_NAME_MAX_CHARS,
    STORY_ENTITY_SUMMARY_MAX_CHARS,
    STORY_QUERY_MAX_CHARS,
    THREAD_STATUSES,
    VISIBILITY_CARRIER_TABLES,
    StoryRevisionError,
    StoryStateError,
    _json_value,
    _now,
    _pagination_window,
    canonical_relation_type,
)
from .story_timeline_rules import (
    EPISODE_OCCURRENCES,
    EPISODE_ORIGINS,
    POSITION_EDGE_KINDS,
    THREAD_NODE_STAGES,
    THREAD_NODE_STAGE_ALIASES,
    THREAD_NODE_STAGE_LABELS,
    StoryTimelineRuleError,
    interval_for_episode,
    intervals_conflict,
    resolve_thread_node_stage,
)
from . import story_commit_protocol


def get_agent_profile(store: Any, project_id: str | None=None) -> dict[str, Any]:
        """Return the stable Agent identity for one known project."""

        target = store._validate_project_id(project_id or store.project_id)
        with store._connect() as connection:
            project = connection.execute(
                "SELECT 1 FROM projects WHERE id = ?",
                (target,),
            ).fetchone()
            if project is None:
                raise StoryStateError(f"project not found: {target}")
        with store._agent_connect() as connection:
            return store._ensure_agent_profile(connection, target)


def bump_agent_memory_revision(store: Any, *, expected_revision: int | None=None) -> dict[str, Any]:
        """Advance the Agent memory CAS revision after a successful mutation."""

        now = _now()
        with store._connect() as story_connection:
            project = story_connection.execute(
                "SELECT 1 FROM projects WHERE id = ?", (store.project_id,)
            ).fetchone()
        if project is None:
            raise StoryStateError(f"project not found: {store.project_id}")
        with store._agent_connect() as connection:
            profile = store._ensure_agent_profile(connection, store.project_id)
            current = int(profile.get("memory_revision") or 0)
            if expected_revision is not None and current != int(expected_revision):
                raise StoryStateError(
                    f"agent memory revision conflict: expected {expected_revision}, current {current}"
                )
            cursor = connection.execute(
                """
                UPDATE agent_profiles
                SET memory_revision = ?, updated_at = ?
                WHERE id = ? AND project_id = ? AND memory_revision = ?
                """,
                (current + 1, now, profile["id"], store.project_id, current),
            )
            if cursor.rowcount != 1:
                raise StoryStateError("agent memory revision changed before it was saved")
            updated = connection.execute(
                "SELECT * FROM agent_profiles WHERE id = ? AND project_id = ?",
                (profile["id"], store.project_id),
            ).fetchone()
        if updated is None:
            raise StoryStateError("agent profile disappeared during memory update")
        return dict(updated)
