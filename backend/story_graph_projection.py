"""Pure Story graph projection DTOs (read side, step 6a).

The store owns the connection/transaction, the SQL reads and the single scope
judgment; this module only shapes already-read rows into the two bounded
responses the API and the Agent adapters consume:

* the bounded one-ring/two-ring neighborhood (``build_neighborhood_response``);
* the scoped graph whose records each carry the shared scope verdict
  (``build_scoped_graph_response``).

It deliberately does not import ``backend.story_state``: the store is the only
caller, and a back-reference would make the read side depend on its own facade.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence


def neighborhood_adjacency_query(
    *,
    kind: str,
    project_id: str,
    ident: str,
    relationship_type: str | None,
    limit: int,
) -> tuple[str, list[Any]]:
    """Return the bounded adjacency SQL and its parameters for an entity/chapter focus.

    ``thread`` focuses are assembled from the decoded thread row by the store and
    never reach this helper.
    """
    if kind == "entity":
        params: list[Any] = [
            project_id,
            ident,
            ident,
            relationship_type,
            relationship_type,
            project_id,
            ident,
            ident,
            ident,
            ident,
            project_id,
            f'%"{ident}"%',
            limit + 1,
        ]
        sql = """
            SELECT * FROM (
              SELECT id, 'relationship' AS family, source_entity_id AS source,
                target_entity_id AS target, 'entity' AS source_type, 'entity' AS target_type,
                relation_type AS type, relation_type AS label, status
              FROM relationships WHERE project_id = ? AND (source_entity_id = ? OR target_entity_id = ?)
                AND (? IS NULL OR relation_type = ?)
              UNION ALL
              SELECT id, 'fact' AS family, subject_entity_id AS source, object_entity_id AS target,
                'entity' AS source_type, 'entity' AS target_type, 'fact' AS type, predicate AS label, status
              FROM facts WHERE project_id = ? AND object_entity_id IS NOT NULL
                AND (subject_entity_id = ? OR object_entity_id = ?)
              UNION ALL
              SELECT id || ':' || ? AS id, 'thread' AS family, id AS source, ? AS target,
                'thread' AS source_type, 'entity' AS target_type, 'thread' AS type, '人物' AS label, status
              FROM threads WHERE project_id = ? AND entity_ids_json LIKE ?
            ) ORDER BY id LIMIT ?
        """
        return sql, params
    params = [ident, ident, project_id, f'%"{ident}"%', limit + 1]
    sql = """
        SELECT * FROM (
          SELECT id || ':' || ? AS id, 'thread' AS family, id AS source, ? AS target,
            'thread' AS source_type, 'chapter' AS target_type, 'thread' AS type, '章节' AS label, status
          FROM threads WHERE project_id = ? AND chapter_ids_json LIKE ?
        ) ORDER BY id LIMIT ?
    """
    return sql, params


def graph_scope_judgeables(
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
) -> tuple[list[tuple[str, str]], dict[str, str], list[dict[str, Any]]]:
    """Split a full graph DTO into scope-judgeable records and structural edges.

    Nodes are always judgeable. Edges whose id has no ``:`` are relationship/fact
    records; edges with a composite id are structural thread edges and are kept
    only when both endpoints survive the scope judgment.
    """
    judgeable: list[tuple[str, str]] = [
        (str(row.get("type") or ""), str(row.get("id") or ""))
        for row in nodes
        if row.get("type") in {"entity", "chapter", "thread"} and row.get("id")
    ]
    edge_types: dict[str, str] = {}
    structural: list[dict[str, Any]] = []
    for row in edges:
        ident = str(row.get("id") or "")
        if not ident or ":" in ident:
            structural.append(row)
            continue
        record_type = "fact" if str(row.get("type") or "") == "fact" else "relationship"
        edge_types[ident] = record_type
        judgeable.append((record_type, ident))
    return judgeable, edge_types, structural


def build_scoped_graph_response(
    *,
    project_id: str,
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    edge_types: Mapping[str, str],
    structural: Sequence[Mapping[str, Any]],
    judged: Mapping[str, Any],
    viewer_entity_id: str | None,
    at_position_id: str | None,
    reader_position_id: str | None,
    node_limit: int | None,
    edge_limit: int | None,
) -> dict[str, Any]:
    """Shape a scoped graph DTO from one judged snapshot.

    Kept rows carry their full scope verdict; excluded rows carry only the safe
    identity/reason stub used by ``filter_records_for_scope``. Structural thread
    edges are retained only when both endpoint nodes survived.
    """
    allowed = {
        (str(item["record_type"]), str(item["record_id"])): item
        for item in judged["allowed"]
    }
    excluded = {
        (str(item["record_type"]), str(item["record_id"])): item
        for item in judged["excluded"]
    }
    withheld_nodes: list[dict[str, Any]] = []
    visible_nodes: list[dict[str, Any]] = []
    for row in nodes:
        record_type = str(row.get("type") or "")
        record_id = str(row.get("id") or "")
        verdict = allowed.get((record_type, record_id))
        if verdict is not None:
            visible_nodes.append({**row, "scope": verdict})
            continue
        verdict = excluded.get((record_type, record_id))
        if verdict is not None:
            withheld_nodes.append({**verdict, "graph_kind": "node"})

    if node_limit is not None:
        visible_nodes = visible_nodes[:node_limit]
        withheld_nodes = withheld_nodes[:node_limit]
    visible_node_ids = {str(row["id"]) for row in visible_nodes}

    withheld_edges: list[dict[str, Any]] = []
    visible_edges: list[dict[str, Any]] = []
    for row in edges:
        record_id = str(row.get("id") or "")
        if not record_id or ":" in record_id:
            continue
        record_type = edge_types.get(record_id, "relationship")
        verdict = allowed.get((record_type, record_id))
        if verdict is not None:
            visible_edges.append({**row, "scope": verdict})
            continue
        verdict = excluded.get((record_type, record_id))
        if verdict is not None:
            withheld_edges.append({**verdict, "graph_kind": "edge"})

    visible_edges.extend(
        row
        for row in structural
        if str(row.get("source") or "") in visible_node_ids
        and str(row.get("target") or "") in visible_node_ids
    )
    visible_edges = [
        row for row in visible_edges
        if str(row.get("source") or "") in visible_node_ids
        and str(row.get("target") or "") in visible_node_ids
    ]
    if edge_limit is not None:
        visible_edges = visible_edges[:edge_limit]
        withheld_edges = withheld_edges[:edge_limit]
    withheld = [*withheld_nodes, *withheld_edges]
    clean_viewer = str(viewer_entity_id or "").strip() or None
    return {
        "project_id": project_id,
        "nodes": visible_nodes,
        "edges": visible_edges,
        "scope": {
            "purpose": "pov_generation" if clean_viewer else "author_view",
            "viewer_entity_id": clean_viewer,
            "at_position_id": str(at_position_id or "").strip() or None,
            "reader_position_id": str(reader_position_id or "").strip() or None,
        },
        "withheld": withheld,
    }


def build_neighborhood_response(
    *,
    project_id: str,
    focus_type: str,
    focus_id: str,
    depth: int,
    node_limit: int,
    edge_limit: int,
    viewer_entity_id: str | None,
    at_position_id: str | None,
    reader_position_id: str | None,
    nodes_by_key: Mapping[tuple[str, str], tuple[dict[str, Any], int]],
    candidates: Mapping[str, tuple[dict[str, Any], str, int]],
    scope_by_record: Mapping[tuple[str, str], dict[str, Any]],
    excluded_records: set[tuple[str, str]],
    scan_truncated: bool,
) -> dict[str, Any]:
    """Shape the bounded neighborhood response from one scanned snapshot.

    The caller (store) has already resolved the focus, the bounded frontier and
    the POV verdicts; this function only applies the public caps and the stable
    ordering. Withheld identities never enter the projection.
    """
    focus_key = (focus_type, focus_id)
    if viewer_entity_id and focus_key not in scope_by_record:
        return {
            "project_id": project_id,
            "nodes": [],
            "edges": [],
            "scope": {
                "purpose": "pov_generation",
                "viewer_entity_id": viewer_entity_id,
                "at_position_id": at_position_id,
                "reader_position_id": reader_position_id,
                "filtered": True,
                "limited": True,
            },
            "page": {
                "depth": depth,
                "node_limit": node_limit,
                "edge_limit": edge_limit,
                "truncated": False,
                "can_continue": False,
                "continuation": None,
            },
        }

    visible_nodes: list[tuple[dict[str, Any], int, tuple[str, str]]] = []
    for key, (node, level) in nodes_by_key.items():
        verdict = scope_by_record.get(key) if viewer_entity_id else None
        if viewer_entity_id and verdict is None:
            continue
        if verdict is not None:
            node = {**node, "scope": verdict}
        node = {**node, "level": level}
        visible_nodes.append((node, level, key))
    visible_nodes.sort(key=lambda item: (item[1], item[0]["type"], item[0]["id"]))

    visible_edges: list[tuple[dict[str, Any], int]] = []
    for edge_id, (edge, family, level) in candidates.items():
        source_key = (str(edge["source_type"]), str(edge["source"]))
        target_key = (str(edge["target_type"]), str(edge["target"]))
        if source_key not in nodes_by_key or target_key not in nodes_by_key:
            continue
        if viewer_entity_id and (source_key not in scope_by_record or target_key not in scope_by_record):
            continue
        if viewer_entity_id and family in {"relationship", "fact"}:
            verdict = scope_by_record.get((family, edge_id))
            if verdict is None:
                continue
            edge = {**edge, "scope": verdict}
        visible_edges.append((edge, level))
    visible_edges.sort(key=lambda item: (item[1], item[0]["id"]))
    edge_truncated = len(visible_edges) > edge_limit
    selected_edges = [edge for edge, _level in visible_edges[:edge_limit]]
    connected_keys = {focus_key}
    for edge in selected_edges:
        connected_keys.add((str(edge["source_type"]), str(edge["source"])))
        connected_keys.add((str(edge["target_type"]), str(edge["target"])))
    connected_nodes = [item for item in visible_nodes if item[2] in connected_keys]
    node_truncated = len(connected_nodes) > node_limit
    selected_node_rows = connected_nodes[:node_limit]
    selected_node_keys = {item[2] for item in selected_node_rows}
    selected_edges = [
        edge for edge in selected_edges
        if (str(edge["source_type"]), str(edge["source"])) in selected_node_keys
        and (str(edge["target_type"]), str(edge["target"])) in selected_node_keys
    ]
    truncated = node_truncated or edge_truncated or (scan_truncated and not viewer_entity_id)
    can_continue = truncated or (depth == 1 and bool(selected_node_rows))
    continuation = "focus-visible-node" if truncated else "increase-depth" if depth == 1 and can_continue else None

    return {
        "project_id": project_id,
        "nodes": [node for node, _level, _key in selected_node_rows],
        "edges": selected_edges,
        "scope": {
            "purpose": "pov_generation" if viewer_entity_id else "author_view",
            "viewer_entity_id": viewer_entity_id,
            "at_position_id": at_position_id,
            "reader_position_id": reader_position_id,
            "filtered": bool(viewer_entity_id),
            "limited": bool(excluded_records),
        },
        "page": {
            "depth": depth,
            "node_limit": node_limit,
            "edge_limit": edge_limit,
            "truncated": truncated,
            "can_continue": can_continue,
            "continuation": continuation,
        },
    }
