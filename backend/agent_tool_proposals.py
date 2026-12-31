"""Author-reviewed Story proposal staging adapters for Agent tools."""

from __future__ import annotations

import re
from typing import Any, Mapping

from .agent_limits import serialized_size
from .agent_links import proposal_link
from .agent_tool_contracts import AgentToolContext
from .agent_tool_scope import _record_verdict, tool_scope as _tool_scope
from .agent_tool_schemas import (
    ApplyStoryProposalsArgs,
    AddStoryPositionPrecedenceArgs,
    CreateStoryPositionArgs,
    RejectStoryProposalsArgs,
    ReadMaterialStateAtPositionArgs,
    StageChapterChangeArgs,
    StageEntityChangeArgs,
    StageFactChangeArgs,
    StageMaterialChangeArgs,
    StageRelationshipChangeArgs,
    StageSemanticRefactorArgs,
    StageStoryChangeArgs,
    StageThreadChangeArgs,
    WriteStoryTimeModelArgs,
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
    RELATION_VISIBILITIES,
    THREAD_STATUSES,
    StoryStateError,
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
        "story_time_model_update", "story_position_create", "story_position_precedence_create",
        "story_changeset",
    }
)


APPLY_PROPOSALS_TOOL_NAME = "apply_story_proposals"
REJECT_PROPOSALS_TOOL_NAME = "reject_story_proposals"


# A small whole-message grammar for skipping the second approval card. A
# partial match (names, conditions, questions, quotes, etc.) cannot establish
# an author decision. The normal preview remains available for all other text.
_ADOPTION_COMMAND = re.compile(
    r"(?:请|我)?(?:现在|再试一次)?(?:确认|同意)?"
    r"(?:(?P<all>全部|全都)?(?:采用|采纳|批准)|(?P<post>把|将))"
    r"(?:(?P<ref>这批|这一批|这些|这份|这条|这项|刚才|上面|上述|所有|全部)的?"
    r"|这\s*(?P<count>[1-9][0-9]{0,2}|[一二两三四五六七八九十]{1,2})\s*[条项])?"
    r"(?P<subject>人物关系|关系|人物|角色|故事线|事实|故事)?"
    r"(?(count)(?:资料提案|提案|变更)?|(?:资料提案|资料|提案|待审变更))"
    r"(?(post)(?P<post_all>全部|全都)?(?:采用|采纳|批准))[。！!.]?"
)

# Cover the Chinese counts up to the tool's twelve-proposal call limit.
_ADOPTION_COUNTS = {name: i for i, name in enumerate((*"一二三四五六七八九十", "十一", "十二"), start=1)}
_ADOPTION_COUNTS["两"] = 2


def _matches_adoption_subject(proposal: Mapping[str, Any], subject: str | None) -> bool:
    kind = proposal.get("kind")
    if kind not in _DIRECT_STORY_PROPOSAL_KINDS:
        return False
    if subject in {"人物", "角色"}:
        if kind not in {"entity_create", "entity_update", "entity_delete", "material_update"}:
            return False
        original = proposal.get("after" if kind == "entity_create" else "before")
        return isinstance(original, Mapping) and original.get("kind") == "character"
    if subject in {"关系", "人物关系"}:
        return kind.startswith("relationship_")
    if subject == "故事线":
        return kind.startswith("thread_")
    if subject == "事实":
        return kind.startswith("fact_")
    return True


def resolve_session_adoption_scope(
    store: Any,
    session_id: str,
    *,
    author_prompt: str | None = None,
    current_turn_id: str | None = None,
) -> tuple[str, ...]:
    """Resolve the author's adoption reference to exactly one pending batch.

    The two-argument form only inventories the pending batch. For author-message
    confirmation, match the entire instruction against this earlier batch and
    require an unambiguous plural reference when multiple proposals are pending.
    """

    command = None
    if author_prompt is not None:
        command = _ADOPTION_COMMAND.fullmatch(author_prompt.strip())
        if command is None:
            return ()
    prefix = f"{session_id}:"
    batches: dict[str, list[str]] = {}
    for proposal in store.list_proposals(status="pending"):
        operation_id = str(proposal.get("operation_id") or "")
        if not operation_id.startswith(prefix):
            continue
        batch = operation_id[len(prefix):].split(":", 1)[0]
        if command and (
            not batch or batch == current_turn_id or not _matches_adoption_subject(proposal, command["subject"])
        ):
            return ()
        batches.setdefault(batch, []).append(str(proposal.get("id") or ""))
    if len(batches) != 1:
        return ()
    ids = tuple(sorted(next(iter(batches.values()))))
    if command and command["count"]:
        count = command["count"]
        if count != str(len(ids)) and _ADOPTION_COUNTS.get(count) != len(ids):
            return ()
    elif command and len(ids) > 1:
        if command["ref"] in {"这份", "这条", "这项"}:
            return ()
        if not (command["all"] or command["post_all"] or command["ref"] in {"这批", "这一批", "这些", "所有", "全部"}):
            return ()
    return ids


