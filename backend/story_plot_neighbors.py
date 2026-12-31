"""Read-only edges to neighbouring chapters. No projected scene is a plot member."""

from __future__ import annotations

from .agent_plot_reviews import chat_reviews
from .story_canonical import canonical_hash
from .story_continuity_hints import evaluate_continuity_status
from .story_documents import content_fingerprint
from .story_plot_batch import PlotBatchService
from .story_plot_continuity import predecessor_snapshot, resolve_plot_handoff, route_scenes, visible_chapters
from .story_plot_repetition import has_comparable_sentence, repeated_boundary
from .story_plot_rules import PlotError
from .story_seam_review import get_latest_seam_review, seam_body


_UNCHECKED = {"status": "unchecked", "count": 0, "available": False}


def _text(value, limit=240):
    if isinstance(value, list):
        value = "、".join(value)
    text = " ".join((value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _preview(graph):
    return [
        {
            "id": n["id"],
            "title": _text(n["title"], 96),
            "summary": _text(n.get("outcome") or n.get("action") or n.get("goal") or n.get("location"), 120),
        }
        for n in route_scenes(graph)
    ]


def _adjacent_graph(plots, chapter_id, session_id, item, *, previous):
    if item:
        if not item["graph_id"]:
            return None
        graph = plots.get(item["graph_id"])
        if graph["chapter_id"] == chapter_id and graph["session_id"] == session_id and graph["status"] != "canceled":
            return graph
        return None
    with plots.store._connect() as db:
        # Match the workspace's session preference. The last applied route is
        # a better upstream reference than a new, still speculative rewrite.
        row = db.execute(
            """SELECT g.id FROM story_plot_graphs g JOIN story_plot_workflows w
            ON g.project_id=w.project_id AND g.id=w.graph_id
            WHERE g.project_id=? AND g.chapter_id=? AND w.status!='canceled'
            ORDER BY (w.status='applied' AND ?) DESC, (w.session_id=? OR w.session_id='') DESC,
                     g.updated_at DESC,g.id LIMIT 1""",
            (plots.pid, chapter_id, previous, session_id),
        ).fetchone()
    return plots.get(row["id"]) if row else None


def _current_seam_review(plots, before, after):
    """Project the manuscript check independently of the plan and settlement."""
    available = all(
        doc.get("current_revision_id") and doc["content_available"] and seam_body(doc["content"], doc["title"])
        for doc in (before, after)
    )
    summary = {**_UNCHECKED, "available": available}
    review = get_latest_seam_review(
        plots.store, plots.documents.notes_root, chapter_id=after["id"], prev_chapter_id=before["id"]
    )
    if not review or review["prev_chapter_id"] != before["id"] or review["chapter_id"] != after["id"]:
        return summary, []
    if (
        not available
        or review["prev_chapter_revision_id"] != before["current_revision_id"]
        or review["curr_chapter_revision_id"] != after["current_revision_id"]
        or (review.get("freshness") or {}).get("state") != "fresh"
    ):
        return {**summary, "status": "stale"}, []
    active = [f for f in review["findings"] if not f["waived"]]
    had_findings = review["findings"] or review.get("suppressed_findings")
    status = "issues" if active else "waived" if had_findings else "passed"
    return {**summary, "status": status, "count": len(active)}, [_text(f["message"]) for f in active[:6]]


def _planned_exit(graph):
    """The selected route can have a new ending long before it is applied."""
    if not graph or graph["status"] not in ("editing", "review", "confirmed_pending", "drafting", "draft_ready"):
        return None
    scenes = route_scenes(graph)
    if not scenes:
        return None
    last = scenes[-1]
    closing = last.get("outcome") or last.get("action")
    anchors = {key: last[key] for key in ("time_anchor", "location") if last.get(key)}
    if closing or anchors:
        return {"source_kind": "plot", "excerpt": closing or last["title"], "exit_state": anchors}
    return None


def _auto_check(evidence, opening_source, entry, opening, rows):
    """Name only checks with evidence on both sides. Never infer a model verdict."""
    checked, flagged = [], []
    for key, kind in (("time_anchor", "time"), ("location", "location")):
        old = (evidence.get("exit_state") or {}).get(key)
        new = entry.get(key)
        if old and new:
            checked.append(kind)
            if old.strip() != new.strip():
                flagged.append(kind)
    closing = (evidence.get("excerpt") or "")[-600:]
    opening = opening[:600]
    if has_comparable_sentence(closing) and has_comparable_sentence(opening):
        checked.append("repetition")
        pair = repeated_boundary(closing, opening)
        if pair:
            flagged.append("repetition")
            rows.insert(0, {"label": "相似句", "before": pair[0], "after": pair[1]})
    if not checked:
        return None
    closing_source = evidence["source_kind"]
    if checked == ["repetition"] and closing_source == "settlement":
        closing_source = "document"
    return {
        "before": closing_source,
        "after": opening_source,
        "checked": checked,
        "flagged": flagged,
    }


def _compare(before, after, graph, evidence, stale, seam_warnings, planned_exit, blueprint):
    applied = (graph or {}).get("status") == "applied"
    scenes = [] if applied else route_scenes(graph)
    first = scenes[0] if scenes else {}
    body = seam_body(after["content"], after["title"]) if after["content_available"] else ""
    continuity = {} if applied or (not graph and body) else (blueprint or {}).get("continuity") or {}
    entry = dict(continuity.get("entry_state") or {})
    if not graph and entry:
        evidence["entry_summary"] = " · ".join(filter(None, (entry.get("time_anchor"), entry.get("location"))))
    for key, field in (("location", "location"), ("time_anchor", "time_anchor"), ("emotional_state", "emotion")):
        if first.get(field):
            entry[key] = first[field]
    comparison = planned_exit or evidence
    exit_state = comparison.get("exit_state") or {}
    rows = []

    def add(label, old, new=""):
        if old or new:
            rows.append({"label": label, "before": _text(old), "after": _text(new)})

    opening = first.get("action") or first.get("goal") or ""
    if opening or entry.get("time_anchor") or entry.get("location"):
        opening_source = "plot" if graph else "blueprint"
    else:
        opening_source, opening = "document", body
    add("衔接", (comparison.get("excerpt") or "")[-220:], opening[:220] or first.get("title"))
    for key, label in (
        ("time_anchor", "时间"),
        ("location", "地点"),
        ("emotional_state", "人物状态"),
        ("pov_knowledge", "人物认知"),
        ("open_threads", "未决线索"),
    ):
        add(label, exit_state.get(key), entry.get(key))
    add("章末悬念", exit_state.get("hook"), first.get("action") or first.get("goal"))
    add("新增事实", comparison.get("new_facts"))
    add("已解线索", comparison.get("resolved_threads"))
    add("实际偏差", comparison.get("deviations"))
    add("过渡说明", "", continuity.get("transition_note"))
    warnings = []
    if stale:
        warnings.append("承接来源已变化，请核对两章正文。" if applied else "承接来源已变化，请核对最新来源并重新绑定。")
    if evidence.get("source_kind") == "candidate":
        warnings.append("上章待审稿 V" + evidence["source_revision"] + " 仅供临时承接，尚未应用。")
    if comparison.get("source_kind") == "blueprint":
        warnings.append("上章只有蓝图计划，尚无实际正文可供核对。")
    jump = evidence.get("intentional_jump", False)
    if not jump and (not stale or applied) and comparison.get("source_kind") in ("plot", "settlement", "document", "blueprint"):
        evidence["auto_check"] = _auto_check(comparison, opening_source, entry, opening, rows)
    findings = []
    if graph and not jump and not applied:
        # Reuse the blueprint rules with the entry state refined by the selected first scene.
        effective = {
            "chapter_id": before["id"],
            "exit_state": exit_state,
            "settlement_id": evidence.get("settlement_id"),
            "blueprint_revision_id": evidence.get("blueprint_revision_id"),
        }
        # A graph has its own versioned binding. A blueprint with no explicit
        # inheritance isn't evidence that this graph looked at an old settlement.
        inherited = continuity.get("inherits_from") or {}
        if not inherited.get("settlement_id") and not stale:
            inherited = {**inherited, "settlement_id": effective["settlement_id"]}
        verdict = evaluate_continuity_status(
            {"continuity": {**continuity, "entry_state": entry, "inherits_from": inherited}}, effective
        )
        if verdict["state"] not in ("aligned", "no_predecessor"):
            findings.append(verdict["reason"])
        for key, label in (("time", "时间"), ("location", "地点")):
            if key in (evidence.get("auto_check") or {}).get("flagged", []):
                findings.append(label + "发生变化，请核对过渡。")
    evidence["plan_issue_count"] = len(findings)
    findings.extend(seam_warnings)
    warnings.extend(findings)
    if stale:
        state = "stale"
    elif jump:
        state = "intentional"
    elif findings or evidence.get("settlement_stale") or (evidence.get("auto_check") or {}).get("flagged"):
        state = "review"
    elif (
        graph and first and exit_state and any(entry.get(k) and exit_state.get(k) for k in ("time_anchor", "location"))
    ):
        state = "aligned"
    else:
        state = "unknown"
    return rows, warnings, state


def _seam(plots, before, after, downstream, session_id, *, upstream, outgoing=False):
    source = (downstream or {}).get("source", {})
    batches = PlotBatchService(plots)
    dep = source.get("batch_dependency") if downstream else batches.upstream(session_id, after["id"])
    draft_bound = (dep or {}).get("kind") == "unapplied_draft"
    if dep and dep["kind"] == "waiting":
        return {}, [], ["请先核对队列中的前一章。"], "unknown"
    if downstream and draft_bound and downstream["session_id"] != session_id:
        return {}, [], ["请回原会话查看待审稿承接。"], "unknown"
    bp = source.get("blueprint") or plots.store.blueprint_service().current("chapter:" + after["id"])["content"]
    raw = predecessor_snapshot(plots, after["id"], bp, dep)
    if raw.get("chapter_id") != before["id"] and source.get("predecessor_id") != before["id"]:
        return {}, [], ["下章指定了其他承接章节。"], "unknown"
    stale = False
    if downstream:
        stale = (
            source.get("predecessor_id") != before["id"]
            or source.get("handoff_hash") != canonical_hash(raw)
            or source.get("predecessor_revision_id") != before.get("current_revision_id")
            or source.get("predecessor_fingerprint")
            != (content_fingerprint(before["content"]) if before["content_available"] else None)
            or not batches.matches(source)
            or (downstream["status"] == "stale" and draft_bound)
        )
    # A superseded draft must never stand in for an applied manuscript.
    # Display live evidence for comparison only, without rebinding anything.
    bound = None if stale and draft_bound else downstream
    try:
        evidence = resolve_plot_handoff(
            plots, after["id"], bound["session_id"] if bound else session_id, graph=bound, blueprint=bp
        )
    except PlotError:
        if not stale:
            raise
        # A changed candidate cannot be shown as if it were still the bound one.
        evidence = {}
    if evidence.get("chapter_id") != before["id"]:
        evidence = {}
    seam_warnings = []
    planned_exit = None
    if evidence.get("source_kind") != "candidate":
        evidence.update({k: raw.get(k) for k in ("settlement_id", "blueprint_revision_id")})
        if evidence.get("chapter_id") and not evidence.get("intentional_jump") and not draft_bound:
            evidence["seam_review"], seam_warnings = _current_seam_review(plots, before, after)
            if not stale and (outgoing or evidence.get("source_kind") in ("none", "blueprint")):
                planned_exit = _planned_exit(upstream)
    return evidence, *_compare(before, after, downstream, evidence, stale, seam_warnings, planned_exit, bp)


def _neighbor(plots, graph, doc, current, viewer, *, previous, item=None, batch=None):
    other = _adjacent_graph(plots, doc["id"], graph["session_id"], item, previous=previous)
    scenes = _preview(other)
    if previous:
        evidence, rows, warnings, state = _seam(plots, doc, current, graph, viewer, upstream=other)
        source = evidence.get("source_kind", "none")
        exit_state = evidence.get("exit_state", {})
        summary = (
            exit_state.get("hook")
            or (evidence.get("excerpt") or "")[-100:]
            or exit_state.get("location")
            or exit_state.get("time_anchor")
        )
        if scenes and (source == "none" or (evidence.get("auto_check") or {}).get("before") == "plot"):
            source, summary = "plot", scenes[-1]["summary"] or scenes[-1]["title"]
    else:
        evidence, rows, warnings, state = _seam(plots, current, doc, other, viewer, upstream=graph, outgoing=True)
        if scenes and other["status"] != "applied" and (evidence.get("auto_check") or {}).get("after") != "document":
            source, summary = "plot", scenes[0]["title"]
        elif doc["content_available"] and seam_body(doc["content"], doc["title"]):
            source, summary = "document", doc["content"].strip()[:100]
        elif evidence.get("entry_summary"):
            source, summary = "blueprint", evidence["entry_summary"]
        else:
            source, summary = "none", ""
    blocked = ""
    if not previous and not other and batch and item:
        if batch["status"] == "paused":
            blocked = "请先恢复连写。"
        elif batch["status"] != "active" or batch["current_chapter_id"] != doc["id"]:
            blocked = "请先完成队列中的前一章。"
    return {
        "chapter_id": doc["id"],
        "title": doc["title"],
        "graph_id": other["id"] if other else None,
        "revision": other["revision"] if other else None,
        "scenes": scenes,
        "source": source,
        "summary": _text(summary),
        "state": state,
        "auto_check": evidence.get("auto_check"),
        "seam_review": evidence.get("seam_review") or dict(_UNCHECKED),
        "settlement_stale": bool(evidence.get("settlement_stale")),
        "plan_issue_count": evidence.get("plan_issue_count", 0),
        "warnings": warnings,
        "rows": rows,
        "can_plan": not (previous or other or blocked),
        "blocked_reason": blocked,
    }


def project_neighbors(plots, graph, viewer):
    current = plots._chapter(graph["chapter_id"])
    chapters = visible_chapters(plots.store)
    by_id = {c["id"]: c for c in chapters}
    position = list(by_id).index(current["id"])
    source = graph["source"]
    batch_id = source.get("batch_id")
    batch = PlotBatchService(plots).get(batch_id) if batch_id else None
    items = (batch or {}).get("items", [])
    at = next((i for i, item in enumerate(items) if item["graph_id"] == graph["id"]), None)
    previous_item = items[at - 1] if at is not None and at > 0 else None
    next_item = items[at + 1] if at is not None and at + 1 < len(items) else None
    upstream = predecessor_snapshot(plots, current["id"], source["blueprint"], source.get("batch_dependency"))
    prev = by_id.get(upstream.get("chapter_id") or source.get("predecessor_id"))
    following = (
        by_id.get(next_item["chapter_id"])
        if next_item
        else (chapters[position + 1] if position + 1 < len(chapters) else None)
    )
    prev = plots._chapter(prev["id"]) if prev else None
    following = plots._chapter(following["id"]) if following else None
    result = {
        "project_id": plots.pid,
        "chapter_id": current["id"],
        "graph_id": graph["id"],
        "revision": graph["revision"],
        "previous": _neighbor(plots, graph, prev, current, viewer, previous=True, item=previous_item) if prev else None,
        "next": _neighbor(plots, graph, following, current, viewer, previous=False, item=next_item, batch=batch)
        if following
        else None,
    }
    reviews = chat_reviews(
        plots.store,
        viewer,
        current,
        prev if prev and result["previous"]["seam_review"]["available"] else None,
        following if following and result["next"]["seam_review"]["available"] else None,
        chapters,
    )
    for side, review in reviews.items():
        result[side]["chat_review"] = review
    return result
