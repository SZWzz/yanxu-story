"""Per-domain Story commit snapshot/restore protocol (step 6c).

Each :class:`SnapshotDomain` owns one slice of the Story Commit snapshot and the
matching row restore.  The store keeps the connection, the transaction and the
commit orchestration; these functions receive the store (shared connection
owner) and one already-open ``connection``.

``snapshot(store) -> dict`` returns the domain's keys; ``restore(store,
connection, snapshot, context)`` writes the domain's rows back in the caller's
transaction.  The registry order reproduces the original key and restore order.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Mapping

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


def snapshot_workflow(store: Any) -> dict[str, Any]:
    return {
        "audits": workflow_snapshot_rows(store, "story_audits"),
        "findings": workflow_snapshot_rows(store, "story_findings"),
        "waivers": workflow_snapshot_rows(store, "story_waivers"),
        "proposal_meta": workflow_snapshot_rows(store, "story_proposal_meta"),
        "jobs": workflow_snapshot_rows(store, "story_jobs"),
        "job_events": workflow_snapshot_rows(store, "story_job_events"),
        "settlements": workflow_snapshot_rows(store, "story_chapter_settlements"),
    }


def snapshot_catalog(store: Any) -> dict[str, Any]:
    return {"catalogs": store.list_catalogs(), "catalog_members": store._all_catalog_members()}


def snapshot_story_phase(store: Any) -> dict[str, Any]:
    return {
        "positions": store.list_positions(),
        "position_edges": store._all_position_edges(),
        "relationship_episodes": store._all_relationship_episodes(),
        "events": store._all_events(),
        "thread_nodes": store._all_thread_nodes(),
    }


def snapshot_cognition(store: Any) -> dict[str, Any]:
    return {"cognitions": store._all_cognitions(), "disclosures": store._all_disclosures()}


def snapshot_visibility(store: Any) -> dict[str, Any]:
    return {"visibility_grants": store._all_visibility_grants()}


def snapshot_asset(store: Any) -> dict[str, Any]:
    return {"assets": store._all_assets()}


def snapshot_material_preferences(store: Any) -> dict[str, Any]:
    """AM04：作者标过的重点、写的标签与列表字段也跟着提交历史。

    它们不是正典，但也不是缓存：恢复完“我标过的重点自己变了”同样是静默丢失。
    """

    with store._connect() as connection:
        return {
            "material_preferences": _table_rows(connection, store, "story_material_preferences"),
            "material_preference_order": _table_rows(
                connection, store, "story_material_preference_order"
            ),
            "material_tags": _table_rows(connection, store, "story_material_tags"),
            # AM10：类型目录与条目绑定（AM13 会把整个材料域改名/补齐并写旧快照规则）。
            "material_types": _table_rows(connection, store, "story_material_types"),
            "material_bindings": _table_rows(connection, store, "story_material_bindings"),
            # AM11：扩展字段的定义/选项/绑定/值。
            "material_fields": _table_rows(connection, store, "story_material_fields"),
            "material_options": _table_rows(connection, store, "story_material_options"),
            "material_field_bindings": _table_rows(
                connection, store, "story_material_field_bindings"
            ),
            "material_values": _table_rows(connection, store, "story_material_values"),
            # AM18：作者模板。
            "material_templates": _table_rows(connection, store, "story_material_templates"),
        }


def snapshot_story_time(store: Any) -> dict[str, Any]:
    """项目时间约定与字段时点变化随 Story Commit 一起恢复。"""

    return {
        "time_settings": store.get_story_time_model()["settings"],
        "state_changes": store.list_story_state_changes(),
    }


def _table_rows(connection: sqlite3.Connection, store: Any, table: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        f"SELECT * FROM {table} WHERE project_id = ?",  # noqa: S608 - 表名是本模块内部常量
        (store.project_id,),
    ).fetchall()
    return [dict(row) for row in rows]


@dataclass(frozen=True)
class SnapshotDomain:
    """One domain's slot in the Story Commit snapshot/restore protocol."""

    name: str
    keys: tuple[str, ...]
    snapshot: Callable[[Any], dict[str, Any]]
    restore: Callable[[Any, sqlite3.Connection, Mapping[str, Any], Mapping[str, Any]], None]


def _restore_workflow(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any], context: Mapping[str, Any]) -> None:
    restore_workflow_rows(
        store,
        connection,
        snapshot,
        entity_ids=context["entity_ids"],
        chapter_ids=context["chapter_ids"],
        revision_ids=context["revision_ids"],
        proposal_ids=context["proposal_ids"],
    )


def _restore_plain(name: str) -> Callable[[Any, sqlite3.Connection, Mapping[str, Any], Mapping[str, Any]], None]:
    def restore(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any], context: Mapping[str, Any]) -> None:
        globals()[name](store, connection, snapshot)

    return restore


def snapshot_blueprint(store: Any) -> dict[str, Any]:
    """每个 scope 的当前采用版本：head + 那一版的内容。

    修订链不进快照 —— 那是蓝图自己的历史，不该塞进每个提交。
    """

    with store._connect() as connection:
        if not store._table_exists(connection, "story_blueprint_heads"):
            return {"blueprint_heads": [], "blueprint_revisions": []}
        heads = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM story_blueprint_heads WHERE project_id = ? ORDER BY scope_key",
                (store.project_id,),
            ).fetchall()
        ]
        revisions: list[dict[str, Any]] = []
        for head in heads:
            revision_id = str(head.get("current_revision_id") or "")
            if not revision_id:
                continue
            row = connection.execute(
                "SELECT * FROM story_blueprint_revisions WHERE project_id = ? AND id = ?",
                (store.project_id, revision_id),
            ).fetchone()
            if row is not None:
                revisions.append(dict(row))
    return {"blueprint_heads": heads, "blueprint_revisions": revisions}


def restore_blueprint_rows(
    store: Any,
    connection: sqlite3.Connection,
    snapshot: Mapping[str, Any],
) -> None:
    if not store._table_exists(connection, "story_blueprint_heads"):
        return
    heads = snapshot.get("blueprint_heads") or []
    revisions = snapshot.get("blueprint_revisions") or []
    connection.execute(
        "DELETE FROM story_blueprint_heads WHERE project_id = ?", (store.project_id,)
    )
    for revision in revisions:
        if str(revision.get("project_id") or "") != store.project_id:
            raise StoryStateError("commit contains a cross-project blueprint revision")
        # 修订链只增不删：已存在就跳过。
        connection.execute(
            """
            INSERT OR IGNORE INTO story_blueprint_revisions
            (id, project_id, scope_key, content_json, content_hash, parent_revision_id,
             draft_id, source_json, adopted_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(revision["id"]),
                store.project_id,
                str(revision["scope_key"]),
                str(revision.get("content_json") or "{}"),
                str(revision.get("content_hash") or ""),
                revision.get("parent_revision_id"),
                revision.get("draft_id"),
                str(revision.get("source_json") or "{}"),
                str(revision.get("adopted_at") or ""),
                str(revision.get("created_at") or ""),
            ),
        )
    for head in heads:
        if str(head.get("project_id") or "") != store.project_id:
            raise StoryStateError("commit contains a cross-project blueprint head")
        connection.execute(
            """
            INSERT INTO story_blueprint_heads
            (project_id, scope_key, chapter_id, current_revision_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                store.project_id,
                str(head["scope_key"]),
                head.get("chapter_id"),
                head.get("current_revision_id"),
                str(head.get("created_at") or ""),
                str(head.get("updated_at") or ""),
            ),
        )