def _require_declared_apply_tool(ctx: AgentToolContext) -> Mapping[str, Any]:
    """Protocol consistency only: the call belongs to this turn's declared batch.

    This is not an approval. Route profile ids, rule ids and phases are
    deliberately **not** consulted here (TA01).
    """

    manifest = ctx.context_snapshot.get("tool_exposure_manifest")
    selected = manifest.get("selected_tool_names") if isinstance(manifest, Mapping) else None
    if (
        not isinstance(manifest, Mapping)
        or manifest.get("project_id") != ctx.project_id
        or manifest.get("session_id") != ctx.session_id
        or manifest.get("turn_id") != ctx.turn_id
        or not isinstance(selected, (list, tuple))
        or APPLY_PROPOSALS_TOOL_NAME not in selected
    ):
        raise StoryStateError(
            "author_approval_required: adoption must belong to the current turn's declared tools"
        )
    return manifest


def _author_material_apply_baseline(ctx: AgentToolContext) -> Mapping[str, Any]:
    """The adoption authorization is the server-frozen confirmation of the scope.

    It is produced either from the author's persisted approval of this exact
    preview or from the turn's recorded author confirmation. A routing profile
    or rule id is never sufficient.
    """

    baseline = ctx.approval_baseline if isinstance(ctx.approval_baseline, Mapping) else {}
    versions = baseline.get("proposal_versions")
    if not isinstance(versions, Mapping) or not versions:
        raise StoryStateError(
            "author_approval_required: adoption needs a server-recorded author confirmation "
            "for these exact proposals"
        )
    return baseline


def _verified_story_proposals(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
    baseline: Mapping[str, Any],
) -> tuple[Mapping[str, Any], ...]:
    proposals = _story_proposals_for_apply(ctx, args)
    versions = baseline.get("proposal_versions")
    confirmed = versions if isinstance(versions, Mapping) else {}
    for proposal in proposals:
        proposal_id = str(proposal.get("id") or "")
        bound = str(confirmed.get(proposal_id) or "")
        if not bound:
            raise StoryStateError(
                f"proposal_not_confirmed: {proposal_id} is not in the author's confirmed set"
            )
        if bound != str(proposal.get("payload_hash") or ""):
            raise StoryStateError(
                f"proposal_version_changed: {proposal_id} changed after the author confirmed it"
            )
    return proposals


def _approved_story_proposals(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
) -> tuple[Mapping[str, Any], ...]:
    _require_declared_apply_tool(ctx)
    baseline = _author_material_apply_baseline(ctx)
    return _verified_story_proposals(ctx, args, baseline)


def _story_proposals_for_apply(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
) -> tuple[Mapping[str, Any], ...]:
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
    if any(str(row.get("kind") or "") == "story_changeset" for row in rows) and len(rows) != 1:
        raise StoryStateError("aggregate changesets must be adopted as one proposal per operation")
    return tuple(rows)


def _preview_apply_story_proposals(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
) -> Mapping[str, Any]:
    proposals = _story_proposals_for_apply(ctx, args)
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
        "risk": "将按提案校验并写入当前项目正典；聚合故事变更集会以一个 Story Commit 整组记录。",
        "reversible": True,
        # Freeze the exact confirmed versions so a later content change cannot
        # be adopted under this approval (TA01).
        "approval_baseline": {
            "target_id": "story.material.canon",
            "proposal_versions": {
                str(item.get("id") or ""): str(item.get("payload_hash") or "")
                for item in proposals
            },
        },
    }


