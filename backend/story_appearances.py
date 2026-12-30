"""角色出场统计（2026-11-24 创作者缺失功能 5）。

`entities` 表**无 chapter 列**。出场只能经三条来源推断：

1. `relationship_episodes` → `story_positions.chapter_id`（该实体参与的关系统）
2. `story_cognitions`（`record_type='chapter'`，该实体知道哪一章）
3. `story_threads.chapter_ids`（该实体所属故事线覆盖的章）

**每条出场必须带 `via` 标注来源**：一条关系可能只在设定里存在、正文没写，
所以「关系推断的出场」与「认知登记的出场」证据强度不同，不能混成一句「确定出场」。
"""

from __future__ import annotations

from typing import Any


def _chapter_order(store: Any) -> dict[str, int]:
    """章节顺序：优先用故事位置的 `ordinal`，没有位置的按章节创建顺序。"""
    order: dict[str, int] = {}
    for position in store.list_positions():
        chapter_id = str(position.get("chapter_id") or "")
        if not chapter_id or chapter_id in order:
            continue
        raw = position.get("ordinal")
        try:
            order[chapter_id] = int(float(raw)) if raw is not None else len(order)
        except (TypeError, ValueError):
            order[chapter_id] = len(order)
    for chapter in store.list_chapters():
        chapter_id = str(chapter.get("id") or "")
        if chapter_id and chapter_id not in order:
            order[chapter_id] = len(order)
    return order


def entity_appearances(store: Any, entity_id: str) -> dict[str, Any]:
    """该实体在哪些章节有**已登记的证据**。没有证据就是空列表，不猜。"""
    entity = store.get_entity(str(entity_id))
    if entity is None:
        return {"chapters": [], "total": 0}

    found: dict[str, set[str]] = {}

    def note(chapter_id: str, via: str) -> None:
        if chapter_id:
            found.setdefault(chapter_id, set()).add(via)

    # 来源 1：关系阶段 → 故事位置 → 章节
    positions = {str(row.get("id") or ""): row for row in store.list_positions()}
    for relationship in store.list_relationships(entity_id=str(entity_id)):
        for episode in store.list_relationship_episodes(str(relationship["id"])):
            position = positions.get(str(episode.get("start_position_id") or ""))
            if position is not None:
                note(str(position.get("chapter_id") or ""), "relationship")

    # 来源 2：认知行直接指向章节
    for cognition in store.list_cognitions(knower_entity_id=str(entity_id), record_type="chapter"):
        note(str(cognition.get("record_id") or ""), "cognition")

    # 来源 3：故事线覆盖的章节
    for thread in store.list_threads():
        if str(entity_id) in {str(item) for item in (thread.get("entity_ids") or [])}:
            for chapter_id in thread.get("chapter_ids") or []:
                note(str(chapter_id), "thread")

    # 来源 4：章节蓝图明确区分物理出场（onstage）与提及/回忆（mentioned）。
    try:
        blueprint_service = store.blueprint_service()
    except Exception:
        blueprint_service = None
    if blueprint_service is not None:
        for chapter in store.list_chapters():
            chapter_id = str(chapter.get("id") or "")
            if not chapter_id:
                continue
            try:
                current = blueprint_service.current(f"chapter:{chapter_id}")
            except Exception:
                continue
            content = current.get("content") if isinstance(current, dict) else None
            if not isinstance(content, dict):
                continue
            if str(entity_id) in {str(item) for item in (content.get("participant_entity_ids") or [])}:
                note(chapter_id, "onstage")
            if str(entity_id) in {str(item) for item in (content.get("mentioned_entity_ids") or [])}:
                note(chapter_id, "mentioned")

    order = _chapter_order(store)
    rows = {str(row.get("id") or ""): row for row in store.list_chapters()}
    chapters = [
        {
            "chapter_id": chapter_id,
            "title": str(rows.get(chapter_id, {}).get("title") or ""),
            # 界面要能直接打开这一章，所以带上 note_path（不是让前端猜文件名）。
            "note_path": str(rows.get(chapter_id, {}).get("note_path") or ""),
            "via": sorted(vias),
        }
        for chapter_id, vias in found.items()
    ]
    chapters.sort(key=lambda row: (order.get(row["chapter_id"], 10**9), row["chapter_id"]))
    return {"chapters": chapters, "total": len(chapters)}
