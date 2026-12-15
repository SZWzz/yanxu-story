"""Pure Story graph DTO assembly.

The store owns project-scoped reads; this module only maps those rows to the
stable graph shape consumed by the HTTP and Agent adapters.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping


def build_story_graph(
    *,
    entities: Iterable[Mapping[str, Any]],
    chapters: Iterable[Mapping[str, Any]],
    threads: Iterable[Mapping[str, Any]],
    relationships: Iterable[Mapping[str, Any]],
    facts: Iterable[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Build the legacy full-graph DTO without storage or runtime dependencies."""
    thread_rows = [dict(thread) for thread in threads]
    nodes: list[dict[str, Any]] = [
        {
            "id": entity["id"],
            "type": "entity",
            "kind": entity["kind"],
            "label": entity["name"],
            "status": entity["status"],
            # 搜索要能搜别名和简介：只给标题的话，「示例人物」「灯座夹层」这类词在图上是
            # 搜不到的，作者会以为那条资料不在图里。
            "aliases": list(entity.get("aliases") or []),
            "summary": str(entity.get("summary") or ""),
        }
        for entity in entities
    ]
    nodes.extend(
        {
            "id": chapter["id"],
            "type": "chapter",
            "label": chapter["title"],
            "status": chapter["status"],
        }
        for chapter in chapters
    )
    nodes.extend(
        {
            "id": thread["id"],
            "type": "thread",
            "label": thread["title"],
            "status": thread["status"],
        }
        for thread in thread_rows
    )

    edges: list[dict[str, Any]] = [
        {
            "id": relationship["id"],
            "source": relationship["source_entity_id"],
            "target": relationship["target_entity_id"],
            "family": "relationship",
            "type": relationship["relation_type"],
            "status": relationship["status"],
        }
        for relationship in relationships
    ]
    edges.extend(
        {
            "id": fact["id"],
            "source": fact["subject_entity_id"],
            "target": fact["object_entity_id"],
            "family": "fact",
            "type": "fact",
            "label": fact["predicate"],
            "status": fact["status"],
        }
        for fact in facts
        if fact.get("object_entity_id")
    )
    # 章节也是正典里的连接：它有一个视角人物和一串出场人物。不画这两族边，
    # 章节在图上就是孤岛（真实 vault 上 6/10 章没有一根线），点开显示「关联总数 0」。
    for chapter in chapters:
        chapter_id = chapter["id"]
        pov_entity_id = chapter.get("pov_entity_id")
        participants = chapter.get("participant_entity_ids") or []
        seen: set[str] = set()
        if pov_entity_id:
            seen.add(str(pov_entity_id))
            edges.append({
                "id": f"{chapter_id}:pov:{pov_entity_id}",
                "source": chapter_id,
                "target": pov_entity_id,
                "source_type": "chapter",
                "target_type": "entity",
                "family": "chapter",
                "type": "chapter",
                "label": "视角人物",
                "status": chapter["status"],
            })
        for entity_id in participants:
            if str(entity_id) in seen:
                continue
            seen.add(str(entity_id))
            edges.append({
                "id": f"{chapter_id}:cast:{entity_id}",
                "source": chapter_id,
                "target": entity_id,
                "source_type": "chapter",
                "target_type": "entity",
                "family": "chapter",
                "type": "chapter",
                "label": "出场",
                "status": chapter["status"],
            })
    for thread in thread_rows:
        for entity_id in thread["entity_ids"]:
            edges.append(
                {
                    "id": f"{thread['id']}:{entity_id}",
                    "source": thread["id"],
                    "target": entity_id,
                    "family": "thread",
                    "type": "thread",
                    "status": thread["status"],
                }
            )
        for chapter_id in thread["chapter_ids"]:
            edges.append(
                {
                    "id": f"{thread['id']}:{chapter_id}",
                    "source": thread["id"],
                    "target": chapter_id,
                    "family": "thread",
                    "type": "thread",
                    "status": thread["status"],
                }
            )
    return {"nodes": nodes, "edges": edges}
