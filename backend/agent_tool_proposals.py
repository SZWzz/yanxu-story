"""Author-reviewed Story proposal staging adapters for Agent tools."""

from __future__ import annotations

from typing import Any, Mapping

from .agent_limits import serialized_size
from .agent_tool_contracts import AgentToolContext
from .agent_tool_schemas import (
    ApplyStoryProposalsArgs,
    StageChapterChangeArgs,
    StageEntityChangeArgs,
    StageFactChangeArgs,
    StageMaterialChangeArgs,
    StageRelationshipChangeArgs,
    StageSemanticRefactorArgs,
    StageStoryChangeArgs,
    StageThreadChangeArgs,
    _validate_nested_payload,
)
from .agent_tool_workspace import workspace_path as _workspace_path
from .story_material_candidates import result_payload as material_candidate_result
from .story_material_candidates import stage as stage_material_candidate
from .story_material_profile_schema import normalize_profile_patch
from .story_semantics import SemanticError, preview_refactor
from .story_state import (
    CHAPTER_STATUSES,
    ENTITY_KINDS,
    RELATION_CONFIDENCES,
    RELATION_SOURCES,
    RELATION_STATUSES,
    RELATION_TYPES,
    RELATION_VISIBILITIES,
    THREAD_STATUSES,
    StoryStateError,
    canonical_relation_type,
)
from .story_review import ReviewError, ReviewService
from .utils import get_note_content


_DIRECT_STORY_PROPOSAL_KINDS = frozenset(
    {
        "entity_create", "entity_update", "entity_delete",
        "material_update",
        "relationship_create", "relationship_update", "relationship_delete",
        "fact_create", "fact_update", "fact_delete",
        "thread_create", "thread_update", "thread_delete",
    }
)


def _author_material_apply_manifest(ctx: AgentToolContext) -> Mapping[str, Any]:
    manifest = ctx.context_snapshot.get("tool_exposure_manifest")
    if not isinstance(manifest, Mapping):
        raise StoryStateError("author_approval_required: apply this proposal from an explicit approval message")
    profiles = manifest.get("profile_ids")
    rules = manifest.get("rule_ids")
    phases = manifest.get("intent_phases")
    selected = manifest.get("selected_tool_names")
    if (
        manifest.get("project_id") != ctx.project_id
        or manifest.get("session_id") != ctx.session_id
        or manifest.get("turn_id") != ctx.turn_id
        or not isinstance(profiles, (list, tuple))
        or "materials_apply" not in profiles
        or not isinstance(rules, (list, tuple))
        or "materials.apply.v1" not in rules
        or not isinstance(phases, (list, tuple))
        or "apply" not in phases
        or not isinstance(selected, (list, tuple))
        or "apply_story_proposals" not in selected
    ):
        raise StoryStateError("author_approval_required: apply this proposal from an explicit approval message")
    return manifest


def _approved_story_proposals(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
) -> tuple[Mapping[str, Any], ...]:
    _author_material_apply_manifest(ctx)
    rows: list[Mapping[str, Any]] = []
    for proposal_id in args.proposal_ids:
        proposal = ctx.store.get_proposal(proposal_id)
        if proposal is None:
            raise StoryStateError(f"proposal_not_found: {proposal_id}")
        operation_id = str(proposal.get("operation_id") or "")
        if not operation_id.startswith(f"{ctx.session_id}:"):
            raise StoryStateError("proposal_outside_current_conversation: only this conversation's proposals can be applied")
        if proposal.get("kind") not in _DIRECT_STORY_PROPOSAL_KINDS:
            raise StoryStateError("proposal_kind_not_applicable: only canonical story-material proposals can be applied here")
        if proposal.get("status") not in {"pending", "accepted", "committed"}:
            raise StoryStateError("proposal_stale: proposal is no longer pending")
        rows.append(proposal)
    return tuple(rows)


