"""Scope-aware Story read adapters for Agent tools."""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .agent_links import (
    blueprint_link,
    canon_proposal_session_id,
    conversation_link,
    delivery_link,
)
from .agent_tool_contracts import AgentToolContext
from .agent_tool_schemas import (
    CardSetDetailArgs,
    ChapterSemanticArgs,
    CommitDiffArgs,
    CommitListArgs,
    DeliveryDetailArgs,
    DeliveryPreviewArgs,
    EntityResourcesArgs,
    GetStoryRulesArgs,
    ListAuditsArgs,
    ListCardSetsArgs,
    ListChaptersArgs,
    ListDeliveriesArgs,
    ListDraftCandidatesArgs,
    ListEntitiesArgs,
    ListFactsArgs,
    ListFindingsArgs,
    ListNarrativeRunsArgs,
    ListProposalsArgs,
    ListRelationshipsArgs,
    ListSettingCandidatesArgs,
    ListThreadsArgs,
    MaterialEntityArgs,
    MaterialSchemaArgs,
    NarrativeRunDetailArgs,
    ReadChapterArgs,
    StoryIdArgs,
    StoryReferenceArgs,
    _NoArgs,
)
from .agent_limits import bounded_value as _bounded, serialized_size
from .agent_tool_files import (
    hidden_project_text_paths as _hidden_project_text_paths,
    is_inside_hidden_path as _inside_hidden_path,
    project_skill_material_hidden as _project_skill_material_hidden,
)
from .agent_tool_scope_filters import (
    _audit_chapter_map,
    _scope_filter_diff,
    _scope_filter_tree,
    _scope_partition,
)
from .agent_tool_workspace import workspace_root as _workspace_root
from .agent_tool_scope import (
    MATERIAL_VOICE_KEYS,
    _chapter_verdict,
    _project_direct_cognitive_record,
    _record_scope_details,
    _record_verdict,
    _scope_window,
    _scrub,
    _sliced,
    _unique_withheld,
    _withheld_record,
    material_voice_allowed,
    tool_scope as _tool_scope,
)
from .story_material_candidates import load_target as _load_model_material
from .story_material_profile_schema import material_profile_schema, material_profile_values
from .story_resource_repository import RESOURCE_STATUS_LABELS
from .story_knowledge import read_story_rule_documents
from .story_narrative import NarrativeStore
from .story_review import ReviewService
from .story_semantics import SemanticError, analyze_story_document, find_story_references
from .story_state import StoryStateError
from .utils import get_note_content


_NON_ENTITY_ID_PREFIX_HINTS: tuple[tuple[str, str], ...] = (
    ("thread_", "use story thread tools instead of get_story_entity"),
    ("chapter_", "use chapter read tools (list_story_chapters/read_chapter) instead of get_story_entity"),
    ("fact_", "use story fact tools (list_story_facts/get_story_fact) instead of get_story_entity"),
    ("rel_", "use story relationship tools (list_story_relationships/get_story_relationship) instead of get_story_entity"),
)


async def _get_story_entity(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    entity = ctx.store.get_entity(args.id)
    if entity is None:
        raw_id = str(args.id or "").strip()
        for prefix, hint in _NON_ENTITY_ID_PREFIX_HINTS:
            if raw_id.startswith(prefix):
                raise StoryStateError(f"entity not found (id starts with '{prefix}'; {hint})")
        raise StoryStateError("entity not found")
    active = _tool_scope(ctx)
    blocked = _record_verdict(ctx, active, "entity", str(entity["id"]))
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "entity": _scrub(entity, keep=("id", "kind", "status")),
            "scope": active,
            "withheld": [blocked],
        }
    return {"project_id": ctx.project_id, "entity": entity, "scope": active, "withheld": []}


async def _get_material_schema(ctx: AgentToolContext, args: MaterialSchemaArgs) -> dict[str, Any]:
    """Read the bounded preset profile schema, never author-defined field schemas."""

    active = _tool_scope(ctx)
    if args.entity_id is not None:
        entity = _load_model_material(ctx.store, args.entity_id)
        blocked = _record_verdict(ctx, active, "entity", str(entity["id"]))
        if blocked is not None:
            return {"project_id": ctx.project_id, "entity_id": str(entity["id"]), "scope": active, "withheld": [blocked]}
        kind = str(entity.get("kind") or "")
        entity_id = str(entity["id"])
    else:
        kind = str(args.kind or "").strip().lower()
        entity_id = None
    schema = material_profile_schema(kind)
    if not schema["fields"]:
        raise StoryStateError("material_profile_not_supported_for_entity_kind")
    return {
        "project_id": ctx.project_id,
        **({"entity_id": entity_id} if entity_id is not None else {}),
        "kind": kind,
        "schema_revision": schema["revision_id"],
        "fields": schema["fields"],
        "scope": active,
        "withheld": [],
    }


