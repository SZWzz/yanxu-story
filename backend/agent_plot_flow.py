"""Host-owned chapter planning, author review and one-shot prose dispatch.

A review is a story object. Holding an Agent waiting_user checkpoint for it would
block the author's next edit in the same FIFO. Only a durable confirmation may
start a fresh prose turn. Browser context carries references, never authority.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
import logging
import os
from pathlib import Path
import re
from typing import Any, Mapping

from .agent_author_constraints import unquoted_author_text
from .agent_blueprint_intent import direct_blueprint_request
from .agent_plot_handoff import bind_handoff as bind_handoff, check_handoff
from .agent_store import AgentConflict

logger = logging.getLogger(__name__)
NUMBER = r"[零一二两三四五六七八九十百千〇0-9]+"
CHAPTER = rf"(?:第{NUMBER}(?:到第?{NUMBER})?|下(?:一|几)?|这(?:一)?|本|当前|新(?:的一)?|整|一)?章(?:节)?"
WHOLE_REWRITE = r"(?:整章重写|重写整章|重新写整章|整章重起)"
WHOLE_REWRITE_REQUEST = re.compile(
    r"(?:^|[，,。；;！!])(?:请|麻烦)?(?:你)?(?:帮我|给我)?(?:本章|这次|这一章)?"
    r"(?:我)?(?:准备|决定|直接|需要|打算|想)?(?:(?:按(?:照)?|依据|根据)(?:章节蓝图|蓝图|剧情图|章纲|大纲))?"
    rf"{WHOLE_REWRITE}(?:正文)?(?:吧)?(?![，,](?:还是|或者|或是))(?=$|[，,。；;！!]|并|然后)"
)
DRAFT_PHASES = ("draft", "rewrite")
DRAFT_READ_TOOLS = frozenset({
    "creative_workflow",
    "view_skill",
    "list_skills",
    "tool_search",
    "request_tool_capabilities",
    "read_chapter",
    "get_story_rules",
    "get_story_entity",
    "get_material_detail",
    "get_material_state_at_position",
    "get_story_time_model",
})
PLOT_EVENTS = {
    "stage_plot_graph": ("plot_build_started", "plot_batch_saved"),
    "request_plot_confirmation": ("plot_review_required",),
    "propose_plot_patch": ("plot_patch_ready",),
}


def generation_paused() -> bool:
    return os.environ.get("STORYIDE_PLOT_GENERATION_DISABLED") == "1"


def require_generation() -> None:
    if generation_paused():
        raise AgentConflict("剧情推演与章节起草已暂停。仍可手工编辑剧情图和核对已有版本。")


def plot_workflow_name(snapshot: Mapping[str, Any]) -> str:
    """Classify a host-bound formal task, never infer a phase from model arguments."""
    from .story_creation_guidance import _author_view

    phase = snapshot.get("_plot_phase")
    if (not phase or snapshot.get("_intent_task") != phase or snapshot.get("_intent_policy_version") != 1
            or snapshot.get("scope") != "author" or not _author_view(snapshot)
            or snapshot.get("goal_id") or snapshot.get("kind") == "planstep"
            or snapshot.get("recovery_continuation") or snapshot.get("_workflow_offer")
            or (snapshot.get("creative_team") or {}).get("independent_branches")):
        return ""
    if phase in ("plan", "edit") and snapshot.get("_intent_source") in ("author", "explicit"):
        return "plot_orchestration"
    if (phase in DRAFT_PHASES and snapshot.get("_intent_source") == "dispatch"
            and snapshot.get("workflow") == "continue_chapter" and snapshot.get("_plot_confirmation_id")):
        return "chapter_drafting"
    return ""


def active_plot_workflow(snapshot: Mapping[str, Any]) -> str:
    version = snapshot.get("_creative_workflow_version")
    return plot_workflow_name(snapshot) if type(version) is int and version == 1 else ""


def _request_text(text: str) -> str:
    text = re.sub(r"\s+", "", unquoted_author_text(text).lower())
    return re.sub(r'《[^《》]*》|“[^“”]*”|‘[^‘’]*’|「[^「」]*」|"[^"]*"|\x60[^\x60]*\x60', "", text)


def _trial_excerpt(text: str) -> bool:
    # A chapter number can locate a sample. A whole chapter with a length
    # target or a scene specified in a later clause still needs review.
    request = re.sub(r"(?:不|不要|不用|不必|别|勿)(?:先|再)?(?:编排|规划|设计|写|续写|起草)整章", "", text)
    if re.search(rf"整章|完整的?(?:正文|{CHAPTER})|(?:再|然后)(?:写|续写|重写|起草|生成){CHAPTER}", request):
        return False
    return bool(
        re.search(rf"(?:试写|试着写|只写|只起草).{{0,36}}(?:{NUMBER}|几百|数百)个?字", text)
        or re.search(
            r"(?:试写|试着写|先写|只写|只起草|先起草)[^，,。！？!?]{0,36}"
            r"(?:片段|节选|样稿|[这那一几]小?(?:段|场|句))",
            text,
        )
    )


def plot_intent(text: str) -> str:
    """Identify the requested product, never an approval or a tool selection."""
    text = _request_text(text)
    whole_rewrite = WHOLE_REWRITE_REQUEST.search(text)
    if not whole_rewrite:
        # Do not let a negation or a question match the generic 章重写 below.
        text = re.sub(WHOLE_REWRITE, "", text)
    if _trial_excerpt(text):
        return ""
    text = re.sub(r"(写|起草|生成|完成|创作)(?:一下|好|完整的?|完)(?=第|本|这|下|一|新|当前)", r"\1", text)
    if re.search(rf"(?:不|不要|不用|暂不|别|禁止|取消)(?:再|继续)?(?:续写|写|重写|生成|起草|完成){CHAPTER}", text):
        return ""
    if re.search(
        r"怎么写|如何写|能否|不(?:要|用)?(?:生成|写|起草|续写)正文|不要写|只(?:分析|讨论|做|看)|这句|这一段|这段|选区|润色|校对",
        text,
    ):
        return ""
    # A separate clause about the adjacent opening or ending is a constraint,
    # not a request to replace only an excerpt of the current chapter.
    if whole_rewrite and not direct_blueprint_request(text):
        return "rewrite"
    if re.search(rf"章(?:节)?的?(?:开篇|开头|首段|结尾|结尾段|第{NUMBER}(?:段|句|场))", text):
        return ""
    outline = r"(?:章纲|章(?:节)?的?(?:剧情)?(?:细纲|大纲|蓝图|摘要|提纲|简介|总结|标题|概述|梗概|章纲))"
    if re.search(outline, text) and not re.search(
        rf"(?:起草|生成|续写|撰写|写|完成)(?:{CHAPTER}的?)?正文|{outline}.*(?:再|然后)(?:续写|写|起草|生成){CHAPTER}",
        text,
    ):
        return ""
    if re.search(
        rf"(重写|改写|重做|重新写){CHAPTER}|{CHAPTER}(?:剧情|正文)?(?:全部|整体|重新)?重写|rewrite(?:the)?chapter", text
    ):
        return "rewrite"
    if re.search(
        rf"(?:续写|接写|写|生成|起草|创作|补全|完成|写好){CHAPTER}|"
        r"(?:续写|起草|生成|撰写|写|完成)(?:本章|章节|本章的|这一章的)?正文|"
        r"(?:写章|续写|接着写|继续写|往下写|接着往下写)[。！!]*$|"
        r"(?:write|draft|continue)(?:the|this|next)?chapter",
        text,
    ):
        return "continue"
    return ""


def plot_store(host: Any, project_id: str) -> Any:
    from .story_plot import PlotService

    return PlotService(host.store_provider(project_id), Path(host.notes_root_provider(project_id)))


def _valid_ref(ref: Any) -> bool:
    return (
        isinstance(ref, dict)
        and set(ref) <= {"graph_id", "revision", "node_ids"}
        and isinstance(ref.get("graph_id"), str)
        and 0 < len(ref["graph_id"]) <= 160
        and type(ref.get("revision")) is int
        and ref["revision"] >= 0
        and isinstance(ref.get("node_ids", []), list)
        and len(ref.get("node_ids", [])) <= 64
        and all(isinstance(n, str) and 0 < len(n) <= 160 for n in ref.get("node_ids", []))
        and len(set(ref.get("node_ids", []))) == len(ref.get("node_ids", []))
    )


class PlotDraftReady(AgentConflict):
    """The author needs the existing review card, not another model turn."""

    code = "plot_draft_ready"
    message = "草稿已生成，请在草稿卡上确认写入。"


def _acknowledges_draft(prompt: str) -> bool:
    version = r"(?:这版|这个版本|这一版)"
    return bool(re.fullmatch(
        rf"(?:好(?:的)?[，,]?)?(?:{version}?可以|确认{version}?|"
        rf"(?:请)?(?:直接|确认)?(?:应用|采用|写入)(?:{version}(?:草稿)?|草稿|正文))[。！!]*",
        re.sub(r"\s+", "", prompt),
    ))


def _author_source(host, project_id, chapter_id, ref):
    return _resolve_author_source(host.store_provider(project_id), host.notes_root_provider(project_id), chapter_id, ref)


def _resolve_author_source(store, notes_root, chapter_id, ref):
    """Resolve the author's exact choice. The browser holds only a versioned reference."""
    from .story_workflow_sources import WorkflowSourceError, freeze_workflow_source

    if not isinstance(ref, Mapping) or ref.get("kind") not in ("outline_draft", "blueprint_draft"):
        raise AgentConflict("请选择用于编排的章节蓝图或提纲。")
    if not chapter_id or ref.get("chapter_id") != chapter_id:
        raise AgentConflict("选定的编排来源与目标章节不符。")
    try:
        snapshot = freeze_workflow_source(store, notes_root, ref)
    except (WorkflowSourceError, KeyError, ValueError) as exc:
        raise AgentConflict("选定的编排来源不可用或已过期，请重新选择。") from exc
    binding = {
        "kind": snapshot["source_kind"],
        "id": snapshot["source_id"],
        "hash": snapshot["source_hash"],
    }
    return binding, snapshot


