"""Bound Agent operations for chapter plot planning and author-reviewed revisions."""

from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Any, Mapping

from .agent_authorization import live_authorization_mode
from .agent_child_scope import CHILD_ARTIFACT_SCOPE_KEY
from .agent_links import plot_link
from .agent_plot_handoff import check_handoff
from .agent_plot_scenes import assemble_scenes
from .agent_store import AgentConflict
from .agent_tool_contracts import AgentToolContext, _agent_idempotency_key
from .agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from .agent_tool_scope import _chapter_verdict, _record_verdict, tool_scope
from .story_canonical import canonical_hash
from .story_plot_rules import PlotError, conflict, content_of, index, validate

_NOT_FOUND = "plot_not_found: 找不到可供本任务使用的剧情图。"
_BAD_REFERENCE = (
    "plot_invalid: 请核对可见资料中的 actor_ids 和 thread_id，不要猜测 ID。"
    "分批编排可改用 scenes，actors 填准确姓名，thread 填线索标题。"
)
_NUMBER = re.compile(r"第[零〇一二两三四五六七八九十百千万0-9]+[章节回]")


def _service(ctx: AgentToolContext):
    from .story_plot import PlotService

    return PlotService(ctx.store, ctx.notes_root)


@contextmanager
def _translate_errors():
    try:
        yield
    except AgentConflict as exc:
        raise ToolRejected(f"plot_conflict: {exc}") from exc
    except PlotError as exc:
        if exc.status_code == 404:
            raise ToolRejected(_NOT_FOUND) from exc
        error = ToolArgsInvalid if exc.status_code in (400, 413, 422) else ToolRejected
        raise error(f"{exc.code}: {exc.message}") from exc


def _phase(ctx: AgentToolContext, *expected: str) -> None:
    snapshot = ctx.context_snapshot
    if (
        snapshot.get("_plot_phase") not in expected
        or snapshot.get(CHILD_ARTIFACT_SCOPE_KEY)
        or ctx.project_id != ctx.store.project_id
        or not ctx.session_id
        or not ctx.turn_id
    ):
        raise ToolRejected("plot_phase: 当前任务没有这项剧情图操作权限。")


def ensure_plot_scope(ctx: AgentToolContext, chapter_id: str, content: Mapping[str, Any], *, submitted=False) -> None:
    """Check all referenced records before exposing graph data, including the frozen route."""
    bound = ctx.context_snapshot.get("chapter_id")
    if not chapter_id or ctx.project_id != ctx.store.project_id or (bound and chapter_id != bound):
        raise ToolRejected(_NOT_FOUND)
    active = tool_scope(ctx, chapter_id=chapter_id, allow_missing_pov="scope" not in ctx.context_snapshot)
    if (
        active["purpose_applied"] == "reader_blind"
        or not ctx.store.get_chapter(chapter_id)
        or _chapter_verdict(ctx, active, chapter_id)
    ):
        raise ToolRejected(_NOT_FOUND)
    refs = set()
    for node in content["nodes"]:
        refs.update(("entity", identity) for identity in node.get("actor_ids", []))
        if node.get("thread_id"):
            refs.add(("thread", node["thread_id"]))
    if any(_record_verdict(ctx, active, kind, identity) for kind, identity in refs):
        if submitted:
            raise ToolArgsInvalid(_BAD_REFERENCE)
        raise ToolRejected(_NOT_FOUND)


def _batch_content(ctx, chapter_id, raw, graph=None):
    # Missing and inaccessible references must be indistinguishable to the planner.
    try:
        content = validate(ctx.store, raw, graph)
    except PlotError as exc:
        if exc.status_code == 404:
            raise ToolArgsInvalid(_BAD_REFERENCE) from exc
        raise
    ensure_plot_scope(ctx, chapter_id, content, submitted=True)
    return content