def _preview_apply_story_proposals(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
) -> Mapping[str, Any]:
    proposals = _approved_story_proposals(ctx, args)
    return {
        "summary": f"作者在当前对话中确认采用 {len(proposals)} 项故事资料",
        "target": "story.material.canon",
        "proposal_ids": [str(item.get("id") or "") for item in proposals],
        "proposals": [
            {
                "id": str(item.get("id") or ""),
                "kind": str(item.get("kind") or ""),
                "status": str(item.get("status") or ""),
                "affected": dict(item.get("affected") or {}),
            }
            for item in proposals
        ],
        "risk": "将按提案校验并写入当前项目正典，逐项记录 Story Commit。",
        "reversible": True,
    }


async def _apply_story_proposals(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
) -> dict[str, Any]:
    proposals = _approved_story_proposals(ctx, args)
    review = ReviewService(ctx.store, notes_root=ctx.notes_root)
    results: list[dict[str, Any]] = []
    failure: dict[str, str] | None = None
    for proposal in proposals:
        proposal_id = str(proposal.get("id") or "")
        if proposal.get("status") == "committed":
            results.append({"proposal_id": proposal_id, "kind": proposal.get("kind"), "status": "already_committed"})
            continue
        try:
            committed = review.commit_agent_proposal(
                proposal_id=proposal_id,
                message=str(proposal.get("commit_message") or "作者在对话中确认的故事资料"),
            )
        except (ReviewError, StoryStateError, ValueError) as exc:
            failure = {
                "proposal_id": proposal_id,
                "code": str(getattr(exc, "code", "") or "proposal_apply_failed"),
            }
            break
        commit = committed.get("commit") if isinstance(committed, Mapping) else None
        results.append(
            {
                "proposal_id": proposal_id,
                "kind": proposal.get("kind"),
                "status": "committed",
                "commit_id": str(commit.get("id") or "") if isinstance(commit, Mapping) else "",
            }
        )
    return {
        "project_id": ctx.project_id,
        "applied": results,
        "failed": failure,
        "complete": failure is None and len(results) == len(proposals),
        "message": (
            "故事资料提案已逐项写入正典并记录 Story Commit。"
            if failure is None
            else "部分提案已写入；其余提案未能提交，请先核对失败项。"
        ),
    }


def _source_revision(ctx: AgentToolContext, explicit: str | None = None, chapter_id: str | None = None) -> str:
    value = str(explicit or "").strip()
    if value:
        return value
    context = ctx.context_snapshot
    value = str(context.get("chapter_revision_id") or context.get("revision_id") or "").strip()
    if value:
        return value
    if chapter_id:
        chapter = ctx.store.get_chapter(chapter_id)
        if chapter is not None:
            return str(chapter.get("current_revision_id") or "agent-context")
    return "agent-context"


def _stage_typed_proposal(
    ctx: AgentToolContext,
    *,
    kind: str,
    payload: Mapping[str, Any],
    source_revision: str | None = None,
    before: Mapping[str, Any] | None = None,
    after: Mapping[str, Any] | None = None,
    affected: Mapping[str, Any] | None = None,
    risks: list[Mapping[str, Any]] | None = None,
    commit_message: str = "",
) -> dict[str, Any]:
    _validate_nested_payload(payload)
    if serialized_size(payload) > 100_000:
        raise StoryStateError("payload_too_large: proposal exceeds the aggregate tool argument limit")
    proposal = ctx.store.create_proposal(
        kind=kind,
        payload=dict(payload),
        source_revision=_source_revision(ctx, source_revision, str((affected or {}).get("chapter_id") or "") or None),
        before=dict(before or {}),
        after=dict(after or {}),
        affected=dict(affected or {}),
        risks=list(risks or []),
        commit_message=commit_message,
        actor="agent",
        operation_id=f"{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or kind}",
    )
    return {
        "project_id": ctx.project_id,
        "proposal_id": proposal["id"],
        "kind": proposal["kind"],
        "status": proposal["status"],
        "source_revision": proposal["source_revision"],
        "affected": proposal.get("affected", {}),
        "message": "已生成候选变更，尚未修改正典。需要写入正典时会在授权边界内记录 Story Commit。",
    }