def _origin_ref(agent_store, graph):
    if not graph.get("origin_turn_id"):
        return None
    origin = agent_store and agent_store.get_turn(graph["origin_turn_id"])
    if not origin or origin["session_id"] != graph["session_id"]:
        raise AgentConflict("剧情图的原编排任务已不可用。")
    return (origin.get("context") or {}).get("author_workflow_source")


def _origin_binding(host, project_id, graph):
    ref = _origin_ref(host._store(project_id), graph)
    return _author_source(host, project_id, graph["chapter_id"], ref)[0] if ref else None


_EDIT_GRAPH = re.compile(r"重(?:新)?(?:推演|推算|推敲|推)|改(?:动|一下)?(?:剧情图|走向图|节点)")
_NEGATED_GRAPH = re.compile(r"(?:不|别|勿|禁止|取消)(?:要|必|用|准)?(?:再|继续)?(?:" + _EDIT_GRAPH.pattern + ")")


def _implicit_edit(prompt: str) -> bool:
    text = _request_text(prompt)
    return bool(_EDIT_GRAPH.search(text) and not _NEGATED_GRAPH.search(text))


def workflow_offer(prompt: str, context: Mapping[str, Any]) -> str:
    """Guard the gap between considering a task and actually requesting one."""
    if (context.get("workflow") or context.get("plot_ref") or context.get("author_workflow_source")
            or context.get("_plot_range") or context.get("recovery_continuation")):
        return ""
    text = _request_text(prompt)
    if not re.search(r"如果|假设|假如|倘若|能否|是否|能不能|要不要|该不该|可不可以|会不会|考虑|先聊|讨论|怎么|如何|你觉得|[?？]", text):
        return ""
    if re.search(rf"连写|连续写|{NUMBER}章?(?:写)?(?:到|至|[-~–—])第?{NUMBER}章", text):
        return "choose_range"
    if re.search(r"重(?:新)?(?:推演|推算|推敲|推)|剧情图|走向图|改节点", text):
        return "choose_plot"
    if re.search(rf"(?:写|起草|生成|创作|完成)(?:{CHAPTER}|正文)|整章重写", text):
        return "choose_chapter"
    return ""


