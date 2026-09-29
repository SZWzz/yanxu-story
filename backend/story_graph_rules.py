"""Pure Story graph DTO assembly.

The store owns project-scoped reads; this module only maps those rows to the
stable graph shape consumed by the HTTP and Agent adapters.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping


def build_story_graph(
    *,
    entities: Iterable[Mapping[str, Any]],
    chapters: Iterable[Mapping[str, Any]],
    threads: Iterable[Mapping[str, Any]],
    relationships: Iterable[Mapping[str, Any]],
    facts: Iterable[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Build the legacy full-graph DTO without storage or runtime dependencies."""
    thread_rows = [dict(thread) for thread in threads]
    nodes: list[dict[str, Any]] = [
        {
            "id": entity["id"],
            "type": "entity",
            "kind": entity["kind"],
            "label": entity["name"],
            "status": entity["status"],
        }
        for entity in entities
    ]
    nodes.extend(
        {
            "id": chapter["id"],
            "type": "chapter",
            "label": chapter["title"],
            "status": chapter["status"],
        }
        for chapter in chapters
    )
    nodes.extend(
        {
            "id": thread["id"],
            "type": "thread",
            "label": thread["title"],
            "status": thread["status"],
        }
        for thread in thread_rows
    )

    edges: list[dict[str, Any]] = [
        {
            "id": relationship["id"],
            "source": relationship["source_entity_id"],
            "target": relationship["target_entity_id"],
            "type": relationship["relation_type"],
            "status": relationship["status"],
        }
        for relationship in relationships
    ]
    edges.extend(
        {
            "id": fact["id"],
            "source": fact["subject_entity_id"],
            "target": fact["object_entity_id"],
            "type": "fact",
            "label": fact["predicate"],
            "status": fact["status"],
        }
        for fact in facts
        if fact.get("object_entity_id")
    )
    for thread in thread_rows:
        for entity_id in thread["entity_ids"]:
            edges.append(
                {
                    "id": f"{thread['id']}:{entity_id}",
                    "source": thread["id"],
                    "target": entity_id,
                    "type": "thread",
                    "status": thread["status"],
                }
            )
        for chapter_id in thread["chapter_ids"]:
            edges.append(
                {
                    "id": f"{thread['id']}:{chapter_id}",
                    "source": thread["id"],
                    "target": chapter_id,
                    "type": "thread",
                    "status": thread["status"],
                }
            )
    return {"nodes": nodes, "edges": edges}
