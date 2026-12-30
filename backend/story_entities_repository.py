"""Story-state entities write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Mapping

from .story_state_base import (
    ENTITY_KINDS,
    ENTITY_STATUSES,
    STORY_ENTITY_NAME_MAX_CHARS,
    STORY_ENTITY_SUMMARY_MAX_CHARS,
    STORY_QUERY_MAX_CHARS,
    StoryRevisionError,
    StoryStateError,
    _json_value,
    _now,
)
from . import story_world_rule_ownership
from . import story_entity_reference_repository


LIFE_STATUSES = {"alive", "deceased", "unknown"}


def _validate_entity_metadata(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    """WP-02: 角色叙事生死只存 ``entities.metadata_json``，不进 ``entities.status``。"""

    normalized = dict(metadata or {})
    if "life_status" in normalized and normalized.get("life_status") not in LIFE_STATUSES:
        raise StoryStateError("invalid_life_status")
    for key in ("died_at_position_id", "died_in_chapter_id"):
        value = normalized.get(key)
        if value is not None and not isinstance(value, str):
            raise StoryStateError(f"invalid_{key}")
    return normalized


def create_entity(store: Any, *, kind: str, name: str, summary: str='', aliases: Iterable[str] | None=None, status: str='active', metadata: Mapping[str, Any] | None=None, source_stamp: str | None=None) -> dict[str, Any]:
        kind = store._required_text(kind, "kind").lower()
        if kind not in ENTITY_KINDS:
            raise StoryStateError(f"unsupported entity kind: {kind}")
        name = store._required_text(name, "name")
        if len(name) > STORY_ENTITY_NAME_MAX_CHARS:
            raise StoryStateError(f"entity name must be at most {STORY_ENTITY_NAME_MAX_CHARS} characters")
        normalized_summary = str(summary or "").strip()
        if len(normalized_summary) > STORY_ENTITY_SUMMARY_MAX_CHARS:
            raise StoryStateError(
                f"entity summary must be at most {STORY_ENTITY_SUMMARY_MAX_CHARS} characters"
            )
        if status not in ENTITY_STATUSES:
            raise StoryStateError(f"unsupported entity status: {status}")
        normalized_metadata = _validate_entity_metadata(metadata)
        normalized_aliases = [str(alias).strip() for alias in (aliases or []) if str(alias).strip()]
        entity_id = store._new_id("ent")
        now = _now()
        try:
            with store._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO entities
                    (id, project_id, kind, name, summary, aliases_json, status,
                     metadata_json, revision_id, source_stamp, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entity_id,
                        store.project_id,
                        kind,
                        name,
                        normalized_summary,
                        json.dumps(normalized_aliases, ensure_ascii=False),
                        status,
                        json.dumps(normalized_metadata, ensure_ascii=False),
                        store._new_id("rev"),
                        source_stamp,
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM entities WHERE id = ?", (entity_id,)
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise StoryStateError(f"entity already exists: {kind}/{name}") from exc
        return store._entity(row)


def get_entity(store: Any, entity_id: str) -> dict[str, Any] | None:
        with store._connect() as connection:
            row = connection.execute(
                "SELECT * FROM entities WHERE id = ? AND project_id = ?",
                (entity_id, store.project_id),
            ).fetchone()
        return store._entity(row) if row else None


def list_entities(store: Any, *, kind: str | None=None, query: str | None=None, status: str | None=None, limit: int | None=None, offset: int=0) -> list[dict[str, Any]]:
        """按 `lower(name), id` 取人物。

        `offset` 是给"先判范围再截断"那条链用的（`agent_tools._scope_window`）：视角档里被挡下的行
        不占名额，所以要能继续往下走，而不是只把前 N 条拿去过闸。排序键稳定，翻页不会重也不会漏。
        """
        clauses = ["project_id = ?"]
        params: list[Any] = [store.project_id]
        if kind:
            clauses.append("kind = ?")
            params.append(kind.lower())
        if status:
            if status not in ENTITY_STATUSES:
                raise StoryStateError(f"unsupported entity status: {status}")
            clauses.append("status = ?")
            params.append(status)
        if query and query.strip():
            if len(query) > STORY_QUERY_MAX_CHARS:
                raise StoryStateError(f"query must be at most {STORY_QUERY_MAX_CHARS} characters")
            escaped = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(name LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' OR aliases_json LIKE ? ESCAPE '\\')")
            pattern = f"%{escaped}%"
            params.extend([pattern, pattern, pattern])
        if limit is not None and (not isinstance(limit, int) or not 1 <= limit <= 200):
            raise StoryStateError("limit must be between 1 and 200")
        if not isinstance(offset, int) or offset < 0:
            raise StoryStateError("offset must be a non-negative integer")
        window = ""
        if limit is not None:
            window = f" LIMIT {limit}" + (f" OFFSET {offset}" if offset else "")
        elif offset:
            # SQLite 要 OFFSET 就必须同时给 LIMIT：-1 就是"不限"，只往后挪那一格
            window = f" LIMIT -1 OFFSET {offset}"
        with store._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM entities WHERE {' AND '.join(clauses)} ORDER BY lower(name), id{window}",
                params,
            ).fetchall()
        # P1-2（2026-11-25）：列表只端一行摘要。界面把它渲染成 `truncate`（约 30–40 字可见），
        # 而真实 vault 里最长的一条小传 665 字 —— 剩下 600 多字白传。
        # 筛选在 SQL 里做（`summary LIKE ?`），所以截断返回值不影响搜索。
        return [_truncate_summary(store._entity(row)) for row in rows]


#: 列表行里 `summary` 的上限。列表只显示一行，200 字足够覆盖任何视口。
LIST_SUMMARY_LIMIT = 200


def _truncate_summary(entity: dict[str, Any]) -> dict[str, Any]:
    """把列表行的 `summary` 截成前缀。详情接口不走这里，全文仍在。"""

    summary = entity.get("summary")
    if isinstance(summary, str) and len(summary) > LIST_SUMMARY_LIMIT:
        entity["summary"] = summary[:LIST_SUMMARY_LIMIT]
    return entity


def list_entity_options(store: Any, *, query: str | None=None, kind: str | None=None, status: str | None='active', limit: int=50, offset: int=0) -> list[dict[str, Any]]:
        """Return the stable-ID option shape shared by all association fields."""
        entities = store.list_entities(kind=kind, query=query, status=status, limit=limit, offset=offset)
        needle = (query or "").strip().lower()
        options = []
        for entity in entities:
            if needle and needle in entity["name"].lower():
                matched_by = "label"
            elif needle and any(needle in alias.lower() for alias in entity["aliases"]):
                matched_by = "alias"
            else:
                matched_by = "definition"
            options.append(
                {
                    "id": entity["id"],
                    "project_id": entity["project_id"],
                    "kind": entity["kind"],
                    "label": entity["name"],
                    "aliases": entity["aliases"],
                    "definition": entity["summary"],
                    "status": entity["status"],
                    "matched_by": matched_by,
                }
            )
        return options


def update_entity(store: Any, entity_id: str, *, expected_revision_id: str | None=None, expected_updated_at: str | None=None, **changes: Any) -> dict[str, Any]:
        if "revision_id" in changes:
            raise StoryRevisionError(
                "revision_id_is_server_managed", "revision_id is assigned by the server"
            )
        if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
            raise StoryRevisionError(
                "expected_revision_required", "expected_revision_id is required"
            )
        if not changes:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one change")
        allowed = {"kind", "name", "summary", "aliases", "status", "metadata", "source_stamp"}
        unknown = set(changes) - allowed
        if unknown:
            raise StoryStateError(f"unsupported entity fields: {', '.join(sorted(unknown))}")
        current = store.get_entity(entity_id)
        if current is None:
            raise StoryStateError("entity not found")
        if expected_revision_id != current["revision_id"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: the entity version is stale", status=409
            )
        if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: entity changed before it was saved", status=409
            )
        values: dict[str, Any] = {}
        for field, value in changes.items():
            if field == "kind":
                value = store._required_text(value, field).lower()
                if value not in ENTITY_KINDS:
                    raise StoryStateError(f"unsupported entity kind: {value}")
                values[field] = value
            elif field == "name":
                name = store._required_text(value, field)
                if len(name) > STORY_ENTITY_NAME_MAX_CHARS:
                    raise StoryStateError(f"entity name must be at most {STORY_ENTITY_NAME_MAX_CHARS} characters")
                values[field] = name
            elif field in {"summary", "status"}:
                if field == "status" and value not in ENTITY_STATUSES:
                    raise StoryStateError(f"unsupported entity status: {value}")
                normalized = str(value or "").strip()
                if field == "summary" and len(normalized) > STORY_ENTITY_SUMMARY_MAX_CHARS:
                    raise StoryStateError(
                        f"entity summary must be at most {STORY_ENTITY_SUMMARY_MAX_CHARS} characters"
                    )
                values[field] = normalized
            elif field == "aliases":
                values["aliases_json"] = json.dumps(
                    [str(alias).strip() for alias in (value or []) if str(alias).strip()],
                    ensure_ascii=False,
                )
            elif field == "metadata":
                values["metadata_json"] = json.dumps(
                    _validate_entity_metadata(value), ensure_ascii=False
                )
            elif field == "source_stamp":
                values["source_stamp"] = value
        if "kind" in values and values["kind"] != current["kind"]:
            # AM10：有作者类型绑定的条目，它的 kind 由类型（base_kind）拥有 —— 直接改 kind
            # 就是绕过类型目录换能力（也就是绕过“类型建好之后 base_kind 不可改”）。
            with store._connect() as connection:
                bound = connection.execute(
                    "SELECT 1 FROM story_material_bindings WHERE project_id = ? AND entity_id = ?",
                    (store.project_id, current["id"]),
                ).fetchone()
            if bound is not None:
                raise StoryStateError(
                    "material entry kind is owned by its material type; change the type instead"
                )
        if not values:
            raise StoryRevisionError("empty_patch", "PATCH must contain at least one supported change")
        values["revision_id"] = store._new_id("rev")
        values["updated_at"] = _now()
        assignments = ", ".join(f"{key} = ?" for key in values)
        try:
            with store._connect() as connection:
                cursor = connection.execute(
                    f"UPDATE entities SET {assignments} WHERE id = ? AND project_id = ?"
                    " AND revision_id = ? AND (? IS NULL OR updated_at = ?)",
                    (*values.values(), entity_id, store.project_id, expected_revision_id, expected_updated_at, expected_updated_at),
                )
                if cursor.rowcount != 1:
                    raise StoryRevisionError(
                        "revision_conflict", "revision conflict: entity changed before it was saved", status=409
                    )
        except sqlite3.IntegrityError as exc:
            raise StoryStateError("entity update would create a duplicate") from exc
        return store.get_entity(entity_id)  # type: ignore[return-value]


def assert_entity_delete_allowed(
    store: Any,
    entity_id: str,
    *,
    expected_revision_id: str | None = None,
    expected_updated_at: str | None = None,
) -> dict[str, Any]:
    """Validate revision and world-rule constraints before external side effects."""
    if not isinstance(expected_revision_id, str) or not expected_revision_id.strip():
        raise StoryRevisionError(
            "expected_revision_required", "expected_revision_id is required"
        )
    current = store.get_entity(entity_id)
    if current is None:
        raise StoryStateError("entity not found")
    if expected_revision_id != current["revision_id"]:
        raise StoryRevisionError(
            "revision_conflict", "revision conflict: the entity version is stale", status=409
        )
    if expected_updated_at is not None and expected_updated_at != current["updated_at"]:
        raise StoryRevisionError(
            "revision_conflict", "revision conflict: the entity row is stale", status=409
        )
    with store._connect() as connection:
        story_world_rule_ownership.assert_entity_delete_allowed(connection, store, current)
    return current


def delete_entity(
    store: Any,
    entity_id: str,
    *,
    expected_revision_id: str | None = None,
    expected_updated_at: str | None = None,
) -> dict[str, Any]:
    """Delete one entity after a required opaque revision compare-and-swap."""
    current = assert_entity_delete_allowed(
        store,
        entity_id,
        expected_revision_id=expected_revision_id,
        expected_updated_at=expected_updated_at,
    )
    with store.transaction(immediate=True) as connection:
        story_world_rule_ownership.assert_entity_delete_allowed(connection, store, current)
        # AM17：被别人当关联目标的资料不能静默删掉 —— 先把受影响的属性列出来，
        # 作者显式解除（把那些值清空）之后再删。
        from .story_material_field_repository import references_to

        inbound = references_to(connection, store, entity_id)
        if inbound:
            labels = "、".join(sorted({str(row["field_label"]) for row in inbound}))
            raise StoryStateError(
                f"reference_in_use: {len(inbound)} extension attribute(s) still point at this "
                f"entry ({labels}); clear them before deleting"
            )
        story_entity_reference_repository.delete_record_references(
            connection, store, "entity", entity_id
        )
        cursor = connection.execute(
            """
            DELETE FROM entities
            WHERE id = ? AND project_id = ?
              AND revision_id = ?
              AND (? IS NULL OR updated_at = ?)
            """,
            (entity_id, store.project_id, expected_revision_id, expected_updated_at, expected_updated_at),
        )
        if cursor.rowcount != 1:
            raise StoryRevisionError(
                "revision_conflict", "revision conflict: entity changed before it was deleted", status=409
            )
        story_world_rule_ownership.entity_deleted(connection, store, current)
    return current
