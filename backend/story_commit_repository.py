"""Story-state commit write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import hashlib
import base64
import json
import zlib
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


def create_proposal(store: Any, *, kind: str, payload: Mapping[str, Any], source_revision: str | None=None, before: Mapping[str, Any] | None=None, after: Mapping[str, Any] | None=None, affected: Mapping[str, Any] | None=None, conflicts: Iterable[Mapping[str, Any]] | None=None, risks: Iterable[Mapping[str, Any]] | None=None, source_fingerprint: str='', idempotency_key: str='', commit_message: str='', actor: str='author', operation_id: str | None=None) -> dict[str, Any]:
        kind = store._required_text(kind, "kind")
        source_revision = store._required_text(source_revision, "source_revision")
        proposal_id = store._new_id("proposal")
        payload_hash = hashlib.sha256(
            json.dumps(dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        idempotency_key = str(idempotency_key or "").strip()
        now = _now()
        with store._connect() as connection:
            if idempotency_key:
                previous = connection.execute(
                    "SELECT * FROM proposals WHERE project_id = ? AND idempotency_key = ?",
                    (store.project_id, idempotency_key),
                ).fetchone()
                if previous is not None:
                    if str(previous["payload_hash"] or "") != payload_hash:
                        raise StoryStateError("proposal idempotency conflict")
                    return store._proposal(previous)
            connection.execute(
                """
                INSERT INTO proposals
                (id, project_id, kind, payload_json, status, source_revision,
                 payload_hash, before_json, after_json, affected_json, conflicts_json,
                 risks_json, source_fingerprint, idempotency_key, commit_message,
                 actor, operation_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    proposal_id,
                    store.project_id,
                    kind,
                    json.dumps(dict(payload), ensure_ascii=False),
                    source_revision,
                    payload_hash,
                    json.dumps(dict(before or {}), ensure_ascii=False),
                    json.dumps(dict(after or {}), ensure_ascii=False),
                    json.dumps(dict(affected or {}), ensure_ascii=False),
                    json.dumps(list(conflicts or []), ensure_ascii=False),
                    json.dumps(list(risks or []), ensure_ascii=False),
                    str(source_fingerprint or ""),
                    idempotency_key,
                    str(commit_message or "").strip(),
                    str(actor or "author").strip() or "author",
                    operation_id,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
        return store._proposal(row)


def list_proposals(
    store: Any,
    *,
    status: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
        clauses = ["project_id = ?"]
        params: list[Any] = [store.project_id]
        if status:
            if status not in PROPOSAL_STATUSES:
                raise StoryStateError(f"unsupported proposal status: {status}")
            clauses.append("status = ?")
            params.append(status)
        if limit is not None and (
            not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200
        ):
            raise StoryStateError("limit must be between 1 and 200")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        window = ""
        if limit is not None:
            window = " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        elif offset:
            window = " LIMIT -1 OFFSET ?"
            params.append(offset)
        with store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM proposals WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC{window}",
                params,
            ).fetchall()
        return [store._proposal(row) for row in rows]


def get_proposal(store: Any, proposal_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ? AND project_id = ?",
                (str(proposal_id), store.project_id),
            ).fetchone()
        return store._proposal(row) if row else None


def set_proposal_status(
    store: Any,
    proposal_id: str,
    status: str,
    *,
    expected_status: str | None = None,
    expected_payload_hash: str | None = None,
) -> dict[str, Any]:
        if status not in PROPOSAL_STATUSES:
            raise StoryStateError(f"unsupported proposal status: {status}")
        where = "id = ? AND project_id = ?"
        params: list[Any] = [status, _now(), proposal_id, store.project_id]
        if expected_status is not None:
            where += " AND status = ?"
            params.append(expected_status)
        if expected_payload_hash is not None:
            where += " AND payload_hash = ?"
            params.append(expected_payload_hash)
        with store._connect() as connection:
            cursor = connection.execute(
                f"UPDATE proposals SET status = ?, updated_at = ? WHERE {where}",
                params,
            )
            row = connection.execute(
                "SELECT * FROM proposals WHERE id = ? AND project_id = ?",
                (proposal_id, store.project_id),
            ).fetchone()
        if row is None:
            raise StoryStateError("proposal not found")
        if cursor.rowcount == 0:
            raise StoryStateError("proposal_changed: proposal status or content changed before the update")
        return store._proposal(row)


def create_commit(store: Any, *, message: str, author: str='author') -> dict[str, Any]:
        message = store._required_text(message, "message")
        author = store._required_text(author, "author")
        # 快照与插入必须在同一个事务里：`_story_snapshot` 会多次读库，
        # 事务外构建会被并发写切出撕裂快照。
        with store.transaction():
            snapshot = store._story_snapshot()
            payload = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
            compressed = zlib.compress(payload, 6)
            now = _now()
            with store._connect() as connection:
                parent = connection.execute(
                    """
                    SELECT id FROM story_commits
                    WHERE project_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                    """,
                    (store.project_id,),
                ).fetchone()
                commit_id = store._new_id("commit")
                connection.execute(
                    """
                    INSERT INTO story_commits
                    (id, project_id, message, author, parent_id, snapshot_json,
                     snapshot_encoding, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'zlib+json', ?)
                    """,
                    (
                        commit_id,
                        store.project_id,
                        message,
                        author,
                        parent["id"] if parent else None,
                        compressed,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM story_commits WHERE id = ? AND project_id = ?",
                    (commit_id, store.project_id),
                ).fetchone()
        return store._commit(row)  # type: ignore[arg-type]


def get_commit(store: Any, commit_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM story_commits WHERE id = ? AND project_id = ?",
                (commit_id, store.project_id),
            ).fetchone()
        return store._commit(row, include_snapshot=True) if row else None


def diff_commit(store: Any, base_commit_id: str, *, target_commit_id: str | None=None) -> dict[str, Any]:
        """Return a read-only Story Control diff against a checkpoint or current state."""
        base = store.get_commit(base_commit_id)
        if base is None:
            raise StoryStateError("base commit not found")
        base_snapshot = base.get("snapshot") or {}
        if (base_snapshot.get("project") or {}).get("id") != store.project_id:
            raise StoryStateError("commit belongs to another project")

        if target_commit_id is None:
            target_snapshot = store._story_snapshot()
        else:
            target = store.get_commit(target_commit_id)
            if target is None:
                raise StoryStateError("target commit not found")
            target_snapshot = target.get("snapshot") or {}
            if (target_snapshot.get("project") or {}).get("id") != store.project_id:
                raise StoryStateError("commit belongs to another project")

        # Early guidance builds included this control flag in project snapshots.
        # Keep those immutable snapshots readable without a false story diff.
        before_project = {key: value for key, value in (base_snapshot.get("project") or {}).items() if key != "creation_guide_fresh"}
        after_project = {key: value for key, value in (target_snapshot.get("project") or {}).items() if key != "creation_guide_fresh"}
        return {
            "project_id": store.project_id,
            "base_commit_id": base_commit_id,
            "target_commit_id": target_commit_id,
            "project_changed": before_project != after_project,
            "entities": store._diff_collection(
                base_snapshot.get("entities", []), target_snapshot.get("entities", [])
            ),
            "relationships": store._diff_collection(
                base_snapshot.get("relationships", []), target_snapshot.get("relationships", [])
            ),
            "blueprint_heads": store._diff_collection(
                base_snapshot.get("blueprint_heads", []),
                target_snapshot.get("blueprint_heads", []),
            ),
            "chapters": store._diff_collection(
                base_snapshot.get("chapters", []), target_snapshot.get("chapters", [])
            ),
            "facts": store._diff_collection(
                base_snapshot.get("facts", []), target_snapshot.get("facts", [])
            ),
            "threads": store._diff_collection(
                base_snapshot.get("threads", []), target_snapshot.get("threads", [])
            ),
            "audits": store._diff_collection(
                base_snapshot.get("audits", []), target_snapshot.get("audits", [])
            ),
            "findings": store._diff_collection(
                base_snapshot.get("findings", []), target_snapshot.get("findings", [])
            ),
            "waivers": store._diff_collection(
                base_snapshot.get("waivers", []), target_snapshot.get("waivers", [])
            ),
            "proposal_meta": store._diff_collection(
                base_snapshot.get("proposal_meta", []), target_snapshot.get("proposal_meta", [])
            ),
            "jobs": store._diff_collection(
                base_snapshot.get("jobs", []), target_snapshot.get("jobs", [])
            ),
            "job_events": store._diff_collection(
                base_snapshot.get("job_events", []), target_snapshot.get("job_events", [])
            ),
            "catalogs": store._diff_collection(
                base_snapshot.get("catalogs", []), target_snapshot.get("catalogs", [])
            ),
            "catalog_members": store._diff_collection(
                base_snapshot.get("catalog_members", []), target_snapshot.get("catalog_members", [])
            ),
            "positions": store._diff_collection(
                base_snapshot.get("positions", []), target_snapshot.get("positions", [])
            ),
            "position_edges": store._diff_collection(
                base_snapshot.get("position_edges", []), target_snapshot.get("position_edges", [])
            ),
            "relationship_episodes": store._diff_collection(
                base_snapshot.get("relationship_episodes", []),
                target_snapshot.get("relationship_episodes", []),
            ),
            "events": store._diff_collection(
                base_snapshot.get("events", []), target_snapshot.get("events", [])
            ),
            "thread_nodes": store._diff_collection(
                base_snapshot.get("thread_nodes", []), target_snapshot.get("thread_nodes", [])
            ),
            "cognitions": store._diff_collection(
                base_snapshot.get("cognitions", []), target_snapshot.get("cognitions", [])
            ),
            "disclosures": store._diff_collection(
                base_snapshot.get("disclosures", []), target_snapshot.get("disclosures", [])
            ),
            # 许可的增减是作者动过手的那一格：历史视图看不见就等于漏了一整类变更
            "visibility_grants": store._diff_collection(
                base_snapshot.get("visibility_grants", []),
                target_snapshot.get("visibility_grants", []),
            ),
            "assets": store._diff_collection(
                base_snapshot.get("assets", []), target_snapshot.get("assets", [])
            ),            "card_sets": store._diff_collection(
                (base_snapshot.get("narrative") or {}).get("card_sets", []),
                (target_snapshot.get("narrative") or {}).get("card_sets", []),
            ),
            "story_cards": store._diff_collection(
                (base_snapshot.get("narrative") or {}).get("story_cards", []),
                (target_snapshot.get("narrative") or {}).get("story_cards", []),
            ),
            "narrative_runs": store._diff_collection(
                (base_snapshot.get("narrative") or {}).get("narrative_runs", []),
                (target_snapshot.get("narrative") or {}).get("narrative_runs", []),
            ),
            "draft_candidates": store._diff_collection(
                (base_snapshot.get("narrative") or {}).get("draft_candidates", []),
                (target_snapshot.get("narrative") or {}).get("draft_candidates", []),
            ),
            "setting_candidates": store._diff_collection(
                (base_snapshot.get("narrative") or {}).get("setting_candidates", []),
                (target_snapshot.get("narrative") or {}).get("setting_candidates", []),
            ),
            "delivery_artifacts": store._diff_collection(
                (base_snapshot.get("narrative") or {}).get("delivery_artifacts", []),
                (target_snapshot.get("narrative") or {}).get("delivery_artifacts", []),
            ),
        }


def _encode_commit_cursor(created_at: str, commit_id: str) -> str:
    raw = json.dumps({"created_at": created_at, "id": commit_id}, ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_commit_cursor(cursor: str) -> tuple[str, str]:
    padded = str(cursor or "") + "=" * (-len(str(cursor or "")) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StoryStateError("invalid commit cursor") from exc
    if not isinstance(payload, dict):
        raise StoryStateError("invalid commit cursor")
    created_at = str(payload.get("created_at") or "")
    commit_id = str(payload.get("id") or "")
    if not created_at or not commit_id:
        raise StoryStateError("invalid commit cursor")
    return created_at, commit_id


def list_commits_page(
    store: Any,
    *,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    """One page of commits, newest first, with a keyset cursor."""

    limit = max(1, min(int(limit), 200))
    where = ["project_id = ?"]
    params: list[Any] = [store.project_id]
    if cursor:
        after_created_at, after_id = _decode_commit_cursor(cursor)
        where.append("(created_at < ? OR (created_at = ? AND id < ?))")
        params += [after_created_at, after_created_at, after_id]
    params.append(limit + 1)
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT id, project_id, message, author, parent_id, snapshot_encoding, created_at"
            " FROM story_commits WHERE " + " AND ".join(where)
            + " ORDER BY created_at DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
    has_more = len(rows) > limit
    page = list(rows[:limit])
    last = page[-1] if has_more else None
    tags_by_commit: dict[str, list[str]] = {}
    for tag in list_commit_tags(store):
        tags_by_commit.setdefault(str(tag["commit_id"]), []).append(str(tag["name"]))
    return {
        "commits": [
            {**store._commit(row), "tags": tags_by_commit.get(str(row["id"]), [])}
            for row in page
        ],
        "next_cursor": (
            _encode_commit_cursor(str(last["created_at"]), str(last["id"]))
            if last is not None
            else None
        ),
        "has_more": has_more,
        "tags": list_commit_tags(store),
    }


def list_commit_tags(store: Any) -> list[dict[str, Any]]:
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT name, commit_id, created_at FROM story_commit_tags"
            " WHERE project_id = ? ORDER BY created_at, name",
            (store.project_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def create_commit_tag(store: Any, *, commit_id: str, name: str) -> dict[str, Any]:
    clean_name = store._required_text(name, "name")[:60]
    commit = store.get_commit(commit_id)
    if commit is None:
        raise StoryStateError("commit not found")
    now = _now()
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO story_commit_tags (project_id, name, commit_id, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(project_id, name) DO UPDATE SET
                commit_id = excluded.commit_id,
                created_at = excluded.created_at
            """,
            (store.project_id, clean_name, str(commit_id), now),
        )
    return {"name": clean_name, "commit_id": str(commit_id), "created_at": now}


def delete_commit_tag(store: Any, *, name: str) -> dict[str, Any]:
    clean_name = store._required_text(name, "name")[:60]
    with store._connect() as connection:
        cursor = connection.execute(
            "DELETE FROM story_commit_tags WHERE project_id = ? AND name = ?",
            (store.project_id, clean_name),
        )
    if cursor.rowcount != 1:
        raise StoryStateError("commit tag not found")
    return {"name": clean_name, "deleted": True}


def list_commits(store: Any, *, limit: int = 50) -> list[dict[str, Any]]:
    """The newest `limit` commits as a plain list (the pre-pagination shape)."""

    return list_commits_page(store, limit=limit)["commits"]


def restore_commit(store: Any, commit_id: str, *, message: str | None=None) -> dict[str, Any]:
        target = store.get_commit(commit_id)
        if target is None:
            raise StoryStateError("commit not found")
        snapshot = target.get("snapshot") or {}
        project = snapshot.get("project") or {}
        if project.get("id") != store.project_id:
            raise StoryStateError("commit belongs to another project")

        from .story_narrative import NarrativeStore

        narrative = NarrativeStore(store)
        checkpoint = store.create_commit(message=f"Checkpoint before restoring {commit_id}")
        try:
            with store._connect() as connection:
                # Legacy commit snapshots omit the 10 profile/resource tables whose FKs
                # cascade-delete when entities are cleared; capture them before deletion
                # so restoring an older commit never irreversibly wipes author data.
                profile_tables = story_commit_protocol.ENTITY_PROFILE_AND_RESOURCE_TABLES
                has_profile_snapshot = any(table in snapshot for table in profile_tables)
                legacy_profiles_backup: dict[str, list[dict[str, Any]]] = {}
                if not has_profile_snapshot:
                    for table in profile_tables:
                        if store._table_exists(connection, table):
                            legacy_profiles_backup[table] = [
                                dict(row)
                                for row in connection.execute(
                                    f'SELECT * FROM "{table}" WHERE project_id = ?',  # noqa: S608
                                    (store.project_id,),
                                ).fetchall()
                            ]
                connection.execute(
                    "UPDATE projects SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                    (
                        store._required_text(project.get("name"), "project.name"),
                        str(project.get("description") or ""),
                        _now(),
                        store.project_id,
                    ),
                )
                # Remove dependent state before entities.  The explicit order
                # keeps restores valid even when foreign-key enforcement is
                # enabled on a database created by a later schema version.
                # K03：阶段先于关系、边先于位置 —— 关系一删，挂在它身上的阶段就没有归属了。
                connection.execute("DELETE FROM story_cognitions WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM story_disclosures WHERE project_id = ?", (store.project_id,))
                # V08：挂靠没有指向实体的外键（record_type/record_id 是间接引用），不显式清就会留下来
                # 指向一次恢复后已不存在的记录。
                connection.execute("DELETE FROM story_assets WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM story_thread_nodes WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM story_events WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM relationship_episodes WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM story_position_edges WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM story_positions WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM facts WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM relationships WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM threads WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM entities WHERE project_id = ?", (store.project_id,))
                # 导航投影先清后建：引用先于目录（目录有自引用外键，父在子之前回来）。
                connection.execute("DELETE FROM story_catalog_members WHERE project_id = ?", (store.project_id,))
                connection.execute("DELETE FROM story_catalogs WHERE project_id = ?", (store.project_id,))

                entity_ids: set[str] = set()
                for entity in snapshot.get("entities", []):
                    if entity.get("project_id") != store.project_id:
                        raise StoryStateError("commit contains a cross-project entity")
                    entity_ids.add(store._required_text(entity.get("id"), "entity.id"))
                    connection.execute(
                        """
                        INSERT INTO entities
                        (id, project_id, kind, name, summary, aliases_json, status,
                         metadata_json, revision_id, source_stamp, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            entity["id"], store.project_id, entity["kind"], entity["name"],
                            entity.get("summary", ""), json.dumps(entity.get("aliases", []), ensure_ascii=False),
                            entity.get("status", "active"), json.dumps(entity.get("metadata", {}), ensure_ascii=False),
                            store._new_id("rev"), entity.get("source_stamp"),
                            entity.get("created_at", _now()), entity.get("updated_at", _now()),
                        ),
                    )

                # 章节是**文稿**，不是正典：恢复只更新已存在章节的元数据，
                # 不重建已删除的章节、也不删恢复点之后新建的章节。
                # `current_revision_id` / `content_hash` 是正文的指针，一律不动。
                chapter_ids = {
                    str(row["id"])
                    for row in connection.execute(
                        "SELECT id FROM chapters WHERE project_id = ?", (store.project_id,)
                    )
                }
                skipped_chapters: list[str] = []
                for chapter in snapshot.get("chapters", []):
                    if chapter.get("project_id") != store.project_id:
                        raise StoryStateError("commit contains a cross-project chapter")
                    chapter_id = store._required_text(chapter.get("id"), "chapter.id")
                    if chapter_id not in chapter_ids:
                        skipped_chapters.append(chapter_id)
                        continue
                    pov_entity_id = chapter.get("pov_entity_id")
                    if pov_entity_id is not None and pov_entity_id not in entity_ids:
                        raise StoryStateError("commit contains a dangling chapter POV endpoint")
                    participants = store._normalize_entity_ids(
                        chapter.get("participant_entity_ids", []), "participant_entity_id"
                    )
                    if not set(participants).issubset(entity_ids):
                        raise StoryStateError("commit contains a dangling chapter participant endpoint")
                    connection.execute(
                        """
                        UPDATE chapters
                        SET title = ?, status = ?, pov_entity_id = ?,
                            participant_entity_ids_json = ?, contract_json = ?, updated_at = ?
                        WHERE project_id = ? AND id = ?
                        """,
                        (
                            store._required_text(chapter.get("title"), "chapter.title"),
                            chapter.get("status", "planned"),
                            pov_entity_id,
                            json.dumps(participants, ensure_ascii=False),
                            json.dumps(chapter.get("contract", {}), ensure_ascii=False),
                            _now(),
                            store.project_id,
                            chapter_id,
                        ),
                    )

                revision_ids = {
                    str(row["id"])
                    for row in connection.execute(
                        "SELECT id FROM chapter_revisions WHERE project_id = ?",
                        (store.project_id,),
                    )
                }

                for fact in snapshot.get("facts", []):
                    if fact.get("project_id") != store.project_id:
                        raise StoryStateError("commit contains a cross-project fact")
                    if fact.get("subject_entity_id") not in entity_ids:
                        raise StoryStateError("commit contains a dangling fact subject")
                    object_entity_id = fact.get("object_entity_id")
                    if object_entity_id is not None and object_entity_id not in entity_ids:
                        raise StoryStateError("commit contains a dangling fact object")
                    if object_entity_id is None and not str(fact.get("object_value") or "").strip():
                        raise StoryStateError("commit contains a fact without an object")
                    connection.execute(
                        """
                        INSERT INTO facts
                        (id, project_id, subject_entity_id, predicate, object_entity_id,
                         object_value, status, evidence_json, valid_from, valid_to, source,
                         confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            store._required_text(fact.get("id"), "fact.id"),
                            store.project_id,
                            fact["subject_entity_id"],
                            store._required_text(fact.get("predicate"), "fact.predicate"),
                            object_entity_id,
                            str(fact.get("object_value") or "").strip() or None,
                            fact.get("status", "active"),
                            json.dumps(fact.get("evidence", []), ensure_ascii=False),
                            fact.get("valid_from"),
                            fact.get("valid_to"),
                            fact.get("source", "author"),
                            fact.get("confidence", "confirmed"),
                            store._new_id("rev"),
                            fact.get("source_stamp", fact.get("revision_id", "initial")),
                            str(fact.get("notes") or ""),
                            json.dumps(fact.get("metadata", {}), ensure_ascii=False),
                            fact.get("created_at", _now()),
                            fact.get("updated_at", _now()),
                        ),
                    )

                for relationship in snapshot.get("relationships", []):
                    if relationship.get("project_id") != store.project_id:
                        raise StoryStateError("commit contains a cross-project relationship")
                    if relationship.get("source_entity_id") not in entity_ids or relationship.get("target_entity_id") not in entity_ids:
                        raise StoryStateError("commit contains a dangling relationship endpoint")
                    connection.execute(
                        """
                        INSERT INTO relationships
                        (id, project_id, source_entity_id, target_entity_id, relation_type,
                         direction, status, evidence_json, valid_from, valid_to, visibility,
                         source, confidence, revision_id, source_stamp, notes, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            relationship["id"], store.project_id, relationship["source_entity_id"],
                            relationship["target_entity_id"], relationship["relation_type"],
                            relationship.get("direction", "directed"), relationship.get("status", "active"),
                            json.dumps(relationship.get("evidence", []), ensure_ascii=False),
                            relationship.get("valid_from"), relationship.get("valid_to"),
                            relationship.get("visibility", "public"), relationship.get("source", "author"),
                            relationship.get("confidence", "confirmed"), store._new_id("rev"),
                            relationship.get("source_stamp", relationship.get("revision_id", "initial")),
                            relationship.get("notes", ""),
                            json.dumps(relationship.get("metadata", {}), ensure_ascii=False),
                            relationship.get("created_at", _now()),
                            relationship.get("updated_at", _now()),
                        ),
                    )

                for thread in snapshot.get("threads", []):
                    if thread.get("project_id") != store.project_id:
                        raise StoryStateError("commit contains a cross-project thread")
                    thread_entity_ids = store._normalize_entity_ids(
                        thread.get("entity_ids", []), "entity_id"
                    )
                    thread_chapter_ids = store._normalize_entity_ids(
                        thread.get("chapter_ids", []), "chapter_id"
                    )
                    if not set(thread_entity_ids).issubset(entity_ids):
                        raise StoryStateError("commit contains a dangling thread entity")
                    if not set(thread_chapter_ids).issubset(chapter_ids):
                        raise StoryStateError("commit contains a dangling thread chapter")
                    connection.execute(
                        """
                        INSERT INTO threads
                        (id, project_id, title, summary, status, entity_ids_json,
                         chapter_ids_json, payoff_min_chapter, payoff_max_chapter,
                         payoff_priority, thread_kind, revision_id, source_stamp, metadata_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            store._required_text(thread.get("id"), "thread.id"),
                            store.project_id,
                            store._required_text(thread.get("title"), "thread.title"),
                            str(thread.get("summary") or ""),
                            thread.get("status", "open"),
                            json.dumps(thread_entity_ids, ensure_ascii=False),
                            json.dumps(thread_chapter_ids, ensure_ascii=False),
                            thread.get("payoff_min_chapter"),
                            thread.get("payoff_max_chapter"),
                            str(thread.get("payoff_priority") or "normal"),
                            str(thread.get("thread_kind") or "plot"),
                            store._new_id("rev"),
                            thread.get("source_stamp", thread.get("revision_id", "initial")),
                            json.dumps(thread.get("metadata", {}), ensure_ascii=False),
                            thread.get("created_at", _now()),
                            thread.get("updated_at", _now()),
                        ),
                    )

                proposal_ids = {
                    str(row["id"])
                    for row in connection.execute(
                        "SELECT id FROM proposals WHERE project_id = ?", (store.project_id,)
                    )
                }

                restore_context = {
                    "entity_ids": entity_ids,
                    "chapter_ids": chapter_ids,
                    "revision_ids": revision_ids,
                    "proposal_ids": proposal_ids,
                }
                story_commit_protocol.SNAPSHOT_DOMAINS[0].restore(
                    store, connection, snapshot, restore_context
                )
                narrative.restore_snapshot(connection, snapshot.get("narrative"))
                for domain in story_commit_protocol.SNAPSHOT_DOMAINS[1:]:
                    effective_snapshot = (
                        legacy_profiles_backup
                        if domain.name == "entity_profiles_and_resources" and not has_profile_snapshot
                        else snapshot
                    )
                    domain.restore(store, connection, effective_snapshot, restore_context)
        except (KeyError, sqlite3.IntegrityError) as exc:
            raise StoryStateError("commit restore failed; current state was not published") from exc

        restored_commit = store.create_commit(message=message or f"Restore {commit_id}")
        return {
            "restored_from": commit_id,
            "checkpoint": checkpoint,
            "commit": restored_commit,
            # 快照里有、但现在不存在的章节：恢复不重建它们（章节是文稿，不是正典）。
            "skipped_chapters": skipped_chapters,
        }
