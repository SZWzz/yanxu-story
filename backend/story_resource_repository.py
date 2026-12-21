"""Character dynamic resource ledger & chapter-scoped projection.

Stores canonical entity resources (weapons, injuries, consumables, assets,
statuses) as append-only chapter/position deltas committed by explicit author
action or confirmed ``story_changeset`` proposals.
"""

from __future__ import annotations

import json
import re
from typing import Any, Mapping

from .story_state_base import StoryStateError, _json_value, _now

RESOURCE_CATEGORIES = ("weapon", "injury", "consumable", "asset", "status", "item")
RESOURCE_DELTA_TYPES = ("set", "adjust", "state_change")
RESOURCE_STATUS_BADGES = ("holding", "limited", "depleted", "active", "recovered")

RESOURCE_CATEGORY_LABELS = {
    "weapon": "随身武器",
    "injury": "生理状态",
    "consumable": "消耗品 / 凭据",
    "asset": "携带资产",
    "status": "状态",
    "item": "随身物品",
}

RESOURCE_STATUS_LABELS = {
    "holding": "持有中",
    "limited": "受限中",
    "depleted": "已耗尽",
    "active": "有效",
    "recovered": "已痊愈",
}

_ACTIVE_USE_VERBS = (
    "掏出",
    "拿出",
    "取出",
    "递给",
    "递出",
    "出示",
    "亮出",
    "挥出",
    "拔出",
    "举起",
    "用出",
    "使用",
    "动用",
    "握紧",
    "祭出",
)

_ABSENCE_GUARDS = (
    "已交",
    "耗尽",
    "用尽",
    "早已失去",
    "没有",
    "不见",
    "空了",
    "丢失",
    "碎了",
)


def _chapter_order_map(store: Any) -> tuple[dict[str, int], dict[str, str]]:
    sequence = store.chapter_sequence()
    order_by_id: dict[str, int] = {}
    title_by_id: dict[str, str] = {}
    for idx, ch in enumerate(sequence, start=1):
        cid = str(ch["id"])
        order_by_id[cid] = idx
        title_by_id[cid] = str(ch.get("title") or cid)
    return order_by_id, title_by_id


def record_resource_delta(
    store: Any,
    *,
    entity_id: str,
    name: str,
    category: str = "item",
    unit: str = "",
    chapter_id: str | None = None,
    position_id: str | None = None,
    delta_type: str = "set",
    value_after: str = "",
    quantity_after: int | None = None,
    quantity_delta: int | None = None,
    status_badge: str | None = None,
    evidence_paragraph: int | None = None,
    note: str = "",
    commit_id: str | None = None,
) -> dict[str, Any]:
    """Record an immutable chapter-scoped delta on a character resource."""

    clean_entity_id = store._required_text(entity_id, "entity_id")
    store._validate_entity_reference(clean_entity_id, "entity_id")
    clean_name = store._required_text(name, "name")[:160]
    clean_category = str(category or "item").strip().lower()
    if clean_category not in RESOURCE_CATEGORIES:
        raise StoryStateError(f"unsupported resource category: {clean_category}")
    clean_delta_type = str(delta_type or "set").strip().lower()
    if clean_delta_type not in RESOURCE_DELTA_TYPES:
        raise StoryStateError(f"unsupported resource delta_type: {clean_delta_type}")
    clean_chapter_id = str(chapter_id or "").strip() or None
    if clean_chapter_id:
        store._validate_chapter_ids([clean_chapter_id])
    clean_position_id = str(position_id or "").strip() or None
    clean_unit = str(unit or "").strip()[:32]
    if quantity_after is not None and (isinstance(quantity_after, bool) or not isinstance(quantity_after, int)):
        raise StoryStateError("quantity_after must be an integer")
    if quantity_delta is not None and (isinstance(quantity_delta, bool) or not isinstance(quantity_delta, int)):
        raise StoryStateError("quantity_delta must be an integer")
    if evidence_paragraph is not None and (
        isinstance(evidence_paragraph, bool) or not isinstance(evidence_paragraph, int) or evidence_paragraph < 1
    ):
        raise StoryStateError("evidence_paragraph must be a positive integer")

    now = _now()
    with store._connect() as connection:
        existing = connection.execute(
            "SELECT * FROM story_entity_resources WHERE project_id = ? AND entity_id = ? AND name = ?",
            (store.project_id, clean_entity_id, clean_name),
        ).fetchone()
        if existing is None:
            resource_id = store._new_id("res")
            connection.execute(
                """
                INSERT INTO story_entity_resources
                (id, project_id, entity_id, name, category, unit, initial_value, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resource_id,
                    store.project_id,
                    clean_entity_id,
                    clean_name,
                    clean_category,
                    clean_unit,
                    str(value_after or "").strip(),
                    now,
                    now,
                ),
            )
            prev_quantity: int | None = None
        else:
            resource_id = str(existing["id"])
            last_row = connection.execute(
                """
                SELECT quantity_after FROM story_resource_deltas
                WHERE project_id = ? AND resource_id = ?
                ORDER BY created_at DESC, id DESC LIMIT 1
                """,
                (store.project_id, resource_id),
            ).fetchone()
            prev_quantity = int(last_row["quantity_after"]) if last_row and last_row["quantity_after"] is not None else None
            if clean_category != existing["category"] or (clean_unit and clean_unit != existing["unit"]):
                connection.execute(
                    "UPDATE story_entity_resources SET category = ?, unit = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                    (clean_category, clean_unit or str(existing["unit"] or ""), now, resource_id, store.project_id),
                )

        resolved_quantity = quantity_after
        if resolved_quantity is None and quantity_delta is not None:
            resolved_quantity = max(0, (prev_quantity or 0) + quantity_delta)

        if status_badge is not None and str(status_badge).strip():
            resolved_badge = str(status_badge).strip().lower()
        elif resolved_quantity is not None and resolved_quantity <= 0:
            resolved_badge = "depleted"
        elif clean_category == "injury":
            resolved_badge = "limited"
        else:
            resolved_badge = "holding"
        if resolved_badge not in RESOURCE_STATUS_BADGES:
            raise StoryStateError(f"unsupported resource status_badge: {resolved_badge}")

        resolved_value = str(value_after or "").strip()
        if not resolved_value and resolved_quantity is not None:
            resolved_value = f"{resolved_quantity}{(' ' + clean_unit) if clean_unit else ''}"

        delta_id = store._new_id("resd")
        connection.execute(
            """
            INSERT INTO story_resource_deltas
            (id, project_id, resource_id, entity_id, chapter_id, position_id, delta_type,
             value_after, quantity_after, status_badge, evidence_paragraph, note, commit_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                delta_id,
                store.project_id,
                resource_id,
                clean_entity_id,
                clean_chapter_id,
                clean_position_id,
                clean_delta_type,
                resolved_value,
                resolved_quantity,
                resolved_badge,
                evidence_paragraph,
                str(note or "").strip(),
                commit_id,
                now,
            ),
        )
        delta_row = connection.execute(
            "SELECT * FROM story_resource_deltas WHERE id = ? AND project_id = ?",
            (delta_id, store.project_id),
        ).fetchone()
    return {
        "resource_id": resource_id,
        "name": clean_name,
        "category": clean_category,
        "unit": clean_unit,
        **(dict(delta_row) if delta_row else {"id": delta_id}),
    }