async def _get_material_detail(ctx: AgentToolContext, args: MaterialEntityArgs) -> dict[str, Any]:
    """Read a model-eligible built-in entity and its preset profile only."""

    with ctx.store.transaction():
        entity = _load_model_material(ctx.store, args.entity_id)
        active = _tool_scope(ctx)
        blocked = _record_verdict(ctx, active, "entity", str(entity["id"]))
        if blocked is not None:
            return {
                "project_id": ctx.project_id,
                "entity_id": str(entity["id"]),
                "entity": _scrub(entity, keep=("id", "kind", "status")),
                "profile": {},
                "scope": active,
                "withheld": [blocked],
            }
        profile = material_profile_values(ctx.store, str(entity["id"]), str(entity.get("kind") or ""))
        if not MATERIAL_VOICE_KEYS.isdisjoint(profile) and not material_voice_allowed(
            ctx.store, active, ctx.context_snapshot, str(entity["id"]), ctx.context_snapshot.get("chapter_id"),
        ):
            profile = {key: value for key, value in profile.items() if key not in MATERIAL_VOICE_KEYS}
    return {
        "project_id": ctx.project_id,
        "entity_id": str(entity["id"]),
        "entity": {
            key: entity.get(key)
            for key in ("id", "kind", "name", "summary", "aliases", "status", "revision_id")
            if key in entity
        },
        "profile": profile,
        "scope": active,
        "withheld": [],
    }


async def _get_entity_resources(ctx: AgentToolContext, args: EntityResourcesArgs) -> dict[str, Any]:
    """Read an entity's dynamic resource ledger with optional chapter cutoff and POV scope filtering."""

    entity = ctx.store.get_entity(args.entity_id)
    if entity is None:
        raise StoryStateError("entity not found")
    active = _tool_scope(ctx)
    blocked = _record_verdict(ctx, active, "entity", str(entity["id"]))
    if blocked is not None:
        return {"project_id": ctx.project_id, "scope": active, "withheld": [blocked]}

    if args.up_to_chapter_id:
        if ctx.store.get_chapter(args.up_to_chapter_id) is None:
            raise StoryStateError("chapter not found")
        ch_blocked = _chapter_verdict(ctx, active, str(args.up_to_chapter_id))
        if ch_blocked is not None:
            return {"project_id": ctx.project_id, "scope": active, "withheld": [ch_blocked]}

    ledger = ctx.store.project_entity_resources(
        entity_id=str(entity["id"]),
        up_to_chapter_id=args.up_to_chapter_id,
    )
    if not active["filtered"]:
        return {**ledger, "scope": active, "withheld": []}

    withheld: list[dict[str, Any]] = []
    filtered_items: list[dict[str, Any]] = []
    for item in ledger.get("items") or []:
        visible_history: list[dict[str, Any]] = []
        for delta in item.get("history") or []:
            cid = str(delta.get("chapter_id") or "")
            if cid:
                verdict = _chapter_verdict(ctx, active, cid)
                if verdict is not None:
                    withheld.append(verdict)
                    continue
            visible_history.append(delta)
        if not visible_history:
            continue
        latest = visible_history[-1]
        status_badge = str(latest.get("status_badge") or "holding")
        filtered_items.append(
            {
                **item,
                "value_after": str(latest.get("value_after") or ""),
                "quantity_after": latest.get("quantity_after"),
                "status_badge": status_badge,
                "status_label": RESOURCE_STATUS_LABELS.get(status_badge, status_badge),
                "latest_chapter_id": str(latest.get("chapter_id") or "") or None,
                "latest_chapter_title": str(latest.get("chapter_title") or ""),
                "latest_evidence_paragraph": latest.get("evidence_paragraph"),
                "latest_note": str(latest.get("note") or ""),
                "history": visible_history,
            }
        )

    filtered_proposals: list[dict[str, Any]] = []
    for prop in ledger.get("pending_proposals") or []:
        visible_actions: list[dict[str, Any]] = []
        for action in prop.get("actions") or []:
            cid = str(action.get("chapter_id") or "")
            if cid:
                verdict = _chapter_verdict(ctx, active, cid)
                if verdict is not None:
                    withheld.append(verdict)
                    continue
            visible_actions.append(action)
        if visible_actions:
            filtered_proposals.append({**prop, "actions": visible_actions})

    scoped_items, item_withheld = _scope_filter_tree(ctx, active, filtered_items)
    scoped_proposals, proposal_withheld = _scope_filter_tree(ctx, active, filtered_proposals)
    return {
        **ledger,
        "items": scoped_items,
        "pending_proposals": scoped_proposals,
        "scope": active,
        "withheld": _unique_withheld([*withheld, *item_withheld, *proposal_withheld]),
    }