def intent_binding(prompt: str, context: Mapping[str, Any], *, store, notes_root, session_id) -> dict[str, Any]:
    """Read-only preview/admission contract, before any graph or queue effect."""
    mode = planning_mode(prompt, context)
    offer = workflow_offer(prompt, context)
    graph = context.get("plot_ref")
    chapter = context.get("chapter_id")
    if not graph and not offer and chapter and not context.get("workflow") and _implicit_edit(prompt):
        from .story_plot import PlotService
        pending = [row for row in PlotService(store, Path(notes_root)).list_session(session_id)
                   if row["status"] == "review" and row["chapter_id"] == chapter]
        if len(pending) == 1:
            graph = {"graph_id": pending[0]["id"], "revision": pending[0]["revision"]}
    task = "edit" if graph else ("plan" if mode else context.get("workflow") or "chat")
    return {"version": 1, "task": task, "mode": mode,
            "chapter_ids": list(context.get("_plot_range") or ()),
            "handoff": offer, "graph": graph}


def bind_plot_request(host, project_id, session_id, chapter_id, prompt, context, internal):
    """Called after resolving the target, before persisting any turn."""
    if internal is not None:
        graph_id, confirmation_id = internal
        graph = plot_store(host, project_id).check_confirmation(graph_id, confirmation_id, session_id)
        if graph["chapter_id"] != chapter_id:
            raise AgentConflict("确认的剧情与目标章节不符。")
        if source := _origin_binding(host, project_id, graph):
            context["_plot_workflow_source"] = source
        require_generation()
        context.update(
            _plot_phase="rewrite" if graph["mode"] == "rewrite" else "draft",
            _plot_graph_id=graph_id,
            _plot_confirmation_id=confirmation_id,
            _plot_revision=graph["revision"],
            _plot_route_id=graph["selected_route_id"],
            _plot_mode=graph["mode"],
        )
        return
    ref = context.get("plot_ref")
    team = context.get("creative_team")
    if isinstance(team, Mapping) and team.get("independent_branches"):
        if (ref is not None or context.get("workflow") or context.get("author_workflow_source")
                or planning_mode(prompt, context) or direct_blueprint_request(_request_text(prompt))):
            raise AgentConflict("独立推演只比较备选。请移除起草或改图引用，将正式生成另发一条。")
        # Even “重新推演” only previews alternatives. Never reopen a pending graph for editing.
        return
    if direct_blueprint_request(_request_text(prompt)) and (
        ref is not None or context.get("workflow") == "continue_chapter"
    ):
        raise AgentConflict("当前选择了剧情图或整章起草。请移除引用并切回普通对话，再生成大纲或蓝图。")
    if ref is not None:
        require_generation()
        if not _valid_ref(ref):
            raise ValueError("剧情图引用无效。")
        graph = plot_store(host, project_id).get(ref["graph_id"])
        if graph["chapter_id"] != chapter_id or graph.get("session_id") not in (session_id, "", None):
            raise AgentConflict("请在当前章节和原任务中编辑这张图。")
        if graph["revision"] != ref["revision"] or not set(ref.get("node_ids", [])).issubset(
            set(selected_content(graph)["route"]["node_ids"])
        ):
            raise AgentConflict("剧情图或选中的节点已变更，请刷新并重新引用。")
        if graph["status"] == "draft_ready" and graph.get("artifact_id") and _acknowledges_draft(prompt):
            # The graph may still say draft_ready after the author discarded the draft.
            artifact = host._store(project_id).get_artifact(graph["artifact_id"], session_id=session_id)
            if artifact and artifact["applicable"] and artifact["target_chapter_id"] == chapter_id:
                raise PlotDraftReady(PlotDraftReady.message)
        context.update(
            _plot_phase="edit",
            _plot_graph_id=graph["id"],
            _plot_revision=graph["revision"],
            _plot_node_ids=ref.get("node_ids", []),
        )
        return
    workflow = context.get("workflow")
    if workflow and workflow != "continue_chapter":
        return
    if not chapter_id and (context.get("target_selection") or {}).get("kind") == "document":
        return
    if offer := workflow_offer(prompt, context):
        context["_workflow_offer"] = offer
        return
    acknowledgement = re.fullmatch(
        r"(?:好[的]?[，,]?)?(?:继续|可以|确认(?:本版|这版|走向)?|开始(?:起草|写正文)吧?)[。！!]*",
        re.sub(r"\s+", "", prompt),
    )
    if acknowledgement or (not workflow and _implicit_edit(prompt)):
        pending = [
            item
            for item in plot_store(host, project_id).list_session(session_id)
            if item["status"] == "review" and (not chapter_id or item["chapter_id"] == chapter_id)
        ]
        if pending and acknowledgement:
            raise AgentConflict("请打开对话中的剧情图，核对版本和路线后点击「确认并起草」。")
        if len(pending) == 1 and chapter_id:
            require_generation()
            graph = pending[0]
            context.update(
                _plot_phase="edit", _plot_graph_id=graph["id"], _plot_revision=graph["revision"], _plot_node_ids=[]
            )
            return
        if pending:
            raise AgentConflict("请在待审卡打开要修改的剧情图，从画布中引用后继续。")
    mode = planning_mode(prompt, context)
    if mode:
        require_generation()
        if context.get("author_workflow_source") is not None:
            _author_source(host, project_id, chapter_id, context["author_workflow_source"])
        context.update(_plot_phase="plan", _plot_mode=mode)


