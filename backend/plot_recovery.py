"""Recover one rejected, complete plot snapshot into an author's empty canvas.

This local maintenance path has no provider, approval or draft dispatch. A
preview binds the exact failed call, explicit repairs and current chapter
sources. The original attempt remains failed, even after a successful import.
"""

from __future__ import annotations

from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import sqlite3

from .agent_links import plot_link
from .agent_plot_schema import is_plot_argument_error
from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from .agent_tool_plot import ensure_plot_scope, require_plot_target, stage_plot_graph
from .agent_tool_schemas import StagePlotGraphArgs
from .execution_admission import execution_admission_lock
from .sqlite_support import open_readonly
from .story_canonical import canonical_hash
from .story_plot import PlotService
from .story_plot_continuity import resolve_plot_handoff
from .story_plot_rules import index, issues, validate
from .story_state import StoryStateStore


class _ExistingStore(StoryStateStore):
    """Never bootstrap, migrate or synchronize a live vault from a repair tool."""

    def _initialize(self):
        pass


class _PreviewStore(_ExistingStore):
    def _open_connection(self):
        db = open_readonly(self.db_path)
        db.row_factory = sqlite3.Row
        return db


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _failed_call(plots, session, turn, chapter, call):
    key = (plots.pid, session, turn)
    with closing(open_readonly(plots.store.agent_db_path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = db.execute(
            """SELECT a.id, a.run_id, a.result_history_json, t.context_json, t.chapter_id
               FROM agent_v2_turns t
               JOIN agent_v2_sessions s ON s.project_id=t.project_id AND s.id=t.session_id
               JOIN agent_v2_attempts a ON a.project_id=t.project_id AND a.session_id=t.session_id
                 AND a.turn_id=t.id AND a.id=t.current_attempt_id
               WHERE t.project_id=? AND t.session_id=? AND t.id=? AND s.archived=0
                 AND t.status='failed' AND a.status='failed' AND a.cancel_requested=0""",
            key,
        ).fetchone()
        _require(row and row["chapter_id"] == chapter, "找不到指定章节的失败回合。")
        _require(
            not db.execute(
                """SELECT 1 FROM agent_v2_turns WHERE project_id=? AND session_id=?
               AND status IN ('queued','running','waiting_user')""",
                (plots.pid, session),
            ).fetchone(),
            "请在本会话已空闲时恢复。",
        )
        snapshot = json.loads(row["context_json"])
        _require(
            snapshot.get("_plot_phase") == "plan"
            and snapshot.get("scope") == "author"
            and not snapshot.get("author_workflow_source")
            and not snapshot.get("excluded_source_ids")
            and not snapshot.get("viewer_entity_id")
            and snapshot.get("write_policy") not in ("no_write", "no_candidate")
            and not (snapshot.get("tool_exposure_manifest") or {}).get("author_constraints")
            and not (snapshot.get("_agent_tool_exposure_manifest") or {}).get("author_constraints"),
            "仅可恢复作者视角、使用已采用蓝图的独立章节编排。",
        )
        ctx = AgentToolContext(
            project_id=plots.pid,
            session_id=session,
            turn_id=turn,
            run_id=row["run_id"],
            attempt_id=row["id"],
            store=plots.store,
            notes_root=plots.documents.notes_root,
            context_snapshot=snapshot,
            tool_call_id=call,
        )
        require_plot_target(ctx, chapter)
        history = json.loads(row["result_history_json"])
        matches = [
            block["arguments"]
            for message in history
            if message.get("role") == "assistant"
            for block in message.get("content", [])
            if isinstance(block, dict) and block.get("name") == "stage_plot_graph" and block.get("id") == call
        ]
        _require(len(matches) == 1, "没有唯一、完整的剧情图调用记录。")
        args = matches[0]
        _require(
            args.get("chapter_id", chapter) == chapter
            and not args.get("graph_id")
            and not args.get("blueprint_draft_id"),
            "不能用增量批次、蓝图提案或其他章节的调用恢复。",
        )
        # Event arguments may be truncated. Use events only to establish that
        # this attempt read the selected blueprint and rejected this exact call.
        blueprint = None
        for event in db.execute(
            """SELECT status,payload_json FROM agent_v2_events WHERE project_id=? AND session_id=?
               AND turn_id=? AND attempt_id=? AND type='tool_finished' ORDER BY sequence""",
            (*key, ctx.attempt_id),
        ):
            payload = json.loads(event["payload_json"])
            name = payload.get("tool_name")
            if name == "read_blueprint" and event["status"] == "succeeded":
                blueprint = payload["result"]
            if name == "stage_plot_graph" and payload.get("tool_call_id") == call:
                error = payload.get("error") or payload.get("result")
                _require(
                    event["status"] == "failed"
                    and blueprint
                    and isinstance(error, str)
                    and is_plot_argument_error(name, error),
                    "只能恢复已读取蓝图且明确因参数校验失败的编排。",
                )
                return ctx, args, blueprint
    raise ValueError("未找到对应的失败事件。")


def _source(plots, ctx, chapter, blueprint):
    source = plots._source(chapter)
    captured = ctx.context_snapshot.get("recovery_source_snapshot") or {}
    _require(
        captured.get("availability") == "captured"
        and captured.get("chapter_id") == chapter
        and captured.get("chapter_revision_id") == source["base_revision_id"]
        and captured.get("chapter_content_hash") == (plots.store.get_chapter(chapter)["content_hash"] or None)
        and captured.get("chapter_content_hash") == source["fingerprint"],
        "原回合没有有效的章源快照，或正文已变更。",
    )
    scope = f"chapter:{chapter}"
    _require(
        source["content_available"]
        and source["kind"] == blueprint.get("alignment") == "adopted"
        and blueprint.get("scope_key") == scope
        and blueprint.get("adopted_revision_id") == source["blueprint_revision_id"]
        and blueprint.get("content_hash") == source["blueprint_hash"]
        and blueprint.get("target")
        == {
            "scope_key": scope,
            "adopted_revision_id": source["blueprint_revision_id"],
            "current_content_hash": source["blueprint_hash"],
            "book_revision_id": source["book_revision_id"],
        },
        "正文不可读或蓝图版本与该次编排不一致。",
    )
    previous = blueprint.get("predecessor_handoff") or {}
    current = resolve_plot_handoff(plots, chapter, ctx.session_id)
    if current or previous.get("chapter_id"):
        _require(previous == current, "前章承接来源已变更或无法核对。")
    return source


def _repairs(args, actor):
    content = StagePlotGraphArgs.decode_plot_snapshot(args.get("content"))
    notes = {}
    for route in content.get("routes", []):
        if "notes" in route:
            text = route.pop("notes")
            _require(isinstance(text, str) and route.get("node_ids"), "无法保留路线备注。")
            notes[route["id"]] = text
            first = index(content, "nodes")[route["node_ids"][0]]
            label = f"路线「{route['title']}」备注：{text}"
            first["notes"] = "\n".join(filter(None, (first.get("notes"), label)))
    edits = {}
    for item in actor:
        before, _, after = item.partition("=")
        _require(before and after and before not in edits, "请核对 --actor [场景ID:]原人物ID=新人物ID。")
        edits[before] = after
    applied = set()
    for scene in content["nodes"]:
        actors = scene.get("actor_ids", [])
        for i, old in enumerate(actors):
            local = f"{scene['id']}:{old}"
            key = local if local in edits else old
            if key in edits:
                actors[i] = edits[key]
                applied.add(key)
    _require(applied == set(edits), "存在未命中的人物修正。")
    return StagePlotGraphArgs.model_validate({**args, "content": content}), notes


def _recover(plots, db, session, turn, chapter, call, actor, preserve_route_notes, apply):
    ctx, args, blueprint = _failed_call(plots, session, turn, chapter, call)
    _require(
        not db.execute(
            "SELECT 1 FROM story_plot_batches WHERE project_id=? AND session_id=? AND status IN ('active','paused')",
            (plots.pid, session),
        ).fetchone(),
        "连写任务中不能单独恢复一章。",
    )
    source = _source(plots, ctx, chapter, blueprint)
    original = canonical_hash(args)
    checked, notes = _repairs(args, actor)
    content = checked.content
    actors = {a: plots.store.get_entity(a) for n in content["nodes"] for a in n.get("actor_ids", [])}
    missing = sorted(k for k, v in actors.items() if not v)
    # Unknown references have no record to scope-check. Never project any
    # known name or title until visibility for the original turn is verified.
    visible = [dict(n, actor_ids=[a for a in n.get("actor_ids", []) if actors[a]]) for n in content["nodes"]]
    ensure_plot_scope(ctx, chapter, {"nodes": visible})
    _require(
        all(not v or v["kind"] == "character" and v["status"] == "active" for v in actors.values()),
        "请将出场人物修正为有效的人物资料。",
    )
    report = {
        "chapter_id": chapter,
        "actors": {k: v["name"] if v else None for k, v in actors.items()},
        "invalid_actors": missing,
        "route_notes": notes,
        "scenes": [{k: node[k] for k in ("id", "title", "actor_ids") if k in node} for node in content["nodes"]],
        "edges": len(content["edges"]),
        "routes": len(content["routes"]),
        "blueprint_revision_id": source["blueprint_revision_id"],
    }
    if missing or (notes and not preserve_route_notes):
        _require(apply is None, "请先修复人物引用并确认保留路线备注。")
        return dict(report, status="needs_repair")
    graph = validate(plots.store, content)
    findings = issues(dict(graph, status="building", source=source, proposals=[]))
    _require(not any(i["blocking"] for i in findings), "图中还有阻断问题，不能送审。")
    token = canonical_hash([plots.pid, session, turn, ctx.attempt_id, call, original, graph, source, report])
    if apply is not None:
        _require(apply == token, "预览指纹不符，请重新核对来源和修正内容。")
    receipt = "plot-recovery-" + token
    existing = plots._receipt(db, receipt)
    if existing:
        recovered = plots.get(existing["graph_id"])
        _require(recovered["revision"] == existing["revision"], "恢复后已有更新，请打开画布核对。")
    else:
        _require(not plots.list_graphs(chapter), "本章已有剧情图，未覆盖。")
        if apply is None:
            return dict(report, status="preview", fingerprint=token)
        initial = stage_plot_graph(ctx, checked)
        recovered = plots.stage(
            initial["graph_id"],
            expected_revision=initial["revision"],
            content=content,
            complete=True,
            operation_id=receipt,
        )
        _require(recovered["source"] == source and recovered["status"] == "review", "恢复期间章源已变化。")
    return {
        "status": recovered["status"],
        "graph_id": recovered["id"],
        "revision": recovered["revision"],
        "plot_link": plot_link(chapter, graph_id=recovered["id"]),
        "replayed": bool(existing),
    }


def recover_plot(
    *,
    vault,
    project,
    session,
    turn,
    chapter,
    call,
    actor=(),
    preserve_route_notes=False,
    apply=None,
    default_project_id=None,
):
    """Preview by default. Pass the preview fingerprint to atomically restore a review."""
    root = Path(vault).expanduser().resolve()
    state = root / ".storyide"
    _require(all((state / name).is_file() for name in ("story.sqlite3", "agent.sqlite3")), "找不到已有资料库。")
    store = (_PreviewStore if apply is None else _ExistingStore)(
        root, project_id=project, default_project_id=default_project_id or os.getenv("STORY_PROJECT_ID") or "default"
    )
    notes = root if project == store.default_project_id else state / "projects" / project / "notes"
    plots = PlotService(store, notes, audit_mode="ask")
    try:
        with execution_admission_lock(state) if apply is not None else nullcontext():
            with store.transaction(immediate=apply is not None) as db:
                return _recover(plots, db, session, turn, chapter, call, actor, preserve_route_notes, apply)
    except (ToolArgsInvalid, ToolRejected, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        raise ValueError("原编排证据缺失或超出当前范围。") from exc
