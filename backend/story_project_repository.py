"""Story-state project write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .story_plot_schema import PLOT_TABLES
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
    StoryProjectNotFound,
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


DRAFTING_CADENCE_MODES = ("single_polish", "continuous_draft")


def _normalize_drafting_cadence_mode(raw: Any, *, strict: bool = False) -> str:
    value = str(raw if raw is not None else "single_polish").strip()
    if value not in DRAFTING_CADENCE_MODES:
        if strict:
            raise StoryStateError("invalid_drafting_cadence_mode: unsupported drafting cadence mode")
        return "single_polish"
    return value


def _normalize_publication(raw: Any) -> dict[str, str]:
    parsed: Any = raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except (TypeError, ValueError):
            parsed = {}
    if not isinstance(parsed, Mapping):
        parsed = {}
    return {
        "title": str(parsed.get("title") or "").strip()[:200],
        "author": str(parsed.get("author") or "").strip()[:200],
        "description": str(parsed.get("description") or "").strip()[:2000],
        "language": str(parsed.get("language") or "zh-CN").strip()[:32] or "zh-CN",
        "cover_path": str(parsed.get("cover_path") or "").strip()[:500],
    }


def get_project(store: Any, *, create_if_missing: bool=True) -> dict[str, Any]:
        from .project_onboarding import new_project_instance

        now = _now()
        with store._connect() as connection:
            if create_if_missing:
                connection.execute(
                    """
                    INSERT INTO projects (id, name, is_implicit, created_at, updated_at, onboarding_instance, onboarding_fresh, creation_guide_fresh)
                    VALUES (?, ?, 1, ?, ?, ?, 1, 1)
                    ON CONFLICT(id) DO NOTHING
                    """,
                    (store.project_id, "Untitled Story", now, now, new_project_instance(connection, store.project_id, store.default_project_id)),
                )
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (store.project_id,)
            ).fetchone()
            if row is None:
                raise StoryProjectNotFound(f"project not found: {store.project_id}")
        project = dict(row)
        project["publication"] = _normalize_publication(project.pop("publication_json", "{}"))
        project["drafting_cadence_mode"] = _normalize_drafting_cadence_mode(
            project.get("drafting_cadence_mode", "single_polish")
        )
        # Creative freshness controls guidance, not the author's story content.
        project.pop("creation_guide_fresh", None)
        return project


def list_projects(store: Any, *, ensure_default: bool=True) -> list[dict[str, Any]]:
        """List the project catalog without exposing another project's state.

        Direct callers keep the legacy ``ensure_default`` behavior by default.
        HTTP discovery and startup recovery pass ``False`` so a read-only
        first run does not manufacture ``default / Untitled Story``.
        """
        if ensure_default:
            store.get_project()
        with store._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM projects ORDER BY lower(name), id"
            ).fetchall()
        return [dict(row) for row in rows]


def project_has_story_data(store: Any, project_id: str | None=None) -> bool:
        """Return whether a project contains intentional Story state.

        This lets the HTTP catalog offer recovery for an implicit legacy row
        without exposing its story content as an author-created project.
        """
        target = store._validate_project_id(project_id or store.project_id)
        tables = (
            "chapters",
            "entities",
            "facts",
            "threads",
            "relationships",
            "proposals",
            "story_commits",
        )
        with store._connect() as connection:
            return any(
                connection.execute(
                    f"SELECT 1 FROM {table} WHERE project_id = ? LIMIT 1",
                    (target,),
                ).fetchone()
                is not None
                for table in tables
            )


def create_project(store: Any, *, project_id: str, name: str, description: str='') -> dict[str, Any]:
        from .project_onboarding import new_project_instance

        project_id = store._validate_project_id(project_id)
        name = store._required_text(name, "name")
        now = _now()
        try:
            with store._connect() as connection:
                try:
                    connection.execute(
                        """
                        INSERT INTO projects (id, name, description, is_implicit, created_at, updated_at, onboarding_instance, onboarding_fresh, creation_guide_fresh)
                        VALUES (?, ?, ?, 0, ?, ?, ?, 1, 1)
                        """,
                        (project_id, name, str(description or "").strip(), now, now, new_project_instance(connection, project_id, store.default_project_id)),
                    )
                except sqlite3.IntegrityError:
                    legacy = connection.execute(
                        "SELECT * FROM projects WHERE id = ?", (project_id,)
                    ).fetchone()
                    if legacy is None or not bool(legacy["is_implicit"]):
                        raise
                    connection.execute(
                        """
                        UPDATE projects
                        SET name = ?, description = ?, is_implicit = 0, updated_at = ?
                        WHERE id = ?
                        """,
                        (name, str(description or "").strip(), now, project_id),
                    )
                row = connection.execute(
                    "SELECT * FROM projects WHERE id = ?", (project_id,)
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise StoryStateError(f"project already exists: {project_id}") from exc
        return dict(row)


def claim_project(store: Any, *, name: str, description: str='') -> dict[str, Any]:
        """Turn a legacy implicit project into an explicitly named project."""
        name = store._required_text(name, "name")
        now = _now()
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (store.project_id,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {store.project_id}")
            if not bool(row["is_implicit"]):
                return dict(row)
            connection.execute(
                """
                UPDATE projects
                SET name = ?, description = ?, is_implicit = 0, updated_at = ?
                WHERE id = ?
                """,
                (name, str(description or "").strip(), now, store.project_id),
            )
            claimed = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (store.project_id,)
            ).fetchone()
        return dict(claimed)


def update_project(
    store: Any,
    *,
    name: str | None=None,
    description: str | None=None,
    publication: Mapping[str, Any] | None=None,
    drafting_cadence_mode: str | None=None,
) -> dict[str, Any]:
        current = store.get_project(create_if_missing=False)
        values: dict[str, Any] = {}
        if name is not None:
            values["name"] = store._required_text(name, "name")
        if description is not None:
            values["description"] = str(description).strip()
        if drafting_cadence_mode is not None:
            values["drafting_cadence_mode"] = _normalize_drafting_cadence_mode(
                drafting_cadence_mode, strict=True
            )
        if publication is not None:
            existing_pub = _normalize_publication(current.get("publication"))
            merged_pub = {**existing_pub, **{k: v for k, v in dict(publication).items() if k in existing_pub and v is not None}}
            values["publication_json"] = json.dumps(
                _normalize_publication(merged_pub),
                ensure_ascii=False,
                sort_keys=True,
            )
        if values:
            values["updated_at"] = _now()
            assignments = ", ".join(f"{key} = ?" for key in values)
            with store._connect() as connection:
                connection.execute(
                    f"UPDATE projects SET {assignments} WHERE id = ?",
                    (*values.values(), store.project_id),
                )
        return store.get_project()


def delete_project(store: Any, project_id: str | None=None) -> dict[str, Any]:
        """Delete one explicit project and all of its project-scoped state.

        The default document workspace is deliberately protected. The caller
        that owns the filesystem root removes the matching project directory
        after this database transaction succeeds.
        """
        target = store._validate_project_id(project_id or store.project_id)
        if target == store.default_project_id:
            raise StoryStateError("default project cannot be deleted")

        deletion_priority = (
            *PLOT_TABLES,
            "story_creation_guide_operations",
            "story_creation_guides",
            # 蓝图四表（B05）：草稿/版本/操作先于 heads 删，逐表计数才说实话。
            "story_blueprint_drafts",
            "story_blueprint_revisions",
            "story_blueprint_operations",
            "story_blueprint_heads",
            # K04 的认知与披露挂在实体、位置与任意权威记录上，先于它们删。
            "story_cognitions",
            "story_disclosures",
            # DEC-007 的 POV 名单：与认知同侧，先于实体与关系删，逐表计数才说实话。
            "story_visibility_grants",
            # V08 形象图：挂在任意权威记录上，也先于它们删，否则计数会少报一张。
            "story_assets",
            # K03 的关系阶段与故事位置：episode 先于关系，边先于位置（外键是刻意保留的 ——
            # 阶段不能比它所依附的关系活得久）。节点先于事件与故事线。
            "story_thread_nodes",
            "story_events",
            "relationship_episodes",
            "story_state_changes",
            "story_time_settings",
            "story_material_workflow_runs",
            "story_position_edges",
            "story_positions",
            # K02 的导航层级：成员引用先于目录本身，目录又先于被引用的权威记录。
            # 为什么顺序要紧 —— 实测（DEV-20260927-025，`<WINDOWS_PATH>`）不是"反过来删会撞外键报错"：
            # 这些子表的外键是 `ON DELETE CASCADE` / `ON DELETE SET NULL`，父表先删**不会抛错**，
            # 而是把子表静默清空（于是 `deleted_rows` 少报一张）或把引用悄悄摘成 NULL。
            # 先删子表要的正是这两件：逐表计数说实话，链接不在没人看见的情况下断掉。
            "story_catalog_members",
            "story_catalogs",
            # Agent v2 rows are durable runtime state, but remain project
            # scoped.  Delete children before turns/sessions when foreign-key
            # enforcement is enabled on an existing database.
            "agent_v2_event_snapshots",
            "agent_v2_event_state",
            "agent_v2_events",
            "agent_v2_interactions",
            "agent_v2_operations",
            "agent_v2_checkpoints",
            "agent_v2_artifacts",
            "agent_v2_context_checkpoints",
            "agent_v2_context_compressions",
            "agent_v2_attempts",
            "agent_v2_turns",
            "agent_v2_sessions",
            "story_job_events",
            "story_findings",
            "story_waivers",
            "story_proposal_meta",
            "story_review_idempotency",
            "story_job_idempotency",
            "story_audits",
            "story_jobs",
            "narrative_runs",
            "draft_candidates",
            "setting_candidates",
            "story_cards",
            "card_sets",
            "delivery_artifacts",
            "facts",
            "relationships",
            "threads",
            "chapter_revisions",
            "chapters",
            "proposals",
            "story_commits",
            "entities",
            "story_rag_settings",
            "agent_memory_events",
            "agent_memory_chunks",
            "agent_memory_items",
            "agent_profiles",
        )

        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (target,)
            ).fetchone()
            if row is None:
                raise StoryStateError(f"project not found: {target}")
            if bool(row["is_implicit"]):
                raise StoryStateError("implicit project cannot be deleted")

            tables = store._project_scoped_tables(connection)
            ordered_tables = [
                table for table in deletion_priority if table in tables
            ]
            ordered_tables.extend(
                table for table in tables if table not in ordered_tables
            )
            deleted_rows: dict[str, int] = {}
            for table in ordered_tables:
                quoted_table = '"' + table.replace('"', '""') + '"'
                cursor = connection.execute(
                    f"DELETE FROM {quoted_table} WHERE project_id = ?",
                    (target,),
                )
                deleted_rows[table] = max(0, int(cursor.rowcount))
            connection.execute("DELETE FROM projects WHERE id = ?", (target,))

        return {
            "deleted": True,
            "id": target,
            "name": row["name"],
            "description": row["description"],
            "deleted_rows": deleted_rows,
        }