def planning_mode(prompt, context):
    """Use the same chapter-writing intent for context preview and turn admission."""
    workflow = context.get("workflow")
    if workflow_offer(prompt, context):
        return ""
    if workflow and workflow != "continue_chapter":
        return ""
    mode = plot_intent(prompt)
    selected = context.get("author_workflow_source")
    source_draft = isinstance(selected, Mapping) and selected.get("kind") in ("outline_draft", "blueprint_draft")
    graph_request = r"(?:生成|画|编排|设计|绘制)[^，,。!?！？]{0,32}剧情(?:走向)?图"
    request = re.sub(r"(?:不|不要|不用|不必|别|勿)(?:先|再)?" + graph_request, "", _request_text(prompt))
    if direct_blueprint_request(request) and not mode and not context.get("_plot_range"):
        return ""
    if (
        workflow == "continue_chapter"
        or context.get("_plot_range")
        or mode
        or (source_draft and re.search(r"起草|续写|写正文", request))
        or re.search(graph_request, request)
    ):
        return mode or "continue"
    return ""


def selected_content(graph: Mapping[str, Any]) -> dict:
    route = next(r for r in graph["routes"] if r["id"] == graph["selected_route_id"])
    by_id = {n["id"]: n for n in graph["nodes"]}
    ids = route["node_ids"]
    return {
        "route": route,
        "nodes": [by_id[n] for n in ids],
        "edges": [
            edge
            for edge in graph["edges"]
            if edge.get("route_id") == route["id"] and edge["from"] in ids and edge["to"] in ids
        ],
    }


def author_query(turn, interactions):
    return "\n".join(
        [
            turn["prompt"],
            *(
                str(item["decision"].get("answer") or "")
                for item in interactions
                if item.get("status") == "resolved"
                and item.get("kind") == "question"
                and isinstance(item.get("decision"), Mapping)
            ),
        ]
    )


def prepare_plot(host, project_id, session_id, context):
    """Resolve live graph data only on the server. Never cache draft text in browser input."""
    phase = context.get("_plot_phase")
    if phase:
        require_generation()
    if phase == "plan" and context.get("author_workflow_source"):
        binding, snapshot = _author_source(host, project_id, context["chapter_id"], context["author_workflow_source"])
        evidence = {
            "workflow_source": {
                **binding,
                "plan_layers": {
                    "chapter_adopted_blueprint": snapshot.get("source_blueprint"),
                    "book_plan": snapshot.get("source_book_plan"),
                    "outline": snapshot.get("source_outline"),
                },
            },
        }
        context["_plot_instruction"] = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
        return
    if phase not in (*DRAFT_PHASES, "edit"):
        return
    service = plot_store(host, project_id)
    graph_id = context["_plot_graph_id"]
    if phase == "edit":
        graph = service.get(graph_id)
    else:
        graph = service.check_confirmation(graph_id, context["_plot_confirmation_id"], session_id)
    if graph["revision"] != context["_plot_revision"] or graph["chapter_id"] != context["chapter_id"]:
        raise AgentConflict("剧情图已变化，请重新查看本章。")
    if phase == "edit":
        # The tool verifies the read scope before supplying actual node text.
        evidence = {k: graph[k] for k in ("id", "revision", "selected_route_id")}
        evidence["selected_node_ids"] = context.get("_plot_node_ids", [])
        evidence["task"] = "先读最新图与作者改动。局部重推仅提交差异，禁止提交正文。"
    else:
        bp = graph["source"].get("blueprint") or {}
        evidence = {
            "mode": graph["mode"],
            "revision": graph["revision"],
            "blueprint": {
                k: bp[k]
                for k in ("purpose", "goals", "conflict_and_emotion", "continuity", "style_override")
                if k in bp
            },
            **selected_content(graph),
        }
    context["_plot_instruction"] = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))


