"""Turn small narrative batches into ordinary, versioned plot snapshots."""

from __future__ import annotations

from copy import deepcopy

from .agent_plot_schema import SCENES_SCHEMA, SCENE_TEXT_FIELDS
from .agent_tool_scope import _record_verdict, tool_scope
from .story_plot_rules import (
    NODE_TEXT,
    content_of,
    empty_plot,
    identifier,
    index,
    require,
    unique_ids,
    valid_text,
)
from .story_state_base import STORY_ENTITY_NAME_MAX_CHARS


def validate_scenes(scenes: list[dict]) -> None:
    """Validate narrative fields only. Graph identities and provenance belong to the host."""
    fields = SCENES_SCHEMA["items"]["properties"]
    for i, scene in enumerate(scenes):
        where = f"scenes[{i}]"
        extra = scene.keys() - fields.keys()
        if extra:
            raise ValueError(
                f"{where} 不支持 {', '.join(sorted(extra))}。只提交新场景，人物用 actors 姓名，线索用 thread 标题。"
            )
        for field in SCENE_TEXT_FIELDS:
            if field in scene and not valid_text(scene[field]):
                raise ValueError(f"{where}.{field} 必须是最多 4096 字的文本。")
        if not scene.get("title", "").strip():
            raise ValueError(f"{where}.title 不能为空。")
        if "actors" in scene:
            actors = scene["actors"]
            if not unique_ids(actors) or any(not identifier(name, STORY_ENTITY_NAME_MAX_CHARS) for name in actors):
                raise ValueError(f"{where}.actors 请用不重复的人物姓名数组。")
        if "thread" in scene and not identifier(scene["thread"], 256):
            raise ValueError(f"{where}.thread 请使用完整的线索标题。")
        if "link" in scene and scene["link"] not in fields["link"]["enum"]:
            raise ValueError(f"{where}.link 只能是 cause、echo 或 contrast。")
        if "from_scene" in scene and (type(scene["from_scene"]) is not int or scene["from_scene"] < 1):
            raise ValueError(f"{where}.from_scene 请使用从 1 起的场次序号。")
        if scene.keys() & {"link", "from_scene", "reason"} and not scene.get("reason", "").strip():
            raise ValueError(f"{where}.reason 请说明连线理由，不连线时省略 link、from_scene 和 reason。")


def _references(ctx, chapter_id, scenes):
    """Use exact visible names only. Missing, ambiguous and hidden matches look alike."""
    active = tool_scope(ctx, chapter_id=chapter_id, allow_missing_pov="scope" not in ctx.context_snapshot)
    result = {}
    for kind, field, names in (
        ("entity", "actors", {name for scene in scenes for name in scene.get("actors", [])}),
        ("thread", "thread", {scene["thread"] for scene in scenes if "thread" in scene}),
    ):
        if not names:
            continue
        rows = (
            ctx.store.list_entities(kind="character", status="active") if kind == "entity" else ctx.store.list_threads()
        )
        matches = {name: [] for name in names}
        for row in rows:
            name = row["name" if kind == "entity" else "title"]
            if name in matches and not _record_verdict(ctx, active, kind, row["id"]):
                matches[name].append(row["id"])
        for name in sorted(names):
            require(
                len(matches[name]) == 1,
                f"{field}「{name}」无法唯一匹配可见资料。请核对准确名称，未建档的人物或线索仅写入剧情文字。",
            )
            result[kind, name] = matches[name][0]
    return result


def _next_id(items, prefix):
    taken = {item["id"] for item in items}
    number = len(items) + 1
    while f"{prefix}{number}" in taken:
        number += 1
    return f"{prefix}{number}"


def assemble_scenes(ctx, chapter_id, scenes, previous=None):
    content = deepcopy(content_of(previous)) if previous else empty_plot()
    route = index(content, "routes")[content["selected_route_id"]]
    order = route["node_ids"]
    nodes, edges = content["nodes"], content["edges"]
    require(len(nodes) + len(scenes) <= 64, "剧情图最多 64 个场景，请先处理已有场景。")
    refs = _references(ctx, chapter_id, scenes)
    for i, scene in enumerate(scenes):
        node = {key: value for key, value in scene.items() if key in NODE_TEXT}
        nid = node["id"] = _next_id(nodes, "n")
        if "actors" in scene:
            node["actor_ids"] = [refs["entity", name] for name in scene["actors"]]
        if "thread" in scene:
            node["thread_id"] = refs["thread", scene["thread"]]
        if "reason" in scene:
            start = scene.get("from_scene", len(order))
            require(
                1 <= start <= len(order),
                f"scenes[{i}].from_scene 只能引用选用路线的前场（已有 {len(order)} 场）。首场请省略 reason 和连线字段。",
            )
            edges.append(
                {
                    "id": _next_id(edges, "e"),
                    "route_id": route["id"],
                    "from": order[start - 1],
                    "to": nid,
                    "kind": scene.get("link", "cause"),
                    "reason": scene["reason"],
                }
            )
        nodes.append(node)
        order.append(nid)
    return content