async def _get_story_relationship(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    relationship = ctx.store.get_relationship(args.id)
    if relationship is None:
        raise StoryStateError("relationship not found")
    active = _tool_scope(ctx)
    verdict = _record_scope_details(ctx, active, "relationship", str(relationship["id"]))
    if verdict is None or not verdict["allowed"]:
        return {
            "project_id": ctx.project_id,
            "relationship": _scrub(
                relationship, keep=("id", "source_entity_id", "target_entity_id", "relation_type", "status")
            ),
            "scope": active,
            "withheld": [_withheld_record(active, verdict)] if verdict is not None else [],
        }
    projected, withheld = _project_direct_cognitive_record(
        relationship, active=active, verdict=verdict, record_type="relationship"
    )
    if projected is None:
        return {
            "project_id": ctx.project_id,
            "relationship": _scrub(
                relationship, keep=("id", "source_entity_id", "target_entity_id", "relation_type", "status")
            ),
            "scope": active,
            "withheld": [withheld] if withheld else [],
        }
    return {"project_id": ctx.project_id, "relationship": projected, "scope": active, "withheld": []}


async def _get_story_fact(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    fact = ctx.store.get_fact(args.id)
    if fact is None:
        raise StoryStateError("fact not found")
    active = _tool_scope(ctx)
    verdict = _record_scope_details(ctx, active, "fact", str(fact["id"]))
    if verdict is None or not verdict["allowed"]:
        # 留 id/predicate 让模型知道"这一条被挡了"，但正文与备注一律不带
        return {
            "project_id": ctx.project_id,
            "fact": _scrub(fact, keep=("id", "subject_entity_id", "predicate", "status")),
            "scope": active,
            "withheld": [_withheld_record(active, verdict)] if verdict is not None else [],
        }
    projected, withheld = _project_direct_cognitive_record(fact, active=active, verdict=verdict, record_type="fact")
    if projected is None:
        return {
            "project_id": ctx.project_id,
            "fact": _scrub(fact, keep=("id", "subject_entity_id", "predicate", "status")),
            "scope": active,
            "withheld": [withheld] if withheld else [],
        }
    return {"project_id": ctx.project_id, "fact": projected, "scope": active, "withheld": []}


async def _get_story_thread(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    thread = ctx.store.get_thread(args.id)
    if thread is None:
        raise StoryStateError("thread not found")
    active = _tool_scope(ctx)
    verdict = _record_scope_details(ctx, active, "thread", str(thread["id"]))
    if verdict is None or not verdict["allowed"]:
        return {
            "project_id": ctx.project_id,
            "thread": _scrub(thread, keep=("id", "title", "status")),
            "scope": active,
            "withheld": [_withheld_record(active, verdict)] if verdict is not None else [],
        }
    projected, withheld = _project_direct_cognitive_record(thread, active=active, verdict=verdict, record_type="thread")
    if projected is None:
        return {
            "project_id": ctx.project_id,
            "thread": _scrub(thread, keep=("id", "title", "status")),
            "scope": active,
            "withheld": [withheld] if withheld else [],
        }
    return {"project_id": ctx.project_id, "thread": projected, "scope": active, "withheld": []}


async def _get_story_project(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    project = ctx.store.get_project(create_if_missing=False)
    if not _project_skill_material_hidden(ctx):
        return {"project_id": ctx.project_id, "project": project}
    # OPEN-028 裁成 B（`#DEV-20260927-033`）：项目行自己写的自由文本判不动 ⇒ 按 DEC-005 默认排除。
    # 只裁这一格自由文本：项目身份与结构化那几格照给，否则"没有基调"会被读成"没有这本书"。
    # 计数只在**真裁掉了字**时才报 1：空描述本来就没东西可挡，报数就成了虚报缺口。
    withheld_text = str(project.get("description") or "").strip()
    safe = dict(project)
    safe["description"] = ""
    return {
        "project_id": ctx.project_id,
        "project": safe,
        "excluded": {"project_description": int(bool(withheld_text))},
        "scope": _tool_scope(ctx),
    }


async def _get_story_rules(
    ctx: AgentToolContext,
    args: GetStoryRulesArgs | None = None,
    *,
    read_story_rule_documents_fn: Callable[..., dict[str, Any]] = read_story_rule_documents,
) -> dict[str, Any]:
    documents = read_story_rule_documents_fn(ctx.notes_root, ctx.project_id)
    if _project_skill_material_hidden(ctx):
        hidden = _hidden_project_text_paths(ctx)
        workspace = _workspace_root(ctx)
        withheld = [
            module
            for module, document in documents["documents"].items()
            if document.get("exists")
            and _inside_hidden_path(workspace / str(document.get("path") or ""), hidden)
        ]
        # 不留四行空壳：那会被读成"作者还没写规则"。报"这一趟裁掉了 N 份"，不报名字（DEC-003③/DEC-005）
        return {
            "project_id": documents["project_id"],
            "format_version": documents["format_version"],
            "documents": {},
            "summary": {},
            "excluded": {"rule_documents": len(withheld)},
            "scope": _tool_scope(ctx),
        }
    requested_raw = list(getattr(args, "modules", None) or ())
    requested: list[str] = []
    seen: set[str] = set()
    for item in requested_raw:
        key = str(item or "").strip().lower()
        if key and key not in seen:
            seen.add(key)
            requested.append(key)
    if not requested:
        return documents
    all_docs = dict(documents.get("documents") or {})
    canonical = {str(key).lower(): str(key) for key in all_docs}
    selected_docs: dict[str, Any] = {}
    unknown: list[str] = []
    for key in requested:
        actual = canonical.get(key)
        if actual is None:
            unknown.append(key)
        else:
            selected_docs[actual] = all_docs[actual]
    filtered = {
        **documents,
        "documents": selected_docs,
        "available_modules": list(all_docs.keys()),
    }
    if unknown:
        filtered["unknown_modules"] = unknown
    return filtered


async def _analyze_chapter_semantics(ctx: AgentToolContext, args: ChapterSemanticArgs) -> dict[str, Any]:
    chapter_id = args.chapter_id or str(ctx.context_snapshot.get("chapter_id") or "").strip()
    if not chapter_id:
        raise SemanticError("chapter_id is required")
    chapter = ctx.store.get_chapter(chapter_id)
    if chapter is None:
        raise SemanticError("chapter not found")
    # 抽索引读的就是那一章的正文，所以它受和 `read_chapter` 同一道闸管；
    # 挡下时连索引都不回，因为"从正文里抽出来的东西"和正文是同一段材料。
    active = _tool_scope(ctx, chapter_id=chapter_id)
    blocked = _chapter_verdict(ctx, active, chapter_id)
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "chapter_id": chapter_id,
            "scope": active,
            "withheld": [blocked],
        }
    result = analyze_story_document(
        ctx.store,
        chapter_id,
        document_revision=str(chapter.get("current_revision_id") or ""),
        notes_root=ctx.notes_root,
    )
    return _bounded(result, 28_000)


async def _find_story_semantic_references(ctx: AgentToolContext, args: StoryReferenceArgs) -> dict[str, Any]:
    """可核引用是**逐章**抽出来的：它自己会读每一章的正文，所以这一格也受同一道闸管。
    两层：问的人物本身这一趟读不到 ⇒ 整条查询挡下（空列表会被模型读成"书里没有"）；
    问的人物读得到 ⇒ 落在未披露那一章里的那几条还是要挡。
    """
    active = _tool_scope(ctx)
    if ctx.store.get_entity(args.entity_id) is None:
        raise SemanticError("entity not found")
    blocked_entity = _record_verdict(ctx, active, "entity", args.entity_id)
    if blocked_entity is not None:
        return {
            "project_id": ctx.project_id,
            "entity_id": args.entity_id,
            "references": [],
            "scope": active,
            "withheld": [blocked_entity],
        }
    kept, withheld = _scope_window(
        args.limit,
        lambda offset, size: find_story_references(
            ctx.store, args.entity_id, limit=size, offset=offset, notes_root=ctx.notes_root
        ),
        lambda page: _scope_partition(
            ctx, active, [("chapter", str(row.get("chapter_id") or ""), row) for row in page]
        ),
    )
    return {
        "project_id": ctx.project_id,
        "entity_id": args.entity_id,
        "references": _bounded(kept, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_audits(ctx: AgentToolContext, args: ListAuditsArgs) -> dict[str, Any]:
    service = ReviewService(ctx.store, notes_root=ctx.notes_root)
    active = _tool_scope(ctx)
    # 一道通用的树过滤同时管两件事：这一行自己写着它属于哪一章（整行挡下），
    # 以及留下的那一份里嵌着**全项目**的实体/事实快照（那一格里逐条裁）
    kept, withheld = _scope_window(
        args.limit,
        lambda offset, size: service.list_audits(
            chapter_id=args.chapter_id, limit=size, offset=offset
        ),
        lambda page: _scope_filter_tree(ctx, active, page),
    )
    linked_audits = []
    for row in kept:
        if isinstance(row, Mapping):
            chapter_id = str(row.get("chapter_id") or "")
            link = blueprint_link(f"chapter:{chapter_id}", tab="workflow") if chapter_id else None
            if link is not None:
                linked_audits.append({**row, "link": link})
                continue
        linked_audits.append(row)
    return {
        "project_id": ctx.project_id,
        "audits": _bounded(linked_audits, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_findings(
    ctx: AgentToolContext,
    args: ListFindingsArgs,
    *,
    audit_chapter_map_fn: Callable[..., dict[str, str]] = _audit_chapter_map,
) -> dict[str, Any]:
    service = ReviewService(ctx.store, notes_root=ctx.notes_root)
    findings = service.list_findings(audit_id=args.audit_id, status=args.status)
    active = _tool_scope(ctx)
    def judge(page: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
        # 发现行只写着"属于哪次审计"：要经 `audit_id` 跳回那一章才判得动
        chapter_of = audit_chapter_map_fn(ctx, [row.get("audit_id") for row in page])
        return _scope_partition(
            ctx,
            active,
            [
                ("chapter", chapter_of.get(str(row.get("audit_id") or ""), ""), row)
                for row in page
            ],
        )
    kept, withheld = _scope_window(args.limit, _sliced(findings), judge)
    return {
        "project_id": ctx.project_id,
        "findings": _bounded(kept, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_commits(ctx: AgentToolContext, args: CommitListArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    commits = _bounded(ctx.store.list_commits(limit=args.limit), 20_000)
    excluded_messages = 0
    if active["filtered"]:
        safe_commits = []
        for commit in commits:
            safe = dict(commit)
            if str(safe.get("message") or "").strip():
                excluded_messages += 1
                safe["message"] = ""
            safe_commits.append(safe)
        commits = safe_commits
    return {
        "project_id": ctx.project_id,
        "commits": commits,
        "scope": active,
        "excluded": {"commit_messages": excluded_messages},
    }


async def _diff_story_commit(ctx: AgentToolContext, args: CommitDiffArgs) -> dict[str, Any]:
    diff = ctx.store.diff_commit(args.commit_id, target_commit_id=args.target_commit_id)
    active = _tool_scope(ctx)
    withheld = _scope_filter_diff(ctx, active, diff)
    return {
        "project_id": ctx.project_id,
        "diff": _bounded(diff, 24_000),
        "scope": active,
        "withheld": withheld,
    }


async def _get_story_card_set(ctx: AgentToolContext, args: CardSetDetailArgs) -> dict[str, Any]:
    return {"project_id": ctx.project_id, **_bounded(NarrativeStore(ctx.store, notes_root=ctx.notes_root).get_card_set(args.card_set_id), 24_000)}


async def _get_story_narrative_run(ctx: AgentToolContext, args: NarrativeRunDetailArgs) -> dict[str, Any]:
    run = NarrativeStore(ctx.store, notes_root=ctx.notes_root).get_run(args.run_id)
    active = _tool_scope(ctx)
    # 详情面没有"清单里裁掉一行"可退：那一章读不到就整条不给，只留身份与理由
    blocked = _record_verdict(ctx, active, "chapter", str(run.get("chapter_id") or ""))
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "run": _scrub(run, keep=("id", "kind", "status")),
            "scope": active,
            "withheld": [blocked],
        }
    # 留下的那一份里嵌着作业负载与运行输入：同一道闸跟着裁到那一格
    payload, withheld = _scope_filter_tree(ctx, active, run)
    return {
        "project_id": ctx.project_id,
        "run": _bounded(payload, 24_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_setting_candidates(ctx: AgentToolContext, args: ListSettingCandidatesArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    # 存储层的 200 是这张表的取数上限：先取满再判范围，被挡的那条候选才占不掉可给那条的名额
    candidates = narrative.list_setting_candidates(run_id=args.run_id, status=args.status, limit=200)
    active = _tool_scope(ctx)
    # 候选行的身份嵌在 `payload` 里（`chapter_id` 与证据引文）：读这一面就等于读那一章的正文
    kept, withheld = _scope_window(
        args.limit, _sliced(candidates), lambda page: _scope_filter_tree(ctx, active, page)
    )
    return {
        "project_id": ctx.project_id,
        "candidates": _bounded(kept, 24_000),
        "scope": active,
        "withheld": withheld,
    }


async def _get_story_delivery(ctx: AgentToolContext, args: DeliveryDetailArgs) -> dict[str, Any]:
    # 已落库的交付物把整行章节记录嵌在 preflight 里：同一道闸要跟着裁到那一格
    payload = NarrativeStore(ctx.store, notes_root=ctx.notes_root).get_delivery(args.artifact_id)
    active = _tool_scope(ctx)
    filtered, withheld = _scope_filter_tree(ctx, active, payload)
    return {
        "project_id": ctx.project_id,
        "delivery": _bounded(filtered, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _preview_story_delivery(ctx: AgentToolContext, args: DeliveryPreviewArgs) -> dict[str, Any]:
    payload = _bounded(
        NarrativeStore(ctx.store, notes_root=ctx.notes_root).preview_delivery(format=args.format), 28_000
    )
    # 预览把整本书的章目按行端出来：这一格读的就是各章的标题与顺序，和 `read_chapter` 是同一段材料
    active = _tool_scope(ctx)
    rows = payload.get("chapters") if isinstance(payload, dict) else None
    chapters = rows if isinstance(rows, list) else []
    kept, withheld = _scope_partition(
        ctx, active, [("chapter", str(row.get("id") or ""), row) for row in chapters if isinstance(row, Mapping)]
    )
    # 片 5 只裁了 `chapters` 这一格，预览其实还把**别的格子**一起端出去：
    # `chapter_order`（一串文件名）与 `manifest.chapters`（嵌着的另一份章目）。
    # 2026-09-27 由清单表第三把尺子（"被挡记录的路径整条回来"）量到 —— 整个回包再过一遍同一道闸。
    filtered, inner = _scope_filter_tree(ctx, active, {**payload, "chapters": kept})
    filtered["scope"] = active
    filtered["withheld"] = _unique_withheld([*withheld, *inner])
    filtered["link"] = delivery_link()
    issues = filtered.get("issues")
    if isinstance(issues, list):
        filtered["issues"] = [
            {
                **issue,
                "link": delivery_link(
                    chapter_id=issue.get("chapter_id"),
                    issue=issue.get("code"),
                ),
            }
            if isinstance(issue, Mapping)
            else issue
            for issue in issues
        ]
    return {"project_id": ctx.project_id, **filtered}


async def _list_story_chapters(ctx: AgentToolContext, args: ListChaptersArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    chapters = ctx.store.list_chapters(status=args.status)
    if active.get("scope") == "reader":
        from .agent_child_scope import ChildMaterialScope, build_scope_fact

        reader_scope = ChildMaterialScope(
            ctx.store,
            build_scope_fact({
                "scope": "reader",
                "reader_position_id": active.get("reader_position_id") or "",
            }),
        )
        allowed_chapters: list[dict[str, Any]] = []
        withheld_count = 0
        for row in chapters:
            cid = str(row.get("id") or "")
            if reader_scope.decision(cid).get("allowed"):
                allowed_chapters.append({
                    "id": row.get("id"),
                    "title": row.get("title"),
                    "status": row.get("status"),
                })
            else:
                withheld_count += 1
        if args.limit is not None and args.limit > 0:
            allowed_chapters = allowed_chapters[: args.limit]
        return {
            "project_id": ctx.project_id,
            "chapters": allowed_chapters,
            "scope": active,
            "withheld": (
                [{"reason": "reader_scope_future_chapter", "count": withheld_count}]
                if withheld_count
                else []
            ),
        }
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(chapters),
        lambda page: _scope_partition(
            ctx, active, [("chapter", str(row["id"]), row) for row in page]
        ),
    )
    linked_chapters = []
    for row in allowed:
        if isinstance(row, Mapping):
            link = blueprint_link(f"chapter:{row.get('id')}")
            if link is not None:
                linked_chapters.append({**row, "blueprint_link": link})
                continue
        linked_chapters.append(row)
    return {
        "project_id": ctx.project_id,
        "chapters": linked_chapters,
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_entities(ctx: AgentToolContext, args: ListEntitiesArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    allowed, withheld = _scope_window(
        args.limit,
        lambda offset, size: ctx.store.list_entities(
            kind=args.kind, query=args.query, status=args.status, limit=size, offset=offset
        ),
        lambda page: _scope_partition(
            ctx, active, [("entity", str(row["id"]), row) for row in page]
        ),
    )
    return {"project_id": ctx.project_id, "entities": allowed, "scope": active, "withheld": withheld}


async def _list_story_relationships(
    ctx: AgentToolContext, args: ListRelationshipsArgs
) -> dict[str, Any]:
    active = _tool_scope(ctx)
    relationships = ctx.store.list_relationships(
        entity_id=args.entity_id,
        source_entity_id=args.source_entity_id,
        target_entity_id=args.target_entity_id,
        relation_type=args.relation_type,
        status=args.status,
    )
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(relationships),
        lambda page: _scope_partition(
            ctx, active, [("relationship", str(row["id"]), row) for row in page]
        ),
    )
    return {"project_id": ctx.project_id, "relationships": allowed, "scope": active, "withheld": withheld}


async def _list_story_relation_types(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    """Return built-in and project-custom relation types before a model creates a link."""
    return {"project_id": ctx.project_id, "relation_types": ctx.store.list_relation_types()}


async def _list_story_facts(ctx: AgentToolContext, args: ListFactsArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    facts = ctx.store.list_facts(
        entity_id=args.entity_id,
        predicate=args.predicate,
        status=args.status,
    )
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(facts),
        lambda page: _scope_partition(ctx, active, [("fact", str(row["id"]), row) for row in page]),
    )
    return {"project_id": ctx.project_id, "facts": allowed, "scope": active, "withheld": withheld}


async def _list_story_threads(ctx: AgentToolContext, args: ListThreadsArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    threads = ctx.store.list_threads(status=args.status)
    needle = args.query.strip().casefold()
    if needle:
        threads = [
            thread
            for thread in threads
            if needle in f"{thread['title']} {thread['summary']}".casefold()
        ]
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(threads),
        lambda page: _scope_partition(ctx, active, [("thread", str(row["id"]), row) for row in page]),
    )
    return {"project_id": ctx.project_id, "threads": allowed, "scope": active, "withheld": withheld}


async def _get_story_graph(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    graph = ctx.store.story_graph_for_scope(
        viewer_entity_id=active.get("viewer_entity_id") or None,
        at_position_id=active.get("story_position_id") or None,
        reader_position_id=active.get("reader_position_id") or active.get("story_position_id") or None,
        node_limit=200,
        edge_limit=400,
    )
    # 视角与本章来源仍由 turn snapshot 决定；图内每个 record 的详细判断
    # 来自同一个 store-level record_scope / filter_records_for_scope。
    graph["scope"] = active
    return graph


async def _list_story_diagnostics(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    from .agent_tool_context import run_in_story_executor

    active = _tool_scope(ctx)
    rows = await run_in_story_executor(ctx.store, ctx.store.list_diagnostics, notes_root=ctx.notes_root)
    # 诊断行自己写着它说的是哪条记录（`relationship_id` 这类键）：那一格过同一道闸。
    # 2026-09-27 实测：这一面此前一次判定都没跑，被挡那条关系的 id 连同"它缺证据"一起进了模型输入。
    kept, withheld = _scope_window(
        200, _sliced(rows), lambda page: _scope_filter_tree(ctx, active, page)
    )
    return {
        "project_id": ctx.project_id,
        "diagnostics": kept,
        "scope": active,
        "withheld": withheld,
    }


async def _list_pending_proposals(ctx: AgentToolContext, args: ListProposalsArgs) -> dict[str, Any]:
    rows = ctx.store.list_proposals(status="pending")
    active = _tool_scope(ctx)
    # 挂起的提案里就是"将要写进正典的那一份"：正文在被挡那一章的新稿与那条事实的新值上，
    # 绕开这道闸等于让模型先读到还没发生的正典改动
    kept, withheld = _scope_window(
        args.limit, _sliced(rows), lambda page: _scope_filter_tree(ctx, active, page)
    )
    linked_proposals = []
    for row in kept:
        if isinstance(row, Mapping):
            owner = canon_proposal_session_id(row)
            if owner and owner != ctx.session_id:
                link = conversation_link(owner)
                if link is not None:
                    linked_proposals.append({**row, "link": link})
                    continue
        linked_proposals.append(row)
    result = {
        "project_id": ctx.project_id,
        "proposals": linked_proposals,
        "scope": active,
        "withheld": withheld,
    }
    # Fit the whole envelope, including scope metadata. Duplicate before/after
    # snapshots and operation receipts can make even 13 ordinary candidates
    # exceed the gateway budget; reducing the requested count cannot help when
    # both requests still select those same 13 rows.
    if serialized_size(result) > 20_000:
        result["proposals"] = [
            {key: row[key] for key in (
                "id", "kind", "status", "source_revision", "commit_message",
                "payload", "affected", "conflicts", "risks", "link",
            ) if key in row}
            for row in linked_proposals
        ]
        result["details_omitted"] = True
        result["projection"] = "candidate"
        if serialized_size(result) > 20_000:
            result["proposals"] = [
                {key: row[key] for key in ("id", "kind", "status", "link") if key in row}
                for row in linked_proposals
            ]
            result["projection"] = "identities"
            result["next_step"] = (
                "候选内容较大，清单仅返回准确 ID、类型和状态；完整内容保留在资料提案区供作者审阅。"
                "不要重新创建这些候选，也不要把省略的内容当作已经核对。"
            )
    return _bounded(result, 20_000)


def _narrative_store(ctx: AgentToolContext) -> Any:
    """Bind narrative read adapters to the same project-scoped Story store."""
    from .story_narrative import NarrativeStore
    return NarrativeStore(ctx.store, notes_root=ctx.notes_root)


async def _list_story_card_sets(ctx: AgentToolContext, args: ListCardSetsArgs) -> dict[str, Any]:
    card_sets = _narrative_store(ctx).list_card_sets(
        chapter_id=args.chapter_id,
        limit=args.limit,
    )
    def compact_card_set(value: Mapping[str, Any]) -> dict[str, Any]:
        raw_set = value.get("card_set") if isinstance(value.get("card_set"), Mapping) else {}
        raw_cards = value.get("cards") if isinstance(value.get("cards"), list) else []
        card_set = {
            key: raw_set.get(key)
            for key in (
                "id",
                "chapter_id",
                "chapter_revision_id",
                "status",
                "selected_card_id",
                "count",
            )
            if key in raw_set
        }
        cards = [
            {
                key: card.get(key)
                for key in ("id", "position", "type", "title", "premise", "status", "locked")
                if key in card
            }
            for card in raw_cards
            if isinstance(card, Mapping)
        ]
        return {"card_set": card_set, "cards": cards}
    return {
        "project_id": ctx.project_id,
        "selection_contract": {
            "required_for": [],
            "optional_for": ["direction", "outline", "draft"],
            "flow": [
                "Legacy card sets may be inspected when the author explicitly asks for their history.",
                "The default direction flow is Agent-generated ask_story_direction with a chapter-specific question.",
                "A narrative run may continue with author_instruction and no selected card.",
                "Never treat a legacy static card set as a prerequisite for writing.",
            ],
        },
        "card_sets": [compact_card_set(card_set) for card_set in card_sets],
    }


async def _list_story_narrative_runs(
    ctx: AgentToolContext, args: ListNarrativeRunsArgs
) -> dict[str, Any]:
    # Fetch the bounded store maximum before applying the optional kind filter;
    # otherwise an early run of another kind could hide matching results.
    runs = _narrative_store(ctx).list_runs(chapter_id=args.chapter_id, limit=200)
    if args.kind:
        runs = [run for run in runs if run.get("kind") == args.kind]
    active = _tool_scope(ctx)
    # 运行行自己写着它属于哪一章，`input` 里还嵌着那一章的标题与修订号：整行过同一道闸
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(runs),
        lambda page: _scope_partition(
            ctx,
            active,
            [("chapter", str(row.get("chapter_id") or ""), row) for row in page],
        ),
    )
    # 行级判完还要走一遍嵌套：项目级运行不绑章（`chapter_id` 是空串，判不动），
    # 可它的 `result.output.candidates[*].payload` 一格一格写着动了哪一章
    cleaned: list[Any] = []
    for row in allowed:
        payload, inner = _scope_filter_tree(ctx, active, row)
        cleaned.append(payload)
        withheld.extend(inner)
    return {
        "project_id": ctx.project_id,
        "runs": cleaned,
        "scope": active,
        "withheld": _unique_withheld(withheld),
    }


async def _list_story_draft_candidates(
    ctx: AgentToolContext, args: ListDraftCandidatesArgs
) -> dict[str, Any]:
    candidates = _narrative_store(ctx).list_candidates(
        chapter_id=args.chapter_id,
        status=args.status,
    )
    return {"project_id": ctx.project_id, "candidates": candidates[: args.limit]}


async def _list_story_deliveries(ctx: AgentToolContext, args: ListDeliveriesArgs) -> dict[str, Any]:
    # 列表版带着同一份 preflight，闸不能只装在详情那一条上
    rows = _narrative_store(ctx).list_deliveries(limit=args.limit)
    active = _tool_scope(ctx)
    kept, withheld = _scope_filter_tree(ctx, active, rows)
    return {
        "project_id": ctx.project_id,
        "deliveries": _bounded(kept, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _read_chapter(ctx: AgentToolContext, args: ReadChapterArgs) -> dict[str, Any]:
    chapter_id = args.chapter_id or str(ctx.context_snapshot.get("chapter_id") or "").strip()
    if not chapter_id:
        return {"project_id": ctx.project_id, "chapter": None, "content": "", "withheld": []}
    active = _tool_scope(ctx, chapter_id=chapter_id)
    if active.get("scope") == "reader":
        from .agent_child_scope import ChildMaterialScope, build_scope_fact
        from .agent_tool_scope_filters import scope_lookup_unavailable_for_model
        from .story_prose_sanitizer import sanitize_prose_for_reader

        reader_scope = ChildMaterialScope(
            ctx.store,
            build_scope_fact({
                "scope": "reader",
                "reader_position_id": active.get("reader_position_id") or "",
            }),
        )
        decision = reader_scope.decision(chapter_id)
        if not decision.get("allowed"):
            denied_result = {
                "project_id": ctx.project_id,
                "chapter": None,
                "content": "",
                "scope": active,
                "withheld": [
                    {"reason": str(decision.get("reason") or "reader_scope_future_chapter")}
                ],
            }
            unavailable = scope_lookup_unavailable_for_model(ctx, "read_chapter", result=denied_result)
            return unavailable if unavailable is not None else denied_result
        chapter = ctx.store.get_chapter(chapter_id)
        if chapter is None:
            unavailable = scope_lookup_unavailable_for_model(
                ctx, "read_chapter", error=StoryStateError("chapter not found")
            )
            if unavailable is not None:
                return unavailable
            raise StoryStateError("chapter not found")
        raw_content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) or ""
        return {
            "project_id": ctx.project_id,
            "chapter": {
                "id": chapter.get("id"),
                "title": chapter.get("title"),
                "status": chapter.get("status"),
            },
            "content": sanitize_prose_for_reader(raw_content).clean_text,
            "scope": active,
            "withheld": [],
        }
    return scoped_chapter_read(ctx, chapter_id, active)


def scoped_chapter_read(ctx: AgentToolContext, chapter_id: str, active: Mapping[str, Any]) -> dict[str, Any]:
    """Share the same live text and metadata between the read and its author-scope freshness check."""
    if active.get("scope") == "reader":
        raise StoryStateError("reader scope requires sanitized chapter access")
    chapter = ctx.store.get_chapter(chapter_id)
    if chapter is None:
        raise StoryStateError("chapter not found")
    blocked = _chapter_verdict(ctx, active, chapter_id)
    if blocked is not None:
        # 只回元数据与理由：读者还没读到的那一章，正文不许从这条路径进包
        return {
            "project_id": ctx.project_id,
            "chapter": {key: value for key, value in chapter.items() if key != "note_path"},
            "content": "",
            "scope": active,
            "withheld": [blocked],
        }
    content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) or ""
    return {
        "project_id": ctx.project_id,
        "chapter": chapter,
        "content": content,
        "scope": active,
        "withheld": [],
    }