def plot_event(payload):
    result = payload.get("result")
    allowed = PLOT_EVENTS.get(payload.get("tool_name"), ())
    if not isinstance(result, dict) or result.get("plot_event") not in allowed or payload.get("outcome") != "success":
        return None
    if not result.get("graph_id") or not result.get("chapter_id") or type(result.get("revision")) is not int:
        return None
    return {key: result[key] for key in ("plot_event", "chapter_id", "graph_id", "revision")}


def verify_request_scope(context):
    from .agent_tool_plot import ensure_plot_scope
    from .agent_tool_scope import _chapter_verdict, tool_scope

    snap = context.context_snapshot
    evidence = json.loads(snap.get("_plot_instruction") or "{}")
    if snap.get("_plot_phase") == "plan":
        if snap.get("author_workflow_source"):
            scope = tool_scope(context, chapter_id=snap["chapter_id"])
            if scope.get("filtered") or scope.get("viewer_entity_id") or scope.get("scope") == "reader":
                raise AgentConflict("指定完整蓝图或提纲时，请使用作者视角。")
    cid = snap.get("chapter_id") or snap.get("_plot_handoff_chapter_id")
    if not cid:
        return
    ensure_plot_scope(context, cid, {"nodes": evidence.get("nodes", [])})
    if prior := evidence.get("unapplied_predecessor"):
        scope = tool_scope(context, chapter_id=snap["chapter_id"])
        if scope.get("viewer_entity_id") or _chapter_verdict(context, scope, prior["chapter_id"]):
            raise AgentConflict("当前视角无法使用前章待审稿，请改用逐章应用模式。")


def checked_stream(host, ctx, stream):
    snap = ctx.context_snapshot
    planning_from_source = snap.get("_plot_phase") == "plan" and snap.get("author_workflow_source")
    if not snap.get("_plot_handoff_hash") and not planning_from_source and snap.get("_plot_phase") not in DRAFT_PHASES:
        return stream

    @functools.wraps(stream)
    async def send(*args, **kwargs):
        if planning_from_source:
            _author_source(host, ctx.project_id, snap["chapter_id"], snap["author_workflow_source"])
        elif snap.get("_plot_phase") in DRAFT_PHASES:
            validate_plot_artifact(
                host,
                ctx.project_id,
                ctx.session_id,
                {
                    "plot_graph_id": snap["_plot_graph_id"],
                    "plot_confirmation_id": snap["_plot_confirmation_id"],
                    "plot_workflow_source": snap.get("_plot_workflow_source"),
                },
            )
        check_handoff(ctx)
        verify_request_scope(ctx)
        value = stream(*args, **kwargs)
        return await value if inspect.isawaitable(value) else value

    for key in ("build_payload", "context_policy_options", "endpoint_kind", "provider", "model_name"):
        if hasattr(stream, key):
            setattr(send, key, getattr(stream, key))
    return send


def validate_plot_artifact(host, project_id, session_id, manifest):
    if not isinstance(manifest, Mapping) or not manifest.get("plot_graph_id"):
        return None
    graph = plot_store(host, project_id).check_confirmation(
        manifest["plot_graph_id"], manifest["plot_confirmation_id"], session_id
    )
    if (
        manifest.get("plot_workflow_source")
        and _origin_binding(host, project_id, graph) != manifest["plot_workflow_source"]
    ):
        raise AgentConflict("生成依据已变化，请重新选择来源。")
    return graph


def _confirmed_workflow_graph(ctx, frozen):
    from .agent_tool_outcomes import ToolRejected
    from .agent_tool_plot import _service

    snap = ctx.context_snapshot
    graph = _service(ctx).check_confirmation(snap["_plot_graph_id"], snap["_plot_confirmation_id"], ctx.session_id)
    if (graph["status"] not in ("confirmed_pending", "drafting")
            or (graph.get("turn_id") and graph["turn_id"] != ctx.turn_id)
            or graph["selected_route_id"] != snap.get("_plot_route_id")
            or graph["mode"] != snap.get("_plot_mode")
            or (snap["_plot_phase"] == "rewrite") != (graph["mode"] == "rewrite")
            or any(frozen.get(k) != v for k, v in selected_content(graph).items())):
        raise ToolRejected("确认的走向与本轮起草任务不符，请重新核对。")
    if source := snap.get("_plot_workflow_source"):
        ref = _origin_ref(ctx.agent_store, graph)
        if _resolve_author_source(ctx.store, ctx.notes_root, graph["chapter_id"], ref)[0] != source:
            raise ToolRejected("起草来源已变化，请重新核对。")
    return graph


