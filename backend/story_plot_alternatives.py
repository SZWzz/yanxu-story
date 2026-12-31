"""Read-only route previews. Always reconstruct an author's choice inside the write transaction."""

from __future__ import annotations

from copy import deepcopy

from . import story_branch_sandbox
from .story_blueprint_rules import SCENE_BEATS_MAX, BlueprintValidationError, normalize_scene_beats
from .story_blueprint_service import BlueprintConflict, BlueprintNotFound
from .story_canonical import canonical_hash
from .story_plot_rules import (
    PlotError, conflict, content_of, empty_plot, identifier, index, require, unique_ids, validate,
)
from .story_state_base import _now


def _key(*parts):
    # Preview and commit must allocate the same graph-local IDs.
    return canonical_hash(parts)[:32]


def _node(beat, identity):
    require(isinstance(beat, dict) and identifier(beat.get("id"), 160), "原场景没有可核对的编号。")
    require(isinstance(beat.get("title"), str) and beat["title"].strip(), "请先补充场景。")
    actor = beat.get("active_entity_id")
    node = {
        "id": _key(identity, beat["id"]),
        "title": beat["title"],
        "source_beat_id": beat["id"],
        "kind": beat.get("beat_kind") or "scene",
        "actor_ids": [actor] if actor else [],
    }
    return {**node, **{k: beat[k] for k in ("action", "outcome", "subtext", "emotion") if beat.get(k)}}


def _original(blueprint):
    data = empty_plot()
    bp = blueprint or {}
    beats = bp.get("scene_beats") or [{"id": item["id"], "title": item["text"]} for item in bp.get("outline", [])]
    if beats:
        data["nodes"] = [_node(beat, "original") for beat in beats]
    elif bp.get("direction", "").strip():
        node = {"id": "original", "title": bp.get("title") or "本章走向"}
        if len(bp["direction"]) <= 4096:
            node["action"] = bp["direction"]
        else:
            node["notes"] = "完整走向保存在蓝图来源。"
        data["nodes"] = [node]
    data["routes"][0]["node_ids"] = [n["id"] for n in data["nodes"]]
    return data


def _basis(plots, chapter_id, graph_ref, session_id):
    if graph_ref is None:
        source = plots._source(chapter_id, "")
        return None, source, _original(source["blueprint"])
    graph = plots._expected(graph_ref["graph_id"], graph_ref["revision"])
    if graph["chapter_id"] != chapter_id or graph["selected_route_id"] != graph_ref["route_id"]:
        conflict("原路线已变化，请重新对照。")
    if graph["status"] in ("stale", "building") or not plots._fresh(graph["source"]):
        conflict("图或编排依据已变化，请核对后重新推演。")
    if graph["session_id"] and graph["session_id"] != session_id:
        conflict("请回到创建此图的会话。")
    if graph["source"].get("batch_id"):
        conflict("连写中的图请先另存独立副本，再推演备选。")
    return graph, deepcopy(graph["source"]), deepcopy(content_of(graph))


def _branch_source(plots, chapter_id, sandbox_id, branch_ids, graph_ref):
    try:
        sandbox = story_branch_sandbox.get_branch_sandbox(
            plots.store, chapter_id=chapter_id, sandbox_id=sandbox_id, notes_root=plots.documents.notes_root
        )
    except BlueprintNotFound as exc:
        raise PlotError("plot_not_found", "未找到本章的推演。", 404) from exc
    if not sandbox or sandbox["project_id"] != plots.pid or sandbox["chapter_id"] != chapter_id or sandbox["sandbox_id"] != sandbox_id:
        conflict("请重新选择本章的推演。")
    if sandbox.get("freshness", {}).get("state") != "fresh":
        conflict("推演依据已变化，旧想法可以继续阅读。请核对后重新推演。")
    if sandbox.get("graph_ref") and sandbox["graph_ref"] != graph_ref:
        conflict("本次推演针对另一版图或其他场景，请重新推演。")
    require(unique_ids(branch_ids, 3) and branch_ids, "请选择本轮一至三个不同走向。")
    choices = index(sandbox, "branches")
    selected = []
    for bid in branch_ids:
        branch = choices.get(bid)
        require(branch and isinstance(branch.get("suggested_beats"), list)
                and 1 <= len(branch["suggested_beats"]) <= 6, "这份想法没有可导入的场景，或场景超过六个。")
        selected.append(branch)
    return selected


