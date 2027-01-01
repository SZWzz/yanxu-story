"""Read-only, version-bound chapter progress and model-visible evidence."""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
from typing import Any, Mapping

from .agent_plot_prose import plot_artifact_prose
from .agent_tool_contracts import AgentToolContext
from .document_store import trashed_document_paths
from .sqlite_support import open_readonly
from .story_canonical import canonical_hash
from .story_documents import ChapterDocumentAdapter, content_fingerprint
from .story_plot import ACTIVE, PlotError, PlotService
from .story_plot_batch import PlotBatchService
from .story_plot_rules import index
from .story_scope_repository import author_visible_records
from .story_state_base import StoryStateError

_STALE = "目标章节、正文或剧情版本已变化，请重新核对创作进度。"
_DENIED = "当前范围无法读取该章节的创作工作流资料。"
_WORKFLOWS = {"chapter_planning", "plot_orchestration", "chapter_drafting", "consistency_review"}
_LIMIT = 3400


def _candidate(plots: PlotService, graph: dict[str, Any]) -> dict | None:
    """Use the same verified candidate as sequential drafting, never the assistant reply."""
    if not graph["turn_id"] or not graph["artifact_id"] or not plots.store.agent_db_path.is_file():
        return None
    try:
        draft = PlotBatchService(plots)._candidate(graph)
    except (ValueError, AttributeError):
        return None
    if not draft:
        return None
    digest = content_fingerprint(draft["content"])
    with closing(open_readonly(plots.store.agent_db_path, timeout=5)) as db:
        row = db.execute(
            """SELECT a.source_manifest_json FROM agent_v2_artifacts a
               JOIN agent_v2_turns t ON t.project_id=a.project_id AND t.session_id=a.session_id AND t.id=a.turn_id
               WHERE a.project_id=? AND a.session_id=? AND a.turn_id=? AND a.artifact_id=?
               AND a.target_chapter_id=? AND a.status='staged' AND a.incomplete=0
               AND a.kind='chapter_continuation' AND a.applied_operation_id IS NULL
               AND a.content_sha256=? AND a.artifact_version=? AND a.base_fingerprint=?
               AND t.status='succeeded' AND t.chapter_id=a.target_chapter_id""",
            (plots.pid, graph["session_id"], graph["turn_id"], graph["artifact_id"], graph["chapter_id"],
             digest, draft["version"], graph["source"]["fingerprint"]),
        ).fetchone()
    if not row:
        return None
    manifest = json.loads(row[0])
    # External, author-selected source bindings require the dedicated review service.
    if (manifest.get("plot_route_id") != graph["selected_route_id"] or manifest.get("plot_workflow_source")
            or manifest.get("plot_confirmation_id") != graph["confirmation_id"]
            or manifest.get("plot_graph_id") != graph["id"] or manifest.get("plot_revision") != graph["revision"]):
        return None
    prose, _ = plot_artifact_prose({
        "content": draft["content"], "source_manifest": manifest,
        "content_sha256": digest, "artifact_version": draft["version"],
    })
    if not prose.strip():
        return None
    return {"state": "staged", "version": draft["version"], "fingerprint": digest, "content": prose}


def _plot(plots: PlotService, db: Any, session_id: str, chapter_id: str, pending: dict | None):
    # Choose the latest graph before checking the session. An older confirmation
    # must never become actionable just because a different session owns the new graph.
    row = db.execute(
        """SELECT g.id,w.session_id FROM story_plot_graphs g JOIN story_plot_workflows w
           ON g.project_id=w.project_id AND g.id=w.graph_id WHERE g.project_id=? AND g.chapter_id=?
           ORDER BY g.updated_at DESC,g.rowid DESC LIMIT 1""",
        (plots.pid, chapter_id),
    ).fetchone()
    if not row:
        return None, None
    if row["session_id"] and row["session_id"] != session_id:
        return {"status": "other_session", "confirmed": False}, None
    try:
        graph = plots.get(row["id"])
    except PlotError:
        return {"status": "unavailable", "confirmed": False}, None
    source = graph["source"]
    if source["kind"] == "proposal" and source["blueprint_draft_id"] != (pending or {}).get("id"):
        return {"status": "unavailable", "confirmed": False}, None
    actors = {("entity", actor) for node in graph["nodes"] for actor in node.get("actor_ids", [])}
    actors.update(("thread", node["thread_id"]) for node in graph["nodes"] if node.get("thread_id"))
    if not all(author_visible_records(plots.store, actors).values()):
        return {"status": "unavailable", "confirmed": False}, None
    confirmed = False
    if graph["status"] in ACTIVE:
        try:
            plots.check_confirmation(graph["id"], graph["confirmation_id"], session_id)
            confirmed = True
        except PlotError:
            pass
    facts = {
        "graph_id": graph["id"], "revision": graph["revision"], "status": graph["status"],
        "confirmed": confirmed, "route_id": graph["selected_route_id"],
        "audit_status": graph.get("audit_status", "idle"),
        "pending_changes": bool(graph["proposals"]), "blocking": any(i["blocking"] for i in graph["issues"]),
    }
    return facts, graph


