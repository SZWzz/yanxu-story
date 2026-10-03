"""Unified note + story knowledge graph projection and backlink views."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import note_index
from .note_tags import normalize_tag
from .story_rag import retrieve_story_context
from .story_state import StoryStateError, StoryStateStore
from .utils import get_backlinks, scan_notes_fast_walk


GRAPH_VIEWS = {"documents", "story", "unified", "rag"}


GRAPH_NODE_TYPES = {
    "note",
    "folder",
    "chapter",
    "entity",
    "fact",
    "relationship",
    "thread",
    "tag",
    "retrieval_hit",
}


def _note_node_id(view: str, path: str) -> str:
    return path if view == "documents" else f"note:{path}"


def _add_node(nodes: dict[str, dict[str, Any]], node: Mapping[str, Any]) -> None:
    node_id = str(node["id"])
    if node_id not in nodes:
        nodes[node_id] = dict(node)


def _add_edge(
    edges: list[dict[str, Any]],
    seen: set[tuple[str, str, str]],
    *,
    source: str,
    target: str,
    edge_type: str,
    **extra: Any,
) -> None:
    key = (source, target, edge_type)
    if key in seen:
        return
    seen.add(key)
    edge = {"id": f"{edge_type}:{source}:{target}", "source": source, "target": target, "type": edge_type}
    edge.update(extra)
    edges.append(edge)


def _derive_backlink_edges(
    edges: Iterable[Mapping[str, Any]],
    node_ids: set[str],
) -> list[dict[str, Any]]:
    """Expose incoming document references as a graph dimension.

    The canonical graph keeps one directed link edge. Backlinks are a
    reversible projection of those edges, so this DTO never creates a second
    persisted fact or changes the graph's canonical edge list.
    """
    derived: list[dict[str, Any]] = []
    for edge in edges:
        reference_type = str(edge.get("type", ""))
        if reference_type not in {"wikilink", "markdown_link"}:
            continue
        source = str(edge.get("source", ""))
        target = str(edge.get("target", ""))
        if source not in node_ids or target not in node_ids:
            continue
        derived.append(
            {
                "id": f"backlink:{source}:{target}",
                "source": source,
                "target": target,
                "type": "backlink",
                "metadata": {
                    "direction": "incoming",
                    "reference_type": reference_type,
                    "canonical_edge_id": edge.get("id", ""),
                },
            }
        )
    return sorted(derived, key=lambda item: (item["source"], item["target"]))


def _evidence_source_path(evidence: Mapping[str, Any]) -> str:
    source = str(evidence.get("source", "")).strip().replace("\\", "/")
    return source


def _build_graph_base(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    view: str,
    query: str = "",
    limit: int = 500,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    if view not in GRAPH_VIEWS:
        raise StoryStateError("unsupported graph view")
    root = Path(notes_root).expanduser().resolve()
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    note_paths: set[str] = set()

    include_documents = view in {"documents", "unified", "rag"}
    include_story = view in {"story", "unified", "rag"}
    if include_documents:
        notes, folders = scan_notes_fast_walk(str(root), include_media=True)
        note_paths = {note["path"] for note in notes if note.get("type") == "note"}
        for note in notes:
            if note.get("type") != "note":
                continue
            path = str(note["path"])
            _add_node(
                nodes,
                {
                    "id": _note_node_id(view, path),
                    "type": "note",
                    "label": note.get("name") or Path(path).stem,
                    "project_id": store.project_id,
                    "path": path,
                    "source_ref": f"note:{path}",
                    "tags": list(note.get("tags") or []),
                    "metadata": {"folder": note.get("folder", ""), "modified": note.get("modified", "")},
                },
            )
        if view == "unified":
            for folder in folders:
                _add_node(
                    nodes,
                    {
                        "id": f"folder:{folder}",
                        "type": "folder",
                        "label": folder,
                        "project_id": store.project_id,
                        "source_ref": f"folder:{folder}",
                    },
                )
            for path in sorted(note_paths):
                folder = str(Path(path).parent).replace("\\", "/")
                if folder != "." and f"folder:{folder}" in nodes:
                    _add_edge(
                        edges,
                        seen_edges,
                        source=_note_node_id(view, path),
                        target=f"folder:{folder}",
                        edge_type="folder_document",
                    )

        _note_paths, link_edges = note_index.get_graph_data(str(root))
        for source, target, link_type in link_edges:
            if source not in note_paths or target not in note_paths:
                continue
            _add_edge(
                edges,
                seen_edges,
                source=_note_node_id(view, source),
                target=_note_node_id(view, target),
                edge_type=link_type,
            )

        if view == "unified":
            tag_counts = note_index.get_all_tags(str(root))
            for tag in sorted(tag_counts):
                tag_id = f"tag:{normalize_tag(tag)}"
                _add_node(
                    nodes,
                    {
                        "id": tag_id,
                        "type": "tag",
                        "label": tag,
                        "project_id": store.project_id,
                        "source_ref": tag_id,
                        "count": tag_counts[tag],
                    },
                )
                for path in sorted(note_index.get_paths_for_tag(tag, str(root))):
                    if path in note_paths:
                        _add_edge(
                            edges,
                            seen_edges,
                            source=_note_node_id(view, path),
                            target=tag_id,
                            edge_type="tag_document",
                        )

    if include_story:
        chapters = store.list_chapters()
        entities = store.list_entities(status=None)
        facts = store.list_facts()
        relationships = store.list_relationships()
        threads = store.list_threads()
        entity_ids = {entity["id"] for entity in entities}

        for entity in entities:
            _add_node(
                nodes,
                {
                    "id": f"entity:{entity['id']}",
                    "type": "entity",
                    "kind": entity["kind"],
                    "label": entity["name"],
                    "status": entity["status"],
                    "project_id": store.project_id,
                    "source_ref": f"entity:{entity['id']}",
                    "metadata": {"summary": entity.get("summary", ""), "aliases": entity.get("aliases", [])},
                },
            )
        for chapter in chapters:
            _add_node(
                nodes,
                {
                    "id": f"chapter:{chapter['id']}",
                    "type": "chapter",
                    "label": chapter["title"],
                    "status": chapter["status"],
                    "project_id": store.project_id,
                    "source_ref": f"chapter:{chapter['id']}",
                    "note_path": chapter.get("note_path", ""),
                    "metadata": {"contract": chapter.get("contract", {}), "pov_entity_id": chapter.get("pov_entity_id")},
                },
            )
            chapter_id = f"chapter:{chapter['id']}"
            participant_ids = list(chapter.get("participant_entity_ids") or [])
            if chapter.get("pov_entity_id"):
                participant_ids.insert(0, chapter["pov_entity_id"])
            for entity_id in dict.fromkeys(participant_ids):
                if entity_id in entity_ids:
                    _add_edge(
                        edges,
                        seen_edges,
                        source=chapter_id,
                        target=f"entity:{entity_id}",
                        edge_type="chapter_entity",
                    )
            note_path = str(chapter.get("note_path") or "").replace("\\", "/")
            if view == "unified" and note_path in note_paths:
                _add_edge(
                    edges,
                    seen_edges,
                    source=chapter_id,
                    target=_note_node_id(view, note_path),
                    edge_type="chapter_document",
                )
        for fact in facts:
            fact_id = f"fact:{fact['id']}"
            _add_node(
                nodes,
                {
                    "id": fact_id,
                    "type": "fact",
                    "label": fact["predicate"],
                    "status": fact["status"],
                    "project_id": store.project_id,
                    "source_ref": fact_id,
                    "metadata": {"notes": fact.get("notes", ""), "object_value": fact.get("object_value") or ""},
                },
            )
            subject = fact.get("subject_entity_id")
            object_entity = fact.get("object_entity_id")
            if subject in entity_ids:
                _add_edge(edges, seen_edges, source=fact_id, target=f"entity:{subject}", edge_type="fact_entity")
            if object_entity in entity_ids:
                _add_edge(edges, seen_edges, source=fact_id, target=f"entity:{object_entity}", edge_type="fact_entity")
            if subject in entity_ids and object_entity in entity_ids:
                _add_edge(
                    edges,
                    seen_edges,
                    source=f"entity:{subject}",
                    target=f"entity:{object_entity}",
                    edge_type="fact",
                    label=fact["predicate"],
                    status=fact["status"],
                )
            if view == "unified":
                _add_evidence_edges(edges, seen_edges, fact_id, fact.get("evidence", []), note_paths, view, nodes, store)

        for relationship in relationships:
            relationship_id = f"relationship:{relationship['id']}"
            _add_node(
                nodes,
                {
                    "id": relationship_id,
                    "type": "relationship",
                    "label": relationship["relation_type"],
                    "status": relationship["status"],
                    "project_id": store.project_id,
                    "source_ref": relationship_id,
                    "metadata": {"confidence": relationship.get("confidence", ""), "visibility": relationship.get("visibility", "")},
                },
            )
            source_entity = relationship.get("source_entity_id")
            target_entity = relationship.get("target_entity_id")
            if source_entity in entity_ids and target_entity in entity_ids:
                _add_edge(
                    edges,
                    seen_edges,
                    source=f"entity:{source_entity}",
                    target=f"entity:{target_entity}",
                    edge_type=relationship["relation_type"],
                    status=relationship["status"],
                    relationship_id=relationship["id"],
                )
                _add_edge(edges, seen_edges, source=relationship_id, target=f"entity:{source_entity}", edge_type="relationship_entity")
                _add_edge(edges, seen_edges, source=relationship_id, target=f"entity:{target_entity}", edge_type="relationship_entity")
            if view == "unified":
                _add_evidence_edges(
                    edges,
                    seen_edges,
                    relationship_id,
                    relationship.get("evidence", []),
                    note_paths,
                    view,
                    nodes,
                    store,
                )

        for thread in threads:
            thread_id = f"thread:{thread['id']}"
            _add_node(
                nodes,
                {
                    "id": thread_id,
                    "type": "thread",
                    "label": thread["title"],
                    "status": thread["status"],
                    "project_id": store.project_id,
                    "source_ref": thread_id,
                    "metadata": {"summary": thread.get("summary", "")},
                },
            )
            for entity_id in thread.get("entity_ids", []):
                if entity_id in entity_ids:
                    _add_edge(edges, seen_edges, source=thread_id, target=f"entity:{entity_id}", edge_type="thread_entity")
            for chapter_id in thread.get("chapter_ids", []):
                if f"chapter:{chapter_id}" in nodes:
                    _add_edge(edges, seen_edges, source=thread_id, target=f"chapter:{chapter_id}", edge_type="thread_chapter")

    if view == "rag":
        if query.strip():
            retrieval = retrieve_story_context(root, store, query, limit=min(limit, 100), include_story_data=True)
            for result in retrieval.get("results", []):
                source_id = str(result.get("id") or "")
                if not source_id:
                    continue
                hit_id = f"retrieval:{source_id}"
                _add_node(
                    nodes,
                    {
                        "id": hit_id,
                        "type": "retrieval_hit",
                        "label": result.get("title") or result.get("path") or source_id,
                        "project_id": store.project_id,
                        "source_ref": source_id,
                        "score": result.get("score", 0),
                        "snippet": result.get("snippet", ""),
                        "metadata": {"query": query, "matched_terms": result.get("matched_terms", [])},
                    },
                )
                if source_id in nodes:
                    _add_edge(edges, seen_edges, source=hit_id, target=source_id, edge_type="retrieval_hit")
            for result in retrieval.get("story_results", []):
                source_id = f"{result.get('type', 'story')}:{result.get('id', '')}"
                if source_id.endswith(":"):
                    continue
                hit_id = f"retrieval:{source_id}"
                _add_node(
                    nodes,
                    {
                        "id": hit_id,
                        "type": "retrieval_hit",
                        "label": result.get("label") or source_id,
                        "project_id": store.project_id,
                        "source_ref": source_id,
                        "score": result.get("score", 0),
                        "snippet": result.get("summary", ""),
                        "metadata": {"query": query},
                    },
                )
                if source_id in nodes:
                    _add_edge(edges, seen_edges, source=hit_id, target=source_id, edge_type="retrieval_hit")

    return nodes, edges, {"note_paths": note_paths, "query": query}


def _add_evidence_edges(
    edges: list[dict[str, Any]],
    seen_edges: set[tuple[str, str, str]],
    source_id: str,
    evidence: Iterable[Mapping[str, Any]],
    note_paths: set[str],
    view: str,
    nodes: dict[str, dict[str, Any]],
    store: StoryStateStore,
) -> None:
    for item in evidence:
        path = _evidence_source_path(item)
        if not path or path not in note_paths or view != "unified":
            continue
        target_id = _note_node_id(view, path)
        _add_edge(
            edges,
            seen_edges,
            source=source_id,
            target=target_id,
            edge_type="evidence_document",
            locator=item.get("locator", ""),
            quote=item.get("quote", ""),
            revision_id=item.get("revision_id", ""),
        )


def build_unified_graph(
    notes_root: str | Path,
    store: StoryStateStore,
    *,
    view: str = "documents",
    node_types: Iterable[str] | None = None,
    edge_types: Iterable[str] | None = None,
    tag: str | None = None,
    root: str | None = None,
    depth: int = 1,
    query: str = "",
    limit: int = 500,
) -> dict[str, Any]:
    """Return a filtered, project-scoped graph DTO."""

    if not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise StoryStateError("limit must be between 1 and 1000")
    if not isinstance(depth, int) or not 0 <= depth <= 8:
        raise StoryStateError("depth must be between 0 and 8")
    requested_nodes = {str(item).strip() for item in (node_types or ()) if str(item).strip()}
    requested_edges = {str(item).strip() for item in (edge_types or ()) if str(item).strip()}
    invalid_nodes = requested_nodes - GRAPH_NODE_TYPES
    if invalid_nodes:
        raise StoryStateError(f"unsupported graph node type: {sorted(invalid_nodes)[0]}")

    nodes, edges, meta = _build_graph_base(notes_root, store, view=view, query=query, limit=limit)
    if tag:
        normalized_tag = normalize_tag(tag)
        if view == "documents":
            matching_paths = note_index.get_paths_for_tag(normalized_tag, str(notes_root))
            nodes = {node_id: node for node_id, node in nodes.items() if node.get("path") in matching_paths}
        else:
            matching_paths = note_index.get_paths_for_tag(normalized_tag, str(notes_root))
            allowed = {
                node_id
                for node_id, node in nodes.items()
                if node.get("path") in matching_paths
                or (node.get("type") == "tag" and normalize_tag(node.get("label")) == normalized_tag)
            }
            # Keep the immediate story/document neighborhood so a tag can
            # reveal its chapter and linked canon without drawing everything.
            for edge in edges:
                if edge["source"] in allowed or edge["target"] in allowed:
                    allowed.add(edge["source"])
                    allowed.add(edge["target"])
            nodes = {node_id: node for node_id, node in nodes.items() if node_id in allowed}

    if query.strip() and view != "rag":
        needle = query.casefold()
        matching = {
            node_id
            for node_id, node in nodes.items()
            if needle in " ".join(
                str(node.get(key, ""))
                for key in ("label", "path", "source_ref", "snippet")
            ).casefold()
            or needle in json.dumps(node.get("metadata", {}), ensure_ascii=False).casefold()
        }
        nodes = {node_id: node for node_id, node in nodes.items() if node_id in matching}

    if requested_nodes:
        nodes = {node_id: node for node_id, node in nodes.items() if node.get("type") in requested_nodes}

    edges = [edge for edge in edges if edge["source"] in nodes and edge["target"] in nodes]
    if requested_edges:
        edges = [edge for edge in edges if edge.get("type") in requested_edges]

    if root:
        root_id = root
        if view != "documents" and root in meta.get("note_paths", set()):
            root_id = f"note:{root}"
        if root_id not in nodes:
            raise StoryStateError("graph root not found")
        adjacency: dict[str, set[str]] = {}
        for edge in edges:
            adjacency.setdefault(edge["source"], set()).add(edge["target"])
            adjacency.setdefault(edge["target"], set()).add(edge["source"])
        visible = {root_id}
        frontier = {root_id}
        for _ in range(depth):
            next_frontier = {neighbor for item in frontier for neighbor in adjacency.get(item, set())} - visible
            visible.update(next_frontier)
            frontier = next_frontier
        nodes = {node_id: node for node_id, node in nodes.items() if node_id in visible}
        edges = [edge for edge in edges if edge["source"] in nodes and edge["target"] in nodes]

    sorted_nodes = sorted(nodes.values(), key=lambda item: (str(item.get("type", "")), str(item.get("label", "")).casefold(), str(item["id"])))
    if len(sorted_nodes) > limit:
        sorted_nodes = sorted_nodes[:limit]
    node_ids = {node["id"] for node in sorted_nodes}
    sorted_edges = sorted(
        (edge for edge in edges if edge["source"] in node_ids and edge["target"] in node_ids),
        key=lambda item: (str(item.get("type", "")), item["source"], item["target"]),
    )
    backlink_edges = _derive_backlink_edges(sorted_edges, node_ids)
    return {
        "project_id": store.project_id,
        "view": view,
        "nodes": sorted_nodes,
        "edges": sorted_edges,
        "dimensions": {
            "backlinks": {
                "edges": backlink_edges,
                "count": len(backlink_edges),
            }
        },
        "filters": {
            "node_types": sorted(requested_nodes),
            "edge_types": sorted(requested_edges),
            "tag": normalize_tag(tag) if tag else "",
            "root": root or "",
            "depth": depth,
            "query": query,
            "limit": limit,
        },
    }


def get_note_backlink_view(notes_root: str | Path, note_path: str, project_id: str) -> dict[str, Any]:
    """Return a stable backlink response without requiring note content."""

    return {
        "project_id": project_id,
        "path": note_path,
        "backlinks": get_backlinks(str(notes_root), note_path),
    }