def _weave(section, protected, inserted):
    """Preserve locked islands between replacement scenes; never infer a causal link."""
    remaining = list(inserted)
    result = []
    last = next((nid for nid in reversed(section) if nid not in protected), None)
    for nid in section:
        if nid in protected:
            result.append(nid)
        elif nid == last:
            result.extend(remaining)
        elif remaining:
            result.append(remaining.pop(0))
    if last is None:
        result.extend(remaining)
    return result


def alternatives(plots, *, chapter_id, session_id, sandbox_id, branch_ids, graph_ref=None, keep_ids=None,
                 write_hash=None):
    require(identifier(chapter_id) and identifier(sandbox_id) and (not session_id or identifier(session_id, 512)),
            "章节、推演或会话无效。")
    choices = _branch_source(plots, chapter_id, sandbox_id, branch_ids, graph_ref)
    graph, source, data = _basis(plots, chapter_id, graph_ref, session_id)
    original = index(data, "routes")[data["selected_route_id"]]
    order = original["node_ids"]
    selected = graph_ref["node_ids"] if graph_ref is not None else order
    require(unique_ids(selected) and (not order or selected and selected[0] in order), "请选择推演范围。")
    start = order.index(selected[0]) if order else 0
    end = start + len(selected)
    require(selected == order[start:end], "请按原顺序选择一段连续场景。")
    keep = keep_ids or []
    require(unique_ids(keep) and set(keep) <= set(selected), "请核对要保留的场景。")
    nodes = index(data, "nodes")
    preserved = [nid for nid in selected if nodes[nid].get("locked") or nid in keep]
    join = nodes[order[end]] if end < len(order) else None
    # Only edges entirely within shared material keep their existing meaning.
    edges = [edge for edge in data["edges"] if edge["route_id"] == original["id"]]
    copied = bool(graph and (graph["status"] not in ("editing", "review") or graph["proposals"]
                             or graph.get("audit_status") in ("queued", "running")))
    routes = []
    binding = canonical_hash({
        "project": plots.pid, "chapter": chapter_id, "session": session_id, "selection": graph_ref, "source": source,
        "sandbox": sandbox_id, "choices": choices, "keep": keep, "copy": copied,
        "status": graph and graph["status"], "confirmation": graph and graph.get("confirmation_id"),
        "hash": graph and graph["content_hash"],
    })
    sources = source.setdefault("alternative_routes", {})
    for branch in choices:
        rid = _key(sandbox_id, branch["id"], original["id"], selected, preserved)
        if rid in index(data, "routes"):
            conflict("这个走向已经在图中。")
        beats = branch["suggested_beats"]
        additions = [_node(beat, rid) for beat in beats]
        chosen = _weave(selected, set(preserved), [node["id"] for node in additions])
        ids = order[:start] + chosen + order[end:]
        data["nodes"].extend(additions)
        data["routes"].append({"id": rid, "title": branch["title"], "node_ids": ids})
        for edge in edges:
            if edge["from"] in ids and edge["to"] in ids:
                data["edges"].append({**edge, "id": _key(rid, edge["id"]), "route_id": rid})
        sources[rid] = {
            "sandbox_id": sandbox_id, "branch_id": branch["id"],
            "fields": {node["id"]: {key: beat[key] for key in ("hook_label", "thread_node_id") if beat.get(key)}
                       for node, beat in zip(additions, beats, strict=True)},
        }
        all_nodes = index(data, "nodes")
        routes.append({"id": rid, "title": branch["title"], "scenes": [all_nodes[nid] for nid in ids]})
    require(len(data["routes"]) <= 8 and len(data["nodes"]) <= 64 and len(data["edges"]) <= 160,
            "本图最多 8 条路线、64 场和 160 条关系。请减少备选或另建工作图。")
    normalized = validate(plots.store, data, graph, author=True)
    if write_hash is None:
        return {
            "project_id": plots.pid, "chapter_id": chapter_id, "preview_hash": binding, "copy": copied,
            "new_graph": graph is None, "routes": routes, "join": join, "preserved": preserved,
            "original": [nodes[nid] for nid in order], "selected": selected,
        }
    if write_hash != binding:
        conflict("图、来源或走向已变化，请重新查看本次差异。")
    if graph is None or copied:
        return plots._insert_graph(
            chapter_id=chapter_id, session_id=session_id, source=source, data=normalized,
            mode=graph["mode"] if graph else "continue",
            title="备选 · " + plots._chapter(chapter_id)["title"], origin_turn_id="", building=False,
        )
    state = "review" if source["kind"] != "none" else "editing"
    return plots._commit(graph, normalized, source, "author", state)


