"""Read-only, author-facing projection of existing story state at one position.

This module composes authoritative rows from StoryStateStore. It deliberately
does not infer chronology, create records, or move domain rules into the HTTP
router or entity detail component.
"""

from __future__ import annotations

from typing import Any

from .story_state import StoryStateError


MAX_RELATIONSHIPS = 100
MAX_EPISODES_PER_RELATIONSHIP = 50
MAX_FACTS = 200
MAX_RELATED_THREADS = 100
MAX_NODES_PER_THREAD = 100


def _limited_rows(rows: list[dict[str, Any]], limit: int) -> tuple[list[dict[str, Any]], bool]:
    return rows[:limit], len(rows) > limit


def _chapter_projection(store: Any, position: dict[str, Any]) -> dict[str, Any] | None:
    chapter_id = position.get("chapter_id")
    if not chapter_id:
        return None
    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        return None
    return {
        "id": chapter["id"],
        "title": chapter["title"],
        "note_path": chapter["note_path"],
    }


def _relationship_projection(
    store: Any, entity_id: str, position_id: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, bool]]:
    raw_relationships = store.list_relationships(entity_id=entity_id, limit=MAX_RELATIONSHIPS + 1)
    relationships, relationships_truncated = _limited_rows(raw_relationships, MAX_RELATIONSHIPS)
    projected: list[dict[str, Any]] = []
    unplaced: list[dict[str, Any]] = []
    episodes_truncated = False

    for relationship in relationships:
        at_position = store.relationship_episode_at(
            relationship["id"], at_position_id=position_id
        )
        raw_episodes = store.list_relationship_episodes(
            relationship["id"], limit=MAX_EPISODES_PER_RELATIONSHIP + 1
        )
        episodes, has_more_episodes = _limited_rows(
            raw_episodes, MAX_EPISODES_PER_RELATIONSHIP
        )
        episodes_truncated = episodes_truncated or has_more_episodes
        unplaced_episodes = [
            episode
            for episode in episodes
            if episode.get("start_position_id") is None
            and episode.get("end_position_id") is None
            and episode.get("origin") != "legacy"
        ]
        if unplaced_episodes:
            unplaced.append(
                {"relationship": relationship, "episodes": unplaced_episodes}
            )
        projected.append(
            {
                "relationship": relationship,
                "at_position": at_position,
                "episodes": episodes,
                "episodes_truncated": has_more_episodes,
            }
        )

    return projected, unplaced, {
        "relationships": relationships_truncated,
        "relationship_episodes": episodes_truncated,
    }


def _fact_projection(store: Any, entity_id: str) -> tuple[list[dict[str, Any]], bool]:
    facts = store.list_facts(entity_id=entity_id, limit=MAX_FACTS)
    has_more = len(facts) == MAX_FACTS and bool(
        store.list_facts(entity_id=entity_id, limit=1, offset=MAX_FACTS)
    )
    return facts, has_more


def _storyline_event_projection(
    store: Any, entity_id: str, position_id: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, bool]]:
    raw_threads = store.list_threads(limit=MAX_RELATED_THREADS + 1)
    threads, threads_truncated = _limited_rows(raw_threads, MAX_RELATED_THREADS)
    related_threads = [
        thread for thread in threads if entity_id in thread.get("entity_ids", [])
    ]
    events_by_id: dict[str, dict[str, Any]] = {}
    untimed_by_id: dict[str, dict[str, Any]] = {}
    nodes_truncated = False

    for thread in related_threads:
        raw_nodes = store.list_thread_nodes(
            thread["id"], limit=MAX_NODES_PER_THREAD + 1
        )
        nodes, has_more_nodes = _limited_rows(raw_nodes, MAX_NODES_PER_THREAD)
        nodes_truncated = nodes_truncated or has_more_nodes
        for node in nodes:
            event_id = node.get("event_id")
            if not event_id:
                continue
            event = store.get_event(event_id)
            if event is None:
                # A dangling or foreign reference must never be reconstructed
                # from the node payload; keep the projection read-only.
                continue
            node_position_id = node.get("position_id")
            event_position_id = event.get("position_id")
            located_position_id = node_position_id or event_position_id
            row = events_by_id.get(event_id) or untimed_by_id.get(event_id)
            if row is None:
                row = {"event": event, "storyline_refs": []}
            row["storyline_refs"].append(
                {
                    "thread_id": thread["id"],
                    "thread_title": thread["title"],
                    "node_id": node["id"],
                    "stage": node["stage"],
                    "position_id": node_position_id,
                    "occurrence": node["occurrence"],
                    "evidence": node["evidence"],
                }
            )
            if located_position_id == position_id:
                events_by_id[event_id] = row
                untimed_by_id.pop(event_id, None)
            elif located_position_id is None and event_id not in events_by_id:
                untimed_by_id[event_id] = row

    ordered_events = sorted(
        events_by_id.values(),
        key=lambda row: (
            row["event"].get("created_at") or "",
            row["event"]["id"],
        ),
    )
    ordered_untimed = sorted(
        untimed_by_id.values(),
        key=lambda row: (
            row["event"].get("created_at") or "",
            row["event"]["id"],
        ),
    )
    return ordered_events, ordered_untimed, {
        "threads": threads_truncated,
        "thread_nodes": nodes_truncated,
    }


def project_entity_timeline(
    store: Any, entity_id: str, position_id: str
) -> dict[str, Any]:
    """Compose a bounded view of an entity's records at an explicit position."""

    entity = store.get_entity(entity_id)
    if entity is None:
        raise StoryStateError("entity not found")
    position = store.get_position(position_id)
    if position is None:
        raise StoryStateError("position not found")

    relationships, unplaced_relationships, relationship_truncation = (
        _relationship_projection(store, entity_id, position_id)
    )
    facts, facts_truncated = _fact_projection(store, entity_id)
    events, untimed_events, event_truncation = _storyline_event_projection(
        store, entity_id, position_id
    )
    entity_state = store.story_state_at_position(entity_id, position_id)
    truncation = {
        **relationship_truncation,
        "facts": facts_truncated,
        **event_truncation,
    }

    return {
        "entity": entity,
        "position": {
            **position,
            "chapter": _chapter_projection(store, position),
        },
        "relationships": relationships,
        "unplaced_relationships": unplaced_relationships,
        "events": events,
        "untimed_events": untimed_events,
        # Facts only have ISO valid_from/valid_to in the current model, not a
        # StoryPosition key. Keep their author evidence visible without
        # pretending a calendar date identifies a story position.
        "untimed_facts": facts,
        "entity_state": entity_state,
        "coverage": {
            "relationship_count": len(relationships),
            "unplaced_relationship_count": len(unplaced_relationships),
            "event_count": len(events),
            "untimed_event_count": len(untimed_events),
            "fact_count": len(facts),
            "state_field_count": len(entity_state.get("fields") or []),
            "truncated": truncation,
        },
    }