def explicit_plot_target(ctx: AgentToolContext) -> str | None:
    """An unbound conversation needs an unambiguous author-provided chapter reference."""
    query = re.sub(r"\s+", "", str(ctx.context_snapshot.get("_plot_query") or ""))
    if not query:
        return None
    chapters = ctx.store.list_chapters()
    explicit = {c["id"] for c in chapters if c["id"] in query}
    if explicit:
        return next(iter(explicit)) if len(explicit) == 1 else None
    numbers = [ctx.store._note_path_key(x) for x in _NUMBER.findall(query)]
    matches = set()
    for chapter in chapters:
        title = re.sub(r"\s+", "", str(chapter["title"] or ""))
        path = str(chapter["note_path"])
        if (
            (title and title in query)
            or (path and path in query)
            or any(ctx.store._note_path_key(x) in numbers for x in _NUMBER.findall(title or path))
        ):
            matches.add(chapter["id"])
    return next(iter(matches)) if len(matches) == 1 else None


def require_plot_target(ctx: AgentToolContext, chapter_id: str) -> None:
    _phase(ctx, "plan")
    bound = ctx.context_snapshot.get("chapter_id")
    if not chapter_id or chapter_id != (bound or explicit_plot_target(ctx)):
        raise ToolRejected("plot_target_required: 先请作者指明唯一的目标章节。")


def plot_blueprints(ctx: AgentToolContext, chapter_id: str, *, adopted: bool) -> dict:
    """Expose a choice, never silently resolve competing proposals by latest timestamp."""
    service = ctx.store.blueprint_service()
    page = service.drafts(f"chapter:{chapter_id}", limit=50)
    query = str(ctx.context_snapshot.get("_plot_query") or "")
    choices = []
    named = []
    current = []
    for row in page["items"]:
        if row["status"] not in ("editing", "proposed") or row["freshness"]["state"] != "fresh":
            continue
        source = row.get("source") or {}
        if source.get("session_id") == ctx.session_id and source.get("turn_id") == ctx.turn_id:
            current.append(row["id"])
        content = service.draft(row["id"])["content"]
        title = str(content.get("title") or "").strip()
        choices.append({"id": row["id"], "revision": row["revision"], "title": title, "status": row["status"]})
        if row["id"] in query or (title and f"《{title}》" in query):
            named.append(row["id"])
    selected = ""
    if len(named) == 1:
        selected = named[0]
    elif not named and len(current) == 1:
        selected = current[0]
    elif not adopted and len(choices) == 1 and not page["has_more"] and choices[0]["status"] == "proposed":
        selected = choices[0]["id"]
    result = {
        "choices": choices,
        "has_more": page["has_more"],
        "selected_id": selected,
        "selection_required": bool(not selected and (len(named) > 1 or (not adopted and choices))),
    }
    if selected:
        result["selected_content"] = service.draft(selected)["content"]
    return result


def _check_blueprint(ctx: AgentToolContext, chapter_id: str, draft_id: str) -> None:
    current = ctx.store.blueprint_service().current(f"chapter:{chapter_id}")
    adopted = current["alignment"] == "adopted"
    choices = plot_blueprints(ctx, chapter_id, adopted=adopted)
    if choices["selection_required"] or draft_id != choices["selected_id"]:
        raise ToolRejected("plot_blueprint_choice: 请先让作者指定本次使用的蓝图提案，再重新读取章节蓝图。")


def _graph(ctx: AgentToolContext, graph_id: str) -> dict[str, Any]:
    _phase(ctx, "plan", "edit")
    plan = ctx.context_snapshot["_plot_phase"] == "plan"
    if not plan and graph_id != ctx.context_snapshot.get("_plot_graph_id"):
        raise ToolRejected(_NOT_FOUND)
    with _translate_errors():
        graph = _service(ctx).get(graph_id)
    if (
        graph["project_id"] != ctx.project_id
        or graph.get("session_id") not in ("", None, ctx.session_id)
        or (plan and (graph.get("origin_turn_id") != ctx.turn_id or graph.get("session_id") != ctx.session_id))
    ):
        raise ToolRejected(_NOT_FOUND)
    ensure_plot_scope(ctx, graph["chapter_id"], graph)
    return graph