async def _stage_entity_change(ctx: AgentToolContext, args: StageEntityChangeArgs) -> dict[str, Any]:
    action = args.action
    current = ctx.store.get_entity(args.entity_id) if args.entity_id else None
    if action == "create":
        if not args.kind or not args.name:
            raise StoryStateError("entity create requires kind and name")
        kind = args.kind.strip().lower()
        if kind not in ENTITY_KINDS:
            raise StoryStateError(f"unsupported entity kind: {kind}")
        status = args.status or "active"
        if status not in {"active", "archived", "stale"}:
            raise StoryStateError(f"unsupported entity status: {status}")
        entity = {
            "kind": kind,
            "name": args.name.strip(),
            "summary": str(args.summary or "").strip(),
            "aliases": list(args.aliases or []),
            "status": status,
            "metadata": dict(args.metadata or {}),
        }
        if args.profile is not None:
            entity["profile"] = normalize_profile_patch(kind, args.profile)
        return _stage_typed_proposal(
            ctx,
            kind="entity_create",
            payload={"action": action, "entity": entity},
            after=entity,
            affected={"entity_kind": kind, "entity_name": entity["name"]},
            commit_message=args.commit_message,
        )
    if current is None:
        raise StoryStateError("entity not found")
    if args.profile is not None:
        raise StoryStateError(
            "structured profiles can only be included when creating an entity; "
            "use stage_material_change for existing entities"
        )
    if action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="entity_delete",
            payload={
                "action": action,
                "entity_id": args.entity_id,
                "expected_revision_id": args.expected_revision_id,
                "expected_updated_at": args.expected_updated_at,
                "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint"),
                "expected_profile_revisions": dict(ctx.approval_baseline.get("profile_revisions") or {}),
            },
            before=current,
            affected={"entity_id": args.entity_id},
            risks=[{"code": "dependent_records", "message": "删除实体会影响其关联关系和事实。"}],
            commit_message=args.commit_message,
        )
    changes = {
        key: value
        for key, value in {
            "kind": args.kind.strip().lower() if args.kind else None,
            "name": args.name.strip() if args.name else None,
            "summary": args.summary.strip() if args.summary is not None else None,
            "aliases": list(args.aliases) if args.aliases is not None else None,
            "status": args.status,
            "metadata": dict(args.metadata) if args.metadata is not None else None,
        }.items()
        if value is not None
    }
    if not changes:
        raise StoryStateError("entity update requires at least one changed field")
    if "kind" in changes and changes["kind"] not in ENTITY_KINDS:
        raise StoryStateError(f"unsupported entity kind: {changes['kind']}")
    if "status" in changes and changes["status"] not in {"active", "archived", "stale"}:
        raise StoryStateError(f"unsupported entity status: {changes['status']}")
    return _stage_typed_proposal(
        ctx,
        kind="entity_update",
        payload={
            "action": action,
            "entity_id": args.entity_id,
            "changes": changes,
            "expected_revision_id": args.expected_revision_id,
            "expected_updated_at": args.expected_updated_at,
            "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint"),
            "expected_profile_revisions": dict(ctx.approval_baseline.get("profile_revisions") or {}),
        },
        before=current,
        after=changes,
        affected={"entity_id": args.entity_id},
        commit_message=args.commit_message,
    )


def _relationship_values(current: Mapping[str, Any] | None, args: StageRelationshipChangeArgs) -> dict[str, Any]:
    defaults = {
        "source_entity_id": None,
        "target_entity_id": None,
        "relation_type": None,
        "direction": None,
        "evidence": [],
        "status": "active",
        "valid_from": None,
        "valid_to": None,
        "visibility": "public",
        "source": "ai-proposal",
        "confidence": "probable",
        "source_stamp": "agent-proposal",
        "notes": "",
        "metadata": {},
    }
    if current:
        defaults.update({key: current.get(key) for key in defaults})
    for key in defaults:
        value = getattr(args, key, None)
        if value is not None:
            defaults[key] = value
    return defaults