def _require_declared_reject_tool(ctx: AgentToolContext) -> Mapping[str, Any]:
    """Reject calls that were not included in this turn's server-owned tool manifest."""

    manifest = ctx.context_snapshot.get("tool_exposure_manifest")
    selected = manifest.get("selected_tool_names") if isinstance(manifest, Mapping) else None
    if (
        not isinstance(manifest, Mapping)
        or manifest.get("project_id") != ctx.project_id
        or manifest.get("session_id") != ctx.session_id
        or manifest.get("turn_id") != ctx.turn_id
        or not isinstance(selected, (list, tuple))
        or REJECT_PROPOSALS_TOOL_NAME not in selected
    ):
        raise StoryStateError(
            "proposal_rejection_not_declared: rejection must belong to the current turn's declared tools"
        )
    return manifest


def _story_proposals_for_rejection(
    ctx: AgentToolContext,
    args: RejectStoryProposalsArgs,
) -> tuple[Mapping[str, Any], ...]:
    rows: list[Mapping[str, Any]] = []
    for proposal_id in args.proposal_ids:
        proposal = ctx.store.get_proposal(proposal_id)
        if proposal is None:
            raise StoryStateError(f"proposal_not_found: {proposal_id}")
        if proposal.get("kind") not in _DIRECT_STORY_PROPOSAL_KINDS:
            raise StoryStateError("proposal_kind_not_rejectable: only story-material proposals can be rejected here")
        if proposal.get("status") not in {"pending", "rejected"}:
            raise StoryStateError("proposal_stale: only pending story-material proposals can be rejected")
        rows.append(proposal)
    return tuple(rows)


def _preview_reject_story_proposals(
    ctx: AgentToolContext,
    args: RejectStoryProposalsArgs,
) -> Mapping[str, Any]:
    proposals = _story_proposals_for_rejection(ctx, args)

    def title_of(item: Mapping[str, Any]) -> str:
        after = item.get("after")
        after = after if isinstance(after, Mapping) else {}
        payload = item.get("payload")
        payload = payload if isinstance(payload, Mapping) else {}
        changes = payload.get("changes")
        changes = changes if isinstance(changes, Mapping) else {}
        affected = item.get("affected")
        affected = affected if isinstance(affected, Mapping) else {}
        kind = str(item.get("kind") or "")
        relationship_type = after.get("relation_type") or changes.get("relation_type")
        if relationship_type:
            source_id = after.get("source_entity_id") or changes.get("source_entity_id")
            target_id = after.get("target_entity_id") or changes.get("target_entity_id")
            return f"关系提案：{source_id or '未知实体'} → {target_id or '未知实体'}（{relationship_type}）"
        predicate = after.get("predicate") or changes.get("predicate")
        if predicate:
            subject_id = after.get("subject_entity_id") or changes.get("subject_entity_id")
            object_value = after.get("object_value") or changes.get("object_value")
            object_id = after.get("object_entity_id") or changes.get("object_entity_id")
            object_label = object_value or object_id or "未指定对象"
            return f"事实提案：{subject_id or '未知实体'} · {predicate} · {object_label}"
        return str(
            after.get("title")
            or changes.get("title")
            or after.get("name")
            or changes.get("name")
            or affected.get("entity_name")
            or item.get("commit_message")
            or f"{kind or '故事资料'}提案"
        )

    return {
        "summary": f"驳回 {sum(item.get('status') == 'pending' for item in proposals)} 条待审故事资料提案",
        "target": "story.material.proposal_status",
        "proposal_ids": [str(item.get("id") or "") for item in proposals],
        "proposals": [
            {
                "id": str(item.get("id") or ""),
                "kind": str(item.get("kind") or ""),
                "status": str(item.get("status") or ""),
                "title": title_of(item),
                "affected": dict(item.get("affected") or {}),
            }
            for item in proposals
        ],
        "risk": "只将当前项目清单中精确指定的待审故事资料提案标记为已驳回；不写入正典，也不创建 Story Commit。",
        "reversible": True,
        "approval_baseline": {
            "target_id": "story.material.proposal_status",
            "proposal_versions": {
                str(item.get("id") or ""): str(item.get("payload_hash") or "")
                for item in proposals
            },
        },
    }