def _pending_resource_proposals(store: Any, entity_id: str) -> list[dict[str, Any]]:
    proposals = store.list_proposals(status="pending")
    matched: list[dict[str, Any]] = []
    for prop in proposals:
        if str(prop.get("kind") or "") != "story_changeset":
            continue
        payload = prop.get("payload") if isinstance(prop.get("payload"), Mapping) else {}
        actions = payload.get("actions") if isinstance(payload.get("actions"), list) else []
        res_actions = [
            act for act in actions
            if isinstance(act, Mapping)
            and act.get("type") == "record_resource_delta"
            and act.get("entity_id") == entity_id
        ]
        if not res_actions:
            continue
        matched.append(
            {
                "proposal_id": prop["id"],
                "created_at": prop.get("created_at", ""),
                "actions": [
                    {
                        "name": str(act.get("name") or ""),
                        "category": str(act.get("category") or "item"),
                        "value_after": str(act.get("value_after") or ""),
                        "status_badge": str(act.get("status_badge") or "holding"),
                        "evidence_paragraph": act.get("evidence_paragraph"),
                        "note": str(act.get("note") or ""),
                        "chapter_id": act.get("chapter_id"),
                    }
                    for act in res_actions
                ],
            }
        )
    return matched


def project_entity_resources(
    store: Any,
    *,
    entity_id: str,
    up_to_chapter_id: str | None = None,
) -> dict[str, Any]:
    """Deterministically project an entity's resource ledger up to a given chapter."""

    clean_entity_id = store._required_text(entity_id, "entity_id")
    if store.get_entity(clean_entity_id) is None:
        raise StoryStateError("entity not found")

    order_by_id, title_by_id = _chapter_order_map(store)
    cutoff_order: int | None = None
    if up_to_chapter_id:
        if store.get_chapter(up_to_chapter_id) is None:
            raise StoryStateError("chapter not found")
        cutoff_order = order_by_id.get(up_to_chapter_id)

    with store._connect() as connection:
        resources = connection.execute(
            "SELECT * FROM story_entity_resources WHERE project_id = ? AND entity_id = ? ORDER BY created_at, id",
            (store.project_id, clean_entity_id),
        ).fetchall()
        deltas = connection.execute(
            "SELECT * FROM story_resource_deltas WHERE project_id = ? AND entity_id = ? ORDER BY created_at, id",
            (store.project_id, clean_entity_id),
        ).fetchall()

    deltas_by_res: dict[str, list[dict[str, Any]]] = {}
    for row in deltas:
        item = dict(row)
        cid = str(item.get("chapter_id") or "")
        ch_order = order_by_id.get(cid, 0) if cid else 0
        if cutoff_order is not None and ch_order > cutoff_order:
            continue
        item["_order"] = ch_order
        deltas_by_res.setdefault(str(item["resource_id"]), []).append(item)

    projected: list[dict[str, Any]] = []
    for res_row in resources:
        res = dict(res_row)
        res_id = str(res["id"])
        history = deltas_by_res.get(res_id, [])
        if not history:
            continue
        history.sort(key=lambda d: (d["_order"], str(d["created_at"]), str(d["id"])))
        latest = history[-1]
        latest_cid = str(latest.get("chapter_id") or "") or None
        status_badge = str(latest.get("status_badge") or "holding")
        projected.append(
            {
                "resource_id": res_id,
                "name": str(res["name"]),
                "category": str(res["category"]),
                "category_label": RESOURCE_CATEGORY_LABELS.get(str(res["category"]), str(res["category"])),
                "unit": str(res.get("unit") or ""),
                "value_after": str(latest.get("value_after") or ""),
                "quantity_after": latest.get("quantity_after"),
                "status_badge": status_badge,
                "status_label": RESOURCE_STATUS_LABELS.get(status_badge, status_badge),
                "latest_chapter_id": latest_cid,
                "latest_chapter_title": title_by_id.get(latest_cid, "") if latest_cid else "",
                "latest_evidence_paragraph": latest.get("evidence_paragraph"),
                "latest_note": str(latest.get("note") or ""),
                "history": [
                    {
                        "id": str(d["id"]),
                        "chapter_id": d.get("chapter_id"),
                        "chapter_title": title_by_id.get(str(d.get("chapter_id") or ""), ""),
                        "delta_type": d.get("delta_type"),
                        "value_after": d.get("value_after"),
                        "quantity_after": d.get("quantity_after"),
                        "status_badge": d.get("status_badge"),
                        "evidence_paragraph": d.get("evidence_paragraph"),
                        "note": d.get("note"),
                        "created_at": d.get("created_at"),
                    }
                    for d in history
                ],
            }
        )

    return {
        "project_id": store.project_id,
        "entity_id": clean_entity_id,
        "up_to_chapter_id": up_to_chapter_id,
        "cutoff_chapter_order": cutoff_order,
        "items": projected,
        "pending_proposals": _pending_resource_proposals(store, clean_entity_id),
    }