async def _stage_relationship_change(ctx: AgentToolContext, args: StageRelationshipChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_relationship(args.relationship_id) if args.relationship_id else None
    if args.action in {"update", "delete"} and current is None:
        raise StoryStateError("relationship not found")
    if args.action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="relationship_delete",
            payload={"action": args.action, "relationship_id": args.relationship_id, "expected_revision_id": args.expected_revision_id,
                     "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint")},
            before=current,
            affected={"relationship_id": args.relationship_id},
            commit_message=args.commit_message,
        )
    values = _relationship_values(current, args)
    required = ("source_entity_id", "target_entity_id", "relation_type")
    if any(not str(values.get(key) or "").strip() for key in required):
        raise StoryStateError("relationship requires source_entity_id, target_entity_id, and relation_type")
    values["relation_type"] = canonical_relation_type(values["relation_type"])
    if values["status"] not in RELATION_STATUSES:
        raise StoryStateError(f"unsupported relationship status: {values['status']}")
    if values["visibility"] not in RELATION_VISIBILITIES:
        raise StoryStateError(f"unsupported relationship visibility: {values['visibility']}")
    if values["source"] not in RELATION_SOURCES:
        raise StoryStateError(f"unsupported relationship source: {values['source']}")
    if values["confidence"] not in RELATION_CONFIDENCES:
        raise StoryStateError(f"unsupported relationship confidence: {values['confidence']}")
    ctx.store.validate_relationship_input(**values)
    kind = "relationship_create" if args.action == "create" else "relationship_update"
    payload = {
        "action": args.action,
        "relationship_id": args.relationship_id,
        "changes": values,
        "expected_revision_id": args.expected_revision_id,
        "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint"),
    }
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload=payload,
        before=current or {},
        after=values,
        affected={
            "relationship_id": args.relationship_id,
            "source_entity_id": values["source_entity_id"],
            "target_entity_id": values["target_entity_id"],
        },
        commit_message=args.commit_message,
    )


def _fact_values(current: Mapping[str, Any] | None, args: StageFactChangeArgs) -> dict[str, Any]:
    values = {
        "subject_entity_id": None,
        "predicate": None,
        "object_entity_id": None,
        "object_value": None,
        "status": "active",
        "evidence": [],
        "valid_from": None,
        "valid_to": None,
        "source": "ai-proposal",
        "confidence": "probable",
        "source_stamp": "agent-proposal",
        "notes": "",
        "metadata": {},
    }
    if current:
        values.update({key: current.get(key) for key in values})
    for key in values:
        value = getattr(args, key, None)
        if value is not None:
            values[key] = value
    return values


async def _stage_material_change(
    ctx: AgentToolContext, args: StageMaterialChangeArgs
) -> dict[str, Any]:
    """资料候选：只暂存 pending，不改资料（采用走作者审批路径）。"""

    operation_id = f"{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or 'material_update'}"
    proposal = stage_material_candidate(
        ctx.store,
        args.entity_id,
        args.source_revision,
        args.changes,
        reason=args.reason,
        operation_id=operation_id,
        # 同一个工具调用重放不会建出第二张候选；换了参数则按指纹冲突拒绝。
        idempotency_key=operation_id,
    )
    durable = ctx.store.get_proposal(str(proposal.get("id") or ""))
    if not durable or str(durable.get("status") or "") != "pending":
        raise StoryStateError("material candidate did not reach a verified pending state")
    if ctx.loop_guard is not None:
        # A pending candidate is a durable proposal, not a canon write. Its database readback
        # verifies the intended stage action and lets the Agent report that it awaits the author.
        ctx.loop_guard.mark_server_verification()
    return material_candidate_result(proposal, project_id=ctx.project_id)