def _project_scene(scene, source, original, used):
    sid = scene.get("source_beat_id") or ""
    branch_fields = next((entry["fields"][scene["id"]] for entry in source.get("alternative_routes", {}).values()
                          if scene["id"] in entry["fields"]), None)
    fields = branch_fields if branch_fields is not None else original.get(sid, {})
    identity = sid if sid not in used and identifier(sid, 160) else "plot_" + _key(scene["id"], sid)
    while identity in used:
        identity = "plot_" + _key(identity)
    used.add(identity)
    return {
        **fields, "id": identity, "title": scene["title"], "beat_kind": scene.get("kind") or "scene",
        "active_entity_id": (scene.get("actor_ids") or [None])[0],
        **{field: scene.get(field, fields.get(field, "")) for field in ("action", "outcome", "emotion", "subtext")},
    }


def chapter_preview(plots, *, graph_id, chapter_id, expected_revision, route_id, mode):
    graph = plots._expected(graph_id, expected_revision)
    if graph["chapter_id"] != chapter_id or graph["status"] in ("stale", "building") or not plots._fresh(graph["source"]):
        conflict("原图或蓝图依据已变化，请核对并重新绑定后再带回。")
    require(mode in ("append", "replace"), "请选择追加或替换。")
    route = index(graph, "routes").get(route_id)
    require(route and route["node_ids"], "路线为空，请先添加场景。")
    current = plots.store.blueprint_service().current("chapter:" + chapter_id)
    source = graph["source"]
    bp = source.get("blueprint") or current["content"]
    before = bp.get("scene_beats") or []
    appended = before if mode == "append" else []
    require(len(appended) + len(route["node_ids"]) <= SCENE_BEATS_MAX,
            "章节构思最多保留 16 场。请调整路线，或改用替换。")
    nodes = index(graph, "nodes")
    originals = index(bp, "scene_beats")
    used = {beat["id"] for beat in appended}
    projected = [_project_scene(nodes[nid], source, originals, used) for nid in route["node_ids"]]
    if any(not plots.store.get_entity(item["active_entity_id"]) for item in projected if item["active_entity_id"]):
        conflict("出场人物已变化，请先重新核对。")
    try:
        after = normalize_scene_beats([*appended, *projected])
    except BlueprintValidationError as exc:
        raise PlotError("plot_invalid", str(exc)) from exc
    baseline = dict(base_content_hash=current["content_hash"], base_adopted_revision_id=current["adopted_revision_id"],
                    base_book_revision_id=current["target_ref"]["book_revision_id"])
    preview = {
        "project_id": plots.pid, "chapter_id": chapter_id, "graph_id": graph_id, "revision": expected_revision,
        "route_id": route_id, "mode": mode, "before": before, "after": after,
    }
    preview["preview_hash"] = canonical_hash([preview, source, baseline, graph["content_hash"]])
    return preview, dict(scope_key="chapter:" + chapter_id, content={**bp, "scene_beats": after}, **baseline)


def return_chapter(plots, *, operation_id, preview_hash, **request):
    require(identifier(operation_id, 512), "缺少本次保存的操作号。")
    blueprint = plots.store.blueprint_service()
    digest = canonical_hash([preview_hash, request])
    with plots.store.transaction(immediate=True) as db:
        prior = plots._receipt(db, operation_id)
        existing = blueprint.operation(operation_id)
        if prior:
            if prior["kind"] != "return_chapter" or prior["args_hash"] != digest or existing["status"] != "applied":
                conflict("操作号与原请求不符，请核对草稿。")
            return existing["receipt"]
        if existing["status"] != "absent":
            conflict("这个操作号已用于其他草稿。")
        preview, params = chapter_preview(plots, **request)
        if preview_hash != preview["preview_hash"]:
            conflict("图、路线或蓝图已变化，请重新查看差异。")
        try:
            receipt = blueprint.save_draft(**params, operation_id=operation_id)
        except (BlueprintValidationError, BlueprintConflict, BlueprintNotFound) as exc:
            conflict(str(exc))
        db.execute(
            """INSERT INTO story_plot_operations
            (project_id,operation_id,graph_id,kind,args_hash,revision,created_at)
            VALUES(?,?,?,?,?,?,?)""",
            (plots.pid, operation_id, request["graph_id"], "return_chapter", digest, request["expected_revision"], _now()),
        )
        return receipt