def _summary(graph: dict) -> dict[str, Any]:
    return {
        "plot_link": plot_link(graph["chapter_id"], graph_id=graph["id"]),
        "graph_id": graph["id"],
        "chapter_id": graph["chapter_id"],
        "revision": graph["revision"],
        "status": graph["status"],
        "selected_route_id": graph["selected_route_id"],
        "scene_count": len(index(graph, "routes")[graph["selected_route_id"]]["node_ids"]),
    }


def read_plot_graph(ctx: AgentToolContext, args: Any) -> dict:
    graph = _graph(ctx, args.graph_id)
    end = args.offset + args.limit
    total = max(len(graph["nodes"]), len(graph["edges"]))
    return {
        **_summary(graph),
        "title": graph["title"],
        "nodes": graph["nodes"][args.offset : end],
        "edges": graph["edges"][args.offset : end],
        "routes": graph["routes"],
        "issues": graph["issues"],
        "next_offset": end if end < total else None,
        "source": {k: graph["source"].get(k) for k in ("kind", "blueprint_revision_id", "blueprint_draft_id")},
    }


def read_plot_node(ctx: AgentToolContext, args: Any) -> dict:
    graph = _graph(ctx, args.graph_id)
    node = next((n for n in graph["nodes"] if n["id"] == args.node_id), None)
    if not node:
        raise ToolRejected("plot_node_missing: 请重读当前图。")
    return {
        **_summary(graph),
        "node": node,
        "edges": [e for e in graph["edges"] if args.node_id in (e["from"], e["to"])],
        "route_ids": [r["id"] for r in graph["routes"] if args.node_id in r["node_ids"]],
    }


def get_plot_changes(ctx: AgentToolContext, args: Any) -> dict:
    graph = _graph(ctx, args.graph_id)
    with _translate_errors():
        delta = _service(ctx).changes(graph["id"], args.since)
    if delta["revision"] != graph["revision"]:
        raise ToolRejected("plot_conflict: 请重读最新图。")
    return {
        **delta,
        "locked_node_ids": [n["id"] for n in graph["nodes"] if n["locked"]],
        "author_node_ids": [n["id"] for n in graph["nodes"] if n["modified_by"] == "author"],
    }


def validate_plot_graph(ctx: AgentToolContext, args: Any) -> dict:
    graph = _graph(ctx, args.graph_id)
    return {**_summary(graph), "check": "local_structure", "issues": graph["issues"]}


def stage_plot_graph(ctx: AgentToolContext, args: Any) -> dict:
    """One unconfirmed graph per planning turn. Subsequent batches always carry a CAS."""
    _phase(ctx, "plan")
    service = _service(ctx)
    with _translate_errors(), ctx.store.transaction(immediate=True):
        if args.graph_id:
            graph = _graph(ctx, args.graph_id)
            raw = args.content
            if args.scenes:
                base = graph
                if graph["status"] != "building":
                    conflict("编排已结束或被作者接管，请重读最新版本。")
                if args.expected_revision != graph["revision"]:
                    # Replay from the same base, never append to the prior result.
                    # stage() still checks the operation digest and version.
                    if args.expected_revision < 1 or args.expected_revision + 1 != graph["revision"]:
                        conflict(f"当前图版本为 V{graph['revision']}，请先查看变更。")
                    base = service.revision(graph["id"], args.expected_revision)
                raw = assemble_scenes(ctx, graph["chapter_id"], args.scenes, base)
            content = _batch_content(ctx, graph["chapter_id"], raw, graph)
            result = service.stage(
                args.graph_id,
                expected_revision=args.expected_revision,
                content=content,
                complete=False,
                operation_id=_agent_idempotency_key(ctx, "plot_batch"),
            )
            event = "plot_batch_saved"
        else:
            chapter_id = args.chapter_id or ctx.context_snapshot.get("chapter_id")
            require_plot_target(ctx, chapter_id)
            ensure_plot_scope(ctx, chapter_id, {"nodes": []})
            raw = assemble_scenes(ctx, chapter_id, args.scenes) if args.scenes else args.content
            content = _batch_content(ctx, chapter_id, raw)
            _check_blueprint(ctx, chapter_id, args.blueprint_draft_id)
            result = service.create(
                chapter_id=chapter_id,
                session_id=ctx.session_id,
                origin_turn_id=ctx.turn_id,
                mode=ctx.context_snapshot.get("_plot_mode") or "continue",
                blueprint_draft_id=args.blueprint_draft_id,
                content=content,
                building=True,
                operation_id="plot-start-" + canonical_hash([ctx.session_id, ctx.turn_id]),
            )
            check_handoff(ctx, graph=result)
            event = "plot_build_started"
    return {**_summary(result), "plot_event": event, "node_ids": [n["id"] for n in result["nodes"]]}


