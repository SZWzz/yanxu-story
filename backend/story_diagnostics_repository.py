"""Story-state diagnostics write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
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


def record_types_for_ids(store: Any, record_ids: list[str]) -> dict[str, str]:
        """这些 id 里哪些**确实是一条可判记录**、是哪一类。

        给"整行嵌在别人快照里"的形状用的：审计报告的 `context.entities` / `.facts`
        端的是存储层原始行，只有 `id` 没有 `type` —— 通用过滤器原本认不出那是一条事实还是一个人物，
        认不出就等于不判（DEV-20260926-033 实测到未登场人物的名字这样从审计里回来）。
        类型只能在这一处回答：按 id 前缀猜会把实现细节写进判定，前缀一改判据就漂。
        """

        wanted = {str(item or "").strip() for item in record_ids} - {""}
        if not wanted:
            return {}
        found: dict[str, str] = {}
        placeholders = ", ".join("?" for _ in wanted)
        values = tuple(sorted(wanted))
        with store._connect() as connection:
            for record_type, table in SCOPE_RECORD_TYPES.items():
                rows = connection.execute(
                    f"SELECT id FROM {table} WHERE project_id = ? AND id IN ({placeholders})",  # noqa: S608 - 表名来自 SCOPE_RECORD_TYPES 白名单
                    (store.project_id, *values),
                ).fetchall()
                for row in rows:
                    found.setdefault(str(row["id"]), record_type)
        return found


def judgeable_records(store: Any, records: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
        """这些引用里哪些**确实是本项目的一条可判记录**。

        回包与记忆里会出现复合 id、别的项目的 id、已被删掉的引用 —— 那些拿去问
        `#record_scope` 不会得到"挡下"，而是直接抛错：一次读或一次打包不该被一条旧引用炸掉。
        判不动的引用留在原处（它们不带正文），真正要判的那几条仍然一条条过判定。
        """

        out: list[tuple[str, str]] = []
        for record_type, record_id in sorted(set(records)):
            try:
                owner = store.locate_record(record_type, record_id)
            except StoryStateError:
                continue
            if owner == store.project_id:
                out.append((record_type, record_id))
        return out


def locate_record(store: Any, record_type: str, record_id: str) -> str | None:
        """这条记录住在哪个项目里？只回项目 id，不回内容。

        为的是把"跨项目"与"根本不存在"分清楚：两者的处置不同（前者是边界违规要明说，
        后者是引用悬空），含糊成一句"找不到"会让适配层没法判断该报错还是该跳过。
        """
        clean_type = str(record_type or "").strip().lower()
        table = SCOPE_RECORD_TYPES.get(clean_type)
        if table is None:
            raise StoryStateError(
                f"unsupported record type: {record_type} "
                f"(expected one of {', '.join(sorted(SCOPE_RECORD_TYPES))})"
            )
        clean_id = store._required_text(record_id, "record_id")
        with store._connect() as connection:
            row = connection.execute(
                f"SELECT project_id FROM {table} WHERE id = ?",  # noqa: S608 - 表名来自白名单
                (clean_id,),
            ).fetchone()
        return str(row["project_id"]) if row is not None else None


def list_diagnostics(store: Any) -> list[dict[str, Any]]:
        """Run cheap deterministic checks without invoking a model or provider."""
        diagnostics: list[dict[str, Any]] = []
        relationships = store.list_relationships()
        seen_symmetric: set[tuple[str, str, str]] = set()
        for relationship in relationships:
            relation_type = relationship["relation_type"]
            specification = RELATION_TYPES.get(relation_type)
            if specification is None:
                diagnostics.append({"code": "unregistered_relation_type", "severity": "error", "relationship_id": relationship["id"]})
                continue
            if relationship["direction"] != specification["direction"]:
                diagnostics.append({"code": "invalid_relation_direction", "severity": "error", "relationship_id": relationship["id"]})
            try:
                if relationship["valid_from"] and relationship["valid_to"]:
                    if datetime.fromisoformat(relationship["valid_from"]) > datetime.fromisoformat(relationship["valid_to"]):
                        diagnostics.append({"code": "invalid_time_range", "severity": "error", "relationship_id": relationship["id"]})
            except ValueError:
                diagnostics.append({"code": "invalid_time_range", "severity": "error", "relationship_id": relationship["id"]})
            if not relationship["evidence"]:
                diagnostics.append({
                    "code": "insufficient_evidence",
                    "severity": "info",
                    "message": "Relationship has no source evidence yet.",
                    "relationship_id": relationship["id"],
                })
            if specification["direction"] == "symmetric":
                pair = (relation_type, relationship["source_entity_id"], relationship["target_entity_id"])
                reverse = (relation_type, relationship["target_entity_id"], relationship["source_entity_id"])
                if reverse in seen_symmetric:
                    diagnostics.append({
                        "code": "duplicate_symmetric_relationship",
                        "severity": "warning",
                        "relationship_id": relationship["id"],
                    })
                seen_symmetric.add(pair)
        return diagnostics
