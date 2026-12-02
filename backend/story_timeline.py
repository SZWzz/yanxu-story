"""时间线视图（2026-11-24 创作者缺失功能 4）。

`story_positions`（带 `ordinal` + `calendar_label`）与 `story_events`
（带 `position_id` + `occurrence`）数据齐全，但此前没有视图。多线叙事靠它查矛盾。

**只读**：拖拽改 `ordinal` 是写操作，会与既有 CAS 冲突，不在本模块里做。
"""

from __future__ import annotations

from typing import Any


def _ordinal_key(row: dict[str, Any]) -> tuple[float, str]:
    """按 `ordinal` 排；`ordinal` 缺失的排最后（用 `inf`），同序按 id 稳定。"""
    raw = row.get("ordinal")
    try:
        value = float(raw) if raw is not None else float("inf")
    except (TypeError, ValueError):
        value = float("inf")
    return (value, str(row.get("id") or ""))


def build_timeline(store: Any) -> dict[str, Any]:
    """按故事时点组织位置与事件。

    返回：
    - `positions`：按 `ordinal` 排序，每个位置带 `events`（全部）、
      `occurred`（已发生）、`planned`（计划中）；
    - `unplaced_events`：没有 `position_id` 的事件 —— **不能静默丢掉**，
      作者要能看见它还没归位；
    - `total_positions` / `total_events`。
    """
    positions = sorted(store.list_positions(), key=_ordinal_key)
    events = store.list_events()

    by_position: dict[str, list[dict[str, Any]]] = {}
    unplaced: list[dict[str, Any]] = []
    for event in events:
        position_id = str(event.get("position_id") or "")
        if position_id:
            by_position.setdefault(position_id, []).append(event)
        else:
            unplaced.append(event)

    rows: list[dict[str, Any]] = []
    for position in positions:
        position_id = str(position.get("id") or "")
        attached = by_position.get(position_id, [])
        rows.append(
            {
                "id": position_id,
                "label": str(position.get("label") or ""),
                "ordinal": position.get("ordinal"),
                "calendar_label": str(position.get("calendar_label") or ""),
                "chapter_id": position.get("chapter_id"),
                "events": attached,
                "occurred": [event for event in attached if str(event.get("occurrence") or "") == "occurred"],
                "planned": [event for event in attached if str(event.get("occurrence") or "") == "planned"],
            }
        )

    return {
        "positions": rows,
        "unplaced_events": unplaced,
        "total_positions": len(rows),
        "total_events": len(events),
    }
