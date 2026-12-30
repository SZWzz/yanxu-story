"""Context preview/read tool adapter, separate from registry and gateway policy."""

from __future__ import annotations

import asyncio
from functools import partial
import logging
import time
from typing import Any, Callable, Mapping, TypeVar

from .agent_tool_contracts import AgentToolContext
from .agent_tool_schemas import (
    _NoArgs,
    CreateCardSetArgs,
    CreateNarrativeRunArgs,
    CreateSettingRunArgs,
    PreviewStoryContextArgs,
    OpenStoryKnowledgeArgs,
    SearchStoryArgs,
    SearchStoryContextArgs,
)
from .agent_tool_scope import _record_verdict, _scope_window, tool_scope, tool_scope as _tool_scope
from .agent_limits import bounded_value, bounded_value as _bounded
from .agent_tool_files import hidden_project_text_paths as _hidden_project_text_paths
from .agent_tool_scope_filters import _scope_filter_tree, _scope_partition
from .context_builder import build_context
from .knowledge_mount import KnowledgeMount
from .story_rule_documents import agent_visible_story_rule_content
from .story_state import StoryStateError


logger = logging.getLogger("storyide.agent")
_SLOW_CONTEXT_BUILD_SECONDS = 3.0
_T = TypeVar("_T")


async def run_in_story_executor(
    store: Any,
    fn: Callable[..., _T],
    /,
    *args: Any,
    **kwargs: Any,
) -> _T:
    """Run a blocking story-store callable on the default thread pool.

    ``run_in_executor`` intentionally does not copy ``ContextVar`` state from
    the calling thread so a SQLite connection owned by the event-loop thread
    (``check_same_thread=True``) never crosses threads. Inside the worker
    thread, open ``store.connection_scope()`` when available so the blocking
    work reuses one thread-local connection.
    """

    def _run() -> _T:
        connection_scope = getattr(store, "connection_scope", None)
        if callable(connection_scope):
            with connection_scope():
                return fn(*args, **kwargs)
        return fn(*args, **kwargs)

    return await asyncio.get_running_loop().run_in_executor(None, _run)


