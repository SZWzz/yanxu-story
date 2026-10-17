"""Bounded traversal of explicit story-record references."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from typing import Any, Mapping

from .story_engine_evidence import StoryEngineEvidenceService
from .story_engine_queries import SCHEMA_VERSION, StoryEngineQueryError, StoryQueryScope
from .story_scope_repository import author_visible_records
from .story_state import StoryStateError


MAX_IMPACT_DEPTH = 2
MAX_IMPACT_NODES = 100
MAX_IMPACT_EDGES = 200
MAX_IMPACT_SCAN_ROWS = 420
MAX_IMPACT_OUTPUT_BYTES = 65_536
_EVIDENCE_TABLES = (
    ("fact", "facts", None),
    ("relationship", "relationships", None),
    ("relationship_episode", "relationship_episodes", None),
    ("event", "story_events", None),
    ("thread_node", "story_thread_nodes", None),
    ("field_history", "story_state_changes", "entity_id"),
    ("cognition", "story_cognitions", None),
    ("disclosure", "story_disclosures", None),
)
_NODE_TABLES = {
    "entity": ("entities", "name"),
    "fact": ("facts", "predicate"),
    "relationship": ("relationships", "relation_type"),
    "relationship_episode": ("relationship_episodes", "status"),
    "event": ("story_events", "title"),
    "thread": ("threads", "title"),
    "thread_node": ("story_thread_nodes", "stage"),
    "chapter": ("chapters", "title"),
    "cognition": ("story_cognitions", "id"),
    "disclosure": ("story_disclosures", "id"),
    "field_history": ("story_state_changes", "field_id"),
}
_SCOPE_TYPES = frozenset(
    {"entity", "fact", "relationship", "relationship_episode", "event", "thread", "thread_node", "chapter"}
)
_RULE_VERSION = "story-engine-impact.v1"


class StoryEngineImpactService:
    """Return explicit references with bounded coverage and deterministic order."""

    def __init__(self, store: Any, notes_root: str | None = None) -> None:
        self.store = store
        self.evidence = (
            StoryEngineEvidenceService(store, notes_root) if notes_root is not None else None
        )

    def analyze(
        self,
        record_type: str,
        record_id: str,
        *,
        scope: StoryQueryScope | None = None,
        depth: int = MAX_IMPACT_DEPTH,
        node_limit: int = MAX_IMPACT_NODES,
        edge_limit: int = MAX_IMPACT_EDGES,
    ) -> dict[str, Any]:
        clean_type = str(record_type or "").strip().lower()
        clean_id = str(record_id or "").strip()
        if clean_type not in _SCOPE_TYPES or not clean_id:
            raise StoryEngineQueryError("invalid_request", "impact focus must be a registered story record")
        if not isinstance(depth, int) or isinstance(depth, bool) or not 1 <= depth <= MAX_IMPACT_DEPTH:
            raise StoryEngineQueryError("invalid_request", "impact depth must be between 1 and 2")
        if not isinstance(node_limit, int) or isinstance(node_limit, bool) or not 1 <= node_limit <= MAX_IMPACT_NODES:
            raise StoryEngineQueryError("invalid_request", "impact node_limit must be between 1 and 100")
        if not isinstance(edge_limit, int) or isinstance(edge_limit, bool) or not 1 <= edge_limit <= MAX_IMPACT_EDGES:
            raise StoryEngineQueryError("invalid_request", "impact edge_limit must be between 1 and 200")

        active_scope = scope or StoryQueryScope(project_id=self.store.project_id)
        if active_scope.project_id != self.store.project_id:
            raise StoryEngineQueryError("scope_denied", "scope belongs to another project")

        focus_key = (clean_type, clean_id)
        with self.store.transaction():
            focus = self._load_node(clean_type, clean_id)
            if focus is None:
                raise StoryEngineQueryError("reference_not_found", "impact focus is not in this project")
            if not self._visible(clean_type, clean_id, active_scope):
                return self._empty_filtered(active_scope, depth, node_limit, edge_limit)

            nodes: dict[tuple[str, str], dict[str, Any]] = {focus_key: focus}
            edge_map: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
            frontier = deque([(focus_key, 0)])
            expanded: set[tuple[str, str]] = set()
            visibility_cache: dict[tuple[str, str], bool] = {focus_key: True}
            node_cache: dict[tuple[str, str], dict[str, Any] | None] = {focus_key: focus}
            scanned = 0
            truncated_reasons: set[str] = set()

            while frontier:
                (current_type, current_id), level = frontier.popleft()
                if level >= depth or (current_type, current_id) in expanded:
                    continue
                expanded.add((current_type, current_id))
                remaining = MAX_IMPACT_SCAN_ROWS - scanned
                neighbors, used, overflow = self._neighbors(
                    current_type,
                    current_id,
                    active_scope,
                    remaining=max(0, remaining),
                )
                scanned += used
                if overflow:
                    truncated_reasons.add("scan_limit")
                missing_verdicts = list(dict.fromkeys(
                    (candidate_type, candidate_id)
                    for candidate_type, candidate_id, _relation in neighbors
                    if (candidate_type, candidate_id) not in visibility_cache
                ))
                if missing_verdicts:
                    if active_scope.viewer_entity_id:
                        visibility_cache.update({
                            key: self._visible(key[0], key[1], active_scope)
                            for key in missing_verdicts
                        })
                    else:
                        visibility_cache.update(author_visible_records(self.store, missing_verdicts))
                for candidate_type, candidate_id, relation in neighbors:
                    candidate_key = (candidate_type, candidate_id)
                    candidate_node = None
                    if candidate_key not in nodes:
                        if not visibility_cache.get(candidate_key, False):
                            continue
                        if candidate_key not in node_cache:
                            node_cache[candidate_key] = self._load_node(candidate_type, candidate_id)
                        candidate_node = node_cache[candidate_key]
                        if candidate_node is None:
                            continue
                        if len(nodes) >= node_limit:
                            truncated_reasons.add("node_limit")
                            continue
                    edge_key = (current_type, current_id, candidate_type, candidate_id, relation)
                    if edge_key not in edge_map and len(edge_map) >= edge_limit:
                        truncated_reasons.add("edge_limit")
                        continue
                    if candidate_node is not None:
                        nodes[candidate_key] = candidate_node
                    if edge_key not in edge_map:
                        edge_map[edge_key] = {
                            "source": {"type": current_type, "id": current_id},
                            "target": {"type": candidate_type, "id": candidate_id},
                            "relation": relation,
                            "classification": "reference",
                            "required_update": False,
                        }
                    if candidate_key not in expanded:
                        frontier.append((candidate_key, level + 1))
                if scanned >= MAX_IMPACT_SCAN_ROWS and frontier:
                    truncated_reasons.add("scan_limit")
                    break

            ordered_nodes = sorted(nodes.values(), key=lambda item: (item["type"], item["id"]))
            ordered_edges = sorted(
                edge_map.values(),
                key=lambda item: (
                    item["source"]["type"], item["source"]["id"],
                    item["relation"], item["target"]["type"], item["target"]["id"],
                ),
            )
            versions = [
                {"type": row["type"], "id": row["id"], "version": row.get("version", "")}
                for row in ordered_nodes
            ]
            scope_binding = {
                "project_id": active_scope.project_id,
                "viewer_entity_id": active_scope.viewer_entity_id,
                "story_position_id": active_scope.story_position_id,
                "reader_position_id": active_scope.reader_position_id,
                "filtered": active_scope.filtered,
            }
            source_fingerprint = hashlib.sha256(
                json.dumps(
                    {"project": self.store.project_id, "scope": scope_binding, "versions": versions,
                     "rule_version": _RULE_VERSION},
                    ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            response = {
                "schema_version": SCHEMA_VERSION,
                "status": "ok",
                "rule_version": _RULE_VERSION,
                "focus": {"type": clean_type, "id": clean_id},
                "nodes": ordered_nodes,
                "references": ordered_edges,
                # No deterministic rule in v1 makes a linked record mandatory to edit.
                "required_updates": [],
                "source_fingerprint": source_fingerprint,
                "coverage": {
                    "depth": depth,
                    "node_limit": node_limit,
                    "edge_limit": edge_limit,
                    "scan_limit": MAX_IMPACT_SCAN_ROWS,
                    "truncated": bool(
                        truncated_reasons - ({"scan_limit"} if active_scope.viewer_entity_id else set())
                    ),
                    "truncation_reason": ",".join(sorted(
                        truncated_reasons - ({"scan_limit"} if active_scope.viewer_entity_id else set())
                    )) or None,
                    "explicit_edges_only": True,
                    "explicit_edges_complete": (
                        not truncated_reasons and not active_scope.viewer_entity_id
                    ),
                    "scope_limited": bool(active_scope.viewer_entity_id),
                    "semantic_inference": "not_evaluated",
                    "scope_filtered": bool(active_scope.filtered or active_scope.viewer_entity_id),
                    "unsupported_dimensions": (
                        (["cognition", "disclosure"] if active_scope.viewer_entity_id else [])
                        + (["chapter_evidence"] if self.evidence is None else [])
                    ),
                },
            }
            return self._fit_output(response, focus_key)

    def _empty_filtered(
        self, scope: StoryQueryScope, depth: int, node_limit: int, edge_limit: int
    ) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "scope_denied",
            "rule_version": _RULE_VERSION,
            "focus": None,
            "nodes": [],
            "references": [],
            "required_updates": [],
            "source_fingerprint": "",
            "coverage": {
                "depth": depth,
                "node_limit": node_limit,
                "edge_limit": edge_limit,
                "scan_limit": MAX_IMPACT_SCAN_ROWS,
                "truncated": False,
                "truncation_reason": None,
                "explicit_edges_only": True,
                "explicit_edges_complete": False,
                "semantic_inference": "not_evaluated",
                "scope_filtered": True,
                "scope_limited": True,
                "unsupported_dimensions": [
                    "cognition", "disclosure",
                    *(["chapter_evidence"] if self.evidence is None else []),
                ],
            },
        }

    def _visible(self, record_type: str, record_id: str, scope: StoryQueryScope) -> bool:
        if scope.viewer_entity_id and record_type in {"cognition", "disclosure"}:
            # These domains need their own reader projection. Until that projection
            # is shared here, omit them entirely from POV impact results.
            return False
        try:
            if record_type == "field_history":
                with self.store._connect() as connection:
                    row = connection.execute(
                        "SELECT entity_id FROM story_state_changes WHERE project_id = ? AND id = ?",
                        (self.store.project_id, record_id),
                    ).fetchone()
                if row is None:
                    return False
                record_type, record_id = "entity", str(row["entity_id"])
            if record_type not in _SCOPE_TYPES:
                return not scope.viewer_entity_id
            verdict = self.store.record_scope(
                record_type=record_type,
                record_id=record_id,
                viewer_entity_id=scope.viewer_entity_id,
                at_position_id=scope.story_position_id,
                reader_position_id=scope.reader_position_id,
            )
            return bool(verdict.get("allowed"))
        except StoryStateError:
            return False

    def _load_node(self, record_type: str, record_id: str) -> dict[str, Any] | None:
        mapping = _NODE_TABLES.get(record_type)
        if mapping is None:
            return None
        table, label_column = mapping
        row = self.store._connect().execute(
            f"SELECT * FROM {table} WHERE project_id = ? AND id = ?",  # noqa: S608 - allowlisted table
            (self.store.project_id, record_id),
        ).fetchone()
        if row is None:
            return None
        label = str(row[label_column] or "")[:160]
        if record_type == "field_history":
            label = f"{label} history"[:160]
        if record_type in {"cognition", "disclosure"}:
            label = record_type
        version = str(
            row["revision_id"] if "revision_id" in row.keys()
            else row["created_at"] if "created_at" in row.keys()
            else ""
        )
        return {"type": record_type, "id": record_id, "label": label, "version": version}

    def _neighbors(
        self, record_type: str, record_id: str, scope: StoryQueryScope, *, remaining: int
    ) -> tuple[list[tuple[str, str, str]], int, bool]:
        connection = self.store._connect()
        output: list[tuple[str, str, str]] = []
        used = 0
        overflow = False

        def rows(sql: str, params: tuple[Any, ...]) -> list[Any]:
            nonlocal used, overflow
            budget = max(0, remaining - used)
            found = connection.execute(sql, (*params, budget + 1)).fetchall()
            if len(found) > budget:
                overflow = True
                found = found[:budget]
            used += len(found)
            return found

        def add(target_type: str, target_id: Any, relation: str) -> None:
            if target_id:
                output.append((target_type, str(target_id), relation))

        if record_type == "entity":
            for row in rows(
                "SELECT id FROM relationships WHERE project_id = ? AND (source_entity_id = ? OR target_entity_id = ?) ORDER BY id LIMIT ?",
                (self.store.project_id, record_id, record_id),
            ):
                add("relationship", row["id"], "relationship_endpoint")
            if not overflow:
                for row in rows(
                    "SELECT id FROM facts WHERE project_id = ? AND (subject_entity_id = ? OR object_entity_id = ?) ORDER BY id LIMIT ?",
                    (self.store.project_id, record_id, record_id),
                ):
                    add("fact", row["id"], "fact_endpoint")
            if not overflow:
                for row in rows(
                    "SELECT id FROM story_state_changes WHERE project_id = ? AND entity_id = ? ORDER BY id LIMIT ?",
                    (self.store.project_id, record_id),
                ):
                    add("field_history", row["id"], "field_history")
            if not overflow:
                for row in rows(
                    "SELECT id FROM threads WHERE project_id = ? AND entity_ids_json LIKE ? ESCAPE '\\' ORDER BY id LIMIT ?",
                    (self.store.project_id, self._like_pattern(record_id)),
                ):
                    add("thread", row["id"], "storyline_entity")
        elif record_type == "relationship":
            row = connection.execute(
                "SELECT source_entity_id, target_entity_id FROM relationships WHERE project_id = ? AND id = ?",
                (self.store.project_id, record_id),
            ).fetchone()
            if row is not None:
                add("entity", row["source_entity_id"], "relationship_endpoint")
                add("entity", row["target_entity_id"], "relationship_endpoint")
            if not overflow:
                for item in rows(
                    "SELECT id FROM relationship_episodes WHERE project_id = ? AND relationship_id = ? ORDER BY id LIMIT ?",
                    (self.store.project_id, record_id),
                ):
                    add("relationship_episode", item["id"], "relationship_history")
        elif record_type == "relationship_episode":
            row = connection.execute(
                "SELECT relationship_id FROM relationship_episodes WHERE project_id = ? AND id = ?",
                (self.store.project_id, record_id),
            ).fetchone()
            if row is not None:
                add("relationship", row["relationship_id"], "relationship_history")
        elif record_type == "fact":
            row = connection.execute(
                "SELECT subject_entity_id, object_entity_id FROM facts WHERE project_id = ? AND id = ?",
                (self.store.project_id, record_id),
            ).fetchone()
            if row is not None:
                add("entity", row["subject_entity_id"], "fact_endpoint")
                add("entity", row["object_entity_id"], "fact_endpoint")
        elif record_type == "event":
            for row in rows(
                "SELECT id FROM story_thread_nodes WHERE project_id = ? AND event_id = ? ORDER BY id LIMIT ?",
                (self.store.project_id, record_id),
            ):
                add("thread_node", row["id"], "storyline_event")
        elif record_type == "thread":
            for row in rows(
                "SELECT id FROM story_thread_nodes WHERE project_id = ? AND thread_id = ? ORDER BY id LIMIT ?",
                (self.store.project_id, record_id),
            ):
                add("thread_node", row["id"], "storyline_node")
            if not overflow:
                thread = connection.execute(
                    "SELECT entity_ids_json, chapter_ids_json FROM threads WHERE project_id = ? AND id = ?",
                    (self.store.project_id, record_id),
                ).fetchone()
                if thread is not None:
                    allowance = max(0, remaining - used)
                    entity_ids, entity_overflow = self._bounded_json_list(
                        thread["entity_ids_json"], allowance
                    )
                    used += len(entity_ids)
                    overflow = overflow or entity_overflow
                    for entity_id in entity_ids:
                        add("entity", entity_id, "storyline_entity")
                    allowance = max(0, remaining - used)
                    chapter_ids, chapter_overflow = self._bounded_json_list(
                        thread["chapter_ids_json"], allowance
                    )
                    used += len(chapter_ids)
                    overflow = overflow or chapter_overflow
                    for chapter_id in chapter_ids:
                        add("chapter", chapter_id, "storyline_chapter")
        elif record_type == "thread_node":
            node = connection.execute(
                "SELECT thread_id, event_id FROM story_thread_nodes WHERE project_id = ? AND id = ?",
                (self.store.project_id, record_id),
            ).fetchone()
            if node is not None:
                add("thread", node["thread_id"], "storyline_node")
                add("event", node["event_id"], "storyline_event")
        elif record_type == "chapter":
            for row in rows(
                "SELECT id FROM threads WHERE project_id = ? AND chapter_ids_json LIKE ? ESCAPE '\\' ORDER BY id LIMIT ?",
                (self.store.project_id, self._like_pattern(record_id)),
            ):
                add("thread", row["id"], "storyline_chapter")
            if not overflow:
                evidence_rows, evidence_used, evidence_overflow = self._chapter_evidence_neighbors(
                    record_id, scope, max(0, remaining - used)
                )
                used += evidence_used
                overflow = overflow or evidence_overflow
                output.extend(evidence_rows)
        elif record_type in {"field_history", "cognition", "disclosure"}:
            target = self._record_target(record_type, record_id)
            if target:
                add(target[0], target[1], "record_target")

        if record_type in _SCOPE_TYPES and not overflow and not scope.viewer_entity_id:
            for row in rows(
                "SELECT id FROM story_cognitions WHERE project_id = ? AND record_type = ? AND record_id = ? ORDER BY id LIMIT ?",
                (self.store.project_id, record_type, record_id),
            ):
                add("cognition", row["id"], "cognition_target")
            if not overflow and not scope.viewer_entity_id:
                for row in rows(
                    "SELECT id FROM story_disclosures WHERE project_id = ? AND record_type = ? AND record_id = ? ORDER BY id LIMIT ?",
                    (self.store.project_id, record_type, record_id),
                ):
                    add("disclosure", row["id"], "disclosure_target")

        if record_type not in {"chapter"} and not overflow:
            evidence_rows, evidence_used, evidence_overflow = self._record_evidence_neighbors(
                record_type, record_id, scope, max(0, remaining - used)
            )
            used += evidence_used
            overflow = overflow or evidence_overflow
            output.extend(evidence_rows)
        # Stable de-duplication keeps cycles and duplicate source fields bounded.
        return list(dict.fromkeys(output)), used, overflow

    def _record_evidence_neighbors(
        self, record_type: str, record_id: str, scope: StoryQueryScope, remaining: int
    ) -> tuple[list[tuple[str, str, str]], int, bool]:
        if self.evidence is None or record_type == "chapter":
            return [], 0, False
        mapping = next((item for item in _EVIDENCE_TABLES if item[0] == record_type), None)
        if mapping is None:
            return [], 0, False
        _kind, table, _parent = mapping
        row = self.store._connect().execute(
            f"SELECT evidence_json FROM {table} WHERE project_id = ? AND id = ?",  # noqa: S608 - allowlisted table
            (self.store.project_id, record_id),
        ).fetchone()
        if row is None:
            return [], 0, False
        take_limit = max(0, min(20, remaining))
        evidence, evidence_overflow = self._bounded_json_list(row["evidence_json"], take_limit)
        output = []
        for reference in evidence:
            if isinstance(reference, Mapping):
                verified = self.evidence.verify_reference(reference, scope=scope)
                if verified.get("status") == "verified":
                    output.append(("chapter", str(verified["chapter_id"]), "verified_chapter_evidence"))
        return output, len(evidence), evidence_overflow

    def _chapter_evidence_neighbors(
        self, chapter_id: str, scope: StoryQueryScope, remaining: int
    ) -> tuple[list[tuple[str, str, str]], int, bool]:
        if self.evidence is None:
            return [], 0, False
        chapter = self.store.get_chapter(chapter_id)
        if chapter is None:
            return [], 0, False
        path = str(chapter.get("note_path") or "")
        pattern = self._like_pattern(path)
        output: list[tuple[str, str, str]] = []
        used = 0
        overflow = False
        for record_type, table, parent_column in _EVIDENCE_TABLES:
            budget = max(0, remaining - used)
            found = self.store._connect().execute(
                f"SELECT id, evidence_json{', ' + parent_column if parent_column else ''} FROM {table} "
                "WHERE project_id = ? AND evidence_json LIKE ? ESCAPE '\\' ORDER BY id LIMIT ?",
                (self.store.project_id, pattern, budget + 1),
            ).fetchall()
            if len(found) > budget:
                overflow = True
                found = found[:budget]
            used += len(found)
            for row in found:
                if not self._visible(record_type, str(row["id"]), scope):
                    continue
                reference_limit = max(0, remaining - used)
                evidence_rows, evidence_overflow = self._bounded_json_list(
                    row["evidence_json"], reference_limit
                )
                used += len(evidence_rows)
                overflow = overflow or evidence_overflow
                for reference in evidence_rows:
                    if not isinstance(reference, Mapping) or reference.get("source") != path:
                        continue
                    verified = self.evidence.verify_reference(reference, scope=scope)
                    if verified.get("status") == "verified":
                        output.append((record_type, str(row["id"]), "verified_chapter_evidence"))
                        break
            if overflow:
                break
        return output, used, overflow

    def _record_target(self, record_type: str, record_id: str) -> tuple[str, str] | None:
        table_and_column = {
            "field_history": ("story_state_changes", "entity_id"),
            "cognition": ("story_cognitions", "record_type"),
            "disclosure": ("story_disclosures", "record_type"),
        }
        table, _column = table_and_column[record_type]
        row = self.store._connect().execute(
            f"SELECT * FROM {table} WHERE project_id = ? AND id = ?",  # noqa: S608 - allowlisted table
            (self.store.project_id, record_id),
        ).fetchone()
        if row is None:
            return None
        if record_type == "field_history":
            return "entity", str(row["entity_id"])
        target_type = str(row["record_type"])
        target_id = str(row["record_id"])
        if target_type not in _SCOPE_TYPES:
            return None
        return target_type, target_id

    @staticmethod
    def _bounded_json_list(value: Any, limit: int) -> tuple[list[Any], bool]:
        raw = str(value or "[]")
        if len(raw.encode("utf-8")) > MAX_IMPACT_OUTPUT_BYTES:
            return [], True
        try:
            decoded = json.loads(raw)
        except (TypeError, ValueError):
            return [], False
        if not isinstance(decoded, list):
            return [], False
        clipped = decoded[:limit]
        return clipped, len(decoded) > len(clipped)

    @staticmethod
    def _like_pattern(value: str) -> str:
        escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f'%"{escaped}"%'

    @staticmethod
    def _fit_output(response: dict[str, Any], focus_key: tuple[str, str]) -> dict[str, Any]:
        encoded = json.dumps(response, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(encoded) <= MAX_IMPACT_OUTPUT_BYTES:
            return response
        response["coverage"]["truncated"] = True
        response["coverage"]["explicit_edges_complete"] = False
        reasons = set(filter(None, str(response["coverage"].get("truncation_reason") or "").split(",")))
        reasons.add("output_limit")
        response["coverage"]["truncation_reason"] = ",".join(sorted(reasons))
        while response["references"]:
            response["references"].pop()
            connected = {
                focus_key,
                *((edge["source"]["type"], edge["source"]["id"]) for edge in response["references"]),
                *((edge["target"]["type"], edge["target"]["id"]) for edge in response["references"]),
            }
            response["nodes"] = [
                node for node in response["nodes"] if (node["type"], node["id"]) in connected
            ]
            encoded = json.dumps(response, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            if len(encoded) <= MAX_IMPACT_OUTPUT_BYTES:
                return response
        return response
