"""Bounded, project-scoped relation graph queries."""

from __future__ import annotations

from collections import deque
import json

from ..storage.db import ProjectSession


def query_graph(session: ProjectSession, *, focus_id: str | None = None, hops: int = 2, limit: int = 100) -> dict:
    hops = max(0, min(hops, 5)); limit = max(1, min(limit, 500))
    connection = session.connect()
    try:
        entities = {}
        for row in connection.execute("SELECT id, entity_type, name, definition, aliases_json, status, visibility FROM entities WHERE project_id = ?", (session.project_id,)).fetchall():
            try:
                aliases = json.loads(row[4] or "[]")
            except json.JSONDecodeError:
                aliases = []
            entities[row[0]] = {"id": row[0], "type": row[1], "name": row[2], "definition": row[3], "aliases": aliases, "status": row[5], "visibility": row[6]}
        relations = []
        for row in connection.execute("SELECT id, from_entity_id, to_entity_id, relation_type, status, source_json, valid_from, valid_to, direction, visibility, source_type, confidence, revision_id FROM relations WHERE project_id = ?", (session.project_id,)).fetchall():
            try:
                source = json.loads(row[5] or "{}")
            except json.JSONDecodeError:
                source = {}
            source_ref = source.get("ref") or source.get("chapter_ref") or source.get("chapter_id") or source.get("kind") or ""
            relations.append({"id": row[0], "from": row[1], "to": row[2], "type": row[3], "status": row[4], "source_ref": str(source_ref), "source_refs": [str(source_ref)] if source_ref else [], "valid_from": row[6], "valid_to": row[7], "direction": row[8], "visibility": row[9], "source_type": row[10], "confidence": row[11], "revision_id": row[12]})
    finally:
        connection.close()
    if focus_id and focus_id not in entities:
        return {"nodes": [], "edges": [], "truncated": False}
    if focus_id:
        distances = {focus_id: 0}; queue = deque([focus_id])
        while queue:
            current = queue.popleft()
            if distances[current] >= hops: continue
            for edge in relations:
                if edge["from"] == current: neighbor = edge["to"]
                elif edge["to"] == current: neighbor = edge["from"]
                else: continue
                if neighbor and neighbor in entities and neighbor not in distances:
                    distances[neighbor] = distances[current] + 1; queue.append(neighbor)
        relations = [edge for edge in relations if edge["from"] in distances and edge["to"] in distances]
        entities = {key: value for key, value in entities.items() if key in distances}
    truncated = len(entities) > limit
    node_ids = set(list(entities)[:limit]); entities = {key: value for key, value in entities.items() if key in node_ids}; relations = [edge for edge in relations if edge["from"] in node_ids and edge["to"] in node_ids]
    sources: dict[tuple[str, str, str], set[str]] = {}
    counts: dict[tuple[str, str, str], int] = {}
    for edge in relations:
        key = (edge["from"], edge["to"], edge["type"])
        counts[key] = counts.get(key, 0) + 1
        if edge["source_ref"]:
            sources.setdefault(key, set()).add(edge["source_ref"])
    for edge in relations:
        key = (edge["from"], edge["to"], edge["type"])
        refs = sorted(sources.get(key, set()))
        edge["source_ref"] = refs[0] if refs else ""
        edge["source_refs"] = refs
        edge["source_count"] = len(refs)
        edge["evidence_count"] = counts[key]
        edge["evidence_status"] = "strong" if len(refs) >= 2 else ("supported" if refs else "unreferenced")
    return {"nodes": list(entities.values()), "edges": relations, "truncated": truncated}