async def get_current_context(
    ctx: AgentToolContext,
    _args: _NoArgs,
    *,
    build_context_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    # Import lazily to keep the tool adapter independent from the harness at
    # import time while still sharing the exact runtime budget algorithm.
    from .agent_harness import context_budget_details, context_retrieval_token_budget
    from .context_builder import estimate_context_tokens

    chapter_id = str(ctx.context_snapshot.get("chapter_id") or "").strip() or None
    provider_context_window = int(
        ctx.context_snapshot.get("provider_context_window")
        or ctx.context_snapshot.get("context_window")
        or 0
    ) or None
    max_output_tokens = int(ctx.context_snapshot.get("max_output_tokens") or 0) or None
    runtime_budget = context_budget_details(
        provider_context_window,
        max_output_tokens=max_output_tokens,
    )
    retrieval_token_budget = context_retrieval_token_budget(
        provider_context_window,
        max_output_tokens=max_output_tokens,
    )
    context_char_budget = max(
        128,
        min(50_000, int(ctx.context_snapshot.get("context_char_budget") or 12_000)),
    )
    raw_selection = ctx.context_snapshot.get("selection")
    selection = (
        str(raw_selection.get("text") or "").strip()[:4_000]
        if isinstance(raw_selection, Mapping)
        else str(raw_selection or "").strip()[:4_000]
    )
    active = tool_scope(ctx, allow_missing_pov=True)
    prepared = ctx.context_snapshot.get("prepared_context_bundle")
    if isinstance(prepared, Mapping):
        prepared_scope = str(prepared.get("scope") or "").strip()
        if prepared_scope and prepared_scope != str(active.get("scope") or ""):
            # A frozen bundle is authoritative only for the scope that produced
            # it. Keep this refusal independent of source names and prose.
            raise StoryStateError("prepared context scope does not match the active scope")
        retrieval = prepared.get("retrieval")
        if (
            not prepared.get("fingerprint")
            and isinstance(retrieval, Mapping)
            and retrieval.get("status") == "not_requested"
        ):
            # Ordinary turns carry an unprepared placeholder, not a frozen bundle.
            # This explicit read is the point where scoped context may be built.
            prepared = None
    if isinstance(prepared, Mapping):
        # The host already rebuilt and validated this exact bundle before the provider
        # started. Reusing it prevents a later source edit from silently changing the
        # bytes behind the preview during the same run.
        bundle = dict(prepared)
    else:
        build_bundle = build_context_fn or build_context
        started = time.monotonic()
        bundle = await run_in_story_executor(
            ctx.store,
            build_bundle,
            ctx.notes_root,
            ctx.store,
            scene=str(ctx.context_snapshot.get("scene") or "chapter_generation"),
            chapter_id=chapter_id,
            query=str(ctx.context_snapshot.get("query") or ""),
            max_chars=context_char_budget,
            max_tokens=int(ctx.context_snapshot.get("context_token_budget") or retrieval_token_budget),
            scope=active["scope"],
            source_ids=ctx.context_snapshot.get("source_ids") or [],
            excluded_source_ids=ctx.context_snapshot.get("excluded_source_ids") or [],
            viewer_entity_id=active["viewer_entity_id"] or None,
            story_position_id=active["story_position_id"] or None,
            reader_position_id=active["reader_position_id"] or None,
            # 选段进包，而不是拼在包外：交出去的字节必须就是清单与指纹描述的那一份
            editor_selection={"text": selection} if selection else None,
        )
        elapsed_seconds = time.monotonic() - started
        if elapsed_seconds >= _SLOW_CONTEXT_BUILD_SECONDS:
            logger.warning(
                "slow get_current_context build project_id=%s elapsed_ms=%d scope=%s",
                ctx.project_id,
                int(elapsed_seconds * 1000),
                active["scope"],
            )
    model_input = str(bundle["model_input"] or "")
    return {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "fingerprint": bundle["fingerprint"],
        "model_input_fingerprint": bundle.get("model_input_fingerprint", ""),
        "preparation_id": str(bundle.get("agent_preparation_id") or bundle.get("preparation_id") or ""),
        "scope": active["scope"],
        "scope_applied": active["purpose_applied"],
        "viewer_entity_id": active["viewer_entity_id"],
        "viewer_entity_source": active["viewer_entity_source"],
        "sources": bundle["visible_sources"],
        "manifest": bounded_value(bundle.get("manifest", []), 12_000),
        "coverage_gaps": bundle.get("coverage_gaps", []),
        "model_input": model_input,
        "budget": {
            **dict(bundle["budget"] or {}),
            "context_char_budget": context_char_budget,
            "context_token_budget": retrieval_token_budget,
            "bundle_token_budget": retrieval_token_budget,
            "viewer_filter_applied": bool(bundle.get("viewer_filter_applied", False)),
            "used_tokens": estimate_context_tokens(model_input),
            "selection_chars": len(selection),
            "context_window_source": str(ctx.context_snapshot.get("context_window_source") or "unknown"),
            **runtime_budget,
        },
    }


def _arg_or_turn(args: Any, snapshot: Mapping[str, Any], field: str, default: str = "") -> str:

    """这一格是**调用方显式给的**还是模型默认值？显式给的优先，没给就回到这一趟的范围。



    为什么要用 `model_fields_set` 而不是"空串就算没给"：`scope` 的默认值是 `pov`，

    按值判断分不清"调用方说了 pov"与"调用方没说过、这一趟其实是 author 档"，

    于是快照里的 author 档永远传不进打包层（实测：作者档的包也被裁了同一刀）。

    """



    if field in getattr(args, "model_fields_set", set()):

        return str(getattr(args, field, "") or "").strip()

    return str(snapshot.get(field) or "").strip() or str(default)





def _arg_list_or_turn(args: Any, snapshot: Mapping[str, Any], field: str) -> list[Any]:

    if field in getattr(args, "model_fields_set", set()):

        value = getattr(args, field, [])

    else:

        value = snapshot.get(field, [])

    return value if isinstance(value, list) else []





def _context_bundle(
    ctx: AgentToolContext,
    args: PreviewStoryContextArgs | CreateCardSetArgs | CreateNarrativeRunArgs | CreateSettingRunArgs,
    *,
    include_context_options: bool = False,
    include_agent_working_memory_candidates: bool = True,
) -> dict[str, Any]:

    # 参数没给的那些格回到**这一趟**的范围（`#_tool_scope` 读的就是这份快照）：

    # 只读 args 时，一条 POV 生成回合里的 preview 会因为"模型没重复传视角"而整份降级成作者范围读。

    snapshot = ctx.context_snapshot or {}

    active = _tool_scope(ctx, allow_missing_pov=True)
    chapter_id = _arg_or_turn(args, snapshot, "chapter_id") or None
    if "chapter_id" in getattr(args, "model_fields_set", set()):
        requested_chapter = str(getattr(args, "chapter_id", None) or "").strip()
        active_chapter = str(snapshot.get("chapter_id") or "").strip()
        if active_chapter and requested_chapter != active_chapter:
            raise StoryStateError("context tool cannot change the turn's chapter target")
        if requested_chapter and not active_chapter and str(active.get("scope") or "") == "pov":
            raise StoryStateError("context tool cannot choose a new POV target for this turn")

    scene = _arg_or_turn(args, snapshot, "scene", "chapter_generation") or "chapter_generation"

    query = _arg_or_turn(args, snapshot, "query")

    scope = _arg_or_turn(args, snapshot, "scope", str(active.get("scope") or "author")) or str(
        active.get("scope") or "author"
    )

    max_chars = int(getattr(args, "max_chars", 12_000) or 12_000)

    tag_filters = _arg_list_or_turn(args, snapshot, "tag_filters")

    source_ids = _arg_list_or_turn(args, snapshot, "source_ids")

    excluded_source_ids = _arg_list_or_turn(args, snapshot, "excluded_source_ids")

    viewer_entity_id = _arg_or_turn(args, snapshot, "viewer_entity_id") or None
    explicit_fields = getattr(args, "model_fields_set", set())
    if "scope" in explicit_fields and scope != str(active.get("scope") or ""):
        raise StoryStateError("context tool cannot widen or change the turn's knowledge scope")
    if "viewer_entity_id" in explicit_fields and (viewer_entity_id or "") != str(
        active.get("viewer_entity_id") or ""
    ):
        raise StoryStateError("context tool cannot change the turn's POV viewer")
    for field, active_field in (
        ("story_position_id", "story_position_id"),
        ("reader_position_id", "reader_position_id"),
    ):
        if field in explicit_fields:
            requested = str(getattr(args, field, None) or "").strip()
            bound = str(active.get(active_field) or "").strip()
            if requested != bound:
                raise StoryStateError("context tool cannot change the turn's position policy")

    story_position_id = _arg_or_turn(args, snapshot, "story_position_id") or None

    reader_position_id = _arg_or_turn(args, snapshot, "reader_position_id") or story_position_id

    bundle = build_context(

        ctx.notes_root,

        ctx.store,

        scene=scene,

        chapter_id=chapter_id,

        query=query,

        tag_filters=tag_filters,

        source_ids=source_ids,

        excluded_source_ids=excluded_source_ids,

        max_chars=max_chars,

        scope=scope,

        viewer_entity_id=viewer_entity_id,

        story_position_id=story_position_id,

        reader_position_id=reader_position_id,

        include_agent_working_memory_candidates=include_agent_working_memory_candidates,
        provider_session_id=ctx.session_id,

    )

    result = {

        "fingerprint": bundle["fingerprint"],

        "model_input_fingerprint": bundle.get("model_input_fingerprint", ""),

        "manifest": bounded_value(bundle["manifest"], 12_000),

        "budget": bundle.get("budget", {}),

        "model_input": bounded_value(bundle["model_input"], max_chars),

        "scene": bundle["scene"],

        "scope": bundle["scope"],

        # 这一格必须自己说清：没筛是因为这一档不需要筛，还是因为认不出视角人物

        "viewer_entity_id": bundle.get("viewer_entity_id", ""),

        "viewer_entity_source": bundle.get("viewer_entity_source", ""),

        "viewer_filter_applied": bool(bundle.get("viewer_filter_applied", False)),

        "coverage_gaps": bundle.get("coverage_gaps", []),

    }

    if include_context_options:
        result["context_options"] = bundle.get("context_options", {})

    return result



async def _context_bundle_async(
    ctx: AgentToolContext,
    args: PreviewStoryContextArgs | CreateCardSetArgs | CreateNarrativeRunArgs | CreateSettingRunArgs,
    *,
    include_context_options: bool = False,
    include_agent_working_memory_candidates: bool = True,
) -> dict[str, Any]:
    return await run_in_story_executor(
        ctx.store,
        _context_bundle,
        ctx,
        args,
        include_context_options=include_context_options,
        include_agent_working_memory_candidates=include_agent_working_memory_candidates,
    )


async def _search_story(ctx: AgentToolContext, args: SearchStoryArgs) -> dict[str, Any]:

    active = _tool_scope(ctx)

    allowed, withheld = _scope_window(

        args.limit,

        lambda offset, size: ctx.store.search_story(args.query, limit=size, offset=offset),

        lambda page: _scope_partition(

            ctx,

            active,

            [(str(row.get("type") or ""), str(row.get("id") or ""), row) for row in page],

        ),

    )

    return {

        "project_id": ctx.project_id,

        "query": args.query,

        "scope": active,

        "results": allowed,

        # 空列表与"有但不许给你"是两件事：前者会让模型结论"故事里没有这把钥匙"

        "withheld": withheld,

    }



async def _search_story_context(ctx: AgentToolContext, args: SearchStoryContextArgs) -> dict[str, Any]:

    active = _tool_scope(ctx)

    mount = KnowledgeMount(
        store=ctx.store,
        notes_root=ctx.notes_root,
        project_id=ctx.project_id,
        scope_policy=active,
        read_capabilities={"search", "open"},
    )
    # Retrieval can synchronously wait for embedding/reranker/query-planner
    # providers. Keep the event loop free for lease renewal and cancellation.
    # run_in_executor deliberately does not copy connection-scope ContextVars:
    # a SQLite connection owned by the calling thread must not enter the worker.
    result = await asyncio.get_running_loop().run_in_executor(
        None,
        partial(
            mount.search,
            args.query,
            limit=args.limit,
            include_story_data=args.include_story_data,
            provider_session_id=ctx.session_id,
            # 排除发生在语料层，隐藏资料不会占掉返回窗口里的名额。
            exclude_paths=_hidden_project_text_paths(ctx),
        ),
    )

    filtered, withheld = _scope_filter_tree(ctx, active, result)

    filtered["scope"] = active

    # 检索那一档少了几块，也要说"是挡下的"：否则模型会把"没召回"当成"故事里没有"

    filtered["withheld"] = withheld

    return _bounded(filtered, 28_000)


async def _open_story_knowledge(ctx: AgentToolContext, args: OpenStoryKnowledgeArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    source_id = str(args.source_id or "").strip()
    if source_id.startswith("note:"):
        note_path = source_id.removeprefix("note:").replace("\\", "/")
        chapter_id = ctx.store.chapter_id_by_note_path().get(note_path)
        if chapter_id:
            withheld = _record_verdict(ctx, active, "chapter", str(chapter_id))
            if withheld is not None:
                # Do not echo the caller-supplied path or the mounted source id. The
                # explicit-open path must honor the same chapter boundary as search.
                return _bounded(
                    {
                        "status": "withheld",
                        "code": "scope",
                        "project_id": ctx.project_id,
                        "scope": active,
                        "withheld": [withheld],
                    },
                    12_000,
                )
    mount = KnowledgeMount(
        store=ctx.store,
        notes_root=ctx.notes_root,
        project_id=ctx.project_id,
        scope_policy=active,
        read_capabilities={"open"},
    )
    result = mount.open(
        source_id=args.source_id,
        expected_fingerprint=args.expected_fingerprint,
        expected_generation=args.expected_generation,
        max_bytes=args.max_bytes,
        exclude_paths=_hidden_project_text_paths(ctx),
    )
    if result.get("status") == "opened":
        filtered, withheld = _scope_filter_tree(ctx, active, [result])
        if not filtered:
            return _bounded(
                {
                    "status": "withheld",
                    "code": "scope",
                    "project_id": ctx.project_id,
                    "source_id": args.source_id,
                    "source_generation": result.get("source_generation"),
                    "scope": active,
                    "withheld": withheld,
                },
                12_000,
            )
        result = filtered[0]
        if isinstance(result.get("excerpt"), str):
            result["excerpt"] = agent_visible_story_rule_content(
                str(result.get("path") or ""), result["excerpt"]
            )
        result["withheld"] = withheld
    result["scope"] = active
    return _bounded(result, 12_000)



async def _preview_story_context(ctx: AgentToolContext, args: PreviewStoryContextArgs) -> dict[str, Any]:

    return _bounded(await _context_bundle_async(ctx, args), 32_000)