def _verified_story_proposals_for_rejection(
    ctx: AgentToolContext,
    args: RejectStoryProposalsArgs,
) -> tuple[Mapping[str, Any], ...]:
    _require_declared_reject_tool(ctx)
    baseline = ctx.approval_baseline if isinstance(ctx.approval_baseline, Mapping) else {}
    versions = baseline.get("proposal_versions")
    confirmed = versions if isinstance(versions, Mapping) else {}
    proposals = _story_proposals_for_rejection(ctx, args)
    for proposal in proposals:
        proposal_id = str(proposal.get("id") or "")
        bound = str(confirmed.get(proposal_id) or "")
        if not bound:
            raise StoryStateError(f"proposal_not_confirmed: {proposal_id} is not in the approved rejection preview")
        if bound != str(proposal.get("payload_hash") or ""):
            raise StoryStateError(f"proposal_version_changed: {proposal_id} changed after preview")
    return proposals


async def _reject_story_proposals(
    ctx: AgentToolContext,
    args: RejectStoryProposalsArgs,
) -> dict[str, Any]:
    proposals = _verified_story_proposals_for_rejection(ctx, args)
    results: list[dict[str, Any]] = []
    for proposal in proposals:
        proposal_id = str(proposal.get("id") or "")
        if proposal.get("status") == "rejected":
            results.append({"proposal_id": proposal_id, "kind": proposal.get("kind"), "status": "already_rejected"})
            continue
        try:
            ctx.store.set_proposal_status(
                proposal_id,
                "rejected",
                expected_status="pending",
                expected_payload_hash=str(proposal.get("payload_hash") or ""),
            )
        except StoryStateError as exc:
            # A simultaneous review may have settled the proposal after the
            # preview. Treat an identical rejection as idempotent; never
            # overwrite a newly accepted or changed proposal.
            latest = ctx.store.get_proposal(proposal_id)
            if (
                latest is not None
                and latest.get("status") == "rejected"
                and str(latest.get("payload_hash") or "") == str(proposal.get("payload_hash") or "")
            ):
                results.append({"proposal_id": proposal_id, "kind": proposal.get("kind"), "status": "already_rejected"})
            else:
                code = str(getattr(exc, "code", "") or str(exc).split(":", 1)[0] or "proposal_rejection_failed")
                results.append({"proposal_id": proposal_id, "kind": proposal.get("kind"), "status": "failed", "code": code})
            continue
        results.append({"proposal_id": proposal_id, "kind": proposal.get("kind"), "status": "rejected"})

    rejected_count = sum(item.get("status") == "rejected" for item in results)
    already_rejected_count = sum(item.get("status") == "already_rejected" for item in results)
    failed = [item for item in results if item.get("status") == "failed"]
    if failed:
        message = f"驳回部分完成：已驳回 {rejected_count} 条，原已驳回 {already_rejected_count} 条，{len(failed)} 条状态已变化未处理。"
    else:
        message = f"驳回完成：已驳回 {rejected_count} 条，原已驳回 {already_rejected_count} 条；正典未变更。"
    return {
        "project_id": ctx.project_id,
        "rejected": results,
        "requested_count": len(proposals),
        "rejected_count": rejected_count,
        "already_rejected_count": already_rejected_count,
        "failed_count": len(failed),
        "complete": not failed and len(results) == len(proposals),
        "message": message,
    }


