"""A copied plot remains editable, with no authority to run a source-project request."""

from __future__ import annotations

import json
from .story_blueprint_rules import blueprint_content_hash
from .story_canonical import canonical_hash, canonical_json


def remap_blueprint_refs(value, id_map, field=""):
    """Keep prose and beat IDs intact when they resemble a record identifier."""
    if isinstance(value, dict):
        return {key: remap_blueprint_refs(item, id_map, key) for key, item in value.items()}
    if isinstance(value, list):
        return [remap_blueprint_refs(item, id_map, field) for item in value]
    if isinstance(value, str) and (field.endswith("_id") or field.endswith("_ids")):
        return id_map.get(value, value)
    return value


def remap_blueprint_content(columns, original, values, id_map):
    # A changed ID changes the canonical content hash. Only reissue a valid
    # digest: an already divergent source cannot become adopted by copying it.
    content_index = columns.index("content_json")
    hash_index = columns.index("content_hash")
    before = json.loads(original[content_index])
    updated = remap_blueprint_refs(before, id_map)
    values[content_index] = canonical_json(updated)
    if original[hash_index] == blueprint_content_hash(before):
        values[hash_index] = blueprint_content_hash(updated)


def remap_branch_row(columns, values, id_map):
    """Keep the author's words and comparison-local identifiers intact on project copy."""
    row = dict(zip(columns, values))
    for field in ("id", "chapter_id"):
        row[field] = id_map.get(row[field], row[field])
    manifest = json.loads(row["context_manifest_json"])
    # The graph's internal IDs and the original freshness anchors are snapshots.
    # A copied comparison must not acquire authority over a different chapter.
    local = {"graph_ref", "kept_branch_ids", "book_anchor", "chapter_anchor"}
    manifest = {key: value if key in local else remap_blueprint_refs(value, id_map, key)
                for key, value in manifest.items()}
    manifest.update(project_id=row["project_id"], chapter_id=row["chapter_id"])
    row["context_manifest_json"] = canonical_json(manifest)
    branches = json.loads(row["branches_json"])
    for branch in branches:
        for beat in branch.get("suggested_beats") or ():
            for field in ("active_entity_id", "thread_node_id"):
                if beat.get(field):
                    beat[field] = id_map.get(beat[field], beat[field])
    row["branches_json"] = canonical_json(branches)
    return [row[c] for c in columns]


def remap_plot_row(table, columns, values, id_map):
    """Remap project references only. Node and route IDs belong to the graph itself."""
    row = dict(zip(columns, values))
    if table == "story_plot_graphs":
        row["chapter_id"] = id_map.get(row["chapter_id"], row["chapter_id"])
    elif table == "story_plot_workflows":
        row.update(status="stale", session_id="", origin_turn_id="", turn_id="", artifact_id="", confirmation_id=None)
    elif table in ("story_plot_revisions", "story_plot_changes"):
        content = json.loads(row["content_json"])
        for node in content["nodes"]:
            if "actor_ids" in node:
                node["actor_ids"] = [id_map.get(key, key) for key in node["actor_ids"]]
            if "thread_id" in node:
                node["thread_id"] = id_map.get(node["thread_id"], node["thread_id"])
        row["content_json"] = canonical_json(content)
        if table == "story_plot_revisions":
            row["content_hash"] = canonical_hash(content)
            source = json.loads(row["source_json"])
            for field in (
                "chapter_id",
                "base_revision_id",
                "predecessor_id",
                "predecessor_revision_id",
                "blueprint_draft_id",
                "blueprint_revision_id",
                "book_revision_id",
            ):
                if field in source:
                    source[field] = id_map.get(source[field], source[field])
            # The snapshot is retained for comparison, never used to draft in
            # the copy. Rebinding captures a fresh local blueprint and sources.
            if source.get("blueprint"):
                source["blueprint"] = remap_blueprint_refs(source["blueprint"], id_map)
                source["blueprint_hash"] = blueprint_content_hash(source["blueprint"])
                if source["kind"] == "adopted":
                    source["adopted_hash"] = source["blueprint_hash"]
            # Route/node keys and branch_id are local to one comparison;
            # only the sandbox and the referenced thread node are project records.
            for route in source.get("alternative_routes", {}).values():
                route["sandbox_id"] = id_map.get(route["sandbox_id"], route["sandbox_id"])
                for scene in route.get("fields", {}).values():
                    if scene.get("thread_node_id"):
                        scene["thread_node_id"] = id_map.get(scene["thread_node_id"], scene["thread_node_id"])
            source.pop("batch_id", None)
            source.pop("batch_dependency", None)
            source["restored"] = True
            row["source_json"] = canonical_json(source)
    return [row[c] for c in columns]
