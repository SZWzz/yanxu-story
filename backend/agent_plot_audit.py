"""Host-owned P7 review. Children return observations, never author decisions."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from .agent_authorization import live_authorization_mode
from .agent_plot_flow import _author_source, generation_paused, plot_store
from .agent_plot_handoff import audit_handoff, audit_successor
from .agent_plot_reviewer import REVIEWER_ROLES, cancel_reviewers, reusable_review, run_reviewer as _run_reviewer
from .agent_service_environment import RunEnvironment
from .agent_store import AgentConflict
from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolRejected
from .agent_tool_plot import ensure_plot_scope
from .agent_tool_scope import _chapter_verdict, resolve_turn_scope, tool_scope
from .story_canonical import canonical_hash
from .story_plot_audit import RETRY_FAILURES
from .story_plot_audit_boundary import original_body
from .story_plot_audit_rules import parse_review, review_prompt
from .story_plot_continuity import route_scenes
from .story_state import StoryStateError

logger = logging.getLogger(__name__)
_MESSAGES = {
    "unavailable": "审查不可用，请检查会话记录、子代理权限、模型和任务额度。",
    "invalid_output": "审查结果不符合当前图的格式或范围，请重新审查。",
    "failed": "审查未完成，请检查子任务记录。",
    "timed_out": "审查超时，请检查任务记录。",
    "outcome_unknown": "审查结果未知，不会自动重试。",
    "canceled": "审查已取消或授权已变化。",
}


def _context(host, row, graph):
    """Use the same session's current limit and the original turn's actual read scope."""
    pid, sid = row["project_id"], row["session_id"]
    store = host._stores.get(pid) or host._store(pid)
    session = store.get_session(sid)
    if not session or session.get("archived") or generation_paused():
        return None
    tid = row["parent_turn_id"]
    turn = store.get_turn(tid) if tid else None
    if not turn or turn["session_id"] != sid:
        return None
    snapshot = dict(turn.get("context") or {})
    # A recovered snapshot or a batch taken over by the author can outlive a
    # failed planner. Only a new review of that graph may reuse its scope and
    # budget. Never revive generation or automatically repair a failed turn.
    if turn["status"] != "succeeded" and not (
        turn["status"] == "failed"
        and row["trigger"] in ("manual", "edit")
        and graph["origin_turn_id"] == tid
        and graph["session_id"] == sid
        and graph["status"] in ("review", "draft_ready")
        and snapshot.get("_plot_phase") == "plan"
        and snapshot.get("chapter_id") == graph["chapter_id"]
    ):
        return None
    active = session.get("context") or {}
    if active.get("excluded_source_ids"):
        snapshot["excluded_source_ids"] = [*(snapshot.get("excluded_source_ids") or []), *active["excluded_source_ids"]]
    if active.get("scope") == "reader" or snapshot.get("scope") == "reader":
        return None
    if snapshot.get("chapter_id") and snapshot["chapter_id"] != graph["chapter_id"]:
        return None
    snapshot["chapter_id"] = graph["chapter_id"]
    if active.get("scope") == "pov" or active.get("viewer_entity_id"):
        now = resolve_turn_scope(store.story_store, {**active, "chapter_id": graph["chapter_id"]})
        before = resolve_turn_scope(store.story_store, snapshot)
        if now["missing_viewer"] or now["viewer_entity_id"] != before["viewer_entity_id"]:
            return None
    if any(active.get(k) and active[k] != snapshot.get(k) for k in ("story_position_id", "reader_position_id")):
        return None
    if graph["origin_turn_id"] and snapshot.get("author_workflow_source"):
        try:
            _, source = _author_source(host, pid, graph["chapter_id"], snapshot["author_workflow_source"])
        except AgentConflict:
            return None
        snapshot["_audit_outline"] = source.get("source_outline")
    ctx = AgentToolContext(
        project_id=pid,
        session_id=sid,
        turn_id=turn["id"],
        run_id="",
        attempt_id="",
        store=store.story_store,
        agent_store=store,
        notes_root=Path(host.notes_root_provider(pid)),
        context_snapshot=snapshot,
        authorization_mode=session["authorization_mode"],
    )
    env = RunEnvironment.load(store, session, ctx)
    ctx, _, _ = env.scope_tools(ctx, [], host.registry_factory)
    if "delegate_readonly_analysis" not in ctx.available_tool_names:
        return None
    mode = live_authorization_mode(ctx)
    if row["trigger"] != "manual" and (mode == "ask" or row["mode"] == "full" and mode != "full"):
        return None
    ensure_plot_scope(ctx, graph["chapter_id"], graph)
    return ctx


def _live(host, plots, row):
    if not row or row["status"] != "running" or not host._accepting:
        return None
    graph = plots.get(row["graph_id"])
    if (
        graph.get("audit_id") != row["id"]
        or graph.get("audit_status") != "running"
        or graph["revision"] != row["revision"]
        or graph["proposals"]
        or graph["session_id"]
        and graph["session_id"] != row["session_id"]
    ):
        return None
    ctx = _context(host, row, graph)
    return (ctx, graph) if ctx else None


def reviewer_allowed(host, project_id, audit_id, parent_turn_id=None):
    """Recheck at the child execution boundary, including retries and late claims."""
    try:
        plots = plot_store(host, project_id)
        row = plots.audits.get(audit_id)
        if parent_turn_id and (not row or row["parent_turn_id"] != parent_turn_id):
            return False
        state = _live(host, plots, row)
        if not state:
            return False
        ctx, graph = state
        return not row.get("successor") or bool(audit_successor(ctx, plots, graph, expected=row["successor"]))
    except Exception:
        return False


def _evidence(ctx, plots, graph):
    evidence = audit_handoff(ctx, plots, graph)
    active = tool_scope(ctx, chapter_id=graph["chapter_id"], allow_missing_pov="scope" not in ctx.context_snapshot)
    if active["filtered"] or active.get("viewer_entity_id") or active.get("missing_viewer"):
        return {}
    source = graph["source"]
    if "read_blueprint" in ctx.available_tool_names and source["blueprint"]:
        evidence["blueprint"] = source["blueprint"]
        if ctx.context_snapshot.get("_audit_outline"):
            evidence["selected_outline"] = ctx.context_snapshot["_audit_outline"]
    if "read_chapter" in ctx.available_tool_names and not _chapter_verdict(ctx, active, graph["chapter_id"]):
        if graph["status"] == "applied":
            body = original_body(plots, graph)
            if body is None:
                raise AgentConflict("原稿或剧情图依据已变化。")
            evidence["chapter_end"] = body[-1200:]
        else:
            doc = plots.documents.get(graph["chapter_id"])
            if doc and doc["content_available"]:
                evidence["chapter_end"] = doc["content"][-1200:]
    return evidence


def _advice(findings):
    # An incomplete panel cannot propose a patch, even if another reviewer succeeded.
    return [{k: v for k, v in item.items() if k != "patch"} for item in findings]


async def _resume(host, q, row, prompts, fingerprint, graph, binding):
    """No child can be charged until every reused observation has been verified."""
    if not row.get("retry_of"):
        return {}
    # A canceled or failed attempt to continue a frozen review has no new
    # findings. Follow only its own chain back to the last timed-out receipt.
    seen = {row["id"]}
    previous = row["retry_of"]
    while previous not in seen:
        seen.add(previous)
        old = q.get(previous)
        if not old or any(old[k] != row[k] for k in (
            "project_id", "graph_id", "session_id", "parent_turn_id", "revision", "scope", "roles"
        )):
            return None
        if old["status"] == "timed_out" and old.get("successor") == binding:
            break
        if old["status"] not in RETRY_FAILURES or not old.get("retry_of"):
            return None
        previous = old["retry_of"]
    else:
        return None
    progress = old.get("progress")
    if progress:
        if progress["fingerprint"] != fingerprint:
            return None
        saved = {role: [item for item in old["issues"] if item["role"] == role]
                 for role in progress["completed"] if role in prompts}
    else:
        # Older rows held only a count. An empty list alone cannot prove which
        # reviewer succeeded. Recover the validated original publication instead.
        saved = {}
        for role, prompt in prompts.items():
            result = await reusable_review(
                host, row["project_id"], row["session_id"], row["parent_turn_id"], old["id"], role, prompt
            )
            if result:
                try:
                    saved[role] = _advice(parse_review(result["text"], graph, row["scope"], role))
                except ValueError:
                    return None
    return saved if len(saved) == old["completed"] else None


async def _run_round(host, plots, row, ctx, graph):
    q = plots.audits
    pid, aid = row["project_id"], row["id"]
    evidence = _evidence(ctx, plots, graph)
    binding = None
    if route_scenes(graph)[-1]["id"] in row["scope"]:
        following = audit_successor(ctx, plots, graph)
        if following:
            opening, binding = following
            if not q.bind_successor(row, binding):
                return None
            evidence["successor_opening"] = opening
    prompts = {role: review_prompt(graph, row["scope"], role, row["roles"], evidence) for role in row["roles"]}

    fingerprint = canonical_hash({
        "prompts": prompts, "evidence": evidence,
        "excluded": ctx.context_snapshot.get("excluded_source_ids") or [],
        "tools": sorted(ctx.available_tool_names),
    })
    saved = await _resume(host, q, row, prompts, fingerprint, graph, binding)
    if saved is None:
        q.finish(aid, "stale", [])
        return None

    async def review(role, prompt):
        if role in saved:
            q.advance(aid)
            return "completed", saved[role]
        try:
            options = {"frozen": True} if row.get("retry_of") else {}
            result = await _run_reviewer(host, pid, row["session_id"], ctx.turn_id, aid, role, prompt, **options)
            status = result.get("status")
            if status != "completed":
                return (status if status in _MESSAGES else "failed"), []
            findings = parse_review(result.get("text"), graph, row["scope"], role)
            q.advance(aid)
            return "completed", findings
        except TimeoutError:
            return "timed_out", []
        except ValueError:
            return "invalid_output", []
        except Exception as exc:
            logger.warning("Plot reviewer failed (%s)", type(exc).__name__)
            return "failed", []

    results = await asyncio.gather(*(review(role, prompt) for role, prompt in prompts.items()))
    current = _live(host, plots, q.get(aid))
    if not current:
        q.finish(aid, "canceled", [], _MESSAGES["canceled"])
        return None
    if binding and not audit_successor(current[0], plots, current[1], expected=binding):
        q.finish(aid, "stale", [])
        return None
    problems = {status for status, _ in results if status != "completed"}
    findings = [issue for _, group in results for issue in group]
    if problems == {"invalid_output"}:
        rejected = [REVIEWER_ROLES[role] for role, (status, _) in zip(prompts, results) if status == "invalid_output"]
        message = "、".join(rejected) + "的结果格式或场景范围无效。"
        if findings:
            message += "其余建议仅供查看。"
        q.finish(aid, "invalid_output", _advice(findings), message)
        return None
    if problems:
        error = next(
            code for code in ("outcome_unknown", "timed_out", "unavailable", "failed", "canceled") if code in problems
        )
        if error == "timed_out":
            completed = [r for r, (state, _) in zip(prompts, results) if state == "completed"]
            timed_out = [r for r, (state, _) in zip(prompts, results) if state == "timed_out"]
            progress = {"completed": completed, "timed_out": timed_out, "fingerprint": fingerprint}
            message = "、".join(REVIEWER_ROLES[r] for r in timed_out) + "超时。"
            message += "已完成的建议仅供查看。重试只会补审未完成的部分。" if completed else "可手动重试审查。"
            q.finish(aid, error, _advice(findings), message, progress=progress)
        else:
            q.finish(aid, error, [], _MESSAGES[error])
        return None
    ctx, _ = current
    allowed = (
        live_authorization_mode(ctx) == "full"
        and (evidence.get("predecessor_handoff") or {}).get("source_kind") not in {"candidate", "blueprint", "none"}
        and ctx.context_snapshot.get("write_policy") not in {"no_write", "no_candidate"}
        and "stage_plot_graph" in ctx.available_tool_names
    )
    return q.complete(aid, findings, allow_repair=allowed)


async def run_audit(host, project_id, audit_id):
    plots = plot_store(host, project_id)
    q = plots.audits
    # The canvas becomes editable as soon as the planning tool saves its
    # receipt. The parent can still be streaming the end of the turn. Leave
    # early edits queued for after_plan rather than billing a live parent.
    pending = q.get(audit_id)
    if pending and pending["status"] == "queued" and pending["parent_turn_id"]:
        parent = host._store(project_id).get_turn(pending["parent_turn_id"])
        if parent and parent["status"] in ("queued", "running", "waiting_user"):
            return
    while audit_id:
        row = q.claim(audit_id)
        if not row:
            return
        try:
            if not row["parent_turn_id"]:
                turns = host._store(project_id).list_timeline_turns(row["session_id"])
                chapter_id = plots.get(row["graph_id"])["chapter_id"]
                parent = next(
                    (
                        t
                        for t in reversed(turns)
                        if t["status"] == "succeeded"
                        and (t.get("context") or {}).get("chapter_id") in (None, "", chapter_id)
                    ),
                    None,
                )
                if not parent:
                    q.finish(audit_id, "unavailable", [], "请先在本会话完成一次与本章相关的对话，再发起审查。")
                    return
                if not q.bind_parent(audit_id, parent["id"]):
                    return
                row["parent_turn_id"] = parent["id"]
            state = _live(host, plots, row)
            if not state:
                q.finish(audit_id, "unavailable", [], _MESSAGES["unavailable"])
                return
            audit_id = await _run_round(host, plots, row, *state)
        except asyncio.CancelledError:
            q.finish(audit_id, "outcome_unknown", [], _MESSAGES["outcome_unknown"])
            raise
        except (ToolRejected, StoryStateError, AgentConflict):
            q.finish(audit_id, "unavailable", [], "当前视角无法审查这张图。")
            return
        except ValueError:
            q.finish(audit_id, "failed", [], "无法准备本次审查，请检查图的大小与内容。")
            return
        except Exception as exc:
            logger.warning("Plot review interrupted (%s)", type(exc).__name__)
            q.finish(audit_id, "outcome_unknown", [], _MESSAGES["outcome_unknown"])
            return


def schedule(host, project_id, audit_id, *, debounce=False):
    """The durable claim, not task identity, excludes duplicate dispatches."""
    if not audit_id or not host._accepting:
        return
    key = project_id, audit_id
    if key in host._plot_audit_tasks:
        return

    async def drive():
        try:
            if debounce:
                await asyncio.sleep(0.65)
            await run_audit(host, project_id, audit_id)
        except Exception as exc:
            logger.warning("Plot audit worker unavailable (%s)", type(exc).__name__)
        finally:
            host._plot_audit_tasks.pop(key, None)

    host._plot_audit_tasks[key] = asyncio.create_task(drive())


def after_plan(host, project_id, turn_id):
    for row in plot_store(host, project_id).audits.pending():
        if row["parent_turn_id"] == turn_id:
            schedule(host, project_id, row["id"])


async def recover(host, project_id):
    q = plot_store(host, project_id).audits
    for row in q.recover():
        await cancel_reviewers(host, project_id, row["session_id"], row["parent_turn_id"], row["id"])
    for row in q.pending():
        schedule(host, project_id, row["id"])


async def shutdown(host):
    tasks = list(host._plot_audit_tasks.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
