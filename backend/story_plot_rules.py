"""Pure structure, provenance, and change rules for chapter plot revisions."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from typing import Any
from .story_canonical import canonical_size

CONTENT_KEYS = ("nodes", "edges", "routes", "selected_route_id")
NODE_TEXT = {
    "title",
    "goal",
    "obstacle",
    "action",
    "outcome",
    "knowledge_delta",
    "location",
    "time_anchor",
    "emotion",
    "subtext",
    "thread_id",
    "source_beat_id",
    "kind",
    "notes",
}
NODE_KEYS = NODE_TEXT | {"id", "actor_ids", "locked", "modified_by", "intentional_jump"}
EDGE_KEYS = {"id", "from", "to", "kind", "reason", "route_id"}
ROUTE_KEYS = {"id", "title", "node_ids"}
MAX_BYTES = 192 * 1024


class PlotError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


def require(ok: Any, message: str) -> None:
    if not ok:
        raise PlotError("plot_invalid", message)


def conflict(message: str) -> None:
    raise PlotError("plot_conflict", message, 409)


def valid_text(value: Any, limit: int = 4096) -> bool:
    return isinstance(value, str) and len(value) <= limit and "\0" not in value


def identifier(value: Any, limit: int = 128) -> bool:
    return valid_text(value, limit) and value and value.strip() == value and all(c.isprintable() for c in value)


def unique_ids(values, limit=64):
    return (
        isinstance(values, list)
        and len(values) <= limit
        and all(identifier(x) for x in values)
        and len(set(values)) == len(values)
    )


def content_of(graph):
    return {k: graph[k] for k in CONTENT_KEYS}


def empty_plot():
    return {
        "nodes": [],
        "edges": [],
        "routes": [{"id": "r1", "title": "主线", "node_ids": []}],
        "selected_route_id": "r1",
    }


def index(content, collection):
    return {v["id"]: v for v in content.get(collection, [])}


def _budget(content):
    size = canonical_size(content)
    if size > MAX_BYTES:
        raise PlotError("plot_too_large", f"图内容为 {size} 字节，超过 192 KiB。请删减内容或拆分为多张图。", 413)


def validate(store, content, previous=None, *, author=False, node_ids=None):
    """Return a fresh normalized content object. Never honor client attribution."""
    require(
        isinstance(content, dict) and set(content) == set(CONTENT_KEYS),
        "剧情图需要节点、连线、路线和选用路线，不能附加其他字段。",
    )
    _budget(content)
    for name, limit, keys in (("nodes", 64, NODE_KEYS), ("edges", 160, EDGE_KEYS), ("routes", 8, ROUTE_KEYS)):
        values = content[name]
        require(isinstance(values, list) and len(values) <= limit, f"{name} 应为数组且最多 {limit} 项。")
        require(all(isinstance(v, dict) and set(v) <= keys for v in values), f"{name} 存在未知字段或格式错误。")
        require(unique_ids([v.get("id") for v in values], limit), f"{name} 的 ID 缺失、重复或无效。")
    result = content_of(content)
    old = previous or {}
    old_nodes = index(old, "nodes")
    nodes = index(result, "nodes")
    normalized = []
    actors = set()
    threads = set()
    for nid, node in nodes.items():
        require(
            "title" in node and all(valid_text(node[x]) for x in NODE_TEXT & node.keys()),
            f"场景 {nid} 文本缺失、过长或格式错误。",
        )
        require(unique_ids(node.get("actor_ids", [])), f"场景 {nid} 的出场人物无效。")
        actors.update(node.get("actor_ids", []))
        if node.get("thread_id"):
            require(identifier(node["thread_id"]), f"场景 {nid} 的线索 ID 无效。")
            threads.add(node["thread_id"])
        prev = old_nodes.get(nid, {})
        require(type(node.get("intentional_jump", False)) is bool, "有意跳跃标记无效。")
        if not author and node.get("intentional_jump") != prev.get("intentional_jump"):
            conflict("只有作者可以标记或撤销有意跳跃。")
        locked = node.get("locked", prev.get("locked", False))
        require(type(locked) is bool, f"场景 {nid} 锁定状态无效。")
        require(node.get("modified_by", "author") in ("agent", "author"), f"场景 {nid} 修改者无效。")
        if not author and locked != prev.get("locked", False):
            conflict("只有作者可以更改锁定范围。")
        item = dict(node, locked=locked, modified_by=prev.get("modified_by"))
        if item != prev:
            if prev.get("locked") and locked:
                conflict(f"场景 {nid} 已锁定。请先解锁。")
            item["modified_by"] = "author" if author else "agent"
        normalized.append(item)
    if any(not store.get_entity(a) for a in actors) or any(not store.get_thread(t) for t in threads):
        raise PlotError("plot_not_found", "人物或线索不存在或不可见。", 404)
    result["nodes"] = normalized
    for nid, prev in old_nodes.items():
        if not author and prev.get("intentional_jump") and nid not in nodes:
            conflict("不得删除作者标记有意跳跃的场景。")
        if prev["locked"] and nid not in nodes:
            conflict(f"锁定场景 {nid} 不可删除。")
    routes = index(result, "routes")
    for rid, route in routes.items():
        require(
            valid_text(route.get("title"), 256) and unique_ids(route.get("node_ids")), f"路线 {rid} 的标题或顺序无效。"
        )
        require(all(n in nodes for n in route["node_ids"]), f"路线 {rid} 包含不存在的场景。")
    selected = result["selected_route_id"]
    require(identifier(selected) and selected in routes, "须明确选用一条已有路线。")
    for edge in result["edges"]:
        eid = edge["id"]
        require(
            set(edge) == EDGE_KEYS and all(identifier(edge[k]) for k in ("from", "to", "route_id")),
            f"连线 {eid} 缺少有效端点或路线。",
        )
        require(
            edge["kind"] in ("cause", "echo", "contrast") and valid_text(edge["reason"]), f"连线 {eid} 类型或原因无效。"
        )
        members = routes.get(edge["route_id"], {}).get("node_ids", [])
        require(
            edge["from"] in members and edge["to"] in members and edge["from"] != edge["to"],
            f"连线 {eid} 的端点须为同一路线内两个不同场景。",
        )
    if not author and previous:
        _protect(old, result, node_ids)
    _budget(result)
    return result


def _protect(old, new, scope):
    """A model may not unlock, disconnect, replace or move protected scenes."""
    old_nodes = index(old, "nodes")
    scoped = scope is not None and scope != []
    require(scope is None or unique_ids(scope) and set(scope) <= old_nodes.keys(), "推演范围包含不存在的场景。")
    protected = {
        nid
        for nid, node in old_nodes.items()
        if node["locked"] or (nid not in scope if scoped else node["modified_by"] == "author")
    }
    new_nodes = index(new, "nodes")
    if any(new_nodes.get(n) != old_nodes[n] for n in protected):
        conflict("不得覆盖锁定、作者手改或选区外的场景。")
    if scoped and new_nodes.keys() != old_nodes.keys():
        conflict("局部推演不得增删场景。")
    if new["selected_route_id"] != old["selected_route_id"]:
        conflict("只有作者可以切换选用路线。")

    def protected_edges(content):
        return {e["id"]: e for e in content["edges"] if protected.intersection((e["from"], e["to"]))}

    if protected_edges(old) != protected_edges(new):
        conflict("建议改动了受保护的连线。")
    before = index(old, "routes")
    after = index(new, "routes")
    for rid in before.keys() | after.keys():
        a = before.get(rid, {}).get("node_ids", [])
        b = after.get(rid, {}).get("node_ids", [])
        if scoped and before.get(rid, {}).get("title") != after.get(rid, {}).get("title"):
            conflict("局部推演不得改动路线名称或增删路线。")
        for nid in protected:
            if (nid in a) != (nid in b):
                conflict("不能从路线中移除或转移受保护场景。")
            if nid in a:
                shared = set(a) & set(b)
                if set(a[: a.index(nid)]) & shared != set(b[: b.index(nid)]) & shared:
                    conflict("不能移动受保护场景。")


def changes(old, new):
    delta = {"details": []}
    for key in ("nodes", "edges", "routes"):
        a, b = index(old, key), index(new, key)
        changed = []
        for oid in dict.fromkeys([*a, *b]):
            before, after = a.get(oid, {}), b.get(oid, {})
            if before == after:
                continue
            fields = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
            changed.append(oid)
            delta["details"].append(
                {
                    "kind": key[:-1],
                    "id": oid,
                    "fields": fields,
                    "action": "add" if oid not in a else "remove" if oid not in b else "update",
                }
            )
        delta[f"changed_{key[:-1]}_ids"] = changed
    if old.get("selected_route_id") != new["selected_route_id"]:
        delta["selected_route_id"] = new["selected_route_id"]
    return delta


def issues(graph):
    out = []
    if graph.get("outcome") == "outcome_unknown":
        out.append(
            {
                "code": "outcome_unknown",
                "message": "上次起草结果未知，请先核对原回合和成果，再重新绑定。",
                "blocking": True,
            }
        )
    elif graph["status"] == "stale":
        out.append({"code": "source_stale", "message": "来源已变化，请核对并重新绑定。", "blocking": True})
    if graph["source"]["kind"] == "none":
        out.append({"code": "missing_blueprint", "message": "请先绑定本章蓝图。", "blocking": True})
    if graph["proposals"]:
        out.append({"code": "pending_proposal", "message": "请先处理待审建议。", "blocking": True})
    nodes = index(graph, "nodes")
    for route in graph["routes"]:
        rid = route["id"]
        active = rid == graph["selected_route_id"]
        common = {"route_id": rid, "blocking": active}
        order = route["node_ids"]
        if not order:
            out.append({**common, "code": "empty_route", "message": f"路线「{route['title']}」为空。"})
        for nid in order:
            if not nodes[nid]["title"].strip() or nodes[nid].get("kind") in ("gap", "unresolved", "breakpoint"):
                out.append({**common, "code": "unresolved_scene", "node_id": nid, "message": "请补全未定场景。"})
        # A flashback can explain a previously narrated event. Only a causal
        # cycle, not a backward edge or a noncausal echo, blocks drafting.
        dependencies = TopologicalSorter()
        for edge in graph["edges"]:
            if edge["route_id"] == rid and edge["kind"] == "cause":
                dependencies.add(edge["to"], edge["from"])
        try:
            dependencies.prepare()
        except CycleError as error:
            out.append(
                {
                    **common,
                    "code": "causal_cycle",
                    "node_id": error.args[1][0],
                    "message": "本路线存在因果闭环。请核对场景关系。",
                }
            )
    return out