def _step(current: dict, pending: dict | None, body: dict, plot: dict | None) -> str:
    if body["state"] == "present" or (plot and plot["status"] == "draft_ready" and plot["confirmed"]):
        return "review_consistency"
    if (pending or current["alignment"] not in {"empty", "adopted"}
            or current["continuity_status"]["state"] in {"predecessor_changed", "settlement_updated"}):
        return "review_chapter"
    if current["alignment"] == "empty":
        return "plan_chapter"
    if not plot or plot["status"] == "canceled":
        return "plan_plot"
    if (plot["confirmed"] and plot["status"] in {"confirmed_pending", "drafting"}
            and body["state"] == "empty" and not plot["pending_changes"] and not plot["blocking"]):
        return "draft_chapter"
    return "review_plot"


def _snapshot(store: Any, db: Any, notes_root: Path, session_id: str, chapter_id: str):
    if not chapter_id or not author_visible_records(store, [("chapter", chapter_id)]).get(("chapter", chapter_id)):
        raise StoryStateError(_DENIED)
    chapter = ChapterDocumentAdapter(notes_root, store).get(chapter_id)
    if not chapter or chapter["status"] == "archived" or chapter["note_path"] in trashed_document_paths(store):
        raise StoryStateError(_DENIED)
    scope = "chapter:" + chapter_id
    current = store.blueprint_service().current(scope)
    draft = db.execute(
        """SELECT id,revision,status,content_hash FROM story_blueprint_drafts WHERE project_id=? AND scope_key=?
           AND ((status='proposed' AND json_extract(source_json,'$.session_id')=?)
                OR (status='editing' AND origin='manual')) ORDER BY updated_at DESC,id DESC LIMIT 1""",
        (store.project_id, scope, session_id),
    ).fetchone()
    pending = dict(draft) if draft else None
    text = chapter["content"]
    state = "empty" if text.strip() in ("", "# " + chapter["title"]) else "present"
    body = {
        "state": state if chapter["content_available"] else "unavailable",
        "revision_id": chapter["current_revision_id"],
        "fingerprint": content_fingerprint(text) if chapter["content_available"] else None,
    }
    plots = PlotService(store, notes_root)
    plot, graph = _plot(plots, db, session_id, chapter_id, pending)
    candidate = None
    if plot and plot["status"] == "draft_ready" and plot["confirmed"]:
        candidate = _candidate(plots, graph)
    progress = {
        "version": 1, "chapter_id": chapter_id, "step": _step(current, pending, body, plot),
        "alignment": current["alignment"], "blueprint_revision_id": current["adopted_revision_id"],
        "pending_blueprint": pending["status"] if pending else None,
        "body": body, "plot": plot, "continuity": current["continuity_status"]["state"],
        "draft": {k: v for k, v in candidate.items() if k != "content"} if candidate else None,
    }
    progress["fingerprint"] = canonical_hash([
        store.project_id, session_id, progress, current["target_ref"], pending,
        graph and [graph["content_hash"], graph["confirmation_id"], graph.get("audit_id")],
    ])
    return progress, current, graph, text, candidate