async def _stage_fact_change(ctx: AgentToolContext, args: StageFactChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_fact(args.fact_id) if args.fact_id else None
    if args.action in {"update", "delete"} and current is None:
        raise StoryStateError("fact not found")
    if args.action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="fact_delete",
            payload={"action": args.action, "fact_id": args.fact_id, "expected_revision_id": args.expected_revision_id,
                     "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint")},
            before=current,
            affected={"fact_id": args.fact_id},
            commit_message=args.commit_message,
        )
    values = _fact_values(current, args)
    if not values["subject_entity_id"] or not values["predicate"]:
        raise StoryStateError("fact requires subject_entity_id and predicate")
    ctx.store.validate_fact_input(**{key: value for key, value in values.items() if key != "metadata"})
    kind = "fact_create" if args.action == "create" else "fact_update"
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload={"action": args.action, "fact_id": args.fact_id, "changes": values, "expected_revision_id": args.expected_revision_id,
                 "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint")},
        before=current or {},
        after=values,
        affected={"fact_id": args.fact_id, "subject_entity_id": values["subject_entity_id"]},
        commit_message=args.commit_message,
    )


def _thread_change_values(current: Mapping[str, Any] | None, args: StageThreadChangeArgs) -> dict[str, Any]:
    current = current or {}
    return {
        key: value
        for key, value in {
            "title": args.title.strip() if args.title is not None else current.get("title"),
            "summary": args.summary.strip() if args.summary is not None else current.get("summary", ""),
            "status": args.status or current.get("status", "open"),
            "entity_ids": list(args.entity_ids) if args.entity_ids is not None else current.get("entity_ids", []),
            "chapter_ids": list(args.chapter_ids) if args.chapter_ids is not None else current.get("chapter_ids", []),
            "source_stamp": args.source_stamp or current.get("source_stamp", "agent-proposal"),
            "metadata": dict(args.metadata) if args.metadata is not None else current.get("metadata", {}),
        }.items()
        if value is not None
    }


async def _stage_thread_change(ctx: AgentToolContext, args: StageThreadChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_thread(args.thread_id) if args.thread_id else None
    if args.action in {"update", "delete"} and current is None:
        raise StoryStateError("thread not found")
    if args.action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="thread_delete",
            payload={"action": args.action, "thread_id": args.thread_id, "expected_revision_id": args.expected_revision_id,
                     "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint")},
            before=current,
            affected={"thread_id": args.thread_id},
            commit_message=args.commit_message,
        )
    if args.action == "create" and not args.title:
        raise StoryStateError("thread create requires title")
    values = _thread_change_values(current, args)
    if not values.get("title"):
        raise StoryStateError("thread title is required")
    if values["status"] not in THREAD_STATUSES:
        raise StoryStateError(f"unsupported thread status: {values['status']}")
    for entity_id in values["entity_ids"]:
        if ctx.store.get_entity(entity_id) is None:
            raise StoryStateError(f"thread entity not found: {entity_id}")
    for chapter_id in values["chapter_ids"]:
        if ctx.store.get_chapter(chapter_id) is None:
            raise StoryStateError(f"thread chapter not found: {chapter_id}")
    kind = "thread_create" if args.action == "create" else "thread_update"
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload={"action": args.action, "thread_id": args.thread_id, "changes": values, "expected_revision_id": args.expected_revision_id,
                 "expected_source_fingerprint": ctx.approval_baseline.get("source_fingerprint")},
        before=current or {},
        after=values,
        affected={"thread_id": args.thread_id, "chapter_ids": values["chapter_ids"], "entity_ids": values["entity_ids"]},
        commit_message=args.commit_message,
    )


def _chapter_change_values(
    ctx: AgentToolContext,
    current: Mapping[str, Any] | None,
    args: StageChapterChangeArgs,
) -> dict[str, Any]:
    current = current or {}
    note_path = args.note_path
    if note_path:
        _path, note_path = _workspace_path(ctx, note_path)
    status = "archived" if args.action == "archive" else (args.status or current.get("status", "planned"))
    entity_ids = list(args.participant_entity_ids) if args.participant_entity_ids is not None else current.get("participant_entity_ids", [])
    values = {
        key: value
        for key, value in {
            "note_path": note_path,
            "title": args.title.strip() if args.title is not None else current.get("title"),
            "status": status,
            "pov_entity_id": args.pov_entity_id if args.pov_entity_id is not None else current.get("pov_entity_id"),
            "participant_entity_ids": entity_ids,
            "contract": dict(args.contract) if args.contract is not None else current.get("contract", {}),
            "content": args.content,
        }.items()
        if value is not None
    }
    return values