async def _apply_story_proposals(
    ctx: AgentToolContext,
    args: ApplyStoryProposalsArgs,
) -> dict[str, Any]:
    proposals = _approved_story_proposals(ctx, args)
    review = ReviewService(ctx.store, notes_root=ctx.notes_root)
    results: list[dict[str, Any]] = []
    failure: dict[str, str] | None = None
    failure_index: int | None = None
    for index, proposal in enumerate(proposals):
        proposal_id = str(proposal.get("id") or "")
        if proposal.get("status") == "committed":
            results.append({"proposal_id": proposal_id, "kind": proposal.get("kind"), "status": "already_committed"})
            continue
        try:
            review_kwargs: dict[str, Any] = {}
            if proposal.get("kind") == "story_changeset" and ctx.operation_id:
                operation_args_hash = str(ctx.approval_baseline.get("args_hash") or "")
                if not operation_args_hash:
                    raise ReviewError("outcome_unknown: Agent operation arguments are not bound")
                review_kwargs = {
                    "agent_operation_id": ctx.operation_id,
                    "agent_operation_args_hash": operation_args_hash,
                }
            committed = review.commit_agent_proposal(
                proposal_id=proposal_id,
                message=str(proposal.get("commit_message") or "作者在对话中确认的故事资料"),
                **review_kwargs,
            )
        except (ReviewError, StoryStateError, ValueError) as exc:
            failure = {
                "proposal_id": proposal_id,
                "code": str(getattr(exc, "code", "") or "proposal_apply_failed"),
            }
            failure_index = index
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
    committed_count = sum(item.get("status") == "committed" for item in results)
    already_committed_count = sum(item.get("status") == "already_committed" for item in results)
    not_attempted = (
        [str(item.get("id") or "") for item in proposals[failure_index + 1 :]]
        if failure_index is not None
        else []
    )
    if failure is not None:
        message = (
            f"采用中断：新写入 {committed_count} 项，之前已采用 {already_committed_count} 项；"
            f"另有 1 项失败，{len(not_attempted)} 项未尝试。"
        )
    elif already_committed_count:
        message = (
            f"采用核对完成：新写入 {committed_count} 项，之前已采用 {already_committed_count} 项；"
            "所有提案均已核对。"
        )
    else:
        message = f"采用完成：新写入 {committed_count} 项，并为每项记录 Story Commit。"
    return {
        "project_id": ctx.project_id,
        "applied": results,
        "failed": failure,
        "requested_count": len(proposals),
        "committed_count": committed_count,
        "already_committed_count": already_committed_count,
        "failed_count": 1 if failure is not None else 0,
        "not_attempted_proposal_ids": not_attempted,
        "complete": failure is None and len(results) == len(proposals),
        "message": message,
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
    result = {
        "project_id": ctx.project_id,
        "proposal_id": proposal["id"],
        "kind": proposal["kind"],
        "status": proposal["status"],
        "source_revision": proposal["source_revision"],
        "affected": proposal.get("affected", {}),
        "message": "已生成候选变更，尚未修改正典。需要写入正典时会在授权边界内记录 Story Commit。",
    }
    if (link := proposal_link(str(proposal["id"]))) is not None:
        result["link"] = link
    return result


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
            "use write_material_change (direct author-requested edit) or "
            "stage_material_change (reviewable proposal) for existing entities"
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
    values["relation_type"], _spec = ctx.store.resolve_relation_type(values["relation_type"])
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

    extension_values = args.changes.get("extension_values")
    if isinstance(extension_values, Mapping) and extension_values:
        # Recheck reference targets at execution time, after any approval wait.
        from .agent_tool_material_fields import preview_material_extension_values

        preview_material_extension_values(ctx, args.entity_id, extension_values)
    if args.effective_position_id and ctx.store.get_position(args.effective_position_id) is None:
        raise StoryStateError("story state change position not found in this project")

    operation_id = f"{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or 'material_update'}"
    proposal = stage_material_candidate(
        ctx.store,
        args.entity_id,
        args.source_revision,
        args.changes,
        reason=args.reason,
        effective_position_id=args.effective_position_id,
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
    result = material_candidate_result(proposal, project_id=ctx.project_id)
    if (link := proposal_link(str(proposal["id"]))) is not None:
        result["link"] = link
    return result


async def _read_story_time_model(ctx: AgentToolContext, _args: Any) -> dict[str, Any]:
    return ctx.store.get_story_time_model()


async def _read_material_state_at_position(
    ctx: AgentToolContext, args: ReadMaterialStateAtPositionArgs
) -> dict[str, Any]:
    entity = ctx.store.get_entity(args.entity_id)
    if entity is None:
        raise StoryStateError("entity not found")
    scope = _tool_scope(ctx)
    blocked = _record_verdict(ctx, scope, "entity", str(entity["id"]))
    if blocked is not None:
        # 2026-11-27：被挡时**不许回显实体 id / position id**。同族的
        # `get_material_schema` 挡下时回 `{"available": false, ...}`，
        # 而这里以前把两个 id 都端在顶层 —— 调用方本来不该知道它们存在。
        # 判据 `tests/test_tool_scope_inventory.py#test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows` 抓到的。
        from .agent_tool_scope_filters import _DIRECT_SCOPE_LOOKUP_UNAVAILABLE

        return dict(_DIRECT_SCOPE_LOOKUP_UNAVAILABLE)

    result = ctx.store.story_state_at_position(args.entity_id, args.position_id)
    from .story_material_field_service import MaterialFieldService

    snapshot = MaterialFieldService(ctx.store).read_values(str(entity["id"]))
    extension_types = {
        str(field.get("id") or ""): str(field.get("value_type") or "")
        for field in snapshot.get("definitions") or []
    }

    def hidden_reference(value: Any) -> bool:
        target_id = str(
            (value.get("target_entity_id") if isinstance(value, Mapping) else None)
            or value
            or ""
        ).strip()
        if not target_id:
            return False
        target = ctx.store.get_entity(target_id)
        return target is None or _record_verdict(ctx, scope, "entity", target_id) is not None

    fields: list[dict[str, Any]] = []
    for original in result.get("fields") or []:
        field = dict(original)
        if field.get("field_kind") == "extension" and extension_types.get(str(field.get("field_id"))) == "reference":
            values = [field.get("value"), field.get("current_value")]
            values.extend(
                value
                for change in field.get("changes") or []
                for value in (change.get("before"), change.get("after"))
            )
            if any(hidden_reference(value) for value in values):
                field.update(
                    status="withheld",
                    value=None,
                    current_value=None,
                    changes=[],
                )
        fields.append(field)
    return {**result, "fields": fields, "scope": scope, "withheld": []}


async def _write_story_time_model(
    ctx: AgentToolContext, args: WriteStoryTimeModelArgs
) -> dict[str, Any]:
    current = ctx.store.get_story_time_model()["settings"]
    if str(current.get("revision_id") or "0") != args.expected_revision_id:
        raise StoryStateError("story_time_model_revision_moved: reread the current time model")
    after = {
        "project_id": ctx.project_id,
        "calendar_name": args.calendar_name.strip(),
        "era_name": args.era_name.strip(),
        "smallest_unit": args.smallest_unit.strip(),
        "conventions": dict(args.conventions),
        "expected_revision_id": args.expected_revision_id,
    }
    return _stage_typed_proposal(
        ctx,
        kind="story_time_model_update",
        payload=after,
        before=current,
        after={key: value for key, value in after.items() if key != "expected_revision_id"},
        affected={"project_id": ctx.project_id},
        commit_message=args.commit_message,
    )


async def _create_story_position(
    ctx: AgentToolContext, args: CreateStoryPositionArgs
) -> dict[str, Any]:
    if args.chapter_id and ctx.store.get_chapter(args.chapter_id) is None:
        raise StoryStateError("story position chapter reference is not in this project")
    position = {
        "label": args.label.strip(),
        "calendar_label": args.calendar_label.strip(),
        "chapter_id": args.chapter_id,
        "metadata": dict(args.metadata),
    }
    return _stage_typed_proposal(
        ctx,
        kind="story_position_create",
        payload=position,
        after=position,
        affected={"position_label": position["label"], "chapter_id": args.chapter_id},
        commit_message=args.commit_message,
    )


async def _add_story_position_precedence(
    ctx: AgentToolContext, args: AddStoryPositionPrecedenceArgs
) -> dict[str, Any]:
    before = args.before_position_id
    after = args.after_position_id
    if ctx.store.get_position(before) is None or ctx.store.get_position(after) is None:
        raise StoryStateError("story position precedence endpoints must exist in this project")
    with ctx.store.connection_scope() as connection:
        if before == after or before in ctx.store._connected(
            connection, kind="precedence", start=after, direction="out"
        ):
            raise StoryStateError("story position precedence would create a cycle")
    edge = {"before_position_id": before, "after_position_id": after, "note": args.note.strip()}
    return _stage_typed_proposal(
        ctx,
        kind="story_position_precedence_create",
        payload=edge,
        after=edge,
        affected={"before_position_id": before, "after_position_id": after},
        commit_message=args.commit_message,
    )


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
            "payoff_min_chapter": (
                args.payoff_min_chapter if args.payoff_min_chapter is not None else current.get("payoff_min_chapter")
            ),
            "payoff_max_chapter": (
                args.payoff_max_chapter if args.payoff_max_chapter is not None else current.get("payoff_max_chapter")
            ),
            "payoff_priority": args.payoff_priority if args.payoff_priority is not None else current.get("payoff_priority"),
            "thread_kind": args.thread_kind if args.thread_kind is not None else current.get("thread_kind"),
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
    result = {
        "proposal_id": proposal["id"],
        "status": proposal["status"],
        "kind": proposal["kind"],
        "message": "已生成候选变更，尚未修改正典。",
    }
    if (link := proposal_link(str(proposal["id"]))) is not None:
        result["link"] = link
    return result