def chapter_progress(store: Any, notes_root: Path, session_id: str, chapter_id: str) -> dict[str, Any]:
    """Return facts only. No note text, proposal text, confirmation or artifact capability."""
    with store.transaction() as db:
        return _snapshot(store, db, notes_root, session_id, chapter_id)[0]


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def _clip(value: str, budget: int, *, tail: bool = False) -> str:
    text = value[-budget:] if tail else value[:budget]
    while _size(text) > budget + 2:
        keep = len(text) // 2
        text = text[len(text) - keep:] if tail else text[:keep]
    return text


def _sample(text: str, budget: int) -> dict:
    # Leave at least one character out even for a very short note.
    window = min(budget, (len(text) - 1) // 2)
    return {
        "characters": len(text), "opening": _clip(text[:window], budget),
        "ending": _clip(text[len(text) - window:], budget, tail=True), "truncated": True,
    }


def _outline(content: dict) -> dict:
    fields = {k: content.get(k, "") for k in ("purpose", "direction", "summary", "conflict_and_emotion")}
    for key in ("goals", "outline"):
        fields[key] = " / ".join(item["text"] for item in content[key])
    selected = {key: _clip(text, 110) for key, text in fields.items() if text}
    return {**selected, "truncated": any(text != selected.get(key, "") for key, text in fields.items())}


def _route(graph: dict, beat_limit: int) -> dict | None:
    route = index(graph, "routes").get(graph["selected_route_id"])
    if not route:
        return None
    nodes = index(graph, "nodes")
    selected = [nodes[key] for key in route["node_ids"][:8] if key in nodes]
    titles = [_clip(node["title"], 48) for node in selected]
    # Preserve the title array. Each beat uses the same index, including scenes
    # without a recorded action or outcome. Never substitute a different route.
    beats = [{key: _clip(node[key], beat_limit) for key in ("action", "outcome") if node.get(key)}
             for node in selected]
    title = _clip(route["title"], 60)
    truncated = (len(selected) != len(route["node_ids"]) or title != route["title"]
                 or any(name != node["title"] or any(node[k] != v for k, v in beat.items())
                        for node, name, beat in zip(selected, titles, beats)))
    return {"title": title, "nodes": titles, "beats": beats, "truncated": truncated}


def _evidence(progress: dict, current: dict, graph: dict | None, text: str, candidate: dict | None) -> dict:
    missing = []
    plot = progress["plot"]
    body = dict(progress["body"])
    result = {
        "chapter_id": progress["chapter_id"], "fingerprint": progress["fingerprint"],
        "blueprint_revision_id": progress["blueprint_revision_id"], "alignment": progress["alignment"],
        "body": body, "plot": dict(plot) if plot else None, "missing": missing,
    }
    if current["alignment"] == "adopted":
        result["blueprint"] = _outline(current["content"])
    else:
        missing.append("adopted_blueprint")
    if progress["pending_blueprint"]:
        missing.append("blueprint_review")
    include_route = graph and plot["status"] not in {"stale", "canceled"}
    if include_route:
        if plot["status"] == "applied":
            # This flag describes a live drafting grant, not whether the author
            # confirmed the historical route. Application consumes that grant.
            result["plot"].pop("confirmed", None)
        if graph["selected_route_id"] not in index(graph, "routes"):
            missing.append("plot_route")
        if not plot["confirmed"] and plot["status"] != "applied":
            missing.append("plot_confirmation")
    else:
        missing.append("plot_" + plot["status"] if plot else "plot")
    if body["state"] != "present":
        missing.append("body_" + body["state"])
    if plot and plot["status"] == "draft_ready":
        missing.append("draft_not_applied")
        if not candidate:
            missing.append("draft_unavailable")
    for limit in (400, 240, 120, 48, 16):
        if include_route:
            result["plot"]["route"] = _route(graph, min(96, limit // 2))
        if body["state"] == "present":
            body.update(_sample(text, limit))
        if candidate:
            result["draft"] = {**progress["draft"], **_sample(candidate["content"], limit)}
        if _size(result) <= _LIMIT:
            return result
    raise StoryStateError("当前章节资料较多，请缩小读取范围。")


def _saved_ending(ctx: AgentToolContext, current: Mapping[str, Any]) -> dict[str, Any] | None:
    """Use the blueprint's predecessor identity, never the previous chat's draft."""
    from .agent_tool_scope import _chapter_verdict, tool_scope
    from .story_seam_review import seam_body

    prior = (current.get("predecessor_handoff") or {}).get("chapter_id")
    if not prior or not author_visible_records(ctx.store, [("chapter", prior)]).get(("chapter", prior)):
        return None
    scope = tool_scope(ctx, chapter_id=prior)
    if scope["filtered"] or scope["missing_viewer"] or _chapter_verdict(ctx, scope, prior):
        return None
    doc = ChapterDocumentAdapter(ctx.notes_root, ctx.store).get(prior)
    if (not doc or doc["status"] == "archived" or not doc["content_available"]
            or doc["note_path"] in trashed_document_paths(ctx.store)):
        return None
    body = seam_body(doc["content"], doc["title"])
    if not body:
        return None
    ending = _clip(body, 360, tail=True)
    return {"chapter_id": prior, "fingerprint": content_fingerprint(doc["content"]),
            "source": "saved_body", "ending": ending, "truncated": ending != body}


def prepare_workflow_chapter(ctx: AgentToolContext, guide: Mapping[str, Any], workflow: str) -> dict[str, Any]:
    """Recheck the server-owned binding and the exact evidence version before projecting any text."""
    from .story_creation_guidance import _control, _session, can_use_workflow

    snapshot = ctx.context_snapshot
    request = snapshot.get("_creation_request") or {}
    chapter = guide.get("chapter") or {}
    chapter_id = chapter.get("id")
    if (workflow not in _WORKFLOWS or not can_use_workflow(snapshot) or not chapter_id
            or ctx.project_id != ctx.store.project_id or guide.get("project_id") != ctx.project_id
            or guide.get("instance") != request.get("instance")
            or any(bound and bound != chapter_id for bound in (snapshot.get("chapter_id"), request.get("chapter_id")))):
        raise StoryStateError(_DENIED)
    required = {"read_blueprint", "read_chapter"}
    if ((chapter.get("progress") or {}).get("plot") or {}).get("graph_id"):
        required.add("read_plot_graph")
    for ceiling in (ctx.allowed_tool_names, ctx.deployable_tool_names):
        if ceiling is not None and not required.issubset(ceiling):
            raise StoryStateError(_DENIED)
    session = _session(ctx.store, ctx.session_id)
    with ctx.store.transaction() as db:
        project = ctx.store.get_project(create_if_missing=False)
        if project["is_implicit"] or project["onboarding_instance"] != guide["instance"]:
            raise StoryStateError(_STALE)
        control = _control(db, ctx.project_id, guide["instance"], ctx.session_id)
        turn_bound = (request.get("action") in {"report", "lookup"} and request.get("chapter_steps") == 1
                      and request.get("chapter_id") == snapshot.get("chapter_id") == chapter_id)
        expected = (snapshot.get("_creation_guidance") or {}).get("control") or request
        if ((not turn_bound and (control["target_chapter_id"] or session.get("chapter_id")) != chapter_id)
                or control["status"] not in {"idle", "active"}
                or control["version"] != expected.get("version")):
            raise StoryStateError(_STALE)
        data = _snapshot(ctx.store, db, ctx.notes_root, ctx.session_id, chapter_id)
        if data[0] != chapter.get("progress"):
            raise StoryStateError(_STALE)
        result = _evidence(*data)
        if workflow == "chapter_planning" and (guide.get("blueprint") or {}).get("adopted_revision_id"):
            from .agent_workflow_materials import prepare_workflow_materials

            book = prepare_workflow_materials(ctx, guide, "book_blueprint")["book"]
            # Only the adopted version informs this chapter. Pending book
            # proposals remain on their own review path.
            source = {"adopted_revision_id": book["adopted_revision_id"], "excerpt": book.get("excerpt", {})}
            if _size({**result, "book": source}) <= _LIMIT:
                result["book"] = source
            else:
                result["missing"].append("book_excerpt")
                if _size(result) > _LIMIT:
                    raise StoryStateError("章节与全书资料过长，请分开核对。")
        version = snapshot.get("_workflow_context_version")
        if (type(version) is int and version == 1 and workflow == "chapter_planning"
                and result["body"]["state"] == "empty" and not result["plot"]):
            predecessor = _saved_ending(ctx, data[1])
            if predecessor and _size({**result, "predecessor": predecessor}) <= _LIMIT:
                result["predecessor"] = predecessor
        return result
