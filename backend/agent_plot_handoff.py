"""Bind the same author-visible chapter boundary to plotting and read-only review."""

from __future__ import annotations

from dataclasses import replace
import json

from .agent_store import AgentConflict
from .agent_tool_scope import _chapter_verdict, tool_scope
from .story_canonical import canonical_hash, canonical_json
from .story_plot import PlotService
from .story_plot_audit_boundary import successor
from .story_plot_continuity import resolve_plot_handoff
from .story_plot_rules import PlotError


def _resolve(ctx, plots, *, graph=None, blueprint=None):
    chapter_id = ctx.context_snapshot.get("chapter_id") or ctx.context_snapshot["_plot_handoff_chapter_id"]
    if ctx.project_id != plots.pid or ctx.project_id != ctx.store.project_id:
        raise AgentConflict("无法核对本章承接来源。")
    try:
        return resolve_plot_handoff(plots, chapter_id, ctx.session_id, graph=graph, blueprint=blueprint)
    except PlotError as exc:
        raise AgentConflict("前章衔接来源已变化，请重新核对。") from exc


def _visible(ctx, source):
    if not source:
        return False
    cid = source["chapter_id"]
    target = ctx.context_snapshot.get("chapter_id") or ctx.context_snapshot["_plot_handoff_chapter_id"]
    scope = tool_scope(ctx, chapter_id=target, allow_missing_pov=True)
    tools = ctx.available_tool_names or frozenset()
    excluded = {s.split("#", 1)[0] for s in ctx.context_snapshot.get("excluded_source_ids") or [] if isinstance(s, str)}
    permitted = (
        "read_chapter" in tools
        and (source["source_kind"] != "blueprint" or "read_blueprint" in tools)
        and not scope["filtered"]
        and not scope["missing_viewer"]
        and not scope["viewer_entity_id"]
        and not _chapter_verdict(ctx, scope, cid)
        and f"chapter:{cid}" not in excluded
        and f"note:{(ctx.store.get_chapter(cid) or {}).get('note_path')}" not in excluded
    )
    if not permitted and source["source_kind"] == "candidate":
        raise AgentConflict("当前视角无法使用前章待审稿，请改用逐章应用模式。")
    return permitted


def _project(ctx, source, *, full=False):
    if not _visible(ctx, source):
        return {}
    boundary = dict(source)
    candidate = boundary.pop("candidate", None)
    evidence = {"predecessor_handoff": boundary}
    if candidate:
        boundary["artifact_id"] = candidate["artifact_id"]
        if full:
            evidence["unapplied_predecessor"] = candidate
    return evidence


def audit_handoff(ctx, plots, graph):
    return _project(ctx, _resolve(ctx, plots, graph=graph))


def audit_successor(ctx, plots, graph, *, expected=None):
    if ctx.project_id != plots.pid or ctx.store.project_id != plots.pid:
        return None
    return successor(
        plots, graph, expected=expected,
        visible=lambda cid: _visible(ctx, {"chapter_id": cid, "source_kind": "document"}),
    )


def _current(ctx, plots):
    snap = ctx.context_snapshot
    graph = None
    blueprint = None
    if snap.get("_plot_graph_id"):
        graph = plots.get(snap["_plot_graph_id"])
        if graph["revision"] != snap["_plot_revision"] or graph["status"] == "stale":
            raise AgentConflict("剧情图或前章承接已变化，请刷新后重新核对。")
    elif snap.get("_plot_handoff_draft_id"):
        blueprint = ctx.store.blueprint_service().draft(snap["_plot_handoff_draft_id"])["content"]
    return _resolve(ctx, plots, graph=graph, blueprint=blueprint)


def bind_handoff(ctx):
    """Run after the custom agent's tool ceiling is known and before building the system prompt."""
    from .agent_tool_plot import explicit_plot_target, plot_blueprints

    snap = dict(ctx.context_snapshot)
    cid = snap.get("chapter_id")
    if not cid and snap.get("_plot_phase") == "plan":
        # Do not change the scope of an unbound turn. Only preview the same
        # unique chapter that the graph staging tool independently resolves.
        cid = explicit_plot_target(ctx)
    if not cid or not snap.get("_plot_phase"):
        return ctx
    plots = PlotService(ctx.store, ctx.notes_root)
    snap["_plot_handoff_chapter_id"] = cid
    if snap["_plot_phase"] == "plan" and "read_blueprint" in (ctx.available_tool_names or ()):
        current = ctx.store.blueprint_service().current(f"chapter:{cid}")
        choice = plot_blueprints(ctx, cid, adopted=current["alignment"] == "adopted")
        if choice["selected_id"]:
            snap["_plot_handoff_draft_id"] = choice["selected_id"]
    ctx = replace(ctx, context_snapshot=snap)
    source = _current(ctx, plots)
    evidence = json.loads(snap.get("_plot_instruction") or "{}")
    evidence.update(_project(ctx, source, full=snap["_plot_phase"] in ("draft", "rewrite")))
    if evidence:
        snap["_plot_instruction"] = canonical_json(evidence)
    snap["_plot_handoff_hash"] = _source_hash(source)
    return replace(ctx, context_snapshot=snap)


def _source_hash(source):
    # The target's transition may be chosen in a blueprint staged during
    # planning. It cannot waive or change the upstream chapter identity.
    return canonical_hash({k: v for k, v in source.items() if k != "intentional_jump"})


def check_handoff(ctx, *, graph=None):
    """A response may arrive after a different ending has been saved. Never silently rebase."""
    snap = ctx.context_snapshot
    expected = snap.get("_plot_handoff_hash")
    if not expected:
        return
    plots = PlotService(ctx.store, ctx.notes_root)
    source = _current(ctx, plots) if graph is None else _resolve(ctx, plots, graph=graph)
    if _source_hash(source) != expected:
        raise AgentConflict("前章衔接已变化，请重新核对后再编排。")
    # At the tool boundary the current batch may hide read tools, but it
    # cannot receive new evidence here. Recheck scope before provider sends.
    if (
        graph is None
        and not _visible(ctx, source)
        and json.loads(snap.get("_plot_instruction") or "{}").get("predecessor_handoff")
    ):
        raise AgentConflict("前章承接已超出当前可见范围。")