async def _stage_chapter_change(ctx: AgentToolContext, args: StageChapterChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_chapter(args.chapter_id) if args.chapter_id else None
    if args.action in {"update", "archive"} and current is None:
        raise StoryStateError("chapter not found")
    if args.action == "create" and (not args.note_path or not args.title):
        raise StoryStateError("chapter create requires note_path and title")
    if args.action == "archive" and args.content is not None:
        raise StoryStateError("archiving a chapter cannot include content")
    values = _chapter_change_values(ctx, current, args)
    note_path = values.get("note_path")
    status = values["status"]
    if status not in CHAPTER_STATUSES:
        raise StoryStateError(f"unsupported chapter status: {status}")
    entity_ids = values.get("participant_entity_ids", [])
    if args.pov_entity_id and ctx.store.get_entity(args.pov_entity_id) is None:
        raise StoryStateError("chapter pov entity not found")
    for entity_id in entity_ids:
        if ctx.store.get_entity(entity_id) is None:
            raise StoryStateError(f"chapter participant entity not found: {entity_id}")
    kind = "chapter_create" if args.action == "create" else "chapter_update"
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload={
            "action": args.action,
            "chapter_id": args.chapter_id,
            "changes": values,
            "expected_revision_id": args.expected_revision_id,
            "expected_updated_at": args.expected_updated_at,
            "expected_content_fingerprint": (
                ctx.approval_baseline.get("file_fingerprint")
                if "content" in values else None
            ),
        },
        before=current or {},
        after=values,
        affected={"chapter_id": args.chapter_id, "note_path": note_path},
        commit_message=args.commit_message,
    )


async def _stage_semantic_refactor(ctx: AgentToolContext, args: StageSemanticRefactorArgs) -> dict[str, Any]:
    chapter = ctx.store.get_chapter(args.chapter_id)
    if chapter is None:
        raise SemanticError("chapter not found")
    content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) or ""
    preview = preview_refactor(
        ctx.store,
        args.chapter_id,
        content,
        entity_id=args.entity_id,
        replacement=args.replacement,
    )
    if args.expected_input_fingerprint and args.expected_input_fingerprint != preview["input_fingerprint"]:
        raise SemanticError("stale semantic preview")
    if not preview["changes"]:
        raise SemanticError("no semantic changes")
    return _stage_typed_proposal(
        ctx,
        kind="semantic_refactor",
        payload={
            "action": "replace_entity_label",
            "chapter_id": args.chapter_id,
            "entity_id": args.entity_id,
            "replacement": args.replacement,
            "changes": preview["changes"],
            "expected_revision_id": args.expected_revision_id or chapter.get("current_revision_id"),
            "expected_input_fingerprint": preview["input_fingerprint"],
        },
        before={"input_fingerprint": preview["input_fingerprint"]},
        after={"changes": preview["changes"]},
        affected={"chapter_id": args.chapter_id, "entity_id": args.entity_id},
        commit_message=args.commit_message,
    )


async def _stage_story_change(ctx: AgentToolContext, args: StageStoryChangeArgs) -> dict[str, Any]:
    source_revision = str(
        ctx.context_snapshot.get("chapter_revision_id")
        or ctx.context_snapshot.get("revision_id")
        or "agent-context"
    )
    proposal = ctx.store.create_proposal(
        kind=args.kind,
        payload=args.payload,
        source_revision=source_revision,
        commit_message=args.commit_message,
        actor="agent",
        operation_id=f"{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or 'tool'}",
    )
    return {
        "proposal_id": proposal["id"],
        "status": proposal["status"],
        "kind": proposal["kind"],
        "message": "已生成候选变更，尚未修改正典。",
    }