def previous_chapter_id_for(store: Any, chapter_id: str) -> str | None:
    sequence = store.chapter_sequence()
    for idx, ch in enumerate(sequence):
        if str(ch["id"]) == chapter_id:
            return str(sequence[idx - 1]["id"]) if idx > 0 else None
    return None


def scan_depleted_resource_usage(
    store: Any,
    *,
    chapter_id: str,
    body: str,
) -> list[dict[str, Any]]:
    """Detect prose usage of resources depleted prior to this chapter."""

    chapter = store.get_chapter(chapter_id)
    if chapter is None or not str(body or "").strip():
        return []
    prev_chapter_id = previous_chapter_id_for(store, chapter_id)
    if prev_chapter_id is None:
        return []

    entity_ids: list[str] = []
    if chapter.get("pov_entity_id"):
        entity_ids.append(str(chapter["pov_entity_id"]))
    for pid in chapter.get("participant_entity_ids") or ():
        if str(pid) and str(pid) not in entity_ids:
            entity_ids.append(str(pid))
    if not entity_ids:
        return []

    paragraphs = str(body).splitlines()
    findings: list[dict[str, Any]] = []
    for entity_id in entity_ids:
        entity = store.get_entity(entity_id)
        entity_name = str(entity.get("name") or entity_id) if entity else entity_id
        ledger = project_entity_resources(store, entity_id=entity_id, up_to_chapter_id=prev_chapter_id)
        for item in ledger["items"]:
            qty = item.get("quantity_after")
            is_depleted = item.get("status_badge") == "depleted" or (qty is not None and qty <= 0)
            if not is_depleted:
                continue
            item_name = str(item["name"]).strip()
            if len(item_name) < 2:
                continue
            for p_idx, paragraph in enumerate(paragraphs, start=1):
                stripped = paragraph.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if item_name not in stripped:
                    continue
                if any(guard in stripped for guard in _ABSENCE_GUARDS):
                    continue
                has_active_use = any(verb in stripped for verb in _ACTIVE_USE_VERBS)
                findings.append(
                    {
                        "rule_id": "resource.depleted_item_used",
                        "severity": "error" if has_active_use else "warning",
                        "message": (
                            f"【资源冲突 / 防吃书】{entity_name} 的「{item_name}」在 {item.get('latest_chapter_title') or '此前章节'}"
                            f" 已记为{item['status_label']}（{item.get('value_after') or '0'}），但第 {p_idx} 段再次使用/提及"
                        ),
                        "source": {
                            "paragraph_index": p_idx,
                            "entity_id": entity_id,
                            "resource_id": item["resource_id"],
                            "resource_name": item_name,
                            "latest_chapter_id": item.get("latest_chapter_id"),
                            "excerpt": stripped[:140],
                        },
                    }
                )
                break
    return findings
