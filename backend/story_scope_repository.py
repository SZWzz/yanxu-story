"""Story-state scope write-side repository (step 6b).

The store owns the connection/transaction; these functions receive it as
``store`` (duck-typed) and perform the domain reads/writes. ``story_state.py``
keeps same-signature facades, so no caller changes.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .story_material_scope import (
    BINDINGS_TABLE,
    is_model_excluded_entity,
    material_model_decision,
)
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


def record_type_of(store: Any, record_id: Any) -> str | None:
    """这个 id 在**本项目**里属于哪一类记录；读不到或属于别的项目都回 `None`。

    `record_scope` 要一个带类型的引用，而模型/作者递进来的资料引用常常只有一个 id。
    归一成「类型 + id」这件事只有这一处：猜类型等于让调用方决定按哪张表判范围。
    """

    clean_id = str(record_id or "").strip()
    if not clean_id:
        return None
    with store._connect() as connection:
        for record_type, table in SCOPE_RECORD_TYPES.items():
            row = connection.execute(
                f"SELECT project_id FROM {table} WHERE id = ?", (clean_id,)  # noqa: S608 - 表名来自白名单
            ).fetchone()
            if row is None:
                continue
            return record_type if str(row["project_id"]) == str(store.project_id) else None
    return None


def record_scope(store: Any, *, record_type: str, record_id: str, viewer_entity_id: str | None=None, at_position_id: str | None=None, reader_position_id: str | None=None) -> dict[str, Any]:
        """**唯一**的范围判定：这条材料在这个视角、这两个位置上能不能进模型输入。

        两条轴分开传：`at_position_id` 是故事发生/写到哪一幕（管认知区间），
        `reader_position_id` 是读者读到哪（管披露进度）。§4.3 的三条硬规则都在这里：
        缺认知标注 **不等于** 人物已知；证据过期不当最新事实；
        排除项只带类型与理由，**不带秘密正文**。

        作者范围也必须调用这道判定：它忽略人物认知投影，但 `private`、未知可见性
        与仅作者可读资料仍不能进入模型。关闭 POV 投影不能跳过模型资格检查。
        """
        clean_viewer = str(viewer_entity_id or "").strip() or None
        clean_at = str(at_position_id or "").strip() or None
        clean_reader = str(reader_position_id or "").strip() or None
        with store._connect() as connection:
            resolved_type, resolved_id = store._resolve_scope_reference(connection, record_type, record_id)
            # AM09：新普通资料/自定义资料默认仅作者查阅。判定只有这一处，工具、历史、
            # 上下文打包与检索资格都从这里拿结论。
            material = material_model_decision(store, resolved_type, resolved_id)
            if material is not None:
                reason = str(material["reason"])
                return {
                    "record_type": resolved_type,
                    "record_id": resolved_id,
                    "viewer_entity_id": clean_viewer,
                    "purpose": "author_view" if clean_viewer is None else "pov_generation",
                    "at_position_id": clean_at,
                    "reader_position_id": clean_reader,
                    "occurred_at_position_id": None,
                    "disclosed_at_position_id": None,
                    "evidence_state": "fresh",
                    "degraded": False,
                    "visibility": "",
                    "pov_grant_count": 0,
                    "asset_count": 0,
                    "coverage_gap": False,
                    # 只报固定理由：不带名字/正文，也不报“藏了多少条”。
                    "allowed": False,
                    "epistemic": "unknown",
                    "viewer_beliefs": [],
                    "reason": reason,
                    "reasons": [reason],
                }
            own_cognitions = [
                store._cognition_row(row)
                for row in store._cognition_rows(
                    connection,
                    knower_entity_id=clean_viewer,
                    record_type=resolved_type,
                    record_id=resolved_id,
                )
            ]
            every_cognition = (
                own_cognitions
                if clean_viewer
                else [
                    store._cognition_row(row)
                    for row in store._cognition_rows(
                        connection, record_type=resolved_type, record_id=resolved_id
                    )
                ]
            )
            disclosures = [
                store._disclosure_row(row)
                for row in connection.execute(
                    "SELECT * FROM story_disclosures WHERE project_id = ? AND record_type = ? AND record_id = ?"
                    " ORDER BY created_at, id",
                    (store.project_id, resolved_type, resolved_id),
                ).fetchall()
            ]
            if clean_viewer and connection.execute(
                "SELECT 1 FROM entities WHERE id = ? AND project_id = ?", (clean_viewer, store.project_id)
            ).fetchone() is None:
                raise StoryStateError(f"viewer entity reference is not in this project: {clean_viewer}")
            evidence_state = store._evidence_state(
                connection,
                [
                    store._record_evidence(connection, SCOPE_RECORD_TYPES[resolved_type], resolved_id),
                    *(cognition["evidence"] for cognition in every_cognition),
                    *(disclosure["evidence"] for disclosure in disclosures),
                ],
            )
            own_position = store._record_position(connection, resolved_type, resolved_id)
            # DEC-007 的第三道门：`visibility` 与它那份显式名单，跟两轴一起在这里问（判定只此一处）
            visibility = store._record_visibility(connection, resolved_type, resolved_id)
            pov_grants = (
                store._visibility_grant_entities(connection, resolved_type, resolved_id)
                if visibility == "pov-limited"
                else []
            )
            # V08：形象图与名单同一纪律 —— 报数不报路径，图片永进 prompt。
            asset_total = connection.execute(
                "SELECT COUNT(*) AS total FROM story_assets WHERE project_id = ? AND record_type = ?"
                " AND record_id = ?",
                (store.project_id, resolved_type, resolved_id),
            ).fetchone()
            ordinals = store._ordinals(
                connection,
                [
                    clean_at,
                    clean_reader,
                    own_position,
                    *(cognition["from_position_id"] for cognition in own_cognitions),
                    *(cognition["until_position_id"] for cognition in own_cognitions),
                    *(disclosure["position_id"] for disclosure in disclosures),
                ],
            )
        at_rank = ordinals.get(clean_at) if clean_at else None
        reader_rank = ordinals.get(clean_reader) if clean_reader else None
        disclosed_at = next(
            (disclosure["position_id"] for disclosure in disclosures if disclosure["position_id"]), None
        )
        answer: dict[str, Any] = {
            "record_type": resolved_type,
            "record_id": resolved_id,
            "viewer_entity_id": clean_viewer,
            "purpose": "author_view" if clean_viewer is None else "pov_generation",
            "at_position_id": clean_at,
            "reader_position_id": clean_reader,
            "occurred_at_position_id": own_position,
            "disclosed_at_position_id": disclosed_at,
            "evidence_state": evidence_state,
            "degraded": evidence_state in {"stale", "unverifiable"},
            # 这道门自己报得出来：哪一档可见性、名单上有几个人（0 就是"作者还没点名"）
            "visibility": visibility or "",
            "pov_grant_count": len(pov_grants),
            # 形象图只报张数；路径不在这一答复里，也就无从进模型输入。
            "asset_count": int(asset_total["total"]) if asset_total is not None else 0,
            "coverage_gap": False,
            "reason": "",
            "reasons": [],
        }

        # `private` 与未知值这一档连作者档也不给进模型（DEC-007 明写"含作者档模型"）；
        # `pov-limited` 在无视角那一支按"名单管的是视角"放行，并把这件事登记成待裁（OPEN-032），
        # 不自己发明第三种读法。
        visibility_block = store._visibility_gate_reason(visibility)
        if clean_viewer is None:
            beliefs: list[str] = []
            for cognition in every_cognition:
                label = COGNITION_STANCE_EPISTEMICS[cognition["stance"]]
                if label not in beliefs:
                    beliefs.append(label)
            if own_position is None:
                answer["occurred_at_position_id"] = next(
                    (
                        cognition["from_position_id"]
                        for cognition in every_cognition
                        if cognition["from_position_id"]
                    ),
                    None,
                )
            author_reasons = list(visibility_block)
            answer.update(
                {
                    # 作者档只被 `visibility` 这道门挡；证据过期在那一支只是说出来，不撤读（既有语义，
                    # 由 `tests/test_story_cognition_scope.py` 钉着："作者视图仍然看得见这条正典"）
                    "allowed": not author_reasons,
                    "epistemic": "canon",
                    "viewer_beliefs": beliefs,
                    "reasons": author_reasons
                    + ([f"evidence is {evidence_state}"] if answer["degraded"] else []),
                }
            )
            answer["reason"] = "; ".join(answer["reasons"])
            return answer

        reasons: list[str] = list(visibility_block)
        reasons.extend(store._pov_grant_reasons(visibility, pov_grants, clean_viewer))
        # 门关着的时候不再问两轴：交集里已经有一项为假，再报一次"缺认知标注"会把作者点过的
        # 限制混进缺标注那个计数里（那格是 K04 的账，`coverage_gap`）。
        gate_blocked = bool(reasons)
        # 读者披露轴：只有作者显式管过这件事才设闸
        if not gate_blocked and disclosures:
            told = [
                rank
                for rank in (
                    ordinals.get(str(disclosure["position_id"] or "")) for disclosure in disclosures
                )
                if rank is not None
            ]
            if reader_rank is None:
                reasons.append("reader disclosure position is unknown")
            elif not any(rank <= reader_rank for rank in told):
                reasons.append("not disclosed to the reader at this position")
        # 认知轴（只作用于断言，见 `COGNITION_BEARING_RECORD_TYPES`）
        epistemic = "unknown"
        believed_content = ""
        active: list[dict[str, Any]] = []
        undeterminable = False
        if gate_blocked:
            # 门已经关上：认知状态无从谈起，也不谎称"载体默认可给"
            pass
        elif resolved_type in COGNITION_BEARING_RECORD_TYPES:
            for cognition in own_cognitions:
                verdict = store._cognition_is_active(cognition, at_rank, ordinals)
                if verdict is None:
                    undeterminable = True
                elif verdict:
                    active.append(cognition)
            if not own_cognitions:
                reasons.append("no cognition recorded for this viewer")
                answer["coverage_gap"] = True
            elif active:
                head = active[0]
                epistemic = COGNITION_STANCE_EPISTEMICS[head["stance"]]
                believed_content = head["content"]
                if head["stance"] == "unaware":
                    reasons.append("the author recorded this viewer as unaware")
            elif undeterminable:
                reasons.append("cognition interval cannot be resolved at this position")
            else:
                reasons.append("no active cognition at this position")
        else:
            # 载体（人物/章节）：作者没写、也不该写"某人知道自己存在"这类认知行
            epistemic = "canon"
        if evidence_state == "stale" and not gate_blocked:
            reasons.append("evidence is stale")
        if own_position is None and active:
            answer["occurred_at_position_id"] = active[0]["from_position_id"]

        answer.update(
            {
                "allowed": not reasons,
                "epistemic": epistemic,
                "believed_content": believed_content,
                "reasons": reasons,
            }
        )
        answer["reason"] = "; ".join(reasons)
        return answer


def author_visible_records(store: Any, records: Iterable[tuple[str, str]]) -> dict[tuple[str, str], bool]:
    """Batch the author-view allowed bit used by bounded impact frontiers.

    Author visibility has only the material-model and record-visibility gates. This
    applies those same gates in batches; POV reads continue through ``record_scope``.
    """

    requested = {
        (str(record_type or "").strip().lower(), str(record_id or "").strip())
        for record_type, record_id in records
        if str(record_id or "").strip()
    }
    visible = {
        key: True
        for key in requested
        if key[0] not in SCOPE_RECORD_TYPES and key[0] != "field_history"
    }
    if not requested:
        return visible

    grouped: dict[str, set[str]] = {}
    for record_type, record_id in requested:
        if record_type in SCOPE_RECORD_TYPES or record_type == "field_history":
            grouped.setdefault(record_type, set()).add(record_id)

    field_history_owners: dict[str, str] = {}
    entity_ids = set(grouped.get("entity", set()))
    with store._connect() as connection:
        history_ids = grouped.get("field_history", set())
        if history_ids:
            placeholders = ", ".join("?" for _ in history_ids)
            rows = connection.execute(
                "SELECT id, entity_id FROM story_state_changes "
                f"WHERE project_id = ? AND id IN ({placeholders})",
                (store.project_id, *sorted(history_ids)),
            ).fetchall()
            field_history_owners = {
                str(row["id"]): str(row["entity_id"] or "") for row in rows
            }
            entity_ids.update(owner for owner in field_history_owners.values() if owner)

        entity_allowed: dict[str, bool] = {}
        if entity_ids:
            placeholders = ", ".join("?" for _ in entity_ids)
            bindings_exist = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (BINDINGS_TABLE,),
            ).fetchone() is not None
            if bindings_exist:
                entity_rows = connection.execute(
                    "SELECT e.id, e.kind, b.entity_id AS bound_id FROM entities e "
                    f"LEFT JOIN {BINDINGS_TABLE} b ON b.project_id = e.project_id AND b.entity_id = e.id "
                    f"WHERE e.project_id = ? AND e.id IN ({placeholders})",
                    (store.project_id, *sorted(entity_ids)),
                ).fetchall()
            else:
                entity_rows = connection.execute(
                    "SELECT id, kind, NULL AS bound_id FROM entities "
                    f"WHERE project_id = ? AND id IN ({placeholders})",
                    (store.project_id, *sorted(entity_ids)),
                ).fetchall()
            entity_allowed = {
                str(row["id"]): not is_model_excluded_entity(
                    row["kind"], has_binding=row["bound_id"] is not None
                )
                for row in entity_rows
            }

        for record_type, record_ids in grouped.items():
            if record_type in {"entity", "field_history"}:
                continue
            table = SCOPE_RECORD_TYPES[record_type]
            visibility_table = VISIBILITY_CARRIER_TABLES.get(record_type)
            select_columns = "id, visibility" if visibility_table else "id"
            source_table = visibility_table or table
            placeholders = ", ".join("?" for _ in record_ids)
            rows = connection.execute(
                f"SELECT {select_columns} FROM {source_table} "
                f"WHERE project_id = ? AND id IN ({placeholders})",
                (store.project_id, *sorted(record_ids)),
            ).fetchall()
            for row in rows:
                key = (record_type, str(row["id"]))
                visibility = str(row["visibility"] or "") if visibility_table else None
                visible[key] = not store._visibility_gate_reason(visibility)

    for entity_id in grouped.get("entity", set()):
        visible[("entity", entity_id)] = entity_allowed.get(entity_id, False)
    for history_id in grouped.get("field_history", set()):
        owner_id = field_history_owners.get(history_id, "")
        visible[("field_history", history_id)] = bool(owner_id) and entity_allowed.get(owner_id, False)
    for record_type, record_ids in grouped.items():
        for record_id in record_ids:
            visible.setdefault((record_type, record_id), False)
    return visible


def filter_records_for_scope(store: Any, records: Iterable[tuple[str, str]], *, viewer_entity_id: str | None=None, at_position_id: str | None=None, reader_position_id: str | None=None) -> dict[str, Any]:
        """按统一范围判定把候选切成两堆。

        排除那一堆**只带类型、id 与理由**，不带正文 —— §4.3 要的是"不要揭露"的约束
        尽量不把秘密本身塞进上下文，连"顺带回声"都不该有。

        悬空引用按"判不动"处理，不让整趟失败：记录被写进笔记正文时留下
        `<!-- storyide:fact:<id> -->` 标记，记录被删除时只清了库里的行，正文里的标记
        留着。打包层把这些标记当"嵌着的记录"送来判定，判定对不存在的记录抛错 ——
        2026-12-08 实测：真实 vault 的 `build_context(scope="author")` 因此直接失败，
        而 agent 的默认 scope 就是 `author`，整条写作路径是断的。

        写入时拒绝悬空引用（`record_cognition` / `record_disclosure` 仍然抛错）不变；
        这里管的是**读路径遇到历史数据**：判不动就排除并记覆盖缺口，不静默放行。
        """
        allowed: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        gaps = 0
        for record_type, record_id in records:
            try:
                scope = store.record_scope(
                    record_type=record_type,
                    record_id=record_id,
                    viewer_entity_id=viewer_entity_id,
                    at_position_id=at_position_id,
                    reader_position_id=reader_position_id,
                )
            except StoryStateError as exc:
                # 只有"所指不存在"走这条路；其它 StoryStateError（类型不支持、
                # 跨项目）仍然是调用方的错，照旧抛。
                if "missing record" not in str(exc):
                    raise
                gaps += 1
                excluded.append(
                    {
                        "record_type": str(record_type),
                        "record_id": str(record_id),
                        "epistemic": "unknown",
                        "reason": "record no longer exists; the embedded marker is stale",
                        "evidence_state": "unverifiable",
                        "coverage_gap": True,
                    }
                )
                continue
            if scope["allowed"]:
                allowed.append(scope)
            else:
                gaps += 1 if scope["coverage_gap"] else 0
                excluded.append(
                    {
                        key: scope[key]
                        for key in (
                            "record_type",
                            "record_id",
                            "epistemic",
                            "reason",
                            "evidence_state",
                            "coverage_gap",
                        )
                    }
                )
        return {"allowed": allowed, "excluded": excluded, "coverage_gaps": gaps}