def prepare_plot_workflow(ctx, action: str, workflow: str) -> dict[str, Any]:
    """Read only the current phase's binding. Story text stays in the checked plot contract."""
    from .agent_tool_outcomes import ToolRejected
    from .agent_tool_plot import _graph, _phase, _translate_errors

    snap = ctx.context_snapshot
    _phase(ctx, "plan", "edit", *DRAFT_PHASES)
    if (action != "prepare" or not workflow or workflow != active_plot_workflow(snap)
            or any(names is not None and "creative_workflow" not in names for names in (
                ctx.allowed_tool_names, ctx.deployable_tool_names, ctx.available_tool_names,
            ))):
        raise ToolRejected("当前任务只能准备本轮已绑定的创作步骤。")
    phase = snap["_plot_phase"]
    chapter = snap.get("chapter_id") or snap.get("_plot_handoff_chapter_id")
    if chapter and (snap.get("_plot_handoff_chapter_id") != chapter or not snap.get("_plot_handoff_hash")):
        raise ToolRejected("本轮章节承接未绑定，请重新核对。")
    evidence = {"chapter_id": chapter}
    with _translate_errors():
        require_generation()
        verify_request_scope(ctx)
        frozen = json.loads(snap.get("_plot_instruction") or "{}")
        graph = None
        if phase == "plan":
            if ref := snap.get("author_workflow_source"):
                binding, _ = _resolve_author_source(ctx.store, ctx.notes_root, chapter, ref)
                source = frozen.get("workflow_source") or {}
                if any(source.get(k) != v for k, v in binding.items()):
                    raise ToolRejected("编排来源已变化，请重新选择。")
                evidence["source_kind"] = binding["kind"]
            step = "plan_plot" if chapter else "choose_chapter"
            version = snap.get("_workflow_context_version")
            if not chapter:
                instruction = "先请作者确认唯一目标章，再按编排合同核对正文和蓝图。"
            elif type(version) is int and version == 1:
                body_read = "read_chapter({})" if snap.get("chapter_id") else "按 evidence.chapter_id 调 read_chapter"
                blueprint_args = json.dumps({"scope_key": f"chapter:{chapter}"}, separators=(",", ":"))
                instruction = (
                    f"同批用 {body_read} 和 read_blueprint({blueprint_args})。读取失败先修正，不能跳过核对。"
                    "使用已采用版不传 blueprint_draft_id，使用提案按本轮 selected_id 或新提案回执。"
                    "未建档的人物和线索只写进剧情文字，不填 actors 或 thread。"
                    "已明确的 1–4 场可一批暂存。核对回执 scene_count 和版本，正常时直接校验结构，无需重读整图。交审即停。"
                )
            else:
                instruction = (
                    "核对本章正文和蓝图，使用已采用版不传 blueprint_draft_id，不沿用历史提案编号。"
                    "未建档的人物和线索只写进剧情文字，不填 actors 或 thread。"
                    "按编排合同逐批暂存剧情图，交审即停。"
                )
        else:
            if not chapter or not snap.get("_plot_graph_id"):
                raise ToolRejected("缺少本轮绑定的章节或剧情图。")
            if phase == "edit":
                graph = _graph(ctx, snap["_plot_graph_id"])
                selection = snap.get("_plot_node_ids") or []
                if (selection != frozen.get("selected_node_ids")
                        or not set(selection).issubset(selected_content(graph)["route"]["node_ids"])):
                    raise ToolRejected("选中的剧情节点已变化，请重新引用。")
                evidence["selected_node_count"] = len(selection)
                step, instruction = "review_plot", "读取已保存图与改动，尊重选区和锁定。仅在要求重推时提出差异。"
            else:
                graph = _confirmed_workflow_graph(ctx, frozen)
                evidence.update(mode=graph["mode"], route_node_count=len(frozen["nodes"]))
                step, instruction = "draft_chapter", "只按已确认的走向和本轮写作模式交付可审阅的正文候选。"
            if (graph["chapter_id"] != chapter or graph["revision"] != snap.get("_plot_revision")
                    or graph["status"] == "stale"):
                raise ToolRejected("剧情图或章节已变化，请重新核对。")
            evidence["revision"] = graph["revision"]
        check_handoff(ctx, graph=graph)
    return {
        "workflow": workflow, "action": action, "phase": phase, "step": step, "status": "suggested",
        "checkpoint": {"handoff": "agent" if chapter else "author", "reason": step, "writes": 0},
        "instruction": instruction, "scope": "只读核对，不确认走向、不写入正文。", "evidence": evidence,
    }


def check_plot_tool(context, definition, args):
    """Restrict the actual executable batch, including dynamically discovered tools."""
    from .agent_tool_outcomes import ToolRejected

    if str(getattr(args, "draft_id", "")).startswith("plot-prose-"):
        raise ToolRejected("剧情图分段只通过绑定版本的完整成果审阅和应用。")
    snapshot = getattr(context, "context_snapshot", {})
    if not snapshot.get("_plot_phase"):
        guard_pending_chapter(context, definition.name, args)
        return
    if reason := plot_tool_rejection(snapshot, definition, args):
        raise ToolRejected(reason)


def plot_tool_rejection(snapshot, definition, args=None):
    """Share the editing rules between declaration, discovery and actual execution."""
    phase = snapshot["_plot_phase"]
    name = definition.name
    if name == "creative_workflow" and not active_plot_workflow(snapshot):
        return "本轮不支持读取创作流程。"
    if name.startswith(("delegate_", "continue_child", "send_subagent")):
        return "章节编排须在当前任务完成，不能转交其他任务。"
    if definition.access == "read" and not definition.bound_external:
        if phase in DRAFT_PHASES and name not in DRAFT_READ_TOOLS:
            return "正文只使用确认的路线及当前允许的参考资料。"
        if name in {"run_story_narrative", "create_story_narrative_run", "run_bash", "run_subagent"}:
            return "剧情编排期间不能提前生成正文。"
        return None
    if snapshot.get("write_policy") in ("no_write", "no_candidate"):
        return "当前任务不允许暂存新的剧情或正文候选。"
    allowed = {"ask_user_question", "ask_story_direction", "request_tool_capabilities", "tool_search"}
    if phase == "plan":
        allowed.update({"stage_blueprint_proposal", "stage_plot_graph", "request_plot_confirmation"})
        if name == "manage_chapter" and getattr(args, "action", "") == "create" and not getattr(args, "content", ""):
            return None
    if phase == "edit":
        allowed.add("propose_plot_patch")
    if name not in allowed:
        return "请先审阅剧情图。当前步骤不得另行生成或写入章节、资料及文件。"
    return None