def _candidate(ctx: AgentToolContext, args: Any, *, patch: bool) -> tuple[dict, dict]:
    _phase(ctx, "edit" if patch else "plan")
    graph = _graph(ctx, args.graph_id)
    if args.expected_revision != graph["revision"] or (
        patch and args.expected_revision != ctx.context_snapshot.get("_plot_revision")
    ):
        raise ToolRejected("plot_conflict: 已保存的剧情版本变更，请重新引用最新图。")
    if not patch:
        if graph["status"] != "building" or any(i["blocking"] for i in graph["issues"]):
            raise ToolRejected("plot_not_ready: 请检查版本与结构，解决阻断项后再交审。")
        return graph, content_of(graph)
    with _translate_errors():
        content = validate(ctx.store, args.content, graph, node_ids=ctx.context_snapshot.get("_plot_node_ids"))
    ensure_plot_scope(ctx, graph["chapter_id"], content)
    return graph, content


def _preview(ctx: AgentToolContext, args: Any, *, patch: bool) -> dict:
    graph, content = _candidate(ctx, args, patch=patch)
    return {
        "operation": "propose_plot_patch" if patch else "request_plot_confirmation",
        "summary": "暂存剧情修改建议，保留当前版本" if patch else "完成本版建图并交作者审阅，尚未确认起草",
        "target": graph["id"],
        "chapter_id": graph["chapter_id"],
        "reversible": True,
        "before": content_of(graph) if patch else {"status": "building"},
        "after": content,
        "request": args.reason if patch else "review",
        "approval_baseline": {
            "target_id": graph["id"],
            "revision": graph["revision"],
            "content_hash": graph["content_hash"],
            "source_hash": canonical_hash(graph["source"]),
        },
    }


def preview_plot_patch(ctx: AgentToolContext, args: Any) -> dict:
    return _preview(ctx, args, patch=True)


def preview_plot_confirmation(ctx: AgentToolContext, args: Any) -> dict:
    return _preview(ctx, args, patch=False)


def _require_approval_channel(ctx: AgentToolContext) -> None:
    if ctx.operation_journal is None and live_authorization_mode(ctx) == "ask":
        raise ToolRejected("plot_approval_required: 当前会话缺少可核验的审批记录。")


def request_plot_confirmation(ctx: AgentToolContext, args: Any) -> dict:
    """Close the planning turn. Only the author's separate HTTP action may confirm."""
    _require_approval_channel(ctx)
    graph, content = _candidate(ctx, args, patch=False)
    with _translate_errors():
        service = _service(ctx)
        service.audit_mode = live_authorization_mode(ctx)
        service.review_requested = args.review_requested
        result = service.stage(
            graph["id"],
            expected_revision=args.expected_revision,
            content=content,
            complete=True,
            operation_id=_agent_idempotency_key(ctx, "plot_review"),
        )
    return {**_summary(result), "plot_event": "plot_review_required"}


def propose_plot_patch(ctx: AgentToolContext, args: Any) -> dict:
    _require_approval_channel(ctx)
    graph, content = _candidate(ctx, args, patch=True)
    with _translate_errors():
        result = _service(ctx).propose(
            graph["id"],
            expected_revision=args.expected_revision,
            content=content,
            reason=args.reason,
            node_ids=ctx.context_snapshot.get("_plot_node_ids"),
            operation_id=_agent_idempotency_key(ctx, "plot_proposal"),
        )
    return {**_summary(result), "plot_event": "plot_patch_ready"}