ENTITY_PROFILE_AND_RESOURCE_TABLES: tuple[str, ...] = (
    "story_entity_profiles",
    "story_world_rule_profiles",
    "story_world_profiles",
    "story_organization_profiles",
    "story_faction_profiles",
    "story_place_profiles",
    "story_term_profiles",
    "story_object_profiles",
    "story_entity_resources",
    "story_resource_deltas",
)


def _snapshot_optional_table_rows(
    connection: sqlite3.Connection, store: Any, table: str
) -> list[dict[str, Any]]:
    if not store._table_exists(connection, table):
        return []
    return _table_rows(connection, store, table)


def snapshot_entity_profiles_and_resources(store: Any) -> dict[str, Any]:
    """Capture structured entity profiles and resource ledger rows across commit restores."""

    with store._connect() as connection:
        return {
            table: _snapshot_optional_table_rows(connection, store, table)
            for table in ENTITY_PROFILE_AND_RESOURCE_TABLES
        }


def restore_entity_profiles_and_resources(
    store: Any,
    connection: sqlite3.Connection,
    snapshot: Mapping[str, Any],
    context: Mapping[str, Any] | None = None,
) -> None:
    """Restore structured entity profiles and resource ledger rows with FK validation."""

    entity_ids = set((context or {}).get("entity_ids") or ())
    if not entity_ids:
        entity_ids = {
            str(row[0])
            for row in connection.execute(
                "SELECT id FROM entities WHERE project_id = ?", (store.project_id,)
            ).fetchall()
        }
    restored_resource_ids: set[str] = set()
    for table in ENTITY_PROFILE_AND_RESOURCE_TABLES:
        if table not in snapshot:
            continue
        if not store._table_exists(connection, table):
            continue
        rows = snapshot.get(table) or []
        valid_columns = [
            str(row[1])
            for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()  # noqa: S608
        ]
        if not valid_columns:
            continue
        for item in rows:
            row = dict(item)
            if str(row.get("project_id") or "") != store.project_id:
                raise StoryStateError(f"commit contains a cross-project {table} row")
            entity_id = row.get("entity_id")
            if entity_id is not None and str(entity_id) not in entity_ids:
                # Entity no longer exists in this snapshot; drop orphaned profile/resource row.
                continue
            if table == "story_resource_deltas":
                resource_id = str(row.get("resource_id") or "")
                if resource_id not in restored_resource_ids:
                    continue
            cols = [col for col in valid_columns if col in row]
            if not cols:
                continue
            quoted_cols = ", ".join(f'"{c}"' for c in cols)
            marks = ", ".join("?" for _ in cols)
            values = [row[c] for c in cols]
            connection.execute(
                f'INSERT OR REPLACE INTO "{table}" ({quoted_cols}) VALUES ({marks})',  # noqa: S608
                values,
            )
            if table == "story_entity_resources" and row.get("id") is not None:
                restored_resource_ids.add(str(row["id"]))


def _restore_entity_profiles(
    store: Any,
    connection: sqlite3.Connection,
    snapshot: Mapping[str, Any],
    context: Mapping[str, Any],
) -> None:
    restore_entity_profiles_and_resources(store, connection, snapshot, context)


SNAPSHOT_DOMAINS: tuple[SnapshotDomain, ...] = (
    SnapshotDomain("workflow", ("audits", "findings", "waivers", "proposal_meta", "jobs", "job_events", "settlements"), snapshot_workflow, _restore_workflow),
    SnapshotDomain("catalog", ("catalogs", "catalog_members"), snapshot_catalog, _restore_plain("restore_catalog_rows")),
    SnapshotDomain("story_phase", ("positions", "position_edges", "relationship_episodes", "events", "thread_nodes"), snapshot_story_phase, _restore_plain("restore_story_phase_rows")),
    SnapshotDomain("cognition", ("cognitions", "disclosures"), snapshot_cognition, _restore_plain("restore_cognition_rows")),
    SnapshotDomain("visibility", ("visibility_grants",), snapshot_visibility, _restore_plain("restore_visibility_grant_rows")),
    SnapshotDomain("asset", ("assets",), snapshot_asset, _restore_plain("restore_asset_rows")),
    SnapshotDomain(
        "material_preferences",
        ("material_preferences", "material_preference_order", "material_tags",
         "material_types", "material_bindings", "material_fields", "material_options",
         "material_field_bindings", "material_values", "material_templates"),
        snapshot_material_preferences,
        _restore_plain("restore_material_preferences_rows"),
    ),
    SnapshotDomain(
        "story_time",
        ("time_settings", "state_changes"),
        snapshot_story_time,
        _restore_plain("restore_story_time_rows"),
    ),
    SnapshotDomain(
        "blueprint",
        ("blueprint_heads", "blueprint_revisions"),
        snapshot_blueprint,
        _restore_plain("restore_blueprint_rows"),
    ),
    SnapshotDomain(
        "entity_profiles_and_resources",
        ENTITY_PROFILE_AND_RESOURCE_TABLES,
        snapshot_entity_profiles_and_resources,
        _restore_entity_profiles,
    ),
)