def guard_pending_chapter(context, name, args):
    """A follow-up discussion or child task does not confer chapter approval."""
    from .agent_tool_outcomes import ToolRejected
    from .story_plot import PlotService

    if name not in {
        "stage_chapter_draft_segment",
        "finalize_chapter_draft",
        "write_chapter",
        "manage_chapter",
        "stage_chapter_change",
        "create_story_narrative_run",
        "run_story_narrative",
        "stage_story_draft_candidate",
        "write_file",
        "apply_patch",
    }:
        return
    if name in ("manage_chapter", "stage_chapter_change") and not getattr(args, "content", ""):
        return
    if name == "create_story_narrative_run" and getattr(args, "kind", "") != "draft":
        return
    if not getattr(context, "session_id", None) or not hasattr(getattr(context, "store", None), "project_id"):
        return
    plots = PlotService(context.store, context.notes_root)
    chapter_id = getattr(args, "chapter_id", "") or context.context_snapshot.get("chapter_id")
    if name in ("write_file", "apply_patch"):
        path = str(getattr(args, "path", "")).replace("\\", "/").removeprefix("./")
        chapter_id = context.store.chapter_id_by_note_path().get(path)
        if not chapter_id:
            return
    for item in plots.list_session(context.session_id):
        if item["status"] not in {"building", "review", "confirmed_pending", "drafting", "draft_ready", "stale"}:
            continue
        if not chapter_id or chapter_id == item["chapter_id"]:
            raise ToolRejected("本章尚有编排任务，请从剧情图确认，再通过成果预览应用正文。")


def _existing_dispatch(host, project_id, store, service, graph):
    """Observe both durable records. Only a never-admitted confirmation may submit."""
    sid, cid, gid = graph["session_id"], graph["confirmation_id"], graph["id"]
    request_id = f"plot-draft-{cid}"
    # Enqueue links a submission to its turn atomically. Reading the submission
    # first also covers a turn created between these two reads.
    submission = store.get_submission(sid, request_id)
    turn = store.find_turn_by_request(sid, request_id)
    if turn:
        context = turn.get("context") or {}
        if (
            context.get("_plot_confirmation_id") != cid
            or context.get("_plot_graph_id") != gid
            or context.get("_plot_phase") not in DRAFT_PHASES
            or (submission or {}).get("turn_id") not in (None, turn["id"])
        ):
            raise AgentConflict("起草请求身份冲突。")
        reconcile_plot_turn(host, project_id, turn)
    elif graph["status"] == "drafting" or graph.get("turn_id"):
        service.transition(gid, cid, "outcome_unknown")
    elif not submission:
        return None
    elif submission["status"] in ("failed", "canceled"):
        service.transition(gid, cid, "failed")
    elif submission["status"] not in ("preparing", "waiting_predecessor", "compacting"):
        # Includes an expired lease or a queued submission with a missing turn.
        service.transition(gid, cid, "outcome_unknown")
    return service.get(gid)


async def dispatch_plot(host, project_id, graph):
    """Bridge the two stores using one server-derived submission identity."""
    store = host._store(project_id)
    service = plot_store(host, project_id)
    sid = graph["session_id"]
    cid = graph["confirmation_id"]
    gid = graph["id"]
    request_id = f"plot-draft-{cid}"
    existing = _existing_dispatch(host, project_id, store, service, graph)
    if existing is not None:
        return existing
    require_generation()
    session = store.get_session(sid)
    if not session or session.get("archived"):
        raise AgentConflict("写作会话已归档或不存在。")
    graph = service.check_confirmation(gid, cid, sid)
    origin = store.get_turn(graph["origin_turn_id"]) if graph.get("origin_turn_id") else None
    if origin and origin["session_id"] != sid:
        raise AgentConflict("来源任务与当前会话不匹配。")
    original = (origin or {}).get("context") or {}
    mode = "重写整章" if graph["mode"] == "rewrite" else "起草或从已有结尾续写本章"
    prompt = f"作者已确认第 {graph['revision']} 版剧情，{mode}。只交付正文草稿，未授权写入。"
    if origin:
        prompt += "\n原写作要求（冲突的旧路线由本次确认替代）：\n" + author_query(
            origin, store.list_interactions(origin["id"])
        )
    chapter_id = graph["chapter_id"]
    context = {
        k: original[k]
        for k in (
            "knowledge_mode",
            "viewer_entity_id",
            "viewer_entity_source",
            "narration",
            "story_position_id",
            "reader_position_id",
            "write_policy",
            "excluded_source_ids",
            "source_ids",
        )
        if original.get(k)
    }
    context.update(workflow="continue_chapter", chapter_id=chapter_id, query=prompt)
    preview = await asyncio.to_thread(host.preview_context, project_id, sid, context=context)
    context.update(context_preparation_id=preview["preparation_id"], context_fingerprint=preview["fingerprint"])
    # A concurrent retry may have won admission while this preview ran. Its
    # preparation ID belongs to the original request hash and must not change.
    existing = _existing_dispatch(host, project_id, store, service, graph)
    if existing is not None:
        return existing
    try:
        submission = await host.submit_message(
            project_id,
            sid,
            request_id=request_id,
            content=prompt,
            chapter_id=chapter_id,
            context=context,
            _plot_dispatch=(gid, cid),
        )
    except asyncio.CancelledError:
        try_reconcile_turn(host, project_id, store, graph=graph)
        raise
    except Exception:
        # submit_message settles an owned lease before propagating failures.
        existing = _existing_dispatch(host, project_id, store, service, graph)
        if existing is None:
            raise
        return existing
    if submission.turn:
        reconcile_plot_turn(host, project_id, store.get_turn(submission.turn["id"]))
    return service.get(gid)


def reconcile_plot_turn(host, project_id, turn):
    context = (turn or {}).get("context") or {}
    if context.get("_plot_phase") not in DRAFT_PHASES:
        return
    service = plot_store(host, project_id)
    gid = context["_plot_graph_id"]
    cid = context["_plot_confirmation_id"]
    graph = service.get(gid)
    if graph.get("confirmation_id") != cid or graph.get("status") not in ("confirmed_pending", "drafting"):
        return
    status = turn["status"]
    artifact_id = ""
    if status == "succeeded":
        cursor = None
        while True:
            page = host._store(project_id).list_artifacts(turn["session_id"], limit=100, cursor=cursor)
            artifact_id = next(
                (
                    a["artifact_id"]
                    for a in page["artifacts"]
                    if a["turn_id"] == turn["id"]
                    and (a.get("source_manifest") or {}).get("plot_confirmation_id") == cid
                ),
                "",
            )
            cursor = page["next_cursor"]
            if artifact_id or not cursor:
                break
        status = "draft_ready" if artifact_id else "failed"
    elif status in ("queued", "running", "waiting_user"):
        status = "drafting"
    elif status != "outcome_unknown":
        status = "failed"
    service.transition(gid, cid, status, turn_id=turn["id"], artifact_id=artifact_id)


def try_reconcile_turn(host, project_id, store, turn_id=None, *, graph=None):
    try:
        if graph is not None:
            _existing_dispatch(host, project_id, store, plot_store(host, project_id), graph)
            return
        reconcile_plot_turn(host, project_id, store.get_turn(turn_id))
    except Exception:
        logger.exception("Could not reconcile plot task %s", turn_id or (graph or {}).get("id"))


async def recover_dispatches(host, project_id):
    try:
        pending = await asyncio.to_thread(plot_store(host, project_id).pending_dispatches)
    except Exception:
        logger.exception("Could not read pending plot confirmations for %s", project_id)
        return
    for graph in pending:
        try:
            if generation_paused():
                try_reconcile_turn(host, project_id, host._store(project_id), graph=graph)
            else:
                await dispatch_plot(host, project_id, graph)
        except Exception:
            logger.exception("Could not reconcile plot confirmation for %s", graph["id"])


def verify_prose(host, context, spec, text):
    """Freeze long, completed streams using the existing segment integrity checks."""
    from .agent_chapter_drafts import finalize_chapter_draft, stage_chapter_draft_segment
    from .agent_tool_schemas import MAX_CHAPTER_DRAFT_SEGMENT_CHARS, MAX_CHAPTER_DRAFT_CHARS

    manifest = spec.get("source_manifest") or {}
    pid, sid = context.project_id, context.session_id
    graph = validate_plot_artifact(host, pid, sid, manifest)
    if graph is None:
        return
    verify_request_scope(context)
    source = graph["source"]
    manifest["plot_base_revision_id"] = source["base_revision_id"]
    manifest["plot_node_ids"] = selected_content(graph)["route"]["node_ids"]
    size = MAX_CHAPTER_DRAFT_SEGMENT_CHARS
    if len(text) <= size:
        return
    if len(text) > MAX_CHAPTER_DRAFT_CHARS:
        raise AgentConflict("超过章节草稿长度上限，请拆章后重试。")
    store = context.agent_store
    keys = dict(project_id=pid, session_id=sid, draft_id="plot-prose-" + graph["confirmation_id"])
    count = (len(text) + size - 1) // size
    for i in range(count):
        stage_chapter_draft_segment(
            store,
            **keys,
            chapter_id=graph["chapter_id"],
            turn_id=context.turn_id,
            attempt_id=context.attempt_id,
            segment_index=i + 1,
            content=text[i * size : (i + 1) * size],
            current_revision_id=source["base_revision_id"] or "",
            base_content_fingerprint=source["fingerprint"],
        )
    result = finalize_chapter_draft(store, **keys, expected_segment_count=count)
    if result["content"] != text:
        raise AgentConflict("分段校验失败，已停止交付。")
    manifest.update(segment_count=count, plot_segment_id=keys["draft_id"])
    validate_plot_artifact(host, pid, sid, manifest)


def mark_applied(host, project_id, artifact):
    manifest = artifact.get("source_manifest") or {}
    if manifest.get("plot_confirmation_id"):
        plot_store(host, project_id).transition(
            manifest["plot_graph_id"],
            manifest["plot_confirmation_id"],
            "applied",
            artifact_id=artifact["artifact_id"],
            turn_id=artifact["turn_id"],
        )
        if manifest.get("plot_segment_id"):
            from .agent_chapter_drafts import mark_chapter_draft_applied

            mark_chapter_draft_applied(
                host._store(project_id),
                project_id=project_id,
                session_id=artifact["session_id"],
                draft_id=manifest["plot_segment_id"],
                operation_id=artifact["applied_operation_id"],
            )