def restore_catalog_rows(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        """把导航投影恢复到提交时那一版。

        两件事不能省：目录要按父在子先的顺序回来（自引用外键），
        而每条引用都必须指向**这一次恢复出来的**权威记录 —— 恢复出一个悬空引用，
        等于给作者一个点开就报错的目录。
        """
        catalogs = [dict(item) for item in snapshot.get("catalogs", []) or []]
        members = [dict(item) for item in snapshot.get("catalog_members", []) or []]

        placed: set[str] = set()
        pending = catalogs
        while pending:
            progressed = False
            for catalog in list(pending):
                if catalog.get("project_id") != store.project_id:
                    raise StoryStateError("commit contains a cross-project catalog")
                parent = catalog.get("parent_id") or None
                if parent is not None and parent not in placed:
                    continue
                catalog_id = store._required_text(catalog.get("id"), "catalog.id")
                connection.execute(
                    """
                    INSERT INTO story_catalogs (
                        id, project_id, parent_id, name, position, revision_id, metadata_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        catalog_id,
                        store.project_id,
                        parent,
                        store._required_text(catalog.get("name"), "catalog.name"),
                        int(catalog.get("position") or 0),
                        str(catalog.get("revision_id") or "1"),
                        json.dumps(dict(catalog.get("metadata") or {}), ensure_ascii=False),
                        catalog.get("created_at", _now()),
                        catalog.get("updated_at", _now()),
                    ),
                )
                placed.add(catalog_id)
                pending.remove(catalog)
                progressed = True
            if not progressed:
                raise StoryStateError("commit contains a catalog cycle; the projection cannot be restored")

        for member in members:
            if member.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project navigation reference")
            record_type = store._required_text(member.get("record_type"), "member.record_type").lower()
            if record_type not in store.CATALOG_RECORD_TYPES:
                raise StoryStateError(f"commit contains an unsupported navigation record type: {record_type}")
            record_id = store._required_text(member.get("record_id"), "member.record_id")
            table = {"entity": "entities", "fact": "facts", "relationship": "relationships", "thread": "threads"}[
                record_type
            ]
            if (
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608 - 表名来自上面的白名单
                    (record_id, store.project_id),
                ).fetchone()
                is None
            ):
                raise StoryStateError(f"commit contains a dangling navigation reference: {record_type}:{record_id}")
            catalog_id = store._required_text(member.get("catalog_id"), "member.catalog_id")
            if catalog_id not in placed:
                raise StoryStateError("commit contains a navigation reference for a missing catalog")
            connection.execute(
                """
                INSERT INTO story_catalog_members (
                    id, project_id, catalog_id, record_type, record_id, position, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(member.get("id"), "member.id"),
                    store.project_id,
                    catalog_id,
                    record_type,
                    record_id,
                    int(member.get("position") or 0),
                    member.get("created_at", _now()),
                    member.get("updated_at", _now()),
                ),
            )


def restore_story_phase_rows(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        """故事位置、顺序边与关系阶段按提交那一版回来（位置 → 边 → 阶段）。

        每一步都核对"指向的记录就在这一次恢复出来的集合里"，否则作者恢复完会得到
        一条点开就报错的历史。
        """
        restored_positions: set[str] = set()
        for item in snapshot.get("positions", []) or []:
            position = dict(item)
            if position.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project story position")
            position_id = store._required_text(position.get("id"), "position.id")
            chapter = position.get("chapter_id") or None
            if chapter is not None and connection.execute(
                "SELECT 1 FROM chapters WHERE id = ? AND project_id = ?", (chapter, store.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"commit contains a dangling story position chapter: {chapter}")
            ordinal = position.get("ordinal")
            connection.execute(
                """
                INSERT INTO story_positions (
                    id, project_id, label, chapter_id, ordinal, calendar_label,
                    revision_id, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    position_id,
                    store.project_id,
                    store._required_text(position.get("label"), "position.label"),
                    chapter,
                    None if ordinal is None else float(ordinal),
                    str(position.get("calendar_label") or ""),
                    str(position.get("revision_id") or "1"),
                    json.dumps(dict(position.get("metadata") or {}), ensure_ascii=False),
                    position.get("created_at", _now()),
                    position.get("updated_at", _now()),
                ),
            )
            restored_positions.add(position_id)

        for item in snapshot.get("position_edges", []) or []:
            edge = dict(item)
            if edge.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project position edge")
            kind = store._required_text(edge.get("kind"), "edge.kind")
            if kind not in POSITION_EDGE_KINDS:
                raise StoryStateError(f"commit contains an unsupported position edge kind: {kind}")
            from_id = store._required_text(edge.get("from_position_id"), "edge.from_position_id")
            to_id = store._required_text(edge.get("to_position_id"), "edge.to_position_id")
            if not {from_id, to_id}.issubset(restored_positions):
                raise StoryStateError(
                    f"commit contains a dangling position edge: {kind} {from_id}->{to_id}"
                )
            connection.execute(
                """
                INSERT INTO story_position_edges (
                    id, project_id, kind, from_position_id, to_position_id, note, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(edge.get("id"), "edge.id"),
                    store.project_id,
                    kind,
                    from_id,
                    to_id,
                    str(edge.get("note") or ""),
                    edge.get("created_at", _now()),
                ),
            )

        restored_relationships: set[str] | None = None
        for item in snapshot.get("relationship_episodes", []) or []:
            episode = dict(item)
            if episode.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project relationship episode")
            if restored_relationships is None:
                restored_relationships = {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT id FROM relationships WHERE project_id = ?", (store.project_id,)
                    )
                }
            relationship_id = store._required_text(
                episode.get("relationship_id"), "episode.relationship_id"
            )
            if relationship_id not in restored_relationships:
                raise StoryStateError(
                    f"commit contains an episode for a missing relationship: {relationship_id}"
                )
            status = store._required_text(episode.get("status"), "episode.status")
            if status not in RELATION_STATUSES:
                raise StoryStateError(f"commit contains an unsupported episode status: {status}")
            origin = str(episode.get("origin") or "authored")
            if origin not in EPISODE_ORIGINS:
                raise StoryStateError(f"commit contains an unsupported episode origin: {origin}")
            occurrence = str(episode.get("occurrence") or "occurred")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(
                    f"commit contains an unsupported episode occurrence: {occurrence}"
                )
            for field in ("start_position_id", "end_position_id"):
                value = episode.get(field) or None
                if value is not None and value not in restored_positions:
                    raise StoryStateError(
                        f"commit contains an episode pointing at a missing position: {value}"
                    )
            connection.execute(
                """
                INSERT INTO relationship_episodes (
                    id, project_id, relationship_id, start_position_id, end_position_id,
                    status, occurrence, origin, overlap_accepted, notes, evidence_json,
                    metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(episode.get("id"), "episode.id"),
                    store.project_id,
                    relationship_id,
                    episode.get("start_position_id") or None,
                    episode.get("end_position_id") or None,
                    status,
                    occurrence,
                    origin,
                    1 if episode.get("overlap_accepted") else 0,
                    str(episode.get("notes") or ""),
                    json.dumps(list(episode.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(episode.get("metadata") or {}), ensure_ascii=False),
                    str(episode.get("revision_id") or "1"),
                    episode.get("created_at", _now()),
                    episode.get("updated_at", _now()),
                ),
            )

        restored_events: set[str] = set()
        for item in snapshot.get("events", []) or []:
            event = dict(item)
            if event.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project story event")
            occurrence = str(event.get("occurrence") or "occurred")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(f"commit contains an unsupported event occurrence: {occurrence}")
            position = event.get("position_id") or None
            if position is not None and position not in restored_positions:
                raise StoryStateError(
                    f"commit contains an event pointing at a missing position: {position}"
                )
            event_id = store._required_text(event.get("id"), "event.id")
            connection.execute(
                """
                INSERT INTO story_events (
                    id, project_id, title, summary, position_id, occurrence,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    store.project_id,
                    store._required_text(event.get("title"), "event.title"),
                    str(event.get("summary") or ""),
                    position,
                    occurrence,
                    json.dumps(list(event.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(event.get("metadata") or {}), ensure_ascii=False),
                    str(event.get("revision_id") or "1"),
                    event.get("created_at", _now()),
                    event.get("updated_at", _now()),
                ),
            )
            restored_events.add(event_id)

        for item in snapshot.get("thread_nodes", []) or []:
            node = dict(item)
            if node.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project storyline node")
            if node.get("stage") not in THREAD_NODE_STAGES:
                raise StoryStateError(f"commit contains an unsupported storyline stage: {node.get('stage')}")
            occurrence = str(node.get("occurrence") or "occurred")
            if occurrence not in EPISODE_OCCURRENCES:
                raise StoryStateError(
                    f"commit contains an unsupported storyline node occurrence: {occurrence}"
                )
            thread_id = store._required_text(node.get("thread_id"), "node.thread_id")
            if (
                connection.execute(
                    "SELECT 1 FROM threads WHERE id = ? AND project_id = ?", (thread_id, store.project_id)
                ).fetchone()
                is None
            ):
                raise StoryStateError(f"commit contains a node for a missing thread: {thread_id}")
            event_id = node.get("event_id") or None
            if event_id is not None and event_id not in restored_events:
                raise StoryStateError(
                    f"commit contains a node pointing at a missing event: {event_id}"
                )
            position = node.get("position_id") or None
            if position is not None and position not in restored_positions:
                raise StoryStateError(
                    f"commit contains a node pointing at a missing position: {position}"
                )
            connection.execute(
                """
                INSERT INTO story_thread_nodes (
                    id, project_id, thread_id, stage, event_id, position_id, occurrence,
                    note, evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(node.get("id"), "node.id"),
                    store.project_id,
                    thread_id,
                    node["stage"],
                    event_id,
                    position,
                    occurrence,
                    str(node.get("note") or ""),
                    json.dumps(list(node.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(node.get("metadata") or {}), ensure_ascii=False),
                    str(node.get("revision_id") or "1"),
                    node.get("created_at", _now()),
                    node.get("updated_at", _now()),
                ),
            )


def restore_visibility_grant_rows(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        """名单随提交历史回来，且引用必须指向**这一次恢复出来的**记录（与认知行同一句理由）。"""

        def present(table: str, record_id: str) -> bool:
            return (
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608
                    (record_id, store.project_id),
                ).fetchone()
                is not None
            )

        for item in snapshot.get("visibility_grants", []) or []:
            grant = dict(item)
            if grant.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project POV grant")
            entity_id = store._required_text(grant.get("entity_id"), "grant.entity_id")
            if not present("entities", entity_id):
                raise StoryStateError(f"commit contains a POV grant for a missing entity: {entity_id}")
            record_type = store._required_text(grant.get("record_type"), "grant.record_type")
            if record_type not in COGNITION_BEARING_RECORD_TYPES:
                raise StoryStateError(
                    f"commit contains an unsupported POV grant record type: {record_type}"
                )
            record_id = store._required_text(grant.get("record_id"), "grant.record_id")
            if not present(SCOPE_RECORD_TYPES[record_type], record_id):
                raise StoryStateError(
                    f"commit contains a POV grant about a missing record: {record_type}:{record_id}"
                )
            connection.execute(
                """
                INSERT INTO story_visibility_grants (
                    id, project_id, record_type, record_id, entity_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(grant.get("id"), "grant.id"),
                    store.project_id,
                    record_type,
                    record_id,
                    entity_id,
                    grant.get("created_at", _now()),
                    grant.get("updated_at", _now()),
                ),
            )


def restore_asset_rows(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        """形象图的挂靠随提交历史回来；引用必须指向**这一次恢复出来的**记录。"""

        for item in snapshot.get("assets", []) or []:
            asset = dict(item)
            if asset.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project asset")
            record_type = store._required_text(asset.get("record_type"), "asset.record_type")
            if record_type not in SCOPE_RECORD_TYPES:
                raise StoryStateError(f"commit contains an unsupported asset record type: {record_type}")
            record_id = store._required_text(asset.get("record_id"), "asset.record_id")
            table = SCOPE_RECORD_TYPES[record_type]
            if connection.execute(
                f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608
                (record_id, store.project_id),
            ).fetchone() is None:
                raise StoryStateError(
                    f"commit contains an asset about a missing record: {record_type}:{record_id}"
                )
            connection.execute(
                """
                INSERT INTO story_assets (
                    id, project_id, record_type, record_id, role, media_path, label,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(asset.get("id"), "asset.id"),
                    store.project_id,
                    record_type,
                    record_id,
                    store._required_text(asset.get("role"), "asset.role"),
                    store._required_text(asset.get("media_path"), "asset.media_path"),
                    str(asset.get("label") or ""),
                    asset.get("created_at", _now()),
                    asset.get("updated_at", _now()),
                ),
            )


def restore_cognition_rows(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]) -> None:
        """认知与披露随提交历史一起回来。

        恢复出来的引用必须指向**这一次恢复出来的**记录：人物的信念挂到一条已经不存在的
        事实上，等于凭空造出一段他从未有过的认知。
        """

        def present(table: str, record_id: str) -> bool:
            return (
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608
                    (record_id, store.project_id),
                ).fetchone()
                is not None
            )

        for item in snapshot.get("cognitions", []) or []:
            cognition = dict(item)
            if cognition.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project cognition record")
            knower = store._required_text(cognition.get("knower_entity_id"), "cognition.knower_entity_id")
            if not present("entities", knower):
                raise StoryStateError(f"commit contains a cognition for a missing knower: {knower}")
            record_type = store._required_text(cognition.get("record_type"), "cognition.record_type")
            if record_type not in SCOPE_RECORD_TYPES:
                raise StoryStateError(
                    f"commit contains an unsupported cognition record type: {record_type}"
                )
            record_id = store._required_text(cognition.get("record_id"), "cognition.record_id")
            if not present(SCOPE_RECORD_TYPES[record_type], record_id):
                raise StoryStateError(
                    f"commit contains a cognition about a missing record: {record_type}:{record_id}"
                )
            stance = store._required_text(cognition.get("stance"), "cognition.stance")
            if stance not in COGNITION_STANCES:
                raise StoryStateError(f"commit contains an unsupported cognition stance: {stance}")
            for field in ("from_position_id", "until_position_id"):
                value = cognition.get(field) or None
                if value is not None and not present("story_positions", value):
                    raise StoryStateError(
                        f"commit contains a cognition pointing at a missing position: {value}"
                    )
            connection.execute(
                """
                INSERT INTO story_cognitions (
                    id, project_id, knower_entity_id, record_type, record_id, stance, content,
                    from_position_id, until_position_id, evidence_json, metadata_json,
                    revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(cognition.get("id"), "cognition.id"),
                    store.project_id,
                    knower,
                    record_type,
                    record_id,
                    stance,
                    str(cognition.get("content") or ""),
                    cognition.get("from_position_id") or None,
                    cognition.get("until_position_id") or None,
                    json.dumps(list(cognition.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(cognition.get("metadata") or {}), ensure_ascii=False),
                    str(cognition.get("revision_id") or "1"),
                    cognition.get("created_at", _now()),
                    cognition.get("updated_at", _now()),
                ),
            )

        for item in snapshot.get("disclosures", []) or []:
            disclosure = dict(item)
            if disclosure.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project disclosure record")
            record_type = store._required_text(disclosure.get("record_type"), "disclosure.record_type")
            if record_type not in SCOPE_RECORD_TYPES:
                raise StoryStateError(
                    f"commit contains an unsupported disclosure record type: {record_type}"
                )
            record_id = store._required_text(disclosure.get("record_id"), "disclosure.record_id")
            if not present(SCOPE_RECORD_TYPES[record_type], record_id):
                raise StoryStateError(
                    f"commit contains a disclosure of a missing record: {record_type}:{record_id}"
                )
            audience = str(disclosure.get("audience") or "reader")
            if audience != "reader" and not present("entities", audience):
                raise StoryStateError(f"commit contains a disclosure to a missing audience: {audience}")
            position = disclosure.get("position_id") or None
            if position is not None and not present("story_positions", position):
                raise StoryStateError(
                    f"commit contains a disclosure at a missing position: {position}"
                )
            connection.execute(
                """
                INSERT INTO story_disclosures (
                    id, project_id, record_type, record_id, audience, position_id,
                    evidence_json, metadata_json, revision_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store._required_text(disclosure.get("id"), "disclosure.id"),
                    store.project_id,
                    record_type,
                    record_id,
                    audience,
                    position,
                    json.dumps(list(disclosure.get("evidence") or []), ensure_ascii=False),
                    json.dumps(dict(disclosure.get("metadata") or {}), ensure_ascii=False),
                    str(disclosure.get("revision_id") or "1"),
                    disclosure.get("created_at", _now()),
                    disclosure.get("updated_at", _now()),
                ),
            )


def restore_workflow_rows(store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any], *, entity_ids: set[str], chapter_ids: set[str], revision_ids: set[str], proposal_ids: set[str]) -> None:
        """Restore optional review/job state inside the caller's transaction."""
        tables = (
            "story_waivers",
            "story_findings",
            "story_audits",
            "story_proposal_meta",
            "story_job_events",
            "story_jobs",
            "story_review_idempotency",
            "story_job_idempotency",
        )
        for table in tables:
            if store._table_exists(connection, table):
                connection.execute(f"DELETE FROM {table} WHERE project_id = ?", (store.project_id,))

        audits = snapshot.get("audits", []) or []
        audit_ids: set[str] = set()
        if store._table_exists(connection, "story_audits"):
            for audit in audits:
                if audit.get("project_id") != store.project_id:
                    raise StoryStateError("commit contains a cross-project audit")
                audit_id = store._required_text(audit.get("id"), "audit.id")
                if audit.get("chapter_id") not in chapter_ids or audit.get("chapter_revision_id") not in revision_ids:
                    raise StoryStateError("commit contains a dangling audit reference")
                audit_ids.add(audit_id)
                connection.execute(
                    """
                    INSERT INTO story_audits
                    (id, project_id, chapter_id, chapter_revision_id, input_fingerprint,
                     rule_version, status, report_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audit_id,
                        store.project_id,
                        audit["chapter_id"],
                        audit["chapter_revision_id"],
                        str(audit.get("input_fingerprint") or ""),
                        str(audit.get("rule_version") or "deterministic-v1"),
                        str(audit.get("status") or "unverified"),
                        json.dumps(audit.get("report") or {}, ensure_ascii=False),
                        audit.get("created_at", _now()),
                        audit.get("updated_at", _now()),
                    ),
                )

        finding_ids: set[str] = set()
        findings = snapshot.get("findings", []) or []
        if store._table_exists(connection, "story_findings"):
            for finding in findings:
                if finding.get("project_id") != store.project_id or finding.get("audit_id") not in audit_ids:
                    raise StoryStateError("commit contains a dangling finding reference")
                finding_id = store._required_text(finding.get("id"), "finding.id")
                finding_ids.add(finding_id)
                connection.execute(
                    """
                    INSERT INTO story_findings
                    (id, project_id, audit_id, rule_id, rule_version, severity,
                     message, source_json, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        finding_id,
                        store.project_id,
                        finding["audit_id"],
                        store._required_text(finding.get("rule_id"), "finding.rule_id"),
                        str(finding.get("rule_version") or "deterministic-v1"),
                        str(finding.get("severity") or "info"),
                        store._required_text(finding.get("message"), "finding.message"),
                        json.dumps(finding.get("source") or {}, ensure_ascii=False),
                        str(finding.get("status") or "active"),
                        finding.get("created_at", _now()),
                        finding.get("updated_at", _now()),
                    ),
                )

        waivers = snapshot.get("waivers", []) or []
        if store._table_exists(connection, "story_waivers"):
            for waiver in waivers:
                if (
                    waiver.get("project_id") != store.project_id
                    or waiver.get("audit_id") not in audit_ids
                    or waiver.get("finding_id") not in finding_ids
                ):
                    raise StoryStateError("commit contains a dangling waiver reference")
                connection.execute(
                    """
                    INSERT INTO story_waivers
                    (id, project_id, finding_id, audit_id, input_fingerprint,
                     scope, reason, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        store._required_text(waiver.get("id"), "waiver.id"),
                        store.project_id,
                        waiver["finding_id"],
                        waiver["audit_id"],
                        str(waiver.get("input_fingerprint") or ""),
                        str(waiver.get("scope") or "chapter"),
                        store._required_text(waiver.get("reason"), "waiver.reason"),
                        waiver.get("created_at", _now()),
                    ),
                )

        proposal_meta = snapshot.get("proposal_meta", []) or []
        if store._table_exists(connection, "story_proposal_meta"):
            for meta in proposal_meta:
                if meta.get("project_id") != store.project_id or meta.get("proposal_id") not in proposal_ids:
                    raise StoryStateError("commit contains a dangling proposal metadata reference")
                connection.execute(
                    """
                    INSERT INTO story_proposal_meta
                    (proposal_id, project_id, task, input_fingerprint,
                     chapter_revision_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        meta["proposal_id"],
                        store.project_id,
                        str(meta.get("task") or "canon-proposal"),
                        str(meta.get("input_fingerprint") or ""),
                        meta.get("chapter_revision_id"),
                        meta.get("created_at", _now()),
                    ),
                )

        jobs = snapshot.get("jobs", []) or []
        job_ids: set[str] = set()
        if store._table_exists(connection, "story_jobs"):
            for job in jobs:
                if job.get("project_id") != store.project_id:
                    raise StoryStateError("commit contains a cross-project job")
                if job.get("chapter_id") and job.get("chapter_id") not in chapter_ids:
                    raise StoryStateError("commit contains a dangling job chapter")
                if job.get("chapter_revision_id") and job.get("chapter_revision_id") not in revision_ids:
                    raise StoryStateError("commit contains a dangling job revision")
                job_id = store._required_text(job.get("id"), "job.id")
                job_ids.add(job_id)
                status = str(job.get("status") or "queued")
                error = job.get("error")
                if status in {"queued", "running"}:
                    status = "outcome_unknown"
                    error = {"code": "recovery_required", "reason": "commit_restore"}
                connection.execute(
                    """
                    INSERT INTO story_jobs
                    (id, project_id, task, status, input_json, input_fingerprint,
                     chapter_id, chapter_revision_id, story_commit_id, attempt,
                     worker_id, lease_token, lease_expires_at, result_json, error_json,
                     created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        store.project_id,
                        store._required_text(job.get("task"), "job.task"),
                        status,
                        json.dumps(job.get("input") or {}, ensure_ascii=False),
                        str(job.get("input_fingerprint") or ""),
                        job.get("chapter_id"),
                        job.get("chapter_revision_id"),
                        job.get("story_commit_id"),
                        int(job.get("attempt", 1)),
                        json.dumps(job.get("result"), ensure_ascii=False) if job.get("result") is not None else None,
                        json.dumps(error, ensure_ascii=False) if error is not None else None,
                        job.get("created_at", _now()),
                        job.get("updated_at", _now()),
                    ),
                )

        events = snapshot.get("job_events", []) or []
        if store._table_exists(connection, "story_job_events"):
            for event in events:
                if event.get("project_id") != store.project_id or event.get("job_id") not in job_ids:
                    raise StoryStateError("commit contains a dangling job event")
                connection.execute(
                    """
                    INSERT INTO story_job_events
                    (job_id, seq, project_id, event_type, payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["job_id"],
                        int(event.get("seq", 0)),
                        store.project_id,
                        store._required_text(event.get("event_type"), "job_event.event_type"),
                        json.dumps(event.get("payload") or {}, ensure_ascii=False),
                        event.get("created_at", _now()),
                    ),
                )

        if store._table_exists(connection, "story_chapter_settlements"):
            if "settlements" in snapshot:
                connection.execute(
                    "DELETE FROM story_chapter_settlements WHERE project_id = ?",
                    (store.project_id,),
                )
                for settlement in snapshot.get("settlements", []) or []:
                    if settlement.get("project_id") != store.project_id:
                        raise StoryStateError("commit contains a cross-project settlement")
                    chapter_id = str(settlement.get("chapter_id") or "")
                    if chapter_id not in chapter_ids:
                        continue
                    settlement_id = store._required_text(settlement.get("id"), "settlement.id")
                    payload_value = settlement.get("payload")
                    if payload_value is None and isinstance(settlement.get("payload_json"), str):
                        payload_json = settlement["payload_json"]
                    else:
                        payload_json = json.dumps(payload_value or {}, ensure_ascii=False)
                    connection.execute(
                        """
                        INSERT INTO story_chapter_settlements (
                            id, project_id, chapter_id, chapter_revision_id, based_on_content_hash,
                            origin, status, payload_json, error_code, error_message,
                            model, provider, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            settlement_id,
                            store.project_id,
                            chapter_id,
                            str(settlement.get("chapter_revision_id") or ""),
                            str(settlement.get("based_on_content_hash") or ""),
                            str(settlement.get("origin") or "auto"),
                            str(settlement.get("status") or "pending"),
                            payload_json,
                            str(settlement.get("error_code") or ""),
                            str(settlement.get("error_message") or ""),
                            str(settlement.get("model") or ""),
                            str(settlement.get("provider") or ""),
                            settlement.get("created_at", _now()),
                            settlement.get("updated_at", _now()),
                        ),
                    )
            elif chapter_ids:
                placeholders = ", ".join("?" for _ in chapter_ids)
                connection.execute(
                    f"DELETE FROM story_chapter_settlements WHERE project_id = ? AND chapter_id NOT IN ({placeholders})",
                    (store.project_id, *sorted(chapter_ids)),
                )
            else:
                connection.execute(
                    "DELETE FROM story_chapter_settlements WHERE project_id = ?",
                    (store.project_id,),
                )


def workflow_snapshot_rows(store: Any, table: str) -> list[dict[str, Any]]:
        """Read optional review/job tables without making them core schema."""
        json_fields = {
            "story_audits": ("report_json", "report"),
            "story_findings": ("source_json", "source"),
            "story_jobs": ("input_json", "input", "result_json", "result", "error_json", "error"),
            "story_job_events": ("payload_json", "payload"),
            "story_chapter_settlements": ("payload_json", "payload"),
        }
        with store._connect() as connection:
            if not store._table_exists(connection, table):
                return []
            if table == "story_job_events":
                rows = connection.execute(
                    "SELECT * FROM story_job_events WHERE project_id = ? ORDER BY job_id, seq",
                    (store.project_id,),
                ).fetchall()
            else:
                rows = connection.execute(
                    f"SELECT * FROM {table} WHERE project_id = ? ORDER BY rowid",
                    (store.project_id,),
                ).fetchall()
        result: list[dict[str, Any]] = []
        fields = json_fields.get(table, ())
        for row in rows:
            item = dict(row)
            for index in range(0, len(fields), 2):
                raw_field, public_field = fields[index], fields[index + 1]
                raw_value = item.pop(raw_field, None)
                item[public_field] = _json_value(raw_value, None)
            if table == "story_proposal_meta":
                item["id"] = item.get("proposal_id")
            elif table == "story_job_events":
                item["id"] = f"{item.get('job_id')}:{item.get('seq')}"
            result.append(item)
        return result


def restore_material_preferences_rows(
    store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
) -> None:
    """恢复作者偏好（AM04）。

    新快照：以快照为权威，本项目整表重写。
    旧快照没有这三把键：**保留**仍存在实体的偏好，只清掉已不存在实体的行 ——
    一份没有偏好域的旧提交不该把作者刚标过的重点当成"从未存在"。
    """

    preferences = snapshot.get("material_preferences")
    tags = snapshot.get("material_tags")
    order = snapshot.get("material_preference_order")
    if preferences is None and tags is None and order is None:
        for table in ("story_material_preferences", "story_material_tags"):
            connection.execute(
                f"DELETE FROM {table} WHERE project_id = ? AND entity_id NOT IN "  # noqa: S608
                "(SELECT id FROM entities WHERE project_id = ?)",
                (store.project_id, store.project_id),
            )
        return

    def present(entity_id: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM entities WHERE id = ? AND project_id = ?",
            (entity_id, store.project_id),
        ).fetchone() is not None

    for table in (
        "story_material_preferences",
        "story_material_tags",
        "story_material_preference_order",
    ):
        connection.execute(f"DELETE FROM {table} WHERE project_id = ?", (store.project_id,))

    # AM10：类型目录与绑定。旧快照没有这两把键时**不动**目录（一份老提交不该把作者
    # 建的类型抹掉）；带了绑定却没带定义的那一份直接拒绝，不猜身份。
    types = snapshot.get("material_types")
    bindings = snapshot.get("material_bindings")
    if types is not None:
        connection.execute(
            "DELETE FROM story_material_types WHERE project_id = ?", (store.project_id,)
        )
        for item in types:
            row = dict(item)
            if row.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project material type")
            connection.execute(
                """
                INSERT INTO story_material_types
                (project_id, id, normalized_label, label, base_kind, active, revision_id,
                 sort_order, icon, color_token, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store.project_id,
                    store._required_text(row.get("id"), "material_types.id"),
                    store._required_text(row.get("normalized_label"), "material_types.normalized_label"),
                    store._required_text(row.get("label"), "material_types.label"),
                    store._required_text(row.get("base_kind"), "material_types.base_kind"),
                    1 if row.get("active") else 0,
                    store._required_text(row.get("revision_id"), "material_types.revision_id"),
                    int(row.get("sort_order") or 0),
                    row.get("icon"),
                    row.get("color_token"),
                    str(row.get("created_at") or _now()),
                    str(row.get("updated_at") or _now()),
                ),
            )
    if bindings is not None:
        if types is None:
            raise StoryStateError(
                "commit carries material bindings without material type definitions"
            )
        connection.execute(
            "DELETE FROM story_material_bindings WHERE project_id = ?", (store.project_id,)
        )
        known_types = {
            str(row[0])
            for row in connection.execute(
                "SELECT id FROM story_material_types WHERE project_id = ?", (store.project_id,)
            ).fetchall()
        }
        for item in bindings:
            row = dict(item)
            if row.get("project_id") != store.project_id:
                raise StoryStateError("commit contains a cross-project material binding")
            entity_id = store._required_text(row.get("entity_id"), "material_bindings.entity_id")
            type_id = store._required_text(row.get("type_id"), "material_bindings.type_id")
            if not present(entity_id):
                raise StoryStateError(
                    f"commit contains a material binding for a missing entity: {entity_id}"
                )
            if type_id not in known_types:
                raise StoryStateError(
                    f"commit contains a material binding for a missing type: {type_id}"
                )
            connection.execute(
                """
                INSERT INTO story_material_bindings
                (project_id, entity_id, type_id, model_policy, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    store.project_id, entity_id, type_id,
                    str(row.get("model_policy") or "author_only"),
                    str(row.get("created_at") or _now()),
                ),
            )

    for item in preferences or []:
        row = dict(item)
        if row.get("project_id") != store.project_id:
            raise StoryStateError("commit contains a cross-project material preference")
        entity_id = store._required_text(row.get("entity_id"), "material_preferences.entity_id")
        if not present(entity_id):
            raise StoryStateError(
                f"commit contains a material preference for a missing entity: {entity_id}"
            )
        connection.execute(
            """
            INSERT INTO story_material_preferences
            (project_id, entity_id, highlight_order, display_fields_json, revision_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                store.project_id,
                entity_id,
                row.get("highlight_order"),
                str(row.get("display_fields_json") or "[]"),
                store._required_text(row.get("revision_id"), "material_preferences.revision_id"),
                str(row.get("updated_at") or _now()),
            ),
        )

    for item in tags or []:
        row = dict(item)
        if row.get("project_id") != store.project_id:
            raise StoryStateError("commit contains a cross-project material tag")
        entity_id = store._required_text(row.get("entity_id"), "material_tags.entity_id")
        if not present(entity_id):
            raise StoryStateError(
                f"commit contains a material tag for a missing entity: {entity_id}"
            )
        connection.execute(
            """
            INSERT INTO story_material_tags
            (project_id, entity_id, normalized_label, label, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                store.project_id,
                entity_id,
                store._required_text(row.get("normalized_label"), "material_tags.normalized_label"),
                store._required_text(row.get("label"), "material_tags.label"),
                str(row.get("created_at") or _now()),
            ),
        )

    for item in order or []:
        row = dict(item)
        if row.get("project_id") != store.project_id:
            raise StoryStateError("commit contains a cross-project highlight order")
        connection.execute(
            """
            INSERT INTO story_material_preference_order (project_id, revision_id, updated_at)
            VALUES (?, ?, ?)
            """,
            (
                store.project_id,
                store._required_text(
                    row.get("revision_id"), "material_preference_order.revision_id"
                ),
                str(row.get("updated_at") or _now()),
            ),
        )

    restore_material_field_rows(store, connection, snapshot)
    _restore_material_template_rows(store, connection, snapshot)


def restore_material_field_rows(
    store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
) -> None:
    """AM11：扩展字段四表。旧快照没有这些键时只清悬空行，不动作者已经填过的值。

    写入次序按外键来：定义 → 选项 → 条目绑定 → 值。前置检查在写任何一行之前做完，
    所以“带值却缺定义/绑定”的快照是**整份拒绝**，不会恢复成一个半截的库。
    """

    keys = ("material_fields", "material_options", "material_field_bindings", "material_values")
    present = {key: snapshot.get(key) for key in keys}
    if all(value is None for value in present.values()):
        connection.execute(
            "DELETE FROM story_material_values WHERE project_id = ? AND entity_id NOT IN"
            " (SELECT id FROM entities WHERE project_id = ?)",
            (store.project_id, store.project_id),
        )
        connection.execute(
            "DELETE FROM story_material_field_bindings WHERE project_id = ? AND entity_id NOT IN"
            " (SELECT id FROM entities WHERE project_id = ?)",
            (store.project_id, store.project_id),
        )
        return

    def entity_present(entity_id: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM entities WHERE id = ? AND project_id = ?",
            (entity_id, store.project_id),
        ).fetchone() is not None

    fields = [dict(item) for item in present["material_fields"] or []]
    options = [dict(item) for item in present["material_options"] or []]
    bindings = [dict(item) for item in present["material_field_bindings"] or []]
    values = [dict(item) for item in present["material_values"] or []]
    field_ids: set[str] = set()
    for row in fields:
        if row.get("project_id") != store.project_id:
            raise StoryStateError("commit contains a cross-project material field")
        field_id = store._required_text(row.get("id"), "material_fields.id")
        field_ids.add(field_id)
        owner = row.get("owner_entity_id")
        if owner is not None and not entity_present(str(owner)):
            raise StoryStateError(
                f"commit contains a private material field for a missing entity: {owner}"
            )
    for row in options:
        if store._required_text(row.get("field_id"), "material_options.field_id") not in field_ids:
            raise StoryStateError("commit contains a material option without its field definition")
    for row in bindings:
        field_id = store._required_text(row.get("field_id"), "material_field_bindings.field_id")
        if field_id not in field_ids:
            raise StoryStateError("commit contains a material field binding without its definition")
        entity_id = store._required_text(row.get("entity_id"), "material_field_bindings.entity_id")
        if not entity_present(entity_id):
            raise StoryStateError(
                f"commit contains a material field binding for a missing entity: {entity_id}"
            )
    bound = {(str(row["entity_id"]), str(row["field_id"])) for row in bindings}
    for row in values:
        entity_id = store._required_text(row.get("entity_id"), "material_values.entity_id")
        field_id = store._required_text(row.get("field_id"), "material_values.field_id")
        if (entity_id, field_id) not in bound:
            raise StoryStateError("commit contains a material value without its field binding")

    for table in (
        "story_material_values",
        "story_material_field_bindings",
        "story_material_options",
        "story_material_fields",
    ):
        connection.execute(f"DELETE FROM {table} WHERE project_id = ?", (store.project_id,))
    for row in fields:
        connection.execute(
            """
            INSERT INTO story_material_fields
            (project_id, id, type_key, owner_entity_id, label, value_type, config_json,
             active, sort_order, revision_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                store.project_id, str(row["id"]), store._required_text(row.get("type_key"), "field.type_key"),
                row.get("owner_entity_id"), store._required_text(row.get("label"), "field.label"),
                store._required_text(row.get("value_type"), "field.value_type"),
                str(row.get("config_json") or "{}"), 1 if row.get("active") else 0,
                int(row.get("sort_order") or 0),
                store._required_text(row.get("revision_id"), "field.revision_id"),
                str(row.get("created_at") or _now()), str(row.get("updated_at") or _now()),
            ),
        )
    for row in options:
        connection.execute(
            """
            INSERT INTO story_material_options
            (project_id, field_id, id, label, normalized_label, active, sort_order, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                store.project_id, str(row["field_id"]), store._required_text(row.get("id"), "option.id"),
                store._required_text(row.get("label"), "option.label"),
                str(row.get("normalized_label") or row.get("label")), 1 if row.get("active") else 0,
                int(row.get("sort_order") or 0), str(row.get("created_at") or _now()),
            ),
        )
    for row in bindings:
        connection.execute(
            """
            INSERT INTO story_material_field_bindings (project_id, entity_id, field_id, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                store.project_id, str(row["entity_id"]), str(row["field_id"]),
                str(row.get("created_at") or _now()),
            ),
        )
    for row in values:
        connection.execute(
            """
            INSERT INTO story_material_values
            (project_id, entity_id, field_id, value_json, target_entity_id, reference_status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                store.project_id, str(row["entity_id"]), str(row["field_id"]),
                str(row.get("value_json") or "null"), row.get("target_entity_id"),
                str(row.get("reference_status") or "active"), str(row.get("updated_at") or _now()),
            ),
        )


def _restore_material_template_rows(
    store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
) -> None:
    """AM18：模板随提交历史回来。旧快照没有这一把键时**不动**目录（与字段定义同一句理由）。"""

    rows = snapshot.get("material_templates")
    if rows is None:
        return
    connection.execute(
        "DELETE FROM story_material_templates WHERE project_id = ?", (store.project_id,)
    )
    known_fields = {
        str(row[0])
        for row in connection.execute(
            "SELECT id FROM story_material_fields WHERE project_id = ?", (store.project_id,)
        ).fetchall()
    }
    for item in rows:
        row = dict(item)
        if row.get("project_id") != store.project_id:
            raise StoryStateError("commit contains a cross-project material template")
        field_ids = [str(value) for value in json.loads(str(row.get("field_ids_json") or "[]"))]
        missing = [field_id for field_id in field_ids if field_id not in known_fields]
        if missing:
            # 模板引用了快照里没有的字段定义：整份拒绝，不猜身份。
            raise StoryStateError(
                "commit carries a material template for a missing field definition: "
                + ", ".join(missing[:3])
            )
        connection.execute(
            """
            INSERT INTO story_material_templates
            (project_id, id, label, type_key, field_ids_json, active, revision_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                store.project_id,
                store._required_text(row.get("id"), "material_templates.id"),
                store._required_text(row.get("label"), "material_templates.label"),
                store._required_text(row.get("type_key"), "material_templates.type_key"),
                json.dumps(field_ids, ensure_ascii=False),
                1 if row.get("active") else 0,
                store._required_text(row.get("revision_id"), "material_templates.revision_id"),
                str(row.get("created_at") or _now()),
                str(row.get("updated_at") or _now()),
            ),
        )


def restore_story_time_rows(
    store: Any, connection: sqlite3.Connection, snapshot: Mapping[str, Any]
) -> None:
    """Restore position-anchored field values after entities, positions and fields exist."""

    settings = snapshot.get("time_settings")
    state_changes = snapshot.get("state_changes")
    if settings is None and state_changes is None:
        return
    if settings is not None:
        row = dict(settings)
        if row.get("project_id") != store.project_id:
            raise StoryStateError("commit contains cross-project story time settings")
        connection.execute(
            """
            INSERT INTO story_time_settings (
                project_id, calendar_name, era_name, smallest_unit,
                conventions_json, revision_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET
                calendar_name = excluded.calendar_name,
                era_name = excluded.era_name,
                smallest_unit = excluded.smallest_unit,
                conventions_json = excluded.conventions_json,
                revision_id = excluded.revision_id,
                updated_at = excluded.updated_at
            """,
            (
                store.project_id,
                str(row.get("calendar_name") or ""),
                str(row.get("era_name") or ""),
                str(row.get("smallest_unit") or ""),
                json.dumps(dict(row.get("conventions") or {}), ensure_ascii=False),
                str(row.get("revision_id") or "0"),
                str(row.get("updated_at") or _now()),
            ),
        )
    if state_changes is None:
        return
    connection.execute(
        "DELETE FROM story_state_changes WHERE project_id = ?", (store.project_id,)
    )
    for item in state_changes or []:
        change = dict(item)
        if change.get("project_id") != store.project_id:
            raise StoryStateError("commit contains a cross-project entity state change")
        entity_id = store._required_text(change.get("entity_id"), "state_change.entity_id")
        position_id = store._required_text(
            change.get("effective_position_id"), "state_change.effective_position_id"
        )
        if connection.execute(
            "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (entity_id, store.project_id)
        ).fetchone() is None:
            raise StoryStateError("commit contains an entity state change for a missing entity")
        if connection.execute(
            "SELECT 1 FROM story_positions WHERE id = ? AND project_id = ?",
            (position_id, store.project_id),
        ).fetchone() is None:
            raise StoryStateError("commit contains an entity state change for a missing position")
        field_kind = str(change.get("field_kind") or "")
        if field_kind not in {"core", "profile", "extension"}:
            raise StoryStateError("commit contains an unsupported entity state field kind")
        connection.execute(
            """
            INSERT INTO story_state_changes (
                id, project_id, entity_id, field_kind, field_id,
                effective_position_id, before_json, after_json, evidence_json,
                source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                store._required_text(change.get("id"), "state_change.id"),
                store.project_id,
                entity_id,
                field_kind,
                store._required_text(change.get("field_id"), "state_change.field_id"),
                position_id,
                json.dumps(change.get("before"), ensure_ascii=False),
                json.dumps(change.get("after"), ensure_ascii=False),
                json.dumps(list(change.get("evidence") or []), ensure_ascii=False),
                str(change.get("source") or "author"),
                str(change.get("created_at") or _now()),
            ),
        )
